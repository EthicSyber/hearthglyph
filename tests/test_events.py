"""Events in maps: triggers, conditions, actions, and the lines they say."""
from __future__ import annotations

import json

import pytest

from hearthglyph.realm import maps
from hearthglyph.realm.dialogue import flag_store
from hearthglyph.realm.editor import MapEditor
from hearthglyph.realm.events import check_events, event_key, matches
from hearthglyph.realm.geometry import Vec
from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene, SayScene
from hearthglyph.term import App

ROWS = ["##########",
        "#........#",
        "#....#...#",
        "#....#...#",
        "##########"]


def _data(events, things=None):
    return {"format": maps.FORMAT, "version": maps.VERSION, "key": "hall", "name": "Hall", "kind": "dungeon",
            "tier": "deep1", "legend": {"#": "wall", ".": "floor"}, "rows": ROWS, "start": [1, 1],
            "things": things or [{"type": "chest", "x": 8, "y": 3, "item": "potion"},
                                 {"type": "npc", "x": 3, "y": 3, "name": "Mara", "lines": ["Hi."], "portrait": "mara"}],
            "events": events}


def _play(events, things=None):
    data = _data(events, things)
    assert not [p for p in maps.check(data) if p.startswith("error")], maps.check(data)
    area, start = maps.map_to_area(maps.parse(data))
    adv = Adventure(1)
    adv.world.areas["hall"] = area
    adv.area_key, adv.pos = "hall", start
    sc = ExploreScene(adv)
    app = App(sc, headless=(100, 30))
    app.step()
    return app, sc, adv


def _walk(app, sc, *steps):
    for d in steps:
        sc.try_move(Vec(*d))
        app.step()


def _read(app):
    """Read through any lines an event is saying; returns them."""
    seen = []
    while isinstance(app.scene, SayScene):
        seen.append(app.scene.pages[app.scene.i][1])
        app.feed("enter")
        app.step()
    return seen


def test_stepping_somewhere_happens_once():
    app, sc, adv = _play([{"when": {"step": [3, 1, 2, 1]}, "do": [{"say": ["One.", "Two."], "who": "Mara"},
                                                                    {"give": "ether"}, {"set": "stepped"}]}])
    _walk(app, sc, (1, 0))
    assert not isinstance(app.scene, SayScene)
    ethers = adv.party.inventory["ether"]
    _walk(app, sc, (1, 0))
    assert isinstance(app.scene, SayScene) and app.scene.pages[0] == ("Mara", "One.")
    assert "Mara" in app.snapshot() and "One." in app.snapshot()
    assert _read(app) == ["One.", "Two."]
    assert adv.party.inventory["ether"] == ethers + 1 and flag_store(adv.world.flags)["stepped"] is True
    _walk(app, sc, (1, 0), (-1, 0))
    assert not isinstance(app.scene, SayScene)                     # once
    assert flag_store(adv.world.flags)[event_key("hall", 0)] is True


def test_again_and_again_and_only_if():
    app, sc, adv = _play([{"when": {"step": [2, 1]}, "once": False, "if": {"money": 1}, "do": {"earn": 1}}])
    adv.party.money = 0
    _walk(app, sc, (1, 0), (-1, 0))
    assert adv.party.money == 0
    adv.party.money = 5
    _walk(app, sc, (1, 0), (-1, 0), (1, 0))
    assert adv.party.money == 7


def test_walls_open_things_go_and_the_party_moves():
    app, sc, adv = _play([
        {"when": {"step": [4, 1]}, "do": [{"tile": "floor", "at": [5, 2]}, {"remove": "Mara"}, {"shake": 0.5}]},
        {"when": {"step": [5, 2]}, "do": {"teleport": [8, 1]}}])
    _walk(app, sc, (1, 0), (1, 0), (1, 0))
    assert adv.area.map.key(5, 2) == "floor" and not [e for e in adv.area.entities if e.name == "Mara"]
    assert sc.quake.trauma > 0
    _walk(app, sc, (1, 1))
    assert adv.pos == Vec(8, 1)


def test_chests_flags_and_fallen_foes():
    app, sc, adv = _play([
        {"when": {"open": [8, 3]}, "do": {"set": "opened"}},
        {"when": {"flag": "opened"}, "do": {"say": "A click."}},
        {"when": {"defeated": "The Warden"}, "do": [{"say": "The doors unlock."}, {"tile": "floor", "at": [5, 3]}]}])
    chest = next(e for e in adv.area.entities if e.kind == "chest")
    sc._interact(chest)
    app.step()
    assert flag_store(adv.world.flags)["opened"] is True and _read(app) == ["A click."]
    flag_store(adv.world.flags)["defeated:The Warden"] = True
    app.step()
    assert _read(app) == ["The doors unlock."] and adv.area.map.key(5, 3) == "floor"


