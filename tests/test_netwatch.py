"""The netwatch workbench: probing hosts, their states and alerts, interface counters, the screen
and the command line."""
from __future__ import annotations

import json
import socket

import pytest

from hearthglyph.bench.netwatch import (Counters, Watch, human_rate, parse_netstat_e, parse_netstat_ib,
                                        parse_proc_dev, parse_target, probe, read_counters)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Store


def _scripted(script):
    """A prober answering from ``{host: [ms or None, ...]}``, one value a round."""
    calls = {h: 0 for h in script}

    def prober(host, port, timeout):
        vals = script[host]
        v = vals[min(calls[host], len(vals) - 1)]
        calls[host] += 1
        return v, ("" if v is not None else "timed out")
    return prober


# ------------------------------------------------------------- targets
def test_targets():
    assert parse_target("github.com") == ("github.com", 443)
    assert parse_target("192.168.1.1:80") == ("192.168.1.1", 80)
    assert parse_target("[::1]:8080") == ("::1", 8080) and parse_target("2606:4700::1111") == ("2606:4700::1111", 443)
    for bad in ("a b", "host:99999"):
        with pytest.raises(HearthValueError):
            parse_target(bad)


def test_probing():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    try:
        ms, err = probe("127.0.0.1", srv.getsockname()[1])
        assert ms is not None and ms >= 0 and err == ""
    finally:
        srv.close()
    assert probe("no-such-host.invalid", 80) == (None, "no such host")


# --------------------------------------------------------- states, alerts
def test_states_and_alerts():
    w = Watch(["up.test", "flaky.test", "slow.test"], slow_ms=100, down_after=3,
              prober=_scripted({"up.test": [10, 12, 11, 13, 12, 10],
                                "flaky.test": [20, None, None, None, None, 22],
                                "slow.test": [50, 50, 150, 160, 60, 60]}))
    with pytest.raises(HearthValueError, match="watched already"):
        w.add("up.test:443")
    states = []
    for _ in range(6):
        w.round()
        states.append([t.state for t in w.targets])
    assert states[0] == ["up", "up", "up"] and states[3] == ["up", "down", "slow"] and states[5] == ["up", "up", "up"]
    texts = [a.text for a in w.alerts]
    assert texts == ["slow.test is slow: 150 ms (over 100)", "flaky.test is down (timed out, 3 tries)",
                     "slow.test is back: 60 ms", "flaky.test is back: 22 ms"]
    up = w.targets[0]
    assert (up.last, up.low, up.high) == (10, 10, 13) and up.avg == pytest.approx(68 / 6)
    assert up.jitter == pytest.approx((2 + 1 + 2 + 1 + 2) / 5) and up.loss == 0
    assert w.targets[1].loss == pytest.approx(100 * 4 / 6)
    assert w.targets[1].to_dict()["state"] == "up" and w.rounds == 6
    w.remove(w.targets[0])
    assert [t.name for t in w.targets] == ["flaky.test", "slow.test"]


def test_names():
    w = Watch(["a.test", "b.test:8080", "[::1]:80"], prober=_scripted({"a.test": [1], "b.test": [1], "::1": [1]}))
    assert [t.name for t in w.targets] == ["a.test", "b.test:8080", "[::1]:80"]


# ------------------------------------------------------------ interfaces
PROC_DEV = """\
Inter-|   Receive                                                |  Transmit
 face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed
    lo:   68072     117    0    0    0     0          0         0    68072     117    0    0    0     0       0          0
  eth0: 1234567    2000    0    0    0     0          0         0   765432    1500    0    0    0     0       0          0
"""
NETSTAT_IB = """\
Name       Mtu   Network       Address            Ipkts Ierrs     Ibytes    Opkts Oerrs     Obytes  Coll
lo0        16384 <Link#1>                         123456     0   12345678   123456     0   12345678     0
en0        1500  <Link#6>    a4:83:e7:12:34:56  9876543     0 1234567890  5432109     0  987654321     0
en0        1500  192.168.1     192.168.1.20      9876543     -  1234567890  5432109     -  987654321     -
"""
NETSTAT_E = """\
Interface Statistics

                           Received            Sent

Bytes                    1234567890       987654321
Unicast packets             1234567          987654
"""


