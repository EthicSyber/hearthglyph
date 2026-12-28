"""Conversations put back together from a packet capture: what each side of a TCP or UDP flow sent, in
order, with packets that came twice, late, split or not at all sorted out. And from those, HTTP
requests with their answers, and the files they carried.

::

    cap = read("capture.pcapng")
    for s in streams(cap):
        print(s.a, "→", s.b, len(s.data("a")), "bytes, then back", len(s.data("b")))
    for x in exchanges(cap):
        print(x.method, x.url, x.status, x.type, len(x.response.body))
    save_files(exchanges(cap), "found/")

Everything here reads plain text off the wire: what's inside TLS or QUIC stays private, and shows only
as bytes. Files are saved without being checked, so treat them as you would any stranger's.
"""
from __future__ import annotations

import re
import zlib
from bisect import bisect_right
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import unquote

from ..errors import StorageError
from .h2 import PREFACE, Http2Side, Http2Stream
from .pcap import Capture, Decoded, Flow, Packet, Reassembler, _end, decode
from .sockets import hexdump, printable

__all__ = ["Chunk", "Stream", "streams", "in_flow", "HttpMessage", "Exchange", "exchanges", "save_files", "safe_name",
           "MAX_HOLE", "MAX_BODY"]

#: The most missing bytes one side of a conversation is read across; more, and the rest is left out
MAX_HOLE = 16 * 1024 * 1024
#: The most a compressed body is unpacked to
MAX_BODY = 64 * 1024 * 1024
_MAX_HEAD = 256 * 1024


# --------------------------------------------------------------- conversations
@dataclass(frozen=True)
class Chunk:
    """Some of what one side sent: ``side`` is ``a`` or ``b``, ``t`` when it came. If ``missing``
    is set, that many bytes weren't captured here, and ``data`` is empty."""
    side: str
    t: float
    data: bytes = b""
    missing: int = 0


class _Side:
    """The segments one side sent, by where they go."""

    def __init__(self) -> None:
        self.start: int | None = None                # where the first byte goes, once its SYN is seen
        self.syn = -1
        self.finished = False                        # its FIN was seen
        self._seq = self._at = 0
        self.segments: list[tuple[int, int, bytes, int, float]] = []       # place, order, data, size, time

    def place(self, seq: int) -> int:
        """A 32-bit sequence number as a place that keeps growing when the numbers wrap round."""
        if not self.segments and self.start is None:
            self._seq = seq
        step = (seq - self._seq + 0x80000000 & 0xFFFFFFFF) - 0x80000000
        self._seq, self._at = seq, self._at + step
        return self._at

    def add(self, d: Decoded, order: int, t: float) -> None:
        at = self.place(d.seq)
        if "S" in d.flags:
            at += 1                                  # the SYN takes a number itself
            self.syn, self.start = d.seq, at
        if "F" in d.flags:
            self.finished = True
        if d.size and "R" not in d.flags:            # a reset can carry a message: it isn't part of the talk
            self.segments.append((at, order, d.payload, d.size, t))

    def chunks(self, side: str) -> list[tuple[int, Chunk]]:
        """In order, each with the packet that made it readable."""
        segs = sorted(self.segments, key=lambda s: (s[0], -len(s[2]), s[1]))
        if not segs:
            return []
        out: list[tuple[int, Chunk]] = []
        at = segs[0][0] if self.start is None else self.start
        last, when, lost = 0, 0.0, 0
        end = max(s[0] + s[3] for s in segs)
        for place, order, data, _size, t in segs:
            if place + len(data) <= at:
                continue                             # sent again
            if order > last:
                last, when = order, t
            if place > at:
                lost += place - at
                if lost > MAX_HOLE:
                    return out
                out.append((last, Chunk(side, when, missing=place - at)))
                at = place
            out.append((last, Chunk(side, when, data[at - place:])))
            at = place + len(data)
        if 0 < end - at <= MAX_HOLE - lost:          # the last of it was captured cut short
            out.append((last, Chunk(side, when, missing=end - at)))
        return out


