"""What's really running on an open port: the service, its maker and its version, from what it says itself.

::

    found = identify("192.168.1.20", 22)
    print(found.service, found.text)                  # ssh   OpenSSH 9.6p1 (Ubuntu-3ubuntu13.5)
    for p in found.products:
        print(p.name, p.version, p.system, p.cpe)     # cpe: the name lists of weaknesses use, like openbsd:openssh

Each port is listened to first, since many services greet whoever connects. One that says nothing is asked for
a web page, over TLS if that's what it speaks, and a few well-known ones get a question of their own (a version, or
what a login would look like). Nothing is logged in to, no password is sent, and nothing is changed. Printers' raw
ports and factory equipment are left alone (:data:`LEFT_ALONE`), because some print or act on whatever arrives.

What's recognised is data, in ``services.json`` beside this file; :func:`load_book` reads one of your own on top.
``asks`` are questions: ``name``, the ``ports`` they're for, and what to ``send`` (or ``hex``). ``patterns`` are tried on
what came back: ``from`` says on what (``greeting``: what it said first; ``head``, ``server``, ``powered``, ``title`` and
``page``: parts of a web answer; ``windows``: a Windows greeting; or an ask's name), ``match`` is a regular expression,
and ``service``, ``name``, ``cpe``, ``version`` and ``system`` say what it is, with ``$1`` for the first group. The first
that matches names the service, and every other product found is kept too.

What a service says of itself can be wrong, or hidden, and a version alone doesn't say which fixes it has.
"""
from __future__ import annotations

import html
import json
import re
import socket
import ssl
import struct
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthValueError, StorageError
from .decoders import _clean

__all__ = ["Service", "Product", "Certificate", "identify", "Book", "load_book", "ServiceError", "windows_greeting", "LEFT_ALONE"]

#: Ports nothing is ever sent to: raw printing (what arrives is printed), and factory and building equipment.
LEFT_ALONE = frozenset([102, 502, 515, 1911, 2404, 4840, 4911, 9600, 18245, 20000, 44818, 47808, *range(9100, 9108)])
_TLS = frozenset([443, 465, 636, 853, 990, 992, 993, 995, 5001, 5986, 6443, 8443, 8883, 9443])
_WEB = frozenset([80, 631, 2375, 3000, 5000, 5985, 7000, 8000, 8008, 8080, 8081, 8123, 8888, 9000, 9090, 9200, 32400])
_MOST = 65536                                         # bytes kept of any answer
_BOOK = Path(__file__).with_name("services.json")


class ServiceError(HearthValueError):
    """A file of patterns that can't be used."""


# ------------------------------------------------------------------- what was found
@dataclass
class Product:
    """A program: its ``name``, its ``version`` and what it said of the ``system`` it's on (often a Linux maker's own
    package version, as in ``Ubuntu-3ubuntu13.5``). ``cpe`` is ``maker:product`` as lists of weaknesses write it."""
    name: str
    version: str = ""
    system: str = ""
    cpe: str = ""

    @property
    def text(self) -> str:
        """Written out: ``OpenSSH 9.6p1 (Ubuntu-3ubuntu13.5)``."""
        return " ".join(x for x in (self.name, self.version, f"({self.system})" if self.system else "") if x)

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "version": self.version, "system": self.system, "cpe": self.cpe}


@dataclass
class Certificate:
    """The certificate a TLS service showed, unchecked: who it's for, who signed it, its other ``names``, the days it has
    left (negative once expired), and the ``tls`` version agreed."""
    subject: str = ""
    issuer: str = ""
    names: list[str] = field(default_factory=list)
    days_left: int | None = None
    tls: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"subject": self.subject, "issuer": self.issuer, "names": list(self.names), "days_left": self.days_left,
                "tls": self.tls}