def test_reading_counters():
    assert parse_proc_dev(PROC_DEV) == {"lo": (68072, 68072), "eth0": (1234567, 765432)}
    assert parse_netstat_ib(NETSTAT_IB) == {"lo0": (12345678, 12345678), "en0": (1234567890, 987654321)}
    assert parse_netstat_e(NETSTAT_E) == {"all": (1234567890, 987654321)}
    assert isinstance(read_counters(), dict)


def test_rates():
    counts = iter([{"en0": (1000, 500), "lo0": (1, 1)}, {"en0": (3000, 700), "lo0": (9, 9)},
                   {"en0": (100, 50), "lo0": (9, 9)}])
    c = Counters(lambda: next(counts))
    c._t -= 2.0                                              # two seconds later
    rates = c.rates()
    assert set(rates) == {"en0"} and rates["en0"][0] == pytest.approx(1000, rel=0.05)
    assert rates["en0"][1] == pytest.approx(100, rel=0.05)
    assert c.rates()["en0"] == (0.0, 0.0)                    # a counter that went back (reset) isn't negative
    assert c.busiest() == ["en0"]
    assert human_rate(512) == "512 B/s" and human_rate(1_234_567) == "1.2 MB/s"


# ---------------------------------------------------------------- screen
def test_the_screen(tmp_path):
    from hearthglyph.bench.netwatch_ui import NetwatchScene
    store = Store("hearthglyph-test", folder=tmp_path)
    prober = _scripted({"up.test": [10, 12, 11], "gone.test": [None], "new.test": [30]})
    sc = NetwatchScene(store=store, prober=prober, counter_reader=lambda: {"en0": (0, 0)}, every=60)
    assert [t.name for t in sc.watch.targets] == ["1.1.1.1", "dns.google", "github.com"]     # the defaults
    for t in list(sc.watch.targets):
        sc.watch.remove(t)
    sc.watch.add("up.test")
    sc.watch.add("gone.test")
    app = App(sc, headless=(110, 30))
    app.step()
    for _ in range(3):
        sc.watch.round()
    sc._chart()
    shot = app.step()
    assert "up.test" in shot and "gone.test" in shot and "timed out" in shot and "gone.test is down" in shot
    app.feed("a")
    app.step()
    app.feed(*"new.test", "enter")
    app.step()
    assert [t.name for t in sc.watch.targets] == ["up.test", "gone.test", "new.test"]
    assert store.load("netwatch")["targets"] == ["up.test", "gone.test", "new.test"]
    app.feed("up", "d")
    app.step()
    assert [t.name for t in sc.watch.targets] == ["up.test", "new.test"]
    app.feed("space")
    app.step()
    assert sc.paused and "paused" in app.step()
    assert "up.test" in sc.summary() and "loss 0%" in sc.summary()
    again = NetwatchScene(store=store, prober=prober, counter_reader=lambda: {})
    assert [t.name for t in again.watch.targets] == ["up.test", "new.test"]


def test_the_screen_probes_on_its_own(tmp_path):
    from hearthglyph.bench.netwatch_ui import NetwatchScene
    sc = NetwatchScene(["fast.test"], every=0.05, prober=_scripted({"fast.test": [5.0]}),
                       counter_reader=lambda: {}, store=Store("hearthglyph-test", folder=tmp_path))
    app = App(sc, headless=(100, 24))
    app.step()
    assert app.wait_until(lambda: sc.watch.rounds >= 3, 5)
    assert sc.watch.targets[0].state == "up"


# ----------------------------------------------------------- command line
def test_the_command_line(capsys):
    from hearthglyph.__main__ import main
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    try:
        assert main(["netwatch", f"127.0.0.1:{port}", "--rounds", "2", "--every", "0.05"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("  1  127.0.0.1:") and f"127.0.0.1:{port}" in out and "up" in out
        assert main(["netwatch", f"127.0.0.1:{port}", "no-such-host.invalid", "--rounds", "3", "--every", "0.05",
                     "--format", "json"]) == 1
        got = json.loads(capsys.readouterr().out)
        assert [t["state"] for t in got["targets"]] == ["up", "down"] and got["alerts"][0]["level"] == "bad"
    finally:
        srv.close()
    with pytest.raises(SystemExit):
        main(["netwatch", "--rounds", "2"])
    with pytest.raises(SystemExit):
        main(["netwatch", "a.test", "--every", "0"])
