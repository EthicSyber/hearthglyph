"""Windows' own event log files, .evtx, read on any computer: those in ``C:\\Windows\\System32\\winevt\\Logs``, and those Event Viewer saves.

Each event comes out as the XML Windows would show for it, so :class:`~hearthglyph.bench.logs.LogFile` reads one like any other log. What the
file doesn't have is Windows' sentence for each event: that's in the programs on the PC it came from. The names and values are all there.

A file copied while Windows was writing to it, one that's cut short, and one with damage in the middle are read as far as they can be. An event
that can't be read is still one of the list, with its number.

::

    with open("Security.evtx", "rb") as f:
        for record in read_evtx(f):
            print(record.number, record.xml)
"""
from __future__ import annotations

import datetime as _dt
import re
import struct
import uuid
from dataclasses import dataclass
from typing import Any, BinaryIO, Callable, Iterator

from ..errors import HearthglyphException

__all__ = ["EvtxRecord", "EvtxError", "read_evtx"]

EVTX_START = b"ElfFile\0"
_HEAD, _CHUNK, _FIRST = 4096, 65536, 512
_MARK = b"**\0\0"
_DEEP = 40                                                             # elements, or templates, inside one another
_BUDGET = 40_000_000                                                   # letters and steps for one chunk: a file can be made to unfold without end


class EvtxError(HearthglyphException):
    """It isn't an .evtx file, or none of it can be read."""


@dataclass(slots=True)
class EvtxRecord:
    """One event of the file. ``number`` is Windows' for it, ``written`` when it was written down, in UTC, and ``xml`` what it says: empty if
    that's damaged. ``number`` is 0 where even that is lost."""
    number: int
    written: _dt.datetime | None
    xml: str


class _Damaged(ValueError):
    pass


_u16, _u32, _u64 = (struct.Struct(x).unpack_from for x in ("<H", "<I", "<Q"))
_1601 = _dt.datetime(1601, 1, 1, tzinfo=_dt.timezone.utc)
_ENTITIES = {"amp": "&amp;", "lt": "&lt;", "gt": "&gt;", "quot": "&quot;", "apos": "&apos;"}


def _safe(text: str) -> str:
    if "&" in text:
        text = text.replace("&", "&amp;")
    if "<" in text:
        text = text.replace("<", "&lt;")
    if ">" in text:
        text = text.replace(">", "&gt;")
    return text.replace('"', "&quot;") if '"' in text else text


