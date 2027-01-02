'''Firewall rules written once, in a small file, for Windows, macOS and Linux. Nothing here changes a firewall.

::

    # home.rules
    default in block
    default out allow

    office = 192.168.1.0/24, 10.0.0.5          # a name for some addresses
    web = 80, 443                              # or for some ports

    allow in tcp 22 from office as "sign in"
    allow in tcp web, 8000-8010 from local
    allow in ping
    block out udp 53 to 8.8.8.8

    [windows]                                  # from here on, only for that system
    allow in tcp 3389 from local on private
    allow in tcp for "C:\\Tools\\kiln.exe"

The order of the rules doesn't matter: **a rule that blocks beats one that allows**, and what no rule names gets the default. A rule
says ``allow``, ``block`` (drop it without a word) or ``refuse`` (turn it away, and say so), then ``in`` or ``out``, and then any
of these, in any order:

- ``tcp``, ``udp``, ``tcp, udp`` or ``ping``, and ports after it: numbers, ranges, names (``ssh``) or a name of yours
- ``from`` and ``to``, with addresses, networks, ranges, a name of yours, or ``local``: the networks the computer is on
- ``on private`` (or ``public``, ``domain``): Windows' kinds of network. ``by en0``: one interface
- ``for "a program's path"``
- ``as "a name"``
- ``log``: write it in the firewall's log (:mod:`hearthglyph.bench.fwlog`). A default can say so too: ``default in block log``

A default can also be ``leave``: the file only adds its rules, and what none of them names is up to whatever else decides there, as before.

A long list of addresses can have a file of its own (:mod:`hearthglyph.bench.blocklist`): ``bad = list "drop.txt"``, and then
``block in from bad``.

Sections are ``[windows]``, ``[mac]``, ``[linux]`` and ``[all]``. :func:`translate` writes the rules out for one system. A rule
that system can't keep to exactly is left out, and :attr:`Translation.left_out` says why: it's never made wider. Replies to what was let
through, what stays on the computer, and the few messages IPv6 can't do without are always let through.
'''
from __future__ import annotations

import difflib
import ipaddress
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from .allowed import _PORTS, Connection, Here, decide, overall
from .blocklist import AddressList, own_networks, read_list
from .firewall import Chain, Firewall, FirewallError, Profile, Rule, file_text

__all__ = ["parse_rules", "RuleFile", "translate", "Translation", "compare", "Difference", "in_few_lines", "SYSTEMS", "this_system"]

#: The systems a rule file can be written out for.
SYSTEMS = {"windows": "Windows Firewall", "mac": "macOS", "linux": "nftables on Linux"}
_NETWORKS = ("domain", "private", "public")
_WORDS = ("tcp", "udp", "ping", "from", "to", "on", "by", "for", "as", "log")
_ACTIONS = ("allow", "block", "refuse")
_FAR = {4: "1.2.3.4", 6: "2600::1234"}                                 # only held up against rules: nothing is sent


def this_system() -> str:
    """Which of :data:`SYSTEMS` this is, or empty if it's none of them."""
    return {"win32": "windows", "darwin": "mac"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else "")


@dataclass
class RuleFile:
    """Rules read from a file: each with the ``systems`` it's for, in the same place in both lists, and the ``defaults`` for ``in``
    and ``out``. ``lists`` holds the lists of addresses it uses, which its rules name with an @."""
    rules: list[Rule] = field(default_factory=list)
    systems: list[tuple[str, ...]] = field(default_factory=list)
    defaults: dict[str, str] = field(default_factory=dict)
    lists: dict[str, AddressList] = field(default_factory=dict)
    logs: tuple[str, ...] = ()                                         # the ways (in, out) whose default is written in the log

    def on(self, system: str) -> list[Rule]:
        """The rules for one of :data:`SYSTEMS`."""
        return [r for r, s in zip(self.rules, self.systems) if system in s]

    def firewall(self, system: str = "") -> Firewall:
        """The file as a firewall, so that it can be asked, audited and shown like any other.

        :param system: one of :data:`SYSTEMS` (this computer's, unless you say)
        """
        system = system or this_system() or "linux"
        rules = self.on(system)
        wall = Firewall("rules", f"The rule file, for {SYSTEMS[system]}", True, "block")
        wall.profiles = [Profile(n, True, *("allow" if self.defaults[way] == "leave" else self.defaults[way] for way in ("in", "out"))) for n in _NETWORKS]
        wall.chains = [Chain("the file", "any", rules=rules)]
        wall.sets = {name: x.addresses for name, x in self.lists.items()}
        wall.notes += [f"{name}: {x.text}" for name, x in self.lists.items()]
        others = len(self.rules) - len(rules)
        if others:
            wall.notes.append(f"not shown: {others} for other systems")
        return wall


# ----------------------------------------------------------------- reading the file
_TOKEN = re.compile(r'\s*(?:"([^"]*)"|(,)|([^\s,"]+))')


