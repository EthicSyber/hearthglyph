"""Turning, scaling and colour cycling (hearthglyph.term.sprites), with the sprite gallery,
and the pixel canvas pieces they brought: fill-only polygons and near-identical colours."""
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.pixels import two_colours
from hearthglyph.term.sprites import PaletteCycle, cycle_colours, scale2x, transform

PAL = {"a": "#ff0000", "b": "#00ff00", "c": "#0000ff", "d": "#ffff00", "e": "#ff00ff"}


def random_sprites(n=150, seed=2):
    rnd = random.Random(seed)
    for _ in range(n):
        w, h = rnd.randint(1, 7), rnd.randint(1, 7)
        yield ["".join(rnd.choice("abc") for _ in range(w)) for _ in range(h)]


def test_quarter_turns_are_exact():
    for s in random_sprites():
        h, w = len(s), len(s[0])
        assert transform(s)[0] == s and transform(s, 360)[0] == s
        assert transform(s, 90)[0] == ["".join(s[h - 1 - j][i] for j in range(h)) for i in range(w)]
        assert transform(s, 180)[0] == [r[::-1] for r in s[::-1]]
        assert transform(s, -90)[0] == transform(s, 270)[0]
        assert transform(s, flip=True)[0] == [r[::-1] for r in s]


def test_scaling_aspect_and_the_pivot():
    s = ["ab", "cd"]
    assert transform(s, scale=2)[0] == ["aabb", "aabb", "ccdd", "ccdd"]
    assert transform(s, scale=(3, 1))[0] == ["aaabbb", "cccddd"]
    assert len(transform(["a" * 10] * 10, scale=0.5)[0]) == 5
    wide = ["abcd", "efgh"]                                        # on pixels twice as tall: a square
    turned, _ = transform(wide, 90, aspect=2)
    assert len(turned) == 2 and len(turned[0]) == 4
    assert transform(["a.", ".."], 0)[0] == ["a"]                  # empty edges trimmed
    rows, (px, py) = transform(["abc", "def", "ghi"], 90)
    assert rows[int(py)][int(px)] == "e"                           # the middle stays the middle
    _, where = transform(["abc", "def", "ghi"], 90, pivot=(0.5, 0.5))
    assert rows[int(where[1])][int(where[0])] == "a"               # turned about a's middle
    for bad in (0, -1, (1, 0)):
        with pytest.raises(HearthValueError):
            transform(s, scale=bad)
    assert transform([], 30) == ([], (0.0, 0.0))
    got, _ = transform(s, 30)
    got.append("xx")
    assert transform(s, 30)[0] != got                              # the cache hands out copies


def test_smooth_turns_make_no_new_colours():
    assert scale2x([".a.", "aaa", ".a."]) == ["..aa..", ".aaaa.", "aaaaaa", "aaaaaa", ".aaaa.", "..aa.."]
    assert scale2x(["ab"]) == ["aabb", "aabb"]
    ship = ["..a..", ".aba.", "aabaa", "a.c.a"]
    for angle in (15, 30, 45, 100):
        plain, _ = transform(ship, angle)
        smooth, _ = transform(ship, angle, smooth=True)
        assert set("".join(smooth)) <= set("abc.") and smooth != plain
        assert abs(len(smooth) - len(plain)) <= 2


def test_blitting_turned_and_square():
    c = PixelCanvas(20, 20)
    c.blit_transformed(10, 10, ["ab", "cd"], PAL, angle=90)
    assert c.get(9, 9) == PAL["c"] and c.get(10, 9) == PAL["a"] and c.get(9, 10) == PAL["d"]
    q = PixelCanvas(20, 20, mode="quadrant")                       # pixels twice as tall as wide
    q.blit_transformed(10, 10, ["aaaa"] * 4, PAL, square=True)
    painted = [(x, y) for y in range(20) for x in range(20) if q.get(x, y)]
    assert len({x for x, _ in painted}) == 4 and len({y for _, y in painted}) == 2
    q2 = PixelCanvas(20, 20, mode="quadrant")
    q2.blit_transformed(10, 10, ["aaaa"] * 4, PAL)                 # the canvas's own pixels
    assert len({y for y in range(20) for x in range(20) if q2.get(x, y)}) == 4


