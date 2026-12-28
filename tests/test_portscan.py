"""Port scans: which ports, one at a time on this computer, and many on pretend devices."""
import socket
import threading
import time

import pytest

from hearthglyph.bench import portscan
from hearthglyph.bench.portscan import (UDP_ASKS, DevicePorts, Dialler, Ports, PortScanner, Reply, parse_spec, ranges,
                                        scan_ports)
from hearthglyph.bench.ports import COMMON, PortResult
from hearthglyph.errors import HearthOSError, HearthValueError


class PretendDialler:
    """Devices whose TCP ports 23 and 80 are open, with DNS over UDP; 445 never answers; the rest refuse."""

    def __init__(self, room=1000):
        self.room, self.dialled, self.done, self.closed, self.refusals = room, [], [], False, 0

    @property
    def waiting(self):
        return len(self.done)

    def dial(self, address, port, proto="tcp"):
        if len(self.done) >= self.room:
            self.refusals += 1
            return False
        self.dialled.append((address, port, proto))
        state = "open" if (proto, port) in {("tcp", 23), ("tcp", 80), ("udp", 53)} else "filtered" if port == 445 or proto == "udp" else "closed"
        self.done.append(Reply(address, PortResult(port, state, 1.5 if state == "open" else None, proto=proto)))
        return True

    def listen(self, wait):
        done, self.done = self.done, []
        if not done:
            time.sleep(min(wait, 0.002))
        return done

    def close(self):
        self.closed = True


# ------------------------------------------------------------------- which ports
def test_reading_ports():
    assert parse_spec("22, 80,8000-8002") == Ports((22, 80, 8000, 8001, 8002))
    assert parse_spec("common").tcp == COMMON and parse_spec("udp").udp == tuple(UDP_ASKS)
    assert parse_spec("22,udp") == Ports((22,), tuple(UDP_ASKS))
    assert parse_spec("22,udp:53,123,tcp:80") == Ports((22, 80), (53, 123))
    assert len(parse_spec("all").tcp) == 65535 and len(parse_spec("1-65535").tcp) == 65535
    assert parse_spec("22,22").tcp == (22,)
    for text in ("22,80,8000-8010,udp:53,123", "udp:161", "1-65535"):
        assert parse_spec(text).text == text and parse_spec(parse_spec(text).text) == parse_spec(text)
    for bad, problem in (("", "no ports"), ("ssh", "isn't a port"), ("70000", "1 to 65535"), ("udp:9999", "no harmless question"),
                         ("udp:", "no ports")):
        with pytest.raises(HearthValueError, match=problem):
            parse_spec(bad)
    assert ranges([5, 3, 4, 9, 4]) == "3-5,9" and ranges([]) == ""


def test_the_udp_questions_are_well_formed():
    from hearthglyph.bench.dns import parse_message
    for port in (53, 5353):
        assert len(parse_message(UDP_ASKS[port]).questions) == 1
    assert len(UDP_ASKS[123]) == 48 and len(UDP_ASKS[443]) == 1200 and len(UDP_ASKS[3478]) == 20
    snmp = UDP_ASKS[161]
    assert snmp[0] == 0x30 and snmp[1] == len(snmp) - 2 and b"public" not in snmp         # no guessed community name


# ------------------------------------------------------------------ for real, here
def results(d, n, seconds=8.0):
    out, end = [], time.monotonic() + seconds
    while len(out) < n and time.monotonic() < end:
        out += d.listen(0.05)
    return {(r.result.proto, r.result.port): r.result for r in out}


def test_tcp_on_this_computer():
    srv, gone = socket.socket(), socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    gone.bind(("127.0.0.1", 0))
    free = gone.getsockname()[1]
    gone.close()
    port = srv.getsockname()[1]
    d = Dialler(timeout=6)                                                 # Windows takes 2 s to refuse
    try:
        assert d.dial("127.0.0.1", port) and d.dial("127.0.0.1", free)
        got = results(d, 2)
        assert got["tcp", port].state == "open" and got["tcp", port].ms is not None and got["tcp", free].state == "closed"
        assert d.waiting == 0
    finally:
        d.close()
        srv.close()


