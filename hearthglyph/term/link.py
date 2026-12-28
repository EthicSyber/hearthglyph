"""A quick link between two computers, for games in real time: small messages over UDP.

:mod:`hearthglyph.term.net` never loses a message, but when one goes missing on the way everything
after it waits. A :class:`Link` doesn't wait: messages come as soon as they can, some never
do, and a few come out of order (never twice). That suits a game that sends its latest news every
frame, such as :class:`hearthglyph.engine.rollback.Rollback`::

    link = Link.host(7341, key="ember-42")          # on one computer
    link = Link.join("192.168.1.20", 7341, key="ember-42")      # on the other

    every frame, on both:
        for msg in link.poll():                     # what's arrived; it also keeps the link going
            ...
        link.send({"x": 3})
        link.state                                  # "waiting", "open" or "closed" (then link.reason)
        link.ping, link.loss, link.quiet            # for a sign on screen

There are no threads and nothing blocks: :meth:`Link.poll` does it all, so call it every frame,
while waiting too. The ``key`` is a word both sides know, new for each link: packets
without it are ignored, so a stranger can't join or cut in. It isn't encryption. Anyone on the
way can read what's sent, so use it on networks you trust and send nothing private.
"""
from __future__ import annotations

import hashlib
import json
import random
import socket
import struct
import time
from typing import Any, Callable

from ..errors import HearthOSError, HearthTypeError, HearthValueError
from .net import DEFAULT_PORT

#: The most bytes of JSON in one message: what fits in a packet that no network splits up.
MOST = 1100
#: Seconds of silence before a link counts as lost, or before giving up on joining.
TIMEOUT = 10.0
#: Seconds between the packets that keep a link going when there's nothing to send.
KEEP = 0.2
_VERSION = 1
# "HG", the version and the key come first, whatever the version; then the kind of packet, its
# number, the sender's clock, the last clock they heard from us and how long ago (both ms)
_WHO = struct.Struct("!2sB8s")
_HEAD = struct.Struct("!BIIIH")
_KEEP, _MESSAGE, _BYE = 0, 1, 2
_NONE = 0xFFFF                                       # "how long ago" when they've heard nothing
_WINDOW = 128                                        # how many packets back loss is worked out over
_MASK = (1 << _WINDOW) - 1


class LinkError(HearthOSError):
    """A link couldn't start: the port is taken, or there's no such address."""


def _no_constants(name: str) -> Any:
    raise ValueError(name)


