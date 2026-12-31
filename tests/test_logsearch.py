"""Searching the store: it finds just what the filter would, one event after another, and counts them."""
import datetime as dt
import json
import random

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.logs import LEVELS, Event, LogError, read_logs
from hearthglyph.bench.logsearch import SEARCHES, Search, count_by, fields_in, find_search, forget_search, over_time, parse_step, save_search, saved_searches
from hearthglyph.bench.logstore import LogStore
from hearthglyph.term.logs import QueryError, compile_query, query_tree

NOW = dt.datetime.now().astimezone().replace(microsecond=250_000)
HOUR = dt.timedelta(hours=1)


def some():
    """Events with what's likely to trip up a search in a database."""
    return [
        Event(NOW - 5 * HOUR, "warn", "sign-in-failed", "web1", "sshd", "ana", "203.0.113.9", 40022, "Failed password for ana", 7, "system log", {"method": "password"}, "r1"),
        Event(NOW - 4 * HOUR, "error", "sign-in-failed", "web1", "sshd", "Ana", "203.0.113.10", 22, "Failed 100% of them_all \\ C:\\new", 7, "system log", {"method": "PUBLICKEY"}, "r2"),
        Event(NOW - 4 * HOUR, "crit", "", "Hôte", "prog%", "ÉLODIE", "2001:db8::1", 443, 'a "word" and \'another\'\tand É\nmore', 9, "JSON",
              {"n": 1234567.5, "yes": True, "list": [1, None, "x y"], "in": {"k": "v"}, "é": "Ü", "path": "C:\\a b\\c", "said": 'say "hi"', "i": 22, "User": "other", "nothing": None}, "r3"),
        Event(None, "", "admin", "", "", "0123", "", 0, "0123", 0, "", {}, "r4"),
        Event(NOW - 3 * HOUR, "info", "sign-in", "db", "sshd", "none", "203.0.113.9", 1, "null\0byte", 1, "JSON", {"n": "5", "i": "22", "status": 404}, "r5"),
        Event(NOW, "odd", "request", "web2", "nginx", "", "198.51.100.7", 0, "GET /a[1]*?", 0, "web server", {"status": 200, "bytes": 1e20}, "r6")]


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as got:
        got.add(some())
        yield got


