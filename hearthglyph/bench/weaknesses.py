"""Published weaknesses in the versions a scan finds, looked up in a list that comes with hearthglyph.

::

    known = load_weaknesses()
    report = known.look_up(Product("Apache", "2.4.49", cpe="apache:http_server"))
    print(report.text)                                # 58 published weaknesses, 7 used by attackers
    for w in report.found:                            # those used by attackers first, then the most serious
        print(w.cve, w.severity, w.sure, w.text)

Nothing is sent to the device: only the version it gave is compared. So this never says that a device can be broken
into, nor that it's safe. Each :class:`Weakness` is ``likely`` (the version is one the list names) or ``unsure`` (it can't
be told from here), and says ``why``. Linux makers often fix a weakness without changing the version, so anything on one is
``unsure``, with a way to check on that computer.

The list is ``weaknesses.json`` beside this file, made by ``scripts/make_weaknesses.py`` from the CVE records in the US
National Vulnerability Database, and CISA's list of those attackers are known to use. It covers the products that
:mod:`hearthglyph.bench.services` can name. :func:`fetch_weaknesses` gets a newer one.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import urllib.request
from dataclasses import dataclass, field
from functools import cmp_to_key
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError, StorageError
from .decoders import _clean
from .ports import PortResult
from .services import Product

__all__ = ["load_weaknesses", "fetch_weaknesses", "WeaknessList", "Report", "Weakness", "WeaknessError", "compare_versions",
           "in_range", "fixes_quietly", "REACH", "NOTICE", "LIST_URL", "OLD_DAYS"]

#: Where :func:`fetch_weaknesses` gets a newer list
LIST_URL = "https://raw.githubusercontent.com/EthicSyber/hearthglyph/main/hearthglyph/bench/weaknesses.json"
#: Who could use a weakness, by the letter the list gives
REACH = {"N": "anyone who can reach it, without a login", "L": "someone with a login",
         "U": "someone who gets a person to open or do something", "I": "someone already on that computer", "": "not said"}
#: What the National Vulnerability Database asks programs like this one to say
NOTICE = "This product uses the NVD API but is not endorsed or certified by the NVD."
#: After this many days, a list is called old
OLD_DAYS = 30
_FILE = Path(__file__).with_name("weaknesses.json")
_MOST = 20_000_000                                    # bytes of a list that's fetched
_APP = "hearthglyph"
_SYSTEMS = re.compile(r"linux(?! kernel)|windows|mac ?os|bsd|solaris|aix|hp-ux|fedora|android|ubuntu|debian|suse", re.I)
# Programs whose records cover the tools people run as well as the service: when a line is about only the tools
_TOOLS = {"openbsd:openssh": re.compile(r"^(?!.*\bsshd|.*sftp-server|.*ssh-keysign)(?:.*\b(?:scp|sftp|ssh-(?:agent|add|keygen|keyscan))\b"
                                        r"|.*\b(?:In |^)ssh in OpenSSH|.*(?:client side|AddKeysToAgent|VerifyHostKeyDNS))", re.I),
          "dropbear_ssh_project:dropbear_ssh": re.compile(r"\bdbclient\b|client-side", re.I)}
_CVE = re.compile(r"^CVE-\d{4}-\d{4,}$")
_DATE = re.compile(r"^\d{4}-\d\d-\d\d$")


class WeaknessError(HearthValueError):
    """A list of weaknesses that can't be used or fetched."""


# ------------------------------------------------------------------------ versions
_EARLY = {"dev": 0, "alpha": 1, "a": 1, "beta": 2, "b": 2, "milestone": 3, "m": 3, "pre": 4, "preview": 4, "rc": 5, "cr": 5}


def _version(text: str) -> tuple[list[int], tuple[tuple[int, int, str], ...]]:
    text = text.strip().lower().lstrip("v")
    head = re.match(r"\d+(?:\.\d+)*", text)
    numbers = [int(n) for n in head.group().split(".")] if head else []
    rest = []
    tokens = re.findall(r"\d+|[a-z]+", text[head.end():] if head else text)
    for i, t in enumerate(tokens):
        if t.isdigit():
            rest.append((3, int(t), ""))
        elif t in _EARLY and (len(t) > 1 or i + 1 < len(tokens)):       # 1.0b is a letter release; 1.0b2 is a beta
            rest.append((0, _EARLY[t], ""))
        else:
            rest.append((2, 0, t))
    return numbers, (*rest, (1, 0, ""))