@dataclass
class Stream:
    """One conversation: ``a`` opened it (or spoke first, if its start wasn't captured) with ``b``.
    ``ended`` is ``closed``, ``reset``, or empty if the capture stopped first."""
    proto: str
    a: str
    b: str
    first: float = 0.0
    last: float = 0.0
    packets: int = 0
    opened: bool = False
    ended: str = ""
    _sides: dict[str, _Side] = field(default_factory=lambda: {"a": _Side(), "b": _Side()}, repr=False)
    _parts: list[Chunk] = field(default_factory=list, repr=False)
    _ready: bool = field(default=False, repr=False)

    def _add(self, side: str, d: Decoded, order: int, t: float) -> None:
        self.packets += 1
        self.first = t if self.packets == 1 else min(self.first, t)
        self.last = max(self.last, t)
        self._ready = False
        if self.proto == "udp":
            if d.size:
                self._parts.append(Chunk(side, t, d.payload))
                if d.size > len(d.payload):
                    self._parts.append(Chunk(side, t, missing=d.size - len(d.payload)))
            return
        self._sides[side].add(d, order, t)
        if "R" in d.flags:
            self.ended = "reset"
        elif "F" in d.flags and not self.ended:
            self.ended = "closed"

    @property
    def chunks(self) -> list[Chunk]:
        """What both sides said, in the order it could be read."""
        if self.proto == "tcp" and not self._ready:
            both = self._sides["a"].chunks("a") + self._sides["b"].chunks("b")
            self._parts = [c for _order, c in sorted(both, key=lambda x: x[0])]
            self._ready = True
        return self._parts

    def data(self, side: str) -> bytes:
        """Everything one side sent (``a`` or ``b``); bytes that weren't captured are zeros."""
        return b"".join(c.data or bytes(c.missing) for c in self.chunks if c.side == side)

    def missing(self, side: str) -> int:
        """How many bytes one side sent that weren't captured."""
        return sum(c.missing for c in self.chunks if c.side == side)

    def turns(self) -> list[tuple[str, float, bytes, int]]:
        """Who spoke in turn: ``(side, time, data, missing)``, with neighbouring chunks joined."""
        out: list[tuple[str, float, bytes, int]] = []
        run: list[Chunk] = []

        def close() -> None:
            if run:
                out.append((run[0].side, run[0].t, b"".join(c.data for c in run), 0))
                run.clear()
        for c in self.chunks:
            if c.missing:
                close()
                out.append((c.side, c.t, b"", c.missing))
                continue
            if run and (run[0].side != c.side or self.proto == "udp"):
                close()
            run.append(c)
        close()
        return out

    def title(self) -> str:
        """One line on who and how much."""
        sent, back = (sum(len(c.data) for c in self.chunks if c.side == s) for s in "ab")
        lost = self.missing("a") + self.missing("b")
        return (f"{self.proto} {self.a} → {self.b} · {self.packets:,} packets · {sent:,} B sent, {back:,} B back"
                + (f" · {self.last - self.first:.3f}s" if self.last > self.first else "")
                + (f" · {self.ended}" if self.ended else "")
                + (f" · {lost:,} B not captured" if lost else ""))

    def text(self, limit: int = 4096, as_hex: bool = False) -> str:
        """The conversation to read: ``→`` from ``a``, ``←`` from ``b``, as text where it is text and as hex
        where it isn't, ``limit`` bytes of each turn."""
        lines = [self.title()]
        for side, t, data, missing in self.turns():
            arrow = "→" if side == "a" else "←"
            if missing:
                lines.append(f"{arrow} {missing:,} bytes weren't captured")
                continue
            lines.append(f"{arrow} {t - self.first:.3f}s  {len(data):,} B")
            lines += ["  " + ln for ln in show(data[:limit], as_hex)]
            if len(data) > limit:
                lines.append(f"  ... and {len(data) - limit:,} more bytes")
        return "\n".join(lines) + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {"proto": self.proto, "a": self.a, "b": self.b, "packets": self.packets, "first": round(self.first, 6),
                "duration": round(self.last - self.first, 6), "opened": self.opened, "ended": self.ended,
                "turns": [{"from": side, "t": round(t, 6), "missing": missing, "hex": data.hex()}
                          for side, t, data, missing in self.turns()]}


