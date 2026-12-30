"""The firewall audit: weak spots in a firewall's rules, why each matters and how to put it right. Nothing is changed or sent.

::

    report = audit_this_computer()
    for f in report.findings:
        print(f.severity, f.title, f.text, f.why, f.fix)
    for x in report.let_in:                     # what's listening here, and who the firewall lets reach it
        print(x.port.port, x.program, x.who)

It looks for a firewall that's off or lets everything in, services that shouldn't be open to everyone, rules that never decide
anything because another one always does, programs that run other people's scripts, rules for programs that are gone or lived in
a temporary folder, and rules kept for one old version after another. Rules that are turned off aren't looked at.

A rule is only said never to be used if another one clearly covers all of it. If that can't be told, nothing is said.
"""
from __future__ import annotations

import csv
import io
import ipaddress
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field, fields
from typing import Any, Callable, Iterable, Sequence

from .allowed import Answer, Connection, Here, _path, decide, overall, this_computer
from .checks import SEVERITIES
from .firewall import WINDOWS_WORDS, Chain, Firewall, Rule, _spreadsheet_safe, read_firewalls
from .ports import RISKY, Listening, service_name

__all__ = ["audit", "audit_this_computer", "Audit", "AuditFinding", "LetIn", "program_exists", "audit_csv", "WHO"]

#: Who a firewall lets reach a port, from the widest.
WHO = {"anyone": "anyone who can reach this computer", "network": "only the networks this computer is on", "depends": "it depends", "ask": "you'd be asked",
       "nobody": "nobody: the firewall stops it", "": "not known"}
_OPEN_DOORS = {23, 2375, 6379, 8888, 9200, 11211, 27017}               # these usually let in whoever connects
_RUNS_SCRIPTS = re.compile(r"(python|pythonw|node|deno|bun|ruby|perl|php|java|javaw|powershell|pwsh|cmd|wscript|cscript|mshta|bash|zsh|sh)[\d.]*(\.exe|\.app)?", re.I)
_TEMPORARY = re.compile(r"/(temp|tmp|apptranslocation)/|^/(private/)?var/(folders|tmp)/", re.I)
_FAR = {4: "1.2.3.4", 6: "2600::1234"}                                 # only held up against the rules: nothing is sent
_ENDS = ("allow", "block", "refuse")
_MOST_RULES = 2000                                                     # in one chain, for comparing each with the rest


@dataclass
class AuditFinding:
    """A weak spot: its ``name``, ``title`` and ``severity`` (one of :data:`~hearthglyph.bench.checks.SEVERITIES`), ``text`` on what was
    seen, ``why`` it matters, how to ``fix`` it, which firewall it's in, and the ``rules`` it's about."""
    name: str
    title: str
    severity: str
    text: str
    why: str = ""
    fix: str = ""
    wall: str = ""
    rules: list[Rule] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {**{f.name: getattr(self, f.name) for f in fields(self) if f.name != "rules"}, "rules": [r.to_dict() for r in self.rules]}


@dataclass
class LetIn:
    """A program listening here, and ``who`` the firewall lets reach it: a key of :data:`WHO`. If it depends, ``on`` says on what,
    one for each way in, and ``otherwise`` what happens if it's none of them. ``on`` is empty if it's not as simple as that."""
    port: Listening
    program: str
    who: str
    on: tuple[str, ...] = ()
    otherwise: str = ""

    @property
    def reach(self) -> str:
        """Who can reach it, in plain words."""
        if self.who != "depends" or not self.on:
            return WHO[self.who]
        left = len(self.on) - 2
        some = ", or ".join(self.on[:2]) + (f", or {left} other way{'s' if left > 1 else ''} in" if left > 0 else "")
        return f"nobody, unless {some}"

    @property
    def name(self) -> str:
        """The port, what usually uses it, and the program."""
        name = service_name(self.port.port, self.port.proto)
        if self.port.port in (5000, 7000) and _file(self.program) == "ControlCenter":
            name = "airplay"                                           # a Mac answers on both
        return f"{self.port.proto[:3]} {self.port.port}{f' ({name})' if name else ''}, {self.program or 'a program that isn’t known'}"

    @property
    def text(self) -> str:
        """In plain words."""
        return f"{self.name}: {self.reach}"

    def to_dict(self) -> dict[str, Any]:
        return {"proto": self.port.proto, "address": self.port.address, "port": self.port.port, "program": self.program, "who": self.who, "on": list(self.on),
                "otherwise": self.otherwise}


