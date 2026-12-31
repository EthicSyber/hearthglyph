"""The store that keeps events: each once, only for this account, and no more than it's told to."""
import datetime as dt
import io
import json
import os
import sqlite3
import stat
import threading
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import logstore, ownlog
from hearthglyph.bench.logs import Event, LogError, LogFile, read_logs
from hearthglyph.bench.logstore import GIGABYTE, LogStore, StoreError, age_words, parse_limits, size_words
from hearthglyph.term.logs import QueryError

NOW = dt.datetime.now().astimezone().replace(microsecond=250_000)
HOUR = dt.timedelta(hours=1)


def line(when, words):
    return f"{when:%Y-%m-%dT%H:%M:%S%z} box sshd[7]: {words}\n"


FAILED, WELCOME = "Failed password for ana from 203.0.113.9 port 40022 ssh2", "Accepted password for ana from 203.0.113.9 port 40023 ssh2"


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as got:
        yield got


@pytest.fixture
def log(tmp_path):
    path = tmp_path / "auth.log"
    path.write_text(line(NOW - 3 * HOUR, FAILED) * 3 + line(NOW - 2 * HOUR, WELCOME), encoding="utf-8")
    return path


# ----------------------------------------------------------------- each event once
def test_a_log_read_twice_is_there_once(store, log):
    got = store.add_logs([log])
    assert (got.read, got.added, got.already, len(got.files)) == (4, 4, 0, 1) and len(store) == 4                 # a line that's there three times is three events
    got = store.add_logs([log])
    assert (got.read, got.added, got.already) == (4, 0, 4)
    with log.open("a", encoding="utf-8") as f:
        f.write(line(NOW - HOUR, FAILED))
    assert store.add_logs([log]).added == 1 and len(store) == 5


def test_events_come_back_as_they_were(store, log):
    store.add_logs([log])
    before = read_logs([log]).events
    assert list(store.events()) == before and before[0].what == "sign-in-failed" and before[0].more["method"] == "password"
    odd = Event(NOW, "error", "", "h", "p", "u", "192.0.2.1", 80, "half \ud800 a letter\0end", 1 << 70, "JSON", {"a": 1.5, "list": [1, None], "b": True, "\ud800": "x"}, "raw \ud800 " + "z" * 300)
    store.add([odd])
    back = list(store.events())[-1]
    assert back.raw == odd.raw and back.more == odd.more and back.message == "half ? a letter\u2400end" and back.pid == 0 and back.when == NOW


def test_the_same_event_written_in_two_ways(store):
    when = NOW - HOUR
    xml = Event(when, "info", "sign-in", "PC", "Security-Auditing", log="Windows Security", more={"record": 9, "event": 4624}, raw="<Event a='1'/>")
    evtx = Event(when, "info", "sign-in", "PC", "Security-Auditing", log="Windows Security", more={"record": 9, "event": 4624}, raw='<Event a="1"/>')
    assert store.add([xml]).added == 1 and store.add([evtx]).already == 1
    assert store.add([Event(when, host="PC", log="Windows System", more={"record": 9})]).added == 1
    mac = [Event(when, program="sudo", pid=5, message="Reading config", log="macOS log", raw=x) for x in ("{1}", "{2}")]
    assert store.add(mac[:1]).added == 1 and store.add(mac[1:]).already == 1


def test_what_just_happened_is_always_added(store):
    same = Event(None, message="ready", raw="ready")
    assert [store.add([same]).added, store.add([same]).added, store.add([same, same], new=True).added, store.add([same], new=True).added] == [1, 0, 2, 1]
    assert len(store) == 4 and all(e.when is None for e in store.events())


# ----------------------------------------------------------------- what's looked for
def test_reading_part_of_it(store, log):
    store.add_logs([log])
    got = store.read("what = sign-in-failed")
    assert len(got.events) == 3 and got.read == 4 and "the store has 4 events" in got.notes[0]
    assert [e.what for e in store.read(since=NOW - 2.5 * HOUR).events] == ["sign-in"] == [e.what for e in store.events(since=NOW - 2.5 * HOUR)]
    assert len(list(store.events(until=NOW - 2.5 * HOUR))) == 3
    got = store.read(most=2)
    assert [e.what for e in got.events] == ["sign-in-failed", "sign-in"] and got.left_out == 2
    with pytest.raises(QueryError):
        store.read("hots = box")


