"""Which ports are open on the devices of your own network: one device or all of them at once, over TCP and the
few UDP services that can be asked politely. Works without administrator rights.

::

    ports = parse_spec("common,udp")                  # or "22,80,8000-8100", "all", "udp:53,123"
    found = scan_ports(["192.168.1.1", "192.168.1.20"], ports)
    for device in found.values():
        print(device.address, [(r.proto, r.port, r.service) for r in device.open], device.refused, device.unanswered)

    scanner = PortScanner(["192.168.1.1"], ports, pace=200)
    scanner.start()                                   # in the background; scanner.so_far() is what's found

A TCP port gets a connection, which is closed again at once: ``open`` if it was accepted, ``closed`` if it was
refused, ``filtered`` if nothing came back (a firewall, or nobody there). UDP has no connections, so a silent
port could be open or not: only services with a harmless question to ask (:data:`UDP_ASKS`: the time, a name, a
version) are tried, and only an answer counts as ``open``.

Everything goes out at a set ``pace``, spread over the devices, with a limit on how much waits on one device at a
time. Only scan what's yours, or that you have permission to test.
"""
from __future__ import annotations

import errno
import re
import selectors
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Iterable, NamedTuple, Protocol, Sequence

from ..errors import CancelledError, HearthOSError, HearthValueError
from .dns import build_query
from .ports import COMMON, RISKY, PortResult, parse_ports

if TYPE_CHECKING:
    from .services import Service

__all__ = ["Asker", "Ports", "parse_spec", "scan_ports", "PortScanner", "DevicePorts", "Dialler", "Reply", "Paced", "ranges",
           "UDP_ASKS", "MAX_PACE", "MAX_QUESTIONS"]

#: The most questions a second.
MAX_PACE = 1000
#: The most questions in one port scan: devices times ports.
MAX_QUESTIONS = 200_000

_AT_ONCE = 128                                        # waited on together
_ON_ONE = 48                                          # of them, on one device

NETBIOS_ASK = struct.pack("!HHHHHH", 0x4847, 0, 1, 0, 0, 0) + b"\x20CK" + b"A" * 30 + b"\0" + struct.pack("!HH", 0x21, 1)
#: The UDP services that are asked, and the question: none of them logs in, changes anything or guesses a password.
UDP_ASKS: dict[int, bytes] = {
    53: build_query(".", "NS", qid=0x4847, recurse=False, edns=0),               # DNS: who runs the root?
    123: b"\x23" + bytes(47),                                                    # NTP: what time is it?
    137: NETBIOS_ASK,                                                            # Windows' names
    161: bytes.fromhex("303a020103300f02024a69020300ffe304010402010304103"       # SNMPv3: what's your engine called?
                       "00e0400020100020100040004000400301204000400a00c020237f00201000201003000"),
    443: b"\xc0\x1a\x2a\x3a\x4a\x08hearthgl\x08hearthgl".ljust(1200, b"\0"),     # QUIC: which versions do you speak?
    1434: b"\x02",                                                               # SQL Server: which databases are here?
    3478: b"\0\x01\0\0\x21\x12\xa4\x42hearthglyph.",                             # STUN: what's my address?
    5353: struct.pack("!HHHHHH", 0x4847, 0, 1, 0, 0, 0) + b"\x09_services\x07_dns-sd\x04_udp\x05local\0\0\x0c\0\x01",
    5683: b"\x40\x01\x48\x47\xbb.well-known\x04core",                            # CoAP: what have you got?
}


# --------------------------------------------------------------------- which ports
class Ports(NamedTuple):
    """Ports to try, over TCP and over UDP."""
    tcp: tuple[int, ...] = ()
    udp: tuple[int, ...] = ()

    @property
    def text(self) -> str:
        """Written the way :func:`parse_spec` reads them."""
        return ",".join(([ranges(self.tcp)] if self.tcp else []) + ([f"udp:{ranges(self.udp)}"] if self.udp else []))


