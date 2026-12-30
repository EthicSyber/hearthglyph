"""Would this be allowed? A connection held up against a firewall's rules, to see which one decides. Nothing is sent.

::

    asked = parse_connection("in tcp 22 from 192.168.1.50")
    for wall in read_firewalls():
        answer = decide(wall, asked)
        print(answer.verdict, answer.text)      # allow, block, refuse, ask, or "" for "it depends"

It answers for the first packet of a new connection: replies to one that was let through are normally let through too.
Whatever isn't known (you didn't say which program, or a rule has a part that can't be weighed here) is never guessed at.
The answer is then "it depends", and :attr:`Answer.ways` says on what.
"""
from __future__ import annotations

import ipaddress
import ntpath
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from functools import lru_cache
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from .firewall import Chain, Firewall, Profile, Rule
from .ports import SERVICES, Listening, listening
from .scan import local_networks

__all__ = ["decide", "decide_all", "overall", "parse_connection", "Connection", "Answer", "Way", "Here", "this_computer", "fits", "YES_NO"]

#: What each verdict means for the connection.
YES_NO = {"allow": "Yes, it would be let through.", "block": "No, it would be blocked without a word.",
          "refuse": "No, it would be turned away.", "ask": "You would be asked.", "": "It depends."}
_ICMP = {"echo-reply": 0, "echorep": 0, "destination-unreachable": 3, "unreach": 3, "echo-request": 8, "echoreq": 8, "time-exceeded": 11,
         "timex": 11, "parameter-problem": 12}
_ICMP6 = {"destination-unreachable": 1, "packet-too-big": 2, "time-exceeded": 3, "parameter-problem": 4, "echo-request": 128, "echoreq": 128,
          "echo-reply": 129, "echorep": 129, "nd-router-solicit": 133, "nd-router-advert": 134, "nd-neighbor-solicit": 135, "nd-neighbor-advert": 136}
_WORD_PORTS = {"rpc-epmap": 135, "mdns": 5353}                         # Windows' words for ports that never change
_HANDED_OUT = ("iptlsin", "iphttpsin", "teredo")                       # tunnels, which don't take a port that's another service's
_TAKEN = {500, 1900, 4500, 5353, 5355} | {p for p in SERVICES if p < 1024 and p != 443}
_WINDOWS_OWN = re.compile(r"(system|((c:)?/windows/system32/)?(svchost|services|wininit|winlogon|lsass|spoolsv|csrss|smss)\.exe)", re.I)
_MOST_WAYS = 2000


@dataclass
class Connection:
    """A connection to ask about. What's left empty isn't known.

    ``direction`` is ``in``, ``out`` or ``forward`` (passing through this computer), ``proto`` is ``tcp``, ``udp``, ``icmp`` (a
    ping) or another name, ``program`` a path or just a file name, ``services`` the Windows services in it, ``network`` the kind of
    network on Windows (``private``...), and ``interface`` where it comes in, or leaves if it's going out."""
    direction: str = "in"
    proto: str = "tcp"
    dport: int | None = None
    source: str = ""
    destination: str = ""
    sport: int | None = None
    program: str = ""
    services: tuple[str, ...] | None = None
    network: str = ""
    interface: str = ""

    @property
    def version(self) -> int:
        """4 or 6, from its addresses. It's taken to be IPv4 if there are none."""
        return ipaddress.ip_address(self.source or self.destination or "0.0.0.0").version

    @property
    def loopback(self) -> bool:
        """Whether it never leaves this computer."""
        return any(a and ipaddress.ip_address(a).is_loopback for a in (self.source, self.destination))

    @property
    def text(self) -> str:
        """The connection in plain words."""
        out = [{"in": "coming in", "out": "going out", "forward": "passing through"}[self.direction]]
        out.append("a ping" if self.proto == "icmp" else self.proto.upper())
        for word, address, port in (("from", self.source, self.sport), ("to", self.destination, self.dport)):
            where = " ".join(x for x in (address, f"port {port}" if port is not None else "") if x)
            out.append(f"{word} {where}" if where else "")
        out.append(f"on {self.interface}" if self.interface else "")
        out.append(f"on a {self.network} network" if self.network else "")
        out.append(f"for {self.program}" if self.program else "")
        return " ".join(x for x in out if x)


