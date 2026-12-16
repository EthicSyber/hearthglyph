"""GridEditor's painting tools: shapes, mirror painting, spray, replace-all and mouse tools."""
import random

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import Buffer, GridEditor, Key, Mouse, Surface
from hearthglyph.term.widgets.grid import MIRRORS, ellipse_cells, line_cells, shape_cells


def grid(w=9, h=7):
    g = GridEditor(w, h, ".")
    g.focused = True
    g.draw(Surface(Buffer(w, h)))
    return g


def keys(g, *names):
    for k in names:
        g.handle(Key(k))


def picture(g):
    return ["".join(r) for r in g.cells]


# ------------------------------------------------------------------ the shapes themselves
def test_lines_join_their_ends_without_gaps():
    assert line_cells(0, 0, 4, 0) == [(0, 0), (1, 0), (2, 0), (3, 0), (4, 0)]
    assert line_cells(0, 0, 3, 3) == [(0, 0), (1, 1), (2, 2), (3, 3)]
    steep = line_cells(1, 0, 2, 5)
    assert steep[0] == (1, 0) and steep[-1] == (2, 5) and len(steep) == 6
    assert all(abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1 for a, b in zip(steep, steep[1:]))
    assert line_cells(3, 3, 3, 3) == [(3, 3)]


