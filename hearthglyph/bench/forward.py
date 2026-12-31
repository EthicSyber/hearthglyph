"""Send one computer's events to the collector on another, encrypted.

The collector makes a key for each computer that may send to it (:func:`new_key`), and the key is copied to that computer once. It holds a secret only
the two of them know, and what the collector's certificate must be. So the connection, which is TLS as Python has it, can't be read or changed by
anyone on the way, nobody can pass for the collector, and nobody without a key can add anything.

Events are first written to a file of their own on the computer that sends them. They wait there while the collector can't be reached, and are numbered,
so that each arrives once, however often the line breaks.

::

    key = new_key(store_path(), "omen")                      # on the collector's computer, where Collector(receive=[("", 5515)]) runs
    Forwarder("192.168.1.10", key).run(stop)                 # on the other
"""
from __future__ import annotations

import base64
import binascii
import datetime as _dt
import hmac
import json
import os
import re
import secrets
import socket
import struct
import sys
import threading
import time as _time
import zlib
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable, Iterator

from ..errors import HearthglyphException
from ..term.store import data_dir
from .logs import COLUMNS, LEVELS, Event, LogError
from .logstore import GIGABYTE, LogStore, StoreError, _moment, _private_file, _ticks

__all__ = ["Forwarder", "new_key", "keys", "forget_key", "FORWARD_PORT"]

#: The port the collector takes other computers' events on unless you say.
FORWARD_PORT = 5515
_PREFIX = "hearth-"
_KEY_LONG = len(_PREFIX) + 68
_NAME = re.compile(r"[\w][\w.-]{0,63}")
_BIGGEST, _UNPACKED = 16 << 20, 64 << 20
_WAIT = 0.3
_PATIENCE = 20.0                                                       # seconds for an answer
_BEAT = 25.0                                                           # seconds between two signs of life
_KEEP_SENT = 86_400
_FEW, _HEAVY = 500, 2 << 20                                            # events sent together, and letters

Stop = Callable[[], bool]


# --------------------------------------------------------------- the certificate
# TLS needs a certificate, and Python can't make one. This makes the simplest there is: a P-256 key that signs for itself. Nothing here is used
# again once it's made: the encryption is all done by the TLS that comes with Python.
_P = 2 ** 256 - 2 ** 224 + 2 ** 192 + 2 ** 96 - 1
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296, 0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _plus(a: "tuple[int, int] | None", b: "tuple[int, int] | None") -> "tuple[int, int] | None":
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if (a[1] + b[1]) % _P == 0:
            return None
        slope = (3 * a[0] * a[0] - 3) * pow(2 * a[1], -1, _P) % _P
    else:
        slope = (b[1] - a[1]) * pow(b[0] - a[0], -1, _P) % _P
    x = (slope * slope - a[0] - b[0]) % _P
    return x, (slope * (a[0] - x) - a[1]) % _P


def _times(n: int) -> tuple[int, int]:
    """The curve's base point ``n`` times over."""
    out, step = None, _G
    while n:
        if n & 1:
            out = _plus(out, step)
        step = _plus(step, step)                                       # type: ignore[assignment]
        n >>= 1
    assert out is not None
    return out


