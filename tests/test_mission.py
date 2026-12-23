import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtsmapedit import RtsMapEditor
from hearthglyph.engine.commander import Commander
from hearthglyph.engine.mission import (TOWERS, Mission, MissionRun, Objective, Trigger, load_mission, sample_defence,
                                        sample_mission, save_mission)
from hearthglyph.engine.rts import BattleMap, Placed
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key

ROWS = ["####################",
        "#..................#",
        "#..................#",
        "#.*................#",
        "#..................#",
        "####################"]


def small(objectives, triggers=(), computer=None):
    battle = BattleMap(list(ROWS), [Placed("plant", 1, 1, 1, tag="home"), Placed("soldier", 1, 4, 2, tag="hero"),
                                    Placed("plant", 2, 16, 1, tag="theirs"), Placed("soldier", 2, 16, 4)],
                       {1: 500, 2: 0})
    return Mission("Test", battle, list(objectives), list(triggers), "Words first.", 1, computer or {})


def run(r, seconds):
    for _ in range(int(seconds * 30)):
        r.step(1 / 30)
        if r.result:
            return


def test_missions_as_data(tmp_path):
    m = sample_mission()
    again = Mission.from_data(json.loads(json.dumps(m.to_data())))
    assert again.to_data() == m.to_data()
    save_mission(tmp_path / "m.json", m)
    assert load_mission(tmp_path / "m.json").to_data() == m.to_data()
    assert {t.tag for t in m.battle.things if t.tag} == {"your-yard", "their-yard"}
    with pytest.raises(HearthValueError):
        Objective("a", "conquer", "?")
    with pytest.raises(HearthValueError):
        Objective("a", "protect", "Keep it")                   # what?
    with pytest.raises(HearthValueError):
        Trigger({"weather": 1}, [{"say": "hi"}])
    with pytest.raises(HearthValueError):
        Trigger({"time": 1}, [{"dance": "hi"}])
    with pytest.raises(HearthValueError):
        small([Objective("k", "protect", "Keep it", tag="home")])   # nothing to win by
    with pytest.raises(HearthValueError):
        small([Objective("a", "survive", "Last", amount=5)], [Trigger({"time": 1}, [{"reveal": "b"}])])
    with pytest.raises(CorruptSaveError):
        Mission.from_data({"map": {"rows": ["#"]}, "objectives": [{"id": "a", "kind": "odd", "text": ""}]})


def test_winning_and_losing():
    r = MissionRun(small([Objective("last", "survive", "Last ten seconds", amount=10),
                          Objective("keep", "protect", "Keep the hero alive", tag="hero")]))
    run(r, 12)
    assert r.result == "won" and r.status["last"] == "done"
    r = MissionRun(small([Objective("last", "survive", "Last ten seconds", amount=10),
                          Objective("keep", "protect", "Keep the hero alive", tag="hero")]))
    hero = next(u for u in r.field.units if u.tag == "hero")
    hero.hp = 0
    run(r, 1)
    assert r.result == "lost" and r.why == "Failed: Keep the hero alive"
    r = MissionRun(small([Objective("down", "destroy", "Knock down theirs", tag="theirs")]))
    next(u for u in r.field.units if u.tag == "theirs").hp = 0
    run(r, 1)
    assert r.result == "won" and r.said[-2][1] == "Done: Knock down theirs"
    r = MissionRun(small([Objective("all", "destroy", "Knock down side 2", team=2)]))
    for u in r.field.alive(1):
        u.hp = 0
    run(r, 1)
    assert r.result == "lost" and r.why == "Nothing of yours is left."


def test_reach_gather_and_build():
    r = MissionRun(small([Objective("go", "reach", "Get the hero east", area=(14, 2, 2)),
                          Objective("cash", "gather", "Hold 800", amount=800, optional=True),
                          Objective("more", "build", "Have three soldiers", what="soldier", amount=3, optional=True)]))
    hero = next(u for u in r.field.units if u.tag == "hero")
    r.field.give(1, "money", 300)
    for x in (6, 7):
        r.field.add("soldier", 1, x, 4)
    run(r, 1)
    assert r.status["cash"] == "done" and r.status["more"] == "done" and not r.result
    r.field.command([hero], "move", at=(14.5, 2.5))
    run(r, 6)
    assert r.result == "won"


def test_triggers():
    triggers = [
        Trigger({"time": 2}, [{"say": "Two seconds in."}, {"give": {"team": 1, "amount": 100}}]),
        Trigger({"every": 3}, [{"say": "Tick."}], "ticks"),
        Trigger({"enters": {"area": [10, 2, 2], "team": 1}}, [{"reveal": "hidden"},
                                                            {"spawn": {"kind": "soldier", "team": 2, "at": [17, 3],
                                                                       "count": 3, "tag": "ambush",
                                                                       "attack": [10, 2]}}]),
        Trigger({"destroyed": "theirs"}, [{"complete": "hidden"}]),
        Trigger({"fewer": {"team": 2, "than": 1}}, [{"win": "Nobody left over there."}]),
    ]
    m = small([Objective("long", "survive", "Last a while", amount=999),
               Objective("hidden", "destroy", "A secret", tag="theirs", hidden=True)], triggers, {2: 0})
    heard = []
    r = MissionRun(m, on_say=heard.append)
    run(r, 7)
    assert heard[:2] == ["Two seconds in.", "Tick."] and heard.count("Tick.") == 2
    assert r.field.money[1] == 600 and [o.id for o, _ in r.objectives()] == ["long"]
    hero = next(u for u in r.field.units if u.tag == "hero")
    r.field.command([hero], "move", at=(10.5, 2.5))
    run(r, 4)
    assert "New objective: A secret" in heard and len([u for u in r.field.alive(2) if u.tag == "ambush"]) == 3
    assert [o.id for o, _ in r.objectives()] == ["long", "hidden"]
    for u in r.field.alive(2):
        u.hp = 0
    run(r, 1)
    assert r.status["hidden"] == "done" and r.result == "won" and r.why == "Nobody left over there."


