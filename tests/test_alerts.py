"""Rules that watch the store: what they find as events are added, in whatever pieces and with however many restarts, is what they find in one go."""
import csv
import datetime as dt
import io
import json
import random
import time

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import alerts, collect, logstore
from hearthglyph.bench.alerts import Watcher
from hearthglyph.bench.collect import Collector
from hearthglyph.bench.logs import Event
from hearthglyph.bench.logstore import LogStore
from hearthglyph.bench.rulesets import OWN_RULES, rules_stamp
from hearthglyph.bench.sigma import SigmaError, parse_rules, read_rules
from test_collect import Running

NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(hours=6)
OWN = read_rules([OWN_RULES])
FAILED, WORKED = "sign-in-failed", "sign-in"


def at(seconds, what=FAILED, user="ana", address="203.0.113.9", host="box"):
    return Event(NOW + dt.timedelta(seconds=seconds), what=what, user=user, address=address, host=host, message=f"{what} {user} {seconds}", log="system log")


def watch(store, rules=OWN, **kw):
    w = Watcher(store, rules, **kw)
    new = []
    while True:
        got, many = w.step()
        new += got
        if not many:
            return new


def told(store):
    return sorted((a.rule, a.count, a.host, a.user, a.address, a.first, a.last) for a in store.alerts())


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as s:
        yield s


def test_an_alert_and_its_events(store):
    store.add([at(0, WORKED)])
    assert watch(store) == [] and store.alerts() == []                 # what was there before isn't news
    store.add([at(10, WORKED, user="bo", address="192.168.1.2"), at(20, WORKED)])
    a, = watch(store)
    assert (a.rule, a.level, a.count, a.host, a.user, a.address, a.message) == ("Signed in from the internet", "high", 1, "box", "ana", "203.0.113.9", "sign-in ana 20")
    assert a.about["author"] == "hearthglyph" and "isn't on your own network" in a.about["description"] and a.about["false_positives"] and a.first == a.last == NOW + dt.timedelta(seconds=20)
    assert [e.message for e in store.alert_events(a.number)] == ["sign-in ana 20"] and watch(store) == []
    store.add([at(30, WORKED), at(40, WORKED, user="cy")])
    new, = watch(store)
    assert new.user == "cy" and [(x.user, x.count) for x in store.alerts()] == [("cy", 1), ("ana", 2)]
    assert [x.user for x in store.alerts(since=NOW + dt.timedelta(seconds=35))] == ["cy"] and not store.alerts(at_least="critical") and not store.alerts(until=NOW)


def test_the_same_again_is_the_same_until_a_quiet_day(store):
    watch(store)
    store.add([at(-3 * 86400, WORKED), at(-3 * 86400 + 80_000, WORKED), at(0, WORKED)])
    assert len(watch(store)) == 2 and sorted(a.count for a in store.alerts()) == [1, 2]
    store.add([at(n, user=f"u{n}", address=f"203.0.113.{n}", host="oven") for n in range(1, 4)])
    a, = watch(store)                                                  # one that isn't serious: an alert for the computer, not for each address
    assert a.rule == "Tried to sign in from the internet" and (a.count, a.host, a.user, a.address) == (3, "oven", "", "")


def test_in_pieces_and_with_restarts(tmp_path):
    """However the events come, and however often it's stopped, the alerts are the same."""
    r = random.Random(4)
    second, events = 0, []
    for n in range(900):
        second += r.choice([1, 5, 20, 20, 300 if n % 90 == 0 else 2])
        events.append(at(second - 18_000, r.choice([FAILED] * 12 + [WORKED]), r.choice(["ana", "bo"]), r.choice(["203.0.113.9", "192.168.1.7"]), r.choice(["box", "oven"])))
    with LogStore(tmp_path / "whole.db") as store:
        watch(store)
        store.add(events)
        watch(store)
        whole = told(store)
    assert len(whole) > 8 and any("got in" in x[0] for x in whole)
    for trial in range(4):
        with LogStore(tmp_path / f"{trial}.db") as store:
            w = Watcher(store, OWN)
            i = 0
            while i < len(events):
                n = r.choice([1, 3, 40])
                store.add(events[i:i + n])
                i += n
                if r.random() < .5:
                    w.step(r.choice([1, 2, 2000]))
                if r.random() < .3:
                    w = Watcher(store, OWN)                            # it was stopped, and begins again
            while w.step()[1]:
                pass
            assert told(store) == whole
            for a in store.alerts():
                behind = store.alert_events(a.number)
                assert len(behind) <= 200 and behind and all(not a.address or e.address == a.address for e in behind)