@dataclass
class Way:
    """One way it could go: the ``verdict``, the ``rule`` that gives it (None if no rule fits and the default counts), and what
    would have to be so (``needs``; empty if it's certain, or is what's left when nothing before it was so). ``step`` names the
    chain, if there are several it has to get through."""
    verdict: str
    rule: Rule | None = None
    needs: tuple[str, ...] = ()
    why: str = ""
    step: str = ""

    @property
    def text(self) -> str:
        """In plain words."""
        does = {"allow": "let through", "block": "blocked", "refuse": "turned away", "ask": "you'd be asked"}.get(self.verdict, "can't tell")
        r = self.rule
        because = self.why
        if r is not None:                                              # what's said already isn't said twice
            because = r.text if not r.name else r.name if r.program and self.needs else f"{r.name}: {r.text}"
            if self.needs == (f"the program is {r.program}",) and because == f"{r.action} {r.direction} for {r.program}":
                because = ""
        return (f"{self.step}: " if self.step else "") + does + (f" if {', and '.join(self.needs)}" if self.needs else "") + (f" ({because})" if because else "")

    def to_dict(self) -> dict[str, Any]:
        return {"verdict": self.verdict, "needs": list(self.needs), "why": self.why, "step": self.step, "rule": self.rule.to_dict() if self.rule is not None else None}


def _by_program(w: Way) -> tuple[str, str, tuple[str, ...]]:
    """If a way depends on nothing but which program it is: what kind of program, its short name, and the kind of network."""
    always = tuple(n for n in w.needs if n.startswith("it's on a "))
    needs = [n for n in w.needs if n not in always]
    r = w.rule
    if r is None or not needs:
        return "", "", ()
    if r.program and needs[0] == f"the program is {r.program}":
        name = re.split(r"[\\/]", r.program.rstrip("\\/"))[-1]
        if len(needs) == 1:
            return "the program", name, always
        if needs[1:] == [f"it's for the service {r.service}"]:
            return "the Windows service", r.service, always
    if needs[0].startswith("the store app is ") and all(n.startswith("the user is ") for n in needs[1:]):
        return "the store app", needs[0].split()[-1].split("_")[0], always
    return "", "", ()


@dataclass
class Answer:
    """What a firewall would do. ``verdict`` is ``allow``, ``block``, ``refuse``, ``ask``, or empty if it depends. ``ways`` holds what
    decides: one if it's certain, and otherwise each way it could go, looked at in that order."""
    wall: str
    verdict: str
    ways: list[Way] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """The answer, and why if it's certain."""
        if self.verdict and self.ways:
            way = self.ways[-1]
            return f"{YES_NO[self.verdict]} {way.rule.text if way.rule is not None else way.why}".strip()
        return YES_NO[self.verdict] + (f" {self.ways[0].why}" if len(self.ways) == 1 and self.ways[0].why else "")

    def outline(self, most: int = 14) -> list[tuple[str, str]]:
        """Each way it could go, if it isn't certain, as its verdict and plain words. Rules that differ only in their program
        share a line, and if there are more than ``most`` lines, the last but one says how many were left out."""
        if self.verdict or len(self.ways) < 2:
            return []
        groups: list[tuple[Way, str, tuple[str, ...], list[str]]] = []
        at: dict[Any, list[str]] = {}
        last = None
        for w in self.ways:
            if last != (w.verdict, w.step):                            # only what's next to each other: their order counts
                at, last = {}, (w.verdict, w.step)
            kind, name, always = _by_program(w)
            if kind and (kind, always) in at:
                at[kind, always].append(name)
                continue
            names = at[kind, always] = [name]
            groups.append((w, kind, always, names))
        out = []
        for w, kind, always, got in groups:
            if len(got) > 1:
                names = list(dict.fromkeys(got))
                shown = ", ".join(names[:12]) + (f" and {len(names) - 12} more" if len(names) > 12 else "")
                is_one = f"{kind} is {'one with a rule of its own' if len(names) > 1 else 'this one'}: {shown}"
                w = replace(w, rule=None, why="", needs=(*always, is_one))
            out.append((w.verdict, w.text))
        if len(out) > most > 2:
            left = len(out) - most + 1
            out = [*out[:most - 2], ("", f"and {left} more ways, which --format json has"), out[-1]]
        return out

    def to_dict(self) -> dict[str, Any]:
        return {"firewall": self.wall, "verdict": self.verdict, "text": self.text, "ways": [w.to_dict() for w in self.ways], "notes": self.notes}


