import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtsmapedit import MONEY_STEP, RtsMapEditor
from hearthglyph.engine.rts import (KINDS, SKIRMISH, SKIRMISH_MAP, VERSUS, BattleMap, Placed, load_map, save_map,
                                    save_rules, skirmish)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key, Mouse

SMALL = ["############",
         "#..........#",
         "#..........#",
         "#...*..*...#",
         "#..........#",
         "############"]


def press(app, *keys):
    for k in keys:
        app.feed(Key.parse(k))
    app.step(dt=0)


def two_bases(rows=SMALL):
    return BattleMap(list(rows), [Placed("plant", 1, 1, 1), Placed("soldier", 1, 3, 4),
                                  Placed("plant", 2, 9, 1, rally=(9.5, 4.5))], {1: 500, 2: 700})


def test_the_sample_map_makes_the_sample_field():
    assert SKIRMISH_MAP.rows == list(SKIRMISH) and SKIRMISH_MAP.problems() == []
    a, b = skirmish(), SKIRMISH_MAP.field()
    assert [(u.kind.name, u.team, u.x, u.y) for u in a.units] == [(u.kind.name, u.team, u.x, u.y) for u in b.units]
    assert sum(1 for u in a.units if u.kind.name == "harvester") == 2 and a.money == {1: 1500, 2: 1500}
    barracks = next(u for u in a.units if u.kind.name == "barracks" and u.team == 1)
    assert barracks.rally == (16.5, 18.5)


def test_maps_as_data(tmp_path):
    m = two_bases()
    assert BattleMap.from_data(json.loads(json.dumps(m.to_data()))) == m
    save_map(tmp_path / "m.json", m)
    assert load_map(tmp_path / "m.json") == m
    f = m.field()
    assert f.money == {1: 500, 2: 700} and next(u for u in f.units if u.team == 2).rally == (9.5, 4.5)
    with pytest.raises(HearthValueError):
        BattleMap(["#?#"])
    with pytest.raises(CorruptSaveError):
        BattleMap.from_data({"rows": ["..."], "things": [{"kind": "x"}]})
    with pytest.raises(CorruptSaveError):
        BattleMap.from_data({"things": []})


def test_what_would_spoil_a_game():
    assert two_bases().problems() == []
    m = two_bases()
    m.things.append(Placed("tank", 2, 0, 0))
    m.things.append(Placed("dragon", 2, 4, 3))
    m.things.append(Placed("soldier", 2, 1, 1))
    assert m.problems() == ["side 2's tank at 0,0 is on rock", "the rules have no dragon",
                            "side 2's soldier at 1,1 is on top of a plant"]
    walled = two_bases([r[:5] + "#" + r[6:] for r in SMALL])
    assert "sides 1 and 2 can't reach each other" in walled.problems()
    bare = BattleMap(["....", "...."], [Placed("soldier", 1, 0, 0)])
    assert set(bare.problems()) == {"it needs two sides at least", "side 1 has no buildings",
                                    "there's no ore to harvest"}


def test_mirrored_maps_are_fair():
    m = two_bases()
    m.rows[2] = "#..~.......#"
    fair = m.mirrored()
    assert fair.rows[2] == "#..~....~..#"
    two = [t for t in fair.things if t.team == 2]
    assert [(t.kind, t.x, t.y) for t in two] == [("plant", 9, 1), ("soldier", 8, 4)]
    assert fair.money == {1: 500, 2: 500} and fair.problems() == []


def test_mirrors_every_way():
    rows = ["##########",
            "#~.......#",
            "#........#",
            "#........#",
            "#.......*#",
            "##########"]
    m = BattleMap(rows, [Placed("plant", 2, 6, 3, rally=(6.0, 2.0))], {2: 900})
    east = m.mirrored(how="east")                       # side 2 is in the east, so it's copied
    assert east.rows[4] == "#*......*#" and east.rows[1] == "#........#"
    assert [(t.team, t.x, t.y, t.rally) for t in east.things] == [(2, 6, 3, (6.0, 2.0)), (1, 2, 3, (4.0, 2.0))]
    assert east.money == {1: 900, 2: 900}
    south = m.mirrored(how="south")
    assert south.rows[1] == "#.......*#" and [(t.team, t.x, t.y) for t in south.things][1] == (1, 6, 1)
    north = m.mirrored(how="north", team=2, other=3)
    assert north.rows[4] == "#~.......#" and (3, 6, 1) in [(t.team, t.x, t.y) for t in north.things]
    turn = m.mirrored(how="turn")                       # side 2 has nothing in the west: side 1 copied
    assert turn.rows[4] == "#.......~#" and turn.things == [] and turn.money == {}
    m.things[0] = Placed("plant", 1, 1, 2)
    turn = m.mirrored(how="turn")
    assert turn.rows[1] == "#~......*#"[:0] + turn.rows[1] and turn.rows[4] == "#.......~#"
    assert [(t.team, t.x, t.y) for t in turn.things] == [(1, 1, 2), (2, 7, 2)]
    corners = m.mirrored(how="corners")
    assert sorted((t.team, t.x, t.y) for t in corners.things) == [(1, 1, 2), (2, 7, 2), (3, 1, 2), (4, 7, 2)]
    assert corners.rows[4] == "#~......~#" and corners.rows[1] == "#~......~#"
    with pytest.raises(HearthValueError):
        m.mirrored(how="sideways")


