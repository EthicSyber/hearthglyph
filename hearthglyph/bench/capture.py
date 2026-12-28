"""Live packet capture, in pure Python: packets read straight off a network interface, on Linux
(a raw packet socket), macOS (a ``/dev/bpf`` device) and Windows (through the Npcap driver, which has to be
installed: see :mod:`hearthglyph.bench.npcap`). Linux and macOS need administrator rights (run with ``sudo``).

::

    for p in capture("en0", filter="port 53", count=20):
        print(p.t, len(p.data))

    cap = Capturer("en0", filter="host 192.168.1.10 and tcp", write="out.pcap")
    cap.start()                      # in the background; cap.summary.result() is the capture so far
    ...
    cap.stop()

    Capturer("en0,lo0", write="day.pcap", rotate="100MB", keep=10)       # two interfaces, ten files at most

The filter runs in the kernel, so packets it drops cost next to nothing (when that can't be done, it's done
here instead). The filter language (addresses, networks, ports, sizes, TCP flags, brackets) is described in
:mod:`hearthglyph.bench.filters`.
"""
from __future__ import annotations

import ctypes
import os
import queue
import select
import socket
import struct
import sys
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Callable, Iterator, Protocol, Sequence

from ..errors import HearthOSError, HearthValueError
from .bpf import compile_filter
from .filters import Filter, parse_filter
from .pcap import Packet, PcapngWriter, PcapWriter, RotatingWriter, Summarizer, decode, parse_rotate

if TYPE_CHECKING:
    from .dissect import Protocol as Protocol_

__all__ = ["CaptureError", "Filter", "parse_filter", "interfaces", "capture", "Capturer", "parse_bpf_buffer",
           "can_capture"]


class CaptureError(HearthOSError):
    """Capture couldn't start: no permission, no such interface, or a system that can't."""


# --------------------------------------------------------------- interfaces
def interfaces() -> list[str]:
    """This computer's network interfaces, by name. On Windows they're the ones Npcap can capture on, if it's there."""
    if sys.platform == "win32":
        from .npcap import Npcap
        try:
            return [d.label for d in Npcap.load().devices()]
        except CaptureError:
            pass
    try:
        return [name for _i, name in socket.if_nameindex()]
    except (OSError, AttributeError):
        return []


def can_capture() -> tuple[bool, str]:
    """Whether live capture can work here: ``(True, "")`` or ``(False, why)``."""
    if sys.platform == "win32":
        from .npcap import Npcap
        try:
            Npcap.load()
        except CaptureError as e:
            return False, f"{e.message}: {e.hint}"
        return True, ""
    if sys.platform.startswith("linux") or sys.platform == "darwin" or "bsd" in sys.platform:
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            return False, "live capture needs administrator rights: run it with sudo"
        return True, ""
    return False, f"live capture isn't supported on {sys.platform}"


# ------------------------------------------------------------------- Linux
_SO_ATTACH_FILTER, _SO_RCVBUFFORCE = 26, 33
_SOL_PACKET, _PACKET_STATISTICS = 263, 6
_WAITING_ROOM = 16 * 1024 * 1024         # for packets that come faster than they can be read


def _attach(s: socket.socket, flt: Filter, linktype: int) -> bool:
    """Have Linux run the filter on what a socket receives; False if it can't."""
    prog = compile_filter(flt, linktype)
    if prog is None:
        return False
    code = ctypes.create_string_buffer(prog.to_bytes())              # has to last until the call returns
    try:
        s.setsockopt(socket.SOL_SOCKET, _SO_ATTACH_FILTER, struct.pack("@HP", len(prog), ctypes.addressof(code)))
    except OSError:
        return False
    return True


