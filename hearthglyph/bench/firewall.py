"""Firewall: the rules of the firewall this computer already has, read into one form. Nothing is changed.

::

    for wall in read_firewalls():              # this computer's
        print(wall.name, wall.on, wall.default("in"))
        for rule in wall.rules:
            print(rule.text)                   # allow in tcp to port 22 from 192.168.0.0/16
    walls = read_file("server.nft")            # saved elsewhere with: sudo nft list ruleset

It reads nftables on Linux (which holds the rules ufw, firewalld and newer iptables make too), pf and the
application firewall on macOS, and Windows Firewall. nftables and pf only answer an administrator.

Firewalls differ in how they choose between rules, so :attr:`Firewall.order` says which way this one does. What a
rule asks for that has no place in the common form is kept in :attr:`Rule.also`, in the firewall's own words: a rule
with something there applies to less than its other fields say.
"""
from __future__ import annotations

import csv
import io
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthglyphException
from .ports import SERVICES

__all__ = ["read_firewalls", "read_file", "read_text", "Firewall", "Chain", "Rule", "Profile", "FirewallError", "parse_nft", "parse_pf",
           "parse_alf", "parse_windows", "parse_reg", "firewalls_csv", "ACTIONS", "ORDERS"]

#: What a rule can do, and what that means.
ACTIONS = {
    "allow": "lets it through",
    "block": "drops it without a word",
    "refuse": "turns it away, and says so",
    "ask": "asks the person at the computer",
    "jump": "goes on to another set of rules, then comes back",
    "goto": "goes on to another set of rules, and doesn't come back",
    "return": "stops here, and goes back to where it was sent from",
    "queue": "hands it to a program to decide",
    "note": "only counts or logs it, and carries on",
    "unread": "couldn't be read",
}
#: How a firewall chooses between rules that fit.
ORDERS = {
    "first": "The first rule that fits decides.",
    "last": "The last rule that fits decides, unless one marked quick comes first.",
    "block": "A rule that blocks beats one that allows, whatever their order.",
    "program": "Each program has one answer.",
}
_WAYS = ("in", "out", "forward")
_MOST = 5000                                                           # members of one set that are kept


class FirewallError(HearthglyphException):
    """The rules can't be read."""


@dataclass
class Rule:
    """One rule. An empty field means anything will do. Ports are numbers, ranges (``8000-8010``) or the firewall's own
    words; addresses are addresses, networks, ranges, sets (``@office``) or words (``LocalSubnet``). ``also`` holds what else has to
    be so, ``more`` what it says that doesn't narrow it, and ``about`` the firewall's own explanation of it, if it has one."""
    action: str
    direction: str = ""                                                # in, out, forward, or "" for any
    proto: tuple[str, ...] = ()
    source: tuple[str, ...] = ()
    sport: tuple[str, ...] = ()
    destination: tuple[str, ...] = ()
    dport: tuple[str, ...] = ()
    came: tuple[str, ...] = ()                                         # the interface it came in on
    leaves: tuple[str, ...] = ()                                       # and the one it leaves by
    state: tuple[str, ...] = ()                                        # new, established, related, invalid
    icmp: tuple[str, ...] = ()
    program: str = ""
    service: str = ""
    profiles: tuple[str, ...] = ()                                     # Windows: the kinds of network it's for
    family: str = ""                                                   # ip4 or ip6
    but: tuple[str, ...] = ()                                          # fields that mean "anything but"
    also: tuple[str, ...] = ()
    enabled: bool = True
    quick: bool = False
    target: str = ""                                                   # where a jump goes
    name: str = ""
    group: str = ""
    chain: str = ""
    raw: str = ""                                                      # as the firewall wrote it
    more: tuple[str, ...] = ()
    about: str = ""
    log: bool = False                                                  # it's written in the firewall's log

    def _some(self, name: str, most: int = 4) -> str:
        got = getattr(self, name)
        text = ",".join(got[:most]) + (f" and {len(got) - most} more" if len(got) > most else "")
        return ("not " if name in self.but else "") + text

    def _end(self, address: str, port: str) -> str:
        where = self._some(address) if getattr(self, address) else ""
        return " ".join(x for x in (where, f"port {self._some(port)}" if getattr(self, port) else "") if x)

    @property
    def text(self) -> str:
        """The rule in one line of plain words."""
        if self.action == "unread":
            return f"couldn't read: {self.raw}"
        out = [self.action + (f" {self.target}" if self.target else ""), "in or out" if self.direction == "any" else self.direction, {"ip4": "IPv4", "ip6": "IPv6"}.get(self.family, "")]
        out.append(self._some("proto") if self.proto else "")
        for word, end in (("from", self._end("source", "sport")), ("to", self._end("destination", "dport"))):
            out.append(f"{word} {end}" if end else "")
        for word, name in (("came by", "came"), ("leaves by", "leaves"), ("type", "icmp"), ("when", "state"), ("on", "profiles")):
            if getattr(self, name):
                out.append(f"{word} {self._some(name)}" + (" networks" if name == "profiles" else ""))
        out.append(f"for {self.program}" if self.program else "")
        out.append(f"service {self.service}" if self.service else "")
        out.append(f"only if: {'; '.join(self.also)}" if self.also else "")
        return " ".join(x for x in out if x)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in fields(self):
            v = getattr(self, f.name)
            if v or f.name in ("action", "enabled"):
                out[f.name] = list(v) if isinstance(v, tuple) else v
        return out


@dataclass
class Chain:
    """Rules looked at together. ``direction`` is empty for one that's only reached by a jump, and ``default`` is what
    happens when no rule in it decides (empty if it says nothing). ``table`` is what its sets belong to, and ``hook``
    is where in its way through the system nftables looks at a packet (``input``, ``prerouting``...)."""
    name: str
    direction: str = ""
    default: str = ""
    rules: list[Rule] = field(default_factory=list)
    priority: int = 0
    table: str = ""
    hook: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "direction": self.direction, "default": self.default, "priority": self.priority, "table": self.table, "hook": self.hook,
                "rules": [r.to_dict() for r in self.rules]}