def test_udp_on_this_computer(monkeypatch):
    talks, mute, gone = (socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(3))
    for s in (talks, mute, gone):
        s.bind(("127.0.0.1", 0))
    a, b, c = (s.getsockname()[1] for s in (talks, mute, gone))
    gone.close()
    for p in (a, b, c):
        monkeypatch.setitem(UDP_ASKS, p, b"hello?")

    def answer():
        data, addr = talks.recvfrom(100)
        talks.sendto(data, addr)
    threading.Thread(target=answer, daemon=True).start()
    d = Dialler(timeout=1.0)
    try:
        assert all(d.dial("127.0.0.1", p, "udp") for p in (a, b, c))
        got = results(d, 3)
        assert [got["udp", p].state for p in (a, b, c)] == ["open", "filtered", "closed"]
    finally:
        d.close()
        talks.close()
        mute.close()


def test_only_so_many_wait_on_one_device(monkeypatch):
    mute = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    mute.bind(("127.0.0.1", 0))
    port = mute.getsockname()[1]
    monkeypatch.setitem(UDP_ASKS, port, b"?")
    monkeypatch.setattr(portscan, "_ON_ONE", 3)
    d = Dialler(timeout=0.2)
    try:
        assert [d.dial("127.0.0.1", port, "udp") for _ in range(4)] == [True, True, True, False] and d.waiting == 3
        results(d, 3)
        assert d.dial("127.0.0.1", port, "udp")                              # there's room again
    finally:
        d.close()
        mute.close()


def test_no_sockets_to_be_had(monkeypatch):
    d = Dialler()

    def none(*a):
        raise OSError(24, "Too many open files")
    monkeypatch.setattr(portscan.socket, "socket", none)
    with pytest.raises(HearthOSError, match="Too many open files"):
        d.dial("127.0.0.1", 80)
    d.close()


# --------------------------------------------------------------- many, on pretend devices
def test_two_devices():
    d, seen = PretendDialler(room=2), []
    s = PortScanner(["10.0.0.1", "10.0.0.2", "10.0.0.1"], parse_spec("22,23,80,445,udp:53,123"), 1000, 0.05, d, lambda: seen.append(1))
    found = s.run()
    assert s.finished and s.progress == 1 and d.closed and seen and list(found) == ["10.0.0.1", "10.0.0.2"]
    one = found["10.0.0.1"]
    assert [(r.proto, r.port, r.service) for r in one.open] == [("tcp", 23, "telnet"), ("tcp", 80, "http"), ("udp", 53, "dns")]
    assert one.closed == {("tcp", 22)} and one.silent == {("tcp", 445), ("udp", 123)} and one.tried == 6 and one.there
    assert one.remarks == ["port 23 (telnet): telnet sends everything, passwords too, unencrypted"]
    assert one.to_dict()["closed"] == 1 and one.to_dict()["open"][2]["proto"] == "udp"
    assert [a for a, *_ in d.dialled[:4]] == ["10.0.0.1", "10.0.0.2"] * 2       # port by port, device by device
    assert not DevicePorts("10.0.0.3").there


def test_limits_and_the_pace():
    with pytest.raises(HearthValueError, match="nothing"):
        PortScanner([], parse_spec("80"))
    with pytest.raises(HearthValueError, match="at most 200,000"):
        PortScanner([f"10.0.0.{n}" for n in range(1, 5)], parse_spec("all"))
    with pytest.raises(HearthValueError, match="pace"):
        PortScanner(["10.0.0.1"], parse_spec("80"), pace=2000)
    assert 655 < PortScanner(["10.0.0.1"], parse_spec("all")).seconds < 660
    start = time.monotonic()
    scan_ports(["10.0.0.1"], "1-50", pace=100, dialler=PretendDialler())
    assert time.monotonic() - start > 0.4


def test_stopping_a_port_scan():
    s = PortScanner(["10.0.0.1"], parse_spec("1-1000"), 100, 0.05, PretendDialler()).start()
    end = time.monotonic() + 5
    while s.so_far()["10.0.0.1"].tried < 3 and time.monotonic() < end:
        time.sleep(0.01)
    s.stop()
    while s.running and time.monotonic() < end:
        time.sleep(0.01)
    assert not s.finished and s.doing == "stopped" and 3 <= s.so_far()["10.0.0.1"].tried < 1000
