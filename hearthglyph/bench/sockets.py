"""Talking to network services by hand, like netcat: connect over TCP, UDP or TLS and see every
byte both ways, or listen on a port and see what arrives. No dependencies.

::

    c = Connection("mail.example.com", 25)
    c.open()
    c.send(parse_input("EHLO me\\r\\n"))
    time.sleep(1)
    print(c.transcript.text())          # ← 220 mail.example.com ESMTP ...  → EHLO me ...
    c.close()

    print(talk("example.com", 22).text())   # say nothing, see the banner (SSH-2.0-...)

    with Listener(8080) as ear:             # this computer only, unless host="0.0.0.0"
        ...                                 # ear.transcript fills as peers connect and talk

What you type can hold escapes (``\\r\\n``, ``\\t``, ``\\x00``, ``\\e``) or be hex (``48 65 6c``).
"""
from __future__ import annotations

import codecs
import json
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthOSError, HearthValueError

__all__ = ["SocketError", "Chunk", "Transcript", "Connection", "Listener", "talk", "parse_input", "hexdump",
           "printable", "ENDINGS", "PROTOCOLS"]

#: Line endings that can go on the end of what you send.
ENDINGS = {"none": b"", "LF": b"\n", "CRLF": b"\r\n"}
PROTOCOLS = ("tcp", "udp", "tls")
MAX_KEEP = 8 * 1024 * 1024                    # bytes kept in a transcript before the oldest go


class SocketError(HearthOSError):
    """A connection that couldn't be made, or a port that couldn't be listened on."""


# ------------------------------------------------------------------ input
def parse_input(text: str, as_hex: bool = False, ending: str = "none") -> bytes:
    """What you typed as bytes: escapes understood (``\\r``, ``\\n``, ``\\t``, ``\\0``, ``\\e``,
    ``\\xHH``, ``\\\\``), or, with ``as_hex``, hex digits (spaces, ``0x`` and ``:`` ignored);
    then the ``ending`` (``none``, ``LF`` or ``CRLF``).

    :raises HearthValueError: the hex isn't hex
    """
    if as_hex:
        digits = re.sub(r"0x|[\s:,]", "", text, flags=re.I)
        if len(digits) % 2 or not re.fullmatch(r"[0-9a-fA-F]*", digits):
            raise HearthValueError("that isn't hex: pairs of 0-9 and a-f, like 48 65 6c 6c 6f")
        data = bytes.fromhex(digits)
    else:
        data = _unescape(text)
    return data + ENDINGS.get(ending, b"")


def _unescape(text: str) -> bytes:
    out = bytearray()
    i = 0
    simple = {"r": b"\r", "n": b"\n", "t": b"\t", "0": b"\x00", "e": b"\x1b", "a": b"\x07", "b": b"\x08",
              "\\": b"\\", "f": b"\x0c", "v": b"\x0b"}
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt in simple:
                out += simple[nxt]
                i += 2
                continue
            if nxt == "x" and re.fullmatch(r"[0-9a-fA-F]{2}", text[i + 2:i + 4]):
                out.append(int(text[i + 2:i + 4], 16))
                i += 4
                continue
        out += ch.encode("utf-8")
        i += 1
    return bytes(out)


# ----------------------------------------------------------------- output
def printable(data: bytes) -> str:
    """Bytes as text you can read: UTF-8 where it decodes, line breaks kept, other control bytes
    written as escapes (``\\r``, ``\\x1b``), so nothing in them can steer the terminal."""
    text = codecs.decode(data, "utf-8", "backslashreplace")
    out = []
    for ch in text:
        o = ord(ch)
        if ch == "\n" or ch == "\t":
            out.append(ch)
        elif ch == "\r":
            out.append("\\r")
        elif o < 32 or 127 <= o < 160:
            out.append(f"\\x{o:02x}")
        else:
            out.append(ch)
    return "".join(out)


def hexdump(data: bytes, width: int = 16, start: int = 0) -> list[str]:
    """Bytes as hexdump lines: offset, hex, and the printable characters."""
    lines = []
    for i in range(0, len(data), width):
        row = data[i:i + width]
        hexes = " ".join(f"{b:02x}" for b in row)
        chars = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        lines.append(f"{start + i:08x}  {hexes:<{width * 3 - 1}}  {chars}")
    return lines