def is_text(data: bytes) -> bool:
    """Whether bytes read as text: UTF-8 (perhaps cut off in a character) with hardly any control bytes."""
    head = data[:4096]
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as e:
        if e.start < len(head) - 3 or e.reason != "unexpected end of data":
            return False
    odd = sum(1 for b in head if b < 32 and b not in (9, 10, 13) or b == 127)
    return odd * 50 <= len(head)


def show(data: bytes, as_hex: bool = False) -> list[str]:
    """Bytes as lines to read: text if they are text, or else hex."""
    if as_hex or not is_text(data):
        return hexdump(data)
    return printable(data.replace(b"\r\n", b"\n").removesuffix(b"\n")).expandtabs(4).split("\n")


def in_flow(d: Decoded, flow: Flow, ports: tuple[int, int] | None = None) -> bool:
    """Whether a packet belongs to a flow (either way round). ``ports`` stand in for its own, for a
    piece of a split packet (see :meth:`~hearthglyph.bench.pcap.Reassembler.ports`)."""
    if d.proto != flow.proto:
        return False
    sport, dport = ports or (d.sport, d.dport)
    src, dst = _end(d.src, sport, d.proto), _end(d.dst, dport, d.proto)
    return (src, dst) in ((flow.a, flow.b), (flow.b, flow.a))


def streams(source: Capture | Iterable[tuple[Packet, Decoded]] | Iterable[Packet],
            flow: Flow | None = None) -> list[Stream]:
    """The TCP and UDP conversations in a capture (those among its kept packets) or in some packets,
    oldest first. With a ``flow``, only that one's: more than one if its ports were used again."""
    out: list[Stream] = []
    live: dict[tuple[str, str, str], Stream] = {}
    pieces = Reassembler()
    items = source.packets if isinstance(source, Capture) else source
    for order, item in enumerate(items, 1):
        p, d = item if isinstance(item, tuple) else (item, decode(item))
        if d.piece is not None:
            whole = pieces.add(p, d)
            if whole is None:
                continue
            d = decode(whole)
        if d.proto not in ("tcp", "udp") or not d.sport and not d.dport:
            continue
        if flow is not None and not in_flow(d, flow):
            continue
        src, dst = _end(d.src, d.sport, d.proto), _end(d.dst, d.dport, d.proto)
        s = live.get((d.proto, src, dst))
        if s is not None and d.proto == "tcp" and "S" in d.flags and "A" not in d.flags:
            side = "a" if s.a == src else "b"
            if s._sides[side].syn != d.seq:
                s = None                             # the same ports, used again
        if s is None:
            s = Stream(d.proto, src, dst)
            if d.proto == "tcp" and "S" in d.flags and "A" in d.flags:       # we saw the answer first
                s.a, s.b = dst, src
            live[d.proto, src, dst] = live[d.proto, dst, src] = s
            out.append(s)
        if "S" in d.flags:
            s.opened = True
        s._add("a" if src == s.a else "b", d, order, p.t)
    return out


# ------------------------------------------------------------------------ HTTP
@dataclass
class HttpMessage:
    """A request or an answer: its first line, its headers, and its ``body`` with any chunking and
    compression undone. ``complete`` is False if some wasn't captured, and ``note`` says what's odd."""
    line: str
    headers: list[tuple[str, str]]
    body: bytes = b""
    t: float = 0.0
    complete: bool = True
    note: str = ""

    def header(self, name: str) -> str:
        """A header's value (the first, if it's there twice), or ``""``."""
        return next((v for k, v in self.headers if k.lower() == name.lower()), "")


