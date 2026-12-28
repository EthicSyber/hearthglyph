"""Live capture on Windows, through the Npcap driver (https://npcap.com). Windows has no way of its own to
read packets off a network, so Npcap has to be installed first; Wireshark's installer offers it too.
:func:`~hearthglyph.bench.capture.capture` uses this by itself.

::

    for d in Npcap.load().devices():
        print(d.label, d.addresses, d.description)

Npcap is libpcap underneath, so :class:`Npcap` works with that as well (``Npcap(ctypes.CDLL("libpcap.so.1"))``).
"""
from __future__ import annotations

import ctypes
import os
import socket
import struct
import sys
import time
from ctypes import POINTER, byref, c_char_p, c_int, c_long, c_uint, c_uint32, c_void_p
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .bpf import compile_filter
from .capture import _WAITING_ROOM, CaptureError
from .filters import Filter
from .pcap import Packet

__all__ = ["Npcap", "NpcapDevice", "NpcapSource"]

_NEEDED = "live capture on Windows needs the Npcap driver"
_WHERE = "install it from https://npcap.com and try again"
_DLT_TO_LINKTYPE = {12: 101, 14: 101}
_LOOPBACK, _UP, _CONNECTION, _DISCONNECTED = 1, 2, 0x30, 0x20
#: What a device can't be opened for, by libpcap's number
_PROBLEMS = {-8: "that needs administrator rights", -9: "that interface isn't up", -5: "there's no such interface",
             -11: "that needs administrator rights", -13: "that interface can't be captured on"}


class _Address(ctypes.Structure):
    pass


_Address._fields_ = [("next", POINTER(_Address)), ("addr", c_void_p), ("netmask", c_void_p), ("broad", c_void_p),
                     ("dest", c_void_p)]


class _Device(ctypes.Structure):
    pass


_Device._fields_ = [("next", POINTER(_Device)), ("name", c_char_p), ("description", c_char_p),
                    ("addresses", POINTER(_Address)), ("flags", c_uint32)]


class _Header(ctypes.Structure):                     # its times are C longs: 32 bits on Windows, whatever the Python
    _fields_ = [("sec", c_long), ("usec", c_long), ("caplen", c_uint32), ("length", c_uint32)]


class _Program(ctypes.Structure):
    _fields_ = [("length", c_uint), ("steps", c_void_p)]


class _Stats(ctypes.Structure):                      # Windows has three more than libpcap elsewhere
    _fields_ = [("received", c_uint), ("dropped", c_uint), ("interface", c_uint), ("more", c_uint * 3)]


_Handler = ctypes.CFUNCTYPE(None, c_void_p, POINTER(_Header), c_void_p)


@dataclass
class NpcapDevice:
    """An interface Npcap can capture on: ``name`` is what Npcap calls it, ``label`` what Windows does."""
    name: str
    label: str
    description: str = ""
    addresses: list[str] = field(default_factory=list)
    up: bool = True
    loopback: bool = False


def _address(at: int | None) -> str:
    """The IP address in a C ``sockaddr``."""
    if not at:
        return ""
    kind = struct.unpack("=H", ctypes.string_at(at, 2))[0]
    if kind == socket.AF_INET:
        return socket.inet_ntop(socket.AF_INET, ctypes.string_at(at + 4, 4))
    if kind == socket.AF_INET6:
        return socket.inet_ntop(socket.AF_INET6, ctypes.string_at(at + 8, 16))
    return ""


def _windows_name(device: str) -> str:
    """What Windows calls a device in its network settings, such as ``Wi-Fi``."""
    if sys.platform != "win32" or "{" not in device:
        return ""
    import winreg
    key = (r"SYSTEM\CurrentControlSet\Control\Network\{4D36E972-E325-11CE-BFC1-08002BE10318}"
           "\\" + device[device.index("{"):] + r"\Connection")
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            return str(winreg.QueryValueEx(k, "Name")[0])
    except OSError:
        return ""