@dataclass
class Service:
    """What an open port turned out to be. ``service`` is what it speaks (``ssh``, ``http``; empty if that's not known),
    ``products`` the programs it named, ``title`` its web page's, ``said`` the start of what it said, ``host`` the
    computer's name if it gave it, ``runs`` its system, and ``note`` anything worth knowing."""
    service: str = ""
    products: list[Product] = field(default_factory=list)
    title: str = ""
    said: str = ""
    host: str = ""
    runs: str = ""
    certificate: Certificate | None = None
    note: str = ""

    @property
    def text(self) -> str:
        """In a few words: the first product, or else the page's title, or what it said."""
        if self.products:
            return self.products[0].text
        return self.runs or self.title or (self.said if self.service else "")

    def to_dict(self) -> dict[str, Any]:
        return {"service": self.service, "products": [p.to_dict() for p in self.products], "title": self.title,
                "said": self.said, "host": self.host, "runs": self.runs, "note": self.note,
                "certificate": None if self.certificate is None else self.certificate.to_dict()}


def _short(text: str, most: int = 100) -> str:
    return " ".join(_clean(text).split())[:most]


# ------------------------------------------------------------------------ the patterns
@dataclass(frozen=True)
class _Pattern:
    source: str
    match: "re.Pattern[str]"
    service: str
    name: str = ""
    cpe: str = ""
    version: str = ""
    system: str = ""


_PARTS = ("greeting", "head", "server", "powered", "title", "page", "windows")
_KEYS = {"from", "match", "service", "name", "cpe", "version", "system"}


class Book:
    """Questions to ask and patterns to recognise services by. :func:`load_book` makes one."""

    def __init__(self) -> None:
        self.asks: dict[int, tuple[str, bytes]] = {}
        self.patterns: list[_Pattern] = []

    @property
    def products(self) -> list[tuple[str, str]]:
        """The programs it can name, each with its ``maker:product``."""
        return sorted({(p.name, p.cpe) for p in self.patterns if p.name and p.cpe})

    def add(self, data: Any, where: str = "the patterns") -> "Book":
        """Take in patterns and questions, ahead of those already here.

        :raises ServiceError: something in them is wrong
        """
        def wrong(what: str) -> ServiceError:
            return ServiceError(f"{where}: {what}")
        if not isinstance(data, dict) or not all(isinstance(data.get(k, []), list) for k in ("asks", "patterns")):
            raise wrong('it should look like {"asks": [...], "patterns": [...]}')
        asks: dict[int, tuple[str, bytes]] = {}
        names = set(_PARTS) | {name for name, _ in self.asks.values()}
        for i, ask in enumerate(data.get("asks", []), 1):
            if not isinstance(ask, dict) or not isinstance(ask.get("name"), str) or not isinstance(ask.get("ports"), list):
                raise wrong(f"ask {i} needs a name, ports, and send or hex")
            try:
                send = bytes.fromhex(ask["hex"]) if "hex" in ask else str(ask["send"]).encode("latin-1")
            except (KeyError, ValueError, TypeError):
                raise wrong(f"ask {i} ({ask['name']}) needs something to send: text, or hex digits") from None
            if not 0 < len(send) <= 1024:
                raise wrong(f"ask {i} ({ask['name']}) sends {len(send)} bytes: 1 to 1024")
            for port in ask["ports"]:
                if type(port) is not int or not 0 < port < 65536:
                    raise wrong(f"ask {i} ({ask['name']}): {port!r} isn't a port")
                if port in LEFT_ALONE:
                    raise wrong(f"ask {i} ({ask['name']}): nothing is sent to port {port}, which may act on whatever arrives")
                asks[port] = (ask["name"], send)
            names.add(ask["name"])
        patterns = []
        for i, p in enumerate(data.get("patterns", []), 1):
            if not isinstance(p, dict) or not all(isinstance(v, str) for v in p.values()) or not {"from", "match", "service"} <= set(p):
                raise wrong(f"pattern {i} needs from, match and service, all text")
            if set(p) - _KEYS:
                raise wrong(f"pattern {i} has {sorted(set(p) - _KEYS)[0]!r}, which isn't one of {', '.join(sorted(_KEYS))}")
            if p["from"] not in names:
                raise wrong(f"pattern {i} is from {p['from']!r}: that's no part of an answer, nor an ask's name")
            try:
                match = re.compile(p["match"], re.S)
            except re.error as e:
                raise wrong(f"pattern {i}: {e}") from None
            for key in ("version", "system"):
                for n in re.findall(r"\$(\d)", p.get(key, "")):
                    if int(n) > match.groups:
                        raise wrong(f"pattern {i}: {key} wants group {n}, and there are {match.groups}")
            patterns.append(_Pattern(p["from"], match, p["service"], *(p.get(k, "") for k in ("name", "cpe", "version", "system"))))
        self.asks.update(asks)
        self.patterns = patterns + self.patterns
        return self

    def read(self, parts: dict[str, str], into: Service) -> Service:
        """Recognise what can be in the parts of an answer, and add it to ``into``."""
        for p in self.patterns:
            m = p.match.search(parts[p.source]) if parts.get(p.source) else None
            if m is None:
                continue
            into.service = into.service or p.service
            if not p.name or any(q.name == p.name for q in into.products):
                continue

            def fill(text: str, m: "re.Match[str]" = m) -> str:
                return _short(re.sub(r"\$(\d)", lambda d: m.group(int(d.group(1))) or "", text), 60)
            into.products.append(Product(p.name, fill(p.version), fill(p.system), p.cpe))
        return into