class _LinuxSource:
    def __init__(self, iface: str, flt: Filter):
        every = 0x0003                               # every protocol
        try:                                         # for one interface, it hears nothing until it's bound to it
            self.s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(every) if iface == "any" else 0)
        except PermissionError:
            raise CaptureError("capturing needs administrator rights", hint="run it with sudo") from None
        except OSError as e:
            raise CaptureError(f"couldn't open a capture socket: {e.strerror or e}") from None
        self.linktype = 1
        self.names = [] if iface == "any" else [iface]
        self._missed = 0
        self.in_kernel = _attach(self.s, flt, self.linktype)
        for option in (_SO_RCVBUFFORCE, socket.SO_RCVBUF):           # past the system's limit, if it's allowed
            try:
                self.s.setsockopt(socket.SOL_SOCKET, option, _WAITING_ROOM)
                break
            except OSError:
                continue
        try:
            if iface != "any":
                self.s.bind((iface, every))
        except OSError:
            self.s.close()
            raise CaptureError(f"there's no interface called {iface}",
                               hint="these exist: " + ", ".join(interfaces())) from None

    def read(self, timeout: float) -> list[Packet]:
        r, _w, _x = select.select([self.s], [], [], timeout)
        if not r:
            return []
        data, addr = self.s.recvfrom(262144)
        if len(addr) > 2 and addr[2] == socket.PACKET_OUTGOING and addr[0] == "lo":
            return []                                # loopback shows each packet twice: keep the incoming one
        if addr[0] not in self.names:                # capturing on all of them: they're met as they speak
            self.names.append(addr[0])
        return [Packet(time.time(), data, self.linktype, len(data), self.names.index(addr[0]))]

    def dropped(self) -> int:
        """How many packets have been missed so far."""
        try:                                         # the kernel starts again from nothing each time it's asked
            self._missed += struct.unpack("II", self.s.getsockopt(_SOL_PACKET, _PACKET_STATISTICS, 8))[1]
        except OSError:
            pass
        return self._missed

    def close(self) -> None:
        self.s.close()


# ------------------------------------------------------------------- macOS
_BIOCGBLEN = 0x40044266
_BIOCSBLEN = 0xC0044266
_BIOCSETIF = 0x8020426C
_BIOCIMMEDIATE = 0x80044270
_BIOCGDLT = 0x4004426A
_BIOCSETF = 0x80104267
_BIOCGSTATS = 0x4008426F
_DLT_TO_LINKTYPE = {0: 0, 1: 1, 12: 101, 108: 108}


def parse_bpf_buffer(buf: bytes, linktype: int) -> list[Packet]:
    """Packets in a buffer read from a BSD/macOS ``/dev/bpf`` device: each starts with a
    ``bpf_hdr`` (seconds and microseconds as 32-bit numbers, captured and original lengths, header
    length), and the next one starts at a 4-byte boundary."""
    out = []
    i = 0
    while i + 18 <= len(buf):
        sec, usec, caplen, datalen, hdrlen = struct.unpack_from("=IIIIH", buf, i)
        if hdrlen < 18 or caplen > len(buf) - i - hdrlen:
            break
        start = i + hdrlen
        out.append(Packet(sec + usec / 1e6, bytes(buf[start:start + caplen]), linktype, datalen))
        i += (hdrlen + caplen + 3) & ~3
    return out


