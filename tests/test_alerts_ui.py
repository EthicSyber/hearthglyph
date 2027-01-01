"""Looking at alerts: what you've looked at, what's normal here, and the screens for both."""
import io
import json
import sqlite3

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import logstore
from hearthglyph.bench.alerts import Watcher, normal_choices
from hearthglyph.bench.alerts_ui import AlertScene, AlertsScene, NormalScene
from hearthglyph.bench.detect import Detections
from hearthglyph.bench.detect_ui import DetectScene
from hearthglyph.bench.logs import Event
from hearthglyph.bench.logs_ui import EventScene
from hearthglyph.bench.logstore import LogStore, StoreError
from hearthglyph.bench.sigma import parse_rules
from hearthglyph.term import App
from hearthglyph.term.logs import QueryError
from test_alerts import OWN, WORKED, at, watch

FROM, ONE_ACCOUNT = "Many failures from one address", "Many failures for one account"


def titles(store, **kw):
    return sorted(a.rule for a in store.alerts(**kw))


def named(store, title, **kw):
    return next(a for a in store.alerts(**kw) if a.rule == title)


@pytest.fixture
def store(tmp_path):
    with LogStore(tmp_path / "logs.db") as store:
        watch(store)
        store.add([at(n) for n in range(12)])
        watch(store)
        yield store


def test_looked_at(store):
    a = named(store, FROM)
    assert not a.done
    store.set_done([a])
    assert store.alert(a.number).done and not named(store, ONE_ACCOUNT).done
    store.set_done([a], False)
    assert not store.alert(a.number).done
    store.set_done([a])
    store.add([at(20)])
    watch(store)
    assert store.alert(a.number).count == 13 and not store.alert(a.number).done       # something was added to it
    store.set_done([a])                                                # as it was read before that
    assert not store.alert(a.number).done


def test_normal_here(store):
    a = named(store, FROM)
    before = store.alerts_stamp
    normal, n = store.add_normal(a, "address = 203.0.113.9 and host = box", " my own scanner ")
    assert n == 1 and normal.text == f"{FROM}, when address = 203.0.113.9 and host = box" and normal.because == "my own scanner" and before != store.alerts_stamp
    assert FROM not in titles(store) and FROM in titles(store, normal=True) and store.alert(a.number).normal == normal.number
    w = Watcher(store, OWN)
    store.add([at(30 + n) for n in range(5)])                          # it goes on, which is once
    w.step()
    store.add([at(40 + n) for n in range(5)])
    w.step()
    assert FROM not in titles(store) and store.alert(a.number).count == 12 and store.normals()[0].times == 1 and store.normals()[0].last == at(44).when
    store.add([at(5 + n / 10, address="203.0.113.77") for n in range(12)])
    w.step()
    assert named(store, FROM).address == "203.0.113.77"                # another address isn't normal
    assert store.remove_normal(normal.number) == 1 and titles(store).count(FROM) == 2 and store.normals() == []
    with pytest.raises(StoreError, match="nothing that's normal"):
        store.remove_normal(normal.number)
    with pytest.raises(QueryError):
        store.add_normal(a, "address = ")
    assert store.normals() == []


def test_what_isnt_normal_isnt_hidden_by_what_is(tmp_path):
    """A rule that isn't serious has one alert for a computer. What's normal in it mustn't take what isn't along."""
    rules = parse_rules("title: Somebody signed in\nlevel: low\nlogsource: {product: hearthglyph}\ndetection: {s: {what: sign-in}, condition: s}\n")[0]
    with LogStore(tmp_path / "logs.db") as store:
        w = Watcher(store, rules)
        store.add([at(n, WORKED, user="backup") for n in range(3)])
        w.step()
        store.add_normal(store.alerts()[0], "user = backup")
        store.add([at(5, WORKED, user="backup"), at(6, WORKED, user="ana")])
        assert len(w.step()[0]) == 1
        a, = store.alerts()
        assert (a.user, a.count) == ("ana", 1)
        assert store.add_normal(a, "user = cy")[1] == 0 and len(store.alerts()) == 1


