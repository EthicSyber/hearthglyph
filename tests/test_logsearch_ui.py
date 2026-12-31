"""The search screen, and what happened around an event."""
import datetime as dt

import pytest

from hearthglyph.bench import logsearch_ui
from hearthglyph.bench.logs import Event, Reading
from hearthglyph.bench.logs_ui import EventScene, LogsScene, apart
from hearthglyph.bench.logsearch import Search, narrowed, saved_searches
from hearthglyph.bench.logsearch_ui import SearchScene
from hearthglyph.bench.logstore import LogStore
from hearthglyph.term import App
from hearthglyph.term.keys import Mouse

START = dt.datetime(2026, 12, 1, 9).astimezone()


def some():
    out = []
    for n in range(60):
        web = n % 3 == 0
        out.append(Event(START + dt.timedelta(hours=n), "error" if n % 20 == 0 else "info", "sign-in-failed" if web else "sign-in", "web1" if web else "db", "sshd",
                         ("ana", "bob", "a b")[n % 3 if not web else n // 3 % 3], "203.0.113.9", 22, f"number {n}", 7, "system log", {}, f"raw {n}"))
    return out


@pytest.fixture
def where(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "logs.db"
    with LogStore(path) as store:
        store.add(some())
    return path


def start(path, search=Search(), size=(130, 36)):
    app = App(SearchScene(path, search), headless=size)
    app.step()
    settle(app)
    return app, app.scene


def settle(app):
    scene = app.stack[0]
    assert app.wait_until(lambda: not scene.finding and (scene.error or not scene.fields or scene.counts is not None))
    return app.step()


def press(app, *keys):
    app.feed(*keys)
    app.step()
    return settle(app)


def test_a_search_is_typed_narrowed_and_undone(where):
    app, scene = start(where)
    assert "60 events" in app.step() and scene.current.message == "number 59" and "everything" in app.step()
    shot = press(app, "/", *"what = sign-in-failed", "enter")
    assert "20 events of 60" in shot and scene.current.message == "number 57"
    shot = press(app, "/", *" and usr = x")
    assert "did you mean user" in shot
    press(app, "enter")
    assert scene.typing                                                # not until it can be read
    press(app, "escape")
    assert scene.search.filter == "what = sign-in-failed" and scene.total == 20
    scene.view.table.col = scene.columns.index("user")
    user = scene.current.user
    press(app, "=")
    assert scene.search.filter == f"what = sign-in-failed and user = {user}" and {e["user"] for e in scene.view.rows} == {user}
    press(app, "=")                                                    # it's there already
    assert scene.search.filter.count("user") == 1
    press(app, "backspace")
    press(app, "-")
    assert scene.search.filter.endswith(f"user != {user}") and user not in {e["user"] for e in scene.view.rows}
    press(app, "backspace", "backspace")
    assert scene.search == Search() and scene.total == 60
    press(app, "p")
    assert scene.search.filter == "level >= warn" and scene.total == 3
    press(app, "p")
    assert scene.search.filter == ""
    scene.view.table.col = 0
    press(app, "=")
    assert scene.search.filter == ""                                   # a time is the chart's


def test_the_chart_zooms_in(where):
    app, scene = start(where)
    assert "red: errors or worse" in app.step() and sum(scene.worse.values()) == 3
    press(app, "tab", "home")
    n = scene.chart.bars[0][1]
    assert scene.focus == "chart" and f": {n} event" in app.step()
    steps = [scene.chart.step]
    shot = press(app, "enter")
    assert scene.total == n and f"{n} event" in shot and scene.search.since and scene.search.until
    steps.append(scene.chart.step)
    assert steps[1] < steps[0]
    assert press(app, "escape") and scene.focus == "events"
    press(app, "backspace")
    assert scene.total == 60 and not scene.search.since
    press(app, "tab", "end", "enter")                                  # the last bar has the last event in it
    assert scene.current.message == "number 59"
    press(app, "backspace", "t", *"2026-12-02 to 2026-12-02", "enter")
    assert scene.total == 24 and "2026-12-02 to 2026-12-02" in app.step()
    press(app, "t", *"x")
    app.feed("enter")
    assert "can't read" in app.step()
    app.feed("escape")
    app.step()
    at = scene.chart_at.clip
    for _ in range(2):                                                 # once to choose it, once more to zoom in
        app.feed(Mouse(at.x, at.y, "left", "press"))
        app.step()
    settle(app)
    assert scene.total == 1


def test_the_counts(where):
    app, scene = start(where)
    scene.view.table.col = scene.columns.index("user")
    shot = press(app, "i")
    assert "by user" in shot and "3 different" in shot and dict(scene.counts)[("a b",)] == 26 and sum(n for _, n in scene.counts) == 60
    press(app, "tab", "tab")
    assert scene.focus == "counts"
    at = scene.counts_at[0].clip
    for _ in range(2):                                                 # once to choose the second, once more to keep only that
        app.feed(Mouse(at.x, at.y + 1, "left", "press"))
        app.step()
    settle(app)
    assert scene.search.filter == 'user = "a b"' and scene.total == 26
    press(app, "backspace")
    press(app, "down", "-")
    assert scene.search.filter.startswith("user != ") and len(scene.counts) == 2
    press(app, "i")
    assert not scene.fields and scene.focus == "events" and "different" not in app.step()


def test_searches_by_name(where):
    app, scene = start(where, Search("what = sign-in-failed", by="address,user"))
    assert "by address, user" in app.step() and len(scene.counts) == 3
    press(app, "tab", "tab", "enter")
    assert " and address = 203.0.113.9 and user = " in scene.search.filter
    app.feed("w", *"my own", "enter")
    assert "can't be a search's name" in app.step()
    app.feed("w", *"mine", "enter")
    app.step()
    assert saved_searches()["mine"].filter == scene.search.filter
    app.feed("o")
    assert "covered-tracks" in app.step() and "mine" in app.step()
    app.feed(*["down"] * [*saved_searches()].index("sign-ins"), "enter")
    app.step()
    settle(app)
    assert scene.search.filter == "what = sign-in" and scene.fields == ["user", "address"] and scene.total == 40
    app.feed("o", "home", "d")
    app.step()
    assert "mine" not in saved_searches()
    app.feed("d", "escape")
    assert "come with hearthglyph" in app.step()


def test_what_happened_around_an_event(where):
    app, scene = start(where, Search("what = sign-in-failed"))
    app.feed("enter")
    app.step()
    event = app.scene
    assert isinstance(event, EventScene) and app.wait_until(lambda: event.near is not None)
    assert [e.message for e in event.near] == [f"number {n}" for n in range(0, 58, 3)] and "around it on web1" in app.step() and "-3 h" in app.step()
    app.feed("h")
    app.step()
    assert app.wait_until(lambda: len(event.near) == 60) and event.near[event.at] is event.event
    app.feed("up")
    app.step()
    assert event.event.message == "number 56" and "number 56" in app.step()
    app.feed("enter")
    app.step()
    assert app.wait_until(lambda: event.near[event.at].message == "number 56")
    app.feed("escape")
    app.step()
    assert app.scene is scene


def test_around_in_the_store(where):
    with LogStore(where) as store:
        events = list(store.events())
        got = store.around(events[30], most=5, host=False)
        assert got == events[25:36] and got[5] is events[30]
        assert store.around(events[0], most=2, host=False) == events[:3]
        assert {e.host for e in store.around(events[30])} == {events[30].host}
        gone = Event(START, number=10**6)
        assert store.around(gone) == [gone]
        store.add([Event(message=f"no time {n}", raw=str(n)) for n in range(5)])                   # those are all in one place
        late = [e for e in store.events() if e.when is None]
        assert [e.message for e in store.around(late[2], most=1, host=False)] == ["no time 1", "no time 2", "no time 3"]


def test_around_in_a_file():
    events = some()
    app = App(LogsScene(Reading(events=events)), headless=(130, 36))
    app.step()
    app.feed("enter")
    app.step()
    assert app.wait_until(lambda: app.scene.near is not None)
    assert app.scene.near == [e for e in events if e.host == "web1"]


def test_how_far_apart():
    def at(seconds):
        return Event(START + dt.timedelta(seconds=seconds))
    e = at(0)
    assert [apart(e, x) for x in (e, at(0), at(-0.02), at(3.25), at(-45), at(300), at(-7200), at(864_000), Event())] == \
        ["this", "+0 s", "-20 ms", "+3.2 s", "-45 s", "+5 min", "-2 h", "+10 days", ""]


def test_narrowed():
    assert narrowed("", [("user", None)]) == "user = -"
    assert narrowed("a or b", [("user", "x y")]) == '(a or b) and user = "x y"'
    assert narrowed("a", [("user", 'q"\\'), ("port", 22)], True) == 'a and (user != "q\\"\\\\" or port != 22)'
    assert narrowed("a", [("a b", "or")]) == 'a and "a b" = "or"'


def test_when_there_are_a_lot_and_when_it_cant(where, tmp_path, monkeypatch):
    monkeypatch.setattr(logsearch_ui, "_MOST_SHOWN", 10)
    app, scene = start(where)
    assert "60 events" in app.step() and "the last 10 of them" in app.step() and len(scene.view.rows) == 10
    app, scene = start(where, Search("nobody"))
    assert "0 events of 60" in app.step() and "no events fit" in app.step()
    app, scene = start(where, Search("usr = x"))
    assert "did you mean user" in app.step()
    press(app, "/", *["backspace"] * 7, "enter")
    assert scene.total == 60 and not scene.error
    app, scene = start(tmp_path / "none.db")
    assert "✖" in app.step()
    for size in ((40, 10), (70, 22), (20, 5), (300, 80)):
        app, scene = start(where, Search(by="user"), size)
        press(app, "tab", "i", "enter")