@dataclass
class Audit:
    """What an audit found: ``findings`` from the worst, what's listening and ``let_in``, and ``notes`` on what couldn't be looked at."""
    findings: list[AuditFinding] = field(default_factory=list)
    let_in: list[LetIn] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def worst(self) -> str:
        """The worst severity found, or nothing."""
        return self.findings[0].severity if self.findings else ""

    @property
    def summary(self) -> str:
        """How many there are of each."""
        got = [(s, sum(1 for f in self.findings if f.severity == s)) for s in SEVERITIES]
        return ", ".join(f"{n} {s}" for s, n in got if n) or "no weak spots found"

    def to_dict(self) -> dict[str, Any]:
        return {"summary": self.summary, "findings": [f.to_dict() for f in self.findings], "let_in": [x.to_dict() for x in self.let_in], "notes": self.notes}


# ---------------------------------------------------------------- does one cover another?
def _holds(a: str, b: str) -> bool:
    """Whether a value takes in all of another: ports, addresses or words. False if it can't be told."""
    if a.lower() == b.lower():
        return True
    x, y = re.fullmatch(r"(\d+)(?:-(\d+))?", a), re.fullmatch(r"(\d+)(?:-(\d+))?", b)
    if x and y:
        return int(x[1]) <= int(y[1]) and int(y[2] or y[1]) <= int(x[2] or x[1])
    try:
        (a1, a2), (b1, b2) = _span(a), _span(b)
    except ValueError:
        return False
    return a1.version == b1.version and int(a1) <= int(b1) and int(b2) <= int(a2)


def _span(text: str) -> tuple[Any, Any]:
    first, dash, last = text.partition("-")
    if dash:
        return ipaddress.ip_address(first.strip()), ipaddress.ip_address(last.strip())
    net = ipaddress.ip_network(text, strict=False)
    return net[0], net[-1]


def _covers(a: Rule, b: Rule, windows: bool = False) -> bool:
    """Whether everything rule b fits, rule a clearly fits too."""
    if a.direction not in ("", "any", b.direction) or a.family and a.family != b.family:
        return False
    if not (set(a.also) <= set(b.also) if windows else not a.also):
        return False
    for name in ("proto", "source", "sport", "destination", "dport", "came", "leaves", "state", "icmp"):
        x, y = getattr(a, name), getattr(b, name)
        if not x:
            continue
        if name in a.but or name in b.but:
            if x != y or (name in a.but) != (name in b.but):
                return False
        elif not y or not all(any(_holds(i, j) for i in x) for j in y):
            return False
    if a.program and (not b.program or _path(a.program) != _path(b.program)):
        return False
    if a.service and a.service.lower() != b.service.lower():
        return False
    return not a.profiles or bool(b.profiles) and set(b.profiles) <= set(a.profiles)


def _never_used(wall: Firewall) -> Iterable[tuple[Rule, Rule]]:
    """Rules that never decide anything, each with the one that always does instead."""
    if wall.order == "block":
        live = [(c, r) for c, r in _live(wall) if r.action in _ENDS]
        blocks = [r for _, r in live if r.action == "block"]
        for _, r in live:
            by = next((b for b in blocks if r.action == "allow" and _covers(b, r, True)), None)
            if by is not None:
                yield r, by
        return
    if wall.order not in ("first", "last"):
        return
    for chain in wall.chains:
        rules = [r for r in chain.rules if r.enabled]
        if len(rules) > _MOST_RULES:
            continue
        ends = [(i, r) for i, r in enumerate(rules) if not r.also and r.action in (*_ENDS, "return")]
        for n, r in enumerate(rules):
            if r.action not in (*_ENDS, "jump", "goto"):
                continue
            if wall.order == "first":
                by = next((a for i, a in ends if i < n and _covers(a, r)), None)
            elif r.action in _ENDS:                                    # pf: the last one, unless a quick one comes first
                by = next((a for i, a in ends if (i < n and a.quick or i > n and not r.quick) and _covers(a, r)), None)
            else:
                by = None
            if by is not None:
                yield r, by