def compare_versions(a: str, b: str) -> int:
    """Which of two versions is later: below 0 if ``a`` is earlier, 0 if they're the same, above 0 if it's later.
    ``1.0.1`` comes before ``1.0.1g``, and ``2.0rc1`` before ``2.0``, which is the same as ``2.0.0``."""
    (na, ra), (nb, rb) = _version(a), _version(b)
    size = max(len(na), len(nb))
    ka, kb = (na + [0] * (size - len(na)), ra), (nb + [0] * (size - len(nb)), rb)
    return (ka > kb) - (ka < kb)


def _limits(text: str) -> list[tuple[str, str]]:
    """``>=2.4.0 <2.4.51`` as [(">=", "2.4.0"), ("<", "2.4.51")]; a version on its own is ``=``."""
    return [(m.group(1) or "=", m.group(2)) for m in re.finditer(r"(>=|<=|<|>|=)?([^\s<>=]+)", text)]


_HOLDS: dict[str, Callable[[int], bool]] = {"<": lambda c: c < 0, "<=": lambda c: c <= 0, ">": lambda c: c > 0,
                                            ">=": lambda c: c >= 0, "=": lambda c: c == 0}


def in_range(version: str, text: str) -> "bool | None":
    """Whether a version is in a range written like ``>=2.4.0 <2.4.51`` (``*`` is every version). None if it can't be
    told, because the version is cut short: ``2.4`` could be 2.4.1 or 2.4.60."""
    sure = True
    if text == "*":
        return True
    for sign, limit in _limits(text):
        mine = version
        if re.search(r"\dp\d+$", mine) and not re.search(r"\dp\d+$", limit):
            mine = re.sub(r"p\d+$", "", mine)                            # OpenSSH 9.6p1 is the portable 9.6
        ours, theirs = _version(mine)[0], _version(limit)[0]
        if _HOLDS[sign](compare_versions(mine, limit)):
            if sign in ("<", "<=") and _short(ours, theirs):
                sure = False
        elif sign in (">", ">=", "=") and _short(ours, theirs):                       # it may be later than it says
            sure = False
        else:
            return False
    return True if sure else None


def _short(ours: list[int], theirs: list[int]) -> bool:
    return len(ours) < len(theirs) and theirs[:len(ours)] == ours and any(theirs[len(ours):])


# -------------------------------------------------------------------- Linux makers
@dataclass(frozen=True)
class _Maker:
    name: str
    look: str                                         # what to run on that computer
    page: str                                         # where it says what's fixed, for one CVE


_APT = "sudo apt update && apt list --upgradable"
_MAKERS = [
    (r"ubuntu", _Maker("Ubuntu", _APT, "https://ubuntu.com/security/{}")),
    (r"raspbian|raspberry", _Maker("Raspberry Pi OS", _APT, "https://security-tracker.debian.org/tracker/{}")),
    (r"debian|\bdeb\d|\+deb", _Maker("Debian", _APT, "https://security-tracker.debian.org/tracker/{}")),
    (r"red ?hat|rhel|\.el\d", _Maker("Red Hat", "sudo dnf check-update", "https://access.redhat.com/security/cve/{}")),
    (r"centos|rocky|alma", _Maker("CentOS, Rocky or Alma Linux", "sudo dnf check-update", "https://access.redhat.com/security/cve/{}")),
    (r"fedora|\.fc\d", _Maker("Fedora", "sudo dnf check-update", "")),
    (r"amazon|amzn", _Maker("Amazon Linux", "sudo dnf check-update", "https://explore.alas.aws.amazon.com/{}.html")),
    (r"suse", _Maker("SUSE", "sudo zypper list-updates", "https://www.suse.com/security/cve/{}.html")),
]


def _maker(system: str) -> "_Maker | None":
    if re.search(r"maria~|sury", system, re.I):                          # the program's own packages, which do change the number
        return None
    return next((m for pattern, m in _MAKERS if re.search(pattern, system, re.I)), None)


def fixes_quietly(system: str) -> str:
    """The Linux maker a service's ``system`` names (``Ubuntu`` for ``Ubuntu-3ubuntu13.5``), if it's one that fixes
    weaknesses without changing the version. Otherwise empty."""
    m = _maker(system)
    return m.name if m else ""