def test_arriving_and_ending_in_a_fight():
    app, sc, adv = _play([{"when": {"enter": True}, "do": [{"say": "Ambush!"},
                                                           {"fight": ["slime", "slime"], "won": "survived"}]}])
    assert isinstance(app.scene, SayScene)
    _read(app)
    assert isinstance(app.scene, BattleScene) and len(app.scene.battle.enemies) == 2


def test_names_and_words_are_filled_in():
    app, sc, adv = _play([{"when": {"enter": True}, "do": {"say": "Welcome, {hero}."}}])
    assert _read(app) == [f"Welcome, {adv.party.members[0].name}."]


@pytest.mark.parametrize("events, problem", [
    ({}, '"events" is a list'),
    ([{"do": {"say": "x"}}], '"when" is one of'),
    ([{"when": {"touch": [1, 1]}, "do": {"say": "x"}}], '"when" is one of'),
    ([{"when": {"step": [40, 1]}, "do": {"say": "x"}}], "is off the map"),
    ([{"when": {"step": [1, 1, 0, 1]}, "do": {"say": "x"}}], "is off the map"),
    ([{"when": {"step": [1]}, "do": {"say": "x"}}], "is [x, y] or [x, y, width, height]"),
    ([{"when": {"enter": True}}], 'needs something to "do"'),
    ([{"when": {"enter": True}, "do": {"say": 3}}], '"say" is some text'),
    ([{"when": {"enter": True}, "do": {"tile": "marshmallow", "at": [1, 1]}}], "unknown tile 'marshmallow'"),
    ([{"when": {"enter": True}, "do": {"tile": "floor"}}], '"tile" needs "at"'),
    ([{"when": {"enter": True}, "do": {"teleport": [5, 2]}}], "teleports into wall"),
    ([{"when": {"enter": True}, "do": {"shake": 4}}], '"shake" is from 0 to 1'),
    ([{"when": {"enter": True}, "do": {"give": "unicorn"}}], "unknown item 'unicorn'"),
    ([{"when": {"enter": True}, "if": {"wished": True}, "do": {"say": "x"}}], "unknown condition 'wished'"),
    ([{"when": {"enter": True}, "do": {"say": "x"}, "often": True}], "unknown field 'often'"),
])
def test_bad_events_are_explained(events, problem):
    probs = check_events(events, _data([]))
    assert any(problem in p for p in probs if p.startswith("error")), probs


def test_warnings():
    probs = check_events([{"when": {"open": [2, 2]}, "do": {"remove": "Nobody"}}], _data([]))
    assert any("there's none there" in p for p in probs) and any("nothing on the map" in p for p in probs)


def test_matching():
    assert matches({"step": [2, 2, 3, 2]}, "step", (4, 3)) and not matches({"step": [2, 2, 3, 2]}, "step", (5, 3))
    assert matches({"open": [1, 2]}, "open", (1, 2)) and not matches({"enter": True}, "step", (1, 1))


def test_map_files_keep_events():
    ev = [{"when": {"enter": True}, "do": {"say": "Hello."}}, {"when": {"step": [2, 1]}, "do": {"set": "x"}}]
    area, start = maps.map_to_area(maps.parse(_data(ev)))
    back = maps.area_to_map(area, start)
    assert back["events"] == ev
    text = maps.dumps(back)
    assert '\n "events": [\n  {"when": {"enter": true}' in text and json.loads(text)["events"] == ev
    assert any("events" in p for p in maps.check(_data({"bad": 1})))


def test_writing_events_in_the_editor():
    from hearthglyph.realm.talkedit import ConversationEditor
    ed = MapEditor(data=_data([]))
    app = App(ed, headless=(110, 32))
    app.step()
    ed.grid.move_to(2, 1)
    ed.write_events()
    app.step()
    w = app.scene
    assert isinstance(w, ConversationEditor) and "Hall's events" in app.snapshot() and "ctrl+t" not in app.snapshot()
    assert json.loads("\n".join(w.area.lines))[0]["when"] == {"step": [2, 1]}
    w.area.lines = json.dumps([{"when": {"step": [99, 1]}, "do": {"say": "x"}}]).split("\n")
    w._recheck()
    assert w.errors
    w.area.lines = json.dumps([{"when": {"enter": True}, "do": {"say": "Hi."}}]).split("\n")
    w._recheck()
    w.save()
    assert ed.events == [{"when": {"enter": True}, "do": {"say": "Hi."}}] and ed.data()["events"] == ed.events
    ed.grid.history.undo()
    assert ed.events == []


def test_the_sample_cellar_speaks():
    from hearthglyph.realm.library import BUILTIN
    adv = Adventure(1, source=str(BUILTIN / "lamplighter"))
    sc = ExploreScene(adv)
    app = App(sc, headless=(100, 30))
    app.step()
    sc._enter_area("cellar", Vec(1, 1))
    app.step()
    assert "skitters" in _read(app)[0]
    sc.adv.pos = Vec(9, 3)
    sc.try_move(Vec(1, 0))
    app.step()
    said = _read(app)
    assert said[0].startswith("Who comes?") and sc.quake.trauma > 0
