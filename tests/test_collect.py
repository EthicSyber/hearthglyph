"""The collector: it gathers events into the store, and carries on where it left off."""
import datetime as dt
import os
import signal
import socket
import subprocess
import sys
import threading
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import collect
from hearthglyph.bench.collect import Collector, _apart, parse_port, syslog_event
from hearthglyph.bench.logs import Event, LogError
from hearthglyph.bench.logsearch_ui import SearchScene
from hearthglyph.bench.logstore import LogStore
from hearthglyph.term import App

NOW = dt.datetime(2026, 12, 31, 10, 0, 0).astimezone()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(collect, "_WAIT", 0.02)
    monkeypatch.setattr(collect, "_LINGER", 0.1)


class Running:
    """A collector at work in the background."""

    def __init__(self, tmp_path, **kw):
        self.path = tmp_path / "logs.db"
        self.said = []
        self.over = False
        self.error = None
        self.collector = Collector(self.path, problem=self.said.append, **{"own": False, **kw})
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def work(self):
        try:
            self.collector.run(lambda: self.over)
        except Exception as e:
            self.error = e

    def words(self):
        try:
            with LogStore(self.path, create=False) as store:
                return [e.message for e in store.events()]
        except LogError:
            return []

    def until(self, fits):
        end = time.monotonic() + 15
        while not fits():
            assert time.monotonic() < end and self.error is None, (self.words(), self.said, self.error)
            time.sleep(0.02)

    def stop(self):
        self.over = True
        self.thread.join(15)
        assert not self.thread.is_alive()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stop()


def line(words, second=0):
    return f"2026-12-30T10:00:{second:02d}+00:00 box app[7]: {words}\n"


def add(path, *words):
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.writelines(line(w) for w in words)


def aside(path, name):
    """Give a file another name. On Windows that waits until nobody has it open."""
    for _ in range(200):
        try:
            os.rename(path, path.with_name(name))
            return
        except PermissionError:
            time.sleep(0.01)
    os.rename(path, path.with_name(name))


# ------------------------------------------------------------------------- files
@pytest.mark.parametrize("closed", [False, True])
def test_a_file_as_it_grows_is_put_aside_and_goes_on(tmp_path, monkeypatch, closed):
    if closed:                                                         # as on Windows, where a file that's open can't get another name
        init = collect._Grown.__init__
        monkeypatch.setattr(collect._Grown, "__init__", lambda self, *a, **k: (init(self, *a, **k), setattr(self, "let_go", True))[0])
    log = tmp_path / "app.log"
    add(log, "one", "same", "same", "two")
    with Running(tmp_path, files=[log]) as r:
        r.until(lambda: len(r.words()) == 4)
        add(log, "same", "three")                                      # another of the same is another event
        r.until(lambda: r.words().count("same") == 3 and "three" in r.words())
        with log.open("a", encoding="utf-8") as f:
            f.write("2026-12-30T10:00:00+00:00 box app[7]: ha")
        time.sleep(0.2)
        assert "ha" not in r.words()                                   # not until it's all there
        with log.open("a", encoding="utf-8") as f:
            f.write("lf\n")
        r.until(lambda: "half" in r.words())
        aside(log, "app.log.1")
        add(tmp_path / "app.log.1", "late")
        add(log, "new")
        r.until(lambda: "new" in r.words())
        assert "late" in r.words()
    n = len(r.words())
    with Running(tmp_path, files=[log]) as r:
        add(log, "newer")
        r.until(lambda: "newer" in r.words())
        assert len(r.words()) == n + 1
        with log.open("r+b") as f:                                     # emptied where it is
            f.truncate(0)
        r.until(lambda: r.collector.gathering[0].added == 1)
        time.sleep(0.2)
        add(log, "after")
        r.until(lambda: "after" in r.words())
    with LogStore(tmp_path / "logs.db") as store:                      # adding it by hand as well adds nothing
        assert store.add_logs([log]).added == 0 and store.add_logs([tmp_path / "app.log.1"]).added == 0


