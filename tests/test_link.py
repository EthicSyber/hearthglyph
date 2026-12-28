"""The quick link: real UDP sockets on this computer, with a clock the tests move."""
from __future__ import annotations

import socket
import time

import pytest

from hearthglyph.engine.fight import Intent
from hearthglyph.engine.rollback import Rollback
from hearthglyph.engine.versus import INTRO, Cpu, Match
from hearthglyph.errors import HearthTypeError, HearthValueError
from hearthglyph.term import link as links
from hearthglyph.term.link import MOST, Link, LinkError


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def ends(clock):
    """A host and a guest, open."""
    host = Link.host(0, "ember", "127.0.0.1", clock=clock)
    guest = Link.join("127.0.0.1", host.port, "ember", clock=clock)
    until(lambda: host.state == guest.state == "open", host, guest, clock=clock)
    yield host, guest
    host.close()
    guest.close()


def until(test, *polled, clock=None):
    """Poll until ``test()``; what arrived, by link. The clock moves on 10 ms a go."""
    got = [[] for _ in polled]
    end = time.monotonic() + 10
    while not test():
        assert time.monotonic() < end, "it never happened"
        for link, msgs in zip(polled, got):
            msgs += link.poll()
        if clock is not None:
            clock.now += 0.01
        time.sleep(0.001)
    return got


def receive(link, n):
    """The next ``n`` messages to arrive."""
    got, end = [], time.monotonic() + 10
    while len(got) < n:
        assert time.monotonic() < end, f"only {got}"
        got += link.poll()
        time.sleep(0.001)
    return got


def test_messages_both_ways(ends):
    host, guest = ends
    assert host.send({"x": 1, "word": "brasa ñ"}) and guest.send({"y": [1, None, True]})
    assert receive(guest, 1) == [{"x": 1, "word": "brasa ñ"}] and receive(host, 1) == [{"y": [1, None, True]}]
    assert guest.peer == f"127.0.0.1:{host.port}" and host.peer == f"127.0.0.1:{guest.port}"
    assert host.loss == guest.loss == 0 and host.ping is not None and host.ping < 100


def test_waiting_and_joining_before_the_host(clock):
    with Link.host(0, address="127.0.0.1", clock=clock) as host:
        assert host.state == "waiting" and host.peer == "" and not host.send({}) and host.poll() == []
        port = host.port
        clock.now += 1000
        host.poll()
        assert host.state == "waiting"                       # a host waits as long as it takes
    guest = Link.join("127.0.0.1", port, clock=clock)
    guest.poll()                                             # nobody there yet
    with Link.host(port, address="127.0.0.1", clock=clock) as host:
        until(lambda: host.state == guest.state == "open", host, guest, clock=clock)
    guest.close()


def test_nobody_answers(clock):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as mute:       # there, but says nothing
        mute.bind(("127.0.0.1", 0))
        guest = Link.join("127.0.0.1", mute.getsockname()[1], wait=3, clock=clock)
        until(lambda: guest.state == "closed", guest, clock=clock)
    assert guest.reason == f"no answer from {guest.peer}" and guest.poll() == [] and not guest.send({})
    host = Link.host(0, address="127.0.0.1", wait=3, clock=clock)
    until(lambda: host.state == "closed", host, clock=clock)
    assert host.reason == "nobody joined"


def test_leaving_and_going_quiet(ends, clock):
    host, guest = ends
    clock.now += 4
    assert host.quiet == pytest.approx(4, abs=0.1) and host.state == "open"
    until(lambda: host.quiet < 1, host, guest)               # polling alone keeps it going
    for _ in range(4):
        clock.now += 5
        host.poll()                                          # the guest has stopped
    assert host.state == "closed" and "10 seconds" in host.reason
    clock.now += 1
    with Link.host(0, "k", "127.0.0.1", clock=clock) as other:
        friend = Link.join("127.0.0.1", other.port, "k", clock=clock)
        until(lambda: friend.state == other.state == "open", friend, other, clock=clock)
        friend.close()
        assert friend.reason == "you left"
        until(lambda: other.state == "closed", other)
        assert other.reason == "the other side left"


