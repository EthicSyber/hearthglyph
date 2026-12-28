"""The packet filter language, for live captures and capture files.

::

    keep = parse_filter("tcp port 443 and not net 10.0.0.0/8")
    keep(decode(packet))                             # True or False
    read("capture.pcapng", filter="syn and not ack") # only the packets that open connections

A filter is made of tests, joined with ``and``, ``or`` and ``not`` (or ``&&``, ``||`` and ``!``)
and grouped with brackets:

- **Protocols:** ``tcp``, ``udp``, ``icmp`` (both kinds), ``icmp6``, ``arp``, ``ip`` (IPv4), ``ip6``,
  ``igmp``, ``gre``, ``esp``, ``ospf``, ``sctp``.
- **Addresses:** ``host 10.0.0.5``, ``src 10.0.0.5``, ``dst 10.0.0.5``. A name works too
  (``host example.com``): it's looked up once, when the filter is read.
- **Networks:** ``net 10.0.0.0/8``, ``src net fe80::/10``, ``dst net 192.168.0.0/16``.
- **Ports:** ``port 443``, ``src port 53``, ``dst port 8000-8100``, and by name, ``port dns``. A name
  means every port the flows call by it, so ``port http`` is 80 and 8080.
- **Sizes:** ``len > 1000`` (the whole packet) and ``payload = 0`` (what TCP or UDP carries),
  in bytes, with ``>``, ``>=``, ``<``, ``<=``, ``=`` or ``!=``.
- **TCP flags:** ``syn``, ``ack``, ``fin``, ``rst``, ``psh``, ``urg``.
- **Described protocols** (:mod:`hearthglyph.bench.dissect`): ``mqtt`` keeps packets where one of its messages ends;
  ``mqtt.topic`` those with that field, ``mqtt.type = publish``, ``ntp.stratum > 3`` or ``mqtt.topic contains porch``
  those where it has a value, by number, meaning or text (capitals don't matter).

Commas give a choice of values: ``port 80,443``, ``host 10.0.0.5,10.0.0.6``. ``not`` binds tightest,
then ``and``, then ``or``. Tests side by side mean ``and``. A protocol straight before an address or
a port is one test with it, so ``not udp port 53`` drops DNS and keeps everything else.
"""
from __future__ import annotations

import ipaddress
import operator
import re
import socket
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Callable, Iterable, Union

from ..errors import HearthValueError
from .pcap import APPS, Decoded

if TYPE_CHECKING:
    from .dissect import Protocol

__all__ = ["Filter", "parse_filter", "PORT_NAMES"]

_PROTOS = {"tcp": "tcp", "udp": "udp", "icmp": "icmp", "icmp6": "icmpv6", "icmpv6": "icmpv6", "arp": "arp",
           "ip": "ip", "ip4": "ip", "ip6": "ip6", "igmp": "igmp", "gre": "gre", "esp": "esp", "ospf": "ospf",
           "sctp": "sctp"}
_FLAGS = {"syn": "S", "ack": "A", "fin": "F", "rst": "R", "psh": "P", "urg": "U"}
_COMPARE: dict[str, Callable[[int, int], bool]] = {
    ">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "=": operator.eq,
    "==": operator.eq, "!=": operator.ne}
_ADDRESSED = ("host", "net", "port", "src", "dst")
_WORDS = {*_PROTOS, *_FLAGS, *_ADDRESSED, "len", "payload", "and", "or", "not"}
_JOINS = {"&&": "and", "||": "or", "!": "not"}
_TOKEN = re.compile(r"\s*(&&|\|\||[<>=!]=|[()<>=!,]|[^\s()<>=!,&|]+|[&|])")
_KNOWS = ("host, src, dst, net, port, len, payload, tcp, udp, icmp, arp, ip, ip6, syn, ack, fin, rst, "
          "and, or, not, and brackets")
_MAX_DEPTH = 50


def _port_names() -> dict[str, tuple[int, ...]]:
    names: dict[str, tuple[int, ...]] = {}
    for port, name in sorted(APPS.items()):
        names[name] = names.get(name, ()) + (port,)
    return names


#: Ports by name, as the flows name them: ``http`` is 80 and 8080
PORT_NAMES = _port_names()

Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


@lru_cache(maxsize=4096)
def _address(text: str) -> Address | None:
    try:
        return ipaddress.ip_address(text)
    except ValueError:
        return None


# ------------------------------------------------------------------ the tests
@dataclass(frozen=True)
class _Proto:
    name: str

    def __call__(self, d: Decoded) -> bool:
        if self.name == "ip":
            return d.ip == 4
        if self.name == "ip6":
            return d.ip == 6
        if self.name == "icmp":
            return d.proto in ("icmp", "icmpv6")
        return d.proto == self.name