# ------------------------------------------------------------------ what was found
@dataclass
class Weakness:
    """One published weakness: its ``cve`` number, ``score`` out of 10 (None if nobody has given one), who can use it
    (``reach``, a key of :data:`REACH`) and what it is. ``exploited`` is the day CISA listed it as used by attackers (empty
    if it isn't), and ``ransomware`` whether ransomware is known to. ``fixed`` is the version that fixes it, or else ``last`` is the
    last one known to have it; both are empty if the list doesn't say.
    ``sure`` is ``likely`` or ``unsure``, and ``why`` says what stands in the way."""
    cve: str
    score: float | None = None
    reach: str = ""
    text: str = ""
    exploited: str = ""
    ransomware: bool = False
    fixed: str = ""
    last: str = ""
    sure: str = "likely"
    why: str = ""

    @property
    def severity(self) -> str:
        """``critical``, ``high``, ``medium`` or ``low``, by the usual limits (9, 7 and 4); ``not scored`` without one."""
        if self.score is None:
            return "not scored"
        return "critical" if self.score >= 9 else "high" if self.score >= 7 else "medium" if self.score >= 4 else "low"

    @property
    def link(self) -> str:
        return f"https://nvd.nist.gov/vuln/detail/{self.cve}"

    def to_dict(self) -> dict[str, Any]:
        return {"cve": self.cve, "score": self.score, "severity": self.severity, "reach": self.reach, "text": self.text,
                "exploited": self.exploited, "ransomware": self.ransomware, "fixed": self.fixed, "last": self.last, "sure": self.sure, "why": self.why,
                "link": self.link}


def _latest(versions: Sequence[str]) -> str:
    return max(versions, key=cmp_to_key(compare_versions), default="")


def _early(version: str) -> bool:
    return any(kind == 0 for kind, _, _ in _version(version)[1])


@dataclass
class Report:
    """What the list of ``date`` has for a ``product``: the weaknesses ``found``: the likely
    ones first, and among those the ones attackers use, then the most serious. ``problem`` says why it couldn't
    be looked up, if it couldn't; ``maker`` is the Linux maker that may have fixed them already, ``look``
    what to run on that computer to see, and ``page`` its page about a weakness (put the number in with ``format``). ``age`` says how
    old the list is."""
    product: Product
    date: str = ""
    found: list[Weakness] = field(default_factory=list)
    problem: str = ""
    maker: str = ""
    look: str = ""
    page: str = ""
    age: str = ""

    @property
    def likely(self) -> list[Weakness]:
        return [w for w in self.found if w.sure == "likely"]

    @property
    def exploited(self) -> list[Weakness]:
        return [w for w in self.found if w.exploited]

    @property
    def update_to(self) -> str:
        """What to update to, for every fix the list knows of: ``2.4.51 or later``, or ``something later than 2.4.71`` if
        that's the last one known to have a weakness. Empty if the list gives no fixes."""
        rows = self.likely or self.found
        fixed = _latest([w.fixed for w in rows if w.fixed and not _early(w.fixed)] or [w.fixed for w in rows if w.fixed])
        last = _latest([w.last for w in rows if w.last])
        if last and (not fixed or compare_versions(last, fixed) >= 0):
            return f"something later than {last}"
        return f"{fixed} or later" if fixed else ""

    @property
    def text(self) -> str:
        """In a few words, such as ``9 published weaknesses, 3 serious, 1 used by attackers`` (serious is a score of 7 or
        more). Never that it's safe."""
        if self.problem:
            return self.problem
        if not self.found:
            return f"nothing in the list of {self.date}"
        rows = self.likely or self.found
        n, used, more = len(rows), sum(bool(w.exploited) for w in rows), len(self.found) - len(rows)
        kind = "published" if self.likely else "possible"
        serious = sum((w.score or 0) >= 7 for w in rows)
        return (f"{n} {kind} weakness{'es' if n != 1 else ''}" + (f", {serious} serious" if serious else "") + (f", {used} used by attackers" if used else "")
                + (f", and {more} that may not apply" if more else ""))

    @property
    def advice(self) -> str:
        """What to do about it, in a sentence or two."""
        if self.problem or not self.found:
            return "That isn't proof that it's safe." if not self.problem else ""
        if self.maker:
            return (f"{self.maker} often fixes these without changing the version. On that computer, run: {self.look}\n"
                    "If nothing is waiting there, it has every fix released for it, as long as that version of the system is still looked after.")
        said = f"Update to {self.update_to}." if self.update_to else "Look for an update from its maker."
        if not self.likely:
            return f"It can't be told from here whether these apply. {said}"
        return said + " The version is only what it says about itself, so check it on that computer."

    def to_dict(self) -> dict[str, Any]:
        return {"product": self.product.to_dict(), "list": self.date, "problem": self.problem, "maker": self.maker, "look": self.look,
                "update_to": self.update_to, "found": [w.to_dict() for w in self.found]}


