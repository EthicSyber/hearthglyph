"""Capturing on Windows (against a stand-in for Npcap, and libpcap itself where it's installed), on several
interfaces at once, and into one file after another."""
from __future__ import annotations

import ctypes
import ctypes.util
import importlib
import os
import socket
import struct
import sys
import time

import pytest

from hearthglyph.bench import capture as capture_module
from hearthglyph.bench import npcap as npcap_module
from hearthglyph.bench.capture import CaptureError, Capturer, _named, _Several, can_capture, capture, interfaces
from hearthglyph.bench.filters import parse_filter
from hearthglyph.bench.npcap import Npcap, NpcapDevice, NpcapSource, _Address, _Device
from hearthglyph.bench.pcap import (Packet, PcapngWriter, PcapWriter, RotatingWriter, build, parse_rotate, read,
                                    read_bytes)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from test_capture import _send_later, live

importlib.import_module("ssl")                       # before a test says this is Windows: it looks when it's first read

T0 = 1765900000.0
GUID = r"\Device\NPF_{11111111-2222-3333-4444-555555555555}"


def packet(t=0.0, size=10, port=53, link=1, interface=0) -> Packet:
    data = build("10.0.0.5", "10.0.0.6", "udp", 4000, port, b"x" * size)
    if link == 0:
        data = struct.pack("=I", 2) + data[14:]
    return Packet(T0 + t, data, link, len(data), interface)


# ------------------------------------------------------------- Npcap
def test_npcaps_structures_have_windows_sizes():
    assert ctypes.sizeof(npcap_module._Header) == 2 * ctypes.sizeof(ctypes.c_long) + 8       # 16 on Windows
    assert ctypes.sizeof(npcap_module._Stats) == 24                                          # room for Windows' extra ones


class Function:
    """Something that can be called and given types, like a function in a DLL."""
    def __init__(self, does):
        self.does = does

    def __call__(self, *args):
        return self.does(*args)


class FakeDll:
    """Npcap as this module sees it: real C structures, handed over by address."""
    def __init__(self, packets=(), link=1, activate=0):
        self.packets, self.link, self.activate = list(packets), link, activate
        self.set: dict[str, int] = {}
        self.closed = 0
        self.dead = False
        self._keep = []
        v4 = ctypes.create_string_buffer(struct.pack("=H", socket.AF_INET) + bytes(2) + bytes([192, 168, 1, 5]) + bytes(8))
        v6 = ctypes.create_string_buffer(struct.pack("=H", socket.AF_INET6) + bytes(6) + socket.inet_pton(socket.AF_INET6, "fe80::1") + bytes(4))
        second = _Address(addr=ctypes.addressof(v6))
        first = _Address(next=ctypes.pointer(second), addr=ctypes.addressof(v4))
        loop = _Device(name=rb"\Device\NPF_Loopback", description=b"Adapter for loopback traffic capture", flags=0x37)
        off = _Device(next=ctypes.pointer(loop), name=GUID.replace("1111", "9999").encode(), description=b"Old Ethernet Card", flags=0x26)
        self.first = _Device(next=ctypes.pointer(off), name=GUID.encode(), description="Büro Wi-Fi 6 Card".encode(),
                             addresses=ctypes.pointer(first), flags=0x16)
        self._keep += [v4, v6, second, first, loop, off]

    def __getattr__(self, name):
        if name == "pcap_init":
            raise AttributeError(name)               # an Npcap from before it had one
        if name.startswith("pcap_set_"):
            def does(handle, value, key=name[9:]):
                self.set[key] = value
                return 0
        else:
            does = getattr(type(self), "do_" + name[5:]).__get__(self)
        f = Function(does)
        self.__dict__[name] = f
        return f

    def do_findalldevs(self, out, error):
        out._obj.contents = self.first
        return 0

    def do_freealldevs(self, first): pass
    def do_create(self, name, error): return 7
    def do_activate(self, handle): return self.activate
    def do_datalink(self, handle): return self.link
    def do_geterr(self, handle): return b"PacketReceivePacket error: gone"

    def do_setfilter(self, handle, program):
        p = program._obj
        self.steps = ctypes.string_at(p.steps, p.length * 8)
        return 0

    def do_dispatch(self, handle, count, each, user):
        if self.dead:
            return -1
        got, self.packets = self.packets, []
        for p in got:
            data = ctypes.create_string_buffer(p.data, len(p.data))
            h = npcap_module._Header(int(p.t), int(p.t % 1 * 1e6), len(p.data), p.length)
            each(None, ctypes.pointer(h), ctypes.addressof(data))
        return len(got)

    def do_stats(self, handle, out):
        out._obj.dropped = 5
        return 0

    def do_close(self, handle): self.closed += 1