@dataclass
class Here:
    """What's known about this computer that the rules depend on: the ``networks`` it's on, and which ports are
    ``listening``. ``look`` gives a program's path and the Windows services in it, by its process id."""
    networks: tuple[Any, ...] | None = None
    listening: Sequence[Listening] | None = None
    look: Callable[[int], "tuple[str, tuple[str, ...] | None]"] | None = None

    def fill(self, c: Connection) -> tuple[Connection, list[str]]:
        """The connection with its program filled in, if you didn't say and a program here is listening on its port."""
        if self.listening is None or c.direction != "in" or c.program or c.dport is None or c.proto not in ("tcp", "udp"):
            return c, []
        want = c.proto + ("6" if c.version == 6 else "")
        there = [p for p in self.listening if p.port == c.dport and p.proto.startswith(c.proto) and (p.proto == want or p.address == "::")]
        if not there:
            return c, [f"No program was seen listening on {c.proto} port {c.dport}, so even if it's let through, nothing may answer."]
        names = {p.process for p in there}
        first = next((p for p in there if p.pid), there[0])
        if len(names) > 1 or not first.process:
            return c, []
        path, services = self.look(first.pid) if self.look is not None and first.pid else ("", None)
        note = f"{path or first.process} is listening there, so that's the program asked about."
        if all(p.reach == "this computer only" for p in there) and not c.loopback:
            note += " It only listens to this computer, so nobody else can reach it whatever the firewall says."
        return replace(c, program=path or first.process, services=services), [note]


def _program(pid: int) -> tuple[str, tuple[str, ...] | None]:
    """A running program's path, and the Windows services in it."""
    try:
        if sys.platform.startswith("linux"):
            return os.readlink(f"/proc/{pid}/exe"), None
        if sys.platform == "win32":
            return _windows_program(pid), _all_services().get(pid)
        done = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        path = done.stdout.strip()
        return path if path.startswith("/") else "", None
    except (OSError, subprocess.SubprocessError, AttributeError):
        return "", None


def _windows_program(pid: int) -> str:
    if pid == 4:
        return "System"
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)            # type: ignore[attr-defined]
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    handle = kernel.OpenProcess(0x1000, False, pid)                    # only enough to ask its name
    if not handle:
        return ""
    try:
        room, size = ctypes.create_unicode_buffer(4096), wintypes.DWORD(4096)
        return room.value if kernel.QueryFullProcessImageNameW(handle, 0, room, ctypes.byref(size)) else ""
    finally:
        kernel.CloseHandle(handle)


def _parse_services(text: str) -> dict[int, tuple[str, ...]]:
    """What ``tasklist /svc /fo csv /nh`` prints: the services in each program, by its process id."""
    rows = [line.strip().strip('"').split('","') for line in text.splitlines()]
    said = {int(r[1]): r[2].strip() for r in rows if len(r) == 3 and r[1].isdigit()}
    none = {"N/A", "", said.get(0, ""), said.get(4, "")}               # the system itself has none, which tells what that's called here
    return {pid: () if text in none else tuple(x.strip() for x in text.split(",")) for pid, text in said.items()}