def test_what_was_put_aside_while_it_was_stopped(tmp_path):
    log = tmp_path / "app.log"
    (tmp_path / "app.log.old").write_text(line("not of ours"), encoding="utf-8")
    add(log, "one")
    with Running(tmp_path, files=[log]) as r:
        r.until(lambda: r.words() == ["one"])
    add(log, "two")
    os.rename(log, tmp_path / "app.log.2")
    add(tmp_path / "app.log.1", "three")
    add(log, "four")
    for n, name in enumerate(("app.log.2", "app.log.1", "app.log")):
        os.utime(tmp_path / name, (1_700_000_000 + n, 1_700_000_000 + n))
    with Running(tmp_path, files=[log]) as r:
        r.until(lambda: len(r.words()) == 4)
    assert sorted(r.words()) == ["four", "one", "three", "two"] and not r.said
    log.write_text(line("something else"), encoding="utf-8")           # the one that was read is nowhere now
    with Running(tmp_path, files=[log]) as r:
        r.until(lambda: "something else" in r.words())
    assert "was replaced while nothing was gathering" in r.said[0]


def test_a_place_is_written_with_the_events_or_not_at_all(tmp_path):
    with LogStore(tmp_path / "a.db") as store:
        assert store.noted("x") is None
        store.add([Event(NOW, message="a", raw="a")], new=True, note=("x", {"at": 5}))
        assert store.noted("x") == {"at": 5} and store.newest == 1

        def broken():
            yield Event(NOW, message="b", raw="b")
            raise ValueError
        with pytest.raises(ValueError):
            store.add(broken(), new=True, note=("x", {"at": 6}))
        assert store.noted("x") == {"at": 5} and len(store) == 1
        store.add([], note=("x", [1]))
        assert store.noted("x") == [1] and store.limits[1] == 0


def test_only_one_at_a_time_and_only_what_fits(tmp_path):
    log = tmp_path / "app.log"
    add(log, "one", "two")
    with Running(tmp_path, files=[log], where="message = two") as r:
        r.until(lambda: r.words() == ["two"])
        with pytest.raises(LogError, match="another collector"):
            Collector(r.path, [log], own=False).run()
    with pytest.raises(LogError, match="nothing here to gather"):
        Collector(r.path, own=False).run()
    with pytest.raises(LogError, match="is a folder"):
        Collector(r.path, [tmp_path], own=False)
    with pytest.raises(LogError, match="there's no file"):
        Collector(r.path, [tmp_path / "none"], own=False)
    if os.name == "posix":
        assert (tmp_path / "logs.db.lock").stat().st_mode & 0o077 == 0


# ---------------------------------------------------------------- its own log
def test_its_own_log_since_the_last_time(tmp_path, monkeypatch):
    now = dt.datetime.now().astimezone()

    def event(n):
        return Event(now + dt.timedelta(microseconds=n), message=f"own {n}", program="p", pid=n, log="systemd journal", raw=f"{n}")
    asked, live, broken = [], [event(3), event(4)], []

    class Log(list):
        name, optional = "it", False

    def own_logs(since, *a):
        asked.append(since)
        return [Log([event(1), event(2), event(3)])], [], []

    def follow_logs(stop, **kw):
        yield from live
        if broken:
            broken.pop()
            raise LogError("it broke off")
        while not stop():
            time.sleep(0.01)
    monkeypatch.setattr(collect, "own_logs", own_logs)
    monkeypatch.setattr(collect, "follow_logs", follow_logs)
    monkeypatch.setattr(collect, "own_notes", lambda *a: ["a note"])
    began = time.time()
    with Running(tmp_path, own=True, system="darwin") as r:
        r.until(lambda: len(r.words()) == 4)                           # the one that was in both is there once
        assert r.collector.notes == ["a note"] and r.collector.gathering[0].name == "this Mac"
    assert 3500 < began - asked[0].timestamp() < 3700                  # an hour, the first time
    broken.append(1)
    with Running(tmp_path, own=True, system="darwin") as r:
        r.until(lambda: len(asked) == 3)                               # it broke off, so it's begun again
    assert r.said == ["this Mac: it broke off"] and len(r.words()) == 4
    assert all(50 < time.time() - x.timestamp() < 90 for x in asked[1:])


