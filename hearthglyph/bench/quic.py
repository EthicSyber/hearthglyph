"""The start of a QUIC conversation: which site it's for. QUIC hides its first packets with a key anyone
can work out from the packet itself (RFC 9001, section 5.2), so that boxes in the way can't meddle by
accident; :class:`Opening` works it out and reads the TLS hello inside. Everything after is private.

::

    opening = Opening()
    for payload in datagrams:                        # what the client sent, over UDP
        if opening.add(payload):
            print(client_hello(opening.message).server_name)

AES here is plain Python: about two thousandths of a second for a packet. It's for reading these packets, not
for keeping secrets.
"""
from __future__ import annotations

import hashlib
import hmac
import struct
from dataclasses import dataclass
from functools import lru_cache

__all__ = ["Opening", "LongHeader", "long_headers", "initial_keys", "open_initial", "VERSIONS"]

#: The versions it can read
VERSIONS = {1: "v1", 0x6B3343CF: "v2"}
_SALTS = {1: bytes.fromhex("38762cf7f55934b34d179ae6a4c80cadccbb7f0a"),
          0x6B3343CF: bytes.fromhex("0dede3def700a6db819381be6e269dcbf9bd2ed9")}
_KINDS = {1: ("initial", "0-rtt", "handshake", "retry"), 0x6B3343CF: ("retry", "initial", "0-rtt", "handshake")}
_MOST = 64 * 1024


# ------------------------------------------------------------------------ AES
def _tables() -> tuple[bytes, list[int]]:
    """The substitution box, and each byte's share of a mixed column."""
    p = q = 1
    box = bytearray(256)
    box[0] = 0x63
    while True:
        p = p ^ (p << 1 & 0xFF) ^ (0x1B if p & 0x80 else 0)          # times 3
        q ^= q << 1 & 0xFF                                            # divided by 3
        q ^= q << 2 & 0xFF
        q ^= q << 4 & 0xFF
        if q & 0x80:
            q ^= 0x09
        box[p] = q ^ (q << 1 | q >> 7) & 0xFF ^ (q << 2 | q >> 6) & 0xFF ^ (q << 3 | q >> 5) & 0xFF \
            ^ (q << 4 | q >> 4) & 0xFF ^ 0x63
        if p == 1:
            break
    mix = []
    for s in box:
        twice = s << 1 & 0xFF ^ (0x1B if s & 0x80 else 0)
        mix.append(twice << 24 | s << 16 | s << 8 | twice ^ s)
    return bytes(box), mix


_BOX, _T0 = _tables()
_T1, _T2, _T3 = ([(v >> n | v << 32 - n) & 0xFFFFFFFF for v in _T0] for n in (8, 16, 24))


@lru_cache(maxsize=64)
def _schedule(key: bytes) -> list[int]:
    w = list(struct.unpack("!4I", key))
    turn = 1
    for i in range(4, 44):
        t = w[-1]
        if i % 4 == 0:
            t = (_BOX[t >> 16 & 255] << 24 | _BOX[t >> 8 & 255] << 16 | _BOX[t & 255] << 8 | _BOX[t >> 24]) ^ turn << 24
            turn = turn << 1 ^ (0x11B if turn & 0x80 else 0)
        w.append(w[-4] ^ t)
    return w


def _aes(key: bytes, block: bytes) -> bytes:
    """Encrypt one block with AES-128."""
    k = _schedule(key)
    a, b, c, d = (x ^ y for x, y in zip(struct.unpack("!4I", block), k))
    for i in range(4, 40, 4):
        a, b, c, d = (_T0[a >> 24] ^ _T1[b >> 16 & 255] ^ _T2[c >> 8 & 255] ^ _T3[d & 255] ^ k[i],
                      _T0[b >> 24] ^ _T1[c >> 16 & 255] ^ _T2[d >> 8 & 255] ^ _T3[a & 255] ^ k[i + 1],
                      _T0[c >> 24] ^ _T1[d >> 16 & 255] ^ _T2[a >> 8 & 255] ^ _T3[b & 255] ^ k[i + 2],
                      _T0[d >> 24] ^ _T1[a >> 16 & 255] ^ _T2[b >> 8 & 255] ^ _T3[c & 255] ^ k[i + 3])
    s = _BOX
    return struct.pack("!4I", *(
        (s[p >> 24] << 24 | s[q >> 16 & 255] << 16 | s[r >> 8 & 255] << 8 | s[t & 255]) ^ k[40 + i]
        for i, (p, q, r, t) in enumerate(((a, b, c, d), (b, c, d, a), (c, d, a, b), (d, a, b, c)))))


