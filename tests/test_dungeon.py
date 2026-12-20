"""Dungeons drawn as text, walked in first person, and the dungeon editor."""
from __future__ import annotations

import math

import pytest

from hearthglyph.engine.dungeon import (DUNGEON_LEGEND, EMBER_CELLAR, DungeonWalk, build_dungeon, check_dungeon,
                                        load_dungeon)
from hearthglyph.engine.dungeonedit import DungeonEditor, blank_dungeon
from hearthglyph.engine.leveledit import LevelFile
from hearthglyph.errors import CorruptSaveError
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas


def route(d, a, b, ok=lambda n: True):
    """A way across the grid's rooms from cell a to cell b."""
    prev = {a: None}
    todo = [a]
    for c in todo:
        if c == b:
            break
        x, y = c
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n in d.cells and n not in prev and ok(n):
                prev[n] = c
                todo.append(n)
    if b not in prev:
        return None
    path, c = [], b
    while c:
        path.append(c)
        c = prev[c]
    return path[::-1]


def walk_to(sc, goal, ok=lambda n: True, limit=3000):
    """Steer like a player: turn towards the next cell, open what's ahead, walk."""
    d, you = sc.dungeon, sc.you
    for _ in range(limit):
        here = d.cell_of(you.x, you.y)
        gx, gy = d.centre(*goal)
        if here == goal and math.hypot(gx - you.x, gy - you.y) < 0.5:
            return True
        path = route(d, here, goal, ok)
        if path is None:
            return False
        tx, ty = d.centre(*(path[1] if len(path) > 1 else goal))
        want = math.degrees(math.atan2(tx - you.x, -(ty - you.y))) % 360
        diff = (want - you.angle + 540) % 360 - 180
        you.turn(max(-8.0, min(8.0, diff)))
        sc.machines.use(you, keys=sc.keys)
        if abs(diff) < 30:
            you.walk(0.12, 0)
        sc.update(1 / 30)
    return False


def test_building_a_dungeon():
    d = build_dungeon(EMBER_CELLAR)
    assert d.name == "The Ember Cellar" and d.level.check() == []
    assert len(d.cells) == len(d.level.sectors) and d.start == (3.0, 3.0, 90.0)       # facing the long way east
    assert set(d.doors) == {"door 1", "door 2", "door 3", "door 4", "locked door 1", "locked door 2"}
    assert d.doors["locked door 1"]["key"] == "gold" and d.doors["door 1"]["key"] is None
    assert d.lifts == ["lift 1"] and len(d.exits) == 1
    assert [t.data for t in d.keys] == [{"key": "gold"}]
    assert sorted({t.name for t in d.things}) == ["barrel", "beacon", "bones", "key", "statue", "torch", "tree"]
    # rooms under things: the key's cell is floor, the tree's a courtyard under the sky
    kx, ky = d.cell_of(d.keys[0].x, d.keys[0].y)
    assert d.level.sectors[d.cells[(kx, ky)]].floor == 0
    tree = next(t for t in d.things if t.name == "tree")
    assert d.level.sectors[d.cells[d.cell_of(tree.x, tree.y)]].sky
    # the details: light and ceiling
    dark = build_dungeon(EMBER_CELLAR.replace("; light: dim", "; light: dark\n; ceiling: high"))
    s = d.cells[(1, 1)]
    assert dark.level.sectors[s].light < d.level.sectors[s].light and dark.fog_end < d.fog_end
    assert dark.level.sectors[s].ceil == 4.5 and d.level.sectors[s].ceil == 3.0
    # drawn: nothing left black in the hall
    c = PixelCanvas.for_cells(60, 20, "quadrant", fill="#000000")
    view = d.view()
    view.draw(c, __import__("hearthglyph.engine.sector", fromlist=["Camera"]).Camera(3, 3, 1.6, 90), d.things)
    assert view.drawn > 1 and all(px is not None for row in c.px for px in row)
    with pytest.raises(CorruptSaveError):
        build_dungeon("#####\n#...#\n#####")


def test_checking_a_dungeon():
    assert check_dungeon(LevelFile.parse(EMBER_CELLAR)) == []
    assert any("no the start" in p for p in check_dungeon(LevelFile.parse("####\n#.E#\n####")))
    shut = check_dungeon(LevelFile.parse("#######\n#@.#.E#\n#######"))
    assert shut == ["warning: the way out can't be reached from the start"]
    keyless = check_dungeon(LevelFile.parse("#######\n#@.d.E#\n#######"))
    assert keyless == ["warning: a locked door needs the gold key, and there isn't one"]
    flat = check_dungeon(LevelFile.parse("#######\n#@.L.E#\n#######"))
    assert flat == ["warning: the lift at 3,1 has no higher floor beside it"]
    assert build_dungeon("#######\n#@.L.E#\n#######").lifts == []                       # just a floor


