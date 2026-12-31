"""The forwarder: one computer's events, sent to the collector on another."""
import datetime as dt
import io
import json
import os
import re
import socket
import ssl
import sys
import threading
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import collect, forward
from hearthglyph.bench.collect import Collector
from hearthglyph.bench.forward import Forwarder, Refused, forget_key, keep_key, kept_key, keys, new_key, parse_collector
from hearthglyph.bench.logs import Event, LogError
from hearthglyph.bench.logstore import LogStore

NOW = dt.datetime(2026, 12, 31, 10, 0, 0).astimezone()


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(collect, "_WAIT", 0.02)
    monkeypatch.setattr(collect, "_LINGER", 0.1)
    monkeypatch.setattr(forward, "_WAIT", 0.02)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Working:
    """A collector or a forwarder at work in the background."""

    def __init__(self, what):
        self.what, self.over, self.error = what, False, None
        self.thread = threading.Thread(target=self.work, daemon=True)
        self.thread.start()

    def work(self):
        try:
            self.what.run(lambda: self.over)
        except Exception as e:
            self.error = e

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.over = True
        self.thread.join(20)
        assert not self.thread.is_alive() and self.error is None, self.error


def until(fits, show=lambda: ""):
    end = time.monotonic() + 20
    while not fits():
        assert time.monotonic() < end, show()
        time.sleep(0.02)


@pytest.fixture
def two(tmp_path):
    """Two computers: ``taking()`` runs the collector on one, ``sending()`` the forwarder on the other."""
    class Two:
        store, port, log, said = tmp_path / "all" / "logs.db", free_port(), tmp_path / "app.log", []

        def __init__(self):
            self.store.parent.mkdir()
            self.key = new_key(self.store, "omen")
            self.log.write_text("", encoding="utf-8")

        def taking(self, **kw):
            t = Working(Collector(self.store, own=False, receive=[("127.0.0.1", self.port)], problem=self.said.append, **kw))
            until(lambda: self.answers() or t.error, lambda: t.error)
            return t

        def answers(self):
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", self.port)) == 0

        def forwarder(self, key="", **kw):
            return Forwarder("127.0.0.1", key or self.key, self.port, tmp_path / "waiting.db", files=[self.log], own=False, problem=self.said.append, **kw)

        def sending(self, **kw):
            return Working(self.forwarder(**kw))

        def write(self, *words):
            with open(self.log, "a", encoding="utf-8") as f:
                f.writelines(f"2026-12-30T10:00:00+00:00 box app[7]: {w}\n" for w in words)

        def events(self):
            with LogStore(self.store) as db:
                return list(db.events())

        def words(self):
            return sorted(e.message for e in self.events())
    return Two()


def test_events_arrive_once_with_where_they_came_from(two):
    two.write("one", "two", "two")                             # said twice in the same second: it's there twice
    with two.taking() as t, two.sending() as s:
        until(lambda: len(two.words()) == 3, two.words)
        two.write("three")
        until(lambda: len(two.words()) == 4, two.words)
        until(lambda: s.what.sent == 4)                        # they're in the store a moment before the answer has come back
        assert s.what.connected and t.what.receiver.connected == {"omen"}
    assert two.words() == ["one", "three", "two", "two"]
    e = two.events()[0]
    assert e.more["via"] == "omen" and e.host == "box" and e.program == "app" and e.raw.endswith("one") and e.when.year == 2026
    assert keys(two.store)["omen"]["last"] and not s.what.connected


def test_each_is_counted_where_it_came_from(two, tmp_path):
    """The collector gathers for itself as well, and what another computer sends isn't counted with that."""
    mine = tmp_path / "mine.log"
    mine.write_text("2026-12-30T10:00:00+00:00 mac app[7]: mine\n", encoding="utf-8")
    two.write("one", "two")
    with two.taking(files=[mine]) as t, two.sending():
        until(lambda: len(two.words()) == 3, two.words)
        until(lambda: sum(g.added for g in t.what.gathering) == 3)
        assert {g.name: g.added for g in t.what.gathering} == {"mine.log": 1, "other computers": 2}


