"""Live capture: the filter, the BSD/macOS buffer format, and (on Linux, as root) the real thing."""
from __future__ import annotations

import os
import socket
import struct
import sys
import threading
import time

import pytest

from hearthglyph.bench.capture import (CaptureError, Capturer, can_capture, capture, interfaces, parse_bpf_buffer,
                                       parse_filter)
from hearthglyph.bench.pcap import Packet, PcapWriter, build, decode, read
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App

LIVE = sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0
live = pytest.mark.skipif(not LIVE, reason="live capture is tested on Linux as root")


def _d(src="10.0.0.5", dst="10.0.0.6", proto="tcp", sport=40000, dport=443):
    return decode(Packet(0, build(src, dst, proto, sport, dport) if proto != "icmp" else build(src, dst, "icmp"), 1, 0))


# ----------------------------------------------------------------- filters
@pytest.mark.parametrize("text, keeps, drops", [
    ("", [_d()], []),
    ("host 10.0.0.6", [_d(), _d("10.0.0.6", "1.1.1.1")], [_d("1.1.1.1", "2.2.2.2")]),
    ("src 10.0.0.5 and port 443", [_d()], [_d(dport=80), _d("10.0.0.9")]),
    ("udp and not port 53", [_d(proto="udp", dport=123)], [_d(proto="udp", dport=53), _d()]),
    ("dst port 443", [_d()], [_d(sport=443, dport=40000)]),
    ("icmp or port 22", [_d(proto="icmp"), _d(dport=22)], [_d()]),
    ("ip6", [_d("2001:db8::1", "2001:db8::2")], [_d()]),
])
def test_filters(text, keeps, drops):
    f = parse_filter(text)
    assert all(f(d) for d in keeps) and not any(f(d) for d in drops) and str(f) == text


@pytest.mark.parametrize("text, problem", [
    ("hots 1.2.3.4", "isn't something the filter knows"), ("port", "needs a value"),
    ("host 10.0.0.300", "isn't an IP address"), ("port 0", "1 to 65535"), ("tcp or", "needs something after it"),
])
def test_bad_filters(text, problem):
    with pytest.raises(HearthValueError, match=problem):
        parse_filter(text)


# ------------------------------------------------------------- macOS buffers
def test_reading_a_bpf_buffer():
    frames = [build("10.0.0.1", "10.0.0.2", "udp", 1, 2, b"x" * n) for n in (1, 6, 33)]
    buf = b""
    for i, f in enumerate(frames):
        hdr = struct.pack("=IIIIH", 1765900000 + i, 250000, len(f), len(f) + (100 if i == 2 else 0), 18)
        rec = hdr + f
        buf += rec + b"\x00" * (-len(rec) % 4)
    got = parse_bpf_buffer(buf, 1)
    assert [p.data for p in got] == frames
    assert got[1].t == pytest.approx(1765900001.25) and got[2].length == len(frames[2]) + 100
    assert parse_bpf_buffer(buf[:30], 1) == []                  # cut short: nothing half-read


def test_whether_it_can_capture():
    ok, why = can_capture()
    if sys.platform == "win32":
        assert ok or "npcap.com" in why
    elif hasattr(os, "geteuid") and os.geteuid() != 0:
        assert not ok and "sudo" in why
    assert isinstance(interfaces(), list)


def test_writing_as_it_goes(tmp_path):
    w = PcapWriter(tmp_path / "w.pcap")
    for i in range(3):
        w.write(Packet(1765900000 + i * 0.5, build("10.0.0.1", "10.0.0.2", "udp", 1, 2, b"hi"), 1, 50))
    w.close()
    cap = read(tmp_path / "w.pcap")
    assert cap.count == 3 and cap.duration == pytest.approx(1.0) and cap.truncated == 3


# ------------------------------------------------------------------ live
def _send_later(port: int, n: int = 3, delay: float = 0.3) -> None:
    def go():
        time.sleep(delay)
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for i in range(n):
            u.sendto(b"ping %d" % i, ("127.0.0.1", port))
        u.close()
    threading.Thread(target=go, daemon=True).start()


@live
def test_capturing_on_loopback():
    _send_later(39991)
    got = list(capture("lo", "udp and port 39991", count=3, seconds=5))
    assert [p.data[-6:] for p in got] == [b"ping 0", b"ping 1", b"ping 2"]


@live
def test_a_capture_in_the_background(tmp_path):
    seen = []
    c = Capturer("lo", "udp and port 39992", write=str(tmp_path / "live.pcap"), seconds=5,
                 on_packet=lambda: seen.append(1))
    c.start()
    assert c.in_kernel
    _send_later(39992, 4, 0.2)
    deadline = time.monotonic() + 5
    while c.summary.result().count < 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    c.stop()
    cap = c.summary.result()
    assert cap.count == 4 and cap.flows[0].b.endswith(":39992") and seen and not c.running
    assert read(tmp_path / "live.pcap").count == 4


@live
def test_no_such_interface():
    with pytest.raises(CaptureError, match="no interface called"):
        Capturer("nosuch0").start()


# ----------------------------------------------------------------- screen
def test_the_live_screen_explains_what_went_wrong():
    from hearthglyph.bench.pcap_ui import LiveScene
    sc = LiveScene(Capturer("nosuch0"))
    app = App(sc, headless=(100, 20))
    shot = app.step()
    assert sc.error is not None and "✖" in shot


@live
def test_the_live_screen():
    from hearthglyph.bench.pcap_ui import LiveScene, PcapScene
    sc = LiveScene(Capturer("lo", "udp and port 39993", seconds=10))
    app = App(sc, headless=(110, 30))
    app.step()
    _send_later(39993, 3, 0.1)
    assert app.wait_until(lambda: sc.capturer.summary.result().count >= 3, 5)
    shot = app.step()
    assert "capturing on lo" in shot and "(in the kernel)" in shot and "3 packets" in shot and ":39993" in shot
    app.feed("s")
    app.step()
    assert isinstance(app.scene, PcapScene) and app.scene.cap.count == 3


# ------------------------------------------------------------ command line
def test_the_command_line(capsys):
    from hearthglyph.__main__ import main
    if sys.platform == "win32" and not can_capture()[0]:
        assert main(["pcap", "--interfaces"]) == 1 and "npcap.com" in capsys.readouterr().err
    else:
        assert main(["pcap", "--interfaces"]) == 0
        assert capsys.readouterr().out.strip() or not interfaces()
    with pytest.raises(SystemExit):
        main(["pcap", "--capture", "lo", "--filter", "nonsense here", "--format", "text"])


@live
def test_capturing_from_the_command_line(capsys):
    from hearthglyph.__main__ import main
    _send_later(39994, 2, 0.4)
    assert main(["pcap", "--capture", "lo", "--filter", "udp and port 39994", "--packets", "2", "--seconds", "5",
                 "--format", "text"]) == 0
    assert "2 packets" in capsys.readouterr().out