@dataclass
class Exchange:
    """An HTTP request and its answer; either can be None if it wasn't captured."""
    client: str
    server: str
    request: HttpMessage | None = None
    response: HttpMessage | None = None

    @property
    def t(self) -> float:
        m = self.request or self.response
        return m.t if m else 0.0

    @property
    def method(self) -> str:
        return self.request.line.split(" ")[0] if self.request else ""

    @property
    def path(self) -> str:
        return self.request.line.split(" ")[1] if self.request else ""

    @property
    def host(self) -> str:
        return self.request.header("host") if self.request else ""

    @property
    def url(self) -> str:
        """The address asked for (the server's, if the request has no host in it)."""
        if not self.request:
            return ""
        return self.path if "://" in self.path else f"http://{self.host or self.server}{self.path}"

    @property
    def status(self) -> int:
        return int(self.response.line.split(" ")[1]) if self.response else 0

    @property
    def type(self) -> str:
        """The answer's content type, without its parameters."""
        return self.response.header("content-type").split(";")[0].strip().lower() if self.response else ""

    @property
    def filename(self) -> str:
        """A safe name for the answer's body, from what the server called it or the address."""
        m = re.search(r'filename="?([^";]+)', self.response.header("content-disposition")) if self.response else None
        name = m.group(1) if m else unquote(self.path.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1])
        name = safe_name(name if m or self.path.split("?")[0].strip("/") else "index")
        return name if "." in name else name + _ENDINGS.get(self.type, "")

    def to_dict(self) -> dict[str, Any]:
        r = self.response
        return {"t": round(self.t, 6), "client": self.client, "server": self.server, "method": self.method,
                "url": self.url, "status": self.status or None, "type": self.type, "bytes": len(r.body) if r else 0,
                "complete": r.complete if r else False, "note": r.note if r else ""}


_ENDINGS = {"text/html": ".html", "text/plain": ".txt", "text/css": ".css", "text/csv": ".csv", "text/xml": ".xml",
            "text/javascript": ".js", "application/javascript": ".js", "application/json": ".json",
            "application/xml": ".xml", "application/pdf": ".pdf", "application/zip": ".zip", "image/png": ".png",
            "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp", "image/svg+xml": ".svg",
            "application/octet-stream": ".bin"}
_REQUEST = re.compile(rb"[A-Z]{3,16} [^\s]+ HTTP/1\.[01]\r?\n")
_ANSWER = re.compile(rb"HTTP/1\.[01] [1-5]\d\d[ \r\n]")
_HEAD_END = re.compile(rb"\r?\n\r?\n")


class _Reader:
    """One side of a conversation, read from the front, knowing which bytes weren't captured."""

    def __init__(self, stream: Stream, side: str):
        self.at = 0
        self.closed = stream._sides[side].finished
        self.starts: list[int] = []
        self.times: list[float] = []
        self.holes: list[tuple[int, int]] = []
        parts, n = [], 0
        for c in stream.chunks:
            if c.side != side:
                continue
            self.starts.append(n)
            self.times.append(c.t)
            if c.missing:
                self.holes.append((n, n + c.missing))
            parts.append(c.data or bytes(c.missing))
            n += c.missing or len(c.data)
        self.data = b"".join(parts)

    def whole(self, start: int, end: int) -> bool:
        return not any(a < end and b > start for a, b in self.holes)

    def time(self, at: int) -> float:
        """When the byte at a place came."""
        return self.times[bisect_right(self.starts, at) - 1]

    def begin(self, pattern: re.Pattern[bytes]) -> bool:
        """Go to the first packet that starts like this."""
        for n in self.starts:
            if pattern.match(self.data, n):
                self.at = n
                return True
        return False

    def head(self, pattern: re.Pattern[bytes]) -> HttpMessage | None:
        while self.data[self.at:self.at + 2] == b"\r\n":
            self.at += 2
        if not pattern.match(self.data, self.at):
            return None
        end = _HEAD_END.search(self.data, self.at, self.at + _MAX_HEAD)
        if end is None or not self.whole(self.at, end.end()):
            return None
        lines = self.data[self.at:end.start()].decode("latin-1").replace("\r\n", "\n").split("\n")
        lines = [printable(ln.encode("utf-8")) for ln in lines]        # safe to print from here on
        headers = [(k.strip(), v.strip()) for k, colon, v in (ln.partition(":") for ln in lines[1:]) if colon]
        t = self.time(self.at)
        self.at = end.end()
        return HttpMessage(lines[0].strip(), headers, t=t)

    def body(self, m: HttpMessage, to_the_end: bool) -> bool:
        """Read a message's body into it; False if what follows can't be found after it."""
        start, length = self.at, m.header("content-length")
        if "chunked" in m.header("transfer-encoding").lower():
            go_on = self._chunked(m)
        elif length.isascii() and length.isdigit() and len(length) < 16:
            self.at = min(len(self.data), start + int(length))
            m.body = self.data[start:self.at]
            m.complete = go_on = len(m.body) == int(length)
        elif to_the_end:
            m.body, self.at = self.data[start:], len(self.data)
            m.complete, go_on = self.closed, False
        else:
            return True
        m.complete = m.complete and self.whole(start, self.at)
        _unpack(m)
        if not m.complete:
            m.note = "; ".join(x for x in ("some of it wasn't captured", m.note) if x)
        return go_on

    def _chunked(self, m: HttpMessage) -> bool:
        parts = []
        m.complete = False
        while True:
            end = self.data.find(b"\n", self.at, self.at + 1024)
            size = self.data[self.at:end].split(b";")[0].strip() if end >= 0 else b""
            if not re.fullmatch(rb"[0-9a-fA-F]{1,12}", size) or not self.whole(self.at, end):
                break
            n = int(size, 16)
            self.at = end + 1
            if n == 0:                               # perhaps some more headers, then an empty line
                while True:
                    end = self.data.find(b"\n", self.at, self.at + _MAX_HEAD)
                    if end < 0:
                        break
                    line, self.at = self.data[self.at:end].strip(), end + 1
                    if not line:
                        break
                m.complete = True
                break
            parts.append(self.data[self.at:self.at + n])
            self.at += n
            if self.at > len(self.data):
                self.at = len(self.data)
                break
            self.at += 2 if self.data[self.at:self.at + 1] == b"\r" else 1
        m.body = b"".join(parts)
        return m.complete


