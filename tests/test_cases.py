"""Which computer, account or address stands out, and cases: what belongs together, kept until it's known what it was."""
import csv
import datetime as dt
import io
import json
import os
import sys
from html.parser import HTMLParser

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench.alerts import Watcher
from hearthglyph.bench.alerts_ui import AlertScene, AlertsScene, RisksScene
from hearthglyph.bench.cases import Cases, case_html, case_markdown, save_case
from hearthglyph.bench.cases_ui import CaseScene, CasesScene
from hearthglyph.bench.logs import Event
from hearthglyph.bench.logs_ui import EventScene
from hearthglyph.bench.logsearch_ui import SearchScene
from hearthglyph.bench.logstore import Alert, LogStore, StoreError
from hearthglyph.bench.risk import risk_scores
from hearthglyph.term import App
from test_alerts import NOW, OWN, at, watch
from test_alerts_ui import FROM, named

DAY = dt.timedelta(days=1)


def alert(rule, level="low", host="", user="", address="", ago=0.0, now=NOW, number=1):
    when = now - ago * DAY
    return Alert(number, rule, level, 1, when, when, when, host, user, address, key=rule)


def scores(*alerts, now=NOW):
    return {(r.kind, r.name): (round(r.score, 2), r.level) for r in risk_scores(alerts, now)}


# ------------------------------------------------------------ risk
def test_small_things_add_up():
    assert scores(*(alert(f"r{n}", host="box") for n in range(3))) == {("computer", "box"): (15, "low")}
    assert scores(*(alert(f"r{n}", host="box") for n in range(4))) == {("computer", "box"): (20, "medium")}
    assert scores(*(alert("the same", host="box") for n in range(50)))[("computer", "box")] == (10, "low")           # one noisy rule doesn't


def test_they_fade():
    assert scores(alert("a", "critical", user="ana", ago=1)) == {("account", "ana"): (50, "high")}
    assert scores(alert("a", "critical", user="ana", ago=2)) == {("account", "ana"): (25, "medium")}
    assert scores(alert("a", "critical", user="ana", ago=30)) == {} and scores(alert("a", "critical", user="ana", ago=5000)) == {}
    assert scores(alert("a", "critical", user="ana", ago=-1)) == {("account", "ana"): (100, "critical")}             # a clock that's ahead


def test_who_it_is_about():
    got = risk_scores([alert("a", "high", "Box", "ana", "203.0.113.9"), alert("b", "low", "box", "bo", "::1", ago=0.5)], NOW)
    assert [(r.kind, r.name) for r in got] == [("computer", "Box"), ("account", "ana"), ("address", "203.0.113.9"), ("account", "bo")]     # ::1 is every computer's own
    assert [p.rule for p in got[0].parts] == ["a", "b"] and len(got[0].alerts) == 2 and got[0].last == NOW
    assert json.loads(json.dumps(got[0].to_dict()))["parts"][0]["points"] == 50


# ------------------------------------------------------------ cases
@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as store:
        watch(store)
        store.add([at(n) for n in range(12)] + [Event(NOW, host="attic", message="a door opened")])
        watch(store)
        yield store


def test_a_case(store):
    cases = Cases(store)
    a = named(store, FROM)
    door = next(e for e in store.events() if e.host == "attic")
    case = cases.new(" Who is\nthis? ", [a])
    assert (case.number, case.title) == (1, "Who is this?") and cases.of(a) == [1]
    assert cases.add(1, [a], [door]) == 1 and cases.add(1, events=[door]) == 0
    cases.note(1, "first line\nsecond")
    case = cases.get(1)
    assert sorted(t.kind for t in case.things) == ["alert", "event", "note"] and case.things[-1].text == "first line\nsecond"
    assert len(case.events) == 13 and case.about("host") == ["box", "attic"] and case.about("address") == ["203.0.113.9"]
    assert cases.all()[0].counts == {"alert": 1, "event": 1, "note": 1}
    cases.rename(1, "The door")
    cases.take_out(1, case.things[-1].number)
    assert cases.get(1).title == "The door" and len(cases.get(1).things) == 2
    cases.close(1, "nothing")
    assert cases.get(1).closed and cases.get(1).outcome == "nothing" and store.alert(a.number).done
    cases.new("Another")
    assert [c.number for c in cases.all()] == [2, 1]                   # those that are open first
    cases.reopen(1)
    assert cases.get(1).closed is None
    cases.delete(1)
    assert [c.number for c in cases.all()] == [2] and store.alert(a.number)
    for wrong in (lambda: cases.get(1), lambda: cases.note(1, "x"), lambda: cases.new(" "), lambda: cases.note(2, " "), lambda: cases.rename(2, "")):
        with pytest.raises(StoreError):
            wrong()


