"""Talking to other apps over the network: JSON messages, one per line, over TCP.

Built on the app's background loop (:mod:`hearthglyph.term.tasks`). Every callback runs on the
app's own thread, so it's safe to change scenes and widgets from them::

    server = listen(app, port=7341, on_connect=joined, on_message=heard, on_close=left)
    server.port                                  # the real port (useful with port=0)
    server.broadcast({"t": "chat", "text": "hi"})

    conn = connect(app, "192.168.1.20", 7341, on_message=heard, on_open=ready, on_close=lost)
    conn.send({"t": "hello", "name": "Kindle"})

Messages are dicts that JSON can hold. Anything else from the other side (broken JSON, a line
bigger than ``max_bytes``, not a dict) closes that connection with a reason, and never raises
into your app. There's no encryption: use it on networks you trust, such as your own LAN.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import re
import socket
from typing import TYPE_CHECKING, Any, Callable

from ..errors import HearthTypeError, HearthValueError

if TYPE_CHECKING:
    from .app import App

MAX_BYTES = 256 * 1024
DEFAULT_PORT = 7341
MAX_NAME = 16
_ids = itertools.count(1)


class Connection:
    """One end of a conversation. Send with :meth:`send`; incoming messages go to ``on_message``."""

    def __init__(self, app: "App", on_message=None, on_close=None, on_open=None, max_bytes: int = MAX_BYTES):
        self.app = app
        self.id = next(_ids)
        self.on_message: Callable[["Connection", dict], Any] | None = on_message
        self.on_close: Callable[["Connection", str], Any] | None = on_close
        self.on_open: Callable[["Connection"], Any] | None = on_open
        self.max_bytes = max_bytes
        self.peer = ""
        self.open = False
        self.closed = False
        self.close_reason = ""
        self.data: dict[str, Any] = {}           # yours: names, seats, anything
        self._writer: asyncio.StreamWriter | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    # ---------------------------------------------------------------- send
    def send(self, msg: dict[str, Any]) -> bool:
        """Queue a message (from any thread). False if the connection is closed."""
        if self.closed:
            return False
        if not isinstance(msg, dict):
            raise HearthTypeError("messages are dicts", value=msg)
        try:
            line = json.dumps(msg, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
        except (TypeError, ValueError) as e:
            raise HearthTypeError("a message must be JSON: dicts, lists, strings, numbers, booleans and None",
                                  cause=e) from e
        data = line.encode("utf-8")
        if len(data) > self.max_bytes:
            raise HearthValueError(f"message is {len(data)} bytes; the limit is {self.max_bytes}")
        loop, writer = self._loop, self._writer
        if loop is None or writer is None:
            return False
        loop.call_soon_threadsafe(self._write, data)
        return True

    def _write(self, data: bytes) -> None:
        if self._writer is not None and not self.closed:
            try:
                self._writer.write(data)
            except (OSError, RuntimeError) as e:
                self._finish(f"send failed: {e}")

    def close(self, reason: str = "closed") -> None:
        """Hang up (from any thread). ``on_close`` gets ``reason``."""
        loop = self._loop
        if loop is None:
            self._finish(reason)
            return
        loop.call_soon_threadsafe(self._finish, reason)

    def _finish(self, reason: str) -> None:
        if self.closed:
            return
        self.closed, self.open, self.close_reason = True, False, reason
        if self._writer is not None:
            try:
                self._writer.close()
            except (OSError, RuntimeError):
                pass
        self.app.call_soon(self._closed_now, reason)

    # Handlers are looked up when the app gets to the event, not when it arrived: a scene that
    # takes over a connection (say, a lobby handing it to a game table) also gets everything
    # that was already on its way.
    def _opened_now(self) -> None:
        if self.on_open:
            self.on_open(self)

    def _message_now(self, msg: dict) -> None:
        if self.on_message:
            self.on_message(self, msg)

    def _closed_now(self, reason: str) -> None:
        if self.on_close:
            self.on_close(self, reason)

    # ----------------------------------------------------------- reading
    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._writer, self._loop = writer, asyncio.get_running_loop()
        peer = writer.get_extra_info("peername")
        self.peer = f"{peer[0]}:{peer[1]}" if isinstance(peer, tuple) and len(peer) >= 2 else str(peer or "")
        self.open = True
        self.app.call_soon(self._opened_now)
        reason = "the other side hung up"
        try:
            while not self.closed:
                try:
                    line = await reader.readuntil(b"\n")
                except asyncio.IncompleteReadError:
                    break
                except asyncio.LimitOverrunError:
                    reason = "a message was too big"
                    break
                if len(line) > self.max_bytes:
                    reason = "a message was too big"
                    break
                try:
                    msg = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    reason = "the other side sent something that isn't a message"
                    break
                if not isinstance(msg, dict):
                    reason = "the other side sent something that isn't a message"
                    break
                self.app.call_soon(self._message_now, msg)
        except (ConnectionError, OSError) as e:
            reason = f"connection lost ({e.__class__.__name__})"
        except asyncio.CancelledError:
            reason = "shut down"
        self._finish(reason)

    def __repr__(self) -> str:
        return f"<Connection {self.id} {self.peer or '?'} {'open' if self.open else 'closed' if self.closed else 'opening'}>"


class Server:
    """A listening socket, made by :func:`listen`."""

    def __init__(self, app: "App", host: str, port: int, on_connect, on_message, on_close, max_clients: int,
                 max_bytes: int):
        self.app, self.host, self.port = app, host, port
        self.on_connect, self.on_message, self.on_close = on_connect, on_message, on_close
        self.max_clients, self.max_bytes = max_clients, max_bytes
        self.connections: list[Connection] = []
        self.ready = False
        self.error: BaseException | None = None
        self._server: asyncio.base_events.Server | None = None
        self.closed = False

    async def _start(self) -> None:
        self._server = await asyncio.start_server(self._accept, self.host, self.port, limit=self.max_bytes + 1,
                                                  reuse_address=True)
        sock = self._server.sockets[0] if self._server.sockets else None
        if sock is not None:
            self.port = sock.getsockname()[1]

    async def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.closed or len([c for c in self.connections if not c.closed]) >= self.max_clients:
            try:
                writer.write(b'{"t":"error","msg":"the table is full"}\n')
                await writer.drain()
            finally:
                writer.close()
            return
        conn = Connection(self.app, self._message, self._closed, self._opened, self.max_bytes)
        self.connections.append(conn)
        await conn._serve(reader, writer)

    def _opened(self, conn: Connection) -> None:
        if self.on_connect:
            self.on_connect(conn)

    def _message(self, conn: Connection, msg: dict) -> None:
        if self.on_message:
            self.on_message(conn, msg)

    def _closed(self, conn: Connection, reason: str) -> None:
        if conn in self.connections:
            self.connections.remove(conn)
        if self.on_close:
            self.on_close(conn, reason)

    def broadcast(self, msg: dict[str, Any], exclude: Connection | None = None) -> int:
        """Send to every open connection; returns how many."""
        n = 0
        for c in list(self.connections):
            if c is not exclude and c.send(msg):
                n += 1
        return n

    def close(self) -> None:
        """Stop listening and hang up on everyone."""
        if self.closed:
            return
        self.closed = True
        for c in list(self.connections):
            c.close("the host closed the table")
        srv = self._server
        if srv is not None:
            try:
                self.app.background.loop.call_soon_threadsafe(srv.close)
            except Exception:
                pass


def listen(app: "App", port: int = DEFAULT_PORT, host: str = "0.0.0.0", on_connect=None, on_message=None,
           on_close=None, on_ready=None, on_error=None, max_clients: int = 8, max_bytes: int = MAX_BYTES) -> Server:
    """Start listening for connections. ``on_ready(server)`` runs once it's listening (``server.port``
    is then the real port); ``on_error(exc)`` if it can't (the port is taken, say)."""
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise HearthValueError("port must be 0 to 65535", value=port)
    srv = Server(app, host, port, on_connect, on_message, on_close, max_clients, max_bytes)

    def done(_r):
        srv.ready = True
        if on_ready:
            on_ready(srv)

    def failed(exc):
        srv.error = exc
        srv.closed = True
        if on_error:
            on_error(exc)
        else:
            raise exc
    app.spawn(srv._start(), on_done=done, on_error=failed, name="listen")
    return srv