# ------------------------------------------------------------------------ the list
class WeaknessList:
    """A list of published weaknesses, of a ``date`` (such as ``2026-12-29``). :func:`load_weaknesses` reads one.

    :param data: the list as JSON gives it: ``date``, ``products`` (rows by ``maker:product``) and ``exploited``
    :raises WeaknessError: it isn't such a list
    """

    def __init__(self, data: Any, where: str = "the list"):
        def wrong(what: str) -> WeaknessError:
            return WeaknessError(f"{where} isn't a list of weaknesses: {what}")
        if not isinstance(data, dict) or data.get("format") != 1:
            raise wrong("it has another format")
        self.date: str = data.get("date", "")
        self.exploited: dict[str, str] = data.get("exploited", {})
        self.products: dict[str, list[list[Any]]] = data.get("products", {})
        if not isinstance(self.date, str) or not _DATE.match(self.date):
            raise wrong("it has no date")
        try:
            self.day = _dt.date.fromisoformat(self.date)
        except ValueError:
            raise wrong("its date is wrong") from None
        if not isinstance(self.products, dict) or not isinstance(self.exploited, dict) or not all(
                isinstance(v, str) for v in self.exploited.values()):
            raise wrong("its parts are mixed up")
        for name, rows in self.products.items():
            for row in rows if isinstance(rows, list) else [None]:
                if not (isinstance(row, list) and len(row) == 7 and all(isinstance(row[i], str) for i in (0, 1, 3, 4, 5, 6))
                        and _CVE.match(row[0]) and (row[2] is None or type(row[2]) in (int, float)) and row[3] in REACH):
                    raise wrong(f"a line under {name!r:.60} is wrong")

    def __len__(self) -> int:
        return len({row[0] for rows in self.products.values() for row in rows})

    def age(self, today: "_dt.date | None" = None) -> int:
        """How many days old it is."""
        return max(0, ((today or _dt.date.today()) - self.day).days)

    @property
    def when(self) -> str:
        """How old it is, in words."""
        days = self.age()
        return f"list of {self.date}, " + ("today's" if days == 0 else f"{days} day{'s' if days != 1 else ''} old")

    @property
    def text(self) -> str:
        """How old it is, in words, and what to do if it's old."""
        return self.when + (": hearthglyph scan --update gets a newer one" if self.age() > OLD_DAYS else "")

    def look_up(self, product: Product, system: str = "") -> Report:
        """What's published about a product. ``system`` is what else is known of the computer it's on, such as what
        another of its services said."""
        report = Report(product, self.date, age=self.text)
        rows = self.products.get(product.cpe)
        if rows is None:
            report.problem = "not in the list of weaknesses"
            return report
        if not _version(product.version)[0]:
            report.problem = "it doesn't give its version, so its weaknesses can't be looked up"
            return report
        maker = _maker(product.system)
        said = "it's from {}, which often fixes these without changing the version"
        if maker is None and not product.system:
            maker = _maker(system)
            said = "that computer seems to run {}, which often fixes these without changing the version"
        if maker is not None:
            report.maker, report.look, report.page = maker.name, maker.look, maker.page
        windows = "windows" in f"{product.system} {'' if maker else system}".lower()
        found: dict[str, Weakness] = {}
        for cve, ranges, score, reach, text, only, disputed in rows:
            held: "bool | None" = False
            fixed, last = [], []
            for r in ranges.split("|"):
                got = in_range(product.version, r)
                if got is False:
                    continue
                held = held or got
                for sign, v in _limits(r) if r != "*" else ():
                    if sign == "=":                                      # a list of versions: the last of the same branch
                        branch = _version(v)[0][:2]
                        last += [o for o in ranges.split("|") if o[0] not in "<>" and _version(o)[0][:2] == branch]
                    elif sign[0] == "<":
                        (fixed if sign == "<" else last).append(v)
            if held is False:
                continue
            others = [o for o in only.split(", ") if o]
            if others and (maker is not None or windows) and all(_SYSTEMS.search(o) for o in others):
                if not any("windows" in o if windows else _maker(o) == maker for o in others):
                    continue                                             # only on another system
                others = []
            why = ""
            if maker is not None:
                why = said.format(maker.name)
            elif ranges == "*":
                why = "the list doesn't say which versions have it"
            elif held is None:
                why = "it gives only part of its version"
            elif others:
                why = "only together with " + " or ".join(others[:3]) + (" and others" if len(others) > 3 else "")
            elif product.cpe in _TOOLS and _TOOLS[product.cpe].search(text):
                why = "it's in a tool that comes with it for connecting to others, not in what answered here"
            elif disputed:
                why = "its maker disputes that it's a weakness"
            used = self.exploited.get(cve, "")
            w = Weakness(cve, score, reach, _clean(text), _clean(used[:10]), used.endswith("!"), _clean(_latest(fixed)),
                         "" if fixed else _clean(_latest(last)), "unsure" if why else "likely", _clean(why))
            if cve not in found or (found[cve].why and not w.why):
                found[cve] = w
        report.found = sorted(found.values(), key=lambda w: (w.sure != "likely", not w.exploited, -(w.score or 0), [-int(n) for n in w.cve[4:].split("-")]))
        return report

    def check(self, results: Sequence[PortResult]) -> None:
        """Look up what was found on a device's ports, and put it in each one's ``weak``. What one service says of the system
        is taken into account for the others."""
        said = [p.system for r in results if r.found is not None for p in r.found.products if p.system]
        said += [r.found.runs for r in results if r.found is not None and r.found.runs]
        system = next((s for s in said if _maker(s)), next(iter(said), ""))
        for r in results:
            if r.found is not None and r.found.products:
                beside = next((p.system for p in r.found.products if _maker(p.system)), system)
                r.weak = [self.look_up(p, beside) for p in r.found.products if p.cpe]

    def named(self, text: str, names: Iterable[tuple[str, str]]) -> Product:
        """A product from what someone typed, such as ``apache 2.4.49`` or ``openssh 9.6p1 Ubuntu``. ``names`` are the pairs of
        name and ``maker:product`` to choose from (see :attr:`hearthglyph.bench.services.Book.products`).

        :raises WeaknessError: no product goes by that name
        """
        m = re.match(r"\s*(.*?)(?:[\s/]+v?(\d\S*)(?:\s+(.*))?)?\s*$", text)
        name, version, system = (g or "" for g in m.groups()) if m else ("", "", "")
        by = {n.lower(): (n, cpe) for n, cpe in names if cpe in self.products}
        if name.lower() not in by:
            raise WeaknessError(f"no product called {name!r} in the list", hint="it has " + ", ".join(sorted(n for n, _ in by.values())))
        n, cpe = by[name.lower()]
        return Product(n, version, system.strip("()"), cpe)