def load_book(*paths: "str | Path") -> Book:
    """The patterns that come with hearthglyph, and any files of your own, which are tried first.

    :raises StorageError: a file can't be read
    :raises ServiceError: something in one is wrong
    """
    book = Book()
    for path in (_BOOK, *map(Path, paths)):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except json.JSONDecodeError as e:
            raise ServiceError(f"{path.name} isn't valid JSON: {e.msg} (line {e.lineno})") from None
        book.add(data, path.name)
    return book


_known: Book | None = None


def _book() -> Book:
    global _known
    if _known is None:
        _known = load_book()
    return _known


# ----------------------------------------------------------------------- talking
def _tls_context() -> ssl.SSLContext:
    """One that agrees to anything, since the point is to see what's there."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        try:
            ctx.minimum_version = ssl.TLSVersion.MINIMUM_SUPPORTED
            ctx.set_ciphers("ALL:@SECLEVEL=0")
        except (ssl.SSLError, ValueError):                           # not every build allows the old ones
            pass
    return ctx


class _Talk:
    """One port, and the connections made to it."""

    def __init__(self, address: str, port: int, timeout: float, turn: Callable[[], None]):
        self.address, self.port, self.timeout, self.turn = address, port, timeout, turn

    def open(self) -> socket.socket:
        self.turn()
        return socket.create_connection((self.address, self.port), timeout=self.timeout)

    def hear(self, s: socket.socket, wait: float, most: int = _MOST) -> bytes:
        """What arrives: up to ``wait`` seconds for the first of it, then until it pauses."""
        out = bytearray()
        end = time.monotonic() + wait
        last = time.monotonic() + wait + self.timeout                # however slowly it drips
        while len(out) < most and time.monotonic() < min(end, last):
            s.settimeout(max(0.01, min(end, last) - time.monotonic()))
            try:
                data = s.recv(16384)
            except (OSError, ValueError):                            # timed out, reset, or TLS gone wrong
                break
            if not data:
                break
            out += data
            end = time.monotonic() + 0.3
        return bytes(out[:most])

    def exactly(self, s: socket.socket, n: int) -> bytes:
        out = b""
        end = time.monotonic() + self.timeout
        while len(out) < n and time.monotonic() < end:
            data = s.recv(n - len(out))
            if not data:
                break
            out += data
        return out

    def page(self, s: socket.socket) -> bytes:
        """Ask for the front page."""
        s.sendall(f"GET / HTTP/1.1\r\nHost: {self.address}\r\nUser-Agent: hearthglyph\r\nAccept: */*\r\n"
                  "Connection: close\r\n\r\n".encode("ascii"))
        return self.hear(s, self.timeout)

    def wrap(self, s: socket.socket) -> tuple[ssl.SSLSocket, Certificate]:
        """Speak TLS on a connection, and read the certificate."""
        from .netcheck import CertInfo, _decode_der, _fill
        t = _tls_context().wrap_socket(s)
        info = _fill(CertInfo(trusted=False), _decode_der(t.getpeercert(binary_form=True) or b""))
        return t, Certificate(_short(info.subject), _short(info.issuer), [_short(n) for n in info.names[:20]], info.days_left,
                              t.version() or "")


def _web(data: bytes) -> dict[str, str] | None:
    """The parts of a web answer, or None if it isn't one."""
    if not data.startswith(b"HTTP/1."):
        return None
    head, _, body = data.partition(b"\r\n\r\n")
    text, page = head.decode("latin-1"), body.decode("utf-8", "replace")

    def header(name: str) -> str:
        return ", ".join(re.findall(rf"(?im)^{name}:[ \t]*([^\r\n]*)", text))
    m = re.search(r"<title[^>]*>([^<]*)", page, re.I)
    return {"head": text.replace("\r\n", "\n"), "server": header("Server"), "powered": header("X-Powered-By"),
            "title": _short(html.unescape(m.group(1))) if m else "", "page": page}