@dataclass
class Profile:
    """Windows' settings for one kind of network (``domain``, ``private`` or ``public``). ``active`` says whether the
    computer is on one now, or None if that isn't known, and ``shut`` that everything coming in is blocked,
    whatever the rules allow. If ``local`` is False, only the organisation's rules count there."""
    name: str
    on: bool = True
    incoming: str = "block"
    outgoing: str = "allow"
    shut: bool = False
    active: bool | None = None
    local: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class Firewall:
    """A firewall and its rules. ``on`` is None if that couldn't be told, and ``problem`` says why its rules couldn't
    be read. ``order`` is one of :data:`ORDERS`."""
    kind: str                                                          # nftables, pf, macos or windows, or rules for a rule file
    name: str
    on: bool | None = None
    order: str = "first"
    chains: list[Chain] = field(default_factory=list)
    profiles: list[Profile] = field(default_factory=list)
    settings: dict[str, str] = field(default_factory=dict)
    sets: dict[str, tuple[str, ...]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    problem: str = ""

    @property
    def rules(self) -> list[Rule]:
        """Every rule, those turned off included."""
        return [r for c in self.chains for r in c.rules]

    def members(self, name: str, table: str = "") -> tuple[str, ...] | None:
        """What's in a set that a rule names (``@office``), or None if that isn't known."""
        name = name.lstrip("@")
        return self.sets.get(f"{table} {name}" if table else name)

    def default(self, direction: str) -> str:
        """What happens ``in``, ``out`` or ``forward`` when no rule decides: allow, block, ask, or empty if it isn't known
        or (on Windows) differs between the networks the computer may be on."""
        if self.problem or self.on is None:
            return ""
        if not self.on:
            return "allow"
        if self.profiles:
            if direction == "forward":                                 # Windows has no setting for that
                return ""
            now = [p for p in self.profiles if p.active] or self.profiles
            said = {"allow" if not p.on else p.incoming if direction == "in" else p.outgoing for p in now}
            return said.pop() if len(said) == 1 else ""
        said = {c.default for c in self.chains if c.direction in (direction, "any")}
        return next((a for a in ("block", "ask") if a in said), "allow")

    @property
    def summary(self) -> str:
        """Whether it's on, and what it does when no rule decides."""
        if self.problem:
            return self.problem
        if self.on is None:
            return "can't tell if it's on"
        if not self.on:
            return "off: it lets everything through"
        if self.kind == "rules":
            return f"what no rule names is, coming in, {self.default('in')}ed; going out, {self.default('out')}ed".replace("refuseed", "refused")
        if self.profiles:
            parts = []
            for p in self.profiles:
                does = "off" if not p.on else "shut to everything coming in" if p.shut else f"incoming {_does(p.incoming)}, outgoing {_does(p.outgoing)}"
                parts.append(f"{p.name}{' (now)' if p.active else ''}: {does}")
            return "on. Unless a rule says otherwise, " + "; ".join(parts)
        ways = [w for w in _WAYS if w != "forward" or any(c.direction == w for c in self.chains)]
        if self.kind == "macos":
            ways = ["in"]
        words = {"in": "incoming", "out": "outgoing", "forward": "passing through"}
        return "on. Unless a rule says otherwise, " + ", ".join(f"{words[w]} {_does(self.default(w))}" for w in ways)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "on": self.on, "order": self.order, "problem": self.problem,
                "default": {w: self.default(w) for w in _WAYS}, "profiles": [p.to_dict() for p in self.profiles],
                "settings": self.settings, "notes": self.notes, "sets": {k: list(v) for k, v in self.sets.items()},
                "chains": [c.to_dict() for c in self.chains]}


def _does(action: str) -> str:
    return {"allow": "is let through", "block": "is blocked", "ask": "asks you"}.get(action, "isn't known")


def _clean(text: str) -> str:
    """Text without control characters, so that a rule's name can't work the terminal."""
    return "".join(c if c.isprintable() or c in "\n\t" else "?" for c in text.replace("\r\n", "\n"))


# ------------------------------------------------------------------- nftables
_NFT_TOKEN = re.compile(r'"[^"]*"|[{},]|[^\s{},]+')
_NFT_HOOKS = {"input": "in", "prerouting": "in", "ingress": "in", "output": "out", "postrouting": "out", "egress": "out", "forward": "forward"}
_NFT_PRIORITY = {"raw": -300, "mangle": -150, "dstnat": -100, "filter": 0, "security": 50, "srcnat": 100, "out": 100}
_NFT_ENDS = {"accept": "allow", "drop": "block", "reject": "refuse", "jump": "jump", "goto": "goto", "return": "return", "queue": "queue"}
_NFT_STOPS = set(_NFT_ENDS) | {"continue", "counter", "log", "comment"}
_NFT_OPS = ("!=", "==", "<", ">", "<=", ">=")
_NFT_PROTOS = {"ipv6-icmp": "icmp6", "icmpv6": "icmp6", "1": "icmp", "6": "tcp", "17": "udp", "58": "icmp6"}


def _strip_handle(line: str) -> str:
    return re.sub(r"\s+# handle \d+\s*$", "", line.rstrip())


def _statements(text: str) -> Iterable[str]:
    """nftables' text as one statement at a time: ``… {`` to open a block, ``}`` to close it, and whole rules."""
    held = ""
    for line in text.splitlines():
        line = _strip_handle(line).strip()
        if not held and (not line or line.startswith("#")):
            continue
        held = f"{held} {line}".strip()
        bare = re.sub(r'"[^"]*"', "", held)
        deep = bare.count("{") - bare.count("}")
        if re.match(r"(table|chain|set|map|flowtable|counter|quota|limit|ct \w+|secmark|synproxy)\b[^{}]*\{$", bare):
            yield held
            held = ""
        elif deep <= 0:
            yield held
            held = ""
    if held:
        yield held


_NOT_PRINTED = "that's written the way people write nftables files, not the way nft prints them, so parts could be missed"
_PRINT_IT = "load it and save what this prints: sudo nft list ruleset"