@dataclass(frozen=True)
class _Nets:
    """An address in one of some networks (a host is a network of one). ``side`` is src, dst, or
    "" for either."""
    side: str
    nets: tuple[Network, ...]

    def __call__(self, d: Decoded) -> bool:
        return (self.side != "dst" and self._holds(d.src)) or (self.side != "src" and self._holds(d.dst))

    def _holds(self, text: str) -> bool:
        a = _address(text)
        return a is not None and any(a in n for n in self.nets)


@dataclass(frozen=True)
class _Ports:
    """A TCP or UDP port in one of some ranges, both ends included."""
    side: str
    ranges: tuple[tuple[int, int], ...]

    def __call__(self, d: Decoded) -> bool:
        if d.proto not in ("tcp", "udp"):
            return False
        return (self.side != "dst" and self._holds(d.sport)) or (self.side != "src" and self._holds(d.dport))

    def _holds(self, port: int) -> bool:
        return any(lo <= port <= hi for lo, hi in self.ranges)


@dataclass(frozen=True)
class _Size:
    what: str                         # len or payload
    op: str
    value: int

    def __call__(self, d: Decoded) -> bool:
        if self.what == "payload" and d.proto not in ("tcp", "udp"):
            return False
        return _COMPARE[self.op](d.length if self.what == "len" else d.size, self.value)


@dataclass(frozen=True)
class _Flag:
    letter: str

    def __call__(self, d: Decoded) -> bool:
        return self.letter in d.flags


@dataclass(frozen=True)
class _Not:
    part: "_Node"

    def __call__(self, d: Decoded) -> bool:
        return not self.part(d)


@dataclass(frozen=True)
class _All:
    parts: tuple["_Node", ...]

    def __call__(self, d: Decoded) -> bool:
        return all(p(d) for p in self.parts)


@dataclass(frozen=True)
class _Any:
    parts: tuple["_Node", ...]

    def __call__(self, d: Decoded) -> bool:
        return any(p(d) for p in self.parts)


@dataclass(frozen=True)
class _Field:
    """Something about a described protocol's messages. ``name`` is a field's, or "" for any message at all."""
    protocol: "Protocol"
    name: str = ""
    op: str = ""
    value: str = ""

    def __call__(self, d: Decoded) -> bool:
        for m in d.messages:
            if m.protocol.name != self.protocol.name:
                continue
            found = m.find(self.name) if self.name else []
            if not self.name or found and (not self.op or self._fits(found)):
                return True
        return False

    def _fits(self, found: list[Any]) -> bool:
        if self.op == "!=":
            return not any(self._same(v) for v in found)
        return any(self._same(v) if self.op == "=" else self._compared(v) for v in found)

    def _same(self, v: Any) -> bool:
        number = _number(self.value)
        if number is not None and isinstance(v.value, (int, float)):
            return bool(v.value == number)
        if isinstance(v.value, bytes):
            return v.value.hex() == self.value.replace(":", "")
        label = v.label.casefold()
        return self.value in (str(v.value).casefold(), label, *(x.strip() for x in label.split(",")))

    def _compared(self, v: Any) -> bool:
        if self.op == "contains":
            return self.value in (v.value.hex() if isinstance(v.value, bytes) else f"{v.value} {v.label}".casefold())
        number = _number(self.value)
        return number is not None and isinstance(v.value, (int, float)) and _COMPARE[self.op](v.value, number)  # type: ignore[arg-type]


def _number(text: str) -> int | float | None:
    try:
        return int(text, 0)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return None


_Node = Union[_Proto, _Nets, _Ports, _Size, _Flag, _Field, _Not, _All, _Any]


def _fields_in(node: "_Node | None") -> "list[_Field]":
    if isinstance(node, (_All, _Any)):
        return [f for p in node.parts for f in _fields_in(p)]
    return _fields_in(node.part) if isinstance(node, _Not) else [node] if isinstance(node, _Field) else []


def _loosen(node: "_Node") -> "_Node | None":
    """The same without what's in messages, letting through whatever might fit; None lets everything through."""
    if isinstance(node, _Field):
        return node.protocol.on.tree
    if isinstance(node, _Not):
        return None if _fields_in(node) else node
    if isinstance(node, _All):
        parts = [x for x in map(_loosen, node.parts) if x is not None]
        return _All(tuple(parts)) if len(parts) > 1 else parts[0] if parts else None
    if isinstance(node, _Any):
        some = [_loosen(p) for p in node.parts]
        return None if None in some else _Any(tuple(x for x in some if x is not None))
    return node