def test_all_or_nothing(store, monkeypatch):
    watch(store)
    store.add([at(n) for n in range(12)])
    w = Watcher(store, OWN)
    monkeypatch.setattr(store, "note", lambda *_: (_ for _ in ()).throw(RuntimeError("the power went")))
    with pytest.raises(RuntimeError):
        w.step()
    monkeypatch.undo()
    assert store.alerts() == []
    assert {a.rule: a.count for a in watch(store)} == {"Tried to sign in from the internet": 12, "Many failures from one address": 12, "Many failures for one account": 12}


def test_a_clock_thats_ahead(store):
    """One computer's clock doesn't make what the others say too old."""
    watch(store)
    soon = (dt.datetime.now(dt.timezone.utc) - NOW).total_seconds()
    store.add([e for n in range(12) for e in (at(soon - 60 + n, host="box"), at(soon + 40_000 + n, address="203.0.113.77", user="bo", host="fast"))])
    w = Watcher(store, OWN)
    while w.step(2)[1]:
        pass
    assert {(a.rule, a.address) for a in store.alerts() if "address" in a.rule} == {("Many failures from one address", "203.0.113.9"), ("Many failures from one address", "203.0.113.77")}


def test_what_waits_for_its_time(store, monkeypatch):
    rules, _ = parse_rules("title: Few\ncorrelation: {type: event_count, rules: [x], group-by: [host], timespan: 10m, condition: {lt: 3}}\n---\ntitle: X\nname: x\nlogsource: {product: hearthglyph}\n"
                           "detection: {s: {what: sign-in-failed}, condition: s}\n")
    now = time.time()
    w = Watcher(store, rules)
    store.add([at((dt.datetime.now(dt.timezone.utc) - NOW).total_seconds())])
    assert w.step() == ([], 1) and w.step() == ([], 0)
    w = Watcher(store, rules)                                          # it's stopped while it waits
    monkeypatch.setattr(alerts._time, "time", lambda: now + 700)
    (a,), many = w.step()
    assert many == 0 and a.rule == "Few" and a.text.startswith("1 event in")


def test_numbers_are_never_used_twice(store):
    store.add([at(n) for n in range(5)])
    watch(store)
    assert store.newest == 5 and store.remove("message ~ .") == 5 and len(store) == 0 and store.newest == 5
    store.add([at(9, WORKED)])
    assert [e.number for e in store.events()] == [6] and len(watch(store)) == 1
    store.remove("message ~ .")
    store.add([at(10, WORKED)], new=True)
    assert [e.number for e in store.events()] == [7] and len(watch(store)) == 1


def test_what_is_deleted(store, monkeypatch):
    watch(store)
    store.add([at(0, WORKED), at(5, WORKED, user="bo"), at(6, WORKED, user="bo")])
    watch(store)
    store.remove("user = ana")                                         # for good: no alert still says it
    assert [(a.user, a.count) for a in store.alerts()] == [("bo", 2)]
    store.set_limits(age=3600)
    assert store.alerts() == [] and len(store) == 0 and store._one("SELECT count(*) FROM alert_events") == 0
    store.set_limits(age=0)
    monkeypatch.setattr(logstore, "_MOST_ALERTS", 10)
    store.add([at(n, WORKED, user=f"u{n}") for n in range(30)])
    watch(store)
    store.tidy()
    assert len(store.alerts()) == 9 and store.alerts()[0].user == "u29"


def test_an_alert_outlives_its_events(store):
    watch(store)
    store.add([at(n) for n in range(300)])
    watch(store)
    a = next(a for a in store.alerts() if "one address" in a.rule)
    assert a.count == 300 and len(store.alert_events(a.number)) == 200 and "300 events in 4 min 59 s" in a.text
    store._db.execute("DELETE FROM events")
    a = next(a for a in store.alerts() if "one address" in a.rule)
    assert a.count == 300 and a.message == "" and store.alert_events(a.number) == [] and json.dumps(a.to_dict())


def line(second, words, user="ana"):
    return f"{NOW + dt.timedelta(seconds=second):%Y-%m-%dT%H:%M:%S+00:00} box sshd[7]: {words} password for {user} from 203.0.113.9 port 4022 ssh2\n"


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(collect, "_WAIT", 0.02)


