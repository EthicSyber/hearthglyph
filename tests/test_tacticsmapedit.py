import copy

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.tacticsmapedit import TacticsMapEditor, looks_of
from hearthglyph.engine.tactics import SAMPLE, Placed, TacticsMap, load_tactics
from hearthglyph.term import App, Key, Mouse


def editor(path=None, size=(100, 30)):
    ed = TacticsMapEditor(path)
    app = App(ed, headless=size)
    app.step(dt=0)
    return ed, app


def press(app, *keys):
    for k in keys:
        app.feed(Key(k))
        app.step(dt=0)


def test_what_would_spoil_a_battle():
    assert SAMPLE.problems({"white", "black"}) == []
    one = TacticsMap(["...."] * 4, units=[Placed("knight", 1, 0, 0)])
    assert any("two sides" in p for p in one.problems())
    bad = TacticsMap(["..~#"] * 4, units=[Placed("knight", 1, 2, 0), Placed("knight", 2, 3, 0),
                                          Placed("flier", 2, 2, 1), Placed("nobody", 1, 0, 0),
                                          Placed("knight", 1, 9, 9), Placed("soldier", 1, 0, 1),
                                          Placed("archer", 2, 0, 1)], goal="leader", factions={1: "purple"})
    text = " | ".join(bad.problems({"white", "black"}))
    for bit in ("can't stand on water", "can't stand on rock", "no job 'nobody'", "off the board", "two units at 0,1",
                "side 1 has no leader", "no faction 'purple'"):
        assert bit in text, bit
    assert "flier" not in text                                                # fliers cross water


def test_painting_ground_and_heights_and_undo():
    ed, app = editor()
    ed.cursor = [0, 3]
    press(app, "~", "enter")
    assert ed.map.rows[3][0] == "~" and ed.dirty
    press(app, "ctrl+z")
    assert ed.map.rows[3][0] == "."
    ed.cursor = [12, 7]
    press(app, "_", "f")                                                      # the whole patch of grass
    assert ed.map.rows[7][12] == "_" and ed.map.rows[9][19] == "_" and ed.map.rows[7][8] == ","
    press(app, "tab")
    assert ed.mode == "height"
    press(app, "4", "enter", "+", "+")
    assert ed.map.heights[7][12] == "6"
    press(app, "-")
    assert ed.map.heights[7][12] == "5"
    x, y = 5 * 4 + 1, 1 + 2 * 2                                               # tile 5,2 on screen
    app.feed(Mouse(x, y, "left", "press"))
    app.step(dt=0)
    assert ed.map.heights[2][5] == "4"
    app.feed(Mouse(x + 4, y, "left", "drag"))
    app.step(dt=0)
    assert ed.map.heights[2][6] == "4"
    app.feed(Mouse(1, 1, "right", "press"))                                    # picks up the height at 0,0
    app.step(dt=0)
    assert ed.height == 0


def test_units_leaders_looks_and_factions():
    ed, app = editor()
    press(app, "tab", "tab")
    assert ed.mode == "units"
    ed.cursor = [0, 4]
    press(app, "j", "t", "o", "enter")
    p = ed.unit_at(0, 4)
    assert p is not None and p.team == 2 and p.job == ed.job and p.facing == "e"
    press(app, "o")
    assert p.facing == "s"
    press(app, "l")
    assert p.leader and not any(q.leader for q in ed.map.units if q.team == 2 and q is not p)
    assert looks_of("white")[0] == "" and "griffon" in looks_of("white") and looks_of(None) == [""]
    press(app, "k")
    assert p.look == "hero"                                                    # side 2 are the black knights
    press(app, "F")                                                           # side 2: black → none
    assert 2 not in ed.map.factions and p.look == ""
    press(app, "F")
    assert ed.map.factions[2] == "white"
    press(app, "x")
    assert ed.unit_at(0, 4) is None
    ed.cursor = [3, 5]                                                        # water: the problems say so
    press(app, "enter")
    assert any("can't stand on water" in q for q in ed.problems) and "before it can be played" in app.screen.front.text()


def test_resizing_and_up_close():
    ed, app = editor()
    ed.resize("12x6")
    assert len(ed.map.rows) == 6 and all(len(r) == 12 for r in ed.map.rows) and len(ed.map.heights[0]) == 12
    assert all(p.x < 12 and p.y < 6 for p in ed.map.units)
    ed.resize("24x12")
    assert ed.map.rows[11] == "." * 24
    ed.resize("nonsense")
    assert len(ed.map.rows) == 12
    press(app, "v")
    assert ed.close and ed.canvas is not None
    press(app, "r")
    assert ed._iso().view.turn == 1 and ed.step(0, -1) != (0, -1)


def test_saving_playing_and_the_command(tmp_path):
    path = tmp_path / "battle.json"
    ed, app = editor(path)
    press(app, "tab", "tab", "F")                                             # side 1: white → black
    ed._save(path)
    back = load_tactics(path)
    assert back.factions[1] == "black" and back.rows == SAMPLE.rows and not ed.dirty
    press(app, "g")
    from hearthglyph.bench.tactics_ui import TacticsScene
    assert isinstance(app.scene, TacticsScene)
    press(app, "q")
    assert app.scene is ed
    ed.map = copy.deepcopy(ed.map)
    ed.map.units = [u for u in ed.map.units if u.team == 1]
    ed.change(lambda: None)
    press(app, "g")
    assert app.scene is ed                                                    # one side: it won't play
    scene, name = _scene("tacticsmap", build_parser().parse_args(["tacticsmap", str(path)]))
    assert isinstance(scene, TacticsMapEditor) and name == "tacticsmap" and scene.map.factions[1] == "black"


def test_a_games_shared_jobs():
    from dataclasses import replace
    from hearthglyph.engine.tactics import JOBS, TacticsMap
    ranger = replace(JOBS["archer"], name="ranger", glyph="R", reach=(2, 4))
    shared = {**JOBS, "ranger": ranger}
    battle = TacticsMap(["......"] * 4, units=[Placed("ranger", 1, 0, 0, leader=True),
                                               Placed("knight", 2, 5, 3, leader=True)])
    assert any("no job 'ranger'" in p for p in battle.problems())
    assert battle.problems(jobs=shared) == []
    ed = TacticsMapEditor(jobs=shared)
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    ed.map = battle
    ed.change(lambda: None)
    assert ed.problems == [] and "ranger" in ed.jobs
    press(app, "g")
    from hearthglyph.bench.tactics_ui import TacticsScene
    assert isinstance(app.scene, TacticsScene) and app.scene.battle.jobs["ranger"].reach == (2, 4)
    assert ed.map.jobs is None                                               # not saved into the battle