@dataclass
class Chunk:
    """Something that happened: ``way`` is ``in`` (received), ``out`` (sent) or ``note`` (a
    connection opened or closed, an error); ``t`` is seconds since the start."""
    t: float
    way: str
    data: bytes = b""
    peer: str = ""
    note: str = ""


class Transcript:
    """Everything sent and received, in order (safe to add to from any thread)."""

    def __init__(self) -> None:
        self.chunks: list[Chunk] = []
        self.start = time.monotonic()
        self.bytes_in = 0
        self.bytes_out = 0
        self._kept = 0
        self._lock = threading.Lock()
        self.version = 0                          # goes up with each change (screens redraw on it)

    def add(self, way: str, data: bytes = b"", peer: str = "", note: str = "") -> Chunk:
        c = Chunk(time.monotonic() - self.start, way, data, peer, note)
        with self._lock:
            self.chunks.append(c)
            if way == "in":
                self.bytes_in += len(data)
            elif way == "out":
                self.bytes_out += len(data)
            self._kept += len(data)
            while self._kept > MAX_KEEP and len(self.chunks) > 1:
                self._kept -= len(self.chunks.pop(0).data)
            self.version += 1
        return c

    def snapshot(self) -> list[Chunk]:
        with self._lock:
            return list(self.chunks)

    def received(self, peer: str | None = None) -> bytes:
        """Everything received (from one peer, if given)."""
        return b"".join(c.data for c in self.snapshot() if c.way == "in" and (peer is None or c.peer == peer))

    def lines(self, mode: str = "text", times: bool = False) -> list[tuple[str, str]]:
        """``(way, line)`` pairs: the transcript written out as text (``mode="text"``) or a hexdump."""
        out: list[tuple[str, str]] = []
        for c in self.snapshot():
            stamp = f"{c.t:7.2f}s " if times else ""
            who = f"{c.peer} " if c.peer else ""
            if c.way == "note":
                out.append(("note", f"{stamp}· {who}{c.note}"))
                continue
            arrow = "←" if c.way == "in" else "→"
            body = hexdump(c.data) if mode == "hex" else (printable(c.data).split("\n") or [""])
            if mode != "hex" and body and body[-1] == "" and len(body) > 1:
                body = body[:-1]
            for i, line in enumerate(body):
                lead = f"{stamp}{arrow} {who}" if i == 0 else " " * (len(stamp) + 2 + len(who))
                out.append((c.way, lead + line))
        return out

    def text(self, mode: str = "text", times: bool = False) -> str:
        return "".join(line + "\n" for _w, line in self.lines(mode, times))

    def to_json(self) -> str:
        return json.dumps([{"t": round(c.t, 3), "way": c.way, "peer": c.peer, "note": c.note,
                            "data": c.data.decode("latin-1"), "hex": c.data.hex()} for c in self.snapshot()], indent=1)

    def save(self, path: str | Path) -> None:
        """Save it: ``.json`` (everything, with times), ``.bin`` (the bytes received), or text."""
        p = Path(path)
        ext = p.suffix.lower()
        try:
            if ext == ".json":
                p.write_text(self.to_json(), "utf-8")
            elif ext in (".bin", ".raw"):
                p.write_bytes(self.received())
            else:
                p.write_text(self.text(times=True), "utf-8")
        except OSError as e:
            raise SocketError(f"couldn't save {p.name}: {e.strerror or e}", cause=e, path=str(p)) from e


# ---------------------------------------------------------- connecting
def _tls_info(s: ssl.SSLSocket, verified: bool) -> dict[str, Any]:
    from .netcheck import CertInfo, _decode_der, _fill
    cert = s.getpeercert() if verified else _decode_der(s.getpeercert(binary_form=True) or b"")
    info = _fill(CertInfo(trusted=verified), cert or {})
    cipher = s.cipher()
    return {"version": s.version(), "cipher": cipher[0] if cipher else "", "subject": info.subject,
            "issuer": info.issuer, "names": info.names, "days_left": info.days_left, "trusted": verified}