@pytest.fixture
def windows(monkeypatch):
    """This computer, as if it were Windows with Npcap on it."""
    dll = FakeDll([packet(1.5), packet(2, port=99)])
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(npcap_module, "_windows_name", lambda device: "Wi-Fi" if device == GUID else "")
    monkeypatch.setattr(Npcap, "_loaded", Npcap(dll))
    return dll


def test_what_npcap_can_capture_on(windows):
    wifi, off, loop = Npcap.load().devices()
    assert wifi == NpcapDevice(GUID, "Wi-Fi", "Büro Wi-Fi 6 Card", ["192.168.1.5", "fe80::1"], True, False)
    assert (off.label, off.up) == ("Old Ethernet Card", False) and (loop.label, loop.loopback, loop.up) == ("loopback", True, True)
    assert interfaces() == ["Wi-Fi", "Old Ethernet Card", "loopback"] and can_capture() == (True, "")


def test_finding_a_device(windows):
    find = Npcap.load().find
    assert {find(x).label for x in ("wi-fi", GUID, "192.168.1.5", "büro", "Wi-Fi 6")} == {"Wi-Fi"}
    with pytest.raises(CaptureError, match="no interface called eth0") as e:
        find("eth0")
    assert "Wi-Fi, Old Ethernet Card, loopback" in e.value.hint
    with pytest.raises(CaptureError, match="more than one"):
        find("card")


def test_capturing_through_npcap(windows):
    got = list(capture("Wi-Fi", "port 53", count=1, seconds=5))
    assert [p.data for p in got] == [packet().data] and got[0].t == T0 + 1.5 and got[0].linktype == 1
    assert windows.set["snaplen"] == 262144 and windows.set["promisc"] == 0 and windows.steps and windows.closed == 1


def test_npcaps_loopback(windows):
    windows.link, windows.packets = 0, [packet(link=0)]
    got = list(capture("loopback", "udp port 53", count=1, seconds=5))
    assert got[0].linktype == 0 and got[0].data[:4] == struct.pack("=I", 2)


def test_a_capture_through_npcap_says_what_it_missed(windows):
    c = Capturer("Wi-Fi", seconds=0.3).start()
    c._thread.join(5)
    assert c.summary.cap.count == 2 and c.summary.cap.dropped == 5 and c.summary.cap.interfaces == ["Wi-Fi"]


def test_everything_on_windows(windows):
    src = capture_module._source("any", parse_filter(""))
    assert sorted(src.names) == ["Wi-Fi", "loopback"]                  # not the one that's off
    src.close()
    assert windows.closed == 2


def test_npcaps_problems(windows):
    windows.activate = -8
    with pytest.raises(CaptureError, match="couldn't capture on Wi-Fi: that needs administrator rights"):
        next(capture("Wi-Fi"))
    windows.activate = -1
    with pytest.raises(CaptureError, match="PacketReceivePacket error: gone"):
        next(capture("Wi-Fi"))
    assert windows.closed == 2
    windows.activate, windows.dead = 1, True                            # only a warning; but then it stops
    with pytest.raises(CaptureError, match="the capture stopped"):
        next(capture("Wi-Fi"))


def test_without_npcap(monkeypatch, tmp_path, capsys):
    from hearthglyph.__main__ import main
    monkeypatch.setattr(Npcap, "_loaded", None)
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "win32")
    ok, why = can_capture()
    assert not ok and "needs the Npcap driver" in why and "https://npcap.com" in why
    with pytest.raises(CaptureError) as e:
        Capturer("Wi-Fi").start()
    assert "https://npcap.com" in e.value.hint
    assert main(["pcap", "--interfaces"]) == 1 and "npcap.com" in capsys.readouterr().err