def test_strangers_and_nonsense_are_ignored(ends, clock):
    host, guest = ends
    taps, real = [], guest._sock.send
    guest._out = lambda packet: (taps.append(packet), real(packet))
    guest.send({"n": 1})
    assert receive(host, 1) == [{"n": 1}]
    packet, home = taps[-1], host.peer
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
        at = ("127.0.0.1", host.port)
        for bad in (b"", b"hello", packet[:5], packet[:20], packet, b"\0" * 3000, b"HG\x01" + b"\0" * 60,
                    packet[:11] + b"\x09" + packet[12:]):
            stranger.sendto(bad, at)                         # a copied packet doesn't count again, either
        with Link.join("127.0.0.1", host.port, "wrong", clock=clock) as wrong:
            for _ in range(5):
                wrong.poll()
            guest.send({"n": 2})
            assert receive(host, 1) == [{"n": 2}]            # all of that came to nothing
            assert wrong.state == "waiting"
    assert host.peer == home and host.state == "open"
    head = len(packet) - len(b'{"n":1}')
    for i, body in enumerate((b"[1]", b"{", b"\xff", b'{"x":NaN}', b"[" * 1100, b'{"n":3}')):
        number = (guest._sent + i + 1).to_bytes(4, "big")
        real(packet[:12] + number + packet[16:head] + body)
    assert receive(host, 1) == [{"n": 3}]
    del guest._out


def test_another_version(clock, monkeypatch):
    host = Link.host(0, "k", "127.0.0.1", clock=clock)
    guest = Link.join("127.0.0.1", host.port, "k", clock=clock)
    monkeypatch.setattr(links, "_VERSION", 2)
    guest.poll()                                             # sent by a newer one
    monkeypatch.setattr(links, "_VERSION", 1)
    until(lambda: host.state == "closed", host)
    monkeypatch.setattr(links, "_VERSION", 2)
    until(lambda: guest.state == "closed", guest)
    assert "different version" in host.reason and "different version" in guest.reason


def test_what_can_be_sent(ends):
    host, _ = ends
    assert host.send({"x": "a" * (MOST - 8)})
    with pytest.raises(HearthValueError, match=str(MOST)):
        host.send({"x": "a" * (MOST - 7)})
    for bad in ([1], {"x": object()}, {"x": float("nan")}):
        with pytest.raises(HearthTypeError):
            host.send(bad)


def test_starting_up_can_fail():
    with Link.host(0, address="127.0.0.1") as host:
        with pytest.raises(LinkError, match=str(host.port)):
            Link.host(host.port, address="127.0.0.1")
    with pytest.raises(LinkError, match="reach"):
        Link.join("no..place", 7341)
    for port in (-1, 70000, "7341"):
        with pytest.raises(HearthValueError):
            Link.host(port)
        with pytest.raises(HearthValueError):
            Link.join("127.0.0.1", port)


def test_packets_are_counted():
    with Link.host(0, address="127.0.0.1") as link:
        assert [link._fresh(n) for n in (1, 2, 5, 4, 4, 5, 0)] == [True, True, True, True, False, False, False]
        assert link.loss == pytest.approx(1 / 5)             # 3 never came
        assert link._fresh(3) and link.loss == 0
        assert link._fresh(1000) and link.loss == pytest.approx(127 / 128) and not link._fresh(6)


def test_a_spoilt_line_and_its_ping(ends, clock):
    host, guest = ends
    for end in ends:
        with pytest.raises(HearthValueError):
            end.spoil(loss=2)
        end.spoil(delay=80, jitter=20, loss=0.2, seed=4)
    got = 0
    for n in range(600):
        guest.send({"n": n})
        got += len(host.poll())
        guest.poll()
        clock.now += 1 / 60
    assert 400 < got < 530 and 0.05 < host.loss < 0.4
    assert 140 < host.ping < 260 and 140 < guest.ping < 260


def test_a_fight_over_a_real_link(ends, clock):
    sides = [Rollback(Match(rounds=1, seconds=5), me, idle=Intent(), guess=Intent.held, encode=Intent.to_data,
                      decode=Intent.from_data) for me in (0, 1)]
    cpus = [Cpu(0, 6, 4), Cpu(1, 6, 5)]
    for i, end in enumerate(ends):
        end.spoil(delay=60, jitter=30, loss=0.1, seed=i)
    biggest = 0
    for _ in range(INTRO + 5 * 60 + 400):
        for r, end, cpu in zip(sides, ends, cpus):
            for msg in end.poll():
                assert r.hear(msg)
            m = r.game
            r.advance(cpu.intent(m.fight) if m.phase == "fight" else None)
            msg = r.message()
            biggest = max(biggest, len(repr(msg)))
            assert end.send(msg)
        clock.now += 1 / 60
    a, b = sides
    n = min(a.known, b.known)
    assert a.backs > 10 and a.inputs()[:n] == b.inputs()[:n] and a.desync is b.desync is None
    assert a.game.over and b.game.over and a.game.winner == b.game.winner and biggest < MOST
