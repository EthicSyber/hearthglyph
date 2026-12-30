"""Connections to try on a rule file, written in its comments, with what should happen to each. Nothing is sent, and nothing is changed.

::

    # try on 192.168.1.0/24                          the network to pretend this is on, for local
    # try in tcp 22 from 192.168.1.50: allow
    # try in tcp 22 from 203.0.113.9: block
    # try out tcp 25 to 203.0.113.9                  no answer given: it only says what would happen

``hearthglyph firewall home.rules --tries``, ``hearthglyph ruleedit home.rules`` and tests of your own use these. The words are those of
:func:`~hearthglyph.bench.allowed.parse_connection`, and the answer is ``allow``, ``block``, ``refuse`` or ``depends``. Each is tried for every system the section it's in
is for. A rule that a system can't keep to is left out there first, as it is when the file is applied, so that the answer is what you'd really get.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..errors import HearthglyphException
from .allowed import Answer, Connection, Here, decide, parse_connection
from .blocklist import own_networks
from .firewall import FirewallError, Rule
from .rulefile import SYSTEMS, RuleFile, _ready, parse_rules, translate

__all__ = ["RuleTry", "Tried", "read_tries", "try_rules", "in_few", "ANSWERS"]

#: What a try can be expected to come to, and how it's said.
ANSWERS = {"allow": "let through", "block": "blocked", "refuse": "turned away", "depends": "it depends"}
_NAMES = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}
_TRY = re.compile(r"\s*#\s*try\s+((?:in|out)\b.*)", re.I)
_ON = re.compile(r"\s*#\s*try\s+on\s+([0-9a-f:.]+/.*)", re.I)
_SECTION = re.compile(r"\[\s*(.*?)\s*\]\s*(?:#.*)?")


@dataclass
class RuleTry:
    """One connection to try: its ``words``, what's ``expected`` (empty if it doesn't say), the ``line`` it's on, counted from 1, and the ``systems`` it's for."""
    words: str
    connection: Connection
    expected: str = ""
    line: int = 0
    systems: tuple[str, ...] = field(default_factory=lambda: tuple(SYSTEMS))


@dataclass
class Tried:
    """How a try went on one system. ``left_out`` holds the rules that system can't keep to, with why."""
    trying: RuleTry
    system: str
    answer: Answer
    left_out: list[tuple[Rule, str]] = field(default_factory=list)

    @property
    def verdict(self) -> str:
        """One of :data:`ANSWERS`."""
        return self.answer.verdict or "depends"

    @property
    def right(self) -> bool | None:
        """Whether it came out as expected. None if the try doesn't say what's expected."""
        return None if not self.trying.expected else self.verdict == self.trying.expected

    @property
    def why(self) -> str:
        """What decided it: a rule, or what no rule names."""
        r = self.answer.ways[0].rule if self.answer.ways else None
        return "no rule names it" if r is None else r.name or r.raw

    def to_dict(self) -> dict[str, Any]:
        return {"try": self.trying.words, "line": self.trying.line, "system": self.system, "expected": self.trying.expected, "verdict": self.verdict, "right": self.right,
                "why": self.why}


def read_tries(text: str) -> tuple[list[RuleTry], list[Any] | None]:
    """The tries in a rule file's text, and the networks it says to pretend this is on (None if it doesn't).

    :raises FirewallError: one can't be read. It says which line
    """
    out: list[RuleTry] = []
    networks: list[Any] | None = None
    systems = tuple(SYSTEMS)
    for n, line in enumerate(text.splitlines(), 1):
        m = _SECTION.fullmatch(line.strip())
        if m:
            got = tuple({"macos": "mac"}.get(x.strip().lower(), x.strip().lower()) for x in m[1].split(","))
            systems = tuple(SYSTEMS) if got == ("all",) else tuple(x for x in got if x in SYSTEMS)
            continue
        m = _ON.fullmatch(line)
        if m:
            try:
                networks = (networks or []) + [ipaddress.ip_network(x.strip()) for x in m[1].split(",")]
            except ValueError as e:
                raise FirewallError(f"line {n}: a try is on a network, like 192.168.1.0/24: {e}") from None
            continue
        m = _TRY.fullmatch(line)
        if not m:
            continue
        words, _, last = m[1].rpartition(":")
        expected = last.strip().lower()
        if expected not in ANSWERS or not words:
            if words and re.fullmatch(r"\s+\w+\s*", last):
                raise FirewallError(f"line {n}: a try comes to {', '.join(ANSWERS)}, not {last.strip()!r}")
            words, expected = m[1], ""
        try:
            out.append(RuleTry(words.strip(), parse_connection(words), expected, n, systems))
        except HearthglyphException as e:
            raise FirewallError(f"line {n}: this can't be tried: {e.message}") from None
    return out, networks


