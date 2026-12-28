"""The quick link: real UDP sockets on this computer, with a clock the tests move."""
from __future__ import annotations

import re
import socket
import time

import pytest

from hearthglyph.engine.fight import Intent
from hearthglyph.engine.rollback import Rollback
from hearthglyph.engine.versus import INTRO, Cpu, Match
from hearthglyph.errors import HearthTypeError, HearthValueError
from hearthglyph.term import link as links
from hearthglyph.term.link import MOST, Link, LinkError, new_key

from loopback import joined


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
    host, guest = joined(host, Link.join("127.0.0.1", "ember", host.port, clock=clock))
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
    with Link.host(0, "k", "127.0.0.1", clock=clock) as host:
        assert host.state == "waiting" and host.peer == "" and not host.send({}) and host.poll() == []
        port = host.port
        clock.now += 1000
        host.poll()
        assert host.state == "waiting"                       # a host waits as long as it takes
    guest = Link.join("127.0.0.1", "k", port, clock=clock)
    guest.poll()                                             # nobody there yet
    with Link.host(port, "k", "127.0.0.1", clock=clock) as host:
        until(lambda: host.state == guest.state == "open", host, guest, clock=clock)
    guest.close()


def test_nobody_answers(clock):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as mute:       # there, but says nothing
        mute.bind(("127.0.0.1", 0))
        guest = Link.join("127.0.0.1", "k", mute.getsockname()[1], wait=3, clock=clock)
        until(lambda: guest.state == "closed", guest, clock=clock)
    assert guest.reason == f"no answer from {guest.peer} (is the key right?)" and guest.poll() == [] and not guest.send({})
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
        friend = Link.join("127.0.0.1", "k", other.port, clock=clock)
        until(lambda: friend.state == other.state == "open", friend, other, clock=clock)
        friend.close()
        assert friend.reason == "you left"
        until(lambda: other.state == "closed", other)
        assert other.reason == "the other side left"


def recorded(link):
    """Every packet the link sends from now on, as someone on the way would see them."""
    packets, out = [], link._out
    link._out = lambda packet, to: (packets.append(packet), out(packet, to))
    return packets


def test_packets_a_stranger_sends_are_ignored(ends, clock):
    host, guest = ends
    seen, said = recorded(guest), recorded(host)
    guest.send({"n": 1})
    host.send({"n": 1})
    assert receive(host, 1) == receive(guest, 1) == [{"n": 1}]
    packet, home = seen[0], host.peer
    changed = [packet[:i] + bytes([packet[i] ^ 1]) + packet[i + 1:] for i in range(len(packet))]
    longer = packet[:4] + (1000).to_bytes(4, "big") + packet[8:18] + b'{"n":666}' + packet[-16:]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
        for bad in (b"", b"hello", packet[:5], packet[:20], b"\0" * 3000, b"HG\x01" + b"\0" * 60, longer,
                    packet, *said, *changed):                # copied, sent back to where it came from, changed
            stranger.sendto(bad, ("127.0.0.1", host.port))
        for _ in range(5):
            assert host.poll() == []
            time.sleep(0.002)
    guest.send({"n": 2})
    assert receive(host, 1) == [{"n": 2}] and host.peer == home and host.state == "open"


def test_nonsense_from_the_other_side_is_ignored(ends):
    host, guest = ends
    for body in (b"[1]", b"{", b"\xff", b'{"x":NaN}', b"[" * 1100, b'{"n":3}'):
        guest._send(1, body)                                 # signed as it should be
    assert receive(host, 1) == [{"n": 3}]


def test_a_recorded_link_opens_nothing(clock):
    packets = {}
    with Link.host(0, "same key", "127.0.0.1", clock=clock) as host:
        with Link.join("127.0.0.1", "same key", host.port, clock=clock) as guest:
            packets = {"host": recorded(host), "guest": recorded(guest)}
            until(lambda: host.state == guest.state == "open", host, guest, clock=clock)
            guest.send({"move": 1})
            host.send({"move": 2})
            assert receive(host, 1) and receive(guest, 1)
    assert len(packets["guest"]) > 3 and len(packets["host"]) > 3
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
        stranger.bind(("127.0.0.1", 0))
        host = Link.host(0, "same key", "127.0.0.1", clock=clock)            # the same key again: a new link
        guest = Link.join("127.0.0.1", "same key", stranger.getsockname()[1], clock=clock)
        for _ in range(3):
            for packet in packets["guest"]:
                stranger.sendto(packet, ("127.0.0.1", host.port))
            for packet in packets["host"]:
                stranger.sendto(packet, ("127.0.0.1", guest.port))
            time.sleep(0.002)
            assert host.poll() == guest.poll() == []
        assert host.state == guest.state == "waiting" and host.peer == ""
        guest.close()
        with Link.join("127.0.0.1", "same key", host.port, clock=clock) as real:     # and it still opens
            until(lambda: host.state == real.state == "open", host, real, clock=clock)
        host.close()


def test_keys(clock):
    key = new_key()
    assert re.fullmatch(r"([2-9a-hjkmnp-z]{4}-){3}[2-9a-hjkmnp-z]{4}", key) and key != new_key()
    with Link.host(0, address="127.0.0.1", clock=clock) as host:
        assert len(host.key) == 19 and host.key not in repr(host)
        sent = recorded(host)
        with Link.join("127.0.0.1", new_key(), host.port, wait=1, clock=clock) as wrong:
            until(lambda: wrong.state == "closed", wrong, host, clock=clock)
            assert "is the key right?" in wrong.reason and host.state == "waiting" and not sent
        typed = " " + host.key.upper().replace("-", " ")     # as someone might type it
        with Link.join("127.0.0.1", typed, host.port, clock=clock) as guest:
            sent += recorded(guest)
            until(lambda: host.state == guest.state == "open", host, guest, clock=clock)
        for secret in (host.key.encode(), host.key.replace("-", "").encode(), host._secret[:8]):
            assert sent and not any(secret in packet for packet in sent)


def test_joining_over_a_bad_line(clock):
    for seed in range(5):
        with Link.host(0, "k", "127.0.0.1", clock=clock) as host:
            with Link.join("127.0.0.1", "k", host.port, clock=clock) as guest:
                host.spoil(60, 40, 0.5, seed)
                guest.spoil(60, 40, 0.5, seed + 50)
                until(lambda: host.state == guest.state == "open", host, guest, clock=clock)


def test_another_version(clock, monkeypatch):
    host = Link.host(0, "k", "127.0.0.1", clock=clock)
    host, guest = joined(host, Link.join("127.0.0.1", "k", host.port, clock=clock))
    monkeypatch.setattr(links, "_VERSION", 2)
    end = time.monotonic() + 10
    while "waiting" in (host.state, guest.state) and time.monotonic() < end:
        for version, link in ((2, guest), (1, host)):
            monkeypatch.setattr(links, "_VERSION", version)
            link.poll()
            clock.now += 0.01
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
        Link.join("no..place", "k")
    for port in (-1, 70000, "7341"):
        with pytest.raises(HearthValueError):
            Link.host(port)
        with pytest.raises(HearthValueError):
            Link.join("127.0.0.1", "k", port)
    for key in ("", " - ", None, 5):
        with pytest.raises(HearthValueError, match="key"):
            Link.join("127.0.0.1", key)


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
