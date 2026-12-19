"""Isometric tile maps (hearthglyph.term.iso) and the isometric gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.iso import (IsoMap, IsoPawn, IsoSprite, IsoTile, IsoTree, IsoView, rippling)
from hearthglyph.term.keys import Mouse
from hearthglyph.term.motion import set_reduce_motion

GREEN, BROWN, GREY, RED = "#00aa00", "#553311", "#888888", "#aa2211"
LEGEND = {".": IsoTile(GREEN, BROWN), "#": IsoTile(GREY, height=3, walkable=False),
          "^": IsoTile(GREY, height=2, roof=RED), "~": IsoTile(rippling(("#000044", "#0000aa", "#0000ff")))}


def flat(w=6, h=5):
    return IsoMap(["." * w] * h, LEGEND)


def test_every_tile_projects_and_picks_back_in_every_mode_and_turn():
    m = flat()
    for mode in ("half", "quadrant", "sextant", "octant"):
        for turn in range(4):
            m.view.turn = turn
            c = PixelCanvas.for_cells(80, 30, mode)
            for y in range(5):
                for x in range(6):
                    assert m.pick(c, *m.project(c, x + 0.5, y + 0.5)) == (x, y), (mode, turn, x, y)
                    col, row = m.cell_of(c, x + 0.5, y + 0.5)
                    assert m.pick_cell(c, col + 3, row + 2, 3, 2) == (x, y)          # drawn at (3, 2)
    assert m.pick(c, 0, 0) is None                                                  # off the map


def test_turning():
    m = flat(6, 4)
    for turn in range(4):
        m.view.turn = turn
        assert m.turned_size == ((4, 6) if turn % 2 else (6, 4))
        for x, y in ((0.0, 0.0), (1.25, 3.5), (6.0, 4.0)):
            assert m.unturn(*m.turn(x, y)) == pytest.approx((x, y))
    m.view.turn = 0
    c = PixelCanvas.for_cells(60, 20, "octant")
    left_corner = m.project(c, 0, 4)
    m.view.turn = 1
    assert m.project(c, 0, 4) != left_corner                                        # the map turned


def test_heights_walls_and_the_tile_in_front_wins():
    m = IsoMap(["....", "....", ".#..", "...."], LEGEND, heights=["0000", "0a00", "0000", "000z"])
    assert m.level(1, 1) == 10 and m.level(3, 3) == 35 and m.level(2.5, 0.5) == 0 and m.level(1.9, 2.2) == 3
    assert m.level(-1, 0) == 0
    m.raise_(0, 0, 2)
    assert m.level(0, 0) == 2
    c = PixelCanvas.for_cells(60, 30, "octant")
    walled = IsoMap(["....", "....", ".#..", "...."], LEGEND)
    assert walled.pick(c, *walled.project(c, 0.5, 1.5, 0)) == (1, 2)   # the wall stands over the tile behind it
    assert walled.pick(c, *walled.project(c, 0.5, 3.5, 0)) == (0, 3)
    with pytest.raises(HearthValueError):
        IsoMap(["..x"], LEGEND)
    with pytest.raises(HearthValueError):
        IsoMap([".."], LEGEND, heights=["0!"])
    with pytest.raises(HearthValueError):
        IsoMap([], LEGEND)
    holes = IsoMap([". ."], LEGEND)
    assert holes.tile(1, 0) is None and not holes.walkable(1, 0)
    holes.set(1, 0, "#")
    assert holes.tile(1, 0).height == 3


def count(canvas, colour):
    return sum(1 for v in canvas.px if v == colour)


def test_drawing_back_to_front():
    pink = "#ff00ff"
    alone, behind, front = (PixelCanvas.for_cells(60, 24, "octant") for _ in range(3))
    open_ground = IsoMap(["......"] * 4, LEGEND)
    walled = IsoMap(["......", "......", "..#...", "......"], LEGEND)
    open_ground.draw(alone, [IsoPawn(2.5, 1.5, pink)])
    walled.draw(behind, [IsoPawn(2.5, 1.5, pink)])                 # the wall at (2, 2) stands in front
    walled.draw(front, [IsoPawn(2.5, 3.5, pink)])
    assert 0 < count(behind, pink) < count(alone, pink) == count(front, pink)
    assert count(alone, GREY) == 0 and count(behind, GREY) > 0


def test_sides_roofs_marks_grid_and_holes():
    c = PixelCanvas.for_cells(60, 24, "octant")
    m = IsoMap([".^", ". "], LEGEND, view=IsoView(grid="#123456", base=0))
    m.draw(c, marks={(0, 0): "#ffffff"})
    assert count(c, RED) > 0 and count(c, "#123456") > 0                         # roof and grid
    assert GREEN in c.px and count(c, GREEN) < count(c, "#ffffff") + 999          # ground drawn
    marked = m.project(c, 0.5, 0.5)
    assert c.get(int(marked[0]), int(marked[1])) not in (GREEN, None)            # tinted
    under = m.project(c, 1.5, 1.5, 0)
    assert c.get(int(under[0]), int(under[1]) + 2) is None                       # a hole shows nothing
    flat_c = PixelCanvas.for_cells(60, 24, "octant")
    IsoMap([".."], LEGEND, view=IsoView(base=0)).draw(flat_c)
    sides = {v for v in flat_c.px if v not in (None, GREEN)}
    assert sides == set()                                                        # flat ground, no slab: no sides


def test_animated_tops_and_reduced_motion():
    m = IsoMap(["~~~~"] * 3, LEGEND)
    frames = []
    for t in (0.0, 0.7):
        c = PixelCanvas.for_cells(40, 12, "quadrant")
        m.draw(c, t=t)
        frames.append(c.px)
    assert frames[0] != frames[1]
    set_reduce_motion(True)
    try:
        a, b = PixelCanvas.for_cells(40, 12, "quadrant"), PixelCanvas.for_cells(40, 12, "quadrant")
        m.draw(a, t=0.0)
        m.draw(b, t=0.7)
        assert a.px == b.px
    finally:
        set_reduce_motion(False)
    with pytest.raises(HearthValueError):
        rippling(())


def test_walking_reach_and_paths():
    m = IsoMap(["....", ".#..", "....", "...."], LEGEND, heights=["0000", "0000", "0020", "0000"])
    assert (1, 1) not in m.neighbours(0, 1) and (2, 2) not in m.neighbours(2, 1)       # wall; too steep
    assert (2, 2) in m.neighbours(2, 1, climb=2)
    r = m.reach(0, 0, 2)
    assert r[(0, 0)] == 0 and r[(2, 0)] == 2 and (1, 1) not in r and (2, 1) not in r
    assert m.reach(0, 0, 2, blocked=[(1, 0)]).get((2, 0)) is None
    path = m.path((0, 0), (3, 3))
    assert path[0] == (0, 0) and path[-1] == (3, 3) and len(path) == 7 and (2, 2) not in path
    assert m.path((0, 0), (1, 1)) is None and m.path((0, 0), (3, 0), blocked=[(3, 0)]) is None


def test_things_and_the_camera():
    m = flat(8, 8)
    c = PixelCanvas.for_cells(60, 24, "octant")
    sprite = IsoSprite(4.5, 4.5, ["ab", "ab"], {"a": "#fe0000", "b": "#00fe00"}, shadow=False)
    m.draw(c, [sprite, IsoTree(2.5, 2.5)])
    sx, sy = m.project(c, 4.5, 4.5)
    assert c.get(round(sx) - 1, round(sy) - 1) == "#fe0000" and c.get(round(sx), round(sy) - 2) == "#00fe00"
    assert "#3f7a34" in c.px                                                      # the tree's crown
    lifted = IsoSprite(4.5, 4.5, ["a"], {"a": "#fe0000"}, shadow=False, z=2)
    assert m.project(c, 4.5, 4.5, 2)[1] < sy
    c2 = PixelCanvas.for_cells(60, 24, "octant")
    m.draw(c2, [lifted])
    assert "#fe0000" in c2.px
    before = m.project(c, 4, 4)
    m.scroll(1, 0)                                                                # the camera goes right
    after = m.project(c, 4, 4)
    assert after[0] < before[0] and after[1] == pytest.approx(before[1])
    m.scroll(0, 1)
    assert m.project(c, 4, 4)[1] < after[1]
    m.look_at(2, 2)
    assert m.project(c, 2, 2) == pytest.approx((c.width / 2, c.height / 2))
    m.view.tile = 4
    small = m.project(c, 3, 2)
    m.view.tile = 8
    assert abs(m.project(c, 3, 2)[0] - c.width / 2) == pytest.approx(2 * abs(small[0] - c.width / 2))


def test_the_gallery():
    scene, _ = _scene("iso", build_parser().parse_args(["iso"]))
    from hearthglyph.bench.iso_ui import IsoScene, island
    assert isinstance(scene, IsoScene)
    m = island()
    assert any("^" in r for r in m.rows) and any("d" in r for r in m.rows) and any("~" in r for r in m.rows)
    sc = IsoScene(mode="octant")
    app = App(sc, headless=(100, 32))
    app.step(dt=1 / 15, frames=2)
    knight = sc.chosen
    assert knight is sc.blue[0] and knight.ring
    reach = sc.reach()
    goal = max(reach, key=lambda p: reach[p])
    col, row = sc.map.cell_of(sc.canvas, goal[0] + 0.5, goal[1] + 0.5)
    app.feed(Mouse(col, row + 1, "none", "move"))
    app.step(dt=0)
    if sc.hover != goal:                                         # something taller stands in front:
        sc.walk(knight, goal)                                    # walk there directly
    else:
        app.feed(Mouse(col, row + 1, "left", "press"))
        app.step(dt=0)
    assert id(knight) in sc.walks
    app.step(dt=1 / 15, frames=60)
    assert (int(knight.x), int(knight.y)) == goal and id(knight) not in sc.walks
    app.feed("tab")
    app.step(dt=0)
    assert sc.chosen is sc.blue[1] and not knight.ring
    for k in ("r", "+", "g", "m", "f", "right", "space"):
        app.feed(k)
    app.step(dt=0)
    assert sc.map.view.turn == 1 and sc.map.view.tile == 10 and sc.map.view.grid and sc.mode != "octant"
    app.feed(Mouse(10, 10, "none", "scroll_down"))
    app.step(dt=0)
    assert sc.map.view.tile == 8
    app.step(dt=1 / 15, frames=2)
    app.feed("q")
    app.step(dt=0)
    assert not app.running
