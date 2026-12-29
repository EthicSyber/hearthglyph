"""Small, safe checks of what a scan found: is it open to anyone, is its certificate out of date, and so on.

::

    checks = load_checks("mine.json", "harder.py")    # yours, as well as the ones that come with it
    device = scan_ports(["192.168.1.20"], "common", identify=identify)["192.168.1.20"]
    for port, found in Checker([device], checks).run():
        print(port.port, found.severity, found.title, found.text, found.fix)

What a check finds was seen, not guessed from a version. None guesses a password, tries an exploit or changes
anything, and the few that sign in as a guest are only done when they're asked for by name.

A check is data, in a JSON file like ``checks.json`` beside this one: ``{"checks": [...]}``. Each has a ``name`` and a
``title``, and says which ports it's for by ``service`` (what was found there) or ``ports``, or neither for all of them.
``asks`` are what to ask, up to four: a ``name``, and ``send`` (lines of text) or ``get`` (a web page's path). Only harmless
questions are allowed (:func:`harmless`), which makes a check from somebody else far less of a worry. ``wait`` hears a greeting out
first. ``finds`` are tried in turn on what came back, and the first that fits is what's reported: ``from`` says on what, then
``match`` or ``missing`` (a regular expression that has to be there, or not), or ``below`` or ``above`` (a number), and ``say`` is
what to report, with ``$0`` for all that matched, ``$1`` for its first group and ``$subject`` for a fact. ``severity`` (``high``,
``medium``, ``low`` or ``note``), ``why`` and ``fix`` explain it.

``from`` is an ask's name, or for a web page also ``name.status`` and ``name.head``; or a fact the scan already knows, one of
:data:`FACTS`.

``tries`` are for trying it out: pretend devices, each with what it ``answers`` and what the check should then see
(:mod:`hearthglyph.bench.checktry`). ``hearthglyph checkedit mine.json`` tries them as you type.

A harder check is a function in a Python file, with :func:`check` above it. It's given a :class:`Visit` to ask through.
A Python file is a program: run only ones you've read. The harder ones that come with hearthglyph are in ``checks_library.py``.
"""
from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator, Sequence

from ..errors import CancelledError, HearthValueError, StorageError
from .decoders import _clean
from .ports import PortResult
from .portscan import DevicePorts, Paced
from .services import LEFT_ALONE, Service, _Talk, _web

if TYPE_CHECKING:
    from .checktry import Try

__all__ = ["Check", "check", "Finding", "Visit", "Checker", "load_checks", "read_checks", "choose", "harmless", "CheckError", "FACTS", "SEVERITIES",
           "MAX_ASKS", "MAX_TURNS", "MAX_SENT", "Line"]

#: From the worst to only worth knowing
SEVERITIES = ("high", "medium", "low", "note")
#: What a scan already knows of a port, for a check's ``from``
FACTS = ("service", "said", "title", "host", "runs", "product", "version", "subject", "issuer", "tls", "days_left")
#: The most times one check may ask one port something
MAX_ASKS = 4
#: The most times a check may send something in one conversation
MAX_TURNS = 24
#: The most bytes in one question
MAX_SENT = 1024
_FILE = Path(__file__).with_name("checks.json")
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
# Whole lines, since a harmless word can go on to do harm: "stats" only looks, "stats reset" doesn't.
_LINE = re.compile(r"(?ia)(?:PING|VERSION|STATS|HELP|NOOP|QUIT|CAPA|FEAT|SYST|INFO(?: [a-z]{1,20})?|(?:EHLO|HELO) [\w.-]{1,60}"
                   r"|[a-z]\d{0,4} (?:CAPABILITY|NOOP|LOGOUT))")
_PATH = re.compile(r"/[A-Za-z0-9._~/-]{0,199}")
_ACTS = re.compile(r"(?i)(?:^|[/._~-])(?:reboot|restart|reset|shutdown|power|halt|delete|remove|erase|wipe|format|logout|logoff|exec|run|cmd|"
                   r"command|shell|kill|stop|start|update|upgrade|install|save|set|write|on|off|toggle)(?=$|[/._~-])")


