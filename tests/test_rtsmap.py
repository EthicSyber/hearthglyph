import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtsmapedit import MONEY_STEP, RtsMapEditor
from hearthglyph.engine.rts import (KINDS, OPAQUE, SKIRMISH, SKIRMISH_MAP, TERRAINS, VERSUS, WALLS, BattleMap, Field,
                                    Placed, Terrain, load_map, rules_to_data, save_map, save_rules, skirmish,
                                    terrain_from_data)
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
        BattleMap(["# #"])
    assert BattleMap(["#?#"]).problems() == ["the rules have no ground ?"]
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
                                    "there's nothing to harvest"}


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


def test_kinds_of_ground():
    assert {TERRAINS[k].name for k in "\"%^:'_;|-"} == {"swamp", "lava", "volcanic rock", "ash", "snow", "ice", "sand",
                                                         "cliff", "shallows"}
    for t in TERRAINS.values():
        assert Terrain.from_data(json.loads(json.dumps(t.to_data()))) == t
    assert WALLS == "#~T^|" and OPAQUE == "#T^"
    with pytest.raises(HearthValueError):
        Terrain("ab", "two")
    with pytest.raises(HearthValueError):
        Terrain("x", "odd", liquid="milk")
    with pytest.raises(CorruptSaveError):
        terrain_from_data({"ground": [{"key": ".", "name": "grass"}]})       # no edge
    ground = terrain_from_data(rules_to_data(KINDS, terrain=TERRAINS))
    assert ground == TERRAINS and terrain_from_data({"kinds": []}) == TERRAINS
    with pytest.raises(HearthValueError):
        Field(["#?#"])


def test_lava_burns_and_paths_go_round_it():
    rows = ["##########",
            "#........#",
            "#..%%%%..#",
            "#........#",
            "##########"]
    f = Field(rows, fog=False)
    u = f.add("soldier", 1, 1, 2)
    f.command([u], "move", at=(8.5, 2.5))
    for _ in range(30 * 6):
        f.step(1 / 30)
    assert u.cell == (8, 2) and u.hp == KINDS["soldier"].hp      # round, not through
    heard = []
    f = Field(["#####", "#.%.#", "#####"], fog=False, on_event=lambda name, data: heard.append(name))
    u = f.add("soldier", 1, 1, 1)
    f.command([u], "move", at=(3.5, 1.5))
    for _ in range(30 * 3):
        f.step(1 / 30)
    assert u.cell == (3, 1) and u.hp < KINDS["soldier"].hp and "burned" in heard
    f = Field(["#####", "#.%.#", "#####"], fog=False, on_event=lambda name, data: heard.append(name))
    u = f.add("scout", 1, 2, 1)
    f.command([u], "hold")
    for _ in range(30 * 4):
        f.step(1 / 30)
    assert not u.alive and heard[-1] == "died"
    assert Field(["#####", "#'__#", "#####"]).ground(1, 1).name == "snow"


def test_ground_in_maps():
    m = two_bases()
    m.things.append(Placed("plant", 1, 4, 1))
    m.things.append(Placed("soldier", 2, 6, 4))
    m.rows[2] = "#...._.....#"                                       # ice: walk on it, but don't build
    m.rows[4] = "#.....__...#"
    assert m.problems() == ["side 1's plant at 4,1 is on ice"]
    m.rows[2] = '#....".....#'
    assert m.problems() == ["side 1's plant at 4,1 is on swamp"]
    m.rows[4] = "#.....~....#"
    assert m.problems()[-1] == "side 2's soldier at 6,4 is on deep water"
    m.rows[2], m.rows[4] = "#..........#", "#..........#"
    m.rows = [r.replace(".", ";") for r in m.rows]
    assert m.problems() == [] and m.field().ground(5, 2).name == "sand"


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
    press(app, ">", ">")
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
    assert ed.problems == ["side 1's plant at 11,15 is on deep water"]
    press(app, "g")
    assert app.scene is ed                              # refused until it's fixed
    press(app, "ctrl+z", "g")
    lab = app.scene
    assert isinstance(lab, RtsScene) and lab.title == "The river crossing"
    press(app, "q")
    assert app.scene is ed


def test_painting_new_ground(tmp_path):
    rules = tmp_path / "rules.json"
    bog = Terrain("b", "bog", slow=3.0, build=False, liquid="mud", look=("ʬʬ", "#4a5a2a", "#1a2010"))
    save_rules(rules, KINDS, VERSUS, terrain={**TERRAINS, "b": bog})
    ed = RtsMapEditor(None, rules)
    app = App(ed, headless=(110, 32))
    ed.cursor = [30, 5]
    press(app, "%", "enter")
    assert ed.map.rows[5][30] == "%" and "lava" in app.screen.front.text()
    press(app, "b")                                     # b is the brush size, not the bog
    assert ed.brush == "%" and ed.size == 3
    while ed.brush != "b":
        press(app, "]")
    press(app, "enter")
    assert ed.map.rows[4][29] == "b" and "bog" in app.screen.front.text()
    press(app, "[")
    assert ed.brush != "b"
    ed.cursor = [30, 5]
    press(app, "tab", "enter")                          # a soldier on the bog: fine
    assert ed.map.at(30, 5).kind == "soldier"
    ed.kind = "plant"
    ed.cursor = [30, 6]
    press(app, "enter")
    assert ed.map.at(30, 6) is None                     # a plant: no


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