class _NftRule:
    """Reads one nftables rule."""

    def __init__(self, text: str, chain: str, direction: str, family: str):
        self.t = _NFT_TOKEN.findall(text)
        self.i = 0
        self.r = Rule("note", direction, chain=chain, raw=text, family={"ip": "ip4", "ip6": "ip6"}.get(family, ""))
        self.also: list[str] = []
        self.table: list[Rule] | None = None                           # the rules a verdict map comes to

    def peek(self, n: int = 0) -> str:
        return self.t[self.i + n] if self.i + n < len(self.t) else ""

    def values(self) -> tuple[str, ...]:
        """A value, a list with commas, or a set in braces."""
        out: list[str] = []
        if self.peek() == "{":
            self.i += 1
            part: list[str] = []
            deep = 1
            while self.i < len(self.t):
                tok = self.t[self.i]
                self.i += 1
                deep += (tok == "{") - (tok == "}")
                if deep == 0:
                    break
                if tok == "," and deep == 1:
                    out.append(" ".join(part))
                    part = []
                else:
                    part.append(tok.strip('"'))
            out.append(" ".join(part))
            return tuple(x for x in out if x)
        while self.i < len(self.t):
            out.append(self.t[self.i].strip('"'))
            self.i += 1
            if self.peek() != ",":
                break
            self.i += 1
        return tuple(out)

    def leave(self, start: int) -> None:
        """Keep everything from ``start`` to the next statement we know as words, since it can't be placed."""
        deep = 0
        self.i = max(self.i, start + 1)
        for tok in self.t[start:self.i]:
            deep += (tok == "{") - (tok == "}")
        while self.i < len(self.t) and (deep > 0 or self.t[self.i] not in _NFT_STOPS):
            deep += (self.t[self.i] == "{") - (self.t[self.i] == "}")
            self.i += 1
        if "vmap" in self.t[start:self.i]:                             # what it does is in there too
            self.r.action = "unread"
        self.keep(start)

    def keep(self, start: int) -> None:
        """Keep what's been read since ``start`` as words."""
        self.also.append(" ".join(self.t[start:self.i]).replace(" ,", ","))

    def phrase(self) -> bool:
        """Read past one condition that has no place of its own but whose end is known, and keep it as words. Without this,
        what comes after it would be taken for a part of it."""
        a, b, start = self.peek(), self.peek(1), self.i
        fine = True
        if a == "limit" and b == "rate":
            self.i += 3 + (self.peek(2) == "over")
            if self.peek().startswith(("bytes/", "kbytes/", "mbytes/")):
                self.i += 1
            if self.peek() == "burst":
                self.i += 3
        elif a == "xt" and b == "match":
            self.i += 3
        else:
            if a == "fib":
                while self.i < len(self.t) and self.t[self.i] not in ("type", "oif", "oifname"):
                    self.i += 1
                self.i += 1
            elif a in ("meta", "ether", "ip", "ip6", "icmp", "icmpv6") or a == "tcp" and b == "flags" or a == "ct" and b in ("mark", "status", "zone", "direction"):
                self.i += 2
            else:
                return False
            self.i += self.peek() in _NFT_OPS
            fine = self.peek() not in ("", ".", "&", "|", "^", "and", "or", "xor", "/", "set", "vmap", "map") and self.peek() not in _NFT_STOPS
            if fine:
                self.values()
                if a == "tcp" and self.peek() == "/":
                    self.i += 1
                    self.values()
                fine = self.peek() not in (".", "&", "|", "^", "<<", ">>", "and", "or", "xor", "/", "map", "vmap") and self.peek() not in _NFT_OPS
        if not fine:
            self.i = start
            return False
        self.keep(start)
        return True

    def put(self, name: str, start: int, only: bool = True) -> bool:
        """Read ``[op] value`` into a field. False if it has to be left as words."""
        if self.peek() in (".", "&", "|", "^", "and", "or", "xor", "/", "") or self.peek() in _NFT_STOPS:
            return False
        op = self.t[self.i] if self.peek() in _NFT_OPS else ""
        self.i += bool(op)
        got = self.values()
        if self.peek() in ("/", ".", "&", "|"):                        # tcp flags syn / fin,syn: more than a value
            return False
        if op in ("<", ">", "<=", ">=") and name in ("sport", "dport") and len(got) == 1 and got[0].isdigit():
            n = int(got[0])
            low, high = {"<": (0, n - 1), "<=": (0, n), ">": (n + 1, 65535), ">=": (n, 65535)}[op]
            if not 0 <= low <= high <= 65535:
                return False
            got = (f"{low}-{high}" if low != high else str(low),)
        elif op in ("<", ">", "<=", ">="):
            return False
        if name == "proto":
            got = tuple(_NFT_PROTOS.get(x, x) for x in got)
        if getattr(self.r, name) and not (getattr(self.r, name) == got and (name in self.r.but) == (op == "!=")):
            return False                                               # a second word on the same thing
        setattr(self.r, name, got)
        if op == "!=" and name not in self.r.but:
            self.r.but += (name,)
        return True

    def proto(self, name: str) -> bool:
        """The rule is about this protocol. False if it said something else before."""
        had = self.r.proto
        if not had or (name in had and "proto" not in self.r.but):
            self.r.proto = (name,)
            return True
        return False

    def vmap(self) -> None:
        """What a verdict map says: one rule for each value."""
        self.table = []
        self.i += 1
        if self.peek() != "{":
            self.r.action = "unread"
            return
        for entry in self.values():
            value, _, verdict = entry.rpartition(" : ")
            words = verdict.split()
            action = _NFT_ENDS.get(words[0] if words else "", "note" if verdict == "continue" else "unread")
            self.table.append(replace(self.r, action=action, target=words[1] if len(words) > 1 else "", raw=self.r.raw, name=value))

    def select(self) -> bool:
        """Read one thing a rule matches on. False if the next word isn't one we have a place for."""
        a, b, start = self.peek(), self.peek(1), self.i
        name = ""
        fine = True
        if a in ("ip", "ip6") and b in ("saddr", "daddr", "protocol", "nexthdr"):
            name = {"saddr": "source", "daddr": "destination"}.get(b, "proto")
            if name != "proto":
                fine = self.r.family in ("", "ip4" if a == "ip" else "ip6")
                self.r.family = self.r.family or ("ip4" if a == "ip" else "ip6")
            self.i += 2
        elif a in ("tcp", "udp", "th", "sctp", "dccp", "udplite") and b in ("sport", "dport"):
            name = b
            fine = a == "th" or self.proto(a)
            self.i += 2
        elif a in ("icmp", "icmpv6") and b == "type":
            name = "icmp"
            fine = self.proto(_NFT_PROTOS.get(a, a))
            self.i += 2
        elif a == "meta" and b in ("l4proto", "iifname", "oifname", "iif", "oif", "nfproto"):
            self.i += 1
            a = b
            if a == "nfproto" and self.peek(1) in ("ipv4", "ipv6") and self.r.family == "":
                self.r.family = "ip4" if self.peek(1) == "ipv4" else "ip6"
                self.i += 2
                return True
        elif a == "ct" and b == "state":
            name = "state"
            self.i += 2
        if not name:
            name = {"l4proto": "proto", "iifname": "came", "iif": "came", "oifname": "leaves", "oif": "leaves"}.get(a, "")
            if not name:
                return False
            self.i += 1
        if self.peek() == "vmap" and fine:
            before = self.i
            self.vmap()
            if self.table and not getattr(self.r, name):
                for r in self.table:
                    value = r.name
                    r.name = ""
                    setattr(r, name, (_NFT_PROTOS.get(value, value) if name == "proto" else value,))
            else:
                self.table = None
                self.i = before
                self.r.action = "unread"
                self.leave(start)
            return True
        if not fine or not self.put(name, start):
            self.leave(start)
        return True

    def read(self) -> list[Rule]:
        r = self.r
        while self.i < len(self.t):
            tok, start = self.t[self.i], self.i
            if tok in _NFT_ENDS:
                self.i += 1
                r.action = _NFT_ENDS[tok]
                if tok in ("jump", "goto"):
                    r.target = self.peek().strip('"')
                    self.i += 1
                elif tok in ("reject", "queue"):                       # with tcp reset, to 1: how, not what
                    while self.i < len(self.t) and self.t[self.i] != "comment":
                        self.i += 1
            elif tok == "continue":
                self.i += 1
            elif tok == "counter":
                self.i += 1
                if self.peek() == "name":
                    self.i += 2
                while self.peek() in ("packets", "bytes"):
                    self.i += 2
            elif tok == "log":
                r.log = True
                self.i += 1
                while self.peek() in ("prefix", "level", "group", "snaplen", "queue-threshold", "flags"):
                    self.i += 2
                    while self.peek() == ",":
                        self.i += 2
            elif tok == "comment":
                r.name = self.peek(1).strip('"')
                for made in self.table or ():
                    made.name = r.name
                self.i += 2
            elif tok in ("add", "update", "delete") and self.peek(1).startswith("@") and self.peek(2) == "{":
                self.i += 2                                            # keeps a list, and changes nothing here
                self.values()
            elif self.table is not None:                               # nothing should follow a verdict map
                self.i += 1
                self.also.append(tok)
            elif not self.select() and not self.phrase():
                self.leave(start)
        r.also = tuple(self.also)
        if any("vmap" in a.split() for a in r.also):
            r.action = "unread"
        if self.table is not None and r.action != "unread":
            for made in self.table:
                made.also = r.also
            return self.table
        return [r]