class CheckError(HearthValueError):
    """A check that can't be used, or that asked for something that isn't allowed."""


def harmless(send: str = "", get: str = "") -> str:
    """Why a question isn't allowed in a check, or nothing if it is. Text may only be lines that look something up, such
    as ``PING``, ``INFO server`` or ``EHLO name``. A web path has plain letters only, without ``..``, ``?`` or a word like
    ``reboot``, since some devices act on just being asked for a page."""
    if get:
        if not _PATH.fullmatch(get) or ".." in get or "//" in get:
            return "a path starts with / and has only letters, numbers and . _ ~ - / in it"
        m = _ACTS.search(get)
        return f"a page called {m.group().strip('/._~-')!r} could do something, not only show it" if m else ""
    if len(send) > MAX_SENT:
        return f"that's over {MAX_SENT} bytes"
    lines = send.replace("\r\n", "\n").rstrip("\n").split("\n")
    if len(lines) > MAX_ASKS:
        return f"at most {MAX_ASKS} lines at once"
    bad = next((line for line in lines if not _LINE.fullmatch(line)), None)
    return "" if bad is None else f"{bad[:40]!r} isn't one of the harmless lines a check may send"


@dataclass
class Finding:
    """What a check saw on a port: its ``name``, ``title`` and ``severity``, ``text`` on what it saw, ``why`` it matters and how to
    ``fix`` it."""
    name: str
    title: str
    severity: str = "medium"
    text: str = ""
    why: str = ""
    fix: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "title": self.title, "severity": self.severity, "text": self.text, "why": self.why, "fix": self.fix}


class Line:
    """One connection a check is having a conversation on, from :meth:`Visit.open`."""

    def __init__(self, talk: _Talk, s: Any):
        self._talk, self._s, self._sent = talk, s, 0

    def hear(self) -> bytes:
        """What it says without being asked, if anything."""
        return self._talk.hear(self._s, self._talk.timeout)

    def send(self, data: bytes) -> bytes:
        """Send up to :data:`MAX_SENT` bytes, and give what comes back."""
        if len(data) > MAX_SENT:
            raise CheckError(f"{len(data)} bytes is too much for a check to send: at most {MAX_SENT}")
        if self._sent >= MAX_TURNS:
            raise CheckError(f"a check may send {MAX_TURNS} times in one conversation at most")
        self._sent += 1
        return self._exchange(data)

    def _exchange(self, data: bytes) -> bytes:
        self._s.sendall(data)
        return self.hear()