class Connection:
    """A connection you talk over by hand. :meth:`open` connects (and starts reading in the
    background); :meth:`send` sends; everything goes in :attr:`transcript`.

    :param proto: ``tcp``, ``udp`` or ``tls``
    :param verify: for TLS, check the certificate (off: connect anyway, and say why it isn't trusted)
    :param on_change: called (from the reading thread) whenever something arrives or happens
    """

    def __init__(self, host: str, port: int, proto: str = "tcp", timeout: float = 8.0, verify: bool = True,
                 on_change: Callable[[], None] | None = None, transcript: Transcript | None = None):
        if proto not in PROTOCOLS:
            raise HearthValueError(f"protocol {proto!r}: one of {', '.join(PROTOCOLS)}")
        if not 0 < int(port) < 65536:
            raise HearthValueError(f"port {port} isn't 1 to 65535")
        self.host, self.port, self.proto = host, int(port), proto
        self.timeout, self.verify = timeout, verify
        self.on_change = on_change
        self.transcript = transcript or Transcript()
        self.sock: socket.socket | None = None
        self.tls: dict[str, Any] | None = None
        self.open_ = False
        self._closing = False

    @property
    def label(self) -> str:
        return f"{self.host}:{self.port}" if ":" not in self.host else f"[{self.host}]:{self.port}"

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                                # noqa: BLE001 - a screen gone away
                pass

    def open(self) -> "Connection":
        """Connect, and start reading what arrives.

        :raises SocketError: it couldn't connect (refused, timed out, no such host, TLS refused)
        """
        t = self.transcript
        try:
            if self.proto == "udp":
                fam = socket.AF_INET6 if ":" in self.host else socket.AF_INET
                infos = socket.getaddrinfo(self.host, self.port, 0, socket.SOCK_DGRAM)
                fam = infos[0][0] if infos else fam
                s = socket.socket(fam, socket.SOCK_DGRAM)
                s.settimeout(self.timeout)
                s.connect((self.host, self.port))
            else:
                s = socket.create_connection((self.host, self.port), timeout=self.timeout)
                if self.proto == "tls":
                    ctx = ssl.create_default_context()
                    if not self.verify:
                        ctx.check_hostname = False
                        ctx.verify_mode = ssl.CERT_NONE
                    try:
                        s = ctx.wrap_socket(s, server_hostname=self.host)
                    except ssl.SSLCertVerificationError as e:
                        s.close()
                        from .netcheck import _explain
                        raise SocketError(f"TLS: {_explain(e)}", hint="--insecure connects anyway") from None
                    except ssl.SSLError as e:
                        s.close()
                        raise SocketError(f"TLS failed: {e.reason or e}") from None
                    self.tls = _tls_info(s, self.verify)
        except socket.gaierror:
            raise SocketError(f"there's no such host as {self.host}") from None
        except ConnectionRefusedError:
            raise SocketError(f"{self.label} refused the connection: nothing is listening there") from None
        except (socket.timeout, TimeoutError):
            raise SocketError(f"{self.label} didn't answer within {self.timeout:g}s",
                              hint="a firewall may be dropping it") from None
        except OSError as e:
            raise SocketError(f"couldn't connect to {self.label}: {e.strerror or e}", cause=e) from e
        s.settimeout(None)
        self.sock, self.open_ = s, True
        where = s.getpeername()
        note = f"connected to {self.label}" + (f" ({where[0]})" if where[0] != self.host else "")
        if self.proto == "udp":
            note = f"ready to send to {self.label} over UDP (nothing is connected: UDP has no connections)"
        if self.tls:
            tls = self.tls
            note += f", {tls['version']} {tls['cipher']}"
            if not tls["trusted"]:
                note += " (certificate NOT checked)"
        t.add("note", note=note)
        threading.Thread(target=self._read, daemon=True, name=f"socket {self.label}").start()
        self._changed()
        return self

    def _read(self) -> None:
        s = self.sock
        while s is not None and not self._closing:
            try:
                data = s.recv(65536)
            except (socket.timeout, TimeoutError):
                continue
            except (OSError, ValueError) as e:
                if not self._closing:
                    self.transcript.add("note", note=f"the connection broke: {getattr(e, 'strerror', None) or e}")
                    self.open_ = False
                    self._changed()
                return
            if self._closing:
                return
            if not data and self.proto != "udp":
                self.transcript.add("note", note="the other side closed the connection")
                self.open_ = False
                self._changed()
                return
            self.transcript.add("in", data)
            self._changed()

    def send(self, data: bytes) -> None:
        """Send bytes.

        :raises SocketError: it isn't connected, or the send failed
        """
        if self.sock is None or not self.open_:
            raise SocketError("not connected")
        try:
            self.sock.sendall(data)
        except OSError as e:
            raise SocketError(f"couldn't send: {e.strerror or e}", cause=e) from e
        self.transcript.add("out", data)
        self._changed()

    def close(self) -> None:
        """Hang up."""
        self._closing = True
        if self.sock is not None:
            if self.open_:
                self.transcript.add("note", note="closed")
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.sock.close()
        self.sock, self.open_ = None, False
        self._changed()

    def __enter__(self) -> "Connection":
        return self.open()

    def __exit__(self, *exc: Any) -> None:
        self.close()