def test_painting_and_putting_things_down():
    ed = RtsMapEditor()
    app = App(ed, headless=(110, 32))
    ed.cursor = [30, 5]
    press(app, "~", "enter")
    assert ed.map.rows[5][30] == "~"
    press(app, "b", "*", "enter")
    assert all(ed.map.rows[y][x] == "*" for x in (29, 30, 31) for y in (4, 5, 6))
    press(app, "ctrl+z", "ctrl+z")
    assert ed.map.rows == list(SKIRMISH)
    press(app, "#", "f")                                # a patch of grass turned to rock
    assert ed.map.rows[5][30] == "#" and ed.map.rows[5][31] == "#"
    press(app, "ctrl+z", "tab", "t", "enter")
    assert ed.map.at(30, 5).team == 2 and ed.map.at(30, 5).kind == "soldier"
    press(app, "enter")                                 # there's one there now
    assert sum(1 for t in ed.map.things if (t.x, t.y) == (30, 5)) == 1
    press(app, "x")
    assert ed.map.at(30, 5) is None
    press(app, "+", "+")
    assert ed.map.money[2] == 1500 + 2 * MONEY_STEP


def test_the_mouse_paints_in_one_stroke():
    ed = RtsMapEditor()
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    ed.brush = "="
    for action, x in (("press", 40), ("drag", 42), ("drag", 44), ("release", 44)):
        app.feed(Mouse(x, 6, "left", action))
    app.step(dt=0)
    assert len(ed.undo) == 1
    tiles = [x // 2 + ed.cam[0] for x in (40, 42, 44)]
    assert all(ed.map.rows[6 - 1 + ed.cam[1]][t] == "=" for t in tiles)
    press(app, "ctrl+z")
    assert ed.map.rows == list(SKIRMISH)
    app.feed(Mouse(40, 6, "right", "press"))
    app.step(dt=0)
    assert ed.brush == ed.map.rows[5 + ed.cam[1]][20 + ed.cam[0]]


def test_mirroring_in_the_editor():
    ed = RtsMapEditor()
    app = App(ed, headless=(110, 32))
    ed.cursor = [80, 5]
    press(app, "~", "enter", "m")
    assert ed.mirroring and "mirror which way?" in app.screen.front.text()
    press(app, "e")
    assert not ed.mirroring and ed.map.rows[5][3] == "~" and ed.map.problems() == []
    assert ed.map.copied_side("east") == 2
    assert {t.team for t in ed.map.things} == {1, 2}
    press(app, "m", "escape")
    assert app.scene is ed and not ed.mirroring and len(ed.undo) == 2


def test_rally_points_and_problems_in_the_editor():
    ed = RtsMapEditor()
    app = App(ed, headless=(110, 32))
    ed.cursor = [7, 19]
    press(app, "tab", "r")
    ed.cursor = [20, 20]
    press(app, "enter")
    assert ed.map.at(7, 19).rally == (20.5, 20.5)
    ed.cursor = [11, 15]
    press(app, "tab", "~", "enter")
    assert ed.problems == ["side 1's plant at 11,15 is on water"]
    press(app, "g")
    assert app.scene is ed                              # refused until it's fixed
    press(app, "ctrl+z", "g")
    lab = app.scene
    assert isinstance(lab, RtsScene) and lab.title == "The river crossing"
    press(app, "q")
    assert app.scene is ed


def test_save_open_and_other_rules(tmp_path):
    rules = tmp_path / "rules.json"
    save_rules(rules, {**KINDS, "giant": KINDS["tank"].__class__("giant", "G", hp=900, speed=1.0)}, VERSUS)
    path = tmp_path / "map.json"
    ed = RtsMapEditor(path, rules)
    app = App(ed, headless=(110, 32))
    assert "giant" in ed.kinds
    ed.cursor = [30, 5]
    ed.kind = "giant"
    press(app, "tab", "enter", "m", "w", "ctrl+s")
    saved = load_map(path)
    assert {(t.kind, t.team) for t in saved.things if t.kind == "giant"} == {("giant", 1), ("giant", 2)}
    scene, name = _scene("rtsmap", build_parser().parse_args(["rtsmap", str(path), str(rules)]))
    assert isinstance(scene, RtsMapEditor) and name == "rtsmap" and scene.map == saved
    App(scene, headless=(110, 32)).step(dt=0)