def test_as_it_gathers(tmp_path):
    log = tmp_path / "auth.log"
    log.write_text("".join(line(n, "Failed") for n in range(6)), encoding="utf-8")
    new = []
    with Running(tmp_path, files=[log], rules=["own"], alert=new.append) as r:
        r.until(lambda: new)
        assert new[0].rule == "Tried to sign in from the internet" and r.collector.watching == 23
    with log.open("a", encoding="utf-8") as f:
        f.write("".join(line(n, "Failed") for n in range(6, 12)) + line(60, "Accepted"))
    new.clear()
    with Running(tmp_path, files=[log], rules=["own"], alert=new.append) as r:         # the first six were before it was stopped
        r.until(lambda: len(new) == 5)
    assert sorted(a.level for a in new) == ["critical", "high", "high", "medium", "medium"] and r.collector.alerts == 5
    with LogStore(r.path) as store:
        assert {a.rule: a.count for a in store.alerts()} == {"Tried to sign in from the internet": 12, "Many failures from one address": 12, "Many failures for one account": 12,
                                                             "An address got in after many failures": 13, "An account got in after many failures": 13, "Signed in from the internet": 1}


def test_the_first_time_nothing_gathered_is_missed(tmp_path, monkeypatch):
    log = tmp_path / "auth.log"
    log.write_text(line(0, "Accepted"), encoding="utf-8")
    was = alerts.Watcher.__init__

    def slow(self, *args, **kw):
        time.sleep(0.5)                                                # by now the file has been read
        was(self, *args, **kw)
    monkeypatch.setattr(alerts.Watcher, "__init__", slow)
    new = []
    with Running(tmp_path, files=[log], rules=["own"], alert=new.append) as r:
        r.until(lambda: new)


def test_rules_that_change_while_it_runs(tmp_path, monkeypatch):
    rules = tmp_path / "rules"
    rules.mkdir()
    text = "title: {0}\nlogsource: {{product: hearthglyph}}\ndetection: {{s: {{message|contains: '{0}'}}, condition: s}}\n"
    (rules / "a.yml").write_text(text.format("Failed"), encoding="utf-8")
    before = rules_stamp([rules])
    assert before == rules_stamp([rules]) and rules_stamp() == ()
    (rules / "b.yml").write_text(text.format("Accepted"), encoding="utf-8")
    assert rules_stamp([rules]) != before
    monkeypatch.setattr(collect, "_LOOK_AGAIN", 0.1)
    log, new = tmp_path / "auth.log", []
    log.write_text("", encoding="utf-8")
    with Running(tmp_path, files=[log], rules=[rules], alert=new.append) as r:
        r.until(lambda: r.collector.watching == 2)
        (rules / "c.yml").write_text("title: [", encoding="utf-8")     # somebody is in the middle of writing it
        (rules / "c.yml").write_text(text.format("sshd"), encoding="utf-8")
        r.until(lambda: r.collector.watching == 3)
        log.write_text(line(0, "Accepted"), encoding="utf-8")
        r.until(lambda: new)
    assert [a.rule for a in new] == ["Accepted"]
    with pytest.raises(SigmaError):
        Collector(tmp_path / "x.db", own=False, rules=[tmp_path / "nowhere"])


def test_it_has_every_event_that_came_at_once(tmp_path):
    """Several more events for something that goes on, all in one go."""
    with LogStore(tmp_path / "logs.db") as store:
        w = Watcher(store, OWN)
        store.add([at(n) for n in range(12)])
        w.step()
        store.add([at(20 + n) for n in range(5)])
        w.step()
        for a in store.alerts():
            assert a.count == len(store.alert_events(a.number)) == 17, a.rule


def test_the_commands(tmp_path, capsys, monkeypatch):
    path = tmp_path / "logs.db"
    args = ["detect", "--alerts", "--store-file", str(path)]
    with LogStore(path) as store:
        assert main([*args, "--format", "text"]) == 1 and "no rules have watched" in capsys.readouterr().err
        watch(store)
        store.add([at(n) for n in range(12)] + [at(60, WORKED)])
        watch(store)
    assert main(args) == 0
    out, err = capsys.readouterr()
    assert "CRITICAL      An address got in after many failures: 13 events" in out and " · box · ana · 203.0.113.9" in out and "rule by hearthglyph" in out and "6 alerts" in err
    assert main([*args, "--format", "json", "--at-least", "critical"]) == 0
    a, = json.loads(capsys.readouterr().out)
    assert a["count"] == 13 and len(a["events"]) == 13 and a["about"]["tags"]
    assert main([*args, "--format", "csv"]) == 0
    assert len(list(csv.DictReader(io.StringIO(capsys.readouterr().out)))) == 6
    for wrong, says in ((["detect", "--alerts", "--stored"], "already"), (["logs", "--no-detect"], "--collect"), (["logs", "--collect", "--no-detect", "--rules", "own"], "no rules at all")):
        with pytest.raises(SystemExit):
            main(wrong)
        assert says in capsys.readouterr().err