# ------------------------------------------------------------------------ syslog
def test_what_devices_send():
    def read(text):
        return syslog_event(text, "192.168.1.1", NOW)
    e = read("<34>Dec 31 09:59:58 router sshd[12]: Failed password for ana from 203.0.113.9 port 40022 ssh2\n")
    assert (e.host, e.program, e.what, e.level, e.more["sender"], e.when.second) == ("router", "sshd", "sign-in-failed", "crit", "192.168.1.1", 58)
    e = read("<134>1 2026-12-31T09:59:58.5Z gw dhcpd 7 - - DHCPACK on 192.168.1.20")
    assert (e.host, e.program, e.pid, e.message, e.level) == ("gw", "dhcpd", 7, "DHCPACK on 192.168.1.20", "info")
    e = read("<30>dnsmasq[12]: query A x")                             # neither a time nor a name
    assert (e.host, e.program, e.pid, e.message, e.when, e.level) == ("192.168.1.1", "dnsmasq", 12, "query A x", NOW, "info")
    e = read("<4>Dec 31 09:59:58 kernel: eth0 up")                     # a time, and no name
    assert (e.host, e.program, e.message) == ("192.168.1.1", "kernel", "eth0 up")
    e = read("<189>Dec 31 2026 09:59:58: %SYS-5-CONFIG_I: Configured")
    assert e.when.second == 58 and "Configured" in e.message
    e = read("<30>1 1970-01-01T00:00:09Z gw app - - - hello")          # a clock that was never set
    assert e.when == NOW and e.more["said_time"].startswith("19") and e.message == "hello"
    e = read('<13>{"level": "error", "msg": "it broke"}')
    assert e.level == "error" and e.message == "it broke"
    for text in ("", "<", "<999>", "<13>", "<13>1 ", "\x1b[31m", "x" * 70_000, "<13>1 - - - - - -", "Dec 31 25:00:00 a: b"):
        assert read(text).host == "192.168.1.1"


def test_messages_one_after_another():
    assert _apart(b"<1>a\n<2>b\n<3") == ([b"<1>a", b"<2>b"], b"<3")
    assert _apart(b"5 <1>ab6 <2>a\nb4 <") == ([b"<1>ab", b"<2>a\nb"], b"4 <")
    assert _apart(b"12") == ([], b"12") and _apart(b"") == ([], b"")
    assert [len(x) for x in _apart(b"x" * 150_000)[0]] == [65_536, 65_536]


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_file_that_was_empty_is_known_again(tmp_path):
    """Nothing in it yet when it was last seen, then written to and put aside while nothing was gathering."""
    log = tmp_path / "app.log"
    log.write_text("", encoding="utf-8")
    with Running(tmp_path, files=[log]) as c:
        def seen():
            with LogStore(c.path) as store:
                return store.noted(f"gathered: {log}")
        c.until(seen)
    log.write_text(line("one"), encoding="utf-8")
    log.rename(tmp_path / "app.log.1")
    log.write_text(line("two"), encoding="utf-8")
    with Running(tmp_path, files=[log]) as c:
        c.until(lambda: len(c.words()) == 2)
    assert c.words() == ["one", "two"]


def test_syslog_over_the_network(tmp_path):
    port = free_port()
    with Running(tmp_path, syslog=[("127.0.0.1", port)]) as r:
        r.until(lambda: r.collector.gathering)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
            u.sendto(b"<13>a: over udp", ("127.0.0.1", port))
            u.sendto(b"\0\r\n", ("127.0.0.1", port))
        with socket.create_connection(("127.0.0.1", port), 5) as t:
            t.sendall(b"<13>a: over tcp\n14 <13>b: counted<13>c: cut")
        r.until(lambda: len(r.words()) == 4)
        assert set(r.words()) == {"over udp", "over tcp", "counted", "cut"} and r.collector.senders == {"127.0.0.1"}
        with pytest.raises(LogError, match="can't take syslog"):
            Collector(tmp_path / "other.db", own=False, syslog=[("127.0.0.1", port)]).run()


def test_whose_syslog_is_taken(tmp_path, monkeypatch):
    said = []
    c = Collector(tmp_path / "a.db", own=False, problem=said.append)
    assert [c._taken(x) for x in ("192.168.1.1", "10.1.2.3", "::1", "fe80::1%eth0", "::ffff:10.0.0.1", "8.8.8.8", "8.8.8.8", "?")] == [True] * 5 + [False] * 3
    assert len(said) == 1 and "--allow 8.8.8.8" in said[0]
    c = Collector(tmp_path / "a.db", own=False, allow=["8.8.8.0/24", "10.0.0.1"])
    assert [c._taken(x) for x in ("8.8.8.8", "10.0.0.1", "10.0.0.2")] == [True, True, False]
    monkeypatch.setattr(collect, "_AT_ONCE", 5)
    monkeypatch.setattr(collect, "_MOST_A_SECOND", 0)
    for n in range(20):
        c._came(b"<13>a: x", "10.0.0.1")
    c._came(b"<13>a: x", "10.0.0.2")                                   # one that sends too much is no trouble to another
    assert len(c._waiting) == 6 and c._dropped == {"10.0.0.1": 15}