def ranges(ports: Iterable[int]) -> str:
    """Ports written shortly: ``22,80,8000-8010``."""
    out: list[list[int]] = []
    for p in sorted(set(ports)):
        if out and out[-1][1] == p - 1:
            out[-1][1] = p
        else:
            out.append([p, p])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def parse_spec(text: str) -> Ports:
    """Ports from text: ``22,80,8000-8100``, ``common`` (:data:`~hearthglyph.bench.ports.COMMON`), ``all`` (every
    TCP port), ``udp`` (each of :data:`UDP_ASKS`) and ``udp:53,123``. After ``udp:``, ports are UDP ones until ``tcp:``.

    :raises HearthValueError: something isn't a port, or is a UDP port there's no harmless question for
    """
    tcp: dict[int, None] = {}
    udp: dict[int, None] = {}
    over = "tcp"
    for part in re.split(r"[,\s]+", text.strip().lower()):
        m = re.fullmatch(r"(tcp|udp):(.*)", part)
        if m:
            over, part = m.groups()
        if not part:
            continue
        if part == "udp":
            udp.update(dict.fromkeys(UDP_ASKS))
        elif over == "udp":
            wanted = parse_ports(part)
            unknown = [p for p in wanted if p not in UDP_ASKS]
            if unknown and part != "common":
                raise HearthValueError(f"UDP port {unknown[0]}: there's no harmless question to ask it",
                                       hint="these can be: " + ranges(UDP_ASKS))
            udp.update(dict.fromkeys(p for p in wanted if p in UDP_ASKS))
        elif part == "all":
            tcp.update(dict.fromkeys(range(1, 65536)))
        else:
            tcp.update(dict.fromkeys(parse_ports(part, most=65535)))
    if not tcp and not udp:
        raise HearthValueError("no ports given", hint="like common, 22,80,443, 8000-8100 or udp")
    return Ports(tuple(tcp), tuple(udp))


# --------------------------------------------------------------------- at a pace
class Paced:
    """Work that asks a network questions at a set pace, in the background if you like. :class:`PortScanner` and
    :class:`~hearthglyph.bench.scan.Scanner` are built on it. ``doing`` says what it's at, ``progress`` is 0 to 1,
    and ``error`` is what stopped it, if something did.

    :param pace: questions a second, up to :data:`MAX_PACE`
    :param timeout: how long to wait for an answer, in seconds
    :param on_change: called from the working thread when something is found or it moves on
    """

    def __init__(self, pace: float, timeout: float, on_change: Callable[[], None] | None = None):
        if not 0 < pace <= MAX_PACE:
            raise HearthValueError(f"the pace is up to {MAX_PACE:,} questions a second, and more than 0")
        if not timeout > 0:
            raise HearthValueError("the timeout must be more than 0")
        self.pace, self.timeout, self.on_change = pace, timeout, on_change
        self.doing = "getting ready"
        self.progress = 0.0
        self.error: BaseException | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._turns = threading.Lock()
        self._thread: threading.Thread | None = None
        self._next = 0.0

    def run(self) -> Any:
        """Do the work, and give what was found."""
        raise NotImplementedError

    def start(self) -> "Any":
        """Do the work in the background."""
        def work() -> None:
            try:
                self.run()
            except Exception as e:                                   # noqa: BLE001 - for whoever's watching
                self.error = e
                self._changed()
        self._thread = threading.Thread(target=work, daemon=True, name="scan")
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop soon, keeping what's been found."""
        self._stop.set()

    @property
    def running(self) -> bool:
        """Whether it's working in the background now."""
        return self._thread is not None and self._thread.is_alive()

    def _changed(self) -> None:
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception:                                        # noqa: BLE001 - a screen gone away
                pass

    def _turn(self) -> None:
        """Wait for a turn to connect, so that all the threads together keep the pace."""
        with self._turns:
            now = time.monotonic()
            at = max(self._next, now)
            self._next = at + 1 / self.pace
        if self._stop.wait(max(0.0, at - now)):
            raise CancelledError("stopped")

    def _ask_all(self, asks: Iterable[Callable[[], Any]], hear: Callable[[float], None],
                 each: Callable[[int], None]) -> None:
        """Call each of ``asks`` at the pace, hearing answers in between. One that gives False is tried again."""
        for n, ask in enumerate(asks, 1):
            while not self._stop.is_set():
                now = time.monotonic()
                if now < self._next:
                    hear(self._next - now)
                elif ask() is False:                                 # too many are waiting already
                    hear(0.02)
                else:
                    break
            else:
                return
            self._next = max(self._next + 1 / self.pace, time.monotonic() - 0.05)       # no big burst after a pause
            each(n)
            hear(0)