def test_its_own_log_catches_up_while_others_send(two, monkeypatch):
    """The Mac's collector stops for a while, and picks up both its own events and the other computer's."""
    now, asked = dt.datetime.now().astimezone(), []
    mine = [Event(now, message="mine 1", program="p", pid=1, log="macOS log", raw="1")]

    class Log(list):
        name, optional = "this Mac", False

    def own_logs(since, *a):
        asked.append(since)
        return [Log(mine)], [], []

    def follow_logs(stop, **kw):
        while not stop():
            time.sleep(0.01)
            yield from ()
    monkeypatch.setattr(collect, "own_logs", own_logs)
    monkeypatch.setattr(collect, "follow_logs", follow_logs)

    def taking():
        t = Working(Collector(two.store, receive=[("127.0.0.1", two.port)], problem=two.said.append, system="darwin"))
        until(lambda: two.answers() or t.error, lambda: t.error)
        return t
    two.write("one")
    with two.sending():
        with taking():
            until(lambda: two.words() == ["mine 1", "one"], two.words)
        two.write("two")
        mine.append(Event(now + dt.timedelta(seconds=1), message="mine 2", program="p", pid=1, log="macOS log", raw="2"))
        with taking() as t:
            until(lambda: len(two.words()) == 4, two.words)
            until(lambda: sum(g.added for g in t.what.gathering) == 2)
            assert {g.name: (g.added, g.already) for g in t.what.gathering} == {"this Mac": (1, 1), "other computers": (1, 0)}
    assert len(asked) == 2 and 0 < (asked[1] - asked[0]).total_seconds() < 3700


def test_they_wait_while_the_collector_cant_be_reached(two, monkeypatch):
    monkeypatch.setattr(forward.secrets, "randbelow", lambda n, real=forward.secrets.randbelow: 0 if n == 500 else real(n))
    two.write("one")
    with two.sending() as s:
        until(lambda: s.what.waiting == 1)
        assert "can't reach the collector" in s.what.wrong and not s.what.connected
    with two.taking():                                         # both have been stopped in between
        two.write("two")
        with two.sending():
            until(lambda: two.words() == ["one", "two"], two.words)
    with two.sending() as s:
        two.write("three")
        until(lambda: s.what.waiting == 1)
        with two.taking():
            until(lambda: two.words() == ["one", "three", "two"], two.words)
        two.write("four")
        with two.taking():
            until(lambda: len(two.words()) == 4, two.words)
    assert two.words() == ["four", "one", "three", "two"]


def test_an_answer_that_never_came_doesnt_double_anything(two):
    """The collector has them, and the line breaks before the other end hears of it."""
    two.write("one", "two")
    with two.taking(), two.sending():
        until(lambda: len(two.words()) == 2)
    with LogStore(two.forwarder().path) as db:
        db.note("sent", 0)
    with two.taking(), two.sending() as s:
        until(lambda: s.what.connected)
        two.write("three")
        until(lambda: len(two.words()) == 3)
    assert two.words() == ["one", "three", "two"] and s.what.sent == 1


def test_the_newest_line_of_a_computer_is_the_one_that_counts(two):
    two.write("one")
    with two.taking() as t:
        old, at = two.forwarder()._connect()
        assert at == 0
        new, _ = two.forwarder()._connect()
        ended = []

        def waits():                                           # in a thread of its own: older Pythons take one connection's error for another's in the same thread
            try:
                old.take(5)
            except OSError as e:
                ended.append(e)
        thread = threading.Thread(target=waits, daemon=True)
        thread.start()
        thread.join(10)
        assert len(ended) == 1
        new.send({"events": [], "last": 0})
        assert new.take(5) == {"got": 0} and t.what.receiver.connected == {"omen"}
        old.sock.close()
        new.sock.close()