def _unpack(m: HttpMessage) -> None:
    """Undo a body's compression, as far as it goes."""
    for name in reversed([x.strip().lower() for x in m.header("content-encoding").split(",") if x.strip()]):
        if name == "identity":
            continue
        if name not in ("gzip", "x-gzip", "deflate"):
            m.note = f"still compressed ({printable(name.encode())[:20]})"
            return
        body = m.body
        out, went_wrong = _inflate(body, 47)                       # gzip or zlib, whichever it is
        if not out and name == "deflate":
            out, went_wrong = _inflate(body, -15)
        if out or not body:
            m.body = out
        if went_wrong and body:
            m.note = went_wrong
            return


def _inflate(data: bytes, bits: int) -> tuple[bytes, str]:
    z, out, size = zlib.decompressobj(bits), [], 0
    for i in range(0, len(data), 65536):
        block = data[i:i + 65536]
        while block and not z.eof:
            try:
                got = z.decompress(block, 1 << 20)
            except zlib.error:
                return b"".join(out), "its compression is damaged" if out else "couldn't be uncompressed"
            out.append(got)
            size += len(got)
            if size > MAX_BODY:
                return b"".join(out)[:MAX_BODY], f"only its first {MAX_BODY // 1048576} MB"
            block = z.unconsumed_tail
    return b"".join(out), "" if z.eof else "its compression stops early"


def _http(s: Stream) -> list[Exchange]:
    if s.proto != "tcp":
        return []
    for client, server in (("a", "b"), ("b", "a")):
        asks, answers = _Reader(s, client), _Reader(s, server)
        if asks.data.startswith(PREFACE) and asks.whole(0, len(PREFACE)):
            return _http2(asks, answers, getattr(s, client), getattr(s, server))
        asked, answered = asks.begin(_REQUEST), answers.begin(_ANSWER)
        if asked or answered:
            break
    else:
        return []
    ends = {"a": s.a, "b": s.b}
    out: list[Exchange] = []
    while asked:
        m = asks.head(_REQUEST)
        if m is None:
            break
        out.append(Exchange(ends[client], ends[server], m))
        if m.line.startswith("CONNECT ") or not asks.body(m, False):
            break
    waiting = deque(out)
    while answered:
        m = answers.head(_ANSWER)
        if m is None:
            break
        status = int(m.line.split(" ")[1])
        if 100 <= status < 200 and status != 101:                  # "go on": the real answer follows
            continue
        # a request is only answered after it's asked: an earlier answer is to one that wasn't captured
        if waiting and waiting[0].t <= m.t:
            x = waiting.popleft()
        else:
            x = Exchange(ends[client], ends[server])
            out.append(x)
        x.response = m
        if status == 101 or x.method == "CONNECT" and status < 300:
            break                                                  # no longer HTTP
        if x.method != "HEAD" and status not in (204, 304) and not answers.body(m, True):
            break
    return out