class _BpfSource:
    def __init__(self, iface: str, flt: Filter):
        import fcntl
        fd = -1
        for n in range(256):
            try:
                fd = os.open(f"/dev/bpf{n}", os.O_RDONLY)
                break
            except PermissionError:
                raise CaptureError("capturing needs administrator rights", hint="run it with sudo") from None
            except OSError:
                continue
        if fd < 0:
            raise CaptureError("couldn't open a /dev/bpf device (all busy?)")
        self.fd = fd
        try:
            for size in (1 << 19, 1 << 18, 1 << 17, 1 << 16):        # a few kB to start with: a burst fills it
                try:
                    fcntl.ioctl(fd, _BIOCSBLEN, struct.pack("I", size))
                    break
                except OSError:
                    continue
            blen = struct.unpack("I", fcntl.ioctl(fd, _BIOCGBLEN, struct.pack("I", 0)))[0]
            ifreq = struct.pack("16s16x", iface.encode())
            try:
                fcntl.ioctl(fd, _BIOCSETIF, ifreq)
            except OSError:
                raise CaptureError(f"there's no interface called {iface}",
                                   hint="these exist: " + ", ".join(interfaces())) from None
            fcntl.ioctl(fd, _BIOCIMMEDIATE, struct.pack("I", 1))
            dlt = struct.unpack("I", fcntl.ioctl(fd, _BIOCGDLT, struct.pack("I", 0)))[0]
        except CaptureError:
            os.close(fd)
            raise
        except OSError as e:
            os.close(fd)
            raise CaptureError(f"couldn't set up the capture: {e.strerror or e}") from None
        self.blen = blen
        self.names = [iface]
        self.linktype = _DLT_TO_LINKTYPE.get(dlt, dlt)
        self.in_kernel = False
        prog = compile_filter(flt, self.linktype)
        if prog is not None:
            code = ctypes.create_string_buffer(prog.to_bytes())      # has to last until the call returns
            try:                                     # this also throws away what's come in so far
                fcntl.ioctl(fd, _BIOCSETF, struct.pack("@IP", len(prog), ctypes.addressof(code)))
                self.in_kernel = True
            except OSError:                          # too long for this kernel: done here instead
                pass

    def read(self, timeout: float) -> list[Packet]:
        r, _w, _x = select.select([self.fd], [], [], timeout)
        if not r:
            return []
        return parse_bpf_buffer(os.read(self.fd, self.blen), self.linktype)

    def dropped(self) -> int:
        """How many packets have been missed so far."""
        import fcntl
        try:
            return struct.unpack("II", fcntl.ioctl(self.fd, _BIOCGSTATS, bytes(8)))[1]
        except OSError:
            return 0

    def close(self) -> None:
        os.close(self.fd)


class _Source(Protocol):
    """Where packets come from."""
    in_kernel: bool
    names: list[str]                                 # its interfaces, in the order packets number them

    def read(self, timeout: float) -> list[Packet]: ...
    def dropped(self) -> int: ...
    def close(self) -> None: ...


class _Several:
    """Several interfaces at once: each read in its own thread, and their packets put in order of time."""
    ROOM = 200_000                                   # packets waiting to be dealt with

    def __init__(self, sources: list[tuple[str, _Source]]):
        self.names = [name for name, _s in sources]
        self.in_kernel = all(s.in_kernel for _n, s in sources)
        self._waiting: queue.Queue[Packet | CaptureError] = queue.Queue(self.ROOM)
        self._missed = [0] * len(sources)
        self._late = [0] * len(sources)              # read, but there was no room for them
        self._left = len(sources)
        self._stop = False
        self._threads = [threading.Thread(target=self._run, args=(i, s), daemon=True, name=f"capture {name}")
                         for i, (name, s) in enumerate(sources)]
        for t in self._threads:
            t.start()

    def _run(self, i: int, src: _Source) -> None:
        asked = time.monotonic()
        try:
            while not self._stop:
                for p in src.read(0.2):
                    try:
                        self._waiting.put_nowait(replace(p, interface=i))
                    except queue.Full:
                        self._late[i] += 1
                if time.monotonic() - asked > 0.5:
                    self._missed[i], asked = src.dropped(), time.monotonic()
        except (CaptureError, OSError) as e:
            self._waiting.put(e if isinstance(e, CaptureError) else CaptureError(f"{self.names[i]} stopped: {e.strerror or e}"), timeout=5)
        finally:
            self._missed[i] = src.dropped()
            src.close()

    def read(self, timeout: float) -> list[Packet]:
        got: list[Packet] = []
        try:
            x = self._waiting.get(timeout=max(0.001, timeout))
            time.sleep(0.01)                         # for the others to say what they have from the same moment
            while True:
                if isinstance(x, CaptureError):      # one gone, such as a VPN: the rest carry on
                    self._left -= 1
                    if not self._left:
                        raise x
                else:
                    got.append(x)
                if len(got) >= 5000:
                    break
                x = self._waiting.get_nowait()
        except queue.Empty:
            pass
        return sorted(got, key=lambda p: p.t)

    def dropped(self) -> int:
        return sum(self._missed) + sum(self._late)

    def close(self) -> None:
        self._stop = True
        for t in self._threads:
            t.join(1.0)