def test_the_newest_line_where_shutting_one_down_wakes_nobody(two, monkeypatch):
    """As on Windows: what reads the older line has to look for itself."""
    monkeypatch.setattr(socket.socket, "shutdown", lambda self, how: None)
    with two.taking() as t:
        old, _ = two.forwarder()._connect()
        start = time.monotonic()
        new, _ = two.forwarder()._connect()
        assert time.monotonic() - start < 8 and t.what.receiver.connected == {"omen"}
        with pytest.raises(OSError):
            old.take(5)
        old.sock.close()
        new.sock.close()


def test_a_wrong_key_adds_nothing(two, tmp_path):
    with two.taking():
        fingerprint, _ = forward._read_key(two.key)
        made_up = "hearth-" + forward.base64.urlsafe_b64encode(fingerprint + b"x" * 18 + b"\0").decode()
        with pytest.raises(Refused, match="doesn't know that key"):
            two.forwarder(made_up).check()
        two.forwarder().check()
        line, _ = two.forwarder()._connect()
        forget_key(two.store, "omen")                          # taken back while it's connected
        line.send({"events": [forward._packed_event(Event(message="late", raw="late"))], "last": 1})
        assert "taken that key back" in line.take(5)["no"]
        line.sock.close()
        with pytest.raises(Refused):
            two.forwarder().check()
    assert two.words() == [] and any("has no key that fits" in x for x in two.said)


def test_nothing_is_said_to_another_collector(two, tmp_path):
    """Something else answers at the address: not even the key is sent to it."""
    path, _ = forward._own_certificate(tmp_path / "other.db")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(path)
    heard = []
    with socket.create_server(("127.0.0.1", two.port)) as door:
        def answer():
            try:
                with context.wrap_socket(door.accept()[0], server_side=True) as line:
                    heard.append(line.recv(100))
            except OSError:                                    # it was hung up on, on Windows perhaps before it was done greeting
                heard.append(b"")
        t = threading.Thread(target=answer, daemon=True)
        t.start()
        with pytest.raises(Refused, match="isn't the collector this key is for"):
            two.forwarder().check()
        t.join(10)
    assert heard == [b""]


def test_what_comes_over_the_line_is_checked(two):
    good = forward._packed_event(Event(message="hello", raw="hello", when=NOW))
    assert forward._unpacked_event(json.loads(json.dumps(good)), "omen").when == NOW
    assert forward._unpacked_event(good, "omen").host == "omen"                # it had none
    for at, wrong in ((0, "now"), (0, 1 << 80), (0, True), (1, 5), (-2, []), (-1, None)):
        bad = list(good)
        bad[at] = wrong
        with pytest.raises(ValueError):
            forward._unpacked_event(bad, "omen")
    for bad in (None, [], good[1:], {"message": "x"}):
        with pytest.raises(ValueError):
            forward._unpacked_event(bad, "omen")
    with two.taking() as t:
        for junk in (b"GET / HTTP/1.1\r\n\r\n", b"", b"\x16\x03\x01\xff\xff" + b"x" * 500):
            with socket.create_connection(("127.0.0.1", two.port)) as s:
                s.sendall(junk)
        for batch in ([], {"events": 5, "last": 1}, {"events": [good], "last": "x"}, {"events": [[1]], "last": 1}, {"last": 1}, {"events": [good], "last": -1}):
            line, _ = two.forwarder()._connect()
            line.send(batch)
            with pytest.raises((OSError, ValueError)):
                line.take(5)
            line.sock.close()
        line, _ = two.forwarder()._connect()
        line.sock.sendall(b"\xff\xff\xff\xff")                 # four gigabytes, it says
        with pytest.raises((OSError, ValueError)):
            line.take(5)
        line.sock.close()
        line, _ = two.forwarder()._connect()
        bomb = forward.zlib.compress(b" " * (forward._UNPACKED + 10))
        line.sock.sendall(len(bomb).to_bytes(4, "big") + bomb)
        with pytest.raises((OSError, ValueError)):
            line.take(5)
        line.sock.close()
        two.forwarder().check()                                # and it's still there for those who behave
        assert t.error is None
    assert two.words() == []