class _Reader:
    """Reads one file, and keeps every fault it finds."""

    def __init__(self, folder: "str | Path" = ".", own: Sequence[Any] | None = None) -> None:
        self.folder, self.own = Path(folder), own
        self.names: dict[str, list[str]] = {}
        self.faults: list[str] = []
        self.out = RuleFile()
        self.systems = tuple(SYSTEMS)

    def fault(self, n: int, text: str) -> None:
        self.faults.append(f"line {n}: {text}")

    def read(self, text: str) -> RuleFile:
        lines = [(n, _uncomment(line).strip()) for n, line in enumerate(text.lstrip("\ufeff").splitlines(), 1)]
        rest = []
        for n, line in lines:                                          # names first, so that they can be used above where they're given
            m = re.fullmatch(r"([^\s=\"]+)\s*=\s*(.*)", line)
            if not m:
                rest.append((n, line))
                continue
            name, got = m[1].lower(), [x.strip() for x in m[2].split(",")]
            if not re.fullmatch(r"[a-z][\w-]*", name) or name in (*_WORDS, *_ACTIONS, *_NETWORKS, "in", "out", "default", "leave", "local", "any") or name in _PORTS:
                self.fault(n, f"{m[1]!r} can't be used as a name")
            elif name in self.names or name in self.out.lists:
                self.fault(n, f"{m[1]!r} has been given already")
            elif re.match(r'list\s*"', m[2], re.I):
                self.list(n, name, m[2])
            elif not all(got):
                self.fault(n, f"{m[1]} is missing something: write it like office = 192.168.1.0/24, 10.0.0.5")
            else:
                self.names[name] = got
        for name in self.names:                                        # each one has to be good for something
            if not any(all(x[0] for x in (read(i, ()) for i in self.names[name])) for read in (self.address, self.port)):
                n = next(i for i, line in lines if re.match(re.escape(name) + r"\s*=", line, re.I))
                self.fault(n, f"{name} should be all addresses or all ports")
        for n, line in rest:
            if line:
                try:
                    self.line(n, line)
                except ValueError as e:
                    self.fault(n, str(e))
        for way in ("in", "out"):
            if way not in self.out.defaults and not any(re.match(rf"default\s+{way}\b", line, re.I) for _, line in rest):
                self.faults.append(f"it doesn't say what happens to what no rule names: add “default {way} {'block' if way == 'in' else 'allow'}”")
        if self.faults:
            shown = "; ".join(self.faults[:8]) + (f"; and {len(self.faults) - 8} more" if len(self.faults) > 8 else "")
            raise FirewallError(f"the rule file has {'a fault' if len(self.faults) == 1 else 'faults'}: {shown}")
        return self.out

    def list(self, n: int, name: str, text: str) -> None:
        """A list of addresses in a file of its own."""
        m = re.fullmatch(r'list\s*"([^"]+)"', text, re.I)
        if m is None:
            self.fault(n, f'a list is one file: write it like {name} = list "drop.txt"')
        elif not re.fullmatch(r"[a-z][a-z0-9_]{0,19}", name):
            self.fault(n, f"{name} can't be a list's name: it's up to 20 of a to z, 0 to 9 and _")
        else:
            try:
                text = file_text(self.folder / Path(m[1]).expanduser())
                if self.own is None:
                    self.own = own_networks()
                self.out.lists[name] = read_list(text, self.own, m[1])
            except FirewallError as e:
                self.fault(n, e.message)

    def line(self, n: int, line: str) -> None:
        m = re.fullmatch(r"\[\s*(.*?)\s*\]", line)
        if m:
            got = [x.strip().lower() for x in m[1].split(",")]
            if got == ["all"]:
                self.systems = tuple(SYSTEMS)
                return
            got = [{"macos": "mac"}.get(x, x) for x in got]
            for x in got:
                if x not in SYSTEMS:
                    raise ValueError(f"[{x}] isn't a system: it's [windows], [mac], [linux] or [all]")
            self.systems = tuple(got)
            return
        at, tokens = 0, []                                             # each is its text and whether it was in quotes
        while at < len(line):
            t = _TOKEN.match(line, at)
            if t is None:
                raise ValueError("a quote isn't closed")
            at = t.end()
            tokens.append((t[1], True) if t[1] is not None else (t[2] or t[3], False))
        words = [x.lower() if not quoted else x for x, quoted in tokens]
        if words[0] == "default":
            log = len(words) == 4 and words[3] == "log"
            if len(words) != 3 + log or words[1] not in ("in", "out") or words[2] not in (*_ACTIONS, "leave"):
                raise ValueError("a default is like “default in block” or “default out allow”")
            if log and words[2] == "leave":
                raise ValueError("what's left to others can't be logged")
            if self.systems != tuple(SYSTEMS):
                raise ValueError("a default is for every system: put it above the sections")
            if words[1] in self.out.defaults:
                raise ValueError(f"default {words[1]} has been given already")
            self.out.defaults[words[1]] = words[2]
            self.out.logs += (words[1],) * log
            return
        self.rule(line, tokens, words)

    def rule(self, line: str, tokens: list[tuple[str, bool]], words: list[str]) -> None:
        if words[0] not in _ACTIONS:
            raise ValueError(f"a line starts with allow, block, refuse or default, not {tokens[0][0]!r}" + _near(words[0], (*_ACTIONS, "default")))
        if len(words) < 2 or words[1] not in ("in", "out"):
            raise ValueError(f"after {words[0]} comes in or out")
        r = Rule(words[0], words[1], chain="the file", raw=line)
        i = 2

        def some() -> list[str]:
            """A list with commas, from here on."""
            nonlocal i
            got = []
            while i < len(words) and (words[i] not in _WORDS or tokens[i][1]):
                if words[i] == ",":
                    raise ValueError("there's a comma too many")
                got.append(words[i])
                i += 1
                if i < len(words) and words[i] == ",":
                    i += 1
                    if i == len(words):
                        raise ValueError("there's nothing after the last comma")
                else:
                    break
            return got

        def one(word: str) -> str:
            nonlocal i
            if i >= len(words) or words[i] == ",":
                raise ValueError(f"there's nothing after {word}")
            i += 1
            return tokens[i - 1][0]
        used: set[str] = set()
        ports: list[str] = []
        while i < len(words):
            word, quoted = words[i], tokens[i][1]
            i += 1
            if quoted:
                raise ValueError(f"what's “{word}”? A rule's name comes after as, and a program after for")
            if word in ("tcp", "udp", "ping"):
                if r.proto:
                    raise ValueError("the protocol has been given already: write tcp, udp for both")
                protos = [word]
                while i + 1 < len(words) and words[i] == "," and words[i + 1] in ("tcp", "udp"):
                    protos.append(words[i + 1])
                    i += 2
                if "ping" in protos:
                    if len(protos) > 1:
                        raise ValueError("ping has a rule of its own")
                    r.proto, r.icmp = ("icmp", "icmp6"), ("echo-request",)
                    continue
                r.proto = tuple(dict.fromkeys(protos))
                ports = some()
                r.dport = tuple(dict.fromkeys(x for p in ports for x in self.ports(p)))
                continue
            if word in used:
                raise ValueError(f"{word} has been given already")
            if word not in _WORDS:
                if not r.proto and self.port(word, ())[0]:
                    raise ValueError(f"a port needs tcp or udp before it: tcp {word}")
                raise ValueError(f"{word!r} isn't known here" + _near(word, _WORDS))
            used.add(word)
            if word == "log":
                r.log = True
            elif word in ("from", "to"):
                got = some()
                if not got:
                    raise ValueError(f"there's nothing after {word}")
                found = [x for g in got for x in self.addresses(g)]
                setattr(r, "source" if word == "from" else "destination", () if "any" in found else tuple(dict.fromkeys(found)))
            elif word == "on":
                got = some()
                for g in got or [""]:
                    if g not in _NETWORKS:
                        raise ValueError(f"after on comes private, public or domain, not {g!r}. An interface is by: by en0")
                r.profiles = () if set(got) == set(_NETWORKS) else tuple(dict.fromkeys(got))
            elif word == "by":
                name = one(word)
                if not re.fullmatch(r"[\w .:@()-]+", name):
                    raise ValueError(f"{name!r} can't be an interface")
                setattr(r, "came" if r.direction == "in" else "leaves", (name,))
            elif word == "for":
                r.program = one(word)
            else:
                r.name = one(word)
        if not all(x.isprintable() for x in (r.program, r.name)):
            raise ValueError("there's a character in it that can't be shown")
        self.out.rules.append(r)
        self.out.systems.append(self.systems)

    # -- the words in it. Each gives what it stands for, or nothing and what's wrong with it
    def port(self, word: str, seen: tuple[str, ...]) -> tuple[list[str], str]:
        if word in self.names and word not in seen:
            out = []
            for x in self.names[word]:
                got, why = self.port(x.lower(), (*seen, word))
                if not got:
                    return [], why
                out += got
            return out, ""
        first, dash, last = word.partition("-")
        if word in _PORTS:
            return [str(_PORTS[word])], ""
        if not re.fullmatch(r"[0-9]{1,5}(-[0-9]{1,5})?", word):
            return [], f"{word!r} isn't a port" + _near(word, (*self.names, *_PORTS, *_WORDS))
        low, high = int(first), int(last if dash else first)
        if not 1 <= low <= high <= 65535:
            return [], f"{word} isn't a port: they go from 1 to 65535"
        return [str(low) if low == high else f"{low}-{high}"], ""

    def ports(self, word: str) -> list[str]:
        got, why = self.port(word, ())
        if not got:
            raise ValueError(why)
        return got

    def address(self, word: str, seen: tuple[str, ...]) -> tuple[list[str], str]:
        if word.lower() in self.names and word.lower() not in seen:
            out = []
            for x in self.names[word.lower()]:
                got, why = self.address(x, (*seen, word.lower()))
                if not got:
                    return [], why
                out += got
            return out, ""
        if word.lower() in self.out.lists:
            return ["@" + word.lower()], ""
        if word.lower() in ("any", "local"):
            return ["any" if word.lower() == "any" else "LocalSubnet"], ""
        first, dash, last = word.partition("-")
        try:
            if dash:
                low, high = ipaddress.ip_address(first), ipaddress.ip_address(last)
                if low.version != high.version or int(low) > int(high):
                    return [], f"{word} isn't a range: the lower address comes first"
                return [f"{low}-{high}"], ""
            net = ipaddress.ip_network(word)
        except ValueError as e:
            if "host bits" in str(e):
                return [], f"{word} is an address inside a network: write {ipaddress.ip_network(word, strict=False)} for the network, or {word.split('/')[0]} for the one address"
            return [], f"{word!r} isn't an address" + _near(word.lower(), (*self.names, *self.out.lists, "local", "any"))
        return [str(net.network_address) if net.num_addresses == 1 else str(net)], ""

    def addresses(self, word: str) -> list[str]:
        got, why = self.address(word, ())
        if not got:
            raise ValueError(why)
        return got