def test_listing_them_on_windows(windows, capsys):
    from hearthglyph.__main__ import main
    assert main(["pcap", "--interfaces"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("Wi-Fi ") and "192.168.1.5" in out[0] and "(off)" in out[1]


@live
@pytest.mark.skipif(not ctypes.util.find_library("pcap"), reason="libpcap isn't installed")
def test_the_same_calls_on_libpcap_itself():
    lib = Npcap(ctypes.CDLL(ctypes.util.find_library("pcap")))
    lo = lib.find("lo")
    assert lo.loopback and "127.0.0.1" in lo.addresses
    src = NpcapSource(lib, lo, parse_filter("udp and port 39981"))
    assert src.in_kernel and src.linktype == 1
    _send_later(39982, 2, 0)
    _send_later(39981, 3, 0.1)
    got, end = [], time.monotonic() + 5
    while len(got) < 3 and time.monotonic() < end:
        got += src.read(0.2)
    assert {p.data[-6:] for p in got} == {b"ping 0", b"ping 1", b"ping 2"} and abs(got[0].t - time.time()) < 10
    assert src.dropped() == 0
    src.close()
    src.close()


# ------------------------------------------------------------- several at once
class Script:
    """An interface that says what it's told to."""
    in_kernel = True

    def __init__(self, name, *batches):
        self.names, self.batches, self.closed = [name], list(batches), False

    def read(self, timeout):
        if not self.batches:
            time.sleep(0.01)
            return []
        x = self.batches.pop(0)
        if isinstance(x, Exception):
            raise x
        return x

    def dropped(self): return 3
    def close(self): self.closed = True


def drain(src, n, seconds=5):
    got, end = [], time.monotonic() + seconds
    while len(got) < n and time.monotonic() < end:
        got += src.read(0.1)
    return got


def test_several_interfaces():
    a, b = Script("en0", [packet(1), packet(3)]), Script("lo0", [packet(2, link=0)])
    src = _Several([("en0", a), ("lo0", b)])
    got = drain(src, 3)
    src.close()
    assert sorted((p.t - T0, p.interface, p.linktype) for p in got) == [(1, 0, 1), (2, 1, 0), (3, 0, 1)]
    assert a.closed and b.closed and src.dropped() == 6 and src.in_kernel


def test_one_goes_away_and_the_rest_carry_on():
    a, b = Script("tun0", OSError(6, "Device not configured")), Script("en0", [], [], [packet(1)])
    src = _Several([("tun0", a), ("en0", b)])
    assert len(drain(src, 1)) == 1 and a.closed
    b.batches.append(CaptureError("the capture stopped"))
    with pytest.raises(CaptureError, match="stopped"):
        drain(src, 1)
    src.close()


def test_when_they_come_too_fast(monkeypatch):
    monkeypatch.setattr(_Several, "ROOM", 10)
    a = Script("en0", [packet(i) for i in range(25)])
    src = _Several([("en0", a), ("lo0", Script("lo0"))])
    end = time.monotonic() + 5
    while a.batches or src._late[0] < 15 and time.monotonic() < end:
        time.sleep(0.01)
    got = drain(src, 10)
    src.close()
    assert len(got) == 10 and src.dropped() == 15 + 6


def test_naming_several(monkeypatch):
    assert _named("en0, lo0,en0") == ["en0", "lo0"] == _named(["en0", "lo0"]) and _named("") == []
    monkeypatch.setattr(capture_module, "interfaces", lambda: ["Ethernet, upstairs"])
    assert _named("Ethernet, upstairs") == ["Ethernet, upstairs"]
    with pytest.raises(CaptureError, match="name the interface"):
        next(capture(""))


@live
def test_several_for_real(tmp_path):
    with pytest.raises(CaptureError, match="no interface called nosuch0"):
        Capturer("lo,nosuch0").start()
    c = Capturer(["any"], "udp and port 39985", write=str(tmp_path / "any.pcapng"), count=2, seconds=5).start()
    _send_later(39985, 2)
    c._thread.join(8)
    assert not c.error and c.summary.cap.count == 2 and c.summary.cap.interface(c.summary.cap.packets[0][0].interface) == "lo"
    assert read(tmp_path / "any.pcapng").interfaces == ["lo"]


@live
@pytest.mark.skipif(not os.path.exists("/proc/net/dev"), reason="needs Linux")
def test_the_same_interface_named_twice_is_read_once():
    c = Capturer("lo,lo", "udp and port 39986", count=5, seconds=1).start()
    _send_later(39986, 2, 0.1)
    c._thread.join(8)
    assert c.summary.cap.count == 2


# ------------------------------------------------------------- pcapng
def test_writing_pcapng(tmp_path):
    names = ["en0"]
    w = PcapngWriter(tmp_path / "x.pcapng", names)
    ps = [packet(0.123456, 1), packet(1, 2, interface=1, link=0), packet(2, 3), packet(3, 4, interface=1, link=0), packet(4, 5, interface=7)]
    w.write(ps[0])
    names.append("Büro\x1b[31m")                     # met part way through
    for p in ps[1:]:
        w.write(p)
    w.close()
    cap = read(tmp_path / "x.pcapng")
    assert [p.data for p, _d in cap.packets] == [p.data for p in ps] and [p.linktype for p, _d in cap.packets] == [1, 0, 1, 0, 1]
    assert cap.packets[0][0].t == pytest.approx(ps[0].t, abs=1e-6)
    assert cap.interfaces == ["en0", "Büro\\x1b[31m", "interface 7"] and [p.interface for p, _d in cap.packets] == [0, 1, 0, 1, 2]
    assert "Interfaces: en0 2, Büro" in cap.text() and "\x1b" not in cap.text()
    assert cap.summary()["interfaces"]["en0"] == 2
    twice = (tmp_path / "x.pcapng").read_bytes() * 2                    # two sections: each numbers its own
    assert read_bytes(twice).interface(3) == "en0" and read_bytes(twice).per_interface[3] == 2
    assert "Interfaces" not in read_bytes(b"\xd4\xc3\xb2\xa1" + struct.pack("<HHiIII", 2, 4, 0, 0, 65535, 1)).text()


def test_which_came_from_where_on_the_screen(tmp_path):
    from hearthglyph.bench.pcap_ui import TABS, PcapScene
    w = PcapngWriter(tmp_path / "x.pcapng", ["en0", "lo0"])
    for i in range(4):
        w.write(packet(i, interface=i % 2))
    w.close()
    app = App(PcapScene(read(tmp_path / "x.pcapng")), headless=(120, 24))
    app.step()
    app.feed(*["tab"] * TABS.index("Packets"))
    shot = app.step()
    assert " on " in shot and "en0" in shot and "lo0" in shot


# ------------------------------------------------------------- one file after another
@pytest.mark.parametrize("text, says", [("100MB", (100_000_000, None)), ("1.5 gb", (1_500_000_000, None)), ("30min", (None, 1800)),
                                        ("1h", (None, 3600)), ("10kB,1d", (10_000, 86400)), ("90s, 1MB", (1_000_000, 90))])
def test_how_often(text, says):
    assert parse_rotate(text) == says


@pytest.mark.parametrize("text", ["", "100", "10m", "0MB", "1h,2h", "MB", "-1h", "1h,", "1e9h"])
def test_not_how_often(text):
    with pytest.raises(HearthValueError, match="isn't a size or a time"):
        parse_rotate(text)


def test_by_size(tmp_path):
    w = RotatingWriter(tmp_path / "day.pcap", size=1000)
    ps = [packet(i, 200) for i in range(20)]
    for p in ps:
        w.write(p)
    w.close()
    assert len(w.files) == 7 and w.files[0].name == "day-00001-20251216T154640Z.pcap" and w.count == 20
    assert all(f.stat().st_size <= 1000 for f in w.files)
    assert [p.data for f in w.files for p, _d in read(f).packets] == [p.data for p in ps]
    huge = RotatingWriter(tmp_path / "huge.pcap", size=50)              # one packet a file, at the least
    for p in ps[:3]:
        huge.write(p)
    huge.close()
    assert [read(f).count for f in huge.files] == [1, 1, 1]


def test_by_time_keeping_the_newest(tmp_path):
    mine = tmp_path / "day-00000-mine.pcap"
    mine.write_bytes(b"not one of its own")
    w = RotatingWriter(tmp_path / "day.pcapng", PcapngWriter, seconds=60, keep=3)
    for i in range(0, 600, 20):
        w.write(packet(i))
    w.close()
    assert len(w.files) == 3 and [read(f).count for f in w.files] == [3, 3, 3]
    assert sorted(tmp_path.iterdir()) == sorted([mine, *w.files]) and w.files[-1].name.startswith("day-00010-")


@live
def test_rotating_a_live_capture(tmp_path, capsys):
    from hearthglyph.__main__ import main
    _send_later(39987, 6, 0.4)
    assert main(["pcap", "--capture", "lo", "--filter", "udp and port 39987", "--packets", "6", "--seconds", "6", "--write",
                 str(tmp_path / "x.pcap"), "--rotate", "0.15kB", "--keep", "2", "--format", "text"]) == 0
    out = capsys.readouterr()
    assert "6 packets" in out.out and "saved 2 files, the newest" in out.err
    assert len(list(tmp_path.iterdir())) == 2


def test_rotating_needs_the_rest_of_it(capsys):
    from hearthglyph.__main__ import main
    for args in (["--keep", "3"], ["--rotate", "1h"], ["--capture", "lo", "--rotate", "1h"], ["--capture", "lo", "--write", "x", "--rotate", "1h", "--keep", "0"]):
        with pytest.raises(SystemExit):
            main(["pcap", *args])
    for kw in ({"rotate": "1h"}, {"keep": 3}, {"write": "x", "rotate": "1h", "keep": 0}, {"write": "x", "rotate": "soon"}):
        with pytest.raises(HearthValueError):
            Capturer("lo", **kw)


def test_the_live_screen_names_the_file_being_written(tmp_path):
    from hearthglyph.bench.pcap_ui import LiveScene
    c = Capturer("en0, lo0", write=str(tmp_path / "day.pcap"), rotate="1h")
    c.start = lambda: c
    app = App(LiveScene(c), headless=(150, 24))
    app.step()
    assert "on en0, lo0" in app.step() and "saving to day.pcap" in app.step()
    c._writer = c._open(Script("en0"), 1)
    c._writer.write(packet())
    assert "saving to day-00001-2025" in app.step()
    c._writer.close()
    assert isinstance(c._writer._f, PcapWriter)