def _tag(key: bytes, nonce: bytes, extra: bytes, sealed: bytes) -> bytes:
    """What AES-GCM signs a message with."""
    h = int.from_bytes(_aes(key, bytes(16)), "big")
    shifted = []                                     # h, moved along by each bit
    for _ in range(128):
        shifted.append(h)
        h = h >> 1 ^ (0xE1 << 120 if h & 1 else 0)
    y = 0
    text = extra + bytes(-len(extra) % 16) + sealed + bytes(-len(sealed) % 16) + struct.pack("!QQ", len(extra) * 8, len(sealed) * 8)
    for i in range(0, len(text), 16):
        x, y = y ^ int.from_bytes(text[i:i + 16], "big"), 0
        while x:
            top = x.bit_length()
            y ^= shifted[128 - top]
            x ^= 1 << top - 1
    return bytes(p ^ q for p, q in zip(y.to_bytes(16, "big"), _aes(key, nonce + b"\0\0\0\1")))


def _stream(key: bytes, nonce: bytes, data: bytes) -> bytes:
    """AES-GCM's encryption, which is also its decryption."""
    pad = b"".join(_aes(key, nonce + struct.pack("!I", 2 + i)) for i in range((len(data) + 15) // 16))
    return (int.from_bytes(data, "big") ^ int.from_bytes(pad[:len(data)], "big")).to_bytes(len(data), "big")


# ----------------------------------------------------------------------- keys
def _expand(secret: bytes, label: str, size: int) -> bytes:
    name = b"tls13 " + label.encode("ascii")
    info = struct.pack("!HB", size, len(name)) + name + b"\0"
    return hmac.new(secret, info + b"\1", hashlib.sha256).digest()[:size]


@lru_cache(maxsize=256)
def initial_keys(version: int, dcid: bytes, side: str = "client") -> tuple[bytes, bytes, bytes]:
    """The key, nonce and header key of a side's first packets, from the connection id the client chose."""
    first = hmac.new(_SALTS[version], dcid, hashlib.sha256).digest()
    secret = _expand(first, f"{side} in", 32)
    name = "quic " if version == 1 else "quicv2 "
    return _expand(secret, name + "key", 16), _expand(secret, name + "iv", 12), _expand(secret, name + "hp", 16)


# -------------------------------------------------------------------- packets
@dataclass(frozen=True)
class LongHeader:
    """One of the packets in a datagram at the start of a conversation. ``number_at`` is where its
    packet number starts and ``end`` where it ends."""
    kind: str                        # initial, 0-rtt, handshake, retry, or "version" for a choice of versions
    version: int
    dcid: bytes
    scid: bytes
    start: int = 0
    number_at: int = 0
    end: int = 0


def _varint(data: bytes, at: int) -> tuple[int, int]:
    size = 1 << (data[at] >> 6)
    if at + size > len(data):
        raise IndexError
    return int.from_bytes(data[at:at + size], "big") & (1 << size * 8 - 2) - 1, at + size


def long_headers(datagram: bytes) -> list[LongHeader]:
    """The packets with long headers in a datagram; none if it isn't QUIC, or is past the start."""
    out: list[LongHeader] = []
    at = 0
    try:
        while at + 7 <= len(datagram) and datagram[at] & 0x80:
            start = at
            version = int.from_bytes(datagram[at + 1:at + 5], "big")
            if version and version not in VERSIONS:
                break
            ids = []
            at += 5
            for _ in "ds":
                size = datagram[at]
                if size > 20 or at + 1 + size > len(datagram):
                    return out
                ids.append(datagram[at + 1:at + 1 + size])
                at += 1 + size
            if not version:
                if (len(datagram) - at) % 4 == 0 and not out:
                    out.append(LongHeader("version", 0, *ids, start, at, len(datagram)))
                break
            if not datagram[start] & 0x40:
                break
            kind = _KINDS[version][datagram[start] >> 4 & 3]
            if kind == "retry":
                out.append(LongHeader(kind, version, *ids, start, at, len(datagram)))
                break
            if kind == "initial":
                size, at = _varint(datagram, at)     # a token
                at += size
            size, at = _varint(datagram, at)
            if at + size > len(datagram):
                break
            out.append(LongHeader(kind, version, *ids, start, at, at + size))
            at += size
    except IndexError:
        pass
    return out


def open_initial(datagram: bytes, h: LongHeader, dcid: bytes, side: str = "client") -> bytes | None:
    """The frames in a first packet, or None if ``dcid`` isn't the connection id its key came from."""
    if h.kind != "initial" or h.end - h.number_at < 20:
        return None
    key, iv, hp = initial_keys(h.version, dcid, side)
    mask = _aes(hp, datagram[h.number_at + 4:h.number_at + 20])
    first = datagram[h.start] ^ mask[0] & 0x0F
    size = (first & 3) + 1
    number = bytes(a ^ b for a, b in zip(datagram[h.number_at:h.number_at + size], mask[1:]))
    head = bytes([first]) + datagram[h.start + 1:h.number_at] + number
    sealed, tag = datagram[h.number_at + size:h.end - 16], datagram[h.end - 16:h.end]
    nonce = (int.from_bytes(iv, "big") ^ int.from_bytes(number, "big")).to_bytes(12, "big")
    if not hmac.compare_digest(_tag(key, nonce, head, sealed), tag):
        return None
    return _stream(key, nonce, sealed)


def _crypto(frames: bytes) -> list[tuple[int, bytes]]:
    """The pieces of the TLS conversation in a first packet's frames, by where they go."""
    out = []
    at = 0
    try:
        while at < len(frames):
            kind = frames[at]
            at += 1
            if kind in (0, 1):                       # padding, ping
                continue
            if kind in (2, 3):                       # what's been received
                _largest, at = _varint(frames, at)
                _delay, at = _varint(frames, at)
                ranges, at = _varint(frames, at)
                for _ in range(1 + 2 * ranges + (3 if kind == 3 else 0)):
                    _n, at = _varint(frames, at)
            elif kind == 6:
                offset, at = _varint(frames, at)
                size, at = _varint(frames, at)
                if at + size > len(frames):
                    break
                out.append((offset, frames[at:at + size]))
                at += size
            else:
                break
    except IndexError:
        pass
    return out


class Opening:
    """The client's first packets, read until its TLS hello is whole. :meth:`add` each datagram it sends."""

    def __init__(self) -> None:
        self.version = 0
        self.tried = 0                               # packets it tried to open
        self.message = b""                           # the hello, once it's whole
        self._dcid: bytes | None = None
        self._parts: dict[int, bytes] = {}

    def add(self, datagram: bytes) -> bool:
        """Read a datagram; True once :attr:`message` is there."""
        for h in long_headers(datagram):
            if h.kind != "initial" or self.message:
                continue
            for dcid in dict.fromkeys((self._dcid, h.dcid)):       # it changes, if the server asks for a retry
                if dcid is None:
                    continue
                self.tried += 1
                frames = open_initial(datagram, h, dcid)
                if frames is not None:
                    self._dcid, self.version = dcid, h.version
                    self._keep(_crypto(frames))
                    break
        return bool(self.message)

    def _keep(self, parts: list[tuple[int, bytes]]) -> None:
        for offset, data in parts:
            if offset + len(data) <= _MOST and len(data) > len(self._parts.get(offset, b"")):
                self._parts[offset] = data
        out = bytearray()
        for offset in sorted(self._parts):
            if offset > len(out):
                break
            out += self._parts[offset][len(out) - offset:]
        if len(out) >= 4 and len(out) >= 4 + int.from_bytes(out[1:4], "big"):
            self.message = bytes(out[:4 + int.from_bytes(out[1:4], "big")])