def test_the_store_finds_what_the_filter_does(store):
    events = list(store.events())
    rows, names = [e.row() for e in events], store.names
    chance = random.Random(5)
    words = [v.isoformat(sep=" ") if isinstance(v, dt.datetime) else f"{v:g}" if isinstance(v, float) else str(v) for r in rows for v in r.values() if v is not None]

    def quoted(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def piece():
        w = chance.choice(words)
        at = chance.randrange(len(w))
        return w[at:at + chance.choice((1, 2, 4, 30))]

    def value():
        v = chance.choice((piece(), chance.choice(words), chance.choice(("", "none", "null", "-", "22", "warn", "2026"))))
        if v and chance.random() < 0.2:
            at = chance.randrange(len(v))
            v = v[:at] + chance.choice("*?[%_") + v[at + 1:]
        v = chance.choice((v, v.upper(), v.lower()))
        return v if v.isalnum() and v.lower() not in ("and", "or", "not") and chance.random() < 0.5 else quoted(v)

    def query(deep):
        if deep and chance.random() < 0.6:
            return chance.choice((f"({query(deep - 1)} and {query(deep - 1)})", f"({query(deep - 1)} or {query(deep - 1)})", f"not ({query(deep - 1)})"))
        if chance.random() < 0.3:
            return quoted(piece())
        return f"{quoted(chance.choice(names))} {chance.choice(('=', '!=', '<', '<=', '>', '>=', '~', '!~'))} {value()}"
    tried = 0
    while tried < 3000:
        q = query(chance.choice((0, 0, 1, 2)))
        try:
            fits = compile_query(q, names, {"level": LEVELS})
        except QueryError:                                             # a pattern that doesn't work, or a level there isn't
            continue
        tried += 1
        want = [e.raw for e, r in zip(events, rows) if fits(r)]
        assert [e.raw for e in store.events(where=q)] == want, q
        assert store.count(q) == len(want), q


def test_what_can_be_asked(store):
    assert store.count("what = sign-in-failed") == 2 and store.count("user = ana") == 2 and store.count("User = other") == 1
    assert store.count("address = 203.0.113.* and not method = password") == 2
    assert store.count("100%") == 1 and store.count("level >= error", since=NOW - 4.5 * HOUR) == 2 and store.count("elodie or élodie") == 1
    assert store.count("byte") == 1                                    # what's after a nought isn't hidden by it
    assert store.count(" or ".join(f"message = x{n}" for n in range(1200)) + " or what = admin") == 1
    with pytest.raises(QueryError, match="usr"):
        store.count("usr = ana")
    assert [e.raw for e in store.events(newest=True, where="user = ana")] == ["r2", "r1"]
    got = store.read("program = sshd", most=1)
    assert [e.raw for e in got.events] == ["r5"] and got.left_out == 2


def test_capitals_in_a_filter_on_files(tmp_path):
    path = tmp_path / "a.json"
    path.write_text('{"time": "2026-12-30T10:00:00Z", "level": "error", "msg": "x", "Colour": "red", "User_Name": "ana"}\n', encoding="utf-8")
    for q in ("LEVEL >= error", "colour = red", "Colour = red", "USER = ana"):
        assert len(read_logs([path], q).events) == 1, q


def test_counts(store):
    got = store.count_by(["user"], "what = sign-in-failed")
    assert got == {("ana",): 1, ("Ana",): 1} == count_by(store.events(where="what = sign-in-failed"), ["user"])
    assert store.count_by(["address", "what"]) == count_by(some(), ["address", "what"]) and store.count_by(["address"])[(None,)] == 1
    assert store.count_by(["status"]) == {(None,): 4, (404,): 1, (200,): 1}
    assert store.count_by(["list"])[('[1, null, "x y"]',)] == 1
    assert fields_in("User, address,user", ["user", "address"]) == ["user", "address"]
    for bad in ("", "user,", "usr"):
        with pytest.raises(LogError):
            fields_in(bad, ["user"])


def test_over_time(store):
    got = store.over_time(step=3600)
    assert got.without == 1 and sum(n for _, n in got.bars) == 5 and len(got.bars) == 6 and [n for _, n in got.bars][:4] == [1, 2, 1, 0]
    assert all(t.minute == t.second == 0 for t, _ in got.bars)
    assert len(store.over_time(most=3).bars) <= 3 and store.over_time("what = nothing").bars == []
    monday = dt.datetime(2026, 12, 28, 12).astimezone()
    week = over_time([monday, monday + dt.timedelta(days=6)], 604_800)
    assert [(f"{t:%a %H:%M}", n) for t, n in week.bars] == [("Mon 00:00", 2)]
    days = over_time([monday + dt.timedelta(days=n) for n in range(-200, 1)], 86_400)                  # whatever happens to the clocks in between
    assert len(days.bars) == 201 and all(n == 1 and t.hour == 0 for t, n in days.bars)
    old = over_time([dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc), monday])
    assert len(old.bars) <= 48 and sum(n for _, n in old.bars) == 2
    with pytest.raises(LogError, match="bars"):
        over_time([monday - dt.timedelta(days=99), monday], 1)
    assert [parse_step(x) for x in ("30s", "5m", "1h", "1d", "2W")] == [30, 300, 3600, 86_400, 1_209_600]
    for bad in ("", "0m", "5", "1y"):
        with pytest.raises(LogError):
            parse_step(bad)