def test_adding_only_what_fits(store, log):
    assert store.add_logs([log], "what = sign-in").added == 1
    assert store.add_logs([log], until=NOW - 2.5 * HOUR).added == 3
    with pytest.raises(QueryError):
        store.add_logs([log], "what = ")


def test_events_in_order_of_time_and_those_without_one(store):
    a, b, c = (Event(t, message=m, raw=m) for t, m in ((NOW - HOUR, "a"), (None, "goes with a"), (NOW - 2 * HOUR, "earlier")))
    ahead = Event(NOW + 90 * 24 * HOUR, message="a clock that's ahead", raw="x")
    store.add([a, b, c])
    store.add([ahead])
    assert [e.message for e in store.events()] == ["earlier", "a", "goes with a", "a clock that's ahead"]
    store.set_limits(age=1800)
    assert [e.message for e in store.events()] == ["a clock that's ahead"]


def test_logs_that_cant_be_read(store, tmp_path, log):
    with pytest.raises(LogError, match="no file"):
        store.add_logs([tmp_path / "none"])
    bad = tmp_path / "x.bin"
    bad.write_bytes(b"\x7fELF\0\0")
    with pytest.raises(LogError, match="isn't a log"):
        store.add_logs([bad])
    folder = tmp_path / "some"
    folder.mkdir()
    bad.rename(folder / "x.bin")
    log.rename(folder / "auth.log")
    got = store.add_logs([folder])
    assert got.added == 4 and "isn't a log" in got.problems[0] and len(got.files) == 1

    class Stops(LogFile):
        def _events(self):
            yield Event(NOW, message="one", raw="one")
            raise LogError("it stopped")
    got = store.add_logs([Stops([], "broken")])
    assert got.problems == ["it stopped"] and got.added == 1           # what was read before that is kept


# ----------------------------------------------------------------- how much it keeps
def many(n, start=0):
    return [Event(NOW - HOUR + dt.timedelta(milliseconds=i), "info", message=f"event {i} " + "words " * 30, raw=os.urandom(300).hex()) for i in range(start, start + n)]


def test_the_oldest_go_when_its_full(store):
    assert store.limits == (2 * GIGABYTE, 0)
    assert store.set_limits(size=1_000_000) == 0
    got = store.add(many(6000))
    assert got.added == 6000 and got.removed == 6000 - len(store) > 0 and store.size <= 1_000_000
    left = [e.message for e in store.events()]
    assert left == [e.message for e in many(6000)[-len(left):]]
    assert store.path.stat().st_size < 1_300_000


def test_what_gets_too_old_goes_and_isnt_added(store, log):
    store.add_logs([log])
    assert store.set_limits(age=int(2.5 * 3600)) == 3 and len(store) == 1
    got = store.add_logs([log])
    assert (got.too_old, got.already, got.added) == (3, 1, 0)
    assert store.set_limits(age=0) == 0 and store.add_logs([log]).added == 3


def test_what_goes_is_overwritten(store):
    store.add([Event(NOW - 9 * HOUR, message="a-secret-word", raw="a-secret-word"), Event(NOW, message="b", raw="b")])
    store.set_limits(age=3600)
    store.close()
    assert b"a-secret-word" not in store.path.read_bytes() and not store.path.with_name("logs.db-wal").exists()


def test_limits_in_words():
    assert parse_limits("90d,2GB") == (2 * GIGABYTE, 90 * 86400) and parse_limits("1.5 mb") == (1_500_000, None) and parse_limits("forever") == (None, 0)
    for text, words in (("", "can't read"), ("5", "can't read"), ("5x", "can't read"), ("0d", "nothing"), ("10KB", "1MB or more"), ("1d,2d", "twice"), ("forever,1d", "twice")):
        with pytest.raises(StoreError, match=words):
            parse_limits(text)
    assert [size_words(n) for n in (12, 1500, 2 * GIGABYTE)] == ["12 bytes", "1.5 KB", "2 GB"]
    assert [age_words(n) for n in (86400, 7200, 90)] == ["1 day", "2 hours", "90 seconds"]


