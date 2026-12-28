"""The dissector kit: describe a protocol as data, in a JSON file, and captures show its messages decoded, field
by field, live or from a file.

::

    {"name": "lamp", "title": "Garden lamps", "on": "udp port 4210",
     "fields": [
        {"name": "magic", "type": "u16", "expect": "0x4C50", "show": "hex"},
        {"name": "kind", "type": "u8", "names": {"1": "hello", "2": "level"}},
        {"name": "level", "type": "u8", "when": "kind == 2", "unit": "%"},
        {"name": "lamp", "type": "text", "length": "u8"}],
     "info": "{kind} {lamp} {level}"}

    lamp = load_protocol("lamp.json")
    lamp.read(b"LP\\x02\\x50\\x05porch")[0].info      # "level porch 80 %"
    read("capture.pcapng", protocols=[lamp], filter="lamp.level > 50")

From the command line it's ``hearthglyph pcap FILE --protocol lamp.json``. Several come built in
(:func:`built_in`): their files, in ``hearthglyph/bench/protocols``, are examples to start from.

What a description can say is told under :class:`Protocol`.
"""
from __future__ import annotations

import ast
import difflib
import json
import operator
import re
import socket
import struct
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from ..errors import HearthValueError, StorageError
from .filters import _WORDS, Filter, _All, _Any, _Not, _Ports, _Proto, parse_filter
from .pcap import Decoded

__all__ = ["Protocol", "Message", "Value", "Dissector", "load_protocol", "read_protocol", "built_in", "PROTOCOLS"]

#: Where the built-in descriptions are
PROTOCOLS = Path(__file__).with_name("protocols")
MAX_MESSAGE = 1 << 20
_MAX_VALUES = 2000
_MAX_DEPTH = 12
_BIG = 1 << 128
_NAME = re.compile(r"[a-z][a-z0-9_]*")
_NUMBER = re.compile(r"([ui])(8|16|24|32|40|48|56|64)(le|be)?")
_FLOAT = re.compile(r"f(32|64)(le|be)?")
_PLAIN = {"ipv4": 4, "ipv6": 16, "mac": 6, "uuid": 16}
_OURS = ("left", "at", "index", "sport", "dport")
_FILE_KEYS = {"name", "title", "about", "on", "order", "fields", "info"}
_KEYS = {"name", "type", "length", "until", "encoding", "names", "flags", "bits", "show", "scale", "unit", "about", "when", "expect"}
_GROUP_KEYS = {"name", "fields", "length", "repeat", "when", "about"}
_CHOICE_KEYS = {"switch", "cases", "when", "about"}
_BIT_KEYS = {"name", "size", "names", "show", "about", "scale", "unit", "flags", "expect"}


# ------------------------------------------------------------------ what comes out
@dataclass
class Value:
    """One field of a message: its ``value``, how it reads (``text``), and where it was, in bytes from the
    message's start. ``parts`` are the fields inside a group."""
    name: str
    value: Any
    text: str
    at: int = 0
    size: int = 0
    label: str = ""                                  # what the value means, if the description says
    about: str = ""
    parts: list["Value"] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "at": self.at, "size": self.size}
        if self.parts:
            return {**out, "parts": [p.to_dict() for p in self.parts]}
        out["value"] = self.value.hex() if isinstance(self.value, bytes) else self.value
        return {**out, "text": self.text}


@dataclass
class Message:
    """One message of a described protocol. ``problem`` says what's wrong with it, if it didn't fit."""
    protocol: "Protocol"
    values: list[Value]
    size: int = 0
    problem: str = ""

    @property
    def info(self) -> str:
        """The message on one line."""
        def fill(m: re.Match[str]) -> str:
            found = self.find(m[1])
            return (found[0].label or found[0].text) if found else ""
        text = re.sub(r"\{([a-z0-9_.]+)\}", fill, self.protocol.info)
        return " ".join(text.split())[:200] + (f" [{self.problem}]" if self.problem else "")

    def walk(self) -> Iterator[tuple[str, Value]]:
        """Every field, groups first, with its whole name (``header.length``)."""
        def inside(values: list[Value], front: str) -> Iterator[tuple[str, Value]]:
            for v in values:
                yield front + v.name, v
                yield from inside(v.parts, front + v.name + ".")
        yield from inside(self.values, "")

    def find(self, name: str) -> list[Value]:
        """The fields with a name: ``length`` finds it in any group, ``header.length`` only there."""
        return [v for path, v in self.walk() if path == name or path.endswith("." + name)]

    def get(self, name: str, default: Any = None) -> Any:
        """The value of the first field with a name."""
        found = self.find(name)
        return found[0].value if found else default

    def lines(self) -> list[str]:
        """The message in full, a field to a line."""
        def inside(values: list[Value], deep: int) -> Iterator[str]:
            for v in values:
                front = "  " * deep + v.name
                yield f"{front:<22} {v.text}".rstrip() + (f"   ({v.about})" if v.about else "")
                yield from inside(v.parts, deep + 1)
        return [f"{self.protocol.title}, {self.size:,} bytes", *inside(self.values, 1), *([f"  ! {self.problem}"] if self.problem else [])]

    def to_dict(self) -> dict[str, Any]:
        return {"protocol": self.protocol.name, "info": self.info, "size": self.size, "problem": self.problem,
                "fields": [v.to_dict() for v in self.values]}