# --------------------------------------------------------------------- Windows' greeting
def _smb2(command: int, number: int, body: bytes) -> bytes:
    head = struct.pack("<4sHHIHHIIQIIQ16s", b"\xfeSMB", 64, 0, 0, command, 1, 0, 0, number, 0, 0, 0, b"")
    return struct.pack("!I", 64 + len(body)) + head + body


_HELLO = struct.pack("<8sIIHHIHHIBBHI", b"NTLMSSP\0", 1, 0xA2088207, 0, 0, 40, 0, 0, 40, 10, 0, 0, 0x0F000000)
_WRAPPED = bytes.fromhex("604806062b0601050502a03e303ca00e300c060a2b06010401823702020aa22a0428") + _HELLO


def windows_greeting(data: bytes) -> tuple[str, str] | None:
    """The computer's name and its Windows version, from the answer to the first step of a Windows sign-in (NTLM's
    challenge, which holds both before anybody has said who they are). None if it isn't there."""
    at = data.find(b"NTLMSSP\0\x02\0\0\0")
    if at < 0 or len(data) < at + 56:
        return None
    m = data[at:]
    size, start = struct.unpack_from("<H", m, 40)[0], struct.unpack_from("<I", m, 44)[0]
    info, name = m[start:start + size], ""
    while len(info) >= 4:
        kind, n = struct.unpack_from("<HH", info)
        if kind == 0:
            break
        if kind == 1:
            name = _short(info[4:4 + n].decode("utf-16-le", "replace"), 40)
        info = info[4 + n:]
    major, minor, build = struct.unpack_from("<BBH", m, 48)
    return name, f"Windows {major}.{minor}, build {build}" if build else ""


def _smb(talk: _Talk) -> Service | None:
    """Ask a file server which dialect it speaks, and for the first step of a sign-in (which goes no further)."""
    def ask(message: bytes) -> bytes:
        s.sendall(message)
        size = struct.unpack("!I", talk.exactly(s, 4).rjust(4, b"\0"))[0] & 0xFFFFFF
        return talk.exactly(s, min(size, _MOST))
    with talk.open() as s:
        dialects = (0x0202, 0x0210, 0x0300, 0x0302)
        got = ask(_smb2(0, 0, struct.pack("<HHHHI16sQ4H", 36, 4, 1, 0, 0, b"hearthglyph scan", 0, *dialects)))
        if got[:4] not in (b"\xfeSMB", b"\xffSMB"):
            return None
        out = Service("smb", said="speaks SMB")
        if got[:4] == b"\xfeSMB" and len(got) >= 70:
            dialect = struct.unpack_from("<H", got, 68)[0]
            out.said = f"speaks SMB {dialect >> 8}.{dialect >> 4 & 15}" + (f".{dialect & 15}" if dialect & 15 else "")
            setup = struct.pack("<HBBIIHHQ", 25, 0, 1, 0, 0, 88, len(_WRAPPED), 0) + _WRAPPED
            greeting = windows_greeting(ask(_smb2(1, 1, setup)))
            if greeting:
                out.host, out.runs = greeting
        return out