def parse_nft(text: str) -> Firewall:
    """Read what ``nft list ruleset`` prints (``-a`` or not). Rules that only change addresses are counted, not listed.

    :raises FirewallError: it's a file written by hand, in ways that nft never prints
    """
    wall = Firewall("nftables", "nftables", order="first")
    table = family = ""
    chain: Chain | None = None
    holds = ""                                                         # the set being read
    kind = ""
    nat = 0
    skipped: set[str] = set()
    depth: list[str] = []
    for line in _statements(_clean(text)):
        if line == "}":
            if depth:
                depth.pop()
            if not depth or depth[-1] == "table":
                chain, holds = None, ""
            continue
        m = re.match(r'table (?:(\w+) )?(\S+) \{$', line)
        if m:
            family = m.group(1) or "ip"
            table = f"{family} {m.group(2)}"
            depth = ["table"]
            continue
        m = re.match(r'(\w+)\s+(?:\w+\s+)?("[^"]+"|\S+)\s*\{$', line)
        if m:
            depth.append(m.group(1))
            word, name = m.group(1), m.group(2).strip('"')
            if word == "chain":
                kind = ""
                chain = Chain(name, table=table)
                wall.chains.append(chain)
            elif word in ("set", "map"):
                holds = f"{table} {name}"
                wall.sets[holds] = ()
            continue
        if holds and not chain:
            m = re.match(r"elements\s*=\s*(\{.*)$", line)
            if m:
                found = []
                for entry in _NftRule(m.group(1), "", "", "").values():
                    found.append(re.split(r"\s(?:timeout|expires|counter|comment|:)\s", entry)[0])
                if len(found) > _MOST:
                    wall.notes.append(f"{holds} has {len(found):,} entries: only the first {_MOST:,} are kept")
                wall.sets[holds] = tuple(found[:_MOST])
            continue
        if chain is None:
            if re.match(r"(chain|set|map)\b|table .*\S \{ *\S", line):
                raise FirewallError(_NOT_PRINTED, hint=_PRINT_IT)
            continue
        m = re.match(r"type (\w+) hook (\w+)(?: devices? .*?)? priority ([^;]+);", line)
        if m:
            kind = m.group(1)
            chain.hook = m.group(2)
            chain.direction = _NFT_HOOKS.get(chain.hook, "")
            chain.priority = _priority(m.group(3))
            said = re.search(r"policy (\w+)", line)
            chain.default = _NFT_ENDS.get(said.group(1), "allow") if said else "allow"
            if kind == "nat":
                skipped.add(f"{table} {chain.name}")
            continue
        if line.startswith(("policy ", "comment ")):
            if line.startswith("policy "):
                chain.default = _NFT_ENDS.get(line.split()[1].strip(";"), "allow")
            continue
        if ";" in re.sub(r'"[^"]*"', "", line):
            raise FirewallError(_NOT_PRINTED, hint=_PRINT_IT)
        if kind == "nat":
            nat += 1
            continue
        chain.rules += _NftRule(line, chain.name, chain.direction, family).read()
    if nat:
        wall.notes.append(f"{nat} rule{'s' * (nat != 1)} that change{'s' * (nat == 1)} addresses (NAT) {'are' if nat != 1 else 'is'}n't listed")
    wall.chains = [c for c in wall.chains if f"{c.table} {c.name}" not in skipped]
    wall.on = any(c.direction and (c.rules or c.default == "block") for c in wall.chains)
    if any(r.action == "unread" or any(a.startswith("xt ") for a in r.also) for r in wall.rules):
        wall.notes.append("some rules have parts that nft itself couldn't show in full")
    return wall


def _priority(text: str) -> int:
    m = re.match(r"\s*([a-z]+)?\s*([+-]?)\s*(\d+)?", text)
    if not m:
        return 0
    n = int(m.group(3) or 0)
    return _NFT_PRIORITY.get(m.group(1) or "", 0) + (-n if m.group(2) == "-" else n)


# ------------------------------------------------------------------------- pf
_PF_TOKEN = re.compile(r'"[^"]*"|\([^)]*\)|\{[^}]*\}|<[^>\s]+>|><|<>|[<>]=?|[^\s(){}<>"]+')
_PF_NAMES = {name.split()[0]: port for port, name in reversed(SERVICES.items())}


def _pf_port(word: str) -> str:
    if word.replace(":", "").replace("-", "").isdigit():
        return word.replace(":", "-")
    try:
        return str(socket.getservbyname(word))
    except (OSError, UnicodeError):
        return str(_PF_NAMES.get(word, word))