# ------------------------------------------------------------------- one port at a time
class Reply(NamedTuple):
    """What came of trying one port of ``address``."""
    address: str
    result: PortResult


class Asker(Protocol):
    """What a :class:`PortScanner` asks through: a :class:`Dialler`, or a pretend one with the same methods."""

    @property
    def waiting(self) -> int: ...
    def dial(self, address: str, port: int, proto: str = "tcp") -> bool: ...
    def listen(self, wait: float) -> list[Reply]: ...
    def close(self) -> None: ...


_REFUSED = {errno.ECONNREFUSED, errno.ECONNRESET, getattr(errno, "WSAECONNREFUSED", errno.ECONNREFUSED),
            getattr(errno, "WSAECONNRESET", errno.ECONNRESET)}
_STARTED = {0, errno.EINPROGRESS, errno.EWOULDBLOCK, getattr(errno, "WSAEWOULDBLOCK", errno.EWOULDBLOCK)}


class Dialler:
    """Tries many ports together without a thread for each: :meth:`dial` starts one, and :meth:`listen` gives what
    came of those that are done. Not for sharing between threads."""

    def __init__(self, timeout: float = 1.5):
        self.timeout = timeout
        self._sel = selectors.DefaultSelector()
        self._out: dict[socket.socket, tuple[str, int, str, float]] = {}
        self._on: dict[str, int] = {}
        self._done: list[Reply] = []

    @property
    def waiting(self) -> int:
        """How many haven't been heard from."""
        return len(self._out)

    def dial(self, address: str, port: int, proto: str = "tcp") -> bool:
        """Start on one port. False if too many are waiting already: listen, then try again.

        :raises HearthOSError: this computer won't give it a socket at all
        """
        if len(self._out) >= _AT_ONCE or self._on.get(address, 0) >= _ON_ONE:
            return False
        udp = proto == "udp"
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM)
        except OSError as e:
            if self._out:                                            # no room for more: some will be done soon
                return False
            raise HearthOSError(f"couldn't open a connection: {e.strerror or e}", cause=e) from e
        s.setblocking(False)
        started = time.perf_counter()
        got = s.connect_ex((address, port))
        if udp and got == 0:
            try:
                s.send(UDP_ASKS[port])
            except OSError as e:
                got = e.errno or errno.EIO
        if got not in _STARTED:
            s.close()
            self._done.append(Reply(address, self._result(port, proto, got, started)))
            return True
        self._out[s] = (address, port, proto, started)
        self._on[address] = self._on.get(address, 0) + 1
        self._sel.register(s, selectors.EVENT_READ if udp else selectors.EVENT_WRITE)
        return True

    @staticmethod
    def _result(port: int, proto: str, got: int, started: float) -> PortResult:
        ms = (time.perf_counter() - started) * 1000
        if got == 0:
            return PortResult(port, "open", ms, proto=proto)
        if got in _REFUSED:
            return PortResult(port, "closed", ms, proto=proto)
        return PortResult(port, "filtered", error=errno.errorcode.get(got, str(got)), proto=proto)

    def listen(self, wait: float) -> list[Reply]:
        """What came of those that are done, waiting up to ``wait`` seconds for something."""
        done, self._done = self._done, []
        if self._out:
            for key, _events in self._sel.select(0 if done else max(0.0, wait)):
                s: Any = key.fileobj
                address, port, proto, started = self._out[s]
                if proto == "udp":
                    try:
                        s.recv(65536)
                        got = 0
                    except BlockingIOError:                          # nothing after all
                        continue
                    except OSError as e:
                        got = e.errno or errno.EIO
                else:
                    got = s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                done.append(Reply(address, self._result(port, proto, got, started)))
                self._forget(s)
        elif not done and wait > 0:
            time.sleep(wait)
        late = time.perf_counter() - self.timeout
        for s in [s for s, out in self._out.items() if out[3] < late]:
            address, port, proto, _ = self._out[s]
            done.append(Reply(address, PortResult(port, "filtered", proto=proto)))
            self._forget(s)
        return done

    def _forget(self, s: socket.socket) -> None:
        address = self._out.pop(s)[0]
        self._on[address] -= 1
        self._sel.unregister(s)
        s.close()

    def close(self) -> None:
        """Let go of everything still waiting."""
        for s in list(self._out):
            self._forget(s)
        self._sel.close()