def _uncomment(line: str) -> str:
    """A line without its comment. A # inside quotes isn't one."""
    quoted = False
    for i, c in enumerate(line):
        if c == '"':
            quoted = not quoted
        elif c == "#" and not quoted:
            return line[:i]
    return line


def _near(word: str, known: Iterable[str]) -> str:
    got = difflib.get_close_matches(word, list(dict.fromkeys(known)), 1, 0.7)
    return f". Did you mean {got[0]}?" if got else ""


def parse_rules(text: str, folder: "str | Path" = ".", own: Sequence[Any] | None = None) -> RuleFile:
    """Read a rule file.

    :param folder: where its lists of addresses are
    :param own: networks that no list may block, besides private ones (this computer's, unless you say)

    :raises FirewallError: something in it can't be read. It says what, and on which lines
    """
    return _Reader(folder, own).read(text)


# ------------------------------------------------------------ writing it out for a system
@dataclass
class Translation:
    """A rule file written out for one system. ``parts`` holds each piece with what it's for, ``notes`` what's worth knowing, and
    ``left_out`` the rules that system can't keep to exactly, with why."""
    system: str
    parts: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    left_out: list[tuple[Rule, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"system": self.system, "parts": [{"for": a, "text": b} for a, b in self.parts], "notes": self.notes,
                "left_out": [{"rule": r.raw, "why": why} for r, why in self.left_out]}


def _apart(r: Rule) -> list[Rule]:
    """A rule that names a list, as one rule for each list and one for its other addresses: together they fit the same."""
    def kinds(items: tuple[str, ...]) -> list[tuple[str, ...]]:
        plain = tuple(x for x in items if not x.startswith("@"))
        return [*([plain] if plain or not items else []), *((x,) for x in items if x.startswith("@"))]
    return [replace(r, source=a, destination=b) for a in kinds(r.source) for b in kinds(r.destination)]


def _versions(name: str, lists: Mapping[str, AddressList]) -> dict[int, bool]:
    """Which versions of IP a list has addresses of."""
    return {4: any(":" not in x for x in lists[name].addresses), 6: any(":" in x for x in lists[name].addresses)}


def _split(items: Iterable[str], networks: Sequence[Any]) -> dict[int, list[Any]]:
    """Addresses as networks, by version, joined where they meet. ``local`` is what it stands for."""
    got: dict[int, list[Any]] = {4: [], 6: []}
    for item in items:
        if item == "LocalSubnet":
            for n in (*networks, ipaddress.ip_network("fe80::/10")):
                got[n.version].append(n)
            continue
        first, dash, last = item.partition("-")
        for n in ipaddress.summarize_address_range(ipaddress.ip_address(first), ipaddress.ip_address(last)) if dash else [ipaddress.ip_network(item)]:
            got[n.version].append(n)
    return {v: list(ipaddress.collapse_addresses(n)) for v, n in got.items()}


def _ports(items: Iterable[str]) -> list[tuple[int, int]]:
    """Ports as ranges, in order, joined where they overlap."""
    out: list[tuple[int, int]] = []
    for low, high in sorted((int(p.partition("-")[0]), int(p.rpartition("-")[2])) for p in items):
        if out and low <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(high, out[-1][1]))
        else:
            out.append((low, high))
    return out