class Visit:
    """One check's visit to one port. ``result`` is what the scan found there. It can ask up to :data:`MAX_ASKS` times, at the
    scan's pace, over TLS if that's what the port speaks."""

    def __init__(self, address: str, result: PortResult, timeout: float = 2.0, turn: Callable[[], None] = lambda: None):
        self.address, self.result = address, result
        self.asked = 0
        self._talk = _Talk(address, result.port, timeout, turn)

    @property
    def found(self) -> Service:
        """What's running there."""
        return self.result.found or Service()

    @property
    def facts(self) -> dict[str, "str | int"]:
        """What the scan already knows: those of :data:`FACTS` that it does."""
        f, c = self.found, self.found.certificate
        p = f.products[0] if f.products else None
        out: dict[str, Any] = {"service": f.service, "said": f.said, "title": f.title, "host": f.host, "runs": f.runs,
                               "product": p.name if p else "", "version": p.version if p else ""}
        if c is not None:
            out.update(subject=c.subject or "nobody", issuer=c.issuer or "nobody", tls=c.tls, days_left=c.days_left)
        return {k: v for k, v in out.items() if v not in ("", None)}

    @contextmanager
    def open(self, plain: bool = False) -> "Iterator[Line]":
        """Connect once, for a conversation that takes several turns, which counts as one ask::

            with visit.open() as line:
                hello = line.hear()
                answer = line.send(b"...")

        ``plain`` leaves TLS out, even if the port speaks it. As with :meth:`binary`, what's sent is up to you."""
        self._allowed()
        with self._talk.open() as raw:
            s, _ = self._talk.wrap(raw) if self.found.certificate is not None and not plain else (raw, None)
            with s:
                yield Line(self._talk, s)

    def _allowed(self) -> None:
        """Count one ask, if it's allowed."""
        if self.result.port in LEFT_ALONE:
            raise CheckError(f"nothing is sent to port {self.result.port}, which may act on whatever arrives")
        if self.asked >= MAX_ASKS:
            raise CheckError(f"a check may ask a port {MAX_ASKS} times at most")
        self.asked += 1

    def _ask(self, data: bytes, wait: bool, plain: bool = False) -> bytes:
        if len(data) > MAX_SENT:
            raise CheckError(f"{len(data)} bytes is too much for a check to send: at most {MAX_SENT}")
        with self.open(plain) as line:
            first = line.hear() if wait or not data else b""
            return line.send(data) if data else first

    def greeting(self) -> bytes:
        """What it says first, if anything."""
        return self._ask(b"", True)

    def send(self, text: str, wait: bool = False) -> bytes:
        """Send harmless lines of text, and give what comes back. ``wait`` hears its greeting out first.

        :raises CheckError: a line isn't one a check may send (:func:`harmless`)
        """
        why = harmless(send=text)
        if why:
            raise CheckError(why)
        return self._ask((text.replace("\r\n", "\n").rstrip("\n").replace("\n", "\r\n") + "\r\n").encode("ascii"), wait)

    def get(self, path: str = "/") -> "dict[str, str] | None":
        """Ask for a web page: its ``status``, ``head`` and ``page``, or None if it isn't a web server.

        :raises CheckError: it's a path a check may not ask for (:func:`harmless`)
        """
        why = harmless(get=path)
        if why:
            raise CheckError(why)
        got = _web(self._ask(f"GET {path} HTTP/1.1\r\nHost: {self.address}\r\nUser-Agent: hearthglyph\r\nAccept: */*\r\n"
                             "Connection: close\r\n\r\n".encode("ascii"), False))
        if got is None:
            return None
        return {"status": (got["head"].split() + ["", ""])[1], "head": got["head"], "page": got["page"]}

    def binary(self, data: bytes, wait: bool = False, plain: bool = False) -> bytes:
        """Send bytes, for protocols that aren't text. Only Python checks can, and nothing looks at what's in them: it's up to
        you that they're harmless. ``plain`` leaves TLS out, even if the port speaks it."""
        return self._ask(bytes(data), wait, plain)


@dataclass(frozen=True)
class _Ask:
    name: str
    send: str = ""
    get: str = ""
    wait: bool = False


@dataclass(frozen=True)
class _Find:
    source: str
    say: str
    match: "re.Pattern[str] | None" = None
    missing: "re.Pattern[str] | None" = None
    below: "float | None" = None
    above: "float | None" = None
    severity: str = ""