def _rdp(talk: _Talk) -> Service | None:
    """Ask for Remote Desktop over TLS: its certificate is in the computer's name."""
    with talk.open() as s:
        s.sendall(bytes.fromhex("030000130ee000000000000100080003000000"))
        got = talk.exactly(s, 19)
        if len(got) < 11 or got[:2] != b"\x03\0" or got[5] != 0xD0:
            return None
        out = Service("rdp", said="Remote Desktop")
        if len(got) == 19 and got[11] == 2:
            t, out.certificate = talk.wrap(s)
            t.close()
            if out.certificate.subject and out.certificate.subject == out.certificate.issuer:
                out.host = out.certificate.subject.split(".")[0]
        return out


# ------------------------------------------------------------------------ one port
def _silence() -> None:
    pass


def identify(address: str, port: int, timeout: float = 2.0, turn: Callable[[], None] = _silence,
             book: Book | None = None) -> Service:
    """Find out what's on an open TCP port of a device that's yours. Always gives a :class:`Service`, an empty one if
    nothing was learnt.

    :param timeout: how long to wait for each answer, in seconds
    :param turn: called before each connection, so that a scan can keep its pace
    :param book: what to recognise it by (:func:`load_book`)
    """
    if port in LEFT_ALONE:
        return Service(note="left alone: what's usually here acts on whatever it's sent")
    book = book or _book()
    talk = _Talk(address, port, timeout, turn)
    special = {445: _smb, 3389: _rdp}.get(port)
    try:
        if special is not None:
            found = special(talk)
            if found is not None:
                return found
    except (OSError, ValueError, struct.error):
        pass
    order = [_over_tls, _plainly] if port in _TLS else [_plainly, _over_tls]
    best = Service()
    for way in order:
        try:
            got = way(talk, book)
        except (OSError, ValueError):                                # refused, reset, or not TLS at all
            continue
        if got.service:
            return got
        if got.said or got.certificate:
            best = got
    return best


def _understood(book: Book, data: bytes, part: str, out: Service) -> Service:
    """What an answer says: a web page, or a greeting or a reply to an ask (``part``)."""
    web = _web(data)
    if web is not None:
        out.title = web["title"]
        out.said = _short(web["head"].split("\n", 1)[0])
        book.read(web, out)
        out.service = out.service or "http"
        return out
    book.read({part: data.decode("latin-1")}, out)
    if re.match(rb"\s*[ -~]{3}", data):                               # words, not a protocol's bytes
        out.said = _short(data.strip().splitlines()[0].decode("utf-8", "replace"))
    return out


def _plainly(talk: _Talk, book: Book) -> Service:
    ask = book.asks.get(talk.port)
    with talk.open() as s:
        part = "greeting"
        data = b"" if ask or talk.port in _WEB else talk.hear(s, min(talk.timeout, 1.5))
        if not data and ask:
            part = ask[0]
            s.sendall(ask[1])
            data = talk.hear(s, talk.timeout)
        if not data:
            data = talk.page(s)
        out = _understood(book, data, part, Service())
    if data[:1] == b"\x15" or (out.service == "http" and re.search(r"HTTP/1\.\d 400 .*", out.said)
                               and re.search(rb"(?i)\bhttps\b|\bTLS\b", data)):
        return Service(said=out.said)                                # it wants TLS
    return out


def _over_tls(talk: _Talk, book: Book) -> Service:
    with talk.open() as raw:
        s, certificate = talk.wrap(raw)
        with s:
            out = Service(certificate=certificate)
            data = b"" if talk.port in _TLS and talk.port not in (465, 990, 993, 995) or talk.port in _WEB else talk.hear(s, 1.0)
            out = _understood(book, data or talk.page(s), "greeting", out)
    if out.service == "http":
        out.service = "https"
    elif not out.service:
        out.service = "tls"
    return out
