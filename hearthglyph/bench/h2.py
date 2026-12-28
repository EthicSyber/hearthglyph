"""HTTP/2 read off the wire where it isn't encrypted, as programs on one computer or inside a data centre
often talk to each other (gRPC among them). On the web it's inside TLS, and private.

:func:`~hearthglyph.bench.streams.exchanges` uses this by itself; :class:`HeaderReader` reads HPACK (RFC 7541),
HTTP/2's packed headers, on its own::

    HeaderReader().read(bytes.fromhex("828684410f7777772e6578616d706c652e636f6d"))
    # [(":method", "GET"), (":scheme", "http"), (":path", "/"), (":authority", "www.example.com")]
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from ..errors import HearthValueError

__all__ = ["HeaderReader", "Http2Stream", "Http2Side", "PREFACE"]

#: What a client says first
PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
#: The most the headers of one message may unpack to
MAX_HEADERS = 256 * 1024
_MAX_TABLE = 1024 * 1024
#: How many bits each byte's code has (and the end mark's): the codes follow from these
_LENGTHS = bytes.fromhex(
    "0d171c1c1c1c1c1c1c181e1c1c1e1c1c1c1c1c1c1c1c1e1c1c1c1c1c1c1c1c1c060a0a0c0d06080b0a0a080b080606060505"
    "050606060606060607080f060c0a0d06070707070707070707070707070707070707070707070807080d130d0e060f050605"
    "06050606060507070606060506070605050607070707070f0b0e0d1c14161414161616171617171717171817181816171817"
    "1717171516171617171816151416161717151716161815161717151516151716171714161616171616171a1a141316171619"
    "1a1a1a1b1b1a181913151a1b1b1a1b1815151a1a1c1b1b1b14181415161515171616191918181a171a1b1a1a1b1b1b1b1b1c"
    "1b1b1b1b1b1a1e")
#: The headers every connection knows from the start
_STATIC = [("", "")] + [(name, value.replace("+", " ")) for name, _eq, value in (x.partition("=") for x in """
:authority :method=GET :method=POST :path=/ :path=/index.html :scheme=http :scheme=https :status=200
:status=204 :status=206 :status=304 :status=400 :status=404 :status=500 accept-charset
accept-encoding=gzip,+deflate accept-language accept-ranges accept access-control-allow-origin age allow
authorization cache-control content-disposition content-encoding content-language content-length
content-location content-range content-type cookie date etag expect expires from host if-match
if-modified-since if-none-match if-range if-unmodified-since last-modified link location max-forwards
proxy-authenticate proxy-authorization range referer refresh retry-after server set-cookie
strict-transport-security transfer-encoding user-agent vary via www-authenticate""".split())]


def _codes() -> dict[tuple[int, int], int]:
    out = {}
    code = size = 0
    for n, symbol in sorted((n, s) for s, n in enumerate(_LENGTHS)):
        code <<= n - size
        size = n
        out[n, code] = symbol
        code += 1
    return out


_CODES = _codes()


def _huffman(data: bytes) -> bytes:
    out = bytearray()
    code = size = 0
    for byte in data:
        for bit in range(7, -1, -1):
            code, size = code << 1 | byte >> bit & 1, size + 1
            symbol = _CODES.get((size, code)) if size >= 5 else None
            if symbol is not None:
                if symbol == 256:
                    raise HearthValueError("a packed header has its end mark in the middle")
                out.append(symbol)
                code = size = 0
            elif size > 30:
                raise HearthValueError("a packed header has a code that means nothing")
    if size > 7 or code != (1 << size) - 1:
        raise HearthValueError("a packed header is badly padded")
    return bytes(out)


class HeaderReader:
    """Reads one side's header blocks, in order: each can refer to headers sent before."""

    def __init__(self) -> None:
        self.recent: deque[tuple[str, str]] = deque()              # newest first
        self.limit = 4096
        self._size = 0

    def read(self, block: bytes) -> list[tuple[str, str]]:
        """The headers in a whole block.

        :raises HearthValueError: it's damaged (and so is every one after it)
        """
        out: list[tuple[str, str]] = []
        at = total = 0
        try:
            while at < len(block):
                b = block[at]
                if b & 0x80:                         # one that's been sent before
                    index, at = self._number(block, at, 7)
                    if not index:
                        raise IndexError
                    header = self._known(index)
                elif b & 0xE0 == 0x20:               # room for fewer, or more
                    self.limit, at = self._number(block, at, 5)
                    if self.limit > _MAX_TABLE:
                        raise HearthValueError("the packed headers ask for too much room")
                    self._trim()
                    continue
                else:
                    keep = bool(b & 0x40)
                    index, at = self._number(block, at, 6 if keep else 4)
                    if index:
                        name = self._known(index)[0]
                    else:
                        name, at = self._text(block, at)
                    value, at = self._text(block, at)
                    header = (name, value)
                    if keep:
                        self.recent.appendleft(header)
                        self._size += len(name) + len(value) + 32
                        self._trim()
                total += len(header[0]) + len(header[1]) + 32
                if total > MAX_HEADERS:
                    raise HearthValueError("the headers unpack to too much")
                out.append(header)
        except IndexError:
            raise HearthValueError("the packed headers are damaged") from None
        return out

    def _known(self, index: int) -> tuple[str, str]:
        return _STATIC[index] if index < len(_STATIC) else self.recent[index - len(_STATIC)]

    def _trim(self) -> None:
        while self.recent and self._size > self.limit:
            name, value = self.recent.pop()
            self._size -= len(name) + len(value) + 32

    @staticmethod
    def _number(data: bytes, at: int, bits: int) -> tuple[int, int]:
        most = (1 << bits) - 1
        n = data[at] & most
        at += 1
        if n < most:
            return n, at
        for shift in range(0, 35, 7):
            b = data[at]
            at += 1
            n += (b & 0x7F) << shift
            if not b & 0x80:
                return n, at
        raise IndexError

    def _text(self, data: bytes, at: int) -> tuple[str, int]:
        packed = data[at] & 0x80
        size, at = self._number(data, at, 7)
        if at + size > len(data):
            raise IndexError
        raw = data[at:at + size]
        return (_huffman(raw) if packed else raw).decode("latin-1"), at + size