def test_an_alert_that_goes_on(store):
    cases = Cases(store)
    cases.new("x", [named(store, FROM)])
    w = Watcher(store, OWN)
    store.add([at(20 + n) for n in range(3)])
    w.step()
    assert cases.get(1).things[0].alert.count == 15 and len(cases.get(1).events) == 15
    cases.close(1, "done")
    store.add([at(30)])
    w.step()
    assert cases.get(1).things[0].alert.count == 15                    # a closed case stays as it was


def test_it_keeps_what_the_store_drops(store):
    cases = Cases(store)
    cases.new("x", [named(store, FROM)], [next(e for e in store.events() if e.host == "attic")])
    was = cases.get(1).to_dict()
    with store._writing():
        store._db.execute("DELETE FROM events")                        # as when there's no more room
        store._drop_alerts("id > ?", 0)
    got = cases.get(1)
    assert got.to_dict() == was and len(got.events) == 13 and got.events[0].raw == ""


def test_deleting_events_yourself_deletes_them_there_too(store):
    cases = Cases(store)
    cases.new("x", [named(store, FROM)], [next(e for e in store.events() if e.host == "attic")])
    assert store.remove("message ~ ' 11$'") == 1
    assert len(cases.get(1).events) == 12
    store.remove("host = attic")
    assert [t.kind for t in cases.get(1).things] == ["alert"]
    store.remove("user = ana")
    assert cases.get(1).things == []


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.text = set(), ""

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)

    def handle_data(self, data):
        self.text += data


def test_reports(store, tmp_path):
    cases = Cases(store)
    evil = "<script>alert(1)</script> | [x](http://x) `y`"
    cases.new("Who & what", [named(store, FROM)], [Event(NOW, host="<b>", message=evil, more={"odd": "x"})])
    cases.note(1, "a note <i>\nmore")
    case = cases.get(1)
    page = _Page()
    page.feed(case_html(case))
    assert not page.tags & {"script", "b", "i"} and evil in page.text and "Who & what" in page.text and "sign-in-failed ana 11" in page.text and "Rule by hearthglyph" in page.text
    text = case_markdown(case)
    assert r"\<script\>alert(1)\</script\> \| \[x\](http://x) \`y\`" in text and "\n## Notes\n" in text
    for name in ("x.html", "x.md", "x.json"):
        path = save_case(case, tmp_path / name)
        assert path.stat().st_size > 100
        if sys.platform != "win32":
            assert path.stat().st_mode & 0o077 == 0
    assert len(json.loads((tmp_path / "x.json").read_text(encoding="utf-8"))["things"]) == 3
    with pytest.raises(StoreError, match="should end in"):
        save_case(case, tmp_path / "x.exe")
    assert "Still open" in case_html(cases.new("Empty"))


# ------------------------------------------------------------ the screens
def settled(app, ready):
    app.step()
    assert app.wait_until(ready)
    return app.step()


def test_who_stands_out(store):
    app = App(AlertsScene(store.path), headless=(120, 34))
    settled(app, lambda: app.scene.view is not None)
    app.feed("r")
    shown = settled(app, lambda: getattr(app.scene, "risks", None) is not None)
    assert isinstance(app.scene, RisksScene) and "ana" in shown and "Half of an alert's points" in shown and "Many failures" in shown
    app.feed("enter")
    shown = settled(app, lambda: getattr(app.scene, "alerts", None) is not None)
    assert "All, those you've looked at too · 3 rows" in shown
    app.feed("escape", "c")
    settled(app, lambda: type(app.scene).__name__ == "_Pick")
    app.feed("enter")
    app.step()
    app.feed("enter")
    settled(app, lambda: Cases(store).all() != [])
    assert Cases(store).all()[0].counts == {"alert": 3}