# --------------------------------------------------------------------------- the rules that count
def _networks(wall: Firewall, chain: Chain, r: Rule) -> tuple[str, ...]:
    """The kinds of network a rule counts on (Windows). Elsewhere it's one nameless kind."""
    if wall.kind != "windows":
        return r.profiles or ("",)
    return tuple(p.name for p in wall.profiles if p.on and not (p.shut and r.direction == "in" and r.action == "allow")
                 and (p.local or chain.name != "this computer") and (not r.profiles or p.name in r.profiles))


def _live(wall: Firewall) -> list[tuple[Chain, Rule]]:
    """The rules that are on, and count somewhere."""
    return [(c, r) for c in wall.chains for r in c.rules if r.enabled and _networks(wall, c, r)]


def _everyone(r: Rule) -> bool:
    """Whether a rule doesn't mind who's asking."""
    return "source" not in r.but and (not r.source or any(x in ("any", "*", "0.0.0.0/0", "::/0") for x in r.source))


def _file(program: str) -> str:
    return re.split(r"[\\/]", program.rstrip("\\/"))[-1]


def _names(rules: Iterable[Rule], most: int = 8) -> str:
    """The rules' programs by their short names."""
    got = list(dict.fromkeys(_file(r.program) for r in rules))
    return ", ".join(got[:most]) + (f" and {len(got) - most} more" if len(got) > most else "")