class Filter:
    """Which packets to keep: call it with a :class:`~hearthglyph.bench.pcap.Decoded` packet. Made by
    :func:`parse_filter`; ``str()`` gives back its text. An empty filter keeps everything, and is
    false in an ``if``."""

    def __init__(self, tree: _Node | None = None, text: str = ""):
        self.tree = tree
        self.text = text

    def __call__(self, d: Decoded) -> bool:
        return self.tree is None or self.tree(d)

    def __bool__(self) -> bool:
        return self.tree is not None

    def __str__(self) -> str:
        return self.text

    @property
    def protocols(self) -> "list[Protocol]":
        """The described protocols it looks inside: packets need decoding with them first (``Decoded.messages``)."""
        return list({f.protocol.name: f.protocol for f in _fields_in(self.tree)}.values())

    def loose(self) -> "Filter":
        """A filter that keeps every packet this one might, without looking inside messages. A message can be
        spread over packets, so all of them are needed to tell."""
        return Filter(_loosen(self.tree), self.text) if self.tree is not None and self.protocols else self


# ------------------------------------------------------------------- reading
def _look_up(name: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)]


class _Parser:
    def __init__(self, text: str, lookup: Callable[[str], Iterable[str]], protocols: "Iterable[Protocol] | None" = None):
        self.protocols = protocols
        self.words = [_JOINS.get(w, w) for w in _TOKEN.findall(text.lower())]
        self.i = 0
        self.depth = 0
        self.lookup = lookup

    def peek(self, ahead: int = 0) -> str:
        i = self.i + ahead
        return self.words[i] if i < len(self.words) else ""

    def take(self, word: str) -> bool:
        if self.peek() != word:
            return False
        self.i += 1
        return True

    # ------------------------------------------------------------ and, or, not
    def whole(self) -> _Node | None:
        if not self.words:
            return None
        node = self.either()
        if self.peek():                                  # only a bracket can stop it early
            raise HearthValueError("there's a ')' with no '(' before it")
        return node

    def either(self) -> _Node:
        parts = [self.every()]
        while self.take("or"):
            parts.append(self.every())
        return parts[0] if len(parts) == 1 else _Any(tuple(parts))

    def every(self) -> _Node:
        parts = [self.one()]
        while self.peek() not in ("", "or", ")"):
            self.take("and")
            parts.append(self.one())
        return parts[0] if len(parts) == 1 else _All(tuple(parts))

    def one(self) -> _Node:
        negate = False
        while self.take("not"):
            negate = not negate
        w = self.peek()
        if w in ("", "and", "or", ")"):
            before = self.words[self.i - 1] if self.i else ""
            if before == "(" and w == ")":
                raise HearthValueError("there's nothing between the brackets")
            if before in ("and", "or", "not", "("):
                raise HearthValueError(f"{before!r} needs something after it")
            raise HearthValueError(f"{w!r} needs something before it")
        if w == "(":
            node = self.brackets()
        else:
            node = self.test()
        return _Not(node) if negate else node

    def brackets(self) -> _Node:
        self.i += 1
        self.depth += 1
        if self.depth > _MAX_DEPTH:
            raise HearthValueError(f"the brackets go more than {_MAX_DEPTH} deep")
        node = self.either()
        if not self.take(")"):
            raise HearthValueError("there's a '(' with no ')' after it")
        self.depth -= 1
        return node

    # --------------------------------------------------------------- one test
    def test(self) -> _Node:
        w = self.peek()
        if w in _PROTOS:
            self.i += 1
            proto = _Proto(_PROTOS[w])
            return _All((proto, self.addressed())) if self.peek() in _ADDRESSED else proto
        if w in _FLAGS:
            self.i += 1
            return _Flag(_FLAGS[w])
        if w in _ADDRESSED:
            return self.addressed()
        if w in ("len", "payload"):
            return self.size()
        known = self.described(w)
        if known is not None:
            return known
        raise HearthValueError(f"{w!r} isn't something the filter knows", hint=_KNOWS)

    def described(self, w: str) -> _Node | None:
        """A test of a described protocol, or of one of its fields."""
        if self.protocols is None:
            from .dissect import built_in
            self.protocols = built_in()
        name, dot, path = w.partition(".")
        p = next((p for p in self.protocols if p.name == name), None)
        if p is None:
            return None
        if dot and any(part not in p.names for part in path.split(".")):
            raise HearthValueError(f"{name} has no field called {path!r}", hint="it has " + ", ".join(sorted(p.names)))
        self.i += 1
        op = self.peek()
        if op not in _COMPARE and op != "contains":
            return _Field(p, path)
        if not path:
            raise HearthValueError(f"{name} is a protocol: compare one of its fields", hint="like " + ", ".join(f"{name}.{x}" for x in sorted(p.names)[:3]))
        value = self.peek(1)
        if value in ("", "and", "or", "not", "(", ")", ","):
            raise HearthValueError(f"{w} {op} needs a value after it")
        if op in (">", ">=", "<", "<=") and _number(value) is None:
            raise HearthValueError(f"{w} {op} needs a number after it, not {value!r}")
        self.i += 2
        return _Field(p, path, "=" if op == "==" else op, value)

    def addressed(self) -> _Node:
        side = ""
        kind = self.peek()
        self.i += 1
        if kind in ("src", "dst"):
            side, kind = kind, "host"
            if self.peek() in ("host", "net", "port"):
                kind = self.peek()
                self.i += 1
        what = f"{side} {kind}".strip() if kind != "host" or not side else side
        if kind == "port":
            return _Ports(side, tuple(r for v in self.values(what, "443, 80,443 or 8000-8100") for r in _ports(v)))
        if kind == "net":
            return _Nets(side, tuple(_net(v) for v in self.values(what, "10.0.0.0/8")))
        return _Nets(side, tuple(n for v in self.values(what, "10.0.0.5") for n in self.hosts(v)))

    def values(self, what: str, like: str) -> list[str]:
        out = []
        while True:
            v = self.peek()
            if v in _WORDS or not v or not (v[0].isalnum() or v[0] in ":_"):
                raise HearthValueError(f"{what!r} needs a value" + (" after the comma" if out else ""),
                                       hint=f"like {what} {like}")
            out.append(v)
            self.i += 1
            if not self.take(","):
                return out

    def size(self) -> _Node:
        what, op, value = self.peek(), self.peek(1), self.peek(2)
        if op not in _COMPARE or not _is_number(value):
            raise HearthValueError(f"{what!r} needs a comparison with a number of bytes",
                                   hint=f"like {what} > 1000")
        self.i += 3
        return _Size(what, "=" if op == "==" else op, int(value))

    def hosts(self, value: str) -> list[Network]:
        if "/" in value:
            raise HearthValueError(f"{value} is a network, not one address", hint=f"use net {value}")
        a = _address(value.split("%")[0])
        if a is not None:
            return [ipaddress.ip_network(a)]
        if ":" in value or value.rsplit(".", 1)[-1].isdigit():       # no name looks like that
            raise HearthValueError(f"{value!r} isn't an IP address")
        try:
            found = [_address(str(x).split("%")[0]) for x in self.lookup(value)]
        except (OSError, UnicodeError):
            found = []
        nets = [ipaddress.ip_network(x) for x in dict.fromkeys(found) if x is not None]
        if not nets:
            raise HearthValueError(f"couldn't look up {value!r}", hint="check the name, or give its address")
        return nets


