"""Rules over several events: what they find as events go by is the same as what's found by looking at every stretch of time there is, and no more is kept than
that takes."""
import csv
import datetime as dt
import io
import json
import random

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.correlate import Burst, Correlator
from hearthglyph.bench.detect import Detector, detect_events, detect_logs, detections_csv
from hearthglyph.bench.detect_ui import BurstScene, DetectScene, FoundScene, UnusedScene
from hearthglyph.bench.logs import Event
from hearthglyph.bench.sigma import SigmaCorrelation, parse_rules, read_rules
from hearthglyph.term import App

NOW = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
BASES = "".join(f"---\ntitle: The {c}\nname: {c}\nlogsource: {{product: hearthglyph}}\ndetection: {{s: {{what: {c}}}, condition: s}}\n" for c in "abc")


def rules(correlation, more="", bases=BASES):
    got, bad = parse_rules(f"title: Together\ncorrelation: {{{correlation}}}\n{more}{bases}")
    assert not bad
    return got


def at(seconds, what="a", user="ana", port=0, **more):
    return Event(NOW + dt.timedelta(seconds=seconds), what=what, user=user, port=port, message=f"{what} at {seconds}", **more)


def found(events, some):
    return [h for f in detect_events(events, some).found for h in f.hits if isinstance(h, Burst)]


def by_hand(kind, names, span, least, events):
    """Which of the events complete something: look at all that came before each, in its time."""
    out = set()
    for i, (when, what, user, port) in enumerate(events):
        if what not in names:
            continue
        near = [e for e in events[:i + 1] if e[2] == user and e[1] in names and e[0] >= when - span]
        if kind == "temporal_ordered":
            steps = []                                                 # the most steps in order that end in each
            for e in near:
                k = names.index(e[1])
                steps.append((k, 1 + max((n for j, n in steps if j < k), default=0)))
            got = steps[-1][1]
        else:
            got = {"event_count": len(near), "value_count": len({e[3] for e in near}), "value_sum": sum(e[3] for e in near), "temporal": len({e[1] for e in near})}[kind]
        if got >= least:
            out.add(i)
    return out


@pytest.mark.parametrize("kind", ["event_count", "value_count", "value_sum", "temporal", "temporal_ordered"])
def test_the_same_as_by_hand(kind):
    r = random.Random(kind)
    total = 0
    for _ in range(150):
        in_time = kind.startswith("temporal")
        names = r.sample("abc", r.choice([2, 3] if in_time else [1, 2, 3]))
        span, least = r.choice([3, 10, 30]), r.randint(1, len(names)) if in_time else r.randint(1, 6 if kind != "value_sum" else 20)
        some = rules(f"type: {kind}, rules: [{', '.join(names)}], group-by: [user], timespan: {span}s, condition: {{gte: {least}{', field: port' if kind.startswith('value') else ''}}}")
        when, events = 0, []
        for _ in range(60):
            when += r.choice([1, 1, 2, 5])
            events.append((when, r.choice("abc"), r.choice(["ana", "bo"]), r.randint(1, 6)))
        detector, got = Detector(some[:1]), set()
        for i, e in enumerate(events):
            for hit in detector.check(at(*e)):
                assert isinstance(hit, Burst) and {x.user for x in hit.events} == {e[2]} and hit.event is hit.events[-1]
                if hit._last == hit.event.when.timestamp():            # not only added to what's there
                    got.add(i)
        assert got == by_hand(kind, names, span, least, events)
        total += len(got)
    assert total > 500


SPEC = """
title: Multiple Failed Logins Followed by Successful Login
correlation:
    type: temporal_ordered
    rules:
        - multiple_failed_login
        - successful_login
    group-by:
        - User
    timespan: 10m
level: high
---
title: Multiple failed logons
id: a8418a5a-5fc4-46b5-b23b-6c73beb19d41
name: multiple_failed_login
correlation:
    type: event_count
    rules:
        - failed_login
    group-by:
        - User
    timespan: 10m
    condition:
        gte: 10
---
title: Single failed login
name: failed_login
logsource: {product: windows, service: security}
detection:
    selection:
        EventID: [529, 4625]
    condition: selection
---
title: Successful login
name: successful_login
logsource: {product: windows, service: security}
detection:
    selection:
        EventID: [528, 4624]
    condition: selection
"""