def _families(r: Rule, networks: Sequence[Any], lists: Mapping[str, AddressList]) -> list[tuple[int | None, list[str], list[str]]]:
    """A rule's addresses for each version of IP it's about: nothing for the version if it's about both, whatever the address."""
    if not r.source and not r.destination:
        return [(None, [], [])]
    def side(items: tuple[str, ...]) -> dict[int, list[str]]:
        if items and items[0].startswith("@"):                         # a list by itself: see _apart
            return {v: [f"@list_{items[0][1:]}{v}"] if there else [] for v, there in _versions(items[0][1:], lists).items()}
        return {v: [_plain(n) for n in nets] for v, nets in _split(items, networks).items()}
    a, b = side(r.source), side(r.destination)
    return [(v, a[v], b[v]) for v in (4, 6) if (a[v] or not r.source) and (b[v] or not r.destination)]


def _plain(net: Any) -> str:
    return str(net.network_address) if net.num_addresses == 1 else str(net)


def _in_order(rules: Sequence[Rule]) -> list[Rule]:
    """What stops comes before what lets through, for a firewall that takes the first that fits."""
    return [r for r in rules if r.action != "allow"] + [r for r in rules if r.action == "allow"]


def _cut(name: str, most: int) -> str:
    """A rule's name, no longer than ``most`` bytes."""
    return name.encode("utf-8")[:most].decode("utf-8", "ignore")


def translate(rules: RuleFile, system: str, networks: Sequence[Any] | None = None) -> Translation:
    """Write a rule file out for one system. Nothing is changed: it's text, to read or to use.

    :param system: one of :data:`SYSTEMS`
    :param networks: the networks that ``local`` stands for, as :mod:`ipaddress` has them (Windows works them out by itself)
    """
    if system not in SYSTEMS:
        raise FirewallError(f"{system!r} isn't a system it knows", hint=f"it's one of {', '.join(SYSTEMS)}")
    out = Translation(system)
    ready = []
    for r in rules.on(system):
        parts, why = _ready(r, system, networks, rules)
        ready += parts
        if why:
            out.left_out.append((r, why))
    for x in rules.lists.values():
        out.notes.append(x.text + ".")
        age = x.age()
        if age is not None and age > 7:
            out.notes.append(f"{x.name} was fetched {age} days ago, and lists like it change every day.")
    if system == "windows":
        _windows(out, rules, ready)
    elif system == "mac":
        _mac(out, rules, ready, networks or ())
    else:
        _linux(out, rules, ready, networks or ())
    return out


_NEVER_FITS = "its addresses are IPv4 on one side and IPv6 on the other, so it never fits"
_WINDOWS_MOST = 10_000                                                  # addresses from one list, in all its rules
_AT_ONCE = 400                                                         # and in each rule