def test_a_store_of_the_first_version_is_brought_up_to_date(tmp_path):
    path = tmp_path / "logs.db"
    with LogStore(path) as store:
        store.add([Event(NOW, message="a", raw="a", more={"colour": "red"})])
    db = sqlite3.connect(path)
    db.execute("DROP TABLE names")
    db.execute("PRAGMA user_version = 1")
    db.commit()
    db.close()
    with LogStore(path) as store:
        assert "colour" in store.names and store.count("colour = red") == 1


# ----------------------------------------------------------------- the file itself
@pytest.mark.skipif(os.name != "posix", reason="Windows keeps a user's folder to that user")
def test_only_this_account_can_read_it(tmp_path):
    path = tmp_path / "new" / "deep" / "logs.db"
    with LogStore(path) as store:
        store.add(many(3))
        files = [x for x in path.parent.iterdir()]
        assert len(files) == 3 and all(stat.S_IMODE(x.stat().st_mode) == 0o600 for x in files)
    path.chmod(0o644)
    LogStore(path).close()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_made_with_sudo_in_somebodys_folder_its_theirs(tmp_path, monkeypatch):
    given = []
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "fchown", lambda fd, user, group: given.append(user), raising=False)
    monkeypatch.setattr(os, "chown", lambda path, user, group, follow_symlinks: given.append(user), raising=False)
    LogStore(tmp_path / "new" / "logs.db").close()
    owner = tmp_path.stat().st_uid
    assert given == ([owner, owner] if owner else [])


def test_files_that_arent_a_store(tmp_path):
    with pytest.raises(StoreError, match="no store at"):
        LogStore(tmp_path / "none.db", create=False)
    with pytest.raises(StoreError, match="is a folder"):
        LogStore(tmp_path)
    words = tmp_path / "words.txt"
    words.write_text("not a database, only words " * 99, encoding="utf-8")
    with pytest.raises(StoreError, match="some other kind"):
        LogStore(words)
    other = tmp_path / "other.db"
    db = sqlite3.connect(other)
    db.execute("CREATE TABLE mine (x)")
    db.close()
    with pytest.raises(StoreError, match="something else"):
        LogStore(other)
    assert words.read_text(encoding="utf-8").startswith("not a database")
    path = tmp_path / "logs.db"
    LogStore(path).close()
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(StoreError, match="newer"):
        LogStore(path)


def test_two_programs_at_once(tmp_path):
    path, wrong = tmp_path / "logs.db", []

    def work(n):
        try:
            with LogStore(path) as store:
                for i in range(5):
                    store.add(many(40, 1000 * n + 40 * i))
        except Exception as e:                                         # noqa: BLE001 - told below
            wrong.append(e)
    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with LogStore(path) as store:
        assert wrong == [] and len(store) == 800


# ----------------------------------------------------------------- the command
def test_the_command(tmp_path, monkeypatch, capsys, log):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))

    def run(*args):
        code = main(["logs", *args])
        out = capsys.readouterr()
        return code, out.out, out.err
    code, out, err = run(str(log), "--store")
    assert code == 0 and out.startswith("added 4 events to ") and "logs.db" in out and "the store has 4 events" in err and "up to 2 GB" in err
    assert "there already: 4" in run(str(log), "--store")[2]
    code, out, _ = run("--stored", "--filter", "what = sign-in", "--format", "json")
    assert code == 0 and [e["user"] for e in json.loads(out)] == ["ana"]
    assert "Accepted password" in run("--stored", "--format", "text", "--since", "150m")[1]
    code, out, err = run("--limit", "2h,1GB")
    assert out == "deleted 4 events that were over that\n" and "up to 1 GB, for 2 hours" in err
    assert "too old to keep, as the store keeps 2 hours: 4" in run(str(log), "--store")[2]
    other = tmp_path / "other.db"
    assert run(str(log), "--store", "--store-file", str(other))[1] == f"added 4 events to {other}\n"
    monkeypatch.setattr(ownlog, "own_logs", lambda since, until, everything: ([LogFile([line(NOW, FAILED)], "this computer")], ["a note"], ["a problem"]))
    code, out, err = run("--store", "--store-file", str(other))
    assert "added 1 event to" in out and "a note" in err and "not read: a problem" in err


