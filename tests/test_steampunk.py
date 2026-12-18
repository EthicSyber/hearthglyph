"""Steampunk (hearthglyph.term.steampunk), the brass theme and the steampunk gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas, Rect
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.post import apply
from hearthglyph.term.steampunk import (BRASS, Airship, Gaslight, Gauge, Gear, Pendulum, Sepia, SplitFlap, Ticker,
                                        blueprint, draw_nixie, mesh, mesh_on, morse, ornate_frame, parchment,
                                        riveted_panel, steam)
from hearthglyph.term.theme import THEMES


def canvas(cols=30, rows=10, mode="octant"):
    c = PixelCanvas.for_cells(cols, rows, mode)
    c.fill("#000000")
    return c


def test_a_gear_turns():
    g = Gear(12, 10, 15, 20, speed=0.5)
    a, b = canvas(), canvas()
    g.draw(a, 0.0)
    g.draw(b, 0.2)
    lit = sum(1 for v in a.px if v != "#000000")
    assert 150 < lit < 400 and a.px != b.px
    assert a.get(15, 20) != "#000000" and a.get(0, 0) == "#000000"          # the hub is drawn, the corner isn't
    assert g.angle(2.0) == pytest.approx(1.0)
    for bad in (dict(teeth=2), dict(radius=1)):
        with pytest.raises(HearthValueError):
            Gear(**bad)
    with pytest.raises(HearthValueError):
        Gear(metal="tin")


def test_meshed_gears_interlock_and_counter_turn():
    big = Gear(18, 20, 30, 30, speed=0.2)
    small = mesh(big, Gear(9), angle=0)
    assert small.speed == pytest.approx(-0.4)                       # half the teeth: twice as fast, the other way
    assert small.pitch == pytest.approx(big.pitch / 2)              # teeth the same size
    assert small.x - big.x == pytest.approx(big.pitch + small.pitch) and small.y == big.y
    c = canvas(40, 16)
    third = mesh_on(c, small, Gear(12), angle=90)
    assert third.y > small.y and third.speed == pytest.approx(0.3)
    for t in (0.0, 0.37, 1.9):                                     # where they meet, teeth go into gaps
        a, b = canvas(40, 16), canvas(40, 16)
        big.draw(a, t)
        small.draw(b, t)
        both = sum(1 for p, q in zip(a.px, b.px) if p != "#000000" and q != "#000000")
        assert both <= 6, t


def test_gauges_and_pendulums():
    g = Gauge(0, red=80)
    g.value = 90
    for _ in range(60):
        g.update(1 / 30)
    assert g.shown == pytest.approx(90, abs=3) and g.redlined
    c = canvas()
    g.draw(c, 30, 20, 12)
    assert "#c02a1a" in c.px and "#ffd8c0" in c.px                  # the red zone, and a face gone pink
    calm = Gauge(10)
    c2 = canvas()
    calm.draw(c2, 30, 20, 12)
    assert "#f0e6c8" in c2.px
    with pytest.raises(HearthValueError):
        Gauge(low=5, high=5)
    p = Pendulum(30, 2, length=12, period=2, swing=30)
    assert p.angle(0) == 0 and p.angle(0.5) == pytest.approx(30)
    c3 = canvas()
    p.draw(c3, 0.5)
    assert sum(1 for v in c3.px if v != "#000000") > 10
    e = steam((5, 5))
    assert e.rate == 14 and e.name == "smoke"


def test_panels_frames_nixies_and_boards():
    buf = Buffer(30, 8)
    inner = riveted_panel(Surface(buf), Rect(0, 0, 30, 6), title="BOILER")
    assert inner == Rect(2, 1, 26, 4) and "BOILER" in buf.lines()[0] and "●" in buf.lines()[0]
    assert buf.get(5, 2)[1].bg is not None
    with pytest.raises(HearthValueError):
        riveted_panel(Surface(buf), Rect(0, 0, 10, 4), metal="tin")
    fb = Buffer(20, 5)
    inner = ornate_frame(Surface(fb), Rect(0, 0, 20, 5), title="SHOP")
    assert fb.lines()[0].startswith("❦") and "SHOP" in fb.lines()[0] and inner.w == 16
    nb = Buffer(20, 4)
    assert draw_nixie(Surface(nb), 0, 0, "12:3", mode="half") == 20
    assert any(s.fg is not None and s.fg.rgb()[0] > 200 for s in nb.styles)
    board = SplitFlap("ASH PEAK", rate=30, seed=1)
    assert board.shown == list(" " * 8) and not board.settled
    for _ in range(60):
        board.update(1 / 15)
    assert board.settled and "".join(board.shown) == "ASH PEAK"
    board.set("cinder!")
    assert "".join(board.target) == "CINDER  "                      # upper case; ! isn't on a flap
    bb = Buffer(20, 1)
    assert board.draw(Surface(bb), 0, 0) == 16
    set_reduce_motion(True)
    try:
        board.update(0.01)
        assert board.settled
    finally:
        set_reduce_motion(False)


def test_morse_and_the_ticker():
    assert morse("SOS") == "... --- ..." and morse("hi there") == ".... .. / - .... . .-. ." and morse("@#") == ""
    t = Ticker("SOS", speed=10)
    buf = Buffer(30, 2)
    t.draw(Surface(buf), 0, 0, 30)
    assert "•" in buf.lines()[0] and "▬" in buf.lines()[0] and buf.lines()[1].split()[:3] == ["S", "O", "S"]   # and round again
    t.update(0.5)
    buf2 = Buffer(30, 2)
    t.draw(Surface(buf2), 0, 0, 30)
    assert buf2.lines()[0] != buf.lines()[0]                        # the tape runs
    with pytest.raises(HearthValueError):
        Ticker("   ")


def test_sepia_gaslight_and_paper():
    b = Buffer(4, 2)
    b.styles = [b.styles[0].__class__.parse("#3a6aff on #102040")] * 8
    apply(b, [Sepia(1.0)])
    r, g, bl = b.styles[0].fg.rgb()
    assert r > bl and g > bl                                          # brown, not blue
    b2 = Buffer(4, 2)
    b2.styles = [b2.styles[0].__class__.parse("#808080 on #404040")] * 8
    apply(b2, [Gaslight(0.6)], t=1.0)
    r, g, bl = b2.styles[0].fg.rgb()
    assert r > bl
    c = canvas(20, 6)
    parchment(c, seed=1)
    assert len(set(c.px)) > 10 and all(v is not None for v in c.px)
    c2 = canvas(20, 6)
    blueprint(c2, cell=4)
    assert set(c2.px) >= {"#1a4a8a", "#6a9ad0"}


def test_airships_drift_and_wrap():
    ship = Airship(0, 4, speed=10)
    ship.update(1.0, 50)
    assert ship.x == 10
    ship.update(10.0, 50)
    assert ship.x < 0                                                 # off the right, back in from the left
    c = canvas(30, 10)
    ship.x = 10
    ship.draw(c, 0.0)
    assert "#a07a4a" in c.px


def test_brass_theme_and_gallery():
    assert "brass" in THEMES and THEMES["brass"].title.fg.rgb() == (232, 192, 96)
    assert build_parser().parse_args(["--theme", "brass"]).theme == "brass"
    scene, title = _scene("steampunk", build_parser().parse_args(["steampunk"]))
    assert title == "steampunk"
    from hearthglyph.bench.steampunk_ui import SteampunkScene
    sc = SteampunkScene(mode="quadrant")
    app = App(sc, headless=(90, 24))
    app.step(dt=1 / 15, frames=10)
    assert "boiler" in app.snapshot()
    for _ in range(6):
        app.feed("up")
    app.step(dt=1 / 15, frames=60)
    assert sc.gauges[0].redlined and "VENTING" in app.snapshot()
    for key, words in (("2", "DEPARTURES"), ("4", "REDUCTION"), ("5", "EMPORIUM")):
        app.feed(key)
        app.step(dt=1 / 15, frames=10)
        assert words in app.snapshot(), key
    app.feed("g", "space")
    app.step()
    assert sc.metal == 1 and sc.paused
    app.feed("q")
    app.step()
    assert not app.running
    assert BRASS[0] == "#fff0b0"