def _pf_rule(line: str, chain: str) -> Rule | None:
    """Read one line of ``pfctl -s rules``. None for one that doesn't decide anything."""
    t = _PF_TOKEN.findall(line)
    r = Rule("unread", "any", chain=chain, raw=line)
    if not t or t[0] in ("scrub", "scrub-anchor", "dummynet", "dummynet-anchor", "nat-anchor", "rdr-anchor", "no", "nat", "rdr", "binat"):
        return None
    if t[0] not in ("pass", "block", "anchor"):
        return r
    i = 1
    also: list[str] = []
    but: list[str] = []
    r.action = {"pass": "allow", "block": "block", "anchor": "jump"}[t[0]]
    if t[0] == "anchor" and i < len(t):
        r.target = t[i].strip('"')
        i += 1

    def value(name: str) -> None:
        nonlocal i
        if i < len(t) and t[i] == "!":
            but.append(name)
            i += 1
        word = t[i] if i < len(t) else ""
        i += 1
        if word.startswith("!") and len(word) > 1:
            but.append(name)
            word = word[1:]
        got = tuple(x for x in re.split(r"[\s,]+", word.strip("{}")) if x) if word.startswith("{") else (word,)
        setattr(r, name, tuple("@" + g.strip("<>").split(":")[0] if g.startswith("<") else g for g in got if g))

    def end(address: str, port: str) -> None:
        nonlocal i
        value(address)
        if i < len(t) and t[i] == "-" and i + 1 < len(t):              # 10.0.0.1 - 10.0.0.9
            setattr(r, address, (f"{getattr(r, address)[0]}-{t[i + 1]}",))
            i += 2
        if getattr(r, address) == ("any",):
            setattr(r, address, ())
        if i < len(t) and t[i] == "port":
            words = t[i + 1:i + 4]
            if len(words) > 1 and words[0] in ("=", "!=", "<", ">", "<=", ">="):
                got = _pf_port(words[1])
                i += 3
                if words[0] in ("=", "!="):
                    setattr(r, port, (got,))
                    if words[0] == "!=":
                        but.append(port)
                elif got.isdigit():
                    n = int(got)
                    low, high = {"<": (0, n - 1), "<=": (0, n), ">": (n + 1, 65535), ">=": (n, 65535)}[words[0]]
                    setattr(r, port, (f"{low}-{high}",))
                else:
                    also.append("port " + " ".join(words[:2]))
            elif len(words) == 3 and words[1] in ("><", "<>") and words[0].isdigit() and words[2].isdigit():
                low, high = int(words[0]), int(words[2])               # both leave the two numbers themselves out
                setattr(r, port, (f"{low + 1}-{high - 1}",) if words[1] == "><" else (f"0-{low - 1}", f"{high + 1}-65535"))
                i += 4
            elif words:
                setattr(r, port, tuple(_pf_port(x) for x in re.split(r"[\s,]+", words[0].strip("{} ")) if x and x != "="))
                i += 2

    while i < len(t):
        word = t[i]
        i += 1
        if word in ("in", "out"):
            r.direction = word
        elif word in ("drop", "all", "allow-opts", "fragment", "reassemble") and word != "fragment":
            pass
        elif word.startswith("return"):
            r.action = "refuse"
            if i < len(t) and t[i].startswith("("):
                i += 1
        elif word == "log":
            r.log = True
            if i < len(t) and t[i].startswith("("):
                i += 1
        elif word == "quick":
            r.quick = True
        elif word == "on":
            value("came" if r.direction != "out" else "leaves")
            if r.direction == "any":                                   # whichever way it's going
                also.append("on " + ("! " if "came" in but else "") + ",".join(r.came))
                r.came = ()
                but[:] = [b for b in but if b != "came"]
        elif word in ("inet", "inet6"):
            r.family = "ip4" if word == "inet" else "ip6"
        elif word == "proto":
            value("proto")
            r.proto = tuple(_NFT_PROTOS.get(p, p) for p in r.proto)
        elif word == "from":
            end("source", "sport")
        elif word == "to":
            end("destination", "dport")
        elif word in ("icmp-type", "icmp6-type"):
            value("icmp")
            if i + 1 < len(t) and t[i] == "code":
                also.append(f"icmp code {t[i + 1]}")
                i += 2
        elif word == "flags" and i < len(t):                           # S/SA is a connection's start: the usual
            if t[i] not in ("S/SA", "any"):
                also.append(f"flags {t[i]}")
            i += 1
        elif word in ("keep", "modulate", "synproxy", "no") and i < len(t) and t[i] == "state":
            i += 1
            if i < len(t) and t[i].startswith("("):
                if re.search(r"max|overload", t[i]):
                    also.append(t[i])
                i += 1
        elif word == "label" and i < len(t):
            r.name = t[i].strip('"')
            i += 1
        elif word in ("queue", "tag", "rtable") and i < len(t):        # doesn't narrow what it applies to
            i += 1
        elif word in ("route-to", "reply-to", "dup-to") and i < len(t):
            i += 1
        else:                                                          # user, group, tagged, probability...
            rest = [word]
            while i < len(t) and t[i] not in ("flags", "keep", "no", "label", "icmp-type", "icmp6-type", "tag", "queue", "from", "to", "proto"):
                rest.append(t[i])
                i += 1
            also.append(" ".join(rest))
    r.but, r.also = tuple(dict.fromkeys(but)), tuple(also)
    return r


def parse_pf(rules: str, info: str = "", anchors: Mapping[str, str | None] | None = None, tables: Mapping[str, str] | None = None) -> Firewall:
    """Read what ``pfctl -s rules`` prints, and with it ``pfctl -s info``, the rules of each anchor by name, and what's in
    each table by name. An anchor whose rules are None is one that couldn't be read."""
    wall = Firewall("pf", "pf", order="last")
    m = re.search(r"Status:\s*(\w+)", info)
    wall.on = m.group(1).lower() == "enabled" if m else None if info else True
    for name, text in {"": rules, **(anchors or {})}.items():
        chain = Chain(name or "main", "" if name else "any", "" if name else "allow")
        if text is None:
            chain.rules.append(Rule("unread", "any", chain=chain.name, raw=f"the rules in {name}"))
        for line in _clean(text or "").splitlines():
            line = line.strip()
            if not line or line.startswith(("#", "No ALTQ", "ALTQ related", "pfctl:")):
                continue
            got = _pf_rule(line, chain.name)
            if got is not None:
                chain.rules.append(got)
        wall.chains.append(chain)
    for name, text in (tables or {}).items():
        wall.sets[name] = tuple(text.split()[:_MOST])
    return wall


# ------------------------------------------------- macOS's application firewall
def _yes(text: str) -> bool | None:
    """What a line such as ``Firewall stealth mode is off`` says."""
    if re.search(r"\b(disabled|off)\b", text, re.I):
        return False
    return True if re.search(r"\b(enabled|on)\b", text, re.I) else None


def parse_alf(said: Mapping[str, str]) -> Firewall:
    """Read what macOS's ``socketfilterfw`` answers to ``--getglobalstate``, ``--getblockall``, ``--getstealthmode``,
    ``--getallowsigned`` and ``--listapps`` (``said`` holds each answer by the question's name, without the dashes)."""
    wall = Firewall("macos", "macOS application firewall", order="program")
    state = said.get("getglobalstate", "")
    wall.on = _yes(state)
    if wall.on is None:
        wall.problem = "macOS didn't say whether it's on" + (f": {_clean(state).strip()[:200]}" if state.strip() else "")
    shut = _yes(said.get("getblockall", "")) or "State = 2" in state
    for label, name in (("block everything coming in", "getblockall"), ("stealth mode (doesn't answer pings)", "getstealthmode")):
        got = _yes(said.get(name, ""))
        if got is not None:
            wall.settings[label] = "on" if got else "off"
    for line in said.get("getallowsigned", "").splitlines():
        got = _yes(line)
        if got is not None:
            what = "downloaded" if "download" in line.lower() else "built-in"
            wall.settings[f"let in {what} signed programs without asking"] = "on" if got else "off"
    chain = Chain("programs", "in", "block" if shut else "ask")
    held = ""
    for line in _clean(said.get("listapps", "")).splitlines():
        line = line.strip()
        if not line or re.search(r"total number of apps", line, re.I) or "AFGetAllApplications" in line:
            continue
        held = f"{held} {line}".strip()
        m = re.match(r"(?:\d+\s*:\s*)?(.+?)\s*\(\s*(?:(allow|block) incoming connections|state:\s*(\d+))\s*\)$", held, re.I)
        if m:
            action = (m.group(2) or {"1": "allow", "4": "block"}.get(m.group(3), "unread")).lower()
            chain.rules.append(Rule(action, "in", program=m.group(1), chain=chain.name, raw=held))
            held = ""
        elif re.match(r"\d+\s*:", line) is None:                       # not one of its lines after all
            held = ""
    wall.chains.append(chain)
    if not re.search(r"total number of apps", said.get("listapps", ""), re.I):
        wall.notes.append("it didn't list its programs (it may need sudo)")
    wall.notes.append("it only looks at what comes in, and only by program: never at what goes out")
    if shut:
        wall.notes.append("everything coming in is blocked, apart from what macOS itself needs, whatever the list allows")
    return wall