# --------------------------------------------------------------------- many ports
@dataclass
class DevicePorts:
    """What came of trying a device's ports: those that are ``open``, and the (protocol, port) pairs that were
    ``closed`` (refused) or ``silent`` (no answer)."""
    address: str
    open: list[PortResult] = field(default_factory=list)
    closed: set[tuple[str, int]] = field(default_factory=set)
    silent: set[tuple[str, int]] = field(default_factory=set)

    @property
    def refused(self) -> int:
        """How many were closed."""
        return len(self.closed)

    @property
    def unanswered(self) -> int:
        """How many didn't answer."""
        return len(self.silent)

    @property
    def tried(self) -> int:
        """How many are settled."""
        return len(self.open) + len(self.closed) + len(self.silent)

    @property
    def there(self) -> bool:
        """Whether anything at all came back."""
        return bool(self.open or self.closed)

    def add(self, r: PortResult) -> None:
        """Take in one result."""
        if r.state == "open":
            self.open.append(r)
            self.open.sort(key=lambda x: (x.proto, x.port))
        else:
            (self.closed if r.state == "closed" else self.silent).add((r.proto, r.port))

    @property
    def remarks(self) -> list[str]:
        """What's worth knowing about the open ports, going by what usually listens there. That's a guess, not a
        fault found. A port that turned out to be something else is left out."""
        def is_that(r: PortResult) -> bool:                          # once asked, only if it's what's usually there
            return r.found is None or not r.found.service or r.found.service == r.service or r.port in (139, 2049, 2375, 5985)
        return [f"port {r.port} ({r.service}): {RISKY[r.port]}" for r in self.open
                if r.proto == "tcp" and r.port in RISKY and is_that(r)]

    def to_dict(self) -> dict[str, Any]:
        def spec(those: set[tuple[str, int]]) -> str:
            return Ports(tuple(p for proto, p in those if proto == "tcp"), tuple(p for proto, p in those if proto == "udp")).text
        return {"open": [r.to_dict() for r in self.open], "closed": self.refused, "filtered": self.unanswered,
                "closed_ports": spec(self.closed), "silent_ports": spec(self.silent)}

    def _copy(self) -> "DevicePorts":
        return DevicePorts(self.address, list(self.open), set(self.closed), set(self.silent))