@dataclass
class Check:
    """One check, from :func:`load_checks` or :func:`check`. ``service`` and ``ports`` say what it's for (both empty for everything
    that was recognised), and ``function`` is what a Python one runs. A ``guest`` one signs in the way strangers are let in, with no
    password of anybody's: :func:`choose` only gives it when it's asked for by name. ``tries`` are pretend devices to try it on."""
    name: str
    title: str
    severity: str = "medium"
    service: tuple[str, ...] = ()
    ports: tuple[int, ...] = ()
    why: str = ""
    fix: str = ""
    asks: tuple[_Ask, ...] = ()
    finds: tuple[_Find, ...] = ()
    function: "Callable[[Visit], Any] | None" = field(default=None, repr=False)
    source: str = ""
    guest: bool = False
    tries: "tuple[Try, ...]" = ()

    def fits(self, r: PortResult) -> bool:
        """Whether it's for this open port."""
        if r.state != "open" or r.proto != "tcp" or r.port in LEFT_ALONE:
            return False
        speaks = r.found.service if r.found is not None else ""
        if self.service and speaks:
            return speaks in self.service
        if self.service or self.ports:                               # not recognised: go by the number
            return r.port in self.ports
        return bool(speaks)

    def visit(self, v: Visit) -> "Finding | None":
        """Do the check, and give what it found, if anything.

        :raises CheckError: it asked for something that isn't allowed, or gave back something odd
        :raises OSError: the port couldn't be reached
        """
        if self.function is not None:
            got = self.function(v)
            if got is None or got is False or got == "":
                return None
            severity, text = got if isinstance(got, tuple) and len(got) == 2 else (self.severity, got)
            if not isinstance(text, str) or severity not in SEVERITIES:
                raise CheckError(f"{self.name} should give back text, or a severity and text, or None")
            return self._finding(text, severity)
        parts: dict[str, Any] = dict(v.facts)
        needed = {f.source.partition(".")[0] for f in self.finds}
        for ask in self.asks:
            if ask.name not in needed:
                continue
            if ask.get:
                page = v.get(ask.get)
                if page is not None:
                    parts.update({ask.name: page["page"], f"{ask.name}.status": page["status"], f"{ask.name}.head": page["head"]})
            else:
                got = v.send(ask.send, ask.wait)
                if got:
                    parts[ask.name] = got.decode("latin-1")
        for f in self.finds:
            value = parts.get(f.source)
            if value is None:                                        # no answer says nothing either way
                continue
            groups: list[str] = [str(value)]
            if f.match is not None:
                m = f.match.search(str(value))
                if m is None:
                    continue
                groups = [m.group(), *(g or "" for g in m.groups())]
            elif f.missing is not None:
                if f.missing.search(str(value)):
                    continue
            else:
                n = re.match(r"\s*(-?\d+(?:\.\d+)?)", str(value))
                if n is None or (f.below is not None and not float(n.group(1)) < f.below) or (
                        f.above is not None and not float(n.group(1)) > f.above):
                    continue

            def fill(m: "re.Match[str]", groups: list[str] = groups) -> str:
                key = m.group(1)
                return groups[int(key)] if key.isdigit() else str(parts.get(key, ""))
            return self._finding(re.sub(r"\$(\d|[a-z_]+)", fill, f.say), f.severity or self.severity)
        return None

    def _finding(self, text: str, severity: str) -> Finding:
        return Finding(self.name, self.title, severity, " ".join(_clean(text).split())[:200], self.why, self.fix)


# ----------------------------------------------------------------------- making them
_KEYS = {"name", "title", "severity", "service", "ports", "why", "fix", "asks", "finds", "tries"}


def _head(d: dict[str, Any]) -> dict[str, Any]:
    """The parts both forms share, checked."""
    name, title = d.get("name"), d.get("title")
    if not isinstance(name, str) or not _NAME.match(name):
        raise CheckError(f"{name!r:.50} isn't a name for a check: small letters, numbers and dashes")
    if name in ("all", "list", "try"):
        raise CheckError(f"--check {name} means something else already: call it something else")
    if not isinstance(title, str) or not title.strip():
        raise CheckError("it needs a title")
    severity = d.get("severity", "medium")
    if severity not in SEVERITIES:
        raise CheckError(f"severity {severity!r:.30} isn't one of {', '.join(SEVERITIES)}")
    service, ports = d.get("service", ()), d.get("ports", ())
    if isinstance(service, str):
        service = [service]
    if not isinstance(service, (list, tuple)) or not all(isinstance(s, str) and s for s in service):
        raise CheckError("service is a list of names, like [\"http\", \"https\"]")
    if not isinstance(ports, (list, tuple)) or not all(type(p) is int and 0 < p < 65536 for p in ports):
        raise CheckError("ports is a list of numbers from 1 to 65535")
    for p in ports:
        if p in LEFT_ALONE:
            raise CheckError(f"nothing is sent to port {p}, which may act on whatever arrives")
    for key in ("why", "fix"):
        if not isinstance(d.get(key, ""), str):
            raise CheckError(f"{key} is text")
    return {"name": name, "title": _clean(title), "severity": severity, "service": tuple(service), "ports": tuple(ports),
            "why": _clean(d.get("why", "")), "fix": _clean(d.get("fix", ""))}