def _named(iface: str | Sequence[str]) -> list[str]:
    """The interfaces asked for, by name."""
    if not isinstance(iface, str):
        return list(dict.fromkeys(iface))
    if "," in iface and iface in interfaces():       # Windows lets a name have a comma in it
        return [iface]
    return list(dict.fromkeys(x.strip() for x in iface.split(",") if x.strip()))


def _source(iface: str | Sequence[str], flt: Filter) -> _Source:
    names = _named(iface)
    if not names:
        raise CaptureError("name the interface to capture on", hint="these exist: " + ", ".join(interfaces()))
    everything = "any" in names
    if sys.platform.startswith("linux"):
        def one(name: str) -> _Source:
            return _LinuxSource(name, flt)
        if everything:
            return one("any")
    elif sys.platform == "win32":
        from .npcap import Npcap, NpcapSource
        npcap = Npcap.load()
        if everything:
            names = [d.name for d in npcap.devices() if d.up and (d.addresses or d.loopback)]

        def one(name: str) -> _Source:
            return NpcapSource(npcap, npcap.find(name), flt)
    else:
        if everything:
            names = interfaces()

        def one(name: str) -> _Source:
            return _BpfSource(name, flt)
    if len(names) == 1:
        return one(names[0])
    opened: list[tuple[str, _Source]] = []
    problem: CaptureError | None = None
    for name in names:
        try:
            src = one(name)
            opened.append((src.names[0], src))
        except CaptureError as e:                    # of everything, some are off; of those named, all are wanted
            problem = e
            if not everything or "administrator" in e.message:
                break
    if not opened or problem is not None and not everything:
        for _name, src in opened:
            src.close()
        raise problem or CaptureError("there's nothing to capture on")
    return _Several(opened)


# ----------------------------------------------------------------- capturing
def capture(iface: str | Sequence[str], filter: str | Filter = "", count: int | None = None, seconds: float | None = None,
            stop: Callable[[], bool] | None = None) -> Iterator[Packet]:
    """Packets from ``iface`` as they arrive (several: a list, or names with commas between; ``any``: every
    interface), those the ``filter`` keeps, until ``count`` packets or ``seconds`` have gone by, or ``stop()`` says so.

    :raises CaptureError: it can't capture there (rights, interface, system)
    :raises HearthValueError: the filter can't be read
    """
    flt = filter if isinstance(filter, Filter) else parse_filter(filter)
    yield from _packets(_source(iface, flt.loose()), flt, count, seconds, stop)


def _packets(src: _Source, flt: Filter, count: int | None, seconds: float | None,
             stop: Callable[[], bool] | None, missed: Callable[[int], None] | None = None) -> Iterator[Packet]:
    end = time.monotonic() + seconds if seconds else None
    n = 0
    if flt.protocols:                                # it looks inside messages, so they have to be read
        from .dissect import Dissector
        reader = Dissector(flt.protocols)
    else:
        reader = None
    asked = time.monotonic()
    try:
        while True:
            if missed is not None and time.monotonic() - asked > 1:
                missed(src.dropped())
                asked = time.monotonic()
            if stop is not None and stop():
                return
            left = 0.2 if end is None else max(0.0, min(0.2, end - time.monotonic()))
            if end is not None and left <= 0:
                return
            for p in src.read(left):
                if flt:                              # the kernel lets through what it isn't sure of
                    d = decode(p)
                    if reader is not None and d.piece is None:
                        d.messages = reader.add(d)
                    if not flt(d):
                        continue
                yield p
                n += 1
                if count is not None and n >= count:
                    return
    finally:
        if missed is not None:
            missed(src.dropped())
        src.close()