def sign_in(number, seconds, field="User", user="ana"):
    return Event(NOW + dt.timedelta(seconds=seconds), log="Windows Security", host="omen", more={"event": number, field: user})


def test_the_formats_own_example():
    some, bad = parse_rules(SPEC)
    assert not bad and some[0].level == "high" and some[0].condition == "Multiple failed logons, then Successful login, within 10 min, with the same User"
    assert some[0].for_log == "the Security log on Windows" and [name for name, _ in some[0].parts()] == ["Multiple failed logons", "Successful login"]
    events = [sign_in(4625, n * 10) for n in range(14)] + [sign_in(4624, 200), sign_in(4624, 210, user="bo"), sign_in(4624, 900)]
    random.Random(2).shuffle(events)                                   # from several files, say
    got = detect_events(events, some)
    hit, = got.found[0].hits
    assert got.tried == 1 and len(got.found) == 1 and len(got.only_for_others) == 3 and got.found[0].hosts == {"omen": 15}
    assert hit.text == "one after the other, 15 events in 3 min 20 s, with the same User: ana" and hit.group == {"User": "ana"} and not got.notes
    assert hit.first == NOW and hit.event.when == NOW + dt.timedelta(seconds=200) and hit.why[0].field == "EventID"
    got = detect_events([sign_in(4625, n, field="TargetUserName") for n in range(14)], some)          # Windows has another name for it
    assert not got.found and got.notes == ["Multiple failed logons: none of the 14 events of 'Single failed login' says User, which it puts them together by"]


def test_one_find_for_as_long_as_it_goes_on():
    some = rules("type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 5}")
    got = found([at(n * 10) for n in range(500)] + [at(9000 + n) for n in range(4)] + [at(9100 + n) for n in range(5)], some)
    assert [(h.count, len(h.events)) for h in got] == [(500, 200), (5, 5)] and got[0].text == "500 events in 1 h 23 min, with the same user: ana"
    detector = Detector(some)
    assert [[h.again for h in detector.check(at(n))] for n in range(7)] == [[]] * 4 + [[False], [True], [True]] and detector.finish() == []


def test_different_values_and_what_they_come_to():
    some = rules("type: value_count, rules: [a], group-by: [user], timespan: 1m, condition: {gt: 2, field: [port, host]}")
    hit, = found([at(0, port=1, host="x"), at(1, port=1, host="X"), at(2, port=2, host="x"), at(3, port=2, host="y"), at(4, port=1, host="x"), at(5, port=3)], some)
    assert hit.amount == 3 and hit.text == "3 different values of port and host in 4 s: 1 X, 2 x, 2 y, with the same user: ana" and hit.count == 5
    some = rules("type: value_sum, rules: [a], group-by: [], timespan: 1m, condition: {field: sent, gte: 1000}")
    hit, = found([at(n, more={"sent": x}) for n, x in enumerate(["600", 300.5, "much", None, True, 99.5])], some)
    assert hit.amount == 1000 and hit.text == "sent comes to 1,000, over 3 events in 5 s" and hit.group == {}


@pytest.mark.parametrize("condition, amounts", [("lt: 3", [2]), ("lte: 3", [3, 2]), ("eq: 3", [3]), ("neq: 3", [5, 2]), ("gte: 3, lt: 5", [3]), ("gt: 2, lte: 100", [5, 3])])
def test_what_can_only_be_told_at_the_end(condition, amounts):
    some = rules(f"type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {{{condition}}}")
    events = [at(n) for n in range(5)] + [at(100 + n) for n in range(3)] + [at(300 + n) for n in range(2)]
    assert some[0].at_the_end and [h.count for h in found(events, some)] == amounts
    detector = Detector(some)
    early = [h.count for e in events for h in detector.check(e)]       # as soon as the clock says so
    assert early == [n for n in amounts if n != 2] and [h.count for h in detector.finish()] == [n for n in amounts if n == 2]