# -------------------------------------------------------------------- Windows
_WIN_LOCAL = r"system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy"
_WIN_GROUP = r"software\policies\microsoft\windowsfirewall"
_WIN_STORES = {_WIN_LOCAL: "this computer", _WIN_LOCAL + r"\mdm": "the organisation (MDM)", _WIN_GROUP: "group policy"}
_WIN_PROFILES = {"domain": ("domainprofile",), "private": ("standardprofile", "privateprofile"), "public": ("publicprofile",)}
_WIN_PROTOS = {"1": "icmp", "2": "igmp", "6": "tcp", "17": "udp", "41": "ipv6", "47": "gre", "58": "icmp6"}
_WIN_FINE = {"skipver", "lsm", "lom", "pcross"}
#: Traffic that Windows itself has marked, by the word a rule uses for it.
_WIN_MARKS = {"proximity": "nearby devices found by a tap", "proxsharing": "sharing with a nearby device", "wfdprint": "printing over Wi-Fi Direct",
              "wfddisplay": "a wireless display", "wfddevices": "Wi-Fi Direct devices", "wfdkmdriver": "a Wi-Fi Direct dock",
              "upnp": "UPnP over a secure socket", "wfdcdpsvc": "connected devices over Wi-Fi Direct"}
_WIN_USERS = {"S-1-1-0": "everyone", "S-1-5-18": "Windows itself", "S-1-5-19": "Windows' local service account", "S-1-5-20": "Windows' network service account"}
_WIN_AUTH = {"luauth": "the program runs as", "ruauth": "the person connecting is", "rmauth": "the computer connecting is"}
_WIN_EDGE = "it also lets in what comes through a tunnel past your router, such as Teredo (edge traversal)"
#: What Windows' own words for ports and addresses mean, in lower case.
WINDOWS_WORDS = {
    "localsubnet": "the networks this computer is on", "defaultgateway": "your router", "dns": "your DNS servers", "dhcp": "your DHCP servers",
    "wins": "your WINS servers", "ply2renders": "devices you're casting to", "ply2disc": "the port used to look for devices to cast to",
    "rpc": "whichever ports Windows has given to remote procedure calls", "rpc-epmap": "port 135, which says where remote procedure calls are answered",
    "teredo": "whichever port Teredo uses, a tunnel for IPv6", "iptlsin": "IPv6 carried inside HTTPS", "iphttpsin": "IPv6 carried inside HTTPS",
    "iptlsout": "IPv6 carried inside HTTPS", "iphttpsout": "IPv6 carried inside HTTPS", "mdns": "port 5353, finding devices by name"}
#: Registry values by key, all in lower case but the values: what parse_windows reads.
Registry = Mapping[str, Mapping[str, Any]]


def _network(text: str) -> str:
    """``192.168.0.0/255.255.0.0`` as ``192.168.0.0/16``, and a range of one address as that address."""
    first, dash, last = text.partition("-")
    if dash and first == last:
        return first
    if "/" in text:
        try:
            net = ipaddress.ip_network(text, strict=False)
        except ValueError:
            return text
        return str(net.network_address) if net.num_addresses == 1 else str(net)
    return text


def _windows_user(sid: str) -> str:
    return f"{_WIN_USERS[sid]} ({sid})" if sid in _WIN_USERS else sid


def _windows_name(text: str, program: str) -> str:
    """A name Windows couldn't look up, made readable: a store app's is the name of its package."""
    m = re.match(r"@\{([^_?}]+)[^}]*\}?$", text)
    if m:
        return m.group(1)
    return program.rsplit("\\", 1)[-1] if text.lower().startswith("ms-resource:") else text


def _windows_rule(value: str, store: str, say: Callable[[str], str]) -> Rule | None:
    parts = [p.partition("=") for p in value.split("|")[1:] if "=" in p]
    if not parts:
        return None
    r = Rule("unread", "", enabled=False, chain=store, raw=value)
    got: dict[str, list[str]] = {}
    also: list[str] = []
    more: list[str] = []
    marks: list[str] = []
    platforms: list[str] = []
    for key, _, v in parts:
        k = key.lower()
        if k == "action":
            r.action = {"allow": "allow", "block": "block"}.get(v.lower(), "unread")
            if v.lower() == "bypass":
                r.action = "allow"
                also.append("Action=ByPass")
        elif k == "active":
            r.enabled = v.upper() == "TRUE"
        elif k == "dir":
            r.direction = v.lower()
        elif k == "protocol":
            r.proto = (_WIN_PROTOS.get(v, v),)
        elif k == "profile":
            r.profiles += ({"domain": "domain", "private": "private", "public": "public"}.get(v.lower(), v),)
        elif re.fullmatch(r"[lr]port(2_\d+)?", k):
            got.setdefault(k[0] + "port", []).append(v)
        elif re.fullmatch(r"[lr]a[46]2?", k):
            got.setdefault(k[0] + "addr", []).append(_network(v))
        elif k in ("icmp4", "icmp6"):
            r.icmp += (v.replace(":*", ""),)
        elif k == "app":
            r.program = v
        elif k == "svc":
            r.service = "" if v == "*" else v
            if v == "*":
                also.append("any Windows service")
        elif k == "name":
            r.name = say(v)
        elif k == "embedctxt":
            r.group = "" if re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", v) else say(v)
        elif k == "desc":
            r.about = say(v)
        elif k == "luown":
            also.append(f"the user is {_windows_user(v)}")
        elif k in ("apppkgid", "pfn"):                                 # Windows 11 writes PFN, which isn't in its published format
            also.append(f"the store app is {v}")
        elif k in _WIN_AUTH:                                           # who, in Windows' language for permissions
            who = re.findall(r"\(A;;CC;;;([^;()]+)\)", v)
            plain = re.fullmatch(r"O:LSD:(\(A;;CC;;;[^;()]+\))+", v) is not None
            also.append(f"{_WIN_AUTH[k]} {' or '.join(map(_windows_user, who))}" if plain else f"{key}={v}")
        elif re.fullmatch(r"ttk(2_\d+)?", k):
            marks.append(_WIN_MARKS.get(v.lower(), f"{key}={v}"))
        elif k in ("platform", "platform2"):
            platforms.append(f"{key}={v}")
        elif k == "edge":
            more += [_WIN_EDGE] if v.upper() == "TRUE" else []
        elif k == "defer":
            who_says = {"app": "the program", "user": "you, when Windows asks,"}.get(v.lower(), v)
            more.append(f"{who_says} can decide whether it takes what comes through a tunnel past your router (edge traversal)")
        elif k not in _WIN_FINE:
            also.append(f"{key}={v}")
    here, there = ("destination", "dport"), ("source", "sport")
    if r.direction == "out":
        here, there = there, here
    for side, (address, port) in (("l", here), ("r", there)):
        setattr(r, address, tuple(dict.fromkeys(got.get(side + "addr", ()))))
        setattr(r, port, tuple(got.get(side + "port", ())))
    if marks:                                                          # any one of them will do
        also.append("it's traffic for " + " or ".join(marks))
    new_enough = re.fullmatch(r"Platform=2:(\d+):\d+;Platform2=GTEQ", ";".join(platforms), re.I)
    if platforms and not (new_enough and int(new_enough.group(1)) < 10):   # "Windows 8 or later" is every Windows there is now
        also += platforms
    r.name, r.group = _windows_name(r.name, r.program), _windows_name(r.group, "")
    r.about = "" if r.about.startswith(("@", "ms-resource:")) or r.about == r.name else r.about
    r.also, r.more = tuple(also), tuple(more)
    if set(r.profiles) == set(_WIN_PROFILES):
        r.profiles = ()
    return r