def test_what_the_command_wont_do(tmp_path, monkeypatch, capsys, log):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    for args, words in ((["--stored"], "no store at"), (["--stored", "x"], "without files"), (["--store", "--follow"], "--follow"), (["--store-file", "x"], "goes with"),
                        (["--limit", "5x"], "can't read"), ([str(log), "--limit", "5d"], "goes with --store"), (["--store", "--format", "json"], "--stored --format")):
        with pytest.raises(SystemExit):
            main(["logs", *args])
        assert words in capsys.readouterr().err
    assert not (tmp_path / "data").exists()


def test_files_can_come_after_an_option(tmp_path, capsys, log):
    other = tmp_path / "b.log"
    other.write_text(line(NOW, WELCOME), encoding="utf-8")
    assert main(["logs", str(log), "--format", "text", str(other)]) == 0 and capsys.readouterr().out.count("Accepted") == 2
    assert main(["--format", "text", "logs", str(log)]) == 0 and capsys.readouterr().out.count("Accepted") == 1
    assert main(["logs", "--store", "--store-file", str(tmp_path / "x.db"), str(log)]) == 0
    with pytest.raises(SystemExit):
        main(["logs", str(log), "--not-an-option", "x"])
    assert "unrecognized arguments: --not-an-option" in capsys.readouterr().err


def test_a_python_without_sqlite(tmp_path, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "sqlite3", None)
    with pytest.raises(StoreError, match="no sqlite"):
        LogStore(tmp_path / "x.db")


def test_adding_a_lot_is_quick(store):
    start = time.monotonic()
    store.add(many(10_000))
    store.add([Event(None, message="same", raw="same")] * 5000, new=True)
    assert time.monotonic() - start < 20 and len(store) == 15_000 and logstore.store_path().name == "logs.db"


def test_deleting_what_fits(store, tmp_path, monkeypatch, capsys):
    store.add([Event(NOW + dt.timedelta(seconds=n), message=f"m{n}", raw=f"{n}", more={"via": "pc" if n % 2 else "mac"}) for n in range(1000)])
    assert store.remove('via == "none of them"') == 0 and store.remove('via == "pc"') == 500 == len(store) and not store.count('via == "pc"')
    assert store.remove("message ~ '^m1?0$'") == 2 and store.remove(since=NOW + dt.timedelta(seconds=900)) == 50 and len(store) == 448
    with pytest.raises(QueryError):
        store.remove("nothing_like_it = 1")
    where = ["logs", "--stored", "--store-file", str(store.path), "--filter", "m2", "--remove"]
    n = store.count("m2")
    with pytest.raises(SystemExit):
        main(where)
    assert "--yes" in capsys.readouterr().err and len(store) == 448
    for answer, left in (("\n", 448), ("y\n", 448 - n)):
        monkeypatch.setattr("sys.stdin", type("Someone", (io.StringIO,), {"isatty": lambda self: True})(answer))
        assert main(where) == (left == 448) and f"{n} of the store's 448" in capsys.readouterr().err and len(store) == left
    assert main([*where[:-2], "m3", "--remove", "--yes"]) == 0 and "deleted" in capsys.readouterr().out
    assert main([*where, "--yes"]) == 1 and "nothing was deleted" in capsys.readouterr().err
    for wrong in (["--stored", "--remove"], ["--remove", "--filter", "x"], ["--stored", "--remove", "--filter", "x", "--by", "host"]):
        with pytest.raises(SystemExit):
            main(["logs", *wrong])
        assert "--remove deletes some" in capsys.readouterr().err