class Capturer:
    """A capture running in the background, summed up as it goes (:attr:`summary`, a
    :class:`~hearthglyph.bench.pcap.Summarizer`) and written to ``write`` if given: a ``.pcap`` file, or pcapng when its name ends in
    ``.pcapng`` or there are several interfaces.

    :param iface: an interface, several (a list, or names with commas between), or ``any``
    :param protocols: described protocols to look for as well as the built-in ones, or their files. A filter on
        what's in their messages counts only the packets it keeps, but the file gets all it had to look at
    :param rotate: start a new file every so often: ``"100MB"``, ``"1h"``, or ``"100MB,1h"`` for whichever is first
    :param keep: with ``rotate``, how many files to keep: the oldest of this capture's are deleted
    :param on_packet: called (from the capturing thread) after each packet

    Once started, ``in_kernel`` says whether the kernel is running the filter.
    ``files`` lists what's been written, the newest last.
    """

    def __init__(self, iface: str | Sequence[str], filter: str | Filter = "", write: str | None = None, count: int | None = None,
                 seconds: float | None = None, on_packet: Callable[[], None] | None = None,
                 rotate: str = "", keep: int | None = None, protocols: Sequence[Protocol_ | str] = ()):
        self._asked = iface
        iface = iface if isinstance(iface, str) else ", ".join(iface)
        self.iface, self.count, self.seconds = iface, count, seconds
        from .dissect import with_built_in
        known = with_built_in(protocols)
        self.filter = filter if isinstance(filter, Filter) else parse_filter(filter, protocols=known)
        self._loose = self.filter.loose()
        inside = self._loose is not self.filter
        self.write_path = write
        self.on_packet = on_packet
        self.summary = Summarizer(f"live on {iface}", filter=self.filter if inside else "", protocols=known)
        self.error: str | None = None
        self.running = False
        self.in_kernel = False
        self.started = 0.0
        self._stop = False
        self._limits = parse_rotate(rotate) if rotate else None
        if keep is not None and (self._limits is None or keep < 1):
            raise HearthValueError("keep is a number of files, 1 or more, and goes with rotate")
        if self._limits and not write:
            raise HearthValueError("rotate needs a file to write to")
        self._keep = keep
        self._writer: PcapWriter | PcapngWriter | RotatingWriter | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "Capturer":
        """Start capturing. Errors that stop it at once (rights, interface) are raised here."""
        src = _source(self._asked, self._loose)
        self.summary.cap.interfaces = src.names
        self.in_kernel = src.in_kernel
        self.running, self._stop, self.started = True, False, time.time()
        self._thread = threading.Thread(target=self._run, args=(src,), daemon=True, name=f"capture {self.iface}")
        self._thread.start()
        return self

    def _run(self, src: _Source) -> None:
        try:
            inside = self._loose is not self.filter
            for p in _packets(src, self._loose, None if inside else self.count, self.seconds, lambda: self._stop, self._missed):
                self.summary.add(p)
                if self.write_path:
                    if self._writer is None:
                        self._writer = self._open(src, p.linktype)
                    self._writer.write(p)
                if self.on_packet is not None:
                    try:
                        self.on_packet()
                    except Exception:                       # noqa: BLE001 - a screen gone away
                        pass
                if inside and self.count is not None and self.summary.cap.count >= self.count:
                    break
        except Exception as e:                              # noqa: BLE001 - shown on screen
            self.error = getattr(e, "message", None) or str(e)
        finally:
            if self._writer is not None:
                self._writer.close()
            self.running = False
            if self.on_packet is not None:
                try:
                    self.on_packet()
                except Exception:                           # noqa: BLE001
                    pass

    def _open(self, src: _Source, linktype: int) -> PcapWriter | PcapngWriter | RotatingWriter:
        def make(path: str) -> PcapWriter | PcapngWriter:
            if path.lower().endswith(".pcapng") or isinstance(src, _Several):    # the only kind that can hold several
                return PcapngWriter(path, src.names)
            return PcapWriter(path, linktype)
        assert self.write_path is not None
        return make(self.write_path) if self._limits is None else RotatingWriter(self.write_path, make, *self._limits, self._keep)

    @property
    def files(self) -> list[str]:
        """The files written so far."""
        w = self._writer
        return [] if w is None else [str(x) for x in w.files] if isinstance(w, RotatingWriter) else [str(w.path)]

    def _missed(self, n: int) -> None:
        self.summary.cap.dropped = n

    def stop(self, wait: float = 2.0) -> None:
        """Stop capturing (and finish the file)."""
        self._stop = True
        if self._thread is not None:
            self._thread.join(wait)