def test_normal_while_it_goes_on(tmp_path):
    """Many failures for an account from one address are normal, until another address joins in."""
    with LogStore(tmp_path / "logs.db") as store:
        w = Watcher(store, OWN)
        store.add([at(n) for n in range(12)])
        w.step()
        store.add_normal(named(store, ONE_ACCOUNT), "address = 203.0.113.9")
        store.add([at(13)])
        w.step()
        assert ONE_ACCOUNT not in titles(store)
        store.add([at(14, address="203.0.113.50")])
        w.step()
        assert named(store, ONE_ACCOUNT).count == 14 and len(store.alert_events(named(store, ONE_ACCOUNT).number)) == 14


def test_choices():
    a = logstore.Alert(1, "x", "low", 1, *[at(0).when] * 3, host="box", user="a*[b]?", address="10.0.0.1")
    e = Event(host="box", user="a*[b]?", address="10.0.0.1", more={"Image": "C:\\Program Files\\x.exe"})
    got = normal_choices(a, [e])
    words, where = got[0]
    assert words == "on box, by a*[b]?, from 10.0.0.1, with C:\\Program Files\\x.exe" and got[-1][1] == ""
    assert len({x for _, x in got}) == len(got) == 11
    for words, where in got[:-1]:
        fits = logstore._fits(where)
        assert fits(e), where
        assert not fits(Event(host="other", user="aZ[b]c", address="10.0.0.2"))         # a name can't be a way to stand for others
    assert [x for x, _ in normal_choices(logstore.Alert(1, "x", "low", 1, *[at(0).when] * 3, host="box"), [])] == ["on box", "always: this rule raises no alerts any more"]


def test_a_store_from_before(tmp_path, monkeypatch):
    """One that has alerts, and nothing yet for what's normal."""
    path = tmp_path / "logs.db"
    with LogStore(path) as store:
        watch(store)
        store.add([at(n) for n in range(12)])
        watch(store)
        was = titles(store)
    db = sqlite3.connect(path)
    db.executescript("DROP TABLE normal_here; ALTER TABLE alerts RENAME TO old; DROP INDEX alerts_same; DROP INDEX alerts_last; DROP INDEX alert_events_event; DROP TABLE alert_events")
    db.executescript(logstore._ALERTS)
    columns = [x[1] for x in db.execute("PRAGMA table_info(alerts)")]
    db.executescript(f"INSERT INTO alerts SELECT {', '.join(columns)} FROM old; DROP TABLE old")
    db.close()
    assert "done" not in columns
    with LogStore(path) as store:
        assert titles(store) == was and not store.alerts()[0].done
        store.add_normal(named(store, FROM))
        assert len(store.alerts()) == len(was) - 1


# ------------------------------------------------------------ the screens
def screen(scene, size=(118, 34)):
    app = App(scene, headless=size)
    app.step()
    assert app.wait_until(lambda: scene.view is not None)
    return app


def test_the_list(store, tmp_path):
    scene = AlertsScene(store.path)
    app = screen(scene)
    shown = app.step()
    assert "3 alerts to look at" in shown and "To look at · 3 rows" in shown and "ana, 203.0.113.9, box" in shown and "12 events" in shown
    assert [r["level"] for r in scene.view.shown] == ["medium", "medium", "low"]
    chosen = scene.current
    app.feed("d")
    app.step()
    assert app.wait_until(lambda: len(scene.view.shown) == 2) and store.alert(chosen.number).done
    app.feed("a")
    assert "All, those you've looked at too · 3 rows" in app.step() and "done" in app.step()
    app.feed("a")
    assert "no alert was put away" in app.step()
    app.feed("a", "n")
    assert app.wait_until(lambda: type(app.scene).__name__ == "_Choose")
    shown = app.step()
    assert "No more alerts from" in shown and "on box, by ana, from 203.0.113.9" in shown and "every event in it fits: host = box" in shown
    app.feed("end")
    assert "Fewer is safer" in app.step() or app.feed("up") or "Fewer is safer" in app.step()
    app.feed("home", "enter")
    app.step()
    app.feed(*"mine", "enter")
    app.step()
    assert app.wait_until(lambda: store.normals())
    assert store.normals()[0].because == "mine" and store.normals()[0].filter == "host = box and user = ana and address = 203.0.113.9"
    assert app.wait_until(lambda: len(scene.view.shown) == 1)
    app.feed("N")
    app.step()
    assert app.wait_until(lambda: app.scene.got)
    shown = app.step()
    assert isinstance(app.scene, NormalScene) and "mine · since" in shown and "has kept nothing back yet" in shown
    app.feed("t")
    assert app.wait_until(lambda: app.scene.got == [])
    app.feed("escape")
    app.step()
    assert app.wait_until(lambda: len(scene.view.shown) == 2) and store.normals() == []