def test_wide_doors_and_lifts_move_together():
    d = build_dungeon("########\n#@..DD.#\n#..HHH.#\n#LLHH..#\n#LL.E..#\n########")
    m = d.machines()
    assert list(d.doors) == ["door 1"] and d.lifts == ["lift 1"]
    a, b = (d.cells[p] for p in d.doors["door 1"]["cells"])
    assert d.level.sectors[a].ceil == d.level.sectors[a].floor                         # shut
    m.start(a)
    assert m.doors[a].state == m.doors[b].state == "opening"
    lifts = d.level.tagged("lift 1")
    assert len(lifts) == 4
    from hearthglyph.engine.sector import Mover
    rider = Mover(d.level, *d.centre(1, 3))
    for _ in range(40):
        m.update(0.05, [rider])
    assert all(m.lifts[s].state in ("rising", "up") for s in lifts)
    assert rider.z == pytest.approx(d.level.sectors[rider.sector].floor)


def test_walking_out_of_the_ember_cellar(tmp_path):
    done = []
    sc = DungeonWalk(EMBER_CELLAR, on_finish=done.append, mode="quadrant")
    app = App(sc, headless=(90, 28))
    app.step(dt=0)
    d = sc.dungeon
    locked = {p for door in d.doors.values() if door["key"] for p in door["cells"]}
    # without the key, the locked door stays shut
    door = d.doors["locked door 1"]["cells"][0]
    assert walk_to(sc, (door[0], door[1] - 1), ok=lambda n: n not in locked)
    sc.you.angle = 180
    app.feed(Key("space"))
    app.step(dt=0)
    assert "needs the gold key" in sc.message and sc.machines.doors[d.cells[door]].state == "closed"
    key = d.cell_of(d.keys[0].x, d.keys[0].y)
    assert walk_to(sc, key, ok=lambda n: n not in locked) and sc.keys == {"gold"}
    assert not d.keys[0].visible
    out = next(c for c, s in d.cells.items() if s == d.exits[0])
    assert walk_to(sc, out) and sc.finished and len(done) == 1 and done[0] < 60
    app.dirty = True
    app.step(dt=0)
    assert "way out" in app.screen.front.lines()[26]
    app.feed(Key("enter"))                                       # again, from the start
    app.step(dt=0)
    assert not sc.finished and sc.keys == set() and sc.dungeon.keys[0].visible
    path = tmp_path / "cellar.txt"
    path.write_text(EMBER_CELLAR, encoding="utf-8")
    assert load_dungeon(path).name == "The Ember Cellar"


def test_the_dungeon_editor(tmp_path):
    ed = DungeonEditor(tmp_path / "new.txt", mode="quadrant")
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    assert ed.level().rows == blank_dungeon().rows and ed.problems == []
    assert "Inside" in app.screen.front.text()
    ed.start_from("The Ember Cellar")
    app.step(dt=0)
    d, view, why = ed.built()
    assert d is not None and why is None
    ed.grid.move_to(0, 0)                                        # rock: the view is from the start
    cam = ed.camera()
    assert (cam.x, cam.y, cam.angle) == (3.0, 3.0, 90.0)
    ed.grid.move_to(8, 4)
    app.feed(Key("v"))
    app.step(dt=0)
    cam = ed.camera()
    assert (cam.x, cam.y, cam.angle) == (17.0, 9.0, 180.0)
    assert "facing south" in app.screen.front.text()
    # painting changes the view; no start, no view (and a problem)
    before = ed.built()[0]
    ed.grid.brush = "~"
    ed.paint(2, 2)
    assert ed.built()[0] is not before and ed.built()[0].rows[2][2] == "~"
    ed.grid.paint_many(ed.level().find("@"), " ")
    assert ed.built()[0] is None and "no start" in ed.built()[2]
    assert any("the start" in p for p in ed.errors)
    ed.grid.history.undo()
    assert ed.built()[0] is not None
    # play it here, and come back
    ed.grid.move_to(16, 2)
    app.feed(Key("f6"))
    app.step(dt=0)
    walk = app.scene
    assert isinstance(walk, DungeonWalk) and walk.dungeon.cell_of(walk.you.x, walk.you.y) == (16, 2)
    app.feed(Key("escape"))
    app.step(dt=0)
    assert app.scene is ed
    ed.path = tmp_path / "new.txt"                               # (starting from an example forgets the file)
    ed.save()
    assert (tmp_path / "new.txt").read_text(encoding="utf-8").startswith("; name: The Ember Cellar")


def test_the_legend_can_be_replaced():
    legend = dict(DUNGEON_LEGEND)
    legend["+"] = {**DUNGEON_LEGEND["."], "floor": 1.0, "name": "stage"}
    d = build_dungeon("######\n#@++E#\n######", legend)
    assert d.level.sectors[d.cells[(2, 1)]].name == "stage" and d.level.sectors[d.cells[(2, 1)]].floor == 1.0