@dataclass
class Http2Stream:
    """One side of one exchange: its headers (``:method`` and the like first), and its body in parts, each
    with where it was in the conversation."""
    at: int
    headers: list[tuple[str, str]]
    parts: list[tuple[int, bytes]] = field(default_factory=list)
    ended: bool = False


class Http2Side:
    """Everything one side of an HTTP/2 connection sent: :attr:`streams`, by number. It reads as far as it
    can: ``whole(start, end)`` says whether those bytes were captured, and headers can't be read past a hole."""

    def __init__(self, data: bytes, at: int, whole=lambda start, end: True):
        self.streams: dict[int, Http2Stream] = {}
        self._reader = HeaderReader()
        block, owner, flags = b"", 0, 0              # headers that go on in the next frame
        while at + 9 <= len(data) and whole(at, at + 9):
            size, kind, more = int.from_bytes(data[at:at + 3], "big"), data[at + 3], data[at + 4]
            number = int.from_bytes(data[at + 5:at + 9], "big") & 0x7FFFFFFF
            start, at = at + 9, at + 9 + size
            body = data[start:at]
            if owner and (kind != 9 or number != owner):
                break                                # nothing may come between: it isn't HTTP/2 after all
            if kind in (0, 1, 5):
                pad = 0
                if more & 0x08:
                    pad, body, start = body[0] if body else 0, body[1:], start + 1
                if kind == 1 and more & 0x20:        # a priority
                    body = body[5:]
                if kind == 5:                        # a promise: the headers of a request not made
                    body = body[4:]
                body = body[:len(body) - pad] if pad <= len(body) else b""
            if kind == 0:
                s = self.streams.get(number)
                if s is not None:
                    s.parts.append((start, body))
                    s.ended = s.ended or bool(more & 1) and at <= len(data)
            elif kind in (1, 5, 9):
                if at > len(data) or not whole(start, at) or len(block) + len(body) > MAX_HEADERS:
                    break
                if kind != 9:
                    owner, flags, block = number, more if kind == 1 else -1, b""
                elif not owner:
                    break
                block += body
                if more & 0x04:
                    try:
                        headers = self._reader.read(block)
                    except HearthValueError:
                        break
                    if flags >= 0:
                        self._headers(owner, start, headers, bool(flags & 1))
                    owner = 0

    def _headers(self, number: int, at: int, headers: list[tuple[str, str]], ended: bool) -> None:
        s = self.streams.get(number)
        if s is None or any(k == ":status" and v[:1] == "1" for k, v in s.headers):        # "go on" came first
            s = self.streams[number] = Http2Stream(at, headers)
        else:
            s.headers += headers                     # after the body
        s.ended = s.ended or ended