def test_the_searches_that_come_with_it_can_be_read():
    from hearthglyph.bench.logs import COLUMNS, WHAT
    for name, s in SEARCHES.items():
        def named(tree):
            return [x for part in tree[1] for x in named(part)] if tree[0] in ("and", "or") else [tree]
        for _, column, _, value, _ in named(query_tree(s.filter, COLUMNS, {"level": LEVELS})):
            assert column != "what" or value in WHAT
        assert s.about and (not s.by or fields_in(s.by)), name


def test_searches_kept_by_name(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    assert list(saved_searches()) == list(SEARCHES) and not (tmp_path / "data").exists()
    mine = Search("host = web*", since="7d", by="host", chart=True)
    save_search("mine", mine)
    save_search("admin", mine)
    assert find_search("mine") == mine == find_search("admin")
    forget_search("admin")
    assert find_search("admin") == SEARCHES["admin"]
    for name in ("admin", "nope", "../x"):
        with pytest.raises(LogError):
            forget_search(name)
    with pytest.raises(LogError, match="can't be a search's name"):
        save_search("a b", mine)
    with pytest.raises(QueryError):
        save_search("x", Search("what = "))
    with pytest.raises(LogError, match="no search called"):
        find_search("nope")


def test_the_command(tmp_path, monkeypatch, capsys, store):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    where = ["--store-file", str(store.path)]

    def run(*args):
        code = main(["logs", *args])
        out = capsys.readouterr()
        return code, out.out, out.err
    code, out, err = run("--search", "failed-sign-ins", *where)
    assert code == 0 and "203.0.113.9 " in out and out.splitlines()[0].split() == ["count", "address", "user"] and "2 events that fit, of 6" in err
    assert json.loads(run("--stored", *where, "--by", "user", "--filter", "what = sign-in-failed", "--format", "json")[1])[0] == {"user": "Ana", "count": 1}
    assert run("--stored", *where, "--by", "what", "--format", "csv")[1].splitlines()[:2] == ["what,count", "sign-in-failed,2"]
    code, out, err = run("--stored", *where, "--chart", "--step", "1h")
    assert len(out.splitlines()) == 6 and "█" in out and "A bar is 1 hour" in err and "without a time, so not on the chart: 1" in err
    code, out, err = run("--stored", *where, "--by", "program", "--chart", "--top", "1", "--format", "text")
    assert "over time" in out and len(out.splitlines()) == 2 and "3 more" in err
    assert sum(json.loads(run("--stored", *where, "--by", "program", "--chart", "--format", "json")[1])[0]["over_time"]) == 3
    assert "Failed password" in run("--search", "failed-sign-ins", "--by", "none", *where, "--format", "text")[1]
    assert run("--stored", *where, "--by", "user", "--filter", "what = nothing")[0] == 1
    assert "hearthglyph logs --search web" in run("--save-search", "web", "--filter", "host = web*", "--by", "host")[1]
    assert "web1" in run("--search", "web", *where)[1] and "web2" not in run("--search", "web", *where, "--filter", "level >= warn")[1]
    out = run("--searches")[1]
    assert "--filter 'host = web*' --by host" in out and "covered-tracks" in out
    assert "forgot" in run("--forget-search", "web")[1]
    log = tmp_path / "x.log"
    log.write_text("2026-12-30T10:00:00+0000 box sshd[7]: Failed password for =ana from 203.0.113.9 port 1 ssh2\n" * 2, encoding="utf-8")
    assert run(str(log), "--by", "user", "--format", "csv")[1] == "user,count\n'=ana,2\n"
    assert run(str(log), "--chart", "--format", "json")[1].count('"count": 2') == 1


def test_what_the_command_wont_do(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    for args, words in ((["--step", "1h"], "--chart"), (["--by", "user", "--store"], "without --store"), (["--by", "a", "--chart", "--format", "csv"], "text or json"),
                        (["--save-search", "x"], "keeps what's given"), (["--save-search", "x", "--since", "soon"], "can't read"), (["--search", "nope"], "no search called")):
        with pytest.raises(SystemExit):
            main(["logs", *args])
        assert words in capsys.readouterr().err