class _Short(Exception):
    """There isn't enough yet: ``need`` bytes at least, in all."""
    def __init__(self, need: int, name: str):
        self.need, self.name = need, name


class _NotIt(Exception):
    """It isn't this protocol."""


class _Bad(Exception):
    """It doesn't fit the description."""


# ------------------------------------------------------------------ sums
_SUMS: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.BitAnd: operator.and_, ast.BitOr: operator.or_, ast.BitXor: operator.xor, ast.LShift: operator.lshift, ast.RShift: operator.rshift}
_TESTS: dict[type, Callable[[Any, Any], bool]] = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge}


class _Sum:
    """A sum from a description, checked when it's read. Nothing but the sums above can be in one."""

    def __init__(self, text: str | int, where: str):
        self.text = str(text)
        if len(self.text) > 300:
            raise HearthValueError(f"{where}: that sum is too long")
        try:
            self.tree = ast.parse(self.text.strip(), mode="eval").body
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            raise HearthValueError(f"{where}: {self.text!r} isn't a sum", hint="like length - 4, or kind == 2 and left > 0") from None
        self.names: set[str] = set()
        self._check(self.tree, where)

    def _check(self, n: ast.AST, where: str) -> None:
        if isinstance(n, ast.Constant) and type(n.value) in (int, float, str) and (isinstance(n.value, str) or abs(n.value) < _BIG):
            return
        if isinstance(n, (ast.Name, ast.Attribute)):
            self.names.add(_dotted(n, where))
        elif isinstance(n, ast.BinOp) and type(n.op) in _SUMS:
            self._check(n.left, where)
            self._check(n.right, where)
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.Not, ast.USub)):
            self._check(n.operand, where)
        elif isinstance(n, ast.BoolOp):
            for x in n.values:
                self._check(x, where)
        elif isinstance(n, ast.Compare) and len(n.ops) == 1 and type(n.ops[0]) in _TESTS:
            self._check(n.left, where)
            self._check(n.comparators[0], where)
        else:
            raise HearthValueError(f"{where}: {self.text!r} has something in it that a sum can't",
                                   hint="numbers, field names, + - * // % & | ^ << >>, comparisons, and, or, not, brackets")

    def __call__(self, look: Callable[[str], Any]) -> Any:
        try:
            return self._work(self.tree, look)
        except (TypeError, ZeroDivisionError, OverflowError, ValueError):
            raise _Bad(f"{self.text!r} can't be worked out") from None

    def _work(self, n: Any, look: Callable[[str], Any]) -> Any:
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, (ast.Name, ast.Attribute)):
            return look(_dotted(n, ""))
        if isinstance(n, ast.BinOp):
            a, b = self._work(n.left, look), self._work(n.right, look)
            if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                raise TypeError
            if isinstance(n.op, (ast.LShift, ast.RShift)) and not 0 <= b <= 128:
                raise ValueError
            x = _SUMS[type(n.op)](a, b)
            if abs(x) >= _BIG:
                raise OverflowError
            return x
        if isinstance(n, ast.UnaryOp):
            x = self._work(n.operand, look)
            return int(not x) if isinstance(n.op, ast.Not) else -x
        if isinstance(n, ast.BoolOp):
            for v in n.values:
                x = self._work(v, look)
                if bool(x) != isinstance(n.op, ast.And):
                    break
            return x
        return int(_TESTS[type(n.ops[0])](self._work(n.left, look), self._work(n.comparators[0], look)))


def _dotted(n: ast.AST, where: str) -> str:
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute):
        return _dotted(n.value, where) + "." + n.attr
    raise HearthValueError(f"{where}: a name in a sum is a field's, like length or header.length")


# ------------------------------------------------------------------ reading a description
def _keys_of(data: dict, allowed: set[str], where: str) -> None:
    for k in data:
        if k not in allowed:
            near = difflib.get_close_matches(str(k), sorted(allowed), 1)
            raise HearthValueError(f"{where}: {k!r} isn't something it can have",
                                   hint=f"did you mean {near[0]!r}?" if near else "it can have " + ", ".join(sorted(allowed)))


def _whole(text: Any, where: str) -> int:
    try:
        return text if type(text) is int else int(str(text).strip(), 0)
    except ValueError:
        raise HearthValueError(f"{where}: {text!r} isn't a whole number", hint="like 5 or 0x1F") from None


def _string(data: dict, key: str, where: str, default: str = "") -> str:
    from .decoders import _clean
    x = data.get(key, default)
    if not isinstance(x, str):
        raise HearthValueError(f"{where}: {key!r} needs to be text")
    return _clean(x)