def _ready(r: Rule, system: str, networks: Sequence[Any] | None, rules: RuleFile) -> tuple[list[Rule], str]:
    """A rule as the parts a system can take, or none and why it can't keep to it."""
    parts = _apart(r)
    whys = [_cannot(x, system, networks, rules) for x in parts]
    why = next((w for w in whys if w and w != _NEVER_FITS), _NEVER_FITS if all(whys) else "")
    return ([], why) if why else ([x for x, w in zip(parts, whys) if not w], "")


def _cannot(r: Rule, system: str, networks: Sequence[Any] | None, rules: RuleFile) -> str:
    """Why a system can't keep to a rule exactly. Empty if it can."""
    default = rules.defaults["in"]
    named = [x[1:] for x in (*r.source, *r.destination) if x.startswith("@")]
    empty = next((x for x in named if not rules.lists[x].addresses), "")
    if empty:
        return f"there's nothing in the list {empty} that's safe to block"
    if system == "windows":
        if r.program and not re.match(r"[A-Za-z]:\\|%\w+%\\|System$", r.program):
            return "Windows needs the program's whole path, like C:\\Tools\\kiln.exe"
        if any(len(rules.lists[x].addresses) > _WINDOWS_MOST for x in named):
            return f"Windows Firewall gets slow with very long lists, so the most is {_WINDOWS_MOST:,} networks"
        if len(named) > 1:
            return "for Windows, use one list in a rule: from it, or to it"
        return ""
    name = SYSTEMS[system].split()[0]
    if r.profiles:
        return f"only Windows has private and public networks. Say from local, or by and the interface, for {name}"
    if networks is None and "LocalSubnet" in (*r.source, *r.destination):
        return "it isn't known which networks are local there: name them, or write this out on the computer itself"
    for x in (*r.came, *r.leaves):
        if system == "linux" and len(x.encode()) > 15 or " " in x or "(" in x:
            return f"{x!r} can't be an interface's name on {name}"
    if not r.program:
        return "" if _families(r, networks or (), rules.lists) else _NEVER_FITS
    if system == "linux":
        return "nftables can't tell which program a connection is for. hearthglyph firewall --live can, while it runs"
    if r.direction == "out":
        return "macOS can't stop or allow what a program sends"
    if not r.program.startswith("/"):
        return "macOS needs the program's whole path, like /Applications/Kiln.app"
    if any((r.proto, r.source, r.destination, r.came)):
        return "macOS's application firewall only has a yes or no for each program, without ports or addresses"
    if r.action == "allow" and default not in ("allow", "leave"):
        return "pf can't tell which program a connection is for, and with “default in block” it would stop it. Say which ports, without the program"
    return ""


# -- Linux
_NFT_ALWAYS = '''		ct state established,related accept comment "replies"
		{way} "lo" accept comment "stays on this computer"
		icmp type {{ destination-unreachable, time-exceeded, parameter-problem }} accept
		icmpv6 type {{ destination-unreachable, packet-too-big, time-exceeded, parameter-problem, 130-136, 143 }} accept comment "IPv6 needs these"
'''


def _used(rules: Iterable[Rule]) -> list[str]:
    """The lists that some rules name."""
    return list(dict.fromkeys(x[1:] for r in rules for x in (*r.source, *r.destination) if x.startswith("@")))