def _http2(asks: _Reader, answers: _Reader, client: str, server: str) -> list[Exchange]:
    asked = Http2Side(asks.data, len(PREFACE), asks.whole).streams
    answered = Http2Side(answers.data, 0, answers.whole).streams

    def message(side: _Reader, x: Http2Stream, line: Callable[[dict[str, str]], str]) -> HttpMessage:
        first = {k: printable(v.encode("utf-8")) for k, v in x.headers if k.startswith(":")}
        headers = [tuple(printable(t.encode("utf-8")) for t in h) for h in x.headers if not h[0].startswith(":")]
        if ":authority" in first:
            headers.insert(0, ("host", first[":authority"]))
        m = HttpMessage(line(first), headers, b"".join(data for _at, data in x.parts), side.time(x.at),
                        x.ended and all(side.whole(at, at + len(data)) for at, data in x.parts))
        _unpack(m)
        if not m.complete:
            m.note = "; ".join(t for t in ("some of it wasn't captured", m.note) if t)
        return m

    def request(f: dict[str, str]) -> str:
        return f"{f.get(':method') or '?'} {f.get(':path') or '/'} HTTP/2".replace("\n", " ")

    def answer(f: dict[str, str]) -> str:
        status = f.get(":status", "")
        return f"HTTP/2 {status if re.fullmatch('[1-5][0-9][0-9]', status) else '0'}"
    out = []
    for n in sorted(asked.keys() | answered.keys()):
        out.append(Exchange(client, server, message(asks, asked[n], request) if n in asked else None,
                            message(answers, answered[n], answer) if n in answered else None))
    return out


def exchanges(source: Capture | Iterable[Stream]) -> list[Exchange]:
    """The HTTP requests and answers in a capture's conversations, in the order they were asked."""
    return sorted((x for s in (streams(source) if isinstance(source, Capture) else source) for x in _http(s)),
                  key=lambda x: x.t)


# ----------------------------------------------------------------------- files
def safe_name(name: str) -> str:
    """A name from the network made safe to save: no folders, no hidden files, no odd characters, not
    too long, and nothing Windows keeps for itself."""
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r"[^A-Za-z0-9._ -]+", "_", name).lstrip(". ").rstrip(". ")
    if len(name) > 80:
        stem, dot, end = name.rpartition(".")
        name = stem[:80 - len(end) - 1] + dot + end if dot and len(end) <= 10 else name[:80]
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", name.split(".")[0].strip()):
        name = "_" + name
    return name or "file"


def save_files(found: Iterable[Exchange], folder: str | Path) -> list[tuple[Path, Exchange]]:
    """Save each answer's body in a folder (made if it isn't there), under :attr:`Exchange.filename`. Files
    already there are never replaced: a taken name gets a number.

    :raises StorageError: the folder or a file can't be written
    """
    folder = Path(folder)
    out = []
    tried: dict[str, int] = {}
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for x in found:
            if x.response is None or not x.response.body:
                continue
            name = x.filename
            stem, dot, end = name.rpartition(".") if "." in name else (name, "", "")
            n = tried.get(name.lower(), 0)
            while True:
                n += 1
                path = folder / (name if n == 1 else f"{stem}-{n}{dot}{end}")
                try:
                    with path.open("xb") as f:
                        f.write(x.response.body)
                    break
                except FileExistsError:
                    continue
            tried[name.lower()] = n
            out.append((path, x))
    except OSError as e:
        raise StorageError(f"couldn't save files in {folder}: {e.strerror or e}", cause=e, path=str(folder)) from e
    return out