def test_keys(two):
    assert forward._read_key("\n" + two.key[:30] + "\n  " + two.key[30:])       # a terminal may have broken it
    assert forward._read_key("\x16\x1b[200~" + two.key + "\x1b[201~\r") == forward._read_key(two.key) == forward._read_key(f"'{two.key}'") == forward._read_key(two.key * 2)
    for bad in ("", "\x16", "hearth-", two.key[:-1], two.key[:-4], two.key[7:], "hearth-é" + two.key[8:]):
        with pytest.raises(LogError, match="isn't a key, or not all of it"):
            forward._read_key(bad)
    secret = forward._read_key(two.key)[1]
    kept = b"".join(p.read_bytes() for p in two.store.parent.iterdir())
    assert secret not in kept and secret.hex().encode() not in kept               # the store can't give it away
    with pytest.raises(LogError, match="already a key"):
        new_key(two.store, "omen")
    with pytest.raises(LogError, match="can't be a computer's name"):
        new_key(two.store, "a b")
    assert new_key(two.store, "studio")[:20] == two.key[:20] and list(keys(two.store)) == ["omen", "studio"]
    forget_key(two.store, "omen")
    assert list(keys(two.store)) == ["studio"]
    with pytest.raises(LogError, match="no key called omen"):
        forget_key(two.store, "omen")
    keep_key("mac.local", 5515, two.key)
    keep_key("fd00::1", 9, "other")
    assert kept_key("mac.local", 5515) == two.key and kept_key("fd00::1", 9) == "other" and kept_key("mac.local", 1) == ""


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_only_this_account_can_read_them(two, tmp_path):
    keep_key("mac.local", 5515, two.key)
    for p in (two.store.with_name("logs.db.pem"), forward._kept_keys()):
        assert p.stat().st_mode & 0o077 == 0


def test_the_certificate(tmp_path):
    for _ in range(5):                                         # its numbers are as long as they happen to be
        text, der = forward._certificate()
        path = tmp_path / "c.pem"
        path.write_text(text, encoding="ascii")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(path)                          # it says so if the two don't belong together
        context.load_verify_locations(path)
        assert context.get_ca_certs(binary_form=True) in ([der], [])


def test_the_waiting_file_stays_small(two, monkeypatch):
    two.write(*(f"line {i}" for i in range(50)))
    monkeypatch.setattr(forward, "_KEEP_SENT", 0)
    with two.taking(), two.sending() as s:
        until(lambda: len(two.words()) == 50)
        until(lambda: s.what.sent == 50)                       # and it has heard that they arrived
        s.what._tidy()
        with LogStore(s.what.path) as db:
            assert db.count() == 1                             # the newest stays, so that no number is used twice
        two.write("after")
        until(lambda: len(two.words()) == 51)


def test_asking_for_a_key(two, monkeypatch, capsys):
    """On Windows the console reads the line, so that pasting works, and it's told not to show it for as long."""
    from types import SimpleNamespace

    from hearthglyph.term import winconsole
    modes, there = [], [0x1F7]

    class Kernel:
        def SetConsoleMode(self, handle, mode):
            modes.append(mode)
            return 1
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(winconsole, "WindowsConsole", lambda fd: SimpleNamespace(k=Kernel(), hin=1, input_mode=there[0]))
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(fileno=lambda: 0, readline=lambda: two.key + "\n", isatty=lambda: True))
    assert forward._read_key(forward.ask_key()) == forward._read_key(two.key) and "Key: " in capsys.readouterr().err
    assert modes == [0x1F3, 0x1F7]                             # all as it was but for showing it, and then that too

    def no_console(fd):
        raise winconsole.TerminalError("input is not a Windows console")
    monkeypatch.setattr(winconsole, "WindowsConsole", no_console)
    assert forward.ask_key().strip() == two.key
    for text, says in (("", "no key for mac yet"), ("x\n", "it has 1 of the 75 letters")):           # nul says it's a terminal, and ends at once
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(fileno=lambda: 0, readline=lambda text=text: text, isatty=lambda: True))
        with pytest.raises(SystemExit):
            main(["logs", "--forward", "mac"])
        assert says in capsys.readouterr().err