class _Table:
    """Things by number, or by range of numbers: ``{"1": ..., "2,5-7": ...}``. ``else`` is for the rest."""

    def __init__(self, data: Any, where: str, words: bool = False):
        if not isinstance(data, dict) or not data:
            raise HearthValueError(f"{where} needs what goes with each value", hint='like {"1": ..., "4-7": ...}')
        self.ranges: list[tuple[int, int, Any]] = []
        self.words: dict[str, Any] = {}
        self.exact: dict[int, Any] = {}
        self.other: Any = None
        for key, x in data.items():
            if key == "else":
                self.other = x
                continue
            for part in key.split(","):
                m = re.fullmatch(r"\s*(-?\w+)\s*(?:-\s*(\w+)\s*)?", part)
                try:
                    lo = int(m[1], 0) if m else int("?")
                    hi = int(m[2], 0) if m and m[2] else lo
                except ValueError:
                    if not words:
                        raise HearthValueError(f"{where}: {part!r} isn't a number or a range", hint='like "3", "0x10" or "4-7"') from None
                    self.words[part.strip()] = x
                    continue
                if lo == hi:
                    self.exact[lo] = x
                else:
                    self.ranges.append((lo, hi, x))

    def get(self, value: Any) -> Any:
        if isinstance(value, str):
            return self.words.get(value, self.other)
        if value in self.exact:
            return self.exact[value]
        return next((x for lo, hi, x in self.ranges if lo <= value <= hi), self.other)

    def items(self) -> Iterator[Any]:
        yield from self.exact.values()
        yield from self.words.values()
        yield from (x for _lo, _hi, x in self.ranges)
        if self.other is not None:
            yield self.other


class _Field:
    """What every kind of field has."""
    def __init__(self, data: dict, where: str, kit: "_Maker"):
        self.where = where
        self.about = _string(data, "about", where)
        self.when = kit.sum(data["when"], where) if "when" in data else None