def _some(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def program_exists(program: str) -> bool | None:
    """Whether a rule's program is still on this computer. None if that can't be told: it's just a name, or on a drive that isn't here."""
    path = program.replace("\\", "/") if sys.platform != "win32" else os.path.expandvars(program)
    if "%" in path or path.startswith(("//", "\\\\")) or not (re.match(r"[A-Za-z]:[\\/]", path) if sys.platform == "win32" else path.startswith("/")):
        return None                                                    # another computer's isn't asked for over the network
    try:
        os.stat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        root = path[:3] if sys.platform == "win32" else "/".join(path.split("/")[:3]) if path.startswith("/Volumes/") else "/"
        return False if os.path.exists(root) else None
    except (OSError, ValueError):
        return None


# -------------------------------------------------------------------------------- the audit
_DELETE = {"windows": "Delete it in Windows Defender Firewall with Advanced Security, under Inbound Rules, or turn it off there first to see if anything misses it.",
           "macos": "Take it off the list in System Settings, Network, Firewall, Options.",
           "pf": "Take it out of the file it's in, usually /etc/pf.conf.",
           "nftables": "Take it out where it was made: /etc/nftables.conf, or ufw or firewalld if they wrote it.",
           "rules": "Take it out of the file."}
_NARROW = {"windows": "In Windows Defender Firewall with Advanced Security, open the rule and set Scope to the addresses that need it, or untick Public under Advanced.",
           "macos": "Turn the service off in System Settings, General, Sharing, if you don't need it.",
           "pf": "Say who may connect: from 192.168.1.0/24, with your own network's addresses.",
           "nftables": "Say who may connect: ip saddr 192.168.1.0/24, with your own network's addresses.",
           "rules": "Say who may connect: from local, or from some addresses."}


class _Auditor:
    def __init__(self, walls: Sequence[Firewall], here: Here | None, exists: Callable[[str], "bool | None"] | None):
        self.walls, self.here, self.exists = walls, here or Here(), exists
        self.out = Audit()

    def say(self, wall: Firewall, name: str, title: str, severity: str, text: str, why: str = "", fix: str = "", rules: Iterable[Rule] = ()) -> None:
        self.out.findings.append(AuditFinding(name, title, severity, text, why, fix, wall.name, list(rules)))

    def run(self) -> Audit:
        for wall in self.walls:
            if wall.problem or wall.on is None:
                self.out.notes.append(f"{wall.name} wasn't looked at: {wall.problem or 'it isn’t known whether it’s on'}.")
                continue
            self.whether_on(wall)
            if wall.on:
                self.everything(wall)
                self.open_ports(wall)
                self.unused(wall)
                self.programs(wall)
            unread = [r for r in wall.rules if r.action == "unread"]
            if unread:
                self.say(wall, "unread", "Rules that couldn't be read", "note", f"{_some(len(unread), 'rule')} couldn't be read, so the audit doesn't cover them.", rules=unread)
        self.listening()
        self.out.findings.sort(key=lambda f: SEVERITIES.index(f.severity))
        return self.out

    # -- the firewall itself
    def whether_on(self, wall: Firewall) -> None:
        if wall.kind == "windows":
            for p in wall.profiles:
                if p.on:
                    continue
                now = " You're on one now." if p.active else ""
                self.say(wall, "off", f"The firewall is off on {p.name} networks", "medium" if p.active is False else "high",
                         f"Windows Firewall lets everything through on {p.name} networks.{now}", "Any program that listens can be reached by whoever is on the same network.",
                         f"Turn it on in Windows Security, Firewall & network protection, {p.name.capitalize()} network.")
        elif wall.on:
            return
        elif wall.kind == "macos":
            self.say(wall, "off", "The firewall is off", "medium", "macOS's application firewall lets every program take connections. That's how a Mac comes.",
                     "Any program that listens can be reached by whoever is on the same network.", "Turn it on in System Settings, Network, Firewall.")
        elif wall.kind == "nftables":
            self.say(wall, "off", "There are no firewall rules", "medium", "nftables has no rules, so everything is let through.",
                     "Any program that listens can be reached by whoever can reach this computer.", "ufw is the simplest way to start: sudo ufw allow ssh if you sign in that way, then sudo ufw enable.")
        elif not any(w.kind == "macos" for w in self.walls):           # on a Mac, pf being off is usual
            self.say(wall, "off", "The firewall is off", "medium", "pf is off, so everything is let through.",
                     "Any program that listens can be reached by whoever can reach this computer.", "Turn it on with pfctl -e, once its rules say what you want.")

    def everything(self, wall: Firewall) -> None:
        """Does it let in what nothing asked for?"""
        why = "A firewall that lets in whatever no rule stops protects nothing you forgot about."
        if wall.kind == "windows":
            for p in wall.profiles:
                if p.on and not p.shut and p.incoming == "allow":
                    self.say(wall, "lets-all-in", f"Everything is let in on {p.name} networks", "medium" if p.active is False else "high",
                             f"What no rule decides is let in on {p.name} networks. Windows normally blocks it.", why,
                             f"In Windows Defender Firewall with Advanced Security, open Properties and set Inbound connections to Block for the {p.name} profile.")
            wide = [r for _, r in _live(wall) if r.action == "allow" and r.direction == "in" and _everyone(r)
                    and not any((r.program, r.service, r.also, r.dport, r.sport, r.destination, r.came)) and (not r.proto or set(r.proto) & {"tcp", "udp"})]
            if wide:
                self.say(wall, "lets-all-in", "A rule lets everything in", "high", f"{_some(len(wide), 'rule')} let{'s' * (len(wide) == 1)} anyone reach any program on any port.", why, _DELETE["windows"], wide)
            return
        if wall.kind == "macos" or wall.kind == "pf" and any(w.kind == "macos" for w in self.walls):
            return                                                     # a Mac's pf only adds to its other firewall
        got = {v: decide(wall, Connection("in", "tcp", 47111, _FAR[v]), self.here) for v in (4, 6)}
        rules = [w.rule for a in got.values() if a.verdict == "allow" for w in a.ways if w.rule is not None]
        rules = [r for i, r in enumerate(rules) if not any(r is x for x in rules[:i])]
        fix = "Make the rules for incoming connections end by blocking what's left, once the ones you need are let in. Keep the one you're signed in by."
        if got[4].verdict == got[6].verdict == "allow":
            self.say(wall, "lets-all-in", "Everything is let in", "high", "A connection from anywhere to a port no rule names is let in.", why, fix, rules)
        elif "allow" in (got[4].verdict, got[6].verdict) and {"block", "refuse"} & {got[4].verdict, got[6].verdict}:
            open_, shut = (6, 4) if got[6].verdict == "allow" else (4, 6)
            self.say(wall, "one-version", f"IPv{open_} isn't covered", "high", f"IPv{shut} connections that no rule names are stopped, but the same ones by IPv{open_} are let in.",
                     f"Most networks carry both, and a program that listens usually answers on both. Whoever uses IPv{open_} goes round the firewall.",
                     "Give both the same rules. An nftables table of the family inet covers the two at once." if wall.kind == "nftables" else "Leave inet and inet6 out of the rules that block, so that they cover both.", rules)

    # -- services
    def open_ports(self, wall: Firewall) -> None:
        """Rules that open a port to everyone that shouldn't be."""
        found: dict[int, list[Rule]] = defaultdict(list)
        nets: dict[int, set[str]] = defaultdict(set)
        for chain, r in _live(wall):
            if r.action != "allow" or r.direction not in ("in", "any") or not r.dport or "dport" in r.but or r.proto and "tcp" not in r.proto or r.also:
                continue
            on = set(_networks(wall, chain, r))
            if not _everyone(r):
                on &= {"public"} if {x.lower() for x in r.source} <= {"localsubnet"} else set()      # sharing where it isn't your own network
            for port in RISKY:
                if any(_holds(x, str(port)) for x in r.dport if not _wide(x)):
                    still = {n for n in on if self._gets_in(wall, r, port, n)}
                    if still:
                        found[port].append(r)
                        nets[port] |= still
        for port, rules in found.items():
            there = None if self.here.listening is None else [p for p in self.here.listening if p.port == port and p.proto.startswith("tcp") and p.reach != "this computer only"]
            severity = "high" if port in _OPEN_DOORS else "medium"
            text = f"Port {port} ({service_name(port)}) is open to anyone" if any(map(_everyone, rules)) else f"Port {port} ({service_name(port)}) is open to whoever is on the same network"
            if nets[port] - {""}:
                text += " on " + ", ".join(n for n in ("domain", "private", "public") if n in nets[port]) + " networks"
                severity = severity if "public" in nets[port] else "low"
            if there == []:
                severity, text = "low", text + ". Nothing was seen listening there now, so for the moment nothing answers"
            self.say(wall, "open-port", f"Port {port} ({service_name(port)}) is let in", severity, text + ".", _risk(port), _NARROW[wall.kind], rules)

    def _gets_in(self, wall: Firewall, r: Rule, port: int, network: str) -> bool:
        """Whether a rule's connection isn't stopped by another."""
        version = 6 if r.family == "ip6" or r.source and all(":" in x for x in r.source) else 4
        c = Connection("in", "tcp", port, _FAR[version] if _everyone(r) else "", program=r.program, services=(r.service,) if r.service else None, network=network)
        verdict = decide(wall, c, self.here).verdict
        return verdict not in ("block", "refuse") if wall.kind == "windows" else verdict == "allow"

    # -- rules that do nothing
    def unused(self, wall: Firewall) -> None:
        if any(len(c.rules) > _MOST_RULES for c in wall.chains) and wall.order != "block":
            self.out.notes.append(f"{wall.name} has more than {_MOST_RULES:,} rules in one set. They weren't compared with each other.")
        beaten: dict[str, list[tuple[Rule, Rule]]] = defaultdict(list)
        for r, by in _never_used(wall):
            stops, lets = r.action in ("block", "refuse"), by.action == "allow"
            beaten["block" if stops and lets else "allow" if r.action == "allow" and by.action in ("block", "refuse") else "same"].append((r, by))
        for kind, title, severity, why in (
                ("block", "A block that never works", "medium", "What it was meant to stop is let through."),
                ("allow", "An allow that never works", "low", "What it was meant to let in is stopped. If nothing is missing, it isn't needed."),
                ("same", "Rules that never decide", "note", "They do no harm, but they make the rest harder to read.")):
            got = beaten[kind]
            if got:
                r, by = got[0]
                more = f" So {'is' if len(got) == 2 else 'are'} {len(got) - 1} more." if len(got) > 1 else ""
                self.say(wall, "never-used", title, severity, f"“{r.text}” never decides, because “{by.text}” always does.{more}", why,
                         {"first": "Put it above the other one, or take it out.", "last": "Put it below the other one, or take it out."}.get(wall.order, _DELETE[wall.kind]) if kind != "same" else _DELETE[wall.kind],
                         [r for r, _ in got])
        if wall.order == "block":
            same: dict[tuple[Any, ...], list[Rule]] = defaultdict(list)
            for c, r in _live(wall):
                same[(c.name, _path(r.program), *(getattr(r, f.name) for f in fields(r) if f.name not in ("name", "group", "raw", "about", "more", "program")))].append(r)
            twice = [r for got in same.values() for r in got[1:]]
            if twice:
                self.say(wall, "twice", "The same rule more than once", "note", f"{_some(len(twice), 'rule')} say{'s' * (len(twice) == 1)} what another one says already.",
                         "They do no harm, but turning one off changes nothing while the other is on.", _DELETE[wall.kind], twice)

    # -- programs
    def programs(self, wall: Firewall) -> None:
        allows = [(c, r) for c, r in _live(wall) if r.action == "allow" and r.direction in ("in", "any") and r.program]
        if not allows:
            return
        windows = bool(wall.profiles)                                  # a rule file can say which networks as well
        wide = [(c, r) for c, r in allows if _everyone(r) and not r.dport and not r.also and not r.service and r.program.lower() != "system"]
        scripts = [(c, r) for c, r in wide if _RUNS_SCRIPTS.fullmatch(_file(r.program))]
        if scripts:
            public = not windows or any("public" in _networks(wall, c, r) for c, r in scripts)
            rules = [r for _, r in scripts]
            self.say(wall, "runs-scripts", "Any script may take connections", "medium" if public else "low",
                     f"{_names(rules)} may take connections on any port{' on public networks' if windows and public else ''}.",
                     "The rule is for the program that runs scripts, not for one script. Anything run with it may listen, and be reached.",
                     ("Untick Public under Advanced in the rule, or limit it to the port you use." if windows else _DELETE[wall.kind] + " You'll be asked again when it's needed."), rules)
        brief = [r for _, r in allows if _TEMPORARY.search(_path(r.program))]
        if brief:
            self.say(wall, "temporary", "Rules for programs in temporary folders", "low", f"{_names(brief)}: allowed from a temporary folder.",
                     "It's usually left over from something that ran once. Other programs can write to those folders, and would be let in under that name.", _DELETE[wall.kind], brief)
        seen: dict[str, bool | None] = {}
        rest = [r for _, r in allows if not any(r is x for x in brief) and not re.match(r"%(systemroot|windir)%|c:[\\/]windows[\\/]", r.program, re.I)]
        if self.exists is not None:
            for r in rest:
                if r.program not in seen:
                    seen[r.program] = self.exists(r.program)
            gone = [r for r in rest if seen[r.program] is False]
            if gone:
                self.say(wall, "gone", "Rules for programs that are gone", "low", f"{_some(len({_path(r.program) for r in gone}), 'program')} with rules here can't be found any more: {_names(gone)}.",
                         "They do nothing until a program turns up in the same place, and then it's let in unasked.", _DELETE[wall.kind], gone)
        kinds: dict[str, list[Rule]] = defaultdict(list)
        for r in rest:
            if seen.get(r.program) is not False:
                kinds[re.sub(r"\d+(\.\d+)+", "*", _path(r.program))].append(r)
        old = {k: v for k, v in kinds.items() if len({_path(r.program) for r in v}) > 2}
        if old:
            rules = [r for v in old.values() for r in v]
            self.say(wall, "old-versions", "A rule for each version", "note", f"{_names(rules)}: {_some(len(rules), 'rule')}, one for each version it has had.",
                     "Updates leave them behind. They do no harm, but only the newest is of any use.", _DELETE[wall.kind], rules)
        if windows:
            public_ = [r for c, r in wide if "public" in _networks(wall, c, r) and seen.get(r.program) is not False and not any(r is x for x in (*brief, *(s for _, s in scripts)))]
            if public_:
                n = len({_path(r.program) for r in public_})
                self.say(wall, "any-port", "Programs open to anyone on public networks", "note", f"{_some(n, 'program')} may take connections from anyone, on any port: {_names(public_)}.",
                         "It only matters while one of them is running and listening. Games and chat often ask for this.", "Delete the ones you don't use any more. For the rest, untick Public under Advanced if you only use them at home.", public_)
        for name, value in wall.settings.items():
            if "signed" in name and "built-in" not in name and value == "on":
                self.say(wall, "signed", "Signed downloads are let in without asking", "note", "Any downloaded program that's signed may take connections, and macOS won't ask you.",
                         "Signed says who made a program, not that you meant it to be reached.", "Turn it off in System Settings, Network, Firewall, Options, if you'd rather be asked.")

    # -- what's listening
    def listening(self) -> None:
        """Join what's listening with what's let in."""
        walls = [w for w in self.walls if not w.problem and w.on is not None]
        if self.here.listening is None:
            return
        near = _neighbour(self.here)
        looked: dict[int, tuple[str, tuple[str, ...] | None]] = {}
        rows: dict[tuple[str, int, str], LetIn] = {}
        for p in self.here.listening:
            if p.reach == "this computer only":
                continue
            if p.pid and self.here.look is not None and p.pid not in looked:
                looked[p.pid] = self.here.look(p.pid)
            path, services = looked.get(p.pid or 0, ("", None))
            program = path or p.process
            versions = {6} if p.proto.endswith("6") else {4}
            if p.address.strip("[]") in ("::", "*"):
                versions = {4, 6}
            who, on, otherwise = _together([self._who(walls, p, program, services, v, near) for v in sorted(versions)]) if walls else ("", (), "")
            key = (p.proto[:3], p.port, program)
            if key in rows:                                            # the same port for IPv4 and IPv6 is one line
                old = rows[key]
                rows[key] = LetIn(old.port, program, *_together([(old.who, old.on, old.otherwise), (who, on, otherwise)]))
            else:
                rows[key] = LetIn(p, program, who, on, otherwise)
        for proto, port, program in list(rows):                        # a Mac's launchd holds a port for the program that answers on it
            if _file(program) == "launchd" and any(k[:2] == (proto, port) and k[2] != program for k in rows):
                del rows[proto, port, program]
        self.out.let_in = sorted(rows.values(), key=lambda x: (list(WHO).index(x.who), x.port.port, x.port.proto))
        said = {r for f in self.out.findings if f.name == "open-port" for r in re.findall(r"^Port (\d+)", f.title)}
        for x in self.out.let_in:
            port = x.port.port
            if port in RISKY and x.port.proto.startswith("tcp") and str(port) not in said and x.who in ("anyone", "network"):
                severity = "low" if x.who == "network" else "high" if port in _OPEN_DOORS else "medium"
                self.out.findings.append(AuditFinding("open-service", f"Port {port} ({service_name(port)}) can be reached", severity,
                                                      f"{_file(x.program) or 'A program'} is listening on port {port}, and the firewall lets in {WHO[x.who]}.",
                                                      _risk(port),
                                                      "If only this computer uses it, have it listen on 127.0.0.1. If you don't use it, turn it off. Otherwise, let in only the addresses that need it.",
                                                      " and ".join(w.name for w in walls)))

    def _who(self, walls: Sequence[Firewall], p: Listening, program: str, services: "tuple[str, ...] | None", version: int,
             near: dict[int, str]) -> tuple[str, tuple[str, ...], str]:
        def ask(source: str) -> tuple[str, tuple[str, ...], str]:
            c = Connection("in", p.proto[:3], p.port, source, program=program, services=services)
            answers = [decide(w, c, self.here) for w in walls]
            verdict = overall(answers)
            unsure = [a for a in answers if not a.verdict]
            return (verdict, (), "") if verdict else ("depends", *(_on(unsure[0]) if len(unsure) == 1 else ((), "")))    # two in doubt can't be said briefly
        far, close = ask(_FAR[version]), ask(near[version])
        if far[0] == "allow":
            return "anyone", (), ""
        if close[0] == "allow":
            return "network", (), ""
        both = [a if a[0] in ("depends", "ask") else ("nobody", (), "") for a in (far, close)]
        return _together(both)


def _together(answers: "Sequence[tuple[str, tuple[str, ...], str]]") -> tuple[str, tuple[str, ...], str]:
    """The answer that lets in the most. Where several depend on something, it's on all of it, or nothing's said if one can't say."""
    who = min((a[0] for a in answers), key=list(WHO).index)
    same = [a for a in answers if a[0] == who]
    if who != "depends" or not all(a[1] for a in same) or len({a[2] for a in same}) > 1 or any(a[0] == "ask" for a in answers):
        return who, (), ""
    on = {x: set(x.split(" and ")) for a in same for x in a[1]}
    return who, tuple(x for x in on if not any(on[y] < on[x] for y in on)), same[0][2]      # what needs less covers what needs more


def _on(answer: Answer) -> tuple[tuple[str, ...], str]:
    """What would let something in, for an answer that depends, and what happens otherwise. Empty if it isn't as simple as that."""
    *ways, last = answer.ways or [None]
    if not ways or last is None or last.needs or last.verdict not in ("block", "refuse") or any(w.verdict != "allow" for w in ways):
        return (), ""
    return tuple(dict.fromkeys(_needs(w.needs) for w in ways)), last.verdict


def _needs(needs: Sequence[str]) -> str:
    """What a way needs, in plain words."""
    said = []
    for x in needs:
        words = x.removeprefix("it's to port ").split(",")
        if x.startswith("the store app is "):
            return "it belongs to a store app with a rule of its own"
        if x.startswith("it's to port ") and all(w.lower() in WINDOWS_WORDS for w in words):
            x = "it's to " + " or ".join(dict.fromkeys(WINDOWS_WORDS[w.lower()] for w in words))
        said.append(x)
    return " and ".join(said)


def _risk(port: int) -> str:
    return f"{RISKY[port][:1].upper()}{RISKY[port][1:]}. It's best open only to the computers that use it."


def _wide(port: str) -> bool:
    """A range so wide that it isn't about any one service."""
    first, dash, last = port.partition("-")
    return bool(dash) and first.isdigit() and last.isdigit() and int(last) - int(first) > 2000


def _neighbour(here: Here) -> dict[int, str]:
    """An address on this computer's own network, for each version, to hold up against the rules."""
    nets = [n for n in here.networks or () if n.version == 4 and n.num_addresses > 2 and not n.is_loopback]
    nets.sort(key=lambda n: not n.is_private)
    return {4: str(nets[0][-2]) if nets else "192.168.1.254", 6: "fe80::1234"}


def audit(walls: Sequence[Firewall], here: Here | None = None, exists: "Callable[[str], bool | None] | None" = None) -> Audit:
    """Look for weak spots in firewalls' rules.

    :param here: what's known about the computer they're from (:func:`~hearthglyph.bench.allowed.this_computer`, if it's this one)
    :param exists: says whether a program is still there (:func:`program_exists`, if it's this computer)
    """
    return _Auditor(walls, here, exists).run()


def audit_this_computer(walls: Sequence[Firewall] | None = None) -> Audit:
    """Audit this computer's own firewalls, together with what's listening here."""
    got = audit(read_firewalls() if walls is None else walls, this_computer(), program_exists)
    if sys.platform != "win32" and os.geteuid() != 0:
        got.notes.append("Without sudo, other people's programs that listen may be missing or without a name.")
    return got


def audit_csv(report: Audit) -> str:
    """The findings as rows of CSV, a row for each rule."""
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\n")
    names = ["severity", "name", "title", "firewall", "text", "why", "fix", "rule", "rule_name"]
    rows.writerow(names)
    for f in report.findings:
        for r in f.rules or [None]:
            rows.writerow([_spreadsheet_safe(x) for x in (f.severity, f.name, f.title, f.wall, f.text, f.why, f.fix, r.text if r else "", r.name if r else "")])
    return out.getvalue()