def test_an_average():
    some = rules("type: value_avg, rules: [a], group-by: [user], timespan: 1m, condition: {gt: 50, field: port}")
    hit, = found([at(0, port=90), at(1, port=20), at(2, port=80), at(100, port=90), at(101, port=1)], some)
    assert hit.amount == pytest.approx(190 / 3) and "port is, on average, 63.33333333, over 3 events in 2 s" in hit.text
    some = rules("type: value_count, rules: [a], group-by: [user], timespan: 1m, condition: {lt: 3, field: port}")
    assert [h.amount for h in found([at(n, port=n) for n in range(1, 9)] + [at(100 + n, port=7) for n in range(9)], some)] == [1]


def test_other_names_for_the_same():
    some = rules("type: temporal, rules: [a, b], group-by: [who, host], timespan: 1m, aliases: {who: {a: user, b: owner}}")
    hit, = found([at(0, host="x"), at(5, "b", user="bo", host="x", more={"owner": "ANA"}), at(6, "b", host="y", more={"owner": "ana"})], some)
    assert hit.group == {"who": "ana", "host": "x"} or hit.group == {"who": "ANA", "host": "x"}
    assert hit.count == 2


def test_names_tried_and_then_one_of_them():
    """What a rule over several events found has all the values that its events have, if it didn't put them together by that field."""
    some = rules("type: temporal_ordered, rules: [many, b], group-by: [user], timespan: 1m",
                 "---\ntitle: Many\nname: many\ncorrelation: {type: value_count, rules: [a], group-by: [address], timespan: 1m, condition: {gte: 3, field: user}}\n")
    tried = [at(n, user=u, address="192.0.2.1") for n, u in enumerate(["ana", "bo", "cy"])]
    hit, = found([*tried, at(20, "b", user="bo"), at(21, "b", user="di")], some)
    assert hit.group == {"user": "bo"} and [e.user for e in hit.events] == ["ana", "bo", "cy", "bo"]


def test_order_matters_only_where_it_should():
    events = [at(0, "b"), at(1, "a"), at(2, "c")]
    assert len(found(events, rules("type: temporal, rules: [a, b, c], group-by: [user], timespan: 1m"))) == 1
    assert not found(events, rules("type: temporal_ordered, rules: [a, b, c], group-by: [user], timespan: 1m"))
    assert len(found(events, rules("type: temporal_ordered, rules: [a, b, c], group-by: [user], timespan: 1m, condition: {gte: 2}"))) == 1
    both = BASES + "---\ntitle: Any\nname: any\nlogsource: {product: hearthglyph}\ndetection: {s: {what: [a, b]}, condition: s}\n"
    some = rules("type: temporal_ordered, rules: [any, a], group-by: [user], timespan: 1m", bases=both)
    assert not found([at(0, "a")], some) and len(found([at(0, "b"), at(1, "a")], some)) == 1       # one event doesn't follow itself


def test_the_rules_it_goes_by_are_quiet():
    once = "type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 2}"
    events = [at(0), at(1), at(2, "b")]
    got = detect_events(events, rules(once))
    assert [(f.rule.title, f.count) for f in got.found] == [("The b", 1), ("Together", 1)] and [r.title for r in got.only_for_others] == ["The a"]
    assert {f.rule.title for f in detect_events(events, rules(once + ", generate: true")).found} == {"The a", "The b", "Together"}
    low = [*rules(once, "level: high\n")]
    got = detect_events(events, low, "high")                           # they count, however little they matter by themselves
    assert [f.rule.title for f in got.found] == ["Together"] and got.tried == 1