def _asks(rows: Any) -> tuple[_Ask, ...]:
    if not isinstance(rows, list) or len(rows) > MAX_ASKS:
        raise CheckError(f"asks is a list of up to {MAX_ASKS}")
    out: list[_Ask] = []
    for i, a in enumerate(rows, 1):
        if (not isinstance(a, dict) or set(a) - {"name", "send", "get", "wait"} or ("send" in a) == ("get" in a)
                or not all(isinstance(a.get(k, ""), str) for k in ("name", "send", "get")) or type(a.get("wait", False)) is not bool):
            raise CheckError(f"ask {i} has a name, and send or get (and wait, if it speaks first)")
        name = a.get("name", "")
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,20}", name) or name in FACTS or any(o.name == name for o in out):
            raise CheckError(f"ask {i} needs a name of its own in small letters, not {name!r:.30}")
        why = harmless(get=a["get"]) if a.get("get") else harmless(send=a.get("send", ""))
        if why:
            raise CheckError(f"ask {i} ({name}): {why}")
        out.append(_Ask(name, a.get("send", ""), a.get("get", ""), a.get("wait", False)))
    return tuple(out)


def _finds(rows: Any, asks: Sequence[_Ask]) -> tuple[_Find, ...]:
    if not isinstance(rows, list) or not rows:
        raise CheckError("finds is a list of what to look for")
    sources = {*FACTS, *(a.name for a in asks), *(f"{a.name}.{x}" for a in asks if a.get for x in ("status", "head"))}
    out = []
    for i, f in enumerate(rows, 1):
        if not isinstance(f, dict) or not isinstance(f.get("say"), str) or not f["say"].strip():
            raise CheckError(f"find {i} needs something to say")
        odd = set(f) - {"from", "match", "missing", "below", "above", "say", "severity"}
        if odd:
            raise CheckError(f"find {i} has {sorted(odd)[0]!r}, which means nothing here")
        if f.get("from") not in sources:
            raise CheckError(f"find {i}: from {f.get('from')!r:.40} isn't an ask or a fact ({', '.join(sorted(sources))})")
        tests = [k for k in ("match", "missing", "below", "above") if k in f]
        if len(tests) != 1 and tests != ["below", "above"]:
            raise CheckError(f"find {i} has match, or missing, or below and above")
        if f.get("severity", "note") not in SEVERITIES:
            raise CheckError(f"find {i}: severity {f['severity']!r:.30} isn't one of {', '.join(SEVERITIES)}")
        rx: dict[str, Any] = {}
        for k in tests:
            if k in ("below", "above"):
                if type(f[k]) not in (int, float):
                    raise CheckError(f"find {i}: {k} is a number")
                rx[k] = f[k]
                continue
            try:
                rx[k] = re.compile(f[k], re.M)
            except (re.error, TypeError) as e:
                raise CheckError(f"find {i}: {k} isn't a regular expression: {e}") from None
        groups = rx["match"].groups if "match" in rx else 0
        for key in re.findall(r"\$(\d|[a-z_]+)", f["say"]):
            if int(key) > groups if key.isdigit() else key not in FACTS:
                raise CheckError(f"find {i} says ${key}, but there's no such group or fact")
        out.append(_Find(f["from"], f["say"], severity=f.get("severity", ""), **rx))
    return tuple(out)