class PortScanner(Paced):
    """Tries ``ports`` on every one of ``addresses``. :meth:`run` does it and gives a :class:`DevicePorts` for each
    address; ``start`` does it in the background, where :meth:`so_far` is what's found.

    :param addresses: IPv4 addresses
    :param ports: from :func:`parse_spec`
    :param dialler: what to ask through (tests pass a pretend one)
    :param identify: finds out what's on each open TCP port afterwards, such as
        :func:`hearthglyph.bench.services.identify` (nothing does, unless you say)
    :param look_up: is given each device's open ports after that, to add what's published about them, such as
        :meth:`hearthglyph.bench.weaknesses.WeaknessList.check`
    """

    def __init__(self, addresses: Sequence[str], ports: Ports, pace: float = 100, timeout: float = 1.5,
                 dialler: Asker | None = None, on_change: Callable[[], None] | None = None,
                 identify: "Callable[..., Service] | None" = None,
                 look_up: "Callable[[Sequence[PortResult]], None] | None" = None):
        super().__init__(pace, timeout, on_change)
        self.addresses = list(dict.fromkeys(addresses))
        self.ports = ports
        self.total = len(self.addresses) * (len(ports.tcp) + len(ports.udp))
        if not self.total:
            raise HearthValueError("nothing to scan")
        if self.total > MAX_QUESTIONS:
            raise HearthValueError(f"that's {self.total:,} questions: at most {MAX_QUESTIONS:,} at once",
                                   hint="fewer devices, or fewer ports")
        self.found = {a: DevicePorts(a) for a in self.addresses}
        self.finished = False
        self._dialler = dialler
        self._identify, self._look_up = identify, look_up

    @property
    def seconds(self) -> float:
        """About how long it takes at this pace, if most ports answer or refuse. A device that ignores them takes longer."""
        return self.total / self.pace + self.timeout

    def so_far(self) -> dict[str, DevicePorts]:
        """A copy of what's been found, safe to read while it runs."""
        with self._lock:
            return {a: d._copy() for a, d in self.found.items()}

    def run(self) -> dict[str, DevicePorts]:
        """Try them all, and give what was found."""
        dialler = self._dialler if self._dialler is not None else Dialler(self.timeout)
        many = f"{len(self.addresses)} devices" if len(self.addresses) > 1 else self.addresses[0]
        self.doing = f"trying the ports of {many}"
        self._changed()

        def hear(wait: float) -> None:
            replies = dialler.listen(wait)
            if replies:
                with self._lock:
                    for r in replies:
                        self.found[r.address].add(r.result)
                self._changed()

        def asks() -> Iterable[Callable[[], Any]]:                   # port by port, so no device gets it all at once
            for proto, ports in (("tcp", self.ports.tcp), ("udp", self.ports.udp)):
                for port in ports:
                    for a in self.addresses:
                        yield lambda a=a, port=port, proto=proto: dialler.dial(a, port, proto)

        def each(n: int) -> None:
            self.progress = (0.98 if self._identify is None else 0.7) * n / self.total
        try:
            self._ask_all(asks(), hear, each)
            hear(0)
            while dialler.waiting and not self._stop.is_set():
                hear(0.1)
        finally:
            dialler.close()
        if self._identify is not None:
            self._whats_there(self._identify)
        if self._look_up is not None:
            for d in self.so_far().values():
                self._look_up(d.open)
        self.finished = not self._stop.is_set()
        self.doing, self.progress = "done" if self.finished else "stopped", 1.0
        self._changed()
        return self.found


    def _whats_there(self, identify: "Callable[..., Service]") -> None:
        """Find out what's on each open TCP port, a few devices at a time and never all of one device's at once."""
        todo = [(d.address, r) for d in self.found.values() for r in d.open if r.proto == "tcp"]
        if not todo or self._stop.is_set():
            return
        self.doing, self.progress = "asking what's running", 0.7
        self._changed()
        places = {a: threading.Semaphore(4) for a in self.found}

        def ask(address: str, r: PortResult) -> None:
            with places[address]:
                found = identify(address, r.port, turn=self._turn)
            with self._lock:
                r.found = found
        pool = ThreadPoolExecutor(16, thread_name_prefix="services")
        try:
            jobs = [pool.submit(ask, a, r) for a, r in todo]
            for n, job in enumerate(as_completed(jobs), 1):
                if job.exception() is not None and not isinstance(job.exception(), CancelledError):
                    raise job.exception()                            # type: ignore[misc]
                self.progress = 0.7 + 0.28 * n / len(todo)
                self._changed()
        finally:
            pool.shutdown(wait=False, cancel_futures=True)


def scan_ports(addresses: Sequence[str], ports: "Ports | str" = Ports(COMMON), pace: float = 100, timeout: float = 1.5,
               dialler: Asker | None = None, identify: "Callable[..., Service] | None" = None) -> dict[str, DevicePorts]:
    """Try ports on each address (:func:`parse_spec` says how to write them), and give what came of it. Pass
    :func:`hearthglyph.bench.services.identify` as ``identify`` to learn what's running on the open ones. Only scan what's yours, or that you have permission to.

    :raises HearthValueError: a port can't be read, or it's too many at once
    """
    return PortScanner(addresses, parse_spec(ports) if isinstance(ports, str) else ports, pace, timeout, dialler,
                       identify=identify).run()