def _der(tag: int, *parts: bytes) -> bytes:
    body = b"".join(parts)
    n = len(body)
    return bytes([tag]) + (bytes([n]) if n < 128 else bytes([0x80 | (n.bit_length() + 7) // 8]) + n.to_bytes((n.bit_length() + 7) // 8, "big")) + body


def _der_int(n: int) -> bytes:
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def _certificate() -> tuple[str, bytes]:
    """A new private key with its certificate, as PEM, and the certificate alone."""
    secret = secrets.randbelow(_N - 1) + 1
    x, y = _times(secret)
    point = _der(3, b"\0\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big"))
    curve = bytes.fromhex("06082a8648ce3d030107")
    ecdsa = _der(0x30, bytes.fromhex("06082a8648ce3d040302"))          # with SHA-256
    name = _der(0x30, _der(0x31, _der(0x30, bytes.fromhex("0603550403"), _der(12, b"hearthglyph"))))
    lasts = _der(0x30, _der(0x17, b"200101000000Z"), _der(0x18, b"21200101000000Z"))                      # it's known by its fingerprint, so there's no need for it to run out
    body = _der(0x30, _der(0xa0, _der_int(2)), _der_int(secrets.randbits(120) | 1 << 120), ecdsa, name, lasts, name,
                _der(0x30, _der(0x30, bytes.fromhex("06072a8648ce3d0201"), curve), point))
    digest = int.from_bytes(sha256(body).digest(), "big")
    r = s = 0
    while not r or not s:
        once = secrets.randbelow(_N - 1) + 1
        r = _times(once)[0] % _N
        s = pow(once, -1, _N) * (digest + r * secret) % _N
    whole = _der(0x30, body, ecdsa, _der(3, b"\0" + _der(0x30, _der_int(r), _der_int(s))))
    private = _der(0x30, _der_int(1), _der(4, secret.to_bytes(32, "big")), _der(0xa0, curve), _der(0xa1, point))

    def pem(what: str, data: bytes) -> str:
        text = base64.b64encode(data).decode("ascii")
        return f"-----BEGIN {what}-----\n" + "\n".join(text[i:i + 64] for i in range(0, len(text), 64)) + f"\n-----END {what}-----\n"
    return pem("EC PRIVATE KEY", private) + pem("CERTIFICATE", whole), whole


def _tls() -> Any:
    try:
        import ssl
    except ImportError:                                                # some Pythons are built without it
        raise LogError("this Python has no ssl, which sending events needs") from None
    return ssl


def _own_certificate(store: Path) -> tuple[Path, bytes]:
    """The collector's certificate, made if it isn't there: a file beside the store, that only this account can read."""
    path = store.with_name(store.name + ".pem")
    try:
        if not path.exists() or not path.stat().st_size:
            text, _ = _certificate()
            new = path.with_name(f"{path.name}.{os.getpid()}.new")
            _private_file(new)
            new.write_text(text, encoding="ascii")
            os.replace(new, path)
        text = path.read_text(encoding="ascii")
        m = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END", text, re.S)
        return path, base64.b64decode(m[1]) if m else b""
    except (OSError, ValueError) as e:
        raise LogError(f"can't use {path}: {getattr(e, 'strerror', '') or e}") from None


# ------------------------------------------------------------------------- keys
def new_key(store: "str | os.PathLike[str]", name: str) -> str:
    """Make a key that lets a computer send its events to the collector of a store. It can't be shown again: the store only keeps what tells it's right.

    :param store: the collector's store
    :param name: what to call the computer
    :raises LogError: there's a key with that name, or it can't be a name
    """
    _tls()
    if not _NAME.fullmatch(name):
        raise LogError(f"{name!r} can't be a computer's name here", hint="letters, digits, dots and dashes, up to 64")
    path = Path(store).expanduser()
    with LogStore(path) as db:
        if db.noted(f"key: {name}"):
            raise LogError(f"there's already a key called {name}", hint=f"hearthglyph logs --forget-key {name} takes it back, and then a new one can be made")
        _, certificate = _own_certificate(path)
        secret = secrets.token_bytes(18)
        db.note(f"key: {name}", {"is": sha256(secret).hexdigest(), "made": _dt.datetime.now().astimezone().isoformat(timespec="seconds")})
    return _PREFIX + base64.urlsafe_b64encode(sha256(certificate).digest() + secret + b"\0").decode("ascii")


def _plain_key(text: str) -> str:
    """A key as it was made, without what a terminal can put in when it's pasted: ends of lines, control characters, or the whole of it twice."""
    got = "".join(c for c in re.sub(r"\x1b\[20[01]~", "", text) if "!" <= c <= "~" and c not in "\"'")
    half = got[:len(got) // 2]
    return half if half.startswith(_PREFIX) and half * 2 == got else got


def _read_key(text: str) -> tuple[bytes, bytes]:
    """The certificate's fingerprint, and the secret."""
    got = _plain_key(text)
    try:
        data = base64.b64decode(got.removeprefix(_PREFIX), altchars=b"-_", validate=True) if got.startswith(_PREFIX) else b""
    except (binascii.Error, ValueError):
        data = b""
    if len(data) != 51 or data[50]:
        raise LogError(f"that isn't a key, or not all of it: it has {len(got)} of the {_KEY_LONG} letters a key has", hint="hearthglyph logs --new-key NAME makes one, on the computer with the collector")
    return data[:32], data[32:50]


def keys(store: "str | os.PathLike[str]") -> dict[str, dict[str, Any]]:
    """The computers that have a key to a store's collector: when it was ``made``, and when they ``last`` sent something."""
    if not Path(store).expanduser().exists():
        return {}
    with LogStore(store, create=False) as db:
        out = {}
        for name, value in db.notes("key: ").items():
            if value:
                out[name] = {"made": value["made"], "last": (db.noted(f"heard: {name}") or "")}
        return out


def forget_key(store: "str | os.PathLike[str]", name: str) -> None:
    """Take a key back: that computer can't send any more. What it has sent stays.

    :raises LogError: there's no key with that name
    """
    with LogStore(store, create=False) as db:
        if not db.noted(f"key: {name}"):
            raise LogError(f"there's no key called {name}")
        db.note(f"key: {name}", None)


# --------------------------------------------------------------- events on the line
def _packed_event(e: Event) -> list[Any]:
    return [_ticks(e.when) if e.when is not None else None, *(getattr(e, c) for c in COLUMNS[1:]), e.more, e.raw]


def _unpacked_event(x: Any, name: str) -> Event:
    """An event as another computer sent it. It has a key, but what's in its logs is still anybody's words, and its hearthglyph may be another version."""
    if not isinstance(x, list) or len(x) != len(COLUMNS) + 2:
        raise ValueError("not an event")
    when, *rest, more, raw = x
    out = Event()
    if when is not None:
        if type(when) is not int:
            raise ValueError("not a time")
        try:
            out.when = _moment(when)
        except OverflowError:
            raise ValueError("not a time") from None
    for column, value in zip(COLUMNS[1:], rest):
        if type(value) is not type(getattr(out, column)):
            raise ValueError(f"not a {column}")
        setattr(out, column, value)
    if not isinstance(more, dict) or not isinstance(raw, str):
        raise ValueError("not an event")
    if out.level not in LEVELS:
        out.level = ""
    out.more = {**{str(k)[:200]: v for k, v in list(more.items())[:1000]}, "via": name}
    out.raw = raw
    out.host = out.host or name
    return out


class _Line:
    """What goes over a connection: pieces of JSON, packed, each with its length before it."""

    def __init__(self, sock: Any, stop: Stop):
        self.sock, self.stop, self.rest = sock, stop, b""
        self.ended = False                                             # set by another thread, when a newer line takes its place

    def send(self, thing: Any) -> None:
        data = zlib.compress(json.dumps(thing, default=str).encode("utf-8", "surrogatepass"), 3)
        self.sock.settimeout(_PATIENCE)
        self.sock.sendall(struct.pack(">I", len(data)) + data)

    def take(self, patience: float, most: int = _BIGGEST) -> Any:
        """The next piece.

        :raises OSError: the line's broken, or nothing came in time
        :raises ValueError: it's not what it should be
        """
        until = _time.monotonic() + patience
        need = 4
        self.sock.settimeout(_WAIT)
        while True:
            if len(self.rest) >= 4:
                need = 4 + struct.unpack(">I", self.rest[:4])[0]
                if need > most + 4:
                    raise ValueError("too long")
            if len(self.rest) >= need:
                break
            if self.ended or self.stop():
                raise ConnectionAbortedError("it's stopping")
            try:
                got = self.sock.recv(65_536)
            except TimeoutError:
                if _time.monotonic() > until:
                    raise TimeoutError("no answer") from None
                continue
            if not got:
                raise ConnectionResetError("the other end closed the connection")
            self.rest += got
            if len(self.rest) > 1 << 16:                               # a large piece may take longer than a small one
                until = max(until, _time.monotonic() + 5)
        data, self.rest = self.rest[4:need], self.rest[need:]
        unpack = zlib.decompressobj()
        try:
            text = unpack.decompress(data, _UNPACKED)
            if unpack.unconsumed_tail or not unpack.eof:
                raise ValueError("too long")
            return json.loads(text)
        except (zlib.error, RecursionError) as e:
            raise ValueError(str(e)) from None


# ---------------------------------------------------------------- the taking side
class Receiver:
    """Takes events from computers that have a key, for a :class:`~hearthglyph.bench.collect.Collector`.

    :param store: the store's file
    :param add: what adds events to an open store
    """

    def __init__(self, store: Path, add: Callable[..., None], stop: Stop, tell: Callable[[str], Any]):
        ssl = _tls()
        self.store, self.add, self.stop, self.tell = store, add, stop, tell
        path, _ = _own_certificate(store)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            self.context.load_cert_chain(path)
        except (OSError, ssl.SSLError) as e:
            raise LogError(f"{path} is damaged: {e}", hint="delete it, and make new keys") from None
        self._lock = threading.Lock()
        self._here: dict[str, tuple[_Line, threading.Lock]] = {}         # the line each computer has now
        self.connected: set[str] = set()

    def serve(self, plain: socket.socket, address: str) -> None:
        """One connection, until it ends."""
        plain.settimeout(10)
        try:
            sock = self.context.wrap_socket(plain, server_side=True)
        except (OSError, ValueError):                                  # something that isn't a hearthglyph, or that has another collector's key
            plain.close()
            return
        with sock:
            line = _Line(sock, self.stop)
            try:
                hello = line.take(10, 4096)
                with LogStore(self.store) as db:
                    name = self._whose(db, hello)
                    if not name:
                        self.tell(f"{address} has no key that fits, so nothing is taken from it")
                        _time.sleep(1)
                        line.send({"no": "the collector doesn't know that key"})
                        return
                    self._keep(db, line, name, str(hello.get("stream"))[:64])
            except StoreError:
                raise
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass                                                   # it'll come again, and begin where it was

    def _whose(self, db: LogStore, hello: Any) -> str:
        """Which computer a key is for, or nothing."""
        if not isinstance(hello, dict) or not isinstance(hello.get("key"), str):
            return ""
        given, out = sha256(bytes.fromhex(hello["key"])).hexdigest(), ""
        for name, value in db.notes("key: ").items():
            if value and hmac.compare_digest(value["is"], given):
                out = name
        return out

    def _keep(self, db: LogStore, line: _Line, name: str, stream: str) -> None:
        with self._lock:
            before = self._here.get(name)
            turn = before[1] if before else threading.Lock()
            self._here[name] = line, turn
        if before:                                                     # the line broke, and this end hadn't noticed
            before[0].ended = True                                     # Windows doesn't wake what's reading a line that's shut down, so it looks for itself
            try:
                socket.socket.shutdown(before[0].sock, socket.SHUT_RDWR)                     # not ssl's own, which leaves the line open without its encryption
            except OSError:
                pass
        if not turn.acquire(timeout=10):
            return
        key = f"from: {name}, {stream}"
        try:
            self.connected.add(name)
            at = db.noted(key) or 0
            line.send({"after": at})
            while True:
                got = line.take(4 * _BEAT)
                if not db.noted(f"key: {name}"):                       # it's been taken back
                    line.send({"no": "the collector has taken that key back"})
                    return
                events, last = got["events"], got["last"]
                if type(last) is not int or not isinstance(events, list) or last < at:
                    raise ValueError("out of order")
                if events and last > at:
                    # these are known by more than their words, so one that's been added by hand as well is there once
                    surely: list[Event] = []
                    others: list[Event] = []
                    for x in events:
                        e = _unpacked_event(x, name)
                        (surely if e.log in ("macOS log", "systemd journal") or e.log.startswith("Windows ") and e.more.get("record") else others).append(e)
                    if surely:
                        self.add(db, surely, False)
                    self.add(db, others, True, (key, last))
                    db.note(f"heard: {name}", _dt.datetime.now().astimezone().isoformat(timespec="seconds"))
                at = last
                line.send({"got": at})
        finally:
            with self._lock:
                if self._here.get(name, (None,))[0] is line:
                    self.connected.discard(name)
            turn.release()


# --------------------------------------------------------------- the sending side
class Refused(LogError):
    """The collector doesn't take this key, or the one that answers isn't the one the key is for."""


class Forwarder:
    """Gathers events as a :class:`~hearthglyph.bench.collect.Collector` does, and sends them to the one on another computer.

    :param host: that computer's address
    :param key: the key it made for this one
    :param port: its port
    :param waiting: the file events wait in (one in the folder for hearthglyph's data, for each key, unless you say). It isn't kept: what's been sent is deleted
        after a day
    :param most: how large that can get, in bytes. If the collector can't be reached for so long that it's full, the oldest events are deleted
    :param options: ``files``, ``own``, ``syslog``, ``allow``, ``where``, ``everything``, ``zone``, ``problem`` and ``formats``, as for the collector
    :raises LogError: it isn't a key, or there's something it can't gather
    """

    def __init__(self, host: str, key: str, port: int = FORWARD_PORT, waiting: "str | os.PathLike[str] | None" = None, most: int = GIGABYTE // 2, **options: Any):
        from .collect import Collector
        self.host, self.port = host, port
        self.fingerprint, self.secret = _read_key(key)
        self.path = Path(waiting) if waiting is not None else data_dir("hearthglyph", create=False) / f"log-forward-{sha256(self.fingerprint + self.secret).hexdigest()[:12]}.db"
        self.most = most
        self.collector = Collector(self.path, **options)
        self.sent = 0
        self.waiting = 0
        self.connected = False
        self.wrong = ""
        self._over = threading.Event()

    def _connect(self) -> tuple[_Line, int]:
        """A line to the collector, and the number of the last event it has.

        :raises Refused: it doesn't take the key, or it's not the one the key is for
        :raises OSError: it can't be reached
        """
        ssl = _tls()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE                            # no authority vouches for it: its fingerprint is in the key, and is checked below, before anything's sent
        plain = socket.create_connection((self.host, self.port), 10)
        try:
            sock = context.wrap_socket(plain)
        except BaseException:
            plain.close()
            raise
        try:
            if not hmac.compare_digest(sha256(sock.getpeercert(binary_form=True) or b"").digest(), self.fingerprint):
                raise Refused(f"what answers at {self.host} isn't the collector this key is for", hint="nothing was sent. If the collector was set up again, it needs to make a new key")
            line = _Line(sock, self._over.is_set)
            with LogStore(self.path) as db:
                stream = db.noted("stream")
                if not stream:
                    stream = secrets.token_hex(8)
                    db.note("stream", stream)
            line.send({"hearthglyph": 1, "key": self.secret.hex(), "stream": stream})
            answer = line.take(_PATIENCE)
            if not isinstance(answer, dict) or type(answer.get("after")) is not int:
                raise Refused(str(answer.get("no") if isinstance(answer, dict) and answer.get("no") else "the collector said something that can't be read")[:200])
            return line, answer["after"]
        except BaseException:
            sock.close()
            raise

    def check(self) -> None:
        """Try the key.

        :raises Refused: it isn't taken
        :raises OSError: the collector can't be reached
        """
        line, _ = self._connect()
        line.sock.close()

    def run(self, stop: Stop = lambda: False) -> None:
        """Gather and send until ``stop()`` says so. What hasn't been sent then waits for the next time.

        :raises LogError: as for :meth:`~hearthglyph.bench.collect.Collector.run`
        """
        with LogStore(self.path) as db:
            db.set_limits(size=self.most)
        sender = threading.Thread(target=self._send, daemon=True, name="forward")
        ready = threading.Event()

        def watch() -> bool:
            if not ready.is_set():                                     # not before the collector knows that it's the only one
                ready.set()
                sender.start()
            return stop()
        try:
            self.collector.run(watch)
        finally:
            if ready.is_set():
                until = _time.monotonic() + 3                          # what came last may still go
                while self.connected and self._left() and _time.monotonic() < until:
                    _time.sleep(0.05)
            self._over.set()
            if ready.is_set():
                sender.join(5)
            self.connected = False

    def _left(self) -> int:
        try:
            with LogStore(self.path) as db:
                self.waiting = db.count_after(db.noted("sent") or 0)
        except StoreError:
            pass
        return self.waiting

    def _send(self) -> None:
        pause = 1.0
        while not self._over.is_set():
            try:
                self._sending()
                return
            except Refused as e:
                self.wrong, pause = e.message + (f" ({e.hint})" if e.hint else ""), 60.0
            except (OSError, ValueError, KeyError) as e:
                if self.connected:
                    pause = 1.0
                self.wrong = f"can't reach the collector at {self.host}, port {self.port}: {getattr(e, 'strerror', '') or e or 'no answer'}. Events wait until it can"
            except LogError as e:
                self.wrong = e.message
            self.connected = False
            if self._over.is_set():
                return
            self.collector.tell(self.wrong)
            self._left()
            self._tidy()
            self._over.wait(pause * (0.75 + secrets.randbelow(500) / 1000))                  # not all of them at once, when the collector comes back
            pause = min(60.0, pause * 2)

    def _sending(self) -> None:
        line, at = self._connect()
        with line.sock, LogStore(self.path) as db:
            if at > db.newest:                                         # it's had more from here than there ever was: this file was put back from a copy
                db.note("stream", secrets.token_hex(8))
                raise ConnectionResetError("the numbers begin again")
            db.note("sent", at)
            self.connected, self.wrong = True, ""
            beat = tidied = _time.monotonic()
            while True:
                over = self._over.is_set()
                some = _some(db.after(at, _FEW))
                now = _time.monotonic()
                if some or now - beat > _BEAT:
                    last = some[-1].number if some else at
                    line.send({"events": [_packed_event(e) for e in some], "last": last})
                    answer = line.take(4 * _PATIENCE)
                    if answer.get("got") != last:
                        raise Refused(str(answer.get("no") or "the collector lost count")[:200])
                    at, beat = last, _time.monotonic()
                    if some:
                        db.note("sent", at)
                        self.sent += len(some)
                if over:
                    return
                self.waiting = db.count_after(at) if some else 0
                if now - tidied > 60:
                    self._tidy()
                    tidied = now
                if not some:
                    self._over.wait(_WAIT)

    def _tidy(self) -> None:
        """Delete what's been sent: after a day, or at once if there's little room."""
        try:
            with LogStore(self.path) as db:
                full = db.size > self.most * 0.7
                db.remove_sent(db.noted("sent") or 0, 0 if full else _KEEP_SENT)
        except StoreError as e:
            self.collector.tell(e.message)


def _some(events: Iterator[Event]) -> list[Event]:
    """As many of them as should be sent together."""
    out, long = [], 0
    for e in events:
        out.append(e)
        long += len(e.raw) + len(e.message) + 200
        if long > _HEAVY:
            break
    return out


# ------------------------------------------------------- the key on the sending side
def _kept_keys() -> Path:
    return data_dir("hearthglyph", create=False) / "log-forward.json"


def kept_key(host: str, port: int) -> str:
    """The key that was used for a collector the last time, or nothing."""
    try:
        got = json.loads(_kept_keys().read_text(encoding="utf-8"))
        return str(got.get(f"{host} {port}") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def keep_key(host: str, port: int, key: str) -> None:
    """Keep a key for the next time, in a file only this account can read."""
    path = _kept_keys()
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        got = got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        got = {}
    got[f"{host} {port}"] = _plain_key(key)
    new = path.with_name(f"{path.name}.{os.getpid()}.new")
    try:
        _private_file(new)
        new.write_text(json.dumps(got, indent=2), encoding="utf-8")
        os.replace(new, path)
    except OSError as e:
        raise LogError(f"can't write {path}: {e.strerror or e}") from None


def _said() -> str:
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    return line


def ask_key(prompt: str = "Key: ") -> str:
    """Ask for a key without showing it. EOFError if there's nobody to ask.

    ``getpass`` reads the console a letter at a time on Windows, where ctrl+v can then be a letter like any other and nothing is pasted. So there the
    console reads the line itself, as it does for any program, and only what's typed isn't shown."""
    if sys.platform != "win32":
        import getpass
        return getpass.getpass(prompt)
    from ..term.winconsole import ENABLE_ECHO_INPUT, ENABLE_LINE_INPUT, ENABLE_PROCESSED_INPUT, WindowsConsole
    print(prompt, end="", file=sys.stderr, flush=True)
    try:
        console = WindowsConsole(sys.stdin.fileno())
    except (HearthglyphException, OSError, ValueError):                # it isn't a console, but something like one
        return _said()
    before = console.input_mode
    console.k.SetConsoleMode(console.hin, (before | ENABLE_LINE_INPUT | ENABLE_PROCESSED_INPUT) & ~ENABLE_ECHO_INPUT)
    try:
        return _said()
    finally:
        console.k.SetConsoleMode(console.hin, before)
        print(file=sys.stderr)


def parse_collector(text: str) -> tuple[str, int]:
    """Where a collector is: ``192.168.1.10``, ``omen.local:5515`` or ``[fd00::1]:5515``.

    :raises LogError: it can't be read
    """
    m = re.fullmatch(r"\[([0-9a-fA-F:.]+)\](?::(\d{1,5}))?|([^\s:\[\]/]+)(?::(\d{1,5}))?", text.strip())
    if m and 0 < int(m[2] or m[4] or FORWARD_PORT) < 65_536:
        return m[1] or m[3], int(m[2] or m[4] or FORWARD_PORT)
    raise LogError(f"can't read {text!r} as a computer's address", hint="192.168.1.10, or with a port: 192.168.1.10:5515")
