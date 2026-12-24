"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.engine.commander import Commander
from hearthglyph.engine.mission import MissionRun
from hearthglyph.engine.rts import load_map, rules_from_data, terrain_from_data
from hearthglyph.term import App, Key


def test_every_map_can_be_played():
    data = game.rules()
    kinds, _ = rules_from_data(data)
    assert len(game.maps()) >= 2
    for path in game.maps():
        battle = load_map(path)
        assert battle.problems(kinds, terrain_from_data(data)) == [], path.name
        assert battle.teams == [1, 2]


def test_the_mortar_is_ours():
    kinds, _ = rules_from_data(game.rules())
    mortar = kinds["mortar"]
    assert "mortar" in kinds["factory"].builds and mortar.reach > kinds["tank"].reach
    scene = game.skirmish(load_map(game.maps()[0]))
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    f = scene.field
    factory = f.add("factory", 1, 12, 18)
    f.money[1] = 5000
    assert f.produce(factory, "mortar") == "" and factory.queue == ["mortar"]


def test_a_skirmish_against_the_computer():
    scene = game.skirmish(load_map(game.maps()[1]), level=3)
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    assert scene.them is not None and scene.them.level == 3 and not scene.lab
    for _ in range(30 * 20):
        app.step(dt=1 / 30)
    assert len(scene.field.alive(2)) > 0                                          # it's building up


def test_the_mission_can_be_won():
    m = game.missions()[0]
    run = MissionRun(m, seed=1)
    you = Commander(run.field, 1, 5, seed=2)                                      # the computer plays your side
    while not run.result and run.field.time < 900:
        run.step(1 / 30)
        you.update(1 / 30)
    assert run.result == "won", run.why
    assert any(u.kind.name == "mortar" for u in run.field.units)                  # the mortar came


def test_the_menu_keeps_records():
    t = game.Title(keep=False)
    app = App(t, headless=(80, 30))
    app.step(dt=0)
    app.feed(Key("down"))
    app.feed(Key("right"))
    app.step(dt=0)
    assert t.map_at == 1
    app.feed(Key("up"))
    app.feed(Key("enter"))
    app.step(dt=0)
    battle = app.scene
    assert isinstance(battle, RtsScene)
    for u in battle.field.units:
        if u.team == 2 and u.kind.building:
            u.hp = 0
    for _ in range(3):
        app.step(dt=1 / 30)
    assert battle.over == "won" and t.records["wins"] == 1
    battle.leave()
    app.step(dt=0)
    assert app.scene is t


def test_the_editors_use_these_rules():
    ed = game.editor()
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    assert "mortar" in ed.kinds
    app.feed(Key("g"))
    app.step(dt=0)
    assert isinstance(app.scene, RtsScene)