def connect(app: "App", host: str, port: int = DEFAULT_PORT, on_message=None, on_open=None, on_close=None,
            timeout: float = 5.0, max_bytes: int = MAX_BYTES) -> Connection:
    """Connect to a server. ``on_open(conn)`` once connected; if it can't connect, ``on_close(conn,
    reason)`` explains why ("connection refused", "timed out"...)."""
    if not isinstance(port, int) or not 0 < port <= 65535:
        raise HearthValueError("port must be 1 to 65535", value=port)
    conn = Connection(app, on_message, on_close, on_open, max_bytes)

    async def run() -> None:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port, limit=max_bytes + 1), timeout)
        except asyncio.TimeoutError:
            conn._finish(f"no answer from {host}:{port} (timed out)")
            return
        except OSError as e:
            conn._finish(_explain(e, host, port))
            return
        await conn._serve(reader, writer)
    app.spawn(run(), name="connect", on_error=lambda e: conn._finish(str(e)))
    return conn


def _explain(e: OSError, host: str, port: int) -> str:
    if isinstance(e, ConnectionRefusedError):
        return f"nobody is listening on {host}:{port} (connection refused)"
    if isinstance(e, socket.gaierror):
        return f"can't find {host!r} (check the address)"
    return f"can't connect to {host}:{port}: {e.strerror or e}"