@pytest.mark.parametrize("correlation, says", [
    ("type: oven, rules: [a], timespan: 1m, condition: {gte: 1}", "of the type oven"),
    ("type: value_percentile, rules: [a], timespan: 1m, condition: {gte: 1, field: x}", "enough about how"),
    ("type: event_count, rules: [], timespan: 1m, condition: {gte: 1}", "needs rules"),
    ("type: event_count, rules: [a, a], timespan: 1m, condition: {gte: 1}", "each of them once"),
    ("type: event_count, rules: [nobody], timespan: 1m, condition: {gte: 1}", "no rule with that name"),
    ("type: event_count, rules: [bad], timespan: 1m, condition: {gte: 1}", "bad, which can't be used: its level"),
    ("type: event_count, rules: [twice], timespan: 1m, condition: {gte: 1}", "2 rules called that"),
    ("type: event_count, rules: [me], timespan: 1m, condition: {gte: 1}", "in a circle"),
    ("type: event_count, rules: [a], timespan: 1y, condition: {gte: 1}", "timespan is 1y"),
    ("type: event_count, rules: [a], condition: {gte: 1}", "timespan is missing"),
    ("type: event_count, rules: [a], timespan: 0s, condition: {gte: 1}", "timespan is 0s"),
    ("type: event_count, rules: [a], timespan: 1m", "needs a condition"),
    ("type: event_count, rules: [a], timespan: 1m, condition: {field: x}", "needs a condition"),
    ("type: event_count, rules: [a], timespan: 1m, condition: {gte: many}", "isn't a number"),
    ("type: event_count, rules: [a], timespan: 1m, condition: {about: 1}", "has about"),
    ("type: value_count, rules: [a], timespan: 1m, condition: {gte: 1}", "which field"),
    ("type: value_sum, rules: [a], timespan: 1m, condition: {gte: 1, field: [x, y]}", "only be one"),
    ("type: temporal, rules: [a, b], timespan: 1m, condition: {lt: 2}", "not to happen"),
    ("type: temporal, rules: [a, b], timespan: 1m, condition: {gte: 3}", "goes by 2"),
    ("type: temporal, rules: [a, b], timespan: 1m, condition: a and not b", "needs a condition"),
    ("type: temporal, rules: [a, few], timespan: 1m", "once its time is over"),
    ("type: temporal, rules: [a, b], timespan: 1m, group-by: [x], aliases: {x: {a: y}}", "which in b"),
    ("type: temporal, rules: [a, b], timespan: 1m, aliases: {x: y}", "aliases need"),
    ("type: temporal, rules: [a, b], timespan: 1m, oven: 1", "has oven"),
])
def test_what_is_refused(correlation, says):
    text = (f"title: Together\nname: me\ncorrelation: {{{correlation}}}\n---\ntitle: Bad\nname: bad\nlevel: odd\nlogsource: {{product: hearthglyph}}\ndetection: {{s: {{a: 1}}, condition: s}}\n"
            "---\ntitle: Few\nname: few\ncorrelation: {type: event_count, rules: [a], timespan: 1m, condition: {lt: 3}}\n" + BASES + BASES.replace("name: a", "name: twice").replace("name: b", "name: twice"))
    why = dict(parse_rules(text)[1])
    assert says in why["Together"] and "Few" not in why


def test_circles_and_long_chains():
    def link(n, to):
        return f"title: T{n}\nname: n{n}\ncorrelation: {{type: event_count, rules: [n{to}], timespan: 1m, condition: {{gte: 1}}}}\n"
    got, bad = parse_rules(link(1, 2) + "---\n" + link(2, 3) + "---\n" + link(3, 1))
    assert not got and len(bad) == 3 and all("circle" in why for _, why in bad)
    got, bad = parse_rules("---\n".join(link(n, n + 1) for n in range(2000)))
    assert not got and len(bad) == 2000