@pytest.mark.parametrize("w,h", [(1, 1), (5, 5), (7, 4), (8, 6), (2, 9)])
def test_ellipses_are_symmetric_and_rings_are_their_rims(w, h):
    filled = set(ellipse_cells(0, 0, w - 1, h - 1))
    ring = set(ellipse_cells(w - 1, h - 1, 0, 0, filled=False))       # corners in either order
    assert filled == {(w - 1 - x, y) for x, y in filled} == {(x, h - 1 - y) for x, y in filled}
    assert ring <= filled and ring
    assert all(0 <= x < w and 0 <= y < h for x, y in filled)
    if w >= 5 and h >= 5:
        assert ring != filled and (w // 2, h // 2) in filled - ring     # hollow in the middle


def test_unknown_shapes_are_refused():
    with pytest.raises(HearthValueError):
        shape_cells("star", 0, 0, 1, 1)
    with pytest.raises(HearthValueError):
        grid().start_shape("star")


# ------------------------------------------------------------------ with the keyboard
def test_shapes_start_at_the_cursor_and_finish_where_you_press_space():
    g = grid()
    g.brush = "#"
    keys(g, "l", "right", "right", "right", "down", "down", "space")       # a line
    assert g.get(0, 0) == "#" and g.get(3, 2) == "#" and g.anchor is None
    g.history.undo()
    keys(g, "R", "down", "space")                                          # a hollow rectangle from 3,2
    assert picture(g)[2][3] == "#" and g.get(3, 3) == "#"
    g.history.undo()
    g.move_to(1, 1)
    keys(g, "C", *["right"] * 6, *["down"] * 4, "space")                    # a hollow ellipse 7×5
    p = picture(g)
    assert p[3][1] == "#" and p[3][4] == "." and p[3][7] == "#"
    g.history.undo()
    g.move_to(1, 1)
    keys(g, "c", *["right"] * 6, *["down"] * 4, "enter")                    # filled
    assert picture(g)[3][4] == "#"


def test_a_shape_in_progress_shows_where_it_will_go_and_can_be_cancelled():
    g = grid()
    keys(g, "l", "right", "right")
    assert g.pending() == {(0, 0), (1, 0), (2, 0)}
    s = Surface(Buffer(9, 7))
    g.draw(s)
    assert s.buffer.get(1, 0)[1].attrs                                     # drawn reversed
    keys(g, "l")                                                           # the same key cancels
    assert g.anchor is None and g.pending() == set()
    keys(g, "c", "escape")
    assert g.anchor is None
    keys(g, "r", "l")                                                      # another shape key switches
    assert g.anchor is not None and g.shape == "line"


# ------------------------------------------------------------------ mirror painting
def test_mirror_painting_copies_everything_to_the_other_side():
    g = grid(6, 4)
    g.brush = "#"
    assert [g.next_mirror() for _ in MIRRORS] == ["x", "y", "xy", None]
    keys(g, "m")
    assert g.mirror == "x"
    keys(g, "space")
    assert picture(g)[0] == "#....#"
    g.history.undo()                                                       # both in one step
    assert picture(g)[0] == "......"
    g.mirror = "xy"
    keys(g, "space")
    assert picture(g) == ["#....#", "......", "......", "#....#"]
    g.mirror = "x"
    g.move_to(1, 1)
    keys(g, "l", "down", "down", "space")
    assert [r[1] + r[4] for r in picture(g)[1:]] == ["##", "##", "##"]


def test_mirrored_fill_fills_both_halves():
    g = grid(7, 3)
    g.load([list("..#.#.."), list("..#.#.."), list("..#.#..")])
    g.mirror = "x"
    g.brush = "~"
    g.move_to(0, 0)
    keys(g, "f")
    assert picture(g)[0] == "~~#.#~~"
    g.history.undo()
    assert picture(g)[0] == "..#.#.."


# ------------------------------------------------------------------ spray and replace
def test_spray_scatters_round_the_cursor_and_is_one_undo():
    g = grid(11, 11)
    g.rng = random.Random(4)
    g.brush = "*"
    g.move_to(5, 5)
    keys(g, "s")
    painted = {(x, y) for y, r in enumerate(g.cells) for x, v in enumerate(r) if v == "*"}
    assert painted and all((x - 5) ** 2 + (y - 5) ** 2 <= 6 for x, y in painted)
    assert len(painted) < 21                                               # a scatter, not a blob
    g.history.undo()
    assert not any("*" in r for r in g.cells)
    a, b = grid(11, 11), grid(11, 11)
    a.rng, b.rng = random.Random(9), random.Random(9)
    assert a.spray_cells(5, 5) == b.spray_cells(5, 5)                     # seeded: repeatable


def test_replace_all():
    g = grid(4, 2)
    g.load([list("ab.a"), list("..aa")])
    g.brush = "z"
    keys(g, "a")                                                           # the cursor is on an "a"
    assert picture(g) == ["zb.z", "..zz"]
    g.history.undo()
    assert picture(g) == ["ab.a", "..aa"]
    assert g.replace("q", "z") == 0


# ------------------------------------------------------------------ with the mouse
def test_mouse_tools():
    g = grid()
    g.brush = "#"
    g.tool = "line"
    g.handle(Mouse(0, 0, "left", "press"))
    g.handle(Mouse(2, 2, "left", "drag"))
    assert g.pending() and g.get(1, 1) == "."                              # previewed, not painted yet
    g.handle(Mouse(4, 4, "left", "drag"))
    g.handle(Mouse(4, 4, "left", "release"))
    assert [g.get(i, i) for i in range(5)] == ["#"] * 5 and g.anchor is None
    g.tool = "fill"
    g.brush = "~"
    g.handle(Mouse(8, 0, "left", "press"))
    assert g.get(8, 0) == "~" and g.get(0, 0) == "#"
    g.history.undo()
    g.tool = "spray"
    g.rng = random.Random(1)
    g.handle(Mouse(4, 3, "left", "press"))
    for _ in range(3):
        g.handle(Mouse(4, 3, "left", "drag"))
    g.handle(Mouse(4, 3, "left", "release"))
    assert any("~" in r for r in g.cells)
    g.history.undo()                                                       # the whole spray stroke
    assert not any("~" in r for r in g.cells)


def test_mirrored_mouse_strokes():
    g = grid(6, 3)
    g.brush = "#"
    g.mirror = "x"
    g.handle(Mouse(0, 1, "left", "press"))
    g.handle(Mouse(1, 1, "left", "drag"))
    g.handle(Mouse(1, 1, "left", "release"))
    assert picture(g)[1] == "##..##"
    g.history.undo()
    assert picture(g)[1] == "......"


# ------------------------------------------------------------------ in the editors
def test_the_sprite_editor_paints_symmetric_sprites():
    from hearthglyph.realm.spriteedit import SpriteEditor, blank_sprite
    from hearthglyph.term import App
    ed = SpriteEditor(data=blank_sprite(6, 4))
    app = App(ed, headless=(100, 30))
    app.step()
    ed.grid.brush = "k"
    app.feed("m", "c", *["right"] * 2, *["down"] * 3, "space")              # mirror on, an ellipse
    app.step()
    rows = ed.data()["frames"][0]
    assert all(r == r[::-1] for r in rows) and "k" in "".join(rows)        # symmetric
    assert "mirror ↔" in app.snapshot()
    ed.grid.history.undo()
    assert ed.data()["frames"][0] == ["......"] * 4
    names = [c.label for c in ed.commands()]
    assert "Draw a line from here" in names and "Mouse draws: spray" in names


def test_the_map_editor_paints_with_the_tools_but_not_among_things():
    from hearthglyph.realm.editor import MapEditor
    from hearthglyph.term import App
    ed = MapEditor()
    app = App(ed, headless=(100, 30))
    app.step()
    before = ed.grid.rows()
    app.feed("tab", "l", "right", "right", "space", "R", "C", "a")         # among things: nothing paints
    app.step()
    assert ed.mode == "things"
    assert ed.grid.rows() == before and ed.grid.anchor is None and ed.grid.mirror is None
    app.feed("tab", "b")
    app.step()
    app.feed(*"wall", "enter", "l", "right", "right", "right", "space")    # a line of wall
    app.step()
    assert [ed.grid.get(x, ed.grid.y) for x in range(ed.grid.x - 3, ed.grid.x + 1)] == ["wall"] * 4
    assert "line" in [c.label.split()[2] for c in ed.commands() if c.label.startswith("Draw a")]