class Npcap:
    """Npcap's library, loaded (:meth:`load`), and what can be asked of it."""
    _loaded: "Npcap | None" = None

    def __init__(self, dll: Any):
        self.dll = dll
        text, handle = c_char_p, c_void_p
        for name, gives, takes in (
                ("pcap_findalldevs", c_int, [POINTER(POINTER(_Device)), text]),
                ("pcap_freealldevs", None, [POINTER(_Device)]),
                ("pcap_create", handle, [text, text]), ("pcap_activate", c_int, [handle]),
                ("pcap_set_snaplen", c_int, [handle, c_int]), ("pcap_set_timeout", c_int, [handle, c_int]),
                ("pcap_set_promisc", c_int, [handle, c_int]), ("pcap_set_buffer_size", c_int, [handle, c_int]),
                ("pcap_datalink", c_int, [handle]), ("pcap_setfilter", c_int, [handle, POINTER(_Program)]),
                ("pcap_dispatch", c_int, [handle, c_int, _Handler, c_void_p]),
                ("pcap_stats", c_int, [handle, POINTER(_Stats)]), ("pcap_geterr", text, [handle]),
                ("pcap_close", None, [handle])):
            f = getattr(dll, name)
            f.restype, f.argtypes = gives, takes
        try:                                         # its text as UTF-8; versions before 1.10 can't say
            dll.pcap_init.argtypes, dll.pcap_init.restype = [c_uint, text], c_int
            dll.pcap_init(1, ctypes.create_string_buffer(256))
        except AttributeError:
            pass

    @classmethod
    def load(cls) -> "Npcap":
        """Npcap, or a :class:`~hearthglyph.bench.capture.CaptureError` saying how to get it."""
        if cls._loaded is None:
            if sys.platform != "win32":
                raise CaptureError("Npcap is for Windows")
            system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
            for path in (system / "Npcap" / "wpcap.dll", system / "wpcap.dll"):      # the second: its WinPcap mode
                if path.exists():
                    try:                             # by its whole path, so the library beside it is found too
                        cls._loaded = cls(ctypes.CDLL(str(path)))
                        break
                    except (OSError, AttributeError):
                        continue
            else:
                raise CaptureError(_NEEDED, hint=_WHERE)
        return cls._loaded

    def devices(self) -> list[NpcapDevice]:
        """What it can capture on."""
        first, error = POINTER(_Device)(), ctypes.create_string_buffer(256)
        if self.dll.pcap_findalldevs(byref(first), error) != 0:
            raise CaptureError(f"couldn't list the interfaces: {_text(error.value)}")
        out: list[NpcapDevice] = []
        at = first
        while at:
            d = at.contents
            name, about = _text(d.name), _text(d.description)
            found, a = [], d.addresses
            while a:
                found.append(_address(a.contents.addr))
                a = a.contents.next
            loop = bool(d.flags & _LOOPBACK)
            label = _windows_name(name) or ("loopback" if name.endswith("NPF_Loopback") else "") or (about if "{" in name else name)
            out.append(NpcapDevice(name, label, about, [x for x in found if x],
                                   bool(d.flags & _UP) and d.flags & _CONNECTION != _DISCONNECTED, loop))
            at = d.next
        self.dll.pcap_freealldevs(first)
        return out

    def find(self, name: str) -> NpcapDevice:
        """The device with a name: Windows' own, Npcap's, one of its addresses, or part of its description."""
        devices = self.devices()
        if not devices:
            raise CaptureError("Npcap found no interfaces", hint="it may be stopped (net start npcap, as administrator), "
                               "or installed for administrators only: then open the terminal as administrator")
        low = name.lower()
        for same in (lambda d: low in (d.label.lower(), d.name.lower()), lambda d: low in d.addresses,
                     lambda d: low in d.description.lower()):
            found = [d for d in devices if same(d)]
            if len(found) == 1 or found and same(found[0]) and low == found[0].label.lower():
                return found[0]
            if found:
                raise CaptureError(f"more than one interface matches {name}", hint="they are: " + ", ".join(d.label for d in found))
        raise CaptureError(f"there's no interface called {name}", hint="these exist: " + ", ".join(d.label for d in devices))


def _text(raw: bytes | None) -> str:
    from .sockets import printable
    return printable(raw or b"").replace("\n", " ").strip()


class NpcapSource:
    """Packets from one device, as :mod:`hearthglyph.bench.capture` reads them."""

    def __init__(self, npcap: Npcap, device: NpcapDevice, flt: Filter):
        self.dll = npcap.dll
        error = ctypes.create_string_buffer(256)
        self.handle = self.dll.pcap_create(device.name.encode("utf-8"), error)
        if not self.handle:
            raise CaptureError(f"couldn't open {device.label}: {_text(error.value)}")
        for option, value in (("snaplen", 262144), ("promisc", 0), ("timeout", 100), ("buffer_size", _WAITING_ROOM)):
            getattr(self.dll, f"pcap_set_{option}")(self.handle, value)
        code = self.dll.pcap_activate(self.handle)
        if code < 0:                                 # above 0 is only a warning
            why = _PROBLEMS.get(code) or _text(self.dll.pcap_geterr(self.handle)) or f"error {code}"
            self.close()
            raise CaptureError(f"couldn't capture on {device.label}: {why}",
                               hint="open the terminal as administrator" if code in (-8, -11) and sys.platform == "win32" else None)
        link = self.dll.pcap_datalink(self.handle)
        self.linktype = _DLT_TO_LINKTYPE.get(link, link)
        self.names = [device.label]
        self.in_kernel = False
        prog = compile_filter(flt, self.linktype)
        if prog is not None:
            steps = ctypes.create_string_buffer(prog.to_bytes())     # has to last until the call returns
            self.in_kernel = self.dll.pcap_setfilter(self.handle, byref(_Program(len(prog), ctypes.addressof(steps)))) == 0
        self._got: list[Packet] = []
        self._each = _Handler(self._add)             # kept: the library holds only its address
        self._missed = 0

    def _add(self, _user: Any, header: Any, data: int) -> None:
        h = header.contents
        self._got.append(Packet(h.sec + h.usec / 1e6, ctypes.string_at(data, h.caplen) if h.caplen else b"", self.linktype, h.length))

    def read(self, timeout: float) -> list[Packet]:
        """What has come in; waits about a tenth of a second for something to."""
        started = time.monotonic()
        n = self.dll.pcap_dispatch(self.handle, -1, self._each, None)
        if n < 0:
            raise CaptureError(f"the capture stopped: {_text(self.dll.pcap_geterr(self.handle)) or 'the interface went away'}")
        if not self._got and time.monotonic() - started < 0.001:     # it didn't wait, so don't spin
            time.sleep(min(timeout, 0.01))
        got, self._got = self._got, []
        return got

    def dropped(self) -> int:
        """How many packets have been missed so far."""
        s = _Stats()
        if self.handle and self.dll.pcap_stats(self.handle, byref(s)) == 0:
            self._missed = s.dropped
        return self._missed

    def close(self) -> None:
        if self.handle:
            self.dll.pcap_close(self.handle)
            self.handle = None