def parse_windows(keys: Registry, active: Sequence[str] | None = None, say: Callable[[str], str] = str) -> Firewall:
    r"""Read Windows Firewall's settings from registry values by key.

    :param keys: keys in lower case without the hive, such as
        ``system\currentcontrolset\services\sharedaccess\parameters\firewallpolicy\firewallrules``
    :param active: the kinds of network the computer is on now (``private``...), if that's known
    :param say: turns a name kept in a file (``@FirewallAPI.dll,-25000``) into words
    """
    wall = Firewall("windows", "Windows Firewall", order="block")
    for name, folders in _WIN_PROFILES.items():
        said: dict[str, Any] = {}
        for store in (_WIN_LOCAL, _WIN_LOCAL + r"\mdm", _WIN_GROUP):   # the later ones win
            for folder in folders:
                said.update({k.lower(): v for k, v in keys.get(f"{store}\\{folder}", {}).items()})
        wall.profiles.append(Profile(name, bool(said.get("enablefirewall", 1)), "block" if said.get("defaultinboundaction", 1) else "allow",
                                     "block" if said.get("defaultoutboundaction", 0) else "allow", bool(said.get("donotallowexceptions", 0)),
                                     None if active is None else name in active, bool(said.get("allowlocalpolicymerge", 1))))
        if said.get("allowlocalpolicymerge", 1) == 0:
            wall.notes.append(f"on {name} networks only the organisation's rules count, not this computer's own")
    now = [p for p in wall.profiles if p.active]
    wall.on = any(p.on for p in now or wall.profiles)
    if not any(k.startswith(_WIN_LOCAL) for k in keys):
        wall.on, wall.problem = None, "Windows' firewall settings weren't found"
    for store, words in _WIN_STORES.items():
        chain = Chain(words, "any")
        for value in keys.get(store + r"\firewallrules", {}).values():
            got = _windows_rule(_clean(value), words, lambda x: _clean(say(x)).replace("\n", " ")) if isinstance(value, str) else None
            if got is not None:
                chain.rules.append(got)
        if chain.rules:
            wall.chains.append(chain)
    hidden = sum(len(v) for k, v in keys.items() if "\\restrictedservices\\" in k and k.endswith("\\firewallrules") or k.endswith("\\static\\system")
                 or k.endswith("\\configurable\\system"))
    if hidden:
        wall.notes.append(f"not listed: {hidden:,} more that Windows keeps for its own services and store apps")
    return wall


def parse_reg(text: str) -> dict[str, dict[str, Any]]:
    """Read a ``.reg`` file (what ``reg export`` writes) into what :func:`parse_windows` takes."""
    out: dict[str, dict[str, Any]] = {}
    at: dict[str, Any] = {}
    for line in re.sub(r"\\\r?\n\s*", "", text).splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            key = re.sub(r"^(hkey_local_machine|hklm)\\", "", line[1:-1].lower())
            at = out.setdefault(re.sub(r"^system\\controlset\d+", r"system\\currentcontrolset", key), {})
            continue
        m = re.match(r'"((?:[^"\\]|\\.)*)"=(?:"((?:[^"\\]|\\.)*)"|dword:([0-9a-fA-F]{1,8}))$', line)
        if m:
            at[re.sub(r"\\(.)", r"\1", m.group(1))] = int(m.group(3), 16) if m.group(3) else re.sub(r"\\(.)", r"\1", m.group(2))
    return out


def _registry() -> dict[str, dict[str, Any]]:
    """The keys Windows Firewall keeps its settings in."""
    import winreg
    out: dict[str, dict[str, Any]] = {}

    def walk(path: str, deep: int) -> None:
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)      # type: ignore[attr-defined]
        except OSError:
            return
        with key:
            subkeys, values, _ = winreg.QueryInfoKey(key)              # type: ignore[attr-defined]
            at = out.setdefault(path.lower(), {})
            for i in range(values):
                try:
                    name, value, _kind = winreg.EnumValue(key, i)      # type: ignore[attr-defined]
                except OSError:                                        # one went while we looked
                    break
                at[name] = value
            names = []
            for i in range(subkeys):
                try:
                    names.append(winreg.EnumKey(key, i))               # type: ignore[attr-defined]
                except OSError:
                    break
        for name in names if deep else ():
            walk(f"{path}\\{name}", deep - 1)
    walk(_WIN_LOCAL, 3)
    walk(_WIN_GROUP, 1)
    return out


def _windows_words() -> Callable[[str], str]:
    """What turns ``@FirewallAPI.dll,-25000`` into the name Windows shows."""
    import ctypes
    known: dict[str, str] = {}
    try:
        load = ctypes.windll.shlwapi.SHLoadIndirectString              # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return str

    def say(text: str) -> str:
        if not text.startswith("@"):
            return text
        if text not in known:
            room = ctypes.create_unicode_buffer(1024)
            try:
                fine = load(ctypes.c_wchar_p(text), room, 1024, None) == 0
            except OSError:
                fine = False
            known[text] = room.value if fine and room.value else text
        return known[text]
    return say


# ----------------------------------------------------------- this computer's
#: Runs a command, and gives its exit code (None if it couldn't be run), what it printed and what it complained of.
Runner = Callable[[Sequence[str]], "tuple[int | None, str, str]"]


def _no_window() -> dict[str, Any]:
    """What keeps Windows from opening a window for each program that's run, when this one has none itself."""
    if sys.platform == "win32":
        import ctypes
        if not ctypes.windll.kernel32.GetConsoleWindow():
            return {"creationflags": 0x08000000}
    return {}


def _run(command: Sequence[str]) -> tuple[int | None, str, str]:
    try:
        done = subprocess.run(list(command), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, **_no_window())
    except (OSError, subprocess.SubprocessError) as e:
        return None, "", str(e)
    return done.returncode, done.stdout, done.stderr


def _find(name: str) -> str:
    return shutil.which(name) or shutil.which(name, path="/usr/sbin:/sbin:/usr/local/sbin") or ""


_SUDO = 'its rules can only be read by an administrator: sudo "$(which hearthglyph)" firewall'


def _read_nft(run: Runner) -> Firewall:
    nft = _find("nft")
    if not nft:
        return Firewall("nftables", "nftables", problem="the nft command isn't installed, so its rules can't be read")
    code, out, err = run([nft, "-a", "list", "ruleset"])
    if code != 0:
        why = _SUDO if "permitted" in err or "must be root" in err else f"nft couldn't list the rules: {err.strip().splitlines()[0] if err.strip() else 'it did not say why'}"
        return Firewall("nftables", "nftables", problem=why)
    wall = parse_nft(out)
    for name in ("ip_tables_names", "ip6_tables_names"):               # filled only by the old iptables
        try:
            old = Path("/proc/net", name).read_text(encoding="utf-8").split()
        except OSError:
            old = []
        if "filter" in old:
            wall.notes.append("there may be older iptables rules as well, which nft doesn't show: see iptables-legacy-save")
            break
    return wall