def test_rules_in_different_files(tmp_path):
    (tmp_path / "a.yml").write_text(BASES, encoding="utf-8")
    (tmp_path / "b.yml").write_text("title: Together\ncorrelation: {type: event_count, rules: [a], timespan: 1m, condition: {gte: 1}}", encoding="utf-8")
    got = read_rules([tmp_path])
    assert not got.not_used and [x.title for r in got.rules if isinstance(r, SigmaCorrelation) for x in r.of] == ["The a"]
    (tmp_path / "c.yml").write_text(BASES, encoding="utf-8")           # now there are two of each name
    got = read_rules([tmp_path])
    assert [(name, why) for name, why, _ in got.not_used] == [("Together", "it goes by a, and there are 2 rules called that")]


def test_logs_in_several_files(tmp_path):
    """They're read one file after another, and what's in them happened at the same time."""
    log = "Dec 30 09:{:02}:22 box sshd[8]: {} password for ana from 203.0.113.9 port 40022 ssh2\n"
    (tmp_path / "b.log").write_text("".join(log.format(n, "Failed") for n in range(0, 10, 2)), encoding="utf-8")
    (tmp_path / "c.log").write_text("".join(log.format(n, "Failed") for n in range(1, 10, 2)), encoding="utf-8")
    (tmp_path / "a.log").write_text(log.format(30, "Accepted"), encoding="utf-8")
    got = detect_logs([tmp_path], read_rules([_own()]))
    assert {f.rule.title: f.count for f in got.found if "after many" in f.rule.title} == {"A sign-in worked after many that failed, from one address": 1, "A sign-in worked after many that failed, for one account": 1}


def _own():
    from hearthglyph.bench.rulesets import OWN_RULES
    return OWN_RULES


def test_out_of_order_and_without_a_time(monkeypatch):
    some = rules("type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 5}")
    events = [at(n * 10) for n in range(6)]
    late = [events[0], events[2], events[1], events[4], events[3], events[5]]
    detector = Detector(some)                                          # nearly in order is good enough as they come in
    assert [h.count for e in late for h in detector.check(e)][-1] == 6
    monkeypatch.setattr("hearthglyph.bench.detect._HOLD", 3)
    got = detect_events([at(1000 + n) for n in range(20)] + [at(n) for n in range(20)] + [Event(what="a")], some)
    assert sum(h.count for h in got.found[0].hits) == 40
    assert any("too many events" in x for x in got.notes) and any("1 event without a time" in x for x in got.notes)


def test_it_keeps_no_more_than_it_needs(monkeypatch):
    monkeypatch.setattr("hearthglyph.bench.correlate._GROUPS", 100)
    some = rules("type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 3}")
    c = Correlator([some[0]])
    for n in range(5000):
        c.add(float(n), at(n, user=f"u{n}"), [some[1]])
    assert len(c._watches[0].groups) <= 62 and not c.notes             # what's too long ago is let go of
    for n in range(500):
        c.add(5000.0, at(5000, user=f"v{n}"), [some[1]])
    assert len(c._watches[0].groups) == 100 and "too much going on" in c.notes[0]
    c = Correlator([some[0]])
    for n in range(5000):
        c.add(n / 100, at(n / 100), [some[1]])
    g, = c._watches[0].groups.values()
    assert len(g.times) == 3 and len(g.behind) == 3 and g.burst.count == 5000 and len(g.burst.events) == 200


def test_which_can_work():
    some, _ = parse_rules(SPEC)
    got = detect_events([sign_in(4625, 1)], some)
    assert not got.without and [(c.works, c.waiting) for c in got.coverage.computers[0].kinds] == [(0, 1)]           # nobody has signed in yet
    got = detect_events([sign_in(4625, 1), sign_in(4624, 2)], some)
    assert [(c.works, c.waiting) for c in got.coverage.computers[0].kinds] == [(1, 0)]
    assert [r.title for r in detect_events([at(1)], some).without] == [some[0].title]