def talk(host: str, port: int, say: list[bytes] | None = None, proto: str = "tcp", wait: float = 2.0,
         verify: bool = True, timeout: float = 8.0) -> Transcript:
    """Connect, say each of ``say`` (pausing for replies in between), and collect what comes back
    until nothing more arrives for ``wait`` seconds (or the other side hangs up). With nothing to
    say, it just listens: a service's greeting, its banner.

    :raises SocketError: it couldn't connect
    """
    c = Connection(host, port, proto, timeout, verify)
    c.open()
    try:
        def quiet() -> None:
            seen = c.transcript.version
            last = time.monotonic()
            while c.open_ and time.monotonic() - last < wait:
                time.sleep(0.05)
                if c.transcript.version != seen:
                    seen, last = c.transcript.version, time.monotonic()
        quiet()
        for data in say or []:
            if not c.open_:
                break
            c.send(data)
            quiet()
    finally:
        c.close()
    return c.transcript


# ------------------------------------------------------------- listening
class Listener:
    """Listen on a port and see what arrives. Each TCP peer that connects gets a name
    (``1 127.0.0.1:52011``); over UDP, each address that sends is a peer. :meth:`send` answers
    the peer chosen (the latest by default). It listens on this computer only unless
    ``host="0.0.0.0"`` (or ``"::"``) is asked for.

    :param echo: send back whatever arrives (handy for testing a client)
    """

    def __init__(self, port: int, proto: str = "tcp", host: str = "127.0.0.1", echo: bool = False,
                 on_change: Callable[[], None] | None = None, transcript: Transcript | None = None):
        if proto not in ("tcp", "udp"):
            raise HearthValueError("listen over tcp or udp")
        if not 0 <= int(port) < 65536:
            raise HearthValueError(f"port {port} isn't 0 to 65535")
        self.port, self.proto, self.host, self.echo = int(port), proto, host, echo
        self.on_change = on_change
        self.transcript = transcript or Transcript()
        self.sock: socket.socket | None = None
        self.peers: dict[str, Any] = {}               # name -> socket (tcp) or address (udp)
        self.current: str | None = None
        self.closed = False
        self._n = 0

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                                # noqa: BLE001
                pass

    def start(self) -> "Listener":
        """Start listening.

        :raises SocketError: the port is taken, or needs more permission
        """
        fam = socket.AF_INET6 if ":" in self.host else socket.AF_INET
        s = socket.socket(fam, socket.SOCK_STREAM if self.proto == "tcp" else socket.SOCK_DGRAM)
        if self.proto == "tcp":
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):           # Windows: REUSEADDR would let others share it
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((self.host, self.port))
            if self.proto == "tcp":
                s.listen(16)
        except PermissionError:
            s.close()
            raise SocketError(f"port {self.port} needs more permission (ports below 1024 usually do)",
                              hint="pick a port above 1024") from None
        except OSError as e:
            s.close()
            raise SocketError(f"couldn't listen on port {self.port}: {e.strerror or e}",
                              hint="something else may be using it") from None
        self.sock = s
        self.port = s.getsockname()[1]
        where = "this computer only" if self.host in ("127.0.0.1", "::1", "localhost") else "every network"
        self.transcript.add("note", note=f"listening on {self.proto.upper()} port {self.port} ({where})"
                                         + (", echoing" if self.echo else ""))
        target = self._accept if self.proto == "tcp" else self._udp
        threading.Thread(target=target, daemon=True, name=f"listen {self.port}").start()
        self._changed()
        return self

    def _name(self, addr: Any) -> str:
        self._n += 1
        host, port = addr[0], addr[1]
        return f"{self._n} {host}:{port}" if ":" not in host else f"{self._n} [{host}]:{port}"

    def _accept(self) -> None:
        while not self.closed and self.sock is not None:
            try:
                conn, addr = self.sock.accept()
            except OSError:
                return
            name = self._name(addr)
            self.peers[name] = conn
            self.current = name
            self.transcript.add("note", peer=name, note="connected")
            self._changed()
            threading.Thread(target=self._serve, args=(name, conn), daemon=True).start()

    def _serve(self, name: str, conn: socket.socket) -> None:
        while not self.closed:
            try:
                data = conn.recv(65536)
            except OSError:
                data = b""
            if not data:
                self.peers.pop(name, None)
                if not self.closed:
                    self.transcript.add("note", peer=name, note="hung up")
                    if self.current == name:
                        self.current = next(reversed(self.peers), None) if self.peers else None
                    self._changed()
                conn.close()
                return
            self.transcript.add("in", data, peer=name)
            if self.echo:
                try:
                    conn.sendall(data)
                    self.transcript.add("out", data, peer=name)
                except OSError:
                    pass
            self._changed()

    def _udp(self) -> None:
        names: dict[Any, str] = {}
        while not self.closed and self.sock is not None:
            try:
                data, addr = self.sock.recvfrom(65536)
            except ConnectionResetError:                    # Windows: an earlier reply went nowhere
                continue
            except OSError:
                return
            if addr not in names:
                names[addr] = self._name(addr)
                self.peers[names[addr]] = addr
            name = names[addr]
            self.current = name
            self.transcript.add("in", data, peer=name)
            if self.echo:
                try:
                    self.sock.sendto(data, addr)
                    self.transcript.add("out", data, peer=name)
                except OSError:
                    pass
            self._changed()

    def send(self, data: bytes, peer: str | None = None) -> None:
        """Send to a peer (the current one by default).

        :raises SocketError: nobody is connected, or the send failed
        """
        name = peer or self.current
        if name is None or name not in self.peers or self.sock is None:
            raise SocketError("nobody is connected yet")
        try:
            if self.proto == "tcp":
                self.peers[name].sendall(data)
            else:
                self.sock.sendto(data, self.peers[name])
        except OSError as e:
            raise SocketError(f"couldn't send to {name}: {e.strerror or e}", cause=e) from e
        self.transcript.add("out", data, peer=name)
        self._changed()

    def kick(self, peer: str | None = None) -> None:
        """Hang up on a peer (TCP)."""
        name = peer or self.current
        conn = self.peers.pop(name, None) if name else None
        if conn is not None and self.proto == "tcp":
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
            self.transcript.add("note", peer=name, note="hung up on")
            self.current = next(reversed(self.peers), None) if self.peers else None
            self._changed()

    def close(self) -> None:
        """Stop listening, and hang up on everyone."""
        self.closed = True
        for name, conn in list(self.peers.items()):
            if self.proto == "tcp":
                try:
                    conn.close()
                except OSError:
                    pass
        self.peers.clear()
        if self.sock is not None:
            self.sock.close()
            self.sock = None
            self.transcript.add("note", note="stopped listening")
        self._changed()

    def __enter__(self) -> "Listener":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.close()