def test_it_keeps_up(store):
    scene = AlertsScene(store.path)
    app = screen(scene)
    chosen = scene.view.shown[1]["_a"].number
    app.feed("down")
    app.step()
    store.add([at(60, WORKED)])
    watch(store)
    scene._look()
    assert app.wait_until(lambda: len(scene.view.shown) == 6) and scene.current.number == chosen


def test_one_alert(store):
    scene = AlertsScene(store.path)
    app = screen(scene)
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, AlertScene) and app.wait_until(lambda: app.scene.events)
    shown = app.step()
    assert "What else can set it off" in shown and "What its rule looks for" in shown and "sign-in-failed ana 11" in shown
    app.feed("up", "enter")
    app.step()
    assert isinstance(app.scene, EventScene) and app.scene.event.message == "sign-in-failed ana 10" and app.wait_until(lambda: app.scene.near)
    assert "What happened around it on box" in app.step()
    app.feed("escape", "d")
    app.step()
    assert app.wait_until(lambda: app.scene is scene and len(scene.view.shown) == 2)


def test_a_filter_of_your_own(store):
    scene = AlertsScene(store.path)
    app = screen(scene)
    app.feed("n")
    assert app.wait_until(lambda: app.scene is not scene)
    app.feed("up", "enter")                                            # the last
    app.step()
    app.feed("ctrl+u", *"user = ", "enter")
    assert "✖" in app.step() or type(app.scene).__name__ == "TextPrompt"
    app.feed("ctrl+u", *"user = ana", "enter")
    app.step()
    app.feed("enter")
    app.step()
    assert app.wait_until(lambda: store.normals()) and store.normals()[0].filter == "user = ana"


def test_with_nothing_and_with_trouble(tmp_path):
    LogStore(tmp_path / "logs.db").close()
    assert "no rules have watched" in screen(AlertsScene(tmp_path / "logs.db"), (140, 30)).step()
    scene = AlertsScene(tmp_path / "nowhere.db")
    app = App(scene, headless=(100, 24))
    app.step()
    assert app.wait_until(lambda: scene.error) and "there's no store" in app.step()


def test_from_the_detection_screen(store):
    app = screen(DetectScene(Detections(), store=store.path))
    app.feed("a")
    app.step()
    assert isinstance(app.scene, AlertsScene) and app.wait_until(lambda: app.scene.alerts)


# ------------------------------------------------------------ the command
def test_the_commands(store, capsys, monkeypatch):
    def run(*words):
        try:
            code = main(["detect", "--store-file", str(store.path), *words])
        except SystemExit as e:
            code = e.code
        return code, *capsys.readouterr()
    number = named(store, FROM).number
    assert f"alert {number}" in run("--alerts")[1] and run("--normal")[0] == 1
    code, out, err = run("--normal-here", str(number), "--because", "my scanner")
    assert code == 0 and "when host = box and user = ana and address = 203.0.113.9" in out and "1 alert put away" in err and "--not-normal 1" in err
    code, out, err = run("--alerts")
    assert FROM not in out and "1 more put away" in err
    code, out, err = run("--normal")
    assert code == 0 and out.startswith(f"1     {FROM}, when host = box") and "my scanner · since" in out and "has kept nothing back yet" in out
    assert json.loads(run("--normal", "--format", "json")[1])[0]["because"] == "my scanner"
    assert "1 alert is there again" in run("--not-normal", "1")[1]
    assert run("--normal-here", str(number), "--filter", "user = cy")[0] == 0 and FROM in run("--alerts")[1]
    for wrong, says in ((["--normal-here", "99"], "there's no alert 99"), (["--not-normal", "99"], "nothing that's normal"), (["--because", "x"], "--normal-here"), (["--normal", "--alerts"], "by themselves"),
                        (["--normal-here", str(number), "--filter", "user = "], "error")):
        code, out, err = run(*wrong)
        assert code == 2 and says in err

    opened = []
    monkeypatch.setattr("hearthglyph.bench.alerts_ui.run_alerts", lambda path, read, **kw: opened.append(read(store)))
    terminal = io.StringIO()
    terminal.isatty = lambda: True
    monkeypatch.setattr("sys.stdout", terminal)
    assert main(["detect", "--store-file", str(store.path), "--alerts", "--at-least", "medium"]) == 0
    assert len(opened[0]) == 2