def _read_pf(run: Runner) -> Firewall:
    pfctl = _find("pfctl") or "/sbin/pfctl"
    code, info, err = run([pfctl, "-s", "info"])
    if code != 0:
        return Firewall("pf", "pf", order="last", problem=_SUDO if "ermi" in err else f"pfctl couldn't read it: {err.strip()[:200]}")
    code, rules, err = run([pfctl, "-s", "rules"])
    if code != 0:
        return Firewall("pf", "pf", order="last", problem=f"pfctl couldn't list the rules: {err.strip()[:200]}")
    names = [n.strip() for n in run([pfctl, "-v", "-s", "Anchors"])[1].splitlines() if n.strip()]
    anchors: dict[str, str | None] = {}
    failed = []
    for name in names:
        code, text, _err = run([pfctl, "-a", name, "-s", "rules"])
        anchors[name] = text if code == 0 else None
        if code != 0:
            failed.append(name)
    wall = parse_pf(rules, info, anchors)
    for rule in wall.rules:
        for name in (*rule.source, *rule.destination):
            if name.startswith("@") and name[1:] not in wall.sets:
                where = [] if rule.chain == "main" else ["-a", rule.chain]
                code, text, _err = run([pfctl, *where, "-t", name[1:], "-T", "show"])
                if code == 0:
                    wall.sets[name[1:]] = tuple(text.split()[:_MOST])
    if failed:
        wall.notes.append("couldn't read the rules in " + ", ".join(failed))
    changed = sum(1 for x in run([pfctl, "-s", "nat"])[1].splitlines() if re.match(r"(nat|rdr|binat) ", x.strip()))
    if changed:
        wall.notes.append(f"{changed} rule{'s' * (changed != 1)} that change{'s' * (changed == 1)} addresses (NAT) {'are' if changed != 1 else 'is'}n't listed")
    return wall


def _read_alf(run: Runner) -> Firewall:
    tool = "/usr/libexec/ApplicationFirewall/socketfilterfw"
    said = {}
    for name in ("getglobalstate", "getblockall", "getstealthmode", "getallowsigned", "listapps"):
        code, out, err = run([tool, "--" + name])
        if code is None and not said:
            return Firewall("macos", "macOS application firewall", order="program", problem=f"it couldn't be asked: {err}")
        said[name] = out or err
    return parse_alf(said)


def _read_windows(run: Runner) -> Firewall:
    code, out, _err = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "(New-Object -ComObject HNetCfg.FwPolicy2).CurrentProfileTypes"])
    bits = int(out.strip()) if code == 0 and out.strip().isdigit() else 0
    active = [name for name, bit in (("domain", 1), ("private", 2), ("public", 4)) if bits & bit]
    return parse_windows(_registry(), active or None, _windows_words())


def read_firewalls(run: Runner = _run, platform: str = "") -> list[Firewall]:
    """This computer's firewalls and their rules. One that couldn't be read has a :attr:`~Firewall.problem`. Nothing is changed.

    :param run: runs a command (tests pass a pretend one)
    :param platform: which system this is, as ``sys.platform`` says it (worked out unless given)

    :raises FirewallError: this system's firewall isn't one it knows
    """
    platform = platform or sys.platform
    if platform.startswith("linux"):
        return [_read_nft(run)]
    if platform == "darwin":
        return [_read_alf(run), _read_pf(run)]
    if platform == "win32":
        return [_read_windows(run)]
    raise FirewallError(f"reading the firewall isn't built for {platform}", hint="it reads nftables, pf on macOS, and Windows Firewall")


def is_rule_file(text: str) -> bool:
    """Whether text is a rule file of hearthglyph's own: only those have a line such as ``default in block``."""
    return re.search(r"^\s*default\s+(in|out)\b", text, re.M | re.I) is not None


def read_text(text: str, folder: "str | os.PathLike[str]" = ".") -> list[Firewall]:
    """Read rules printed or saved on another computer: ``nft list ruleset``, ``pfctl -s rules``, or a ``.reg`` file of
    Windows Firewall's settings. It reads a rule file too (:mod:`hearthglyph.bench.rulefile`), as the rules it has for this system.

    :param folder: where a rule file's lists of addresses are

    :raises FirewallError: it's none of those
    """
    text = text.lstrip("\ufeff")
    if re.match(r"\s*(Windows Registry Editor|REGEDIT4)", text):
        wall = parse_windows(parse_reg(text))
        if wall.problem:
            raise FirewallError("that .reg file doesn't have Windows Firewall's settings in it", hint=r"export HKLM\SYSTEM\CurrentControlSet\Services"
                                r"\SharedAccess\Parameters\FirewallPolicy")
        return [wall]
    if is_rule_file(text):
        from .rulefile import parse_rules
        return [parse_rules(text, Path(folder)).firewall()]
    if re.search(r"^\s*table (\w+ )?\S+ \{", text, re.M):
        return [parse_nft(text)]
    if re.search(r"^\s*(pass|block|anchor|scrub|scrub-anchor)\b", text, re.M):
        return [parse_pf(text)]
    if text.lstrip().startswith("{") and '"nftables"' in text:
        raise FirewallError("that's nft's JSON, which leaves parts of some rules out", hint="save it with: sudo nft list ruleset")
    raise FirewallError("that doesn't look like firewall rules", hint="it reads what nft list ruleset and pfctl -s rules print, .reg files, and "
                        "rule files, which have a line such as default in block")


def read_file(path: "str | os.PathLike[str]") -> list[Firewall]:
    """Read rules saved in a file (see :func:`read_text`).

    :raises FirewallError: it can't be read, or isn't firewall rules
    """
    return read_text(file_text(path), Path(path).parent)


def file_text(path: "str | os.PathLike[str]") -> str:
    """The text of a file of rules, whichever way Windows saved it.

    :raises FirewallError: it can't be read
    """
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise FirewallError(f"can't read {path}: {e.strerror or e}") from None
    return data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")


def _spreadsheet_safe(cell: str) -> str:
    """A cell that starts like a formula is kept as words in a spreadsheet, since a rule's name can be anyone's."""
    return "'" + cell if cell[:1] in ("=", "+", "-", "@") else cell


def firewalls_csv(walls: Sequence[Firewall]) -> str:
    """Every rule as a row of CSV."""
    out = io.StringIO()
    names = [f.name for f in fields(Rule)]
    rows = csv.writer(out, lineterminator="\n")
    rows.writerow(["firewall", *names])
    for wall in walls:
        for r in wall.rules:
            cells = [" ".join(v) if isinstance(v, tuple) else str(v).lower() if isinstance(v, bool) else v for v in (getattr(r, n) for n in names)]
            rows.writerow([wall.kind, *map(_spreadsheet_safe, cells)])
    return out.getvalue()