def check(name: str, title: str, severity: str = "medium", service: "str | Sequence[str]" = (), ports: Sequence[int] = (),
          why: str = "", fix: str = "", guest: bool = False, tries: "Sequence[dict[str, Any]]" = ()) -> Callable[[Callable[[Visit], Any]], Check]:
    """Make a check of a function, in a Python file for :func:`load_checks`::

        @check("old-tls", "Old TLS", service=["https"], why="...", fix="...")
        def old_tls(visit):
            if visit.facts.get("tls") in ("TLSv1", "TLSv1.1"):
                return f"It agreed to {visit.facts['tls']}"        # or ("high", "..."), or None if all's well

    Say ``guest=True`` if it signs in at all, even as nobody in particular. ``tries`` are pretend devices to try it on, as in a
    JSON file (:mod:`hearthglyph.bench.checktry`)."""
    from .checktry import _tries
    def make(function: Callable[[Visit], Any]) -> Check:
        return Check(**_head({"name": name, "title": title, "severity": severity, "service": service, "ports": ports, "why": why, "fix": fix}),
                     function=function, guest=guest, tries=_tries(list(tries)))
    return make


def _from_json(path: Path) -> list[Check]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    return read_checks(text, path.name)


def read_checks(text: str, name: str = "the text") -> list[Check]:
    """The checks in a JSON file's text. ``name`` is for messages, and the checks' ``source``.

    :raises CheckError: something in it is wrong
    """
    from .checktry import _tries
    where = name
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise CheckError(f"{where} isn't valid JSON: {e.msg} (line {e.lineno})") from None
    except (RecursionError, ValueError):
        raise CheckError(f"{where} isn't a file of checks") from None
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise CheckError(f'{where}: it should look like {{"checks": [...]}}')
    out = []
    for i, d in enumerate(data["checks"], 1):
        try:
            if not isinstance(d, dict):
                raise CheckError("it isn't a check")
            if set(d) - _KEYS:
                raise CheckError(f"{sorted(set(d) - _KEYS)[0]!r} isn't one of {', '.join(sorted(_KEYS))}")
            asks = _asks(d.get("asks", []))
            out.append(Check(**_head(d), asks=asks, finds=_finds(d.get("finds"), asks), source=where, tries=_tries(d.get("tries", []))))
        except CheckError as e:
            name = d.get("name") if isinstance(d, dict) and isinstance(d.get("name"), str) else i
            raise CheckError(f"{where}, check {name}: {e.message}") from None
    return out


def _from_python(path: Path) -> list[Check]:
    space: dict[str, Any] = {"__name__": path.stem, "__file__": str(path)}
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    try:
        exec(compile(source, str(path), "exec"), space)
    except CheckError as e:
        raise CheckError(f"{path.name}: {e.message}") from e
    except Exception as e:                                            # noqa: BLE001 - anything can go wrong in it
        raise CheckError(f"{path.name} doesn't run: {type(e).__name__}: {e}") from e
    out = [c for c in space.values() if isinstance(c, Check)]
    if not out:
        raise CheckError(f"{path.name} has no checks in it", hint="put @check(...) above a function")
    for c in out:
        c.source = path.name
    return out


def load_checks(*paths: "str | Path") -> list[Check]:
    """The checks that come with hearthglyph, and those in files of your own: JSON, or Python (``.py``), which is run. One of
    yours with the same name takes the other's place.

    :raises StorageError: a file can't be read
    :raises CheckError: something in one is wrong
    """
    from . import checks_library
    out = {c.name: c for c in (*_from_json(_FILE), *checks_library.CHECKS)}
    for c in out.values():
        c.source = ""
    for path in map(Path, paths):
        for c in _from_python(path) if path.suffix == ".py" else _from_json(path):
            if c.name in out and out[c.name].source == path.name:
                raise CheckError(f"{path.name} has two checks called {c.name}")
            out[c.name] = c
    return list(out.values())


