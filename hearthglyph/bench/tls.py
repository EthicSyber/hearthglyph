"""What the start of a TLS conversation says in the open: the site asked for, the versions, and what's
offered, which is enough to tell one program from another (a fingerprint). What's said after is private.

::

    hello = client_hello(records(payload))
    hello.server_name, hello.version, hello.alpn      # "example.com", "1.3", ["h2", "http/1.1"]
    hello.ja4(), hello.ja3()                          # the same program gives the same ones

The fingerprints are JA3 and JA3S (by John Althouse, Jeff Atkinson and Josh Atkins at Salesforce) and
JA4 for TLS clients (by John Althouse at FoxIO): open methods, written here from their descriptions.
A fingerprint is a hint, not proof: different programs can share one, and a program can copy another's.
"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field

__all__ = ["ClientHello", "ServerHello", "client_hello", "server_hello", "records", "VERSIONS", "CIPHERS", "cipher_name"]

VERSIONS = {0x0304: "1.3", 0x0303: "1.2", 0x0302: "1.1", 0x0301: "1.0", 0x0300: "SSL 3.0"}
_JA4_VERSIONS = {0x0304: "13", 0x0303: "12", 0x0302: "11", 0x0301: "10", 0x0300: "s3"}
#: The ciphers a server is likely to choose, by number
CIPHERS = {0x1301: "AES-128-GCM", 0x1302: "AES-256-GCM", 0x1303: "ChaCha20-Poly1305",
           0xC02B: "ECDHE-ECDSA AES-128-GCM", 0xC02C: "ECDHE-ECDSA AES-256-GCM", 0xC02F: "ECDHE-RSA AES-128-GCM",
           0xC030: "ECDHE-RSA AES-256-GCM", 0xCCA8: "ECDHE-RSA ChaCha20-Poly1305",
           0xCCA9: "ECDHE-ECDSA ChaCha20-Poly1305", 0xC009: "ECDHE-ECDSA AES-128-CBC", 0xC00A: "ECDHE-ECDSA AES-256-CBC",
           0xC013: "ECDHE-RSA AES-128-CBC", 0xC014: "ECDHE-RSA AES-256-CBC", 0xC027: "ECDHE-RSA AES-128-CBC-SHA256",
           0xC028: "ECDHE-RSA AES-256-CBC-SHA384", 0x009C: "RSA AES-128-GCM", 0x009D: "RSA AES-256-GCM",
           0x009E: "DHE-RSA AES-128-GCM", 0x009F: "DHE-RSA AES-256-GCM", 0x002F: "RSA AES-128-CBC",
           0x0035: "RSA AES-256-CBC", 0x003C: "RSA AES-128-CBC-SHA256", 0x003D: "RSA AES-256-CBC-SHA256",
           0x000A: "RSA 3DES", 0x0005: "RSA RC4-SHA", 0x0004: "RSA RC4-MD5"}
_SNI, _GROUPS, _POINTS, _SIGNATURES, _ALPN, _SUPPORTED = 0, 10, 11, 13, 16, 43
#: The random a server sends when it's really asking for another hello (RFC 8446, 4.1.3)
_RETRY = hashlib.sha256(b"HelloRetryRequest").digest()
_MOST = 128 * 1024


def cipher_name(number: int) -> str:
    """A cipher's name, or its number in hex."""
    return CIPHERS.get(number, f"0x{number:04x}")


def _grease(v: int) -> bool:
    """A made-up value, sent to keep servers tolerant of new ones (RFC 8701): different each time."""
    return v & 0x0F0F == 0x0A0A and v >> 8 == v & 0xFF


def _md5(text: str) -> str:
    return hashlib.md5(text.encode("ascii"), usedforsecurity=False).hexdigest()


def _short(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:12] if text else "0" * 12


@dataclass
class ClientHello:
    """What a client offers: numbers as they were sent, in their order."""
    legacy: int = 0                  # the version field, 1.2 even from newer clients
    server_name: str = ""
    ciphers: list[int] = field(default_factory=list)
    extensions: list[int] = field(default_factory=list)
    groups: list[int] = field(default_factory=list)
    points: list[int] = field(default_factory=list)
    signatures: list[int] = field(default_factory=list)
    versions: list[int] = field(default_factory=list)
    alpn: list[str] = field(default_factory=list)
    _alpn: bytes = b""

    @property
    def newest(self) -> int:
        return max([v for v in self.versions if not _grease(v)], default=self.legacy)

    @property
    def version(self) -> str:
        """The newest version it offers, like ``1.3``."""
        return VERSIONS.get(self.newest, f"0x{self.newest:04x}")

    def ja3(self) -> str:
        """The JA3 fingerprint."""
        parts = [[v for v in x if not _grease(v)] for x in (self.ciphers, self.extensions, self.groups, self.points)]
        return _md5(",".join([str(self.legacy)] + ["-".join(map(str, p)) for p in parts]))

    def ja4(self, quic: bool = False) -> str:
        """The JA4 fingerprint (``quic`` if it came in QUIC). The order of the extensions doesn't change it,
        so browsers that shuffle them keep the same one."""
        ciphers = sorted(f"{v:04x}" for v in self.ciphers if not _grease(v))
        extensions = [v for v in self.extensions if not _grease(v)]
        a, z = self._alpn[:1], self._alpn[-1:]
        if not a:
            ends = "00"
        elif a.isalnum() and z.isalnum():
            ends = (a + z).decode("ascii")
        else:
            ends = self._alpn.hex()[0] + self._alpn.hex()[-1]
        front = (f"{'q' if quic else 't'}{_JA4_VERSIONS.get(self.newest, '00')}{'d' if _SNI in extensions else 'i'}"
                 f"{min(99, len(ciphers)):02}{min(99, len(extensions)):02}{ends}")
        kept = ",".join(sorted(f"{v:04x}" for v in extensions if v not in (_SNI, _ALPN)))
        signed = ",".join(f"{v:04x}" for v in self.signatures if not _grease(v))
        return f"{front}_{_short(','.join(ciphers))}_{_short(f'{kept}_{signed}' if signed and kept else kept)}"