def test_palette_cycles():
    pal = {"1": "#000001", "2": "#000002", "3": "#000003", "x": "#ffffff"}
    cyc = PaletteCycle(("123", 2))
    assert cyc.palette(pal, 0.2) == pal
    assert cyc.palette(pal, 0.5) == {"1": "#000003", "2": "#000001", "3": "#000002", "x": "#ffffff"}
    assert cyc.palette(pal, 1.5) == pal and cyc.steps(0.5) == [1]
    back = PaletteCycle(("123", -2))
    assert back.palette(pal, 0.5) == {"1": "#000002", "2": "#000003", "3": "#000001", "x": "#ffffff"}
    set_reduce_motion(True)
    try:
        assert cyc.palette(pal, 0.5) == pal and cycle_colours(["#1", "#2"], 1.0, 4) == {}
    finally:
        set_reduce_motion(False)
    for bad in (("1", 2), ("11", 2), "12", ("12", 2, 3)):
        with pytest.raises(HearthValueError):
            PaletteCycle(bad)
    with pytest.raises(HearthValueError):
        PaletteCycle(("1q", 2)).palette(pal, 0.5)
    c = PixelCanvas(3, 1)
    c.px[:] = ["#000001", "#000002", "#ffffff"]
    swap = cycle_colours(["#000001", "#000002"], 0.3, 4)
    assert swap == {"#000001": "#000002", "#000002": "#000001"}
    assert c.recolor(swap) == 2 and c.px == ["#000002", "#000001", "#ffffff"]
    assert c.recolor({}) == 0 and cycle_colours(["#000001"], 1, 1) == {}


def test_fill_only_polygons_tile_exactly():
    c = PixelCanvas(30, 30)
    c.polygon([(2, 2), (25, 2), (25, 20)], "#ff0000", outline=False)
    c.polygon([(2, 2), (25, 20), (2, 20)], "#0000ff", outline=False)
    inside = [c.get(x, y) for y in range(2, 20) for x in range(2, 25)]
    assert None not in inside                                       # no gaps
    assert c.get(25, 10) is None and c.get(10, 20) is None          # nothing past the edges
    outlined = PixelCanvas(30, 30)
    outlined.polygon([(2, 2), (25, 2), (25, 20)], "#ff0000")
    assert outlined.get(25, 10) == "#ff0000"


def test_near_identical_colours_share_a_cell():
    a, b = "#2e66a6", "#316cac"                                     # two of the water's shades
    mask, fg, bg = two_colours([a, b, b, a])
    assert mask == 0b1111 and fg not in (a, b) and bg is None
    assert two_colours([a, b, b, a], bg="#000000")[2] is not None
    assert two_colours(["#ff0000", "#0000ff", "#0000ff", "#ff0000"]) == (0b1001, "#ff0000", "#0000ff")


def test_the_gallery():
    scene, _ = _scene("sprites", build_parser().parse_args(["sprites"]))
    from hearthglyph.bench.sprites_ui import PAGES, SHIP, SpritesScene, falls_scene, rock
    assert isinstance(scene, SpritesScene)
    assert all(len(r) == len(SHIP[0]) for r in SHIP)
    r = rock(12, 3)
    assert len(r) == 12 and set("".join(r)) <= set("abcd.") and r[6][6] != "."
    scene_rows = falls_scene(40, 20)
    assert len(scene_rows) == 20 and all(len(x) == 40 for x in scene_rows) and "1" in "".join(scene_rows)
    sc = SpritesScene(mode="quadrant")
    app = App(sc, headless=(80, 24))
    shots = []
    for i in range(len(PAGES)):
        app.feed(str(i + 1))
        app.step(dt=1 / 15, frames=4)
        shots.append(app.snapshot())
        assert sc.page == i
    app.step(dt=1 / 15, frames=4)
    assert app.snapshot() != shots[-1]                                # the waterfall runs
    for k in ("s", "up", "m", "space"):
        app.feed(k)
    app.step(dt=0)
    assert not sc.smooth and sc.speed > 1 and sc.mode != "quadrant" and sc.paused
    frozen = app.step(dt=1 / 15, frames=3)
    assert app.step(dt=1 / 15, frames=3) == frozen
    app.feed("q")
    app.step(dt=0)
    assert not app.running