def test_a_case_on_the_screen(store, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    app = App(CasesScene(store.path), headless=(120, 36))
    assert "no cases yet" in settled(app, lambda: app.scene.view is not None)
    app.feed("m")
    app.step()
    app.feed(*"Odd", "enter")
    assert "nothing yet: w writes a note" in settled(app, lambda: isinstance(app.scene, CaseScene) and app.scene.case is not None)
    scene = app.scene
    Cases(store).add(1, [named(store, FROM)], [next(e for e in store.events() if e.host == "attic")])
    app.feed("w")
    app.step()
    app.feed(*"Asked Ana", "enter")
    shown = settled(app, lambda: len(scene.case.things) == 3)
    assert "Asked Ana" in shown and "What's in it: 3" in shown and scene.current.kind == "note"
    app.feed("home", "enter")
    app.step()
    assert isinstance(app.scene, EventScene) and "a door opened" in app.step()
    app.feed("escape", "down", "enter")
    app.step()
    assert isinstance(app.scene, AlertScene) and "in case 1" in settled(app, lambda: app.scene.events and app.scene.cases)
    app.feed("escape", "t")
    app.step()
    app.feed("ctrl+u", *"Less odd", "enter")
    settled(app, lambda: scene.case.title == "Less odd")
    app.feed("x")
    settled(app, lambda: len(scene.case.things) == 2)
    app.feed("o")
    app.step()
    app.feed(*"fine", "enter")
    assert "What came of it: fine" in settled(app, lambda: scene.case.closed)
    app.feed("o")
    settled(app, lambda: not scene.case.closed)
    app.feed("p")
    settled(app, lambda: app.scene is not scene)
    app.feed("tab", "enter")
    settled(app, lambda: (tmp_path / "case-1.html").exists())
    while app.scene is not scene:
        app.feed("escape")
        app.step()
    app.feed("escape", "D")
    app.step()
    assert "Delete this case?" in app.step()
    app.feed("enter")
    settled(app, lambda: Cases(store).all() == [])


def test_an_alert_that_the_store_dropped(store):
    Cases(store).new("x", [named(store, FROM)])
    with store._writing():
        store._db.execute("DELETE FROM events WHERE id < (SELECT max(id) FROM events)")
        store._drop_alerts("id > ?", 0)
    app = App(CaseScene(store.path, 1), headless=(120, 36))
    settled(app, lambda: app.scene.case is not None)
    app.feed("enter")
    app.step()
    assert "sign-in-failed ana 11" in app.step()


def test_an_event_from_a_search(store):
    app = App(SearchScene(store.path), headless=(120, 34))
    settled(app, lambda: app.scene.view is not None and not app.scene.finding)
    app.feed("enter", "c")
    settled(app, lambda: type(app.scene).__name__ == "_Pick")
    app.feed("enter")
    app.step()
    app.feed("enter")
    settled(app, lambda: Cases(store).all() != [])
    assert Cases(store).all()[0].counts == {"event": 1}


# ------------------------------------------------------------ the command
def test_the_commands(store, tmp_path, capsys):
    def run(*words):
        try:
            code = main(["detect", "--store-file", str(store.path), *words])
        except SystemExit as e:
            code = e.code
        return code, *capsys.readouterr()
    number = named(store, FROM).number
    code, out, err = run("--risks")
    assert code == 0 and "computer box" in out and "Many failures from one address, last" in out
    assert json.loads(run("--risks", "--format", "json")[1])[0]["score"] > 20
    assert len(list(csv.DictReader(io.StringIO(run("--risks", "--format", "csv")[1])))) == 3
    assert run("--cases")[0] == 1
    assert "case 1 begun" in run("--new-case", "Who is this?", "--put", str(number), "--note", "begun by hand")[1]
    assert "1 alert, 1 note" in run("--cases")[1] and json.loads(run("--cases", "--format", "json")[1])[0]["counts"] == {"alert": 1, "note": 1}
    assert "was there already" in run("--case", "1", "--put", str(number))[1]
    code, out, err = run("--case", "1")
    assert code == 0 and "Case 1: Who is this?" in out and "medium: Many failures from one address" in out and "note   begun by hand" in out
    assert json.loads(run("--case", "1", "--format", "json")[1])["things"][0]["alert"]["count"] == 12
    assert "closed" in run("--case", "1", "--close", "nobody", "--save", str(tmp_path / "r.md"))[1]
    assert "What came of it: nobody" in (tmp_path / "r.md").read_text(encoding="utf-8") and "nobody" in run("--cases")[1]
    for wrong, says in ((["--case", "9"], "there's no case 9"), (["--case", "1", "--put", "99"], "there's no alert 99"), (["--put", "1"], "--new-case"), (["--risks", "--cases"], "by themselves"),
                        (["--cases", "--save", "x.html"], "--save goes with --case"), (["--cases", "--format", "csv"], "text or json"), (["--case", "1", "--save", "x.pdf"], "should end in")):
        code, out, err = run(*wrong)
        assert code == 2 and says in err
    assert not os.path.exists("x.html")