@dataclass
class ServerHello:
    """What the server chose. ``retry`` if it was asking for another hello instead."""
    legacy: int = 0
    chosen: int = 0
    cipher: int = 0
    extensions: list[int] = field(default_factory=list)
    retry: bool = False

    @property
    def version(self) -> str:
        return VERSIONS.get(self.chosen, f"0x{self.chosen:04x}")

    def ja3s(self) -> str:
        """The JA3S fingerprint: how this server answers that client."""
        return _md5(f"{self.legacy},{self.cipher}," + "-".join(map(str, self.extensions)))


class _Cut(Exception):
    """It ends before it should."""


class _Bytes:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, n: int) -> bytes:
        if self.at + n > len(self.data):
            raise _Cut
        self.at += n
        return self.data[self.at - n:self.at]

    def number(self, n: int) -> int:
        return int.from_bytes(self.take(n), "big")

    def block(self, n: int) -> "_Bytes":
        """What follows an ``n``-byte length."""
        return _Bytes(self.take(self.number(n)))

    def numbers(self, n: int) -> list[int]:
        return [self.number(n) for _ in range((len(self.data) - self.at) // n)]

    def __bool__(self) -> bool:
        return self.at < len(self.data)


def records(data: bytes) -> bytes | None:
    """The first handshake message in some TLS records, whole; None if there isn't all of one yet, and
    ``b""`` if it isn't TLS (or is too long to be a hello)."""
    out = b""
    at = 0
    while True:
        head = data[at:at + 5]
        if head[:1] not in (b"", b"\x16") or head[1:2] not in (b"", b"\x03"):
            return b""
        if len(head) < 5:
            return None
        size = struct.unpack("!H", head[3:5])[0]
        out += data[at + 5:at + 5 + size]
        if len(out) >= 4:
            need = 4 + int.from_bytes(out[1:4], "big")
            if need > _MOST:
                return b""
            if len(out) >= need:
                return out[:need]
        if not size:
            return b""
        at += 5 + size


def client_hello(message: bytes) -> ClientHello | None:
    """Read a whole ClientHello handshake message; None if it isn't one."""
    try:
        r = _Bytes(message)
        if r.number(1) != 1:
            return None
        r = r.block(3)
        h = ClientHello(r.number(2))
        r.take(32)
        r.block(1)                                   # a session id
        h.ciphers = r.block(2).numbers(2)
        r.block(1)                                   # compression
        if not r:
            return h
        extensions = r.block(2)
        while extensions:
            kind, x = extensions.number(2), extensions.block(2)
            h.extensions.append(kind)
            if kind == _SNI and x:
                names = x.block(2)
                if names.number(1) == 0:
                    h.server_name = names.block(2).data.decode("ascii", "replace")
            elif kind == _GROUPS:
                h.groups = x.block(2).numbers(2)
            elif kind == _POINTS:
                h.points = x.block(1).numbers(1)
            elif kind == _SIGNATURES:
                h.signatures = x.block(2).numbers(2)
            elif kind == _SUPPORTED:
                h.versions = x.block(1).numbers(2)
            elif kind == _ALPN:
                names = x.block(2)
                while names:
                    name = names.block(1).data
                    h._alpn = h._alpn or name
                    h.alpn.append(name.decode("ascii", "replace"))
        return h
    except _Cut:
        return None


def server_hello(message: bytes) -> ServerHello | None:
    """Read a whole ServerHello handshake message; None if it isn't one."""
    try:
        r = _Bytes(message)
        if r.number(1) != 2:
            return None
        r = r.block(3)
        h = ServerHello(r.number(2))
        h.chosen = h.legacy
        h.retry = r.take(32) == _RETRY
        r.block(1)
        h.cipher = r.number(2)
        r.take(1)
        if r:
            extensions = r.block(2)
            while extensions:
                kind, x = extensions.number(2), extensions.block(2)
                h.extensions.append(kind)
                if kind == _SUPPORTED:
                    h.chosen = x.number(2)
        return h
    except _Cut:
        return None