def try_rules(text: str, folder: "str | Path" = ".", networks: Sequence[Any] | None = None, systems: Sequence[str] = (), rules: RuleFile | None = None) -> list[Tried]:
    """Try a rule file's own tries on its rules.

    :param folder: where its lists of addresses are
    :param networks: what ``local`` stands for, if the file doesn't say (this computer's networks, unless you give some)
    :param systems: which systems to try it for (all of them, unless you say)
    :param rules: the same file, if it's been read already
    :raises FirewallError: the file or a try can't be read
    """
    rules = rules or parse_rules(text, folder)
    tries, said = read_tries(text)
    if not tries:
        return []
    near = said if said is not None else list(networks) if networks is not None else own_networks()
    walls = {s: _really(rules, s, near) for s in SYSTEMS if s in (systems or SYSTEMS)}
    return [Tried(t, s, decide(wall, t.connection, Here(tuple(near))), left) for t in tries for s, (wall, left) in walls.items() if s in t.systems]


def _really(rules: RuleFile, system: str, networks: Sequence[Any]) -> tuple[Any, list[tuple[Rule, str]]]:
    """The file as a firewall for one system, without what it can't keep to there, and that."""
    left = [(r, why) for r in rules.on(system) if (why := _ready(r, system, networks, rules)[1])]
    gone = {id(r) for r, _ in left}
    some = [(r, s) for r, s in zip(rules.rules, rules.systems) if id(r) not in gone or system not in s]
    return replace(rules, rules=[r for r, _ in some], systems=[s for _, s in some]).firewall(system), left


def in_few(tried: Sequence[Tried]) -> list[tuple[bool | None, str]]:
    """How they went, in plain words, with whether each was right. Systems that agree share a line."""
    groups: dict[tuple[int, str, str], list[Tried]] = {}
    for x in tried:
        groups.setdefault((x.trying.line, x.verdict, x.why), []).append(x)
    out = []
    for some in groups.values():
        x = some[0]
        every = {t.system for t in some} == set(x.trying.systems)
        where = "" if every and len(some) > 1 else f" on {' and '.join(_NAMES[t.system] for t in some)}"
        out.append((x.right, f"{x.trying.words}: {ANSWERS[x.verdict]}{where} ({x.why})" + (f", not {ANSWERS[x.trying.expected]}" if x.right is False else "")))
    return out



def _lines_for(rules: RuleFile, rule: Rule, networks: Sequence[Any]) -> Mapping[str, tuple[list[str], str]]:
    """What one rule becomes on each system it's for: its lines, or none and why it's left out."""
    systems = next((s for r, s in zip(rules.rules, rules.systems) if r is rule), ())
    out: dict[str, tuple[list[str], str]] = {}
    for s in systems:
        alone, none = replace(rules, rules=[rule], systems=[(s,)], logs=()), replace(rules, rules=[], systems=[], logs=())
        got = translate(alone, s, networks)
        if got.left_out:
            out[s] = ([], got.left_out[0][1])
            continue
        usual = {x.strip() for _, part in translate(none, s, networks).parts for x in part.splitlines()}
        out[s] = ([x.strip() for _, part in got.parts for x in part.splitlines() if x.strip() and x.strip() not in usual], "")
    return out