def test_the_sample_mission_can_be_won():
    r = MissionRun(sample_mission())
    assert set(r.commanders) == {2} and r.commanders[2].level == 2
    me = Commander(r.field, 1, level=5)
    while not r.result and r.field.time < 60 * 12:
        r.step(1 / 30)
        me.update(1 / 30)
    assert r.result == "won" and r.status["yard"] == "done"
    assert any(text.startswith("Scouts report") for _, text in r.said)


def test_the_lab_plays_a_mission():
    scene = RtsScene(mission=sample_mission())
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    text = app.screen.front.text()
    assert scene.briefing and "Their base sits across the river" in text and "Objectives" in text
    app.step(dt=1.0)
    assert scene.field.time == 0                                   # waits for you
    for k in ("l", "x"):
        app.feed(Key.parse(k))                                     # (any key just closes the briefing)
    press = lambda *keys: [app.feed(Key.parse(k)) for k in keys] and app.step(dt=0)
    press("enter")
    assert not scene.briefing
    for _ in range(30 * 4):
        app.step(dt=1 / 30)
    assert scene.field.time > 3 and "Build up first" in scene.message
    assert "Knock down their yard" in app.screen.front.text() and "computer level 2" in app.screen.front.text()
    press("l")
    assert scene.them is None and scene.message == "The mission says how well the computer plays."
    press("x")
    assert scene.message == "No free soldiers in a mission."
    press("i")
    assert scene.briefing
    press("space")
    next(u for u in scene.field.units if u.tag == "their-yard").hp = 0
    for _ in range(30):
        app.step(dt=1 / 30)
    assert scene.over == "won" and scene.message.startswith("You won")


def test_tags_in_the_map_editor_and_the_command_line(tmp_path):
    ed = RtsMapEditor()
    app = App(ed, headless=(110, 32))
    ed.cursor = [7, 15]
    for k in ("tab", "l"):
        app.feed(Key.parse(k))
    app.step(dt=0)
    ed.tag(ed.map.at(7, 15), "home")
    assert ed.map.at(7, 15).tag == "home" and ed.map.field().units[0].tag == "home"
    app.step(dt=0)
    assert "«home»" in app.screen.front.text()
    path = tmp_path / "mission.json"
    save_mission(path, sample_mission())
    scene, name = _scene("mission", build_parser().parse_args(["mission", str(path)]))
    assert isinstance(scene, RtsScene) and name == "mission" and scene.title == "Hold the crossing"
    scene, _ = _scene("mission", build_parser().parse_args(["mission"]))
    assert scene.mission.title == "Hold the crossing"


def test_hold_waves_and_bounties():
    rows = ["####################",
            "#..................#",
            "#==================#",
            "#..................#",
            "#..................#",
            "####################"]
    battle = BattleMap(rows, [Placed("plant", 1, 1, 3)], {1: 0})
    m = Mission("Hold", battle, [Objective("gate", "hold", "Hold the gate", area=(1.5, 2.5, 1.2), amount=3)],
                [Trigger({"time": 0.5}, [{"spawn": {"kind": "soldier", "team": 2, "at": [18, 2], "count": 4,
                                                    "gap": 1.0, "move": [1, 2]}}]),
                 Trigger({"time": 30, "fewer": {"team": 2, "than": 1}}, [{"win": "Quiet."}])],
                bounty=0.5, anywhere=True, no_build="=", fog=False)
    assert Mission.from_data(json.loads(json.dumps(m.to_data()))).to_data() == m.to_data()
    r = MissionRun(m)
    f = r.field
    assert f.near_base is None and (5, 2) in f.no_build and not f.fog
    f.ready[1] = ["turret", "turret"]
    assert f.can_place(1, "turret", 5, 2) == "nothing can be built there"
    assert f.can_place(1, "turret", 15, 1) == ""                   # far from the plant: fine here
    run(r, 2)
    assert len(f.alive(2)) == 2 and len(r.pending) == 2              # trickling in
    run(r, 12)
    assert r.leaked["gate"] == 3 and r.result == "lost" and r.note(m.objectives[0]) == "3/3 through"
    r = MissionRun(m)
    r.field.ready[1] = ["turret", "turret", "turret"]
    for x in (15, 11, 7):
        r.field.place(1, "turret", x, 1)
    run(r, 40)
    assert r.result == "won" and r.leaked["gate"] < 3
    assert r.field.money[1] == 50 * (4 - r.leaked["gate"])          # half of each soldier's 100


def test_the_sample_defence():
    m = sample_defence()
    assert m.bounty == 0.25 and m.anywhere and m.no_build == "=" and not m.fog
    assert {"workshop", "watchtower", "cannon", "boltcaster"} <= set(TOWERS)
    r = MissionRun(m)
    f = r.field
    assert f.kind("workshop").builds == ("watchtower", "cannon", "boltcaster")
    while not r.result:
        r.step(1 / 30)
    assert r.result == "lost" and f.time < 120                     # nothing built: it falls
    scene = RtsScene(mission=sample_defence())
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    assert "(0/10 through)" in app.screen.front.text() and "crystal" not in app.screen.front.text()
    scene, name = _scene("defence", build_parser().parse_args(["defence"]))
    assert name == "defence" and scene.mission.title == "The long road"