class _Leaf(_Field):
    def __init__(self, data: dict, where: str, kit: "_Maker", bits: int = 0):
        super().__init__(data, where, kit)
        self.name = kit.name(data, where, needed="bits" not in data and data.get("type") != "skip")
        self.bits: list[tuple[int, _Leaf]] = []
        self.width, self.signed, self.little, self.real = 0, False, kit.little, False
        self.kind = "number"
        if not bits:
            self._type(data, where, kit)
        self.names = _Table(data["names"], f"{where}: names") if "names" in data else None
        for x in self.names.items() if self.names else ():
            if not isinstance(x, str):
                raise HearthValueError(f"{where}: what a value means needs to be text")
        self.flags: list[tuple[int, str]] = []
        if "flags" in data:
            if not isinstance(data["flags"], dict):
                raise HearthValueError(f"{where}: flags needs what each bit means", hint='like {"0x01": "urgent"}')
            self.flags = [(_whole(k, where), _string(data["flags"], k, where)) for k in data["flags"]]
        self.show = data.get("show", "")
        if self.show not in ("", "hex", "time", "ntp"):
            raise HearthValueError(f"{where}: show can be hex, time or ntp")
        self.scale = data.get("scale")
        if self.scale is not None and (type(self.scale) not in (int, float) or not -1e30 < self.scale < 1e30):
            raise HearthValueError(f"{where}: scale needs to be a number")
        self.unit = _string(data, "unit", where)
        if self.kind != "number" and (self.names or self.flags or self.show or self.scale is not None):
            raise HearthValueError(f"{where}: names, flags, show and scale are for numbers")
        self.expect: list[Any] | None = None
        if "expect" in data:
            asked = data["expect"] if isinstance(data["expect"], list) else [data["expect"]]
            if self.kind == "text":
                self.expect = [str(x) for x in asked]
            elif self.kind == "bytes":
                try:
                    self.expect = [bytes.fromhex(str(x)) for x in asked]
                except ValueError:
                    raise HearthValueError(f"{where}: expect needs bytes in hex", hint='like "ff 4d 42"') from None
            elif self.kind == "number" and not self.real:
                self.expect = [_whole(x, where) for x in asked]
            else:
                raise HearthValueError(f"{where}: expect is for whole numbers, text and bytes")

    def _type(self, data: dict, where: str, kit: "_Maker") -> None:
        kind = data.get("type")
        text = kind if isinstance(kind, str) else ""
        m, f = _NUMBER.fullmatch(text), _FLOAT.fullmatch(text)
        self.length: _Sum | _Leaf | None = None
        self.until = b""
        if m:
            self.width, self.signed = int(m[2]) // 8, m[1] == "i"
            self.little = m[3] == "le" if m[3] else kit.little
        elif f:
            self.width, self.real = int(f[1]) // 8, True
            self.little = f[2] == "le" if f[2] else kit.little
        elif text == "varint":
            pass
        elif text in ("text", "bytes", "skip", *_PLAIN):
            self.kind = text
        else:
            known = ["text", "bytes", "varint", "skip", *_PLAIN, "f32", "f64", *(f"{s}{n}" for s in "ui" for n in range(8, 65, 8))]
            near = difflib.get_close_matches(text, known, 1)
            raise HearthValueError(f"{where}: " + (f"{kind!r} isn't a type" if kind else "it needs a type (or fields, or a switch)"),
                                   hint=f"did you mean {near[0]!r}?" if near else "like u8, u16, text or bytes")
        if self.kind not in ("text", "bytes", "skip") and ({"length", "until"} & data.keys()):
            raise HearthValueError(f"{where}: length and until are for text, bytes and groups")
        if "length" in data:
            n = data["length"]
            if isinstance(n, str) and (n == "varint" or _NUMBER.fullmatch(n)):
                self.length = _Leaf({"name": "length", "type": n}, where, kit.quiet())
            else:
                self.length = kit.sum(n, where)
        elif self.kind == "skip":
            raise HearthValueError(f"{where}: skip needs a length")
        if "until" in data:
            if "length" in data:
                raise HearthValueError(f"{where}: it can have length or until, not both")
            self.until = str(data["until"]).encode("utf-8")
            if not self.until:
                raise HearthValueError(f"{where}: until needs the text that ends it", hint=r'like "\r\n" or "\u0000"')
        self.encoding = data.get("encoding", "utf-8")
        if self.encoding not in ("utf-8", "ascii", "latin-1", "utf-16-le", "utf-16-be"):
            raise HearthValueError(f"{where}: encoding can be utf-8, ascii, latin-1, utf-16-le or utf-16-be")
        if "bits" in data:
            if self.kind != "number" or not self.width or self.real or not isinstance(data["bits"], list):
                raise HearthValueError(f"{where}: bits needs a whole number's type and a list", hint='like [{"name": "version", "size": 4}]')
            for i, b in enumerate(data["bits"], 1):
                at = f"{where}, bits {i}"
                if not isinstance(b, dict):
                    raise HearthValueError(f"{at}: it needs a name and a size")
                _keys_of(b, _BIT_KEYS, at)
                self.bits.append((_whole(b.get("size", 1), at), _Leaf(b, at, kit, bits=1)))
            total = sum(n for n, _b in self.bits)
            if total != self.width * 8 or min(n for n, _b in self.bits) < 1:
                raise HearthValueError(f"{where}: its bits come to {total}, and {kind} has {self.width * 8}")

    # ---------------------------------------------------------------- reading it from a message
    def read(self, r: "_Run", out: list[Value], scope: dict[str, Any]) -> None:
        at = r.at
        if self.kind == "number":
            value: Any
            if self.width:
                raw = r.take(self.width, self.where)
                if self.real:
                    value = struct.unpack(("<" if self.little else ">") + ("f" if self.width == 4 else "d"), raw)[0]
                else:
                    value = int.from_bytes(raw, "little" if self.little else "big", signed=self.signed)
            else:
                value = self._varint(r)
        elif self.kind in _PLAIN:
            raw = r.take(_PLAIN[self.kind], self.where)
            value = (socket.inet_ntop(socket.AF_INET, raw) if self.kind == "ipv4" else socket.inet_ntop(socket.AF_INET6, raw)
                     if self.kind == "ipv6" else raw.hex(":") if self.kind == "mac" else
                     "-".join(raw.hex()[a:b] for a, b in ((0, 8), (8, 12), (12, 16), (16, 20), (20, 32))))
        else:
            raw = self._run_of_bytes(r, scope)
            if self.kind == "skip":
                return
            value = raw.decode(self.encoding, "replace") if self.kind == "text" else raw
        if self.expect is not None and value not in self.expect:
            raise _NotIt
        if self.name:
            r.note(out, scope, self.made(value, at, r.at - at))
        left = self.width * 8
        for n, part in self.bits:
            left -= n
            x = (value & (1 << self.width * 8) - 1) >> left & (1 << n) - 1
            if part.expect is not None and x not in part.expect:
                raise _NotIt
            if part.name:
                r.note(out, scope, part.made(x, at, self.width))

    def _varint(self, r: "_Run") -> int:
        value = 0
        for i in range(10):
            b = r.take(1, self.where)[0]
            value |= (b & 0x7F) << 7 * i
            if b < 0x80:
                return value
        raise _Bad(f"{self.where}: that number never ends")

    def _run_of_bytes(self, r: "_Run", scope: dict[str, Any]) -> bytes:
        if self.until:
            return r.until(self.until, self.where)
        if self.length is None:
            return r.take(r.end - r.at, self.where)
        if isinstance(self.length, _Leaf):
            found: list[Value] = []
            self.length.read(r, found, {})
            n = found[0].value
        else:
            n = self.length(r.look(scope))
        return r.take(r.size_of(n, self.where), self.where)

    def made(self, value: Any, at: int, size: int) -> Value:
        """The value as it's shown."""
        from .decoders import _clean
        label = ""
        if isinstance(value, bytes):
            text = value[:32].hex(" ") + (f" … ({len(value):,} bytes)" if len(value) > 32 else "")
        elif isinstance(value, str):
            text = _clean(value[:400]) + ("…" if len(value) > 400 else "")
        else:
            if self.scale is not None:
                value = value * self.scale
            text = f"{value:#x}" if self.show == "hex" and isinstance(value, int) else f"{value:.6g}" if isinstance(value, float) else str(value)
            if self.names:
                label = self.names.get(value) or ""
                label = _clean(label)
            elif self.flags:
                label = ", ".join(name for bit, name in self.flags if int(value) & bit)
            elif self.show in ("time", "ntp"):
                label = _when(value, self.show)
            if label:
                text += f" ({label})"
            if self.unit:
                text += f" {self.unit}"
        return Value(self.name, value, text, at, size, label, self.about)


