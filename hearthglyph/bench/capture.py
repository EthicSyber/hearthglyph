"""Live packet capture, in pure Python: packets read straight off a network interface, on Linux
(a raw packet socket) and macOS (a ``/dev/bpf`` device). Both need administrator rights (run
with ``sudo``). Windows has no built-in way to do it (it needs the Npcap driver), so there it says so.

::

    for p in capture("en0", filter="port 53", count=20):
        print(p.t, len(p.data))

    cap = Capturer("en0", filter="host 192.168.1.10 and tcp", write="out.pcap")
    cap.start()                      # in the background; cap.summary.result() is the capture so far
    ...
    cap.stop()

The filter language (addresses, networks, ports, sizes, TCP flags, brackets) is described in
:mod:`hearthglyph.bench.filters`.
"""
from __future__ import annotations

import os
import select
import socket
import struct
import sys
import threading
import time
from typing import Callable, Iterator

from ..errors import HearthOSError
from .filters import Filter, parse_filter
from .pcap import Packet, PcapWriter, Summarizer, decode

__all__ = ["CaptureError", "Filter", "parse_filter", "interfaces", "capture", "Capturer", "parse_bpf_buffer",
           "can_capture"]


class CaptureError(HearthOSError):
    """Capture couldn't start: no permission, no such interface, or a system that can't."""


# --------------------------------------------------------------- interfaces
def interfaces() -> list[str]:
    """This computer's network interfaces, by name."""
    try:
        return [name for _i, name in socket.if_nameindex()]
    except (OSError, AttributeError):
        return []


def can_capture() -> tuple[bool, str]:
    """Whether live capture can work here: ``(True, "")`` or ``(False, why)``."""
    if sys.platform == "win32":
        return False, "live capture on Windows needs the Npcap driver; capture with Wireshark and open the file instead"
    if sys.platform.startswith("linux") or sys.platform == "darwin" or "bsd" in sys.platform:
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            return False, "live capture needs administrator rights: run it with sudo"
        return True, ""
    return False, f"live capture isn't supported on {sys.platform}"


# ------------------------------------------------------------------- Linux
class _LinuxSource:
    def __init__(self, iface: str):
        try:
            self.s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
        except PermissionError:
            raise CaptureError("capturing needs administrator rights", hint="run it with sudo") from None
        except OSError as e:
            raise CaptureError(f"couldn't open a capture socket: {e.strerror or e}") from None
        if iface and iface != "any":
            try:
                self.s.bind((iface, 0))
            except OSError:
                self.s.close()
                raise CaptureError(f"there's no interface called {iface}",
                                   hint="these exist: " + ", ".join(interfaces())) from None
        self.linktype = 1

    def read(self, timeout: float) -> list[Packet]:
        r, _w, _x = select.select([self.s], [], [], timeout)
        if not r:
            return []
        data, addr = self.s.recvfrom(262144)
        if len(addr) > 2 and addr[2] == socket.PACKET_OUTGOING and addr[0] == "lo":
            return []                                # loopback shows each packet twice: keep the incoming one
        return [Packet(time.time(), data, self.linktype, len(data))]

    def close(self) -> None:
        self.s.close()


# ------------------------------------------------------------------- macOS
_BIOCGBLEN = 0x40044266
_BIOCSETIF = 0x8020426C
_BIOCIMMEDIATE = 0x80044270
_BIOCGDLT = 0x4004426A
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
    def __init__(self, iface: str):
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
        self.linktype = _DLT_TO_LINKTYPE.get(dlt, dlt)

    def read(self, timeout: float) -> list[Packet]:
        r, _w, _x = select.select([self.fd], [], [], timeout)
        if not r:
            return []
        return parse_bpf_buffer(os.read(self.fd, self.blen), self.linktype)

    def close(self) -> None:
        os.close(self.fd)


def _source(iface: str):
    ok, why = can_capture()
    if not ok and sys.platform == "win32":
        raise CaptureError(why)
    if sys.platform.startswith("linux"):
        return _LinuxSource(iface)
    if not iface or iface == "any":
        raise CaptureError("on this system, name the interface to capture on", hint="like en0")
    return _BpfSource(iface)


# ----------------------------------------------------------------- capturing
def capture(iface: str, filter: str | Filter = "", count: int | None = None, seconds: float | None = None,
            stop: Callable[[], bool] | None = None) -> Iterator[Packet]:
    """Packets from ``iface`` (``any`` for every interface, on Linux) as they arrive, those the
    ``filter`` keeps, until ``count`` packets or ``seconds`` have gone by, or ``stop()`` says so.

    :raises CaptureError: it can't capture there (rights, interface, system)
    :raises HearthValueError: the filter can't be read
    """
    flt = filter if isinstance(filter, Filter) else parse_filter(filter)
    src = _source(iface)
    end = time.monotonic() + seconds if seconds else None
    n = 0
    try:
        while True:
            if stop is not None and stop():
                return
            left = 0.2 if end is None else max(0.0, min(0.2, end - time.monotonic()))
            if end is not None and left <= 0:
                return
            for p in src.read(left):
                if flt and not flt(decode(p)):
                    continue
                yield p
                n += 1
                if count is not None and n >= count:
                    return
    finally:
        src.close()


class Capturer:
    """A capture running in the background, summed up as it goes (:attr:`summary`, a
    :class:`~hearthglyph.bench.pcap.Summarizer`) and written to ``write`` (a ``.pcap`` file) if given.

    :param on_packet: called (from the capturing thread) after each packet
    """

    def __init__(self, iface: str, filter: str | Filter = "", write: str | None = None, count: int | None = None,
                 seconds: float | None = None, on_packet: Callable[[], None] | None = None):
        self.iface, self.count, self.seconds = iface, count, seconds
        self.filter = filter if isinstance(filter, Filter) else parse_filter(filter)
        self.write_path = write
        self.on_packet = on_packet
        self.summary = Summarizer(f"live on {iface}")
        self.error: str | None = None
        self.running = False
        self.started = 0.0
        self._stop = False
        self._writer: PcapWriter | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> "Capturer":
        """Start capturing. Errors that stop it at once (rights, interface) are raised here."""
        src = _source(self.iface)                       # fail now, not in the thread
        src.close()
        self.running, self._stop, self.started = True, False, time.time()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"capture {self.iface}")
        self._thread.start()
        return self

    def _run(self) -> None:
        try:
            for p in capture(self.iface, self.filter, self.count, self.seconds, stop=lambda: self._stop):
                self.summary.add(p)
                if self.write_path:
                    if self._writer is None:
                        self._writer = PcapWriter(self.write_path, p.linktype)
                    self._writer.write(p)
                if self.on_packet is not None:
                    try:
                        self.on_packet()
                    except Exception:                       # noqa: BLE001 - a screen gone away
                        pass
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

    def stop(self, wait: float = 2.0) -> None:
        """Stop capturing (and finish the file)."""
        self._stop = True
        if self._thread is not None:
            self._thread.join(wait)