def _all_services() -> dict[int, tuple[str, ...]]:
    try:
        done = subprocess.run(["tasklist", "/svc", "/fo", "csv", "/nh"], capture_output=True, text=True, encoding="locale", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return {}
    return _parse_services(done.stdout)


def this_computer() -> Here:
    """What :func:`decide` can use about this computer."""
    services: dict[int, tuple[str, ...]] = {}

    def look(pid: int) -> tuple[str, tuple[str, ...] | None]:
        if sys.platform != "win32":
            return _program(pid)
        if not services:                                               # one slow question for all of them, not one each
            services.update(_all_services())
        try:
            return _windows_program(pid), services.get(pid)
        except (OSError, AttributeError):
            return "", services.get(pid)
    return Here(tuple(n.network for n in local_networks()), listening(), look)


# ------------------------------------------------------------------- the question
_PORTS = {name.split()[0]: port for port, name in reversed(SERVICES.items())}


def parse_connection(text: str) -> Connection:
    """Read a connection from words: ``in tcp 22 from 192.168.1.50``, ``out udp 53 to 1.1.1.1``, ``in ping``, ``through tcp 80 from 10.0.0.2 to
    10.9.0.4``, ``in tcp 445 on public``, ``in tcp 8000 for python.exe``. It's ``in`` and ``tcp`` unless you say. Addresses can have
    a port of their own (``from 10.0.0.2 port 53``), and ``by eth0`` names an interface.

    :raises HearthValueError: something in it can't be read
    """
    hint = 'like "in tcp 22 from 192.168.1.50", "out udp 53 to 1.1.1.1" or "in ping"'
    c = Connection()
    words = text.split()
    if not words:
        raise HearthValueError("say which connection", hint=hint)
    side = "dport"

    def port(word: str) -> int:
        n = int(word) if word.isascii() and word.isdigit() else _PORTS.get(word.lower(), 0)
        if not 1 <= n <= 65535:
            raise HearthValueError(f"{word!r} isn't a port", hint=hint)
        return n
    i = 0
    while i < len(words):
        word = words[i].lower()
        i += 1
        if word in ("in", "out"):
            c.direction = word
        elif word in ("through", "forward"):
            c.direction = "forward"
        elif word in ("tcp", "udp"):
            c.proto = word
        elif word in ("ping", "icmp"):
            c.proto = "icmp"
        elif word in ("from", "to", "port", "on", "for", "by", "proto"):
            if i == len(words):
                raise HearthValueError(f"there's nothing after {word!r}", hint=hint)
            value = words[i]
            i += 1
            if word == "port":
                setattr(c, side, port(value))
            elif word == "proto":
                c.proto = value.lower()
            elif word == "on":
                if value.lower() not in ("private", "public", "domain"):
                    raise HearthValueError(f"{value!r} isn't private, public or domain", hint="an interface is by: by en0")
                c.network = value.lower()
            elif word == "by":
                c.interface = value
            elif word == "for":                                        # the rest: a path can have spaces
                c.program = " ".join(words[i - 1:]).strip('"')
                i = len(words)
            else:
                if value.lower() in ("me", "here", "any", "anywhere"):
                    side = "sport" if word == "from" else "dport"
                    continue
                try:
                    address = str(ipaddress.ip_address("127.0.0.1" if value.lower() == "localhost" else value.strip("[]").split("%")[0]))
                except ValueError:
                    raise HearthValueError(f"{value!r} isn't an IP address", hint="a name has to be looked up first: hearthglyph dns NAME") from None
                setattr(c, "source" if word == "from" else "destination", address)
                side = "sport" if word == "from" else "dport"
        else:
            c.dport = port(words[i - 1])
    if c.source and c.destination and ipaddress.ip_address(c.source).version != ipaddress.ip_address(c.destination).version:
        raise HearthValueError("one address is IPv4 and the other is IPv6")
    if c.proto not in ("tcp", "udp"):
        c.dport = c.sport = None
    return c


# ------------------------------------------------------------------ does it fit?
@lru_cache(200_000)
def _network(item: str) -> Any:
    """An address or a network. Lists of thousands are asked about again and again."""
    return ipaddress.ip_network(item, strict=False)


def _any(got: Iterable[bool | None]) -> bool | None:
    """Whether any is True, or None if one may be."""
    unknown = False
    for x in got:
        if x:
            return True
        unknown = unknown or x is None
    return None if unknown else False


class _Fit:
    """Holds a connection up against rules, one firewall's at a time."""

    def __init__(self, wall: Firewall, c: Connection, here: Here):
        self.wall, self.c, self.here = wall, c, here

    def address(self, item: str, address: str, table: str, deep: int = 0) -> bool | None:
        if item in ("any", "*"):
            return True
        ip = ipaddress.ip_address(address) if address else None
        if item.startswith("@"):
            got = self.wall.members(item, table)
            return None if got is None or ip is None or deep > 3 else _any(self.address(x, address, table, deep + 1) for x in got)
        if item.startswith("!") and len(item) > 1:                     # an exception inside a set: rare, and not weighed
            return None
        first, dash, last = item.partition("-")
        try:
            if dash:
                low, high = ipaddress.ip_address(first.strip()), ipaddress.ip_address(last.strip())
                if ip is None:
                    return None
                return ip.version == low.version and int(low) <= int(ip) <= int(high)
            net = _network(item)
        except ValueError:
            return self.word(item, ip)
        if net.prefixlen == 0 and net.version == self.c.version:
            return True
        return None if ip is None else ip in net

    def word(self, item: str, ip: Any) -> bool | None:
        """An address given as a word."""
        if item.lower() == "localsubnet" and ip is not None:
            if ip.is_link_local:
                return True
            if self.here.networks is not None:
                mine = [n for n in self.here.networks if n.version == ip.version]
                if mine or ip.version == 4:                            # IPv6 networks aren't always known
                    return any(ip in n for n in mine)
        return None

    def port(self, item: str, port: int | None) -> bool | None:
        first, dash, last = item.partition("-")
        if first.isdigit() and (not dash or last.isdigit()):
            return None if port is None else int(first) <= port <= int(last if dash else first)
        if port in _TAKEN and item.lower() in _HANDED_OUT:
            return False
        known = _WORD_PORTS.get(item.lower())
        return None if known is None or port is None else port == known

    def proto(self, item: str) -> bool | None:
        want = "icmp6" if self.c.proto == "icmp" and self.c.version == 6 else self.c.proto
        return item.lower() == want or item.lower() in ("any", "ip")

    def interface(self, item: str) -> bool | None:
        mine = self.c.interface
        if not mine:
            loop = re.fullmatch(r"lo\d*", item) is not None
            if self.c.loopback:
                return loop
            return False if loop else None
        return fnmatchcase(mine, item)

    def icmp(self, item: str) -> bool | None:
        if self.c.proto != "icmp":
            return False
        names, ping = (_ICMP6, 128) if self.c.version == 6 else (_ICMP, 8)
        kind = item.split(":")[0]
        if kind == "*":
            return True
        first, dash, last = kind.partition("-")
        if dash and first.isdigit() and last.isdigit():
            return int(first) <= ping <= int(last)
        n = int(kind) if kind.isdigit() else names.get(kind)
        return None if n is None else n == ping

    def program(self, r: Rule) -> bool | None:
        if not r.program:
            return True
        return _same_program(r.program, self.c.program)

    def service(self, r: Rule) -> bool | None:
        if not r.service:
            return True
        got = self.c.services
        if got is None:
            # only some programs hold services: if the rule names one, and it isn't ours, that settles it
            return False if self.program(r) is False else None
        return any(s.lower() == r.service.lower() for s in got)

    def extra(self, text: str) -> bool | None:
        """A part kept in the firewall's own words: a few common ones can be weighed for a new connection."""
        m = re.fullmatch(r"tcp flags (!= )?syn / fin, ?syn, ?rst, ?ack", text)
        if m and self.c.proto == "tcp":                                # the first packet is a SYN and nothing else
            return not m.group(1)
        m = re.fullmatch(r"fib daddr type (local|broadcast|multicast|anycast|unicast)", text)
        if m:
            to = ipaddress.ip_address(self.c.destination) if self.c.destination else None
            many = to is not None and (to.is_multicast or str(to) == "255.255.255.255")
            if m.group(1) == "local" and self.c.direction == "in":
                return None if many else True
            if m.group(1) in ("broadcast", "multicast", "anycast") and not many and self.c.direction == "in":
                return False                                           # a connection to this computer itself
        m = re.fullmatch(r"on (! )?(\S+)", text)                       # pf, for a rule that goes both ways
        if m:
            got = _any(self.interface(x) for x in m.group(2).split(","))
            return got if got is None or not m.group(1) else not got
        if text.startswith("the store app is ") and self.c.program:
            mine = _store_app(self.c.program)
            if mine:
                return mine == text.split()[-1].lower()
            if self.c.services or _WINDOWS_OWN.fullmatch(_path(self.c.program)):      # Windows' own, not an app's. Others can belong to one
                return False
        if text == "any Windows service" and self.c.services is not None:
            return bool(self.c.services)
        return None

    def __call__(self, r: Rule, table: str = "") -> tuple[bool | None, tuple[str, ...]]:
        """Whether a rule fits, and if it isn't known, what that depends on."""
        c = self.c
        if r.action == "unread":
            return None, ("a rule that couldn't be read fits: " + r.raw,)
        if r.direction in ("in", "out", "forward") and r.direction != c.direction and self.wall.kind != "nftables":
            return False, ()
        if r.family and r.family != f"ip{c.version}":
            return False, ()
        needs: list[str] = []
        states = {"new": True, "established": False, "related": False, "invalid": False, "untracked": False}
        came = c.interface if c.direction != "out" else ""
        for name, words, test in (
                ("proto", "the protocol is", self.proto),
                ("source", "it's from", lambda x: self.address(x, c.source, table)),
                ("sport", "it's from port", lambda x: self.port(x, c.sport)),
                ("destination", "it's to", lambda x: self.address(x, c.destination, table)),
                ("dport", "it's to port", lambda x: self.port(x, c.dport)),
                ("came", "it came in by", self.interface if came or c.direction == "in" or c.loopback else lambda x: None),
                ("leaves", "it leaves by", self.interface if c.direction == "out" else lambda x: None),
                ("state", "its state is", states.get),
                ("icmp", "it's ICMP type", self.icmp)):
            values = getattr(r, name)
            if not values:
                continue
            got = _any(test(x) for x in values)
            if name in r.but and got is not None:
                got = not got
            if got is False:
                return False, ()
            if got is None:
                needs.append(f"{words} {r._some(name)}")
        got = self.program(r)
        if got is False:
            return False, ()
        if got is None:
            needs.append(f"the program is {r.program}")
        got = self.service(r)
        if got is False:
            return False, ()
        if got is None:
            needs.append(f"it's for the service {r.service}")
        for text in r.also:
            got = self.extra(text)
            if got is False:
                return False, ()
            if got is None:
                needs.append(text if text.startswith(("the ", "it's ")) else f'“{text}”')
        return (None if needs else True), tuple(needs)


def fits(wall: Firewall, rule: Rule, connection: Connection, here: Here | None = None) -> tuple[bool | None, tuple[str, ...]]:
    """Whether a rule fits a connection: True, False, or None if that isn't known, with what it depends on."""
    table = next((c.table for c in wall.chains if any(x is rule for x in c.rules)), "")
    return _Fit(wall, connection, here or Here())(rule, table)


_FOLDERS = {"systemroot": r"c:\windows", "windir": r"c:\windows", "programfiles": r"c:\program files", "programfiles(x86)": r"c:\program files (x86)",
            "programdata": r"c:\programdata", "systemdrive": "c:"}


def _path(text: str) -> str:
    """A path in one form, with Windows' %names% filled in."""
    if "\\" in text or "%" in text:
        text = re.sub(r"%([^%]+)%", lambda m: os.environ.get(m.group(1)) or _FOLDERS.get(m.group(1).lower(), m.group(0)), text)
        return ntpath.normpath(text).lower().replace("\\", "/")
    return text.rstrip("/")


def _store_app(program: str) -> str:
    """The store app a Windows program belongs to, from its folder, in lower case: ``name_publisher``. Empty if it can't be told."""
    m = re.search(r"/windowsapps/([^/_]+)_[^/]*_([^/_]+)/|/systemapps/([^/]+)/", _path(program))
    return "" if m is None else m.group(3) or f"{m.group(1)}_{m.group(2)}"


def _same_program(rule: str, asked: str) -> bool | None:
    """Whether a rule's program is the one asked about. Either can be just a file name."""
    if not asked:
        return None
    a, b = _path(rule), _path(asked)
    if "/" in a and "/" in b:
        return a == b or b.startswith(a + "/") and a.endswith((".app", ".systemextension"))      # a Mac's apps are folders
    x, y = a.rsplit("/", 1)[-1].lower(), b.rsplit("/", 1)[-1].lower()
    if x == y or x.rsplit(".", 1)[0] == y and x.endswith((".exe", ".app")) or y.rsplit(".", 1)[0] == x and y.endswith((".exe", ".app")):
        return True
    return None if "/" not in b and len(b) >= 9 and x.startswith(y) else False      # lsof cuts names short


# ------------------------------------------------------------------- the answers
_ENDS = ("allow", "block", "refuse", "ask")


def _settle(wall: Firewall, ways: list[Way], notes: list[str]) -> Answer:
    """One answer from every way it could go, in order: the last one is what happens if none before it was so."""
    if len({w.verdict for w in ways}) == 1 and ways[0].verdict:
        last = ways[-1]
        return Answer(wall.name, last.verdict, [replace(last, needs=())], notes)
    return Answer(wall.name, "", ways[:_MOST_WAYS], notes)


def _in_order(fit: _Fit, chain: Chain, chains: dict[tuple[str, str], Chain], needs: tuple[str, ...] = (), deep: int = 0) -> tuple[list[Way], bool]:
    """nftables: the ways a chain could decide, in order, and whether it could get to the end of the chain undecided."""
    ways: list[Way] = []
    left = False                                                       # it may have gone back already
    if deep > 16:
        return [Way("", None, needs, "the rules go round in a circle")], False
    for r in chain.rules:
        got, more = fit(r, chain.table)
        if got is False or r.action == "note":
            continue
        need = needs + more
        if r.action in ("jump", "goto"):
            to = chains.get((chain.table, r.target))
            if to is None:
                ways.append(Way("", r, need, f"the rules in {r.target} aren't here"))
                back = True
            else:
                inside, back = _in_order(fit, to, chains, need, deep + 1)
                ways += inside
            if got and not back:
                return ways, left
            if r.action == "goto" and back:                            # the end of that is the end of this
                if got:
                    return ways, True
                left = True
                needs += (f"not ({' and '.join(more)})",)
        elif r.action == "return":
            if got:
                return ways, True
            left = True                                                # what's below only counts if it didn't
            needs += (f"not ({' and '.join(more)})",)
        else:
            why = {"queue": "a program decides"}.get(r.action, "")
            ways.append(Way(r.action if r.action in _ENDS else "", r, need, why))
            if got:
                return ways, left
    return ways, True


def _nftables(fit: _Fit, notes: list[str]) -> Answer:
    """nftables: the first rule that fits, in each of the chains it goes through. All of them have to let it through."""
    wall, c = fit.wall, fit.c
    chains = {(x.table, x.name): x for x in wall.chains}
    hooks = {"in": ("ingress", "prerouting", "input"), "out": ("output", "postrouting", "egress"),
             "forward": ("ingress", "prerouting", "forward", "postrouting", "egress")}[c.direction]
    fine = ("ip", "inet", "netdev") if c.version == 4 else ("ip6", "inet", "netdev")
    looked = [x for x in wall.chains if x.hook in hooks and x.table.split()[0] in fine]
    looked.sort(key=lambda x: (hooks.index(x.hook), x.priority))
    unsure: list[Answer] = []
    names: list[str] = []
    last: Way | None = None
    for chain in looked:
        ways, end = _in_order(fit, chain, chains)
        if end:
            does = "blocks it" if chain.default == "block" else "lets it through"
            ways.append(Way(chain.default or "allow", None, (), f"No rule in {chain.name} decides, and then it {does}."))
        got = _settle(wall, ways, notes)
        if got.verdict in ("block", "refuse"):
            if all(w.verdict in ("allow", got.verdict) for a in unsure for w in a.ways):
                return got                                             # stopped here, if not before
            unsure.append(got)
            names.append(chain.name)
            break
        if not got.verdict:
            unsure.append(got)
            names.append(chain.name)
        elif last is None or got.ways[-1].rule is not None:
            last = got.ways[-1]
    if len(unsure) > 1:
        notes = [*notes, f"It goes through {' and then '.join(names)}, and each of them has to let it through."]
        return Answer(wall.name, "", [replace(w, step=n) for a, n in zip(unsure, names) for w in a.ways][:_MOST_WAYS], notes)
    if unsure:
        return unsure[0]
    return Answer(wall.name, "allow", [last or Way("allow", None, (), "No rules look at it.")], notes)


def _pf(fit: _Fit, notes: list[str]) -> Answer:
    """pf: the last rule that fits, unless one marked quick comes first."""
    wall = fit.wall
    chains = {x.name: x for x in wall.chains}
    final: list[Way] = []                                              # quick ones that may stop it, in order
    now: list[Way] = [Way("allow", None, (), "No rule fits, and then pf lets it through.")]

    def look(name: str, needs: tuple[str, ...], deep: int) -> bool:
        """Go through a set of rules. True if it's settled for certain."""
        nonlocal now
        for r in chains[name].rules:
            got, more = fit(r)
            if got is False:
                continue
            need = needs + more
            if r.action == "jump":
                if inside(r, name, need, deep):
                    return True
                continue
            way = Way(r.action if r.action in _ENDS else "", r, need)
            if r.quick and not need:
                now = [way]
                return True
            if r.quick:
                final.append(way)
            elif need:
                now = [way, *now]                                      # the later rule counts first
            else:
                now = [way]
        return False

    def inside(r: Rule, name: str, needs: tuple[str, ...], deep: int) -> bool:
        nonlocal now
        base = "" if name == "main" or r.target.startswith("/") else name + "/"
        target = base + r.target.strip("/")
        if target.endswith("/*"):
            folder = target[:-2]
            under = sorted(n for n in chains if n.startswith(folder + "/"))
            known = folder in chains or bool(under)
            go = [n for n in under if "/" not in n[len(folder) + 1:]]
            for n in sorted(set(under) - set(go)):                     # deeper ones: it isn't certain that pf looks there
                if any(x.action != "jump" and fit(x)[0] is not False for x in chains[n].rules):
                    now = [Way("", None, (f"pf looks in {n}",)), *now]
        else:
            known, go = target in chains, [target]
        if not known or deep > 16:
            now = [Way("", r, needs, f"the rules in {target} aren't here"), *now]
            return False
        settled = False
        for n in go:
            settled = look(n, needs, deep + 1) or settled
            if settled:
                return True
        if r.quick and go:                                             # an anchor marked quick stops if anything in it fitted
            now = [Way("", r, needs, "it's marked quick, which isn't weighed here"), *now]
        return False
    if chains.get("main"):
        look("main", (), 0)
    return _settle(wall, final + now, notes)


def _windows(fit: _Fit, notes: list[str]) -> Answer:
    """Windows: a block beats an allow, and then there's the default for the kind of network."""
    wall, c = fit.wall, fit.c
    if c.direction == "forward":
        return Answer(wall.name, "", [Way("", None, (), "What passes through a computer isn't worked out here.")], notes)
    if c.loopback:
        return Answer(wall.name, "allow", [Way("allow", None, (), "What stays on this computer isn't looked at.")], notes)
    profiles = [p for p in wall.profiles if p.name == c.network] if c.network else [p for p in wall.profiles if p.active] or wall.profiles
    each = [(p, _settle(wall, _windows_ways(fit, p), notes)) for p in profiles]
    if len({a.verdict for _, a in each}) == 1 and each[0][1].verdict:
        return each[-1][1]
    if all(a.ways == each[0][1].ways for _, a in each):                 # the kind of network makes no difference
        return each[0][1]
    ways = [replace(w, needs=(f"it's on a {p.name} network", *w.needs)) for p, a in each for w in a.ways]
    return Answer(wall.name, "", ways[:_MOST_WAYS], notes)


def _windows_ways(fit: _Fit, p: Profile) -> list[Way]:
    way = fit.c.direction
    if not p.on:
        return [Way("allow", None, (), f"The firewall is off on {p.name} networks.")]
    if p.shut and way == "in":
        return [Way("block", None, (), f"Everything coming in is blocked on {p.name} networks, whatever the rules say.")]
    blocks: list[Way] = []
    allows: list[Way] = []
    for chain in _counting(fit.wall, p):
        for r in chain.rules:
            if not r.enabled or r.profiles and p.name not in r.profiles:
                continue
            got, needs = fit(r)
            if got is False:
                continue
            made = Way(r.action if r.action in _ENDS else "", r, needs)
            if got and r.action in ("block", "refuse"):
                return [made]
            (blocks if r.action != "allow" else allows).append(made)
    sure = next((w for w in allows if not w.needs), None)
    if sure is not None:
        return [*blocks, sure]
    default = p.incoming if way == "in" else p.outgoing
    does = {"allow": "lets it through", "refuse": "turns it away"}.get(default, "blocks it")
    return [*blocks, *allows, Way(default, None, (), f"No rule names it, and then the file {does}." if fit.wall.kind == "rules" else
                                     f"No rule decides, and then Windows {does} on {p.name} networks.")]


def _counting(wall: Firewall, p: Profile) -> list[Chain]:
    """The sets of rules that count on a kind of network."""
    return [c for c in wall.chains if p.local or c.name != "this computer"]


def _macos(fit: _Fit, notes: list[str]) -> Answer:
    """macOS's application firewall: one answer for each program."""
    wall, c = fit.wall, fit.c

    def sure(verdict: str, why: str) -> Answer:
        return Answer(wall.name, verdict, [Way(verdict, None, (), why)], notes)
    if c.direction != "in":
        return sure("allow", "It only looks at what comes in.")
    if c.loopback:
        return sure("allow", "It doesn't look at what stays on this computer.")
    if c.proto == "icmp":
        if any("stealth" in k and v == "on" for k, v in wall.settings.items()):
            return sure("block", "In stealth mode it doesn't answer pings.")
        return sure("allow", "It only looks at programs, and none is needed to answer a ping.")
    if wall.default("in") == "block":
        return sure("block", "It's set to block everything coming in, apart from what macOS itself needs.")
    ways = []
    for r in wall.rules:
        got, needs = fit(r)
        if got:
            return Answer(wall.name, r.action if r.action in _ENDS else "", [Way(r.action if r.action in _ENDS else "", r)], notes)
        if got is None:
            ways.append(Way(r.action if r.action in _ENDS else "", r, needs))
    own = re.match(r"/(System|bin|sbin|usr/(?!local/))", c.program) is not None
    for name, value in wall.settings.items():
        if "signed" in name and value == "on":
            if "built-in" in name and c.program.startswith("/"):
                if own:
                    ways.append(Way("allow", None, (), "It comes with macOS, and those are let in without asking."))
                    return _settle(wall, ways, notes)
                continue
            which = "comes with macOS" if "built-in" in name else "was downloaded and is signed"
            ways.append(Way("allow", None, (f"the program {which}",), "it's set to let those in without asking"))
    ways.append(Way("ask", None, (), "The program isn't on the list, so macOS asks."))
    return _settle(wall, ways, notes)


def decide(wall: Firewall, connection: Connection, here: Here | None = None) -> Answer:
    """What a firewall would do with a connection, and which rule decides. Nothing is sent.

    :param here: what's known about the computer the rules are from (:func:`this_computer`, if it's this one)
    """
    here = here or Here()
    if wall.problem or wall.on is None:
        return Answer(wall.name, "", [Way("", None, (), (wall.problem or "it isn't known whether it's on") + ".")])
    if not wall.on:
        return Answer(wall.name, "allow", [Way("allow", None, (), "The firewall is off." if wall.kind != "nftables" else "There are no rules.")])
    notes = []
    if any("(NAT)" in n for n in wall.notes):
        notes.append("Some rules here change addresses (NAT). They aren't taken into account.")
    if wall.kind == "pf" and connection.loopback:
        notes.append("pf can be told to leave the loopback alone, which its rules don't show.")
    return {"nftables": _nftables, "pf": _pf, "windows": _windows, "rules": _windows, "macos": _macos}[wall.kind](_Fit(wall, connection, here), notes)


def overall(answers: Sequence[Answer]) -> str:
    """One verdict from every firewall's: each of them has to let it through."""
    got = [a.verdict for a in answers]
    for verdict in ("block", "refuse"):
        if verdict in got:
            return verdict
    return "" if "" in got else "ask" if "ask" in got else "allow"


def decide_all(walls: Sequence[Firewall], connection: Connection, here: Here | None = None) -> tuple[str, list[Answer], list[str]]:
    """What a computer's firewalls would do between them: the verdict, each one's answer, and what's worth knowing. The program is
    filled in from what's listening here, if you didn't say which."""
    here = here or Here()
    connection, notes = here.fill(connection)
    if not (connection.source or connection.destination):
        notes.append("No address was given, so it's taken to be IPv4.")
    answers = [decide(w, connection, here) for w in walls]
    return overall(answers), answers, notes