@pytest.fixture
def place(tmp_path):
    log = "Dec 30 09:{:02}:{:02} box sshd[8]: {} password for ana from 192.168.1.4 port 40022 ssh2\n"
    (tmp_path / "auth.log").write_text("".join(log.format(n // 60, n % 60, "Failed") for n in range(0, 300, 10)) + log.format(20, 0, "Accepted"), encoding="utf-8")
    return tmp_path


def test_the_command(place, capsys):
    args = ["detect", str(place / "auth.log"), "--rules", "own"]
    assert main([*args, "--format", "text"]) == 0
    out = capsys.readouterr().out
    assert "CRITICAL      A sign-in worked after many that failed, from one address: 1 time\n" in out and "one after the other, 31 events in 20 min, with the same address: 192.168.1.4" in out
    assert "· the last: Accepted password for ana" in out and "30 events in 4 min 50 s, with the same user: ana, host: box" in out
    assert main([*args, "--format", "json"]) == 0
    got = {x["rule"]: x for x in json.loads(capsys.readouterr().out)}["Many sign-ins failed from one address"]
    one, = got["finds"]
    assert got["count"] == 1 and one["count"] == 30 and one["same"] == {"address": "192.168.1.4"} and len(one["events"]) == 30 and one["events"][0]["why"][0]["value"] == "sign-in-failed"
    assert one["first"][10:19] == "T09:00:00" and one["last"][10:19] == "T09:04:50"
    assert main([*args, "--format", "csv"]) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert rows[0]["rule"].startswith("A sign-in worked") and rows[0]["address"] == "192.168.1.4" and rows[0]["user"] == "ana" and "31 events" in rows[0]["message"]
    assert main([*args, "--unused"]) == 0
    assert "Only counted by rules over several events: 5" in capsys.readouterr().out


def test_a_row_for_events_that_differ():
    some = rules("type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 2}")
    row, = csv.DictReader(io.StringIO(detections_csv(detect_events([at(0, address="192.0.2.1", host="x"), at(1, address="192.0.2.2", host="x")], some))))
    assert (row["host"], row["user"], row["address"]) == ("x", "ana", "")


def test_the_screens(place):
    app = App(DetectScene(detect_logs([place / "auth.log"], read_rules([_own()]))), headless=(110, 32))
    shown = app.step()
    assert "critical" in shown and "A sign-in worked after many" in shown
    app.feed("enter")
    shown = app.step()
    assert isinstance(app.scene, FoundScene) and "1 time" in shown and "Ten failures from an address, then A sign-in that worked" in shown and "✓ one after the other, 31 events" in shown
    app.feed("enter")
    shown = app.step()
    assert isinstance(app.scene, BurstScene) and "31 events" in shown and "Accepted password" in shown and "✓ what is sign-in: sign-in" in shown
    app.feed("up")
    assert "✓ what is sign-in-failed" in app.step()
    app.feed("home", "enter")
    assert "As the log had it" in app.step() and "09:00:00" in app.step()
    app.feed("escape", "q", "escape", "n")
    app.step()
    assert isinstance(app.scene, UnusedScene)
    for size in ((40, 10), (20, 5)):                                   # however small
        small = App(BurstScene(found([at(n) for n in range(9)], rules("type: event_count, rules: [a], group-by: [user], timespan: 1m, condition: {gte: 2}"))[0]), headless=size)
        small.step()


def test_what_nothing_means():
    app = App(DetectScene(detect_events([at(0, "z")], rules("type: event_count, rules: [a], timespan: 1m, condition: {gte: 2}"))), headless=(100, 24))
    assert "nothing found, by 3 rules that had something to look at" in app.step()
    app = App(DetectScene(detect_events([], rules("type: event_count, rules: [a], timespan: 1m, condition: {gte: 2}"))), headless=(100, 24))
    assert "there were no events to try them on" in app.step()