def test_addresses():
    assert parse_collector("192.168.1.10") == ("192.168.1.10", 5515) and parse_collector(" mac.local:99 ") == ("mac.local", 99)
    assert parse_collector("[fd00::1]") == ("fd00::1", 5515) and parse_collector("[fd00::1]:7") == ("fd00::1", 7)
    for bad in ("", "a b", "http://mac", "mac:0", "mac:99999", "fd00::1"):
        with pytest.raises(LogError):
            parse_collector(bad)


def test_the_commands(two, capsys, tmp_path):
    store = ["--store-file", str(tmp_path / "c.db")]
    assert main(["logs", "--list-keys", *store]) in (0, None)
    assert "no computer has a key yet" in capsys.readouterr().err
    assert main(["logs", "--new-key", "omen", *store]) == 0
    out = capsys.readouterr()
    assert re.fullmatch(r"hearth-[\w-]{68}\n", out.out) and "hearthglyph logs --forward" in out.err and "isn't shown again" in out.err
    assert main(["logs", "--list-keys", *store]) == 0
    assert "omen" in (said := capsys.readouterr().out) and "has sent nothing yet" in said
    assert main(["logs", "--forget-key", "omen", *store]) == 0


@pytest.mark.parametrize("args, says", [
    (["--receive"], "--receive goes with --collect"),
    (["--forward", "mac", "--collect"], "goes without --collect"),
    (["--forward", "mac", "--store-file", "x.db"], "goes without --collect"),
    (["--forward", "mac", "--limit", "90d", "--key", "x"], "how large the file"),
    (["--forward", "a b", "--key", "x"], "as a computer's address"),
    (["--forward", "mac", "--key", "x"], "isn't a key"),
    (["--forward", "mac"], "no key for mac yet"),
    (["--forget-key", "nobody"], "no store at"),
    (["--new-key", "a b"], "can't be a computer's name"),
])
def test_what_the_command_wont_do(args, says, capsys, monkeypatch):
    monkeypatch.setattr(sys, "stdin", open(os.devnull, encoding="utf-8"))
    with pytest.raises(SystemExit):
        main(["logs", *args])
    assert re.search(says, capsys.readouterr().err)


def test_a_console_that_is_told_about_codes(two, monkeypatch, capsys):
    """Windows shows escape codes as letters until the console is told, and an old one always does: then there's no line that's written over."""
    from hearthglyph.term import winconsole
    two.write("one")
    for understands in (True, False):
        told = []
        monkeypatch.setattr(winconsole, "enable_vt_output", lambda fd: told.append(fd) or understands)
        err = type("Console", (io.StringIO,), {"isatty": lambda self: True, "fileno": lambda self: 2})()
        with monkeypatch.context() as m:
            m.setattr(sys, "platform", "win32")
            m.setattr(sys, "stderr", err)
            m.setattr(Collector, "run", lambda self, stop: stop())
            assert main(["logs", "--collect", "--not-own", str(two.log)]) == 0
        assert told == [2] and ("\x1b[K" in err.getvalue()) == understands


def test_an_error_is_one_line(two, capsys):
    with pytest.raises(SystemExit) as e:
        main(["logs", "--store-file", str(two.store), "--forget-key", "nobody"])
    assert e.value.code == 2 and capsys.readouterr().err == "hearthglyph: error: there's no key called nobody\n"