class Link:
    """One end of a quick link: make it with :meth:`host` or :meth:`join`.

    ``state`` is ``"waiting"`` (nobody there yet), ``"open"`` or ``"closed"``, with the ``reason``
    in words. ``peer`` is the other side's address and ``port`` our own. ``ping`` is how long
    a message takes there and back, in milliseconds (None until it's known), ``loss`` the share of
    their recent packets that never came (0 to 1), and ``quiet`` the seconds since anything did."""

    def __init__(self, sock: socket.socket, key: str, to: tuple | None, timeout: float, wait: float | None,
                 clock: Callable[[], float] = time.monotonic):
        self._sock, self._clock = sock, clock
        self._key = hashlib.sha256(key.encode("utf-8")).digest()[:8]
        self._joining = to is not None
        self._to = to
        self.timeout, self.wait = timeout, wait
        self.port: int = sock.getsockname()[1]
        self.state = "waiting"
        self.reason = ""
        self.ping: float | None = None
        self._refused = False                         # their computer says nobody's on that port
        self._sent = 0                                # packets, numbered from 1
        self._newest = 0                              # the highest number of theirs to come
        self._got = 0                                 # which of the last _WINDOW came, a bit each, newest first
        self._their_clock = 0
        self._began = self._heard = self._newest_at = clock()
        self._last = float("-inf")                    # when we last sent anything
        self._spoil: tuple[float, float, float] | None = None
        self._held: list[tuple[float, int, bytes]] = []
        self._rng = random.Random()

    # ------------------------------------------------------------------ starting
    @classmethod
    def host(cls, port: int = DEFAULT_PORT, key: str = "", address: str = "0.0.0.0", timeout: float = TIMEOUT,
             wait: float | None = None, clock: Callable[[], float] = time.monotonic) -> "Link":
        """Wait for someone with the ``key`` to join on ``port`` (0: any free one, then ``port``
        says which), for ``wait`` seconds (None: as long as it takes).

        :raises LinkError: the port is taken, or can't be used
        """
        if type(port) is not int or not 0 <= port <= 65535:
            raise HearthValueError("port must be 0 to 65535", value=port)
        sock = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((address, port))
            sock.setblocking(False)
        except OSError as e:
            sock.close()
            raise LinkError(f"can't use port {port}: {e.strerror or e}", hint="another game may have it: try another port",
                            cause=e) from e
        return cls(sock, key, None, timeout, wait, clock)

    @classmethod
    def join(cls, address: str, port: int = DEFAULT_PORT, key: str = "", timeout: float = TIMEOUT,
             wait: float | None = TIMEOUT, clock: Callable[[], float] = time.monotonic) -> "Link":
        """Join a link hosted at ``address``, trying for ``wait`` seconds. (A name rather than a
        number is looked up first, which can take a moment.)

        :raises LinkError: there's no such address
        """
        if type(port) is not int or not 0 < port <= 65535:
            raise HearthValueError("port must be 1 to 65535", value=port)
        sock = None
        try:
            found = socket.getaddrinfo(address, port, type=socket.SOCK_DGRAM)
            family, _, _, _, to = min(found, key=lambda f: f[0] != socket.AF_INET)
            sock = socket.socket(family, socket.SOCK_DGRAM)
            sock.connect(to)                          # only packets from there reach us
            sock.setblocking(False)
        except (OSError, UnicodeError) as e:
            if sock is not None:
                sock.close()
            raise LinkError(f"can't reach {address!r}", hint="check the address", cause=e) from e
        return cls(sock, key, to, timeout, wait, clock)

    # ------------------------------------------------------------------ how it's going
    @property
    def peer(self) -> str:
        """The other side's address, as ``host:port`` ("" until someone's there)."""
        return f"{self._to[0]}:{self._to[1]}" if self._to else ""

    @property
    def quiet(self) -> float:
        """Seconds since anything came from the other side (or since the start)."""
        return max(0.0, self._clock() - self._heard)

    @property
    def loss(self) -> float:
        """The share of the other side's last packets that never came, 0 to 1."""
        of = min(self._newest, _WINDOW)
        return 1 - bin(self._got).count("1") / of if of else 0.0

    # ------------------------------------------------------------------ talking
    def send(self, msg: dict[str, Any]) -> bool:
        """Send a message: a dict JSON can hold, :data:`MOST` bytes at most. It may not arrive.
        False if the link isn't open."""
        if not isinstance(msg, dict):
            raise HearthTypeError("messages are dicts", value=msg)
        try:
            data = json.dumps(msg, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (TypeError, ValueError) as e:
            raise HearthTypeError("a message must be JSON: dicts, lists, strings, numbers, booleans and None",
                                  cause=e) from e
        if len(data) > MOST:
            raise HearthValueError(f"message is {len(data)} bytes; the most a quick link takes is {MOST}")
        if self.state != "open":
            return False
        self._send(_MESSAGE, data)
        return True

    def poll(self) -> list[dict[str, Any]]:
        """Once a frame: the messages that have arrived. It also joins, keeps the link going and
        notices when the other side has gone."""
        out: list[dict[str, Any]] = []
        if self.state == "closed":
            return out
        for _ in range(500):                          # (a flood can't hold the game up for ever)
            try:
                data, who = self._sock.recvfrom(4096)
            except BlockingIOError:
                break
            except (ConnectionRefusedError, ConnectionResetError):    # (Windows says reset)
                self._refused = True
                continue
            except OSError:                           # an earlier packet went nowhere, or this one's too big
                continue
            msg = self._take(data, who)
            if msg is not None:
                out.append(msg)
            if self.state == "closed":
                return out
        now = self._clock()
        if self.state == "open" and now - self._heard > self.timeout:
            self._close(f"nothing from the other side for {self.timeout:g} seconds")
        elif self.state == "waiting" and self.wait is not None and now - self._began > self.wait:
            self._close("nobody joined" if not self._joining else f"nobody is listening at {self.peer}" if self._refused
                        else f"no answer from {self.peer}")
        elif self._to is not None and now - self._last >= KEEP:
            self._send(_KEEP)
        self._flush(now)
        return out

    def close(self) -> None:
        """Leave, and tell the other side."""
        if self.state == "open":
            self._spoil = None
            for _ in range(3):                        # any one of them will do
                self._send(_BYE)
        self._close("you left")

    def spoil(self, delay: float = 0.0, jitter: float = 0.0, loss: float = 0.0, seed: int | None = None) -> None:
        """Make what we send worse on purpose, to try a game on a bad line: ``delay``
        milliseconds late, up to ``jitter`` more, and a share ``loss`` of it lost."""
        if delay < 0 or jitter < 0 or not 0 <= loss <= 1:
            raise HearthValueError("delay and jitter are 0 or more milliseconds, loss 0 to 1")
        self._spoil, self._rng = (delay / 1000, jitter / 1000, loss), random.Random(seed)

    def __enter__(self) -> "Link":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<Link {self.state} {self.peer or 'port ' + str(self.port)}>"

    # ------------------------------------------------------------------ packets
    def _close(self, reason: str) -> None:
        if self.state != "closed":
            self.state, self.reason = "closed", reason
            self._held.clear()
            self._sock.close()

    def _send(self, kind: int, data: bytes = b"") -> None:
        now = self._clock()
        self._last = now
        self._sent += 1
        ago = min(_NONE - 1, int((now - self._newest_at) * 1000)) if self._newest else _NONE
        packet = _WHO.pack(b"HG", _VERSION, self._key) + _HEAD.pack(
            kind, self._sent & 0xFFFFFFFF, int(now * 1000) & 0xFFFFFFFF, self._their_clock, ago) + data
        if self._spoil is None:
            self._out(packet)
            return
        delay, jitter, loss = self._spoil
        if self._rng.random() >= loss:
            self._held.append((now + delay + self._rng.random() * jitter, self._sent, packet))
            self._flush(now)

    def _flush(self, now: float) -> None:
        if self._held and self.state != "closed":
            for _, _, packet in sorted(h for h in self._held if h[0] <= now):
                self._out(packet)
            self._held = [h for h in self._held if h[0] > now]

    def _out(self, packet: bytes) -> None:
        try:
            if self._joining:
                self._sock.send(packet)
            elif self._to is not None:
                self._sock.sendto(packet, self._to)
        except ConnectionRefusedError:
            self._refused = True
        except OSError:                               # no room, or no network just now: it's lost, like any other
            pass

    def _take(self, data: bytes, who: tuple) -> dict[str, Any] | None:
        """One packet: what it says about the link, and the message in it, if there is one."""
        if len(data) < _WHO.size:
            return None
        magic, version, key = _WHO.unpack_from(data)
        if magic != b"HG" or key != self._key:
            return None
        if version != _VERSION:
            if not self._joining:
                self._to = who
            self._send(_KEEP)                         # so they hear why, as well
            self._close("the other side has a different version of hearthglyph: update both")
            return None
        if len(data) < _WHO.size + _HEAD.size:
            return None
        kind, number, clock, echo, ago = _HEAD.unpack_from(data, _WHO.size)
        if kind not in (_KEEP, _MESSAGE, _BYE) or not self._fresh(number):
            return None
        now = self._clock()
        self._heard = now
        if number == self._newest:
            self._their_clock, self._newest_at = clock, now
            if not self._joining:                     # (their router may move them to another port)
                self._to = who
        if ago != _NONE:
            took = ((int(now * 1000) - echo) & 0xFFFFFFFF) - ago
            if 0 <= took < 60_000:
                self.ping = took if self.ping is None else self.ping + (took - self.ping) * 0.1
        if self.state == "waiting":
            self.state = "open"
            self._send(_KEEP)                         # so they know at once
        if kind == _BYE:
            self._close("the other side left")
        if kind != _MESSAGE:
            return None
        try:
            msg = json.loads(data[_WHO.size + _HEAD.size:].decode("utf-8"), parse_constant=_no_constants)
        except (ValueError, RecursionError):
            return None
        return msg if isinstance(msg, dict) else None

    def _fresh(self, number: int) -> bool:
        """Note packet ``number``. False if it came before, or is too old to tell."""
        ahead = number - self._newest
        if ahead > 0:
            self._got = ((self._got << min(ahead, _WINDOW)) | 1) & _MASK
            self._newest = number
            return True
        bit = 1 << -ahead
        if number < 1 or -ahead >= _WINDOW or self._got & bit:
            return False
        self._got |= bit
        return True


__all__ = ["KEEP", "Link", "LinkError", "MOST", "TIMEOUT"]