def _set(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else "{ " + ", ".join(items) + " }"


def _nft_lines(r: Rule, networks: Sequence[Any], lists: Mapping[str, AddressList]) -> list[str]:
    if r.action == "refuse" and not r.icmp and r.proto not in (("tcp",), ("udp",)):      # each has its own way of being told
        return [*_nft_plain(replace(r, proto=("tcp",)), networks, lists), *_nft_plain(replace(r, proto=("udp",)) if r.proto else r, networks, lists)]
    return _nft_plain(r, networks, lists)


def _nft_log(action: str, name: str) -> str:
    """A line that only writes in the log, and not so often that someone could fill the disk."""
    return f'limit rate 10/second burst 50 packets log prefix "{_cut("hearthglyph " + action + " [" + re.sub(chr(34), "", name), 120)}] "'


def _nft_plain(r: Rule, networks: Sequence[Any], lists: Mapping[str, AddressList]) -> list[str]:
    out = []
    does = {"allow": "accept", "block": "drop", "refuse": "reject"}[r.action]
    note = f' comment "{_cut(r.name, 120)}"' if r.name else ""
    for version, source, destination in _families(r, networks, lists):
        ip = "ip6" if version == 6 else "ip"
        where = [f'iifname "{x}"' for x in r.came] + [f'oifname "{x}"' for x in r.leaves]
        where += [f"{ip} saddr {_set(source)}"] if source else []
        where += [f"{ip} daddr {_set(destination)}"] if destination else []
        if r.icmp:
            whats = [w for v, w in ((4, "icmp type echo-request"), (6, "icmpv6 type echo-request")) if version in (None, v)]
        elif r.dport:
            ports = _set([str(a) if a == b else f"{a}-{b}" for a, b in _ports(r.dport)])
            whats = [f"{r.proto[0]} dport {ports}" if len(r.proto) == 1 else f"meta l4proto {_set(r.proto)} th dport {ports}"]
        else:
            whats = [f"meta l4proto {_set(r.proto)}" if r.proto else ""]
        for what in whats:
            if r.log:
                out.append(" ".join(x for x in (*where, what, _nft_log(r.action, r.name or r.raw)) if x))
            tcp = r.action == "refuse" and r.proto == ("tcp",)
            out.append(" ".join(x for x in (*where, what, does + (" with tcp reset" if tcp else "") + note) if x))
    return out


def _linux(out: Translation, rules: RuleFile, ready: Sequence[Rule], networks: Sequence[Any]) -> None:
    text = ["table inet hearthglyph", "delete table inet hearthglyph", "table inet hearthglyph {"]
    for name in _used(ready):
        for v, there in _versions(name, rules.lists).items():
            if there:
                some = [x for x in rules.lists[name].addresses if (":" in x) == (v == 6)]
                text += [f"\tset list_{name}{v} {{", f"\t\ttype ipv{v}_addr; flags interval;", "\t\telements = {"]
                text += ["\t\t\t" + ", ".join(some[i:i + 8]) + "," * (i + 8 < len(some)) for i in range(0, len(some), 8)] + ["\t\t}", "\t}"]
    for way, hook in (("in", "input"), ("out", "output")):
        default = rules.defaults[way]
        text += [f"\tchain {hook} {{", f"\t\ttype filter hook {hook} priority filter; policy {'drop' if default == 'block' else 'accept'};",
                 _NFT_ALWAYS.format(way="iifname" if way == "in" else "oifname").rstrip("\n")]
        if way == "in":
            text.append('\t\tip6 saddr fe80::/10 udp sport 547 udp dport 546 accept comment "an address from the router"')
        else:
            text.append('\t\tip6 daddr ff02::1:2 udp sport 546 udp dport 547 accept comment "asking for an address"')
            text.append('\t\tip saddr 0.0.0.0 ip daddr 255.255.255.255 udp sport 68 udp dport 67 accept comment "asking for an address"')
        text += ["\t\t" + line for r in _in_order(ready) if r.direction == way for line in _nft_lines(r, networks, rules.lists)]
        if way in rules.logs:
            text.append("\t\t" + _nft_log(default, "no rule names it"))
        if default == "refuse":
            text += ["\t\tmeta l4proto tcp reject with tcp reset", "\t\treject"]
        text.append("\t}")
    out.parts.append(("nftables: a table of its own, which replaces only itself", "\n".join([*text, "}"]) + "\n"))
    out.notes.append("Other tables still count: whatever ufw, firewalld or nftables.conf stop stays stopped, even if it's allowed here.")
    out.notes.append("What passes through this computer, such as for containers, isn't touched.")


# -- macOS
def _pf_lines(r: Rule, networks: Sequence[Any], lists: Mapping[str, AddressList]) -> list[str]:
    does = {"allow": "pass", "block": "block drop", "refuse": "block return"}[r.action]
    out = []
    ports = _set([str(a) if a == b else f"{a}:{b}" for a, b in _ports(r.dport)]) if r.dport else ""
    for version, source, destination in _families(r, networks, lists):
        for v in (4, 6) if r.icmp and version is None else (version,):
            words = [does, r.direction, *(["log"] if r.log else []), "quick"]
            words += [f"on {x}" for x in (*r.came, *r.leaves)]
            words += [{4: "inet", 6: "inet6"}[v]] if v else []
            words += [f"proto {'icmp' if v == 4 else 'icmp6'}"] if r.icmp else [f"proto {_set(r.proto)}"] if r.proto else []
            sides = ["any" if not x else f"<{x[0][1:-1]}>" if x[0].startswith("@") else _set(x) for x in (source, destination)]     # one table holds both versions
            words.append(f"from {sides[0]} to {sides[1]}")
            words += [f"port {ports}"] if ports else []
            words += [f"{'icmp' if v == 4 else 'icmp6'}-type echoreq"] if r.icmp else []
            words += ["keep state"] if r.action == "allow" else []
            words += [f'label "{_cut(re.sub(r"[$]", "", r.name), 60)}"'] if r.name else []
            out.append(" ".join(words))
    return out


def _mac(out: Translation, rules: RuleFile, ready: Sequence[Rule], networks: Sequence[Any]) -> None:
    text = ["pass quick on lo0 all", "pass quick inet6 proto icmp6 all icmp6-type { 1, 2, 3, 4, 130, 131, 132, 133, 134, 135, 136 } keep state",
            "pass in quick inet6 proto udp from fe80::/10 port 547 to any port 546 keep state"]
    for name in reversed(_used(ready)):
        some = rules.lists[name].addresses
        text.insert(0, f"table <list_{name}> {{ " + ", \\\n  ".join(", ".join(some[i:i + 8]) for i in range(0, len(some), 8)) + " }")
    programs = [r for r in ready if r.program]
    text += [line for r in _in_order(ready) if not r.program for line in _pf_lines(r, networks, rules.lists)]
    for way in ("in", "out"):
        log = "log " if way in rules.logs else ""
        if rules.defaults[way] == "leave":                             # whatever comes after hearthglyph's rules decides
            continue
        text.append({"allow": f"pass {way} {log}quick all keep state", "block": f"block drop {way} {log}quick all", "refuse": f"block return {way} {log}quick all"}[rules.defaults[way]]
                    + (' label "no rule names it"' if log else ""))
    out.parts.append(("pf: a set of rules of its own", "\n".join(text) + "\n"))
    if programs:
        tool, lines = "/usr/libexec/ApplicationFirewall/socketfilterfw", []
        for r in _in_order(programs):
            path = "'" + r.program.replace("'", "'\\''") + "'"
            lines += [f"{tool} --add {path}", f"{tool} --{'unblockapp' if r.action == 'allow' else 'blockapp'} {path}"]
        out.parts.append(("the application firewall, for rules about programs", "\n".join(lines) + "\n"))
    out.notes.append("macOS's application firewall still has its own say: with it on, a program that isn't on its list may be stopped, or asked about.")


# -- Windows
def _ps(text: str) -> str:
    """Text in quotes for PowerShell, which takes curly ones for quotes too."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def _pieces(r: Rule, lists: Mapping[str, AddressList]) -> list[Rule]:
    """A rule that names a list, as several with some of its addresses each: Windows has no lists of its own."""
    side = next((x for x in ("source", "destination") if getattr(r, x)[:1] and getattr(r, x)[0].startswith("@")), "")
    if not side:
        return [r]
    some = lists[getattr(r, side)[0][1:]].addresses
    many = (len(some) + _AT_ONCE - 1) // _AT_ONCE
    return [replace(r, name=(r.name or r.raw) + (f" ({n + 1} of {many})" if many > 1 else ""), **{side: some[n * _AT_ONCE:(n + 1) * _AT_ONCE]}) for n in range(many)]


def _windows(out: Translation, rules: RuleFile, ready: Sequence[Rule]) -> None:
    text = []
    refused = False
    for r in (part for one in ready for part in _pieces(one, rules.lists)):
        words = [f"New-NetFirewallRule -Group 'hearthglyph' -DisplayName {_ps(r.name or r.raw)} -Direction {'Inbound' if r.direction == 'in' else 'Outbound'}"
                 f" -Action {'Allow' if r.action == 'allow' else 'Block'}"]
        refused = refused or r.action == "refuse"
        here, there = ("Destination", "Source") if r.direction == "in" else ("Source", "Destination")
        for side, name in (("Local", here), ("Remote", there)):
            got = getattr(r, name.lower())
            if got:
                words.append(f"-{side}Address {','.join(map(_ps, got))}")
        words += [f"-Profile {','.join(p.capitalize() for p in r.profiles)}"] if r.profiles else []
        words += [f"-InterfaceAlias {_ps(x)}" for x in (*r.came, *r.leaves)]
        words += [f"-Program {_ps(r.program)}"] if r.program else []
        for proto in r.proto or ("",):
            more = []
            if proto.startswith("icmp"):
                version = 4 if proto == "icmp" else 6
                if any(items and "LocalSubnet" not in items and not _split(items, ())[version] for items in (r.source, r.destination)):
                    continue                                           # its addresses are all of the other version
                more = [f"-Protocol ICMPv{version} -IcmpType {8 if version == 4 else 128}"]
            elif proto:
                more = [f"-Protocol {proto.upper()}"]
                if r.dport:
                    more.append(f"-{'Local' if r.direction == 'in' else 'Remote'}Port {','.join(_ps(p) for p in r.dport)}")
            text.append(" ".join((*words, *more)))
    ends = " ".join(f"-Default{word}Action {'Allow' if rules.defaults[way] == 'allow' else 'Block'}" for way, word in (("in", "Inbound"), ("out", "Outbound")) if rules.defaults[way] != "leave")
    logged = {r.action == "allow" for r in ready if r.log} | {rules.defaults[way] == "allow" for way in rules.logs}
    ends += "".join(f" -Log{word} True" for word, allow in (("Blocked", False), ("Allowed", True)) if allow in logged)
    if ends:
        text.append(f"Set-NetFirewallProfile -Profile Domain,Private,Public -Enabled True {ends.strip()}")
    if logged:
        out.notes.append("Windows can't log for one rule: it logs everything that's " + " and ".join(w for w, allow in (("blocked", False), ("let through", True)) if allow in logged) + ".")
    out.parts.append(("PowerShell, as an administrator: a group of rules of its own", "\n".join(text) + "\n"))
    if refused or "refuse" in rules.defaults.values():
        out.notes.append("Windows can't refuse a connection. It blocks it without a word instead.")
    out.notes.append("Rules that are there already still count: what another rule lets in is let in, unless a rule here blocks it.")


# -------------------------------------------------------------- against what's there now
@dataclass
class Difference:
    """A connection that the rules there now and the file treat differently: ``now`` and ``then`` are verdicts (empty for "it depends"),
    ``rule`` is what the example was taken from, in the file or in the firewall, and None for what no rule names."""
    asked: Connection
    now: str
    then: str
    rule: Rule | None = None
    mine: bool = False

    @property
    def kind(self) -> str:
        """``opens``, ``closes``, or ``unsure``."""
        if not self.now or not self.then:
            return "unsure"
        return "opens" if self.then == "allow" else "closes"

    @property
    def text(self) -> str:
        """In plain words."""
        where = "" if self.rule is None else f"  ({'the file' if self.mine else 'now'}: {self.rule.raw if self.mine else self.rule.name or self.rule.text})"
        return f"{self.asked.text}: {_DOES[self.now]} now, {_DOES[self.then]} by the file{where}"

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "connection": self.asked.text, "now": self.now, "then": self.then,
                "rule": None if self.rule is None else self.rule.to_dict(), "in_the_file": self.mine}


_DOES = {"allow": "let through", "block": "blocked", "refuse": "turned away", "ask": "you're asked", "": "it depends"}


def in_few_lines(found: Sequence[Difference]) -> list[str]:
    """Differences in plain words. Those that differ only in their program share a line."""
    groups: dict[Any, list[Difference]] = {}
    for d in found:
        c = replace(d.asked, program="", services=None)
        groups.setdefault((c.text, d.now, d.then, d.mine) if d.asked.program else id(d), []).append(d)
    out = []
    for some in groups.values():
        d = some[0]
        names = list(dict.fromkeys(re.split(r"[\\/]", x.asked.program)[-1] for x in some))
        if len(some) == 1:
            out.append(d.text)
            continue
        out.append(f"{replace(d.asked, program='', services=None).text}, for {len(some)} programs: {_DOES[d.now]} now, {_DOES[d.then]} by the file")
        out.append("    " + ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else ""))
    return out


def _examples(r: Rule, near: str, sets: Mapping[str, Sequence[str]]) -> list[Connection]:
    """Connections that a rule is about: one for each protocol, port and version of IP it names."""
    out = []

    def places(items: Sequence[str], mine: bool) -> dict[int, str]:
        got: dict[int, str] = {}
        for item in items:
            if item.startswith("@") and sets.get(item[1:]):            # a list: the first in it stands for them all
                item = sets[item[1:]][0]
            if item.lower() == "localsubnet":
                got.setdefault(4, near)
                continue
            try:
                ip = ipaddress.ip_network(item, strict=False)[0] if "-" not in item else ipaddress.ip_address(item.split("-")[0].strip())
                if "/" in item and ipaddress.ip_network(item, strict=False).num_addresses > 1:
                    ip += 1
            except ValueError:
                continue
            got.setdefault(ip.version, _FAR[ip.version] if item in ("0.0.0.0/0", "::/0") else str(ip))
        return got or ({4: ""} if mine or items else {4: _FAR[4]})
    if r.icmp and not any(x.split(":")[0] in ("echo-request", "echoreq", "8", "128", "*") for x in r.icmp):
        return []                                                      # not a ping, and that's the only kind that can be asked about
    sources, targets = places(r.source, r.direction == "out"), places(r.destination, r.direction != "out")
    versions = [v for v in (4, 6) if (v in sources or sources == {4: ""}) and (v in targets or targets == {4: ""})]
    for v in versions:
        for proto in [p for p in r.proto if p in ("tcp", "udp")] or ([] if r.proto and "icmp" not in r.proto else ["icmp"] if r.proto else ["tcp"]):
            for item in r.dport if proto != "icmp" and r.dport else ("",):
                first = item.partition("-")[0]
                if item and not first.isdigit():
                    continue
                port = None if proto == "icmp" else int(first) if item else 47111
                out.append(Connection(r.direction, proto, port, sources.get(v, sources.get(4, "")), targets.get(v, targets.get(4, "")), program=r.program,
                                      services=(r.service,) if r.service else None, network=r.profiles[0] if len(r.profiles) == 1 else "",
                                      interface=(*r.came, *r.leaves, "")[0]))
    return out


def compare(rules: RuleFile, walls: Sequence[Firewall], here: Here | None = None, system: str = "") -> tuple[list[Difference], int]:
    """Hold a rule file up against the rules a computer has now. It tries a connection for each rule in both, and one that no rule names,
    and gives those that would be treated differently, and how many came out the same. Firewalls that couldn't be read are left out.

    :param here: what's known about the computer (:func:`~hearthglyph.bench.allowed.this_computer`)
    :param system: which rules in the file to use (this computer's, unless you say)
    """
    here = here or Here()
    system = system or this_system() or "linux"
    walls = [w for w in walls if not w.problem and w.on is not None]
    if not walls:
        raise FirewallError("the rules there now couldn't be read, so there's nothing to compare with", hint="on macOS and Linux it needs sudo")
    file = rules.firewall(system)
    active = [p.name for w in walls for p in w.profiles if p.active]
    for p in file.profiles:
        p.active = p.name in active if active else None
    near = next((str(n[-2]) for n in here.networks or () if n.version == 4 and n.num_addresses > 2 and not n.is_loopback), "192.168.1.254")
    if here.networks is None:
        here = Here((ipaddress.ip_network(near + "/24", strict=False),), here.listening, here.look)
    tries: list[tuple[Connection, Rule | None, bool]] = [(Connection("in", "tcp", 47111, _FAR[4]), None, False), (Connection("out", "tcp", 47111, "", _FAR[4]), None, False)]
    tries += [(c, r, True) for r in file.rules for c in _examples(r, near, file.sets)]
    for wall in walls:
        ours = [r for r in wall.rules if r.enabled and wall.on and r.action in ("allow", "block", "refuse") and r.direction in ("in", "out")
                and not r.also and not r.but and not r.sport and not (r.state and "new" not in r.state)]
        tries += [(c, r, False) for r in ours for c in _examples(r, near, wall.sets)]
    out, same = [], 0
    seen: set[str] = set()
    for c, r, mine in tries:
        if c.loopback or "lo" in (c.interface, c.interface.rstrip("0")) or c.network and active and c.network not in active:
            continue
        if c.text + repr(c.services) in seen:
            continue
        seen.add(c.text + repr(c.services))
        would = decide(file, c, here)
        now, then = overall([decide(w, c, here) for w in walls]), would.verdict
        if then and would.ways[-1].rule is None and rules.defaults.get(c.direction) == "leave":
            then = now
        stops = ("block", "refuse")
        if now == then or now in stops and then in stops:
            same += 1
        else:
            out.append(Difference(c, now, then, r, mine))
    kinds = ("opens", "closes", "unsure")
    return sorted(out, key=lambda d: kinds.index(d.kind)), same
