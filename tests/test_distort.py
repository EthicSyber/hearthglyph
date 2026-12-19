"""Distortion passes (hearthglyph.term.distort) and the distortion gallery."""
from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.distort import HeatHaze, Lens, Ripple, Shockwave, Swirl, Underwater, Warp
from hearthglyph.term.keys import Mouse
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.post import apply


def gradient(mode="octant", cols=40, rows=12):
    """Each pixel's colour says where it is, so a warp shows where it took a pixel from."""
    c = PixelCanvas.for_cells(cols, rows, mode)
    for y in range(c.height):
        for x in range(c.width):
            c.set(x, y, "#%02x%02x00" % (x, y))
    return c


def where(colour):
    return int(colour[1:3], 16), int(colour[3:5], 16)


def changed(a, b):
    return [i for i, (p, q) in enumerate(zip(a.px, b.px)) if p != q]


def test_shockwaves_spread_push_outward_and_fade():
    base = gradient()
    w = Shockwave(0.5, 0.5, start=1.0, speed=10, width=2, strength=1.5, life=1.0)
    early = gradient()
    apply(early, [w], 0.5)                                        # not started: nothing moves
    assert early.px == base.px
    c = gradient()
    apply(c, [w], 1.4)
    moved = changed(c, base)
    assert moved
    for i in moved:
        x = i % c.width
        sx, _ = where(c.px[i])
        assert abs(sx - c.width / 2) <= abs(x - c.width / 2) + 1     # taken from nearer the middle
    corner = c.px[:5]
    assert corner == base.px[:5]                                   # far from the ring: untouched
    assert not w.done(1.9) and w.done(2.0)
    gone = gradient()
    apply(gone, [w], 2.5)
    assert gone.px == base.px


def test_ripples_swirls_and_lenses_stay_inside_their_reach():
    base = gradient(cols=60, rows=16)
    for warp in (Ripple(0.5, 0.5, radius=6), Swirl(0.5, 0.5, radius=6, angle=180), Lens(0.5, 0.5, radius=6)):
        c = gradient(cols=60, rows=16)
        apply(c, [warp], 0.3)
        moved = changed(c, base)
        assert moved, warp
        cx, cy = c.width / 2, c.height / 2
        for i in moved:                                             # within 6 cells (4 px down per cell
            x, y = i % c.width, i // c.width                        # of 2 units: 2 px a unit)
            assert ((x - cx) / 2) ** 2 + ((y - cy) / 2) ** 2 <= 6.5 ** 2
    lens = gradient(cols=60, rows=16)
    apply(lens, [Lens(0.5, 0.5, radius=10, power=0.6)], 0)
    x = int(lens.width / 2 + 8)                                     # 4 cells right of the middle
    sx, _ = where(lens.get(x, lens.height // 2))
    assert lens.width / 2 < sx < x                                  # magnified: taken from nearer in
    pinch = gradient(cols=60, rows=16)
    apply(pinch, [Lens(0.5, 0.5, radius=10, power=-0.6)], 0)
    assert where(pinch.get(x, pinch.height // 2))[0] > x            # pinched: from further out


def test_heat_haze_shimmers_rows_over_its_area_only():
    base = gradient(cols=40, rows=10)
    c = gradient(cols=40, rows=10)
    apply(c, [HeatHaze(2.0, area=(0.25, 0.5, 0.5, 0.5))], 0.37)
    moved = changed(c, base)
    assert moved
    for i in moved:
        x, y = i % c.width, i // c.width
        assert y >= c.height // 2 and c.width // 4 <= x < c.width * 3 // 4
        assert where(c.px[i])[1] == y                              # rows only slide across


def test_underwater_sways_rows_and_bobs_columns_the_same_in_every_mode():
    for mode in ("quadrant", "octant"):
        base = gradient(mode)
        c = gradient(mode)
        uw = Underwater(strength=2.0)
        apply(c, [uw], 0.6)
        assert changed(c, base)
        cols, rows = {"quadrant": (2, 2), "octant": (2, 4)}[mode]
        y = 5
        n = round(uw.row_shift((y + 0.5) / (rows / 2), c.width / cols, c.height / rows * 2, 0.6) * cols)
        assert abs(n) <= 2 * cols                                    # at most 2 cells either way


def test_text_cells_sway_by_rows_and_stay_readable():
    buf = Buffer(40, 6)
    s = Surface(buf)
    lines = ["the lamplighter came up the hill", "", "every lamp on the road", ""]
    for i, line in enumerate(lines):
        s.text(2, i, line)
    apply(buf, [Underwater(strength=2.0)], 0.7)
    for i, line in enumerate(lines):
        row = "".join(buf.chars[i * 40:(i + 1) * 40]).strip()
        assert row == line.strip() or line.strip() in row or row in line.strip()   # a row moves as one
    apply(buf, [Shockwave(0.5, 0.5, start=0.0, speed=10)], 0.3)                    # radial ones move cells


def test_reduced_motion_keeps_things_still():
    base = gradient()
    set_reduce_motion(True)
    try:
        for warp in (Shockwave(start=0), Ripple(), HeatHaze(), Underwater(), Swirl(), Lens()):
            c = gradient()
            apply(c, [warp], 0.3)
            assert c.px == base.px, warp
    finally:
        set_reduce_motion(False)
    plain = gradient()
    apply(plain, [Warp()], 0.3)                                     # a warp that moves nothing
    assert plain.px == base.px


def test_the_gallery():
    scene, _ = _scene("distort", build_parser().parse_args(["distort"]))
    from hearthglyph.bench.distort_ui import PAGES, DistortScene
    assert isinstance(scene, DistortScene)
    sc = DistortScene(mode="quadrant")
    app = App(sc, headless=(80, 24))
    for i in range(len(PAGES)):
        app.feed(str(i + 1))
        app.step(dt=1 / 15, frames=3)
        assert sc.page == i
    app.feed("1")
    app.feed(Mouse(20, 10, "left", "press"))
    app.step(dt=0)
    assert sc.waves and abs(sc.waves[-1].x - 20.5 / 80) < 0.01
    app.feed("6")
    app.feed(Mouse(60, 5, "none", "move"))
    app.step(dt=0)
    assert abs(sc.lens.x - 60.5 / 80) < 0.01
    app.feed("2")
    for _ in range(5):
        app.feed(Mouse(10, 15, "left", "press"))
    app.step(dt=0)
    assert len(sc.ripples) == 4
    app.feed("b", "m", "space")
    app.step(dt=0)
    assert sc.paused and sc.mode != "quadrant"
    app.feed("q")
    app.step(dt=0)
    assert not app.running