def _when(value: float, how: str) -> str:
    if how == "ntp":                                 # seconds since 1900, with 32 bits for the fraction
        if not value:
            return "not set"
        value = value / 2 ** 32 - 2_208_988_800
    try:
        us = round(value * 1e6)
        return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(us // 1_000_000)) + f".{us % 1_000_000:06d}".rstrip("0").rstrip(".") + "Z"
    except (ValueError, OverflowError, OSError):
        return ""


class _Group(_Field):
    def __init__(self, data: dict, where: str, kit: "_Maker"):
        super().__init__(data, where, kit)
        self.name = kit.name(data, where, needed=False)
        self.length = kit.sum(data["length"], where) if "length" in data else None
        self.all = data.get("repeat") == "all"
        self.repeat = kit.sum(data["repeat"], where) if "repeat" in data and not self.all else None
        kit.depth += 1
        if kit.depth > _MAX_DEPTH:
            raise HearthValueError(f"{where}: groups can only go {_MAX_DEPTH} deep")
        self.fields = kit.fields(data["fields"], where)
        kit.depth -= 1

    def read(self, r: "_Run", out: list[Value], scope: dict[str, Any]) -> None:
        end, bounded = r.end, r.bounded
        if self.length is not None:
            n = r.size_of(self.length(r.look(scope)), self.where)
            r.want(n, self.where)
            r.end, r.bounded = r.at + n, True
        times = 1 if self.repeat is None else r.size_of(self.repeat(r.look(scope)), self.where)
        i = 0
        while r.at < r.end if self.all else i < times:
            if i:
                r.count += 1                         # so that going round doing nothing comes to an end
                r.enough()
            start, before = r.at, r.index
            r.index = i
            if self.name:
                inner: dict[str, Any] = {"": scope}
                group = Value(self.name, None, "", start, about=self.about)
                r.note(out, scope, group, inner)
                for f in self.fields:
                    r.one(f, group.parts, inner)
                group.size = r.at - start
            else:
                for f in self.fields:
                    r.one(f, out, scope)
            r.index = before
            if self.all and r.at == start:
                raise _Bad(f"{self.where}: it goes round without reading anything")
            i += 1
        if self.length is not None:
            if r.at < r.end:
                rest = r.take(r.end - r.at, self.where)
                r.note(out, scope, Value("(left over)", rest, rest[:32].hex(" ") + (" …" if len(rest) > 32 else ""), r.at - len(rest), len(rest)))
            r.end, r.bounded = end, bounded


class _Choice(_Field):
    def __init__(self, data: dict, where: str, kit: "_Maker"):
        super().__init__(data, where, kit)
        self.on = kit.sum(data["switch"], where)
        cases = data.get("cases")
        self.cases = _Table({k: kit.fields(v, f"{where}, case {k}") for k, v in cases.items()} if isinstance(cases, dict) else None,
                            f"{where}: cases", words=True)

    def read(self, r: "_Run", out: list[Value], scope: dict[str, Any]) -> None:
        for f in self.cases.get(self.on(r.look(scope))) or ():
            r.one(f, out, scope)


class _Maker:
    """Turns a description's fields into something that can read."""

    def __init__(self, little: bool):
        self.little = little
        self.depth = 0
        self.names: set[str] = set()
        self.sums: list[tuple[_Sum, str]] = []

    def quiet(self) -> "_Maker":
        return _Maker(self.little)

    def sum(self, text: Any, where: str) -> _Sum:
        if type(text) not in (int, str):
            raise HearthValueError(f"{where}: {text!r} isn't a sum", hint="a number, or text such as length - 4")
        s = _Sum(text, where)
        self.sums.append((s, where))
        return s

    def name(self, data: dict, where: str, needed: bool) -> str:
        x = data.get("name", "")
        if not x and not needed:
            return ""
        if not isinstance(x, str) or not _NAME.fullmatch(x):
            raise HearthValueError(f"{where}: " + (f"{x!r} can't be a name" if x else "it needs a name"),
                                   hint="small letters, digits and _, starting with a letter")
        if x in _OURS or x in ("and", "or", "not", "is", "in", "if", "else", "for", "lambda", "from", "as", "with", "class", "return"):
            raise HearthValueError(f"{where}: {x!r} already means something in a sum: choose another name")
        self.names.add(x)
        return x

    def fields(self, data: Any, where: str) -> list[Any]:
        if not isinstance(data, list):
            raise HearthValueError(f"{where or 'the file'}: fields needs to be a list")
        out: list[Any] = []
        for i, x in enumerate(data, 1):
            at = (where + ", " if where else "") + f"field {i}"
            if not isinstance(x, dict):
                raise HearthValueError(f"{at}: it needs to be in braces", hint='like {"name": "kind", "type": "u8"}')
            if isinstance(x.get("name"), str):
                at += f" ({x['name']})"
            if "fields" in x:
                _keys_of(x, _GROUP_KEYS, at)
                out.append(_Group(x, at, self))
            elif "switch" in x:
                _keys_of(x, _CHOICE_KEYS, at)
                out.append(_Choice(x, at, self))
            else:
                _keys_of(x, _KEYS, at)
                out.append(_Leaf(x, at, self))
        return out

    def finish(self) -> None:
        """Every name in a sum has to be some field's."""
        for s, where in self.sums:
            for name in s.names:
                for part in name.split("."):
                    if part not in self.names and part not in _OURS:
                        near = difflib.get_close_matches(part, sorted(self.names), 1)
                        raise HearthValueError(f"{where}: there's no field called {part!r}, in {s.text!r}",
                                               hint=f"did you mean {near[0]!r}?" if near else None)


# ------------------------------------------------------------------ reading a message
class _Run:
    """One message being read."""

    def __init__(self, data: bytes, start: int, sport: int, dport: int):
        self.data, self.start, self.at, self.end = data, start, start, len(data)
        self.bounded = False                         # whether the end is a group's, not only the packet's
        self.count = self.index = 0
        self.ports = {"sport": sport, "dport": dport}

    def want(self, n: int, where: str) -> None:
        if self.at + n > self.end:
            if self.bounded:
                raise _Bad(f"{where}: it goes past the end of its group")
            raise _Short(self.at + n - self.start, where)

    def take(self, n: int, where: str) -> bytes:
        self.want(n, where)
        self.at += n
        return self.data[self.at - n:self.at]

    def until(self, end: bytes, where: str) -> bytes:
        i = self.data.find(end, self.at, self.end)
        if i < 0:
            if self.bounded or self.end - self.at > 65536:
                raise _Bad(f"{where}: its end isn't there")
            raise _Short(self.end - self.start + 1, where)
        out = self.data[self.at:i]
        self.at = i + len(end)
        return out

    def size_of(self, n: Any, where: str) -> int:
        if type(n) not in (int, bool) or n < 0:
            raise _Bad(f"{where}: its length came to {n}")
        if n > MAX_MESSAGE:
            raise _Bad(f"{where}: a length of {n:,} is more than it can be")
        return int(n)

    def enough(self) -> None:
        if self.count > _MAX_VALUES:
            raise _Bad(f"it has more than {_MAX_VALUES:,} fields")

    def note(self, out: list[Value], scope: dict[str, Any], v: Value, known: Any = None) -> None:
        self.count += 1
        self.enough()
        v.at -= self.start
        out.append(v)
        scope[v.name] = v.value if known is None else known

    def look(self, scope: dict[str, Any]) -> Callable[[str], Any]:
        def find(name: str) -> Any:
            if name == "left":
                return self.end - self.at
            if name == "at":
                return self.at - self.start
            if name == "index":
                return self.index
            if name in self.ports:
                return self.ports[name]
            first, *rest = name.split(".")
            here: Any = scope
            while first not in here:
                if "" not in here:
                    return 0
                here = here[""]
            x = here[first]
            for part in rest:
                x = x.get(part, 0) if isinstance(x, dict) else 0
            return 0 if isinstance(x, dict) else x
        return find

    def one(self, f: Any, out: list[Value], scope: dict[str, Any]) -> None:
        if f.when is None or f.when(self.look(scope)):
            f.read(self, out, scope)


class Protocol:
    """A protocol, from its description. Made by :func:`load_protocol` or :func:`read_protocol`.

    **The file:** ``name`` (lower case, used in filters), ``title``, ``about``, ``on`` (a filter saying which packets to
    try), ``order`` (``big``, the usual one on networks, or ``little``), ``fields``, and ``info``, a message on one line.
    Over TCP, messages may be spread over packets or share one: the description says where each ends.

    **A field** has a ``name`` and a ``type``:

    - ``u8 u16 u24 u32 u40 u48 u56 u64`` and ``i8`` to ``i64`` (signed), ``f32 f64``; ``le`` or ``be`` on the end sets the
      order for one (``u16le``). ``varint`` is seven bits a byte, the lowest first.
    - ``text`` and ``bytes``: as long as ``length`` says, up to ``until`` (some text that ends it), or all that's left.
      ``length`` is a number, a sum, or a whole number's type that comes first (``"length": "u16"``). ``encoding`` is for text.
    - ``ipv4 ipv6 mac uuid``, and ``skip`` with a ``length``, for what doesn't matter.

    and any of: ``names`` (what values mean: ``{"1": "hello", "4-7": "reserved"}``), ``flags`` (what bits mean:
    ``{"0x01": "urgent"}``), ``bits`` (a whole number split up from the top: ``[{"name": "version", "size": 4}, ...]``),
    ``show`` (``hex``, ``time`` for seconds since 1970, or ``ntp``), ``scale`` and ``unit``, ``about``, ``when`` (only there if a
    sum isn't 0), and ``expect`` (a value, or a list: anything else means it isn't this protocol).

    **A group** has ``fields`` of its own; ``length`` keeps them within so many bytes, and ``repeat`` (a sum, or
    ``"all"`` for as long as there are bytes) reads it again and again. **A choice** has ``switch``, a sum, and
    ``cases``: ``{"1": [fields], "2,5-7": [fields], "else": [fields]}``.

    **A sum** is made of numbers, text in quotes, earlier fields by name, ``+ - * // % & | ^ << >>``, comparisons, ``and``, ``or``,
    ``not`` and brackets. A field inside a group is ``header.length``. One that wasn't there counts as 0. There's also
    ``left`` (bytes left, in the group or the packet), ``at`` (bytes read so far), ``index`` (which time round, from 0),
    ``sport`` and ``dport``.
    """

    def __init__(self, data: dict[str, Any], path: str = ""):
        if not isinstance(data, dict):
            raise HearthValueError("a protocol's file needs to be one thing in braces", hint='{"name": ..., "on": ..., "fields": [...]}')
        _keys_of(data, _FILE_KEYS, "the file")
        self.path = path
        name = data.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise HearthValueError("the protocol needs a name", hint="small letters, digits and _, starting with a letter")
        if name in _WORDS or name == "contains":
            raise HearthValueError(f"{name!r} already means something in a filter: choose another name")
        self.name = name
        self.title = _string(data, "title", "the file") or name
        self.about = _string(data, "about", "the file")
        on = data.get("on")
        if not isinstance(on, str) or not on.strip():
            raise HearthValueError("the protocol needs to say which packets it's on", hint='like "on": "udp port 4210"')

        def no_names(host: str) -> list[str]:
            raise HearthValueError(f"on: use an address, not a name ({host})")
        try:
            self.on: Filter = parse_filter(on, lookup=no_names, protocols=())
        except HearthValueError as e:
            raise HearthValueError(f"on: {e.message}", hint=e.hint) from None
        order = data.get("order", "big")
        if order not in ("big", "little"):
            raise HearthValueError("order can be big or little")
        kit = _Maker(order == "little")
        self._fields = kit.fields(data.get("fields"), "")
        if not self._fields:
            raise HearthValueError("the protocol needs some fields")
        kit.finish()
        self.names = kit.names
        self.info = _string(data, "info", "the file")
        for path_ in re.findall(r"\{([^}]*)\}", self.info):
            if any(part not in self.names for part in path_.split(".")):
                near = difflib.get_close_matches(path_, sorted(self.names), 1)
                raise HearthValueError(f"info: there's no field called {path_!r}", hint=f"did you mean {near[0]!r}?" if near else None)
        self.by_port = _only_ports(self.on.tree)

    def __repr__(self) -> str:
        return f"Protocol({self.name!r})"

    def _one(self, data: bytes, start: int, sport: int, dport: int) -> Message:
        """The message that starts at ``start``."""
        r = _Run(data, start, sport, dport)
        out: list[Value] = []
        scope: dict[str, Any] = {}
        try:
            for f in self._fields:
                r.one(f, out, scope)
            if r.at == start:
                raise _Bad("there's nothing in it")
        except _Bad as e:
            return Message(self, out, len(data) - start, str(e))
        except _Short as e:
            e.args = (out,)
            raise
        return Message(self, out, r.at - start)

    def read(self, data: bytes, sport: int = 0, dport: int = 0) -> list[Message]:
        """The messages in some bytes; the last may have a ``problem``. Empty if it isn't this protocol."""
        out: list[Message] = []
        at = 0
        while at < len(data):
            try:
                m = self._one(data, at, sport, dport)
            except _NotIt:
                if not out:
                    return []
                m = Message(self, [], len(data) - at, "what follows isn't another message")
            except _Short as e:
                m = Message(self, e.args[0], len(data) - at, f"it ends early, in {e.name}")
            out.append(m)
            at += m.size
        return out


def _only_ports(tree: Any) -> bool:
    """Whether a filter goes only by protocol and port, so the answer can be remembered."""
    if isinstance(tree, (_All, _Any)):
        return all(map(_only_ports, tree.parts))
    return _only_ports(tree.part) if isinstance(tree, _Not) else isinstance(tree, _Ports) or isinstance(tree, _Proto) and tree.name in ("tcp", "udp")


def read_protocol(text: str | dict[str, Any], path: str = "") -> Protocol:
    """A protocol from its description, as JSON or already read from it.

    :raises HearthValueError: something in it isn't right; it says which field
    """
    if isinstance(text, str):
        try:
            text = json.loads(text)
        except ValueError as e:
            where = f"line {e.lineno}: {e.msg}" if isinstance(e, json.JSONDecodeError) else str(e)
            raise HearthValueError(f"it isn't JSON: {where}") from None
        except RecursionError:
            raise HearthValueError("it's nested too deeply") from None
    return Protocol(text, path)                      # type: ignore[arg-type]


def load_protocol(path: str | Path) -> Protocol:
    """A protocol from its file.

    :raises HearthValueError: something in it isn't right
    :raises StorageError: it can't be read
    """
    p = Path(path)
    try:
        text = p.read_text("utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {p.name}: {e.strerror or e}", cause=e, path=str(p)) from e
    except UnicodeDecodeError:
        raise HearthValueError(f"{p.name}: it isn't UTF-8 text") from None
    try:
        return read_protocol(text, str(p))
    except HearthValueError as e:
        raise HearthValueError(f"{p.name}: {e.message}", hint=e.hint) from None


@lru_cache(maxsize=1)
def built_in() -> tuple[Protocol, ...]:
    """The protocols that come with it, always looked for."""
    return tuple(load_protocol(p) for p in sorted(PROTOCOLS.glob("*.json")))


def with_built_in(protocols: Iterable["Protocol | str | Path"]) -> list[Protocol]:
    """Some protocols (or their files), then the built-in ones whose names they don't take."""
    own: dict[str, Protocol] = {}
    for p in protocols:
        p = p if isinstance(p, Protocol) else load_protocol(p)
        own[p.name] = p
    return [*own.values(), *(p for p in built_in() if p.name not in own)]


# ------------------------------------------------------------------ in a capture
class _Side:
    """What one end of a TCP conversation has sent, as far as it's been read."""
    __slots__ = ("next", "held", "need", "waiting")

    def __init__(self) -> None:
        self.next: int | None = None
        self.held = bytearray()
        self.need = 0                                # no use trying before there are this many
        self.waiting: dict[int, bytes] = {}          # what came early, by its sequence number


class Dissector:
    """Decodes a capture's packets with some protocols, one packet at a time, in order: :meth:`add` gives the
    messages that end in each. TCP is put together first, so a message can be spread over packets."""

    def __init__(self, protocols: Iterable[Protocol] | None = None):
        self.protocols = list(built_in() if protocols is None else protocols)
        self._sides: OrderedDict[tuple, _Side] = OrderedDict()
        self._which: dict[tuple, list[Protocol]] = {}
        self._always = [p for p in self.protocols if not p.by_port]

    def _wanted(self, d: Decoded) -> list[Protocol]:
        key = (d.proto, d.sport, d.dport)
        found = self._which.get(key)
        if found is None:
            if len(self._which) >= 65536:
                self._which.clear()
            found = self._which[key] = [p for p in self.protocols if p.by_port and p.on(d)]
        return found if not self._always else [p for p in self.protocols if p in found or not p.by_port and p.on(d)]

    def add(self, d: Decoded) -> list[Message]:
        """The messages that end in a packet. For a split packet, give it whole."""
        if d.proto not in ("tcp", "udp"):
            return []
        wanted = self._wanted(d)
        if not wanted:
            return []
        if d.proto == "udp":
            for p in wanted:
                found = p.read(d.payload, d.sport, d.dport)
                if found:
                    if d.size > len(d.payload) and found[-1].problem:
                        found[-1].problem = "the packet was captured cut short"
                    return found
            return []
        return self._tcp(d, wanted)

    def _tcp(self, d: Decoded, wanted: list[Protocol]) -> list[Message]:
        key = (d.src, d.sport, d.dst, d.dport)
        side = self._sides.get(key)
        if side is None or "S" in d.flags:
            while len(self._sides) >= 4096:
                self._sides.popitem(last=False)
            side = self._sides[key] = _Side()
        self._sides.move_to_end(key)
        if "S" in d.flags:
            side.next = d.seq + 1 & 0xFFFFFFFF
            return []
        if not d.payload:
            return []
        if side.next is None:
            side.next = d.seq
        if len(d.payload) < d.size:                  # cut short, so nothing after it follows on
            side.held.clear()
            side.waiting.clear()
            side.next, side.need = d.seq + d.size & 0xFFFFFFFF, 0
            return []
        ahead = _past(d.seq, side.next)
        out: list[Message] = []
        if ahead > 0:                                # something's missing: wait for it a while
            side.waiting[d.seq] = d.payload
            if len(side.waiting) <= 32 and sum(map(len, side.waiting.values())) <= MAX_MESSAGE:
                return []
            side.held.clear()
            side.need = 0
            side.next = min(side.waiting, key=lambda s: _past(s, d.seq))
        else:
            out += self._more(d, side, d.seq, d.payload, wanted)
        while side.waiting:
            seq = min(side.waiting, key=lambda s: _past(s, side.next or 0))
            if _past(seq, side.next) > 0:
                break
            out += self._more(d, side, seq, side.waiting.pop(seq), wanted)
        return out

    def _more(self, d: Decoded, side: _Side, seq: int, data: bytes, wanted: list[Protocol]) -> list[Message]:
        assert side.next is not None
        data = data[-_past(seq, side.next):] if seq != side.next else data
        if not data:                                 # all of it had come before
            return []
        side.next = side.next + len(data) & 0xFFFFFFFF
        side.held += data
        if len(side.held) < side.need:
            return []
        held, at = bytes(side.held), 0
        out: list[Message] = []
        side.need = 0
        while at < len(held):
            for p in wanted:
                try:
                    m = p._one(held, at, d.sport, d.dport)
                    break
                except _NotIt:
                    continue
                except _Short as e:
                    if e.need > MAX_MESSAGE:
                        m = Message(p, e.args[0], len(held) - at, "it's too big to put together")
                        break
                    side.need = e.need
                    side.held = bytearray(held[at:])
                    return out
            else:
                break                                # none of them: try again from the next packet
            out.append(m)
            at += m.size
        side.held.clear()
        return out


def _past(a: int, b: int) -> int:
    """How far one sequence number is past another, allowing for them wrapping round."""
    return (a - b + 0x80000000 & 0xFFFFFFFF) - 0x80000000