def _fetched() -> Path:
    from ..term.store import data_dir
    return data_dir(_APP, create=False) / "weaknesses.json"


def _read(path: Path) -> WeaknessList:
    try:
        return WeaknessList(json.loads(path.read_text(encoding="utf-8")), path.name)
    except OSError as e:
        raise StorageError(f"couldn't read {path}: {e.strerror or e}") from e
    except (ValueError, RecursionError) as e:
        if isinstance(e, HearthValueError):
            raise
        raise WeaknessError(f"{path.name} isn't valid JSON") from None


def load_weaknesses(path: "str | Path | None" = None) -> WeaknessList:
    """The list of weaknesses: the one at ``path``, or the newer of the one that came with hearthglyph and the one
    :func:`fetch_weaknesses` saved.

    :raises WeaknessError: it isn't a list of weaknesses
    :raises StorageError: it can't be read
    """
    if path is not None:
        return _read(Path(path))
    ours = _read(_FILE)
    try:
        theirs = _read(_fetched())
    except (HearthValueError, StorageError, OSError):
        return ours                                                      # none there, or it's damaged
    return theirs if theirs.day > ours.day else ours


def _download(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "hearthglyph"}), timeout=30) as r:
        return r.read(_MOST + 1)


def fetch_weaknesses(url: str = LIST_URL, get: "Callable[[str], bytes] | None" = None) -> WeaknessList:
    """Get the latest list and keep it for next time. The whole list is fetched, so nobody learns what you looked up. If
    what you have is as new, that's what comes back.

    :param get: what downloads it (tests pass their own)
    :raises WeaknessError: it couldn't be fetched, or isn't a list of weaknesses
    """
    from ..term.store import data_dir
    if not url.startswith("https://"):
        raise WeaknessError("the list is only fetched over https")
    try:
        data = (get or _download)(url)
    except (OSError, ValueError) as e:
        raise WeaknessError(f"couldn't fetch the list: {getattr(e, 'reason', None) or e}") from e
    if len(data) > _MOST:
        raise WeaknessError("couldn't fetch the list: it's far too big")
    try:
        new = WeaknessList(json.loads(data.decode("utf-8")), "what came back")
    except HearthValueError:
        raise
    except (ValueError, RecursionError):
        raise WeaknessError("what came back isn't a list of weaknesses") from None
    have = load_weaknesses()
    if new.day <= have.day:
        return have
    path = data_dir(_APP) / "weaknesses.json"
    part = path.with_suffix(".part")
    try:
        part.write_bytes(data)
        part.replace(path)
    except OSError as e:
        raise WeaknessError(f"couldn't save the list: {e.strerror or e}") from e
    return new