_ADDR_CACHE: tuple[float, list[str]] = (0.0, [])


def local_addresses(max_age: float = 30.0) -> list[str]:
    """This machine's address that others on the network can use, then loopback.

    It never looks anything up by name: resolving the computer's own hostname can stall for
    seconds on macOS, so the address comes from the routing table alone (no packets are sent).
    The answer is cached for ``max_age`` seconds, so it's cheap to call while drawing.
    """
    import time
    global _ADDR_CACHE
    now = time.monotonic()
    if _ADDR_CACHE[1] and now - _ADDR_CACHE[0] < max_age:
        return list(_ADDR_CACHE[1])
    found: list[str] = []
    for probe in ("10.255.255.255", "192.0.2.1"):    # private and documentation ranges: never contacted
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 1))
                addr = s.getsockname()[0]
            if addr and not addr.startswith(("127.", "0.")) and addr not in found:
                found.append(addr)
        except OSError:
            pass
    found.append("127.0.0.1")
    _ADDR_CACHE = (now, found)
    return list(found)


def parse_address(text: str, default_port: int = DEFAULT_PORT) -> tuple[str, int]:
    """``"host"``, ``"host:port"`` or ``"[ipv6]:port"`` → ``(host, port)``.

    :raises HearthValueError: for an empty host or a bad port
    """
    text = text.strip()
    if not text:
        raise HearthValueError("type an address, like 192.168.1.20 or 192.168.1.20:7341")
    host, port = text, default_port
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            raise HearthValueError("unclosed [ in the address")
        host, rest = text[1:end], text[end + 1:]
        if rest.startswith(":"):
            port = _port(rest[1:])
    elif text.count(":") == 1:
        host, p = text.split(":")
        port = _port(p)
    if not host:
        raise HearthValueError("the address needs a host")
    return host, port


def _port(text: str) -> int:
    try:
        p = int(text)
    except ValueError:
        raise HearthValueError(f"{text!r} isn't a port number") from None
    if not 0 < p <= 65535:
        raise HearthValueError("ports go from 1 to 65535")
    return p


def clean_name(text: str) -> str:
    """A player name that's safe to show: printable, trimmed, at most 16 characters."""
    name = re.sub(r"[^\w .'\-]", "", str(text), flags=re.UNICODE).strip()[:MAX_NAME]
    return name or "Player"


__all__ = ["Connection", "Server", "listen", "connect", "local_addresses", "parse_address", "clean_name",
           "DEFAULT_PORT", "MAX_BYTES", "MAX_NAME"]