def choose(checks: Sequence[Check], names: str) -> list[Check]:
    """The checks that ``names`` picks: names with commas between, or ``all``. That's all but the ones that sign in as a guest,
    which have to be named: ``all,ftp-anonymous``.

    :raises CheckError: there's no such check
    """
    want = [n for n in re.split(r"[,\s]+", names.strip()) if n]
    by = {c.name: c for c in checks}
    out = [c for c in checks if not c.guest] if not want or "all" in want else []
    for n in want:
        if n not in by and n != "all":
            raise CheckError(f"there's no check called {n!r:.50}", hint="there are " + ", ".join(by))
        if n != "all" and by[n] not in out:
            out.append(by[n])
    return out


# ------------------------------------------------------------------------ running them
class Checker(Paced):
    """Does checks on the open ports of devices that have been scanned, and puts what it finds in each port's ``checks``, worst
    first. :meth:`run` does it and gives (port, finding) pairs; ``start`` does it in the background. A check that goes wrong
    doesn't stop the rest: ``problems`` says what happened. Only check what's yours, or what you have permission to test.

    :param devices: from :func:`~hearthglyph.bench.portscan.scan_ports`, with ``identify``
    :param checks: from :func:`load_checks`
    :param pace: questions a second, over all the devices
    :param visit: makes each :class:`Visit` (tests, and pretend networks, pass their own)
    """

    def __init__(self, devices: Iterable[DevicePorts], checks: Sequence[Check], pace: float = 100, timeout: float = 2.0,
                 on_change: Callable[[], None] | None = None, visit: "Callable[..., Visit]" = Visit):
        super().__init__(pace, timeout, on_change)
        self.devices = list(devices)
        self._visit = visit
        self.checks = list(checks)
        self.jobs = [(d.address, r, [c for c in self.checks if c.fits(r)]) for d in self.devices for r in d.open]
        self.total = sum(len(cs) for _, _, cs in self.jobs)
        self.problems: list[str] = []
        self.finished = False

    @property
    def found(self) -> list[tuple[PortResult, Finding]]:
        """What's been found so far."""
        return [(r, f) for _, r, _ in self.jobs for f in r.checks or ()]

    def run(self) -> list[tuple[PortResult, Finding]]:
        """Do them all."""
        self.doing = "checking"
        self._changed()
        places = {d.address: threading.Semaphore(2) for d in self.devices}

        def one_port(address: str, r: PortResult, checks: list[Check]) -> None:
            found: list[Finding] = []
            with places[address]:
                for c in checks:
                    if self._stop.is_set():
                        raise CancelledError("stopped")
                    try:
                        got = c.visit(self._visit(address, r, self.timeout, self._turn))
                    except CancelledError:
                        raise
                    except OSError:                                  # it hung up: nothing was seen
                        continue
                    except Exception as e:                           # noqa: BLE001 - somebody's check
                        with self._lock:
                            self.problems.append(f"{c.name} on {address} port {r.port}: {getattr(e, 'message', '') or f'{type(e).__name__}: {e}'}")
                        continue
                    if got is not None:
                        found.append(got)
            r.checks = sorted(found, key=lambda f: SEVERITIES.index(f.severity))
        if self.jobs:
            pool = ThreadPoolExecutor(16, thread_name_prefix="checks")
            try:
                jobs = [pool.submit(one_port, *job) for job in self.jobs]
                for n, job in enumerate(as_completed(jobs), 1):
                    if job.exception() is not None and not isinstance(job.exception(), CancelledError):
                        raise job.exception()                        # type: ignore[misc]
                    self.progress = 0.99 * n / len(jobs)
                    self._changed()
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
        self.finished = not self._stop.is_set()
        self.doing, self.progress = "done" if self.finished else "stopped", 1.0
        self._changed()
        return self.found
