"""Synthwave and the demoscene (hearthglyph.term.retro), and the retro gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.image import Image
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.retro import FIRE, Fire, Plasma, Rotozoom, Starfield, Synthwave, Tunnel, ramp


def canvas(mode="octant", cols=30, rows=10):
    return PixelCanvas.for_cells(cols, rows, mode)


def test_ramps():
    r = ramp(("#000000", "#ffffff"), 5)
    assert r == ["#000000", "#404040", "#808080", "#bfbfbf", "#ffffff"]
    assert len(ramp(FIRE, 37)) == 37 and ramp(("#123456",), 3) == ["#123456"] * 3
    with pytest.raises(HearthValueError):
        ramp(())


def test_synthwave_sky_sun_mountains_and_a_moving_floor():
    c = canvas()
    sw = Synthwave()
    sw.draw(c, 0.0)
    assert all(v is not None for v in c.px)                                    # the whole canvas painted
    hy = int(c.height * sw.horizon)
    assert c.get(0, 0) != c.get(0, hy - 1)                                     # the sky fades
    assert sw.grid in c.px[hy * c.width:]                                      # the grid on the floor
    later = canvas()
    sw.draw(later, 0.3)
    assert later.px[hy * c.width:] != c.px[hy * c.width:]                      # the floor scrolls
    assert later.px[:c.width * 2] == c.px[:c.width * 2]                        # the sky stays


def test_stars_and_warp():
    stars = Starfield(count=80, seed=1)
    c = canvas()
    stars.draw(c)
    lit = sum(1 for v in c.px if v != "#02030a")
    assert lit > 20
    z = [s[2] for s in stars.stars]
    stars.update(0.5)
    assert [s[2] for s in stars.stars] != z
    warp = Starfield(count=80, speed=6, seed=1)
    for _ in range(10):
        warp.update(1 / 15)
    w = canvas()
    warp.draw(w)
    assert sum(1 for v in w.px if v != "#02030a") > lit                        # streaks, not points


def test_plasma_tunnel_fire_and_rotozoom():
    for effect in (Plasma(), Tunnel()):
        a, b = canvas(), canvas()
        effect.draw(a, 0.0)
        effect.draw(b, 0.5)
        assert None not in a.px and a.px != b.px and len(set(a.px)) > 5, type(effect).__name__
    fire = Fire(seed=2)
    c = canvas()
    for _ in range(30):
        fire.draw(c)
    bottom, top = c.px[-c.width:], c.px[:c.width]
    assert len(set(bottom)) >= 1 and bottom[0] != "#000000" and top.count("#000000") > c.width // 2
    roto = Rotozoom()
    a, b = canvas(), canvas()
    roto.draw(a, 0.0)
    roto.draw(b, 1.0)
    assert set(a.px) == {"#ff3aa0", "#2a0a6a"} and a.px != b.px
    pic = Rotozoom(Image.from_sprite(["AB", "BA"], {"A": "#ff0000", "B": "#0000ff"}))
    c = canvas()
    pic.draw(c, 0.4)
    assert set(c.px) == {"#ff0000", "#0000ff"}
    with pytest.raises(HearthValueError):
        Rotozoom(["ab"])
    with pytest.raises(HearthValueError):
        Rotozoom([], {"a": "#000000"})


def test_reduced_motion_holds_the_picture():
    set_reduce_motion(True)
    try:
        for effect in (Synthwave(), Plasma(), Tunnel(), Rotozoom()):
            a, b = canvas(), canvas()
            effect.draw(a, 0.0)
            effect.draw(b, 2.0)
            assert a.px == b.px, type(effect).__name__
    finally:
        set_reduce_motion(False)


def test_every_mode_draws():
    for mode in ("half", "quadrant", "sextant", "octant", "braille"):
        c = canvas(mode)
        Plasma().draw(c, 1.0)
        from hearthglyph.term.buffer import Buffer, Surface
        buf = Buffer(30, 10)
        c.draw(Surface(buf))
        assert all(ch != "" for ch in buf.chars)


def test_the_gallery():
    scene, title = _scene("retro", build_parser().parse_args(["retro"]))
    assert title == "retro"
    from hearthglyph.bench.retro_ui import PAGES, RetroScene
    sc = RetroScene(mode="quadrant")
    app = App(sc, headless=(100, 20))
    for i, name in enumerate(PAGES):
        app.feed(str(i + 1))
        assert name in app.step(dt=1 / 15, frames=3)
    app.feed("m", "up", "space")
    app.step()
    assert sc.mode == "sextant" and sc.speed > 1 and sc.paused
    t = sc.t
    app.step(dt=1 / 15, frames=5)
    assert sc.t == t
    app.feed("q")
    app.step()
    assert not app.running