def _is_number(text: str) -> bool:
    return text.isascii() and text.isdigit() and len(text) <= 9


def _net(value: str) -> Network:
    if "/" not in value:
        raise HearthValueError(f"net {value} doesn't say how big the network is",
                               hint="like 10.0.0.0/8; for one address use host")
    try:
        return ipaddress.ip_network(value, strict=False)
    except ValueError:
        raise HearthValueError(f"{value!r} isn't a network", hint="like 10.0.0.0/8 or fe80::/10") from None


def _ports(value: str) -> list[tuple[int, int]]:
    if value in PORT_NAMES:
        return [(p, p) for p in PORT_NAMES[value]]
    lo, dash, hi = value.partition("-")
    ends = (lo, hi) if dash else (lo, lo)
    if not lo[:1].isdigit():
        raise HearthValueError(f"there's no port called {value!r} here", hint="give its number, or one of: "
                               + ", ".join(sorted(PORT_NAMES)))
    if not all(_is_number(e) and 0 < int(e) < 65536 for e in ends):
        raise HearthValueError(f"port {value} isn't 1 to 65535" if not dash else
                               f"ports {value} aren't a range within 1 to 65535")
    if int(ends[0]) > int(ends[1]):
        raise HearthValueError(f"ports {value} run backwards", hint=f"use {hi}-{lo}")
    return [(int(ends[0]), int(ends[1]))]


def parse_filter(text: str, lookup: Callable[[str], Iterable[str]] | None = None,
                 protocols: "Iterable[Protocol] | None" = None) -> Filter:
    """Read a filter: ``tcp port 80,443 and (net 10.0.0.0/8 or host example.com)``. The language is
    described at the top of :mod:`hearthglyph.bench.filters`.

    :param lookup: gives the addresses of a host's name (by default this computer looks it up; only
        filters with a name in them ask)
    :param protocols: the described protocols it can look inside (by default the built-in ones)
    :raises HearthValueError: it can't be read, or a name in it can't be looked up
    """
    return Filter(_Parser(text, lookup or _look_up, protocols).whole(), text.strip())