def test_too_much_is_written_down(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "_AT_ONCE", 3)
    monkeypatch.setattr(collect, "_MOST_A_SECOND", 0)
    port = free_port()
    with Running(tmp_path, syslog=[("127.0.0.1", port)]) as r:
        r.until(lambda: r.collector.gathering)
        with socket.create_connection(("127.0.0.1", port), 5) as t:
            t.sendall(b"<13>a: x\n" * 10)
        r.until(lambda: len(r.words()) == 3)
    assert r.words().count("x") == 3 and "7 of its messages were left out" in r.words()[-1] and len(r.said) == 1


def test_ports():
    assert parse_port("5514") == ("", 5514) and parse_port("192.168.1.10:514") == ("192.168.1.10", 514) and parse_port("[::1]:9") == ("::1", 9)
    for bad in ("", "0", "70000", "a:5", "1.2.3:5", "access.log"):
        with pytest.raises(LogError):
            parse_port(bad)


# ------------------------------------------------------------- the command, and the screen
@pytest.mark.skipif(os.name != "posix", reason="Windows has no such signal")
def test_the_command(tmp_path):
    log = tmp_path / "app.log"
    add(log, "one")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path), "HEARTHGLYPH_DATA_DIR": str(tmp_path / "data")}
    child = subprocess.Popen([sys.executable, "-m", "hearthglyph", "logs", str(log), "--collect", "--not-own", "--limit", "5MB", "--store-file", str(tmp_path / "s.db")],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env)
    try:
        assert "until ctrl+c: app.log" in child.stderr.readline()
        end = time.monotonic() + 20
        while time.monotonic() < end:
            with LogStore(tmp_path / "s.db") as store:
                if len(store):
                    break
            time.sleep(0.05)
        child.send_signal(signal.SIGTERM)
        out, err = child.communicate(timeout=20)
    finally:
        child.kill()
    assert child.returncode == 0 and "added 1 event in" in out and "app.log: 1 added" in err and "up to 5 MB" in err


def test_what_the_command_wont_do(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    for args, words in ((["--syslog"], "go with --collect"), (["--collect", "--allow", "10.0.0.0/8"], "goes with --syslog"), (["--collect", "--follow"], "--collect adds"),
                        (["--collect", "--not-own"], "nothing here to gather"), (["--collect", "--syslog", "app.log"], "takes a port"),
                        (["--collect", "--syslog", "--allow", "here"], "--allow:"), (["--collect", "none.log"], "no file")):
        with pytest.raises(SystemExit):
            main(["logs", *args])
        assert words in capsys.readouterr().err


def test_the_screen_keeps_up(tmp_path):
    path = tmp_path / "s.db"
    with LogStore(path) as store:
        store.add([Event(NOW, message="one", raw="one"), Event(NOW, message="two", raw="two")])
        app = App(SearchScene(path), headless=(130, 36))
        app.step()
        scene = app.scene
        assert app.wait_until(lambda: scene.total == 2 and not scene.finding)
        app.feed("f")
        assert "keeping up" in app.step()
        store.add([Event(NOW + dt.timedelta(1), message="three", raw="three")])
        scene._look()
        assert app.wait_until(lambda: scene.total == 3 and not scene.finding) and scene.current.message == "three"
        app.feed("up", "f")
        app.step()
        store.add([Event(NOW + dt.timedelta(2), message="four", raw="four")])
        scene._look()
        app.step()
        assert not scene.live and not scene.finding and scene.current.message == "two" and "keeping up" not in app.step()
        app.feed("f")
        app.step()
        assert app.wait_until(lambda: scene.total == 4 and not scene.finding)


@pytest.mark.skipif(os.name == "nt", reason="Windows won't let an open file's name be taken")
def test_put_aside_twice_before_it_was_noticed(tmp_path, monkeypatch):
    """Only one old file is kept, so the second takes the first one's name while the first is still being read."""
    monkeypatch.setattr(collect, "_LINGER", 1.0)
    log, old = tmp_path / "app.log", tmp_path / "app.log.1"
    old.write_text(line("long ago"), encoding="utf-8")
    os.utime(old, (1e9, 1e9))
    log.write_text(line("one"), encoding="utf-8")
    with Running(tmp_path, files=[log]) as c:
        c.until(lambda: c.words() == ["one"])
        time.sleep(0.05)
        for words in ("two", "three"):
            os.replace(log, old)
            log.write_text(line(words), encoding="utf-8")
            time.sleep(0.05)
        c.until(lambda: len(c.words()) == 3)
    assert c.words() == ["one", "two", "three"]