def _when(ticks: int) -> _dt.datetime | None:
    """A Windows time: tenths of a millionth of a second since 1601."""
    try:
        return _1601 + _dt.timedelta(microseconds=ticks // 10)
    except OverflowError:
        return None


def _filetime(b: bytes) -> str:
    ticks = _u64(b)[0]
    t = _when(ticks)
    return f"{t:%Y-%m-%dT%H:%M:%S}.{ticks % 10_000_000:07}Z" if t else ""


def _systemtime(b: bytes) -> str:
    year, month, _weekday, day, hour, minute, second, thousandths = struct.unpack_from("<8H", b)
    return f"{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}.{thousandths:03}0000Z"


def _sid(b: bytes) -> str:
    many = b[1]
    return "-".join(["S", str(b[0]), str(int.from_bytes(b[2:8], "big")), *(str(x) for x in struct.unpack_from(f"<{many}I", b, 8))])


def _hex(b: bytes) -> str:
    return f"0x{int.from_bytes(b, 'little'):x}"


def _number(how: str) -> Callable[[bytes], str]:
    read = struct.Struct("<" + how).unpack_from
    return lambda b: str(read(b)[0])


def _real(how: str, digits: int) -> Callable[[bytes], str]:
    read = struct.Struct("<" + how).unpack_from
    return lambda b: f"{read(b)[0]:.{digits}g}"


#: How to write each kind of value, and how long one is (0 where it's as long as it says)
_KINDS: dict[int, tuple[int, Callable[[bytes], str]]] = {
    0x01: (0, lambda b: b[:len(b) & ~1].decode("utf-16-le", "replace").rstrip("\0")), 0x02: (0, lambda b: b.decode("cp1252", "replace").rstrip("\0")),
    0x03: (1, _number("b")), 0x04: (1, _number("B")), 0x05: (2, _number("h")), 0x06: (2, _number("H")), 0x07: (4, _number("i")), 0x08: (4, _number("I")),
    0x09: (8, _number("q")), 0x0a: (8, _number("Q")), 0x0b: (4, _real("f", 7)), 0x0c: (8, _real("d", 15)), 0x0d: (4, lambda b: "true" if any(b) else "false"),
    0x0e: (0, lambda b: b.hex().upper()), 0x0f: (16, lambda b: "{" + str(uuid.UUID(bytes_le=b)) + "}"), 0x10: (0, _hex), 0x11: (8, _filetime),
    0x12: (16, _systemtime), 0x13: (0, _sid), 0x14: (4, _hex), 0x15: (8, _hex)}


@dataclass(slots=True)
class _Value:
    """A place in a template that a value goes. ``alone`` is for one that's all there is in its element, which is there again for each of a list.
    ``optional`` is for an element that isn't there without it."""
    number: int
    before: str = ""
    after: str = ""
    alone: bool = False
    optional: bool = False


class _Chunk:
    """64 KB of a file. Names and templates are kept once in each, and what uses them says where they are."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.names: dict[int, tuple[str, int]] = {}
        self.templates: dict[int, list[Any]] = {}
        self.left = _BUDGET

    def spend(self, n: int) -> None:
        self.left -= n
        if self.left < 0:
            raise _Damaged("it unfolds into too much")

    def string(self, at: int) -> tuple[str, int]:
        end = at + 2 + 2 * _u16(self.data, at)[0]
        if end > len(self.data):
            raise _Damaged("words that go on past the end")
        return self.data[at + 2:end].decode("utf-16-le", "replace"), end

    def name(self, at: int) -> tuple[str, int]:
        """The name that's told of here, and where to go on: a name is written out where it's first used."""
        where = _u32(self.data, at)[0]
        if where not in self.names:
            text, end = self.string(where + 6)
            self.names[where] = re.sub(r"[^\w.\-:]", "_", text) or "_", end + 2
        text, end = self.names[where]
        return text, end if where == at + 4 else at + 4

    # ---- what's between tags
    def content(self, at: int, end: int, out: list[Any], deep: int, template: bool = False) -> int:
        """Read what's there up to a closing tag or the end, and add it to ``out``: text, and places for values. In a ``template``, each element has
        two bytes more."""
        data = self.data
        if deep > _DEEP:
            raise _Damaged("too many things inside one another")
        while at < end:
            self.spend(1)
            token = data[at] & 0x0f if data[at] & 0xb0 == 0 else 255
            if token == 0x01:
                at = self.element(at, end, out, deep + 1, template)
            elif token == 0x04:
                return at + 1
            elif token == 0x00:
                return at + 1
            elif token == 0x0f:
                at += 4
            elif token == 0x0c:
                at = self.instance(at, out, deep + 1)
            elif token in (0x0a, 0x0b):                                # instructions for a program: nothing for us
                at = self.name(at + 1)[1] if token == 0x0a else self.string(at + 1)[1]
            else:
                at = self.words(at, out)
        return at

    def words(self, at: int, out: list[Any]) -> int:
        """Text, or a place for a value: what can be in an element and in an attribute alike."""
        token = self.data[at] & 0x0f if self.data[at] & 0xb0 == 0 else 255
        if token == 0x05:
            text, end = self.string(at + 2)
            out.append(_safe(text))
        elif token == 0x07:
            text, end = self.string(at + 1)
            out.append(_safe(text))
        elif token == 0x08:
            text, end = _safe(chr(_u16(self.data, at + 1)[0])), at + 3
            out.append(text)
        elif token == 0x09:
            text, end = self.name(at + 1)
            out.append(_ENTITIES.get(text, ""))
        elif token in (0x0d, 0x0e):
            out.append(_Value(_u16(self.data, at + 1)[0], optional=token == 0x0e))
            return at + 4
        else:
            raise _Damaged(f"a part of kind {self.data[at]:#04x}")
        self.spend(len(text))
        return end

    def element(self, at: int, end: int, out: list[Any], deep: int, template: bool) -> int:
        data = self.data
        listed = data[at] & 0x40
        name, at = self.name(at + (7 if template else 5))
        opened = f"<{name}"
        if listed:
            at += 4
            while data[at] & 0xbf == 0x06:
                self.spend(1)
                attribute, at = self.name(at + 1)
                parts: list[Any] = []
                while data[at] & 0xbf not in (0x01, 0x02, 0x03, 0x06):
                    at = self.words(at, parts)
                if len(parts) == 1 and isinstance(parts[0], _Value):   # without a value, it isn't there at all
                    out.append(opened)
                    parts[0].before, parts[0].after = f' {attribute}="', '"'
                    out.append(parts[0])
                    opened = ""
                    continue
                out += [f'{opened} {attribute}="', *parts]
                opened = '"'
        if data[at] == 0x03:
            out.append(opened + "/>")
            return at + 1
        if data[at] != 0x02:
            raise _Damaged("a tag without an end")
        inside: list[Any] = []
        at = self.content(at + 1, end, inside, deep, template)
        if len(inside) == 1 and isinstance(inside[0], _Value) and not inside[0].before and opened[:1] == "<":
            place = inside[0]
            place.alone, place.before, place.after = True, opened + ">", f"</{name}>"
            out.append(place)
        else:
            out += [opened + ">", *inside, f"</{name}>"]
        return at

    # ---- a template, and what goes in it
    def instance(self, at: int, out: list[Any], deep: int) -> int:
        """A template with its values: words in ``out``."""
        data = self.data
        where, at = _u32(data, at + 6)[0], at + 10
        size = _u32(data, where + 20)[0]
        if where == at:
            at += 24 + size
        parts = self.templates.get(where)
        if parts is None:
            parts = []
            if where + 24 + size > len(data):
                raise _Damaged("a template that goes on past the end")
            self.content(where + 24, where + 24 + size, parts, deep + 1, template=True)
            self.templates[where] = parts
        many = _u32(data, at)[0]
        at += 4
        start = at + 4 * many
        if start > len(data):
            raise _Damaged("values that go on past the end")
        values = []
        for n in range(many):
            size, kind = _u16(data, at + 4 * n)[0], data[at + 4 * n + 2]
            values.append((kind, start, size))
            start += size
        if start > len(data):
            raise _Damaged("values that go on past the end")
        self.spend(many + len(parts))
        written: dict[int, list[str]] = {}
        for x in parts:
            if isinstance(x, str):
                out.append(x)
                self.spend(len(x))
                continue
            if x.number >= len(values):
                kind, words = 0, [""]
            else:
                kind = values[x.number][0]
                if x.number not in written:
                    written[x.number] = self.value(*values[x.number], deep + 1)
                words = written[x.number]
            if kind == 0 and x.before and (x.optional or not x.alone):
                continue
            text = "".join(x.before + w + x.after for w in words) if x.alone else x.before + ", ".join(words) + x.after
            self.spend(len(text))
            out.append(text)
        return start

    def value(self, kind: int, at: int, size: int, deep: int) -> list[str]:
        """A value in words, or each of a list of them."""
        if kind == 0 or not size and kind != 0x81:
            return [""]
        b = self.data[at:at + size]
        if kind == 0x21:
            out: list[Any] = []
            self.content(at, at + size, out, deep + 1)
            return ["".join(x for x in out if isinstance(x, str))]
        length, write = _KINDS.get(kind & 0x7f, (0, bytes.hex))
        if kind & 0x80:
            if kind == 0x81:
                return [_safe(x) for x in b[:size & ~1].decode("utf-16-le", "replace").removesuffix("\0").split("\0")]
            if kind == 0x82:
                return [_safe(x) for x in b.decode("cp1252", "replace").removesuffix("\0").split("\0")]
            if length:
                self.spend(size)
                return [write(b[n:n + length]) for n in range(0, size - length + 1, length)] or [""]
        try:
            return [_safe(write(b))]
        except (struct.error, IndexError, ValueError):                 # shorter than its kind should be
            return [b.hex().upper()]

    def xml(self, at: int, end: int) -> str:
        """The event between two places, or "" if it can't be read."""
        out: list[Any] = []
        try:
            self.content(at, end, out, 0)
            return "".join(x for x in out if isinstance(x, str))
        except (_Damaged, struct.error, IndexError, ValueError):
            return ""

    # ---- one event after another
    def _whole(self, at: int) -> int:
        """How long the event here is, or 0 if there's no whole one."""
        if self.data[at:at + 4] != _MARK or at + 28 > len(self.data):
            return 0
        size = _u32(self.data, at + 4)[0]
        return size if 28 <= size <= len(self.data) - at and _u32(self.data, at + size - 4)[0] == size else 0

    def records(self, dirty: bool, counted: bool = True) -> Iterator[EvtxRecord]:
        """The events that are here. ``dirty`` is for a file Windows hadn't finished with, and ``counted`` says whether this part is one of those
        the file says it has."""
        data = self.data
        good = data[:8] == b"ElfChnk\0"
        last_number, free = _u64(data, 32)[0], _u32(data, 48)[0]
        if not good or not _FIRST <= free <= _CHUNK:
            free, last_number = _CHUNK, 0
        at, last = _FIRST, 0
        while at < _CHUNK:
            size = self._whole(at)
            number = _u64(data, at + 8)[0] if size else 0
            if at >= free and not (dirty and size and number == last + 1):         # what's left there is older, unless Windows was still writing
                break
            if size:
                yield EvtxRecord(number, _when(_u64(data, at + 16)[0]), self.xml(at + 24, at + size - 4))
                at, last = at + size, number
                continue
            if last and data[at:at + 4] == _MARK and _u64(data, at + 8)[0] == last + 1:                  # the next one, all but its last bytes
                size = _u32(data, at + 4)[0]
                if 28 <= size <= _CHUNK - at and (words := self.xml(at + 24, at + size - 4)):
                    last += 1
                    yield EvtxRecord(last, _when(_u64(data, at + 16)[0]), words)
                    at += size
                    continue
            new = at + 1
            while (new := data.find(_MARK, new, free)) >= 0 and not self._whole(new):
                new += 1
            if new < 0 and not good and not last and not counted:      # it isn't part of the log
                break
            if new >= 0 or data[at:free].strip(b"\0") or last < last_number:       # nothing but noughts is only room to spare
                yield EvtxRecord(0, None, "")
            if new < 0:
                break
            at = new


def read_evtx(f: BinaryIO) -> Iterator[EvtxRecord]:
    """The events of an .evtx file, as they're gone through. They come in the file's order, which isn't always that of time: once a log is full,
    Windows starts again from its beginning.

    :param f: the file, open in bytes
    :raises EvtxError: it isn't one
    """
    head = f.read(_HEAD)
    if head[:8] != EVTX_START:
        raise EvtxError("it isn't an .evtx file", hint="one starts with ElfFile")
    if len(head) < _HEAD:
        raise EvtxError("there's only the beginning of the file")
    dirty, many, n = bool(_u32(head, 120)[0] & 1), _u16(head, 42)[0], 0
    while data := f.read(_CHUNK):
        while len(data) < _CHUNK and (more := f.read(_CHUNK - len(data))):
            data += more
        n += 1
        if data.count(0) == len(data):                                 # room Windows has set aside
            continue
        yield from _Chunk(data.ljust(_CHUNK, b"\0")).records(dirty, n <= many)
