"""Big text from pixel fonts (hearthglyph.term.bigtext) and its gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.bigtext import (FONTS, Announcer, cells_size, draw_big, draw_big_cells, layout, measure,
                                      text_rows, units)
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.motion import set_reduce_motion

WHITE, RED, BLACK = "#ffffff", "#ff0000", "#000000"


def test_the_fonts_have_every_letter_and_number():
    for name, font in FONTS.items():
        heights = {len(g) for g in font.values()}
        assert len(heights) == 1, name
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!?.,:-+=/() ":
            assert ch in font, (name, ch)
        for ch, g in font.items():
            assert len({len(r) for r in g}) == 1 and set("".join(g)) <= set("#."), (name, ch)


def test_laying_out_and_measuring():
    assert measure("AB") == (11, 7) and measure("AB", "small") == (7, 5)
    assert measure("A\nBB") == (11, 16)                                   # 7 + 2 + 7 down
    (_, xa, ya), (_, xb, yb), (_, xc, yc) = layout("A\nBB")
    assert (xa, ya) == (3, 0) and (xb, yb) == (0, 9) and (xc, yc) == (6, 9)   # the short line centred
    assert text_rows("ab") == text_rows("AB")                             # small letters drawn as capitals
    assert text_rows("~") == text_rows("?")                               # what it hasn't got
    assert text_rows("I", ink="x")[0] == "xxxxx"
    with pytest.raises(HearthValueError):
        measure("A", "gothic")
    with pytest.raises(HearthValueError):
        text_rows("~", font={"A": ["#"]})


def test_whole_pixel_units_keep_letters_square():
    q, o, s = (PixelCanvas.for_cells(10, 4, m) for m in ("quadrant", "octant", "sextant"))
    assert units(q, 1) == (2, 1) and units(q, 3) == (4, 2) and units(q, 0.2) == (2, 1)
    assert units(o, 2.6) == (3, 3) and units(s, 1) == (1, 1)
    assert units(q, 3, square=False) == (3, 3)


def test_drawing_big_text():
    c = PixelCanvas(40, 20)
    x, y, w, h = draw_big(c, 2, 3, "I", colors=(WHITE, RED))
    assert (x, y, w, h) == (2, 3, 5, 7)
    assert c.get(2, 3) == WHITE and c.get(4, 9) == RED and c.get(1, 3) is None   # a gradient, top to bottom
    framed = PixelCanvas(40, 20)
    draw_big(framed, 5, 5, "I", outline=BLACK, shadow="#123456")
    assert framed.get(4, 5) == BLACK and framed.get(11, 13) == "#123456" and framed.get(5, 5) == WHITE
    big = PixelCanvas(60, 30)
    _, _, w, h = draw_big(big, None, None, "HI", scale=2)
    assert (w, h) == (22, 14) and big.get(19, 8) == WHITE                    # centred: starts at 19, 8
    waves = []
    for t in (0.0, 0.3):
        cw = PixelCanvas(40, 20)
        draw_big(cw, 2, 6, "AB", wave=2, t=t)
        waves.append(cw.px)
    assert waves[0] != waves[1]
    shine = PixelCanvas(40, 20)
    draw_big(shine, 2, 2, "WWWW", colors=(RED,), shine=WHITE, t=0.5)
    assert WHITE in shine.px and RED in shine.px
    set_reduce_motion(True)
    try:
        still = []
        for t in (0.0, 0.3):
            cw = PixelCanvas(40, 20)
            draw_big(cw, 2, 6, "AB", wave=2, t=t, shine=WHITE)
            still.append(cw.px)
        assert still[0] == still[1] and WHITE in still[0]                      # no wave, no shine
    finally:
        set_reduce_motion(False)
    with pytest.raises(HearthValueError):
        draw_big(c, 0, 0, "A", scale=0)
    with pytest.raises(HearthValueError):
        draw_big(c, 0, 0, "A", colors=())


def test_big_text_straight_onto_cells():
    buf = Buffer(30, 8)
    s = Surface(buf)
    s.text(0, 0, "under it")
    cols, rows = draw_big_cells(s, 2, 2, "HI", "small", colors=(RED,))
    assert (cols, rows) == cells_size("HI", "small") and "".join(buf.chars[:8]) == "under it"
    drawn = {(i % 30, i // 30) for i, ch in enumerate(buf.chars) if ch.strip() and i >= 30}
    assert drawn and min(x for x, _ in drawn) >= 2 and min(y for _, y in drawn) >= 2
    with pytest.raises(HearthValueError):
        draw_big_cells(s, 0, 0, "A", mode="hexes")


def test_the_announcer():
    landed = []
    a = Announcer(on_slam=landed.append, scale=2)
    assert a.done and a.showing is None
    a.say("ROUND 1")
    a.say("FIGHT!", style="drop", hold=0.2)
    with pytest.raises(HearthValueError):
        a.say("NO", style="spin")
    shots = []
    for _ in range(80):
        a.update(1 / 30)
        c = PixelCanvas.for_cells(60, 20, "octant")
        a.draw(c)
        shots.append((a.showing, sum(1 for p in c.px if p)))
    assert landed == ["ROUND 1", "FIGHT!"] and a.done
    sizes = [n for text, n in shots if text == "ROUND 1"]
    assert sizes[0] > sizes[12] > 0                                         # slams in from big
    a.say("K.O.")
    a.update(0.01)
    a.clear()
    assert a.done
    set_reduce_motion(True)
    try:
        b = Announcer(scale=2)
        b.say("GO")
        b.update(0.01)
        c = PixelCanvas.for_cells(60, 20, "octant")
        b.draw(c)
        settled = PixelCanvas.for_cells(60, 20, "octant")
        b.update(0.5)
        b.draw(settled)
        assert c.px == settled.px                                           # no motion, already in place
    finally:
        set_reduce_motion(False)


def test_the_gallery():
    scene, _ = _scene("bigtext", build_parser().parse_args(["bigtext"]))
    from hearthglyph.bench.bigtext_ui import PAGES, BigTextScene
    assert isinstance(scene, BigTextScene)
    sc = BigTextScene(mode="quadrant")
    app = App(sc, headless=(80, 24))
    for i in range(len(PAGES) - 1):
        app.feed(str(i + 1))
        app.step(dt=1 / 15, frames=3)
        assert sc.page == i
    app.feed("2")
    app.step(dt=1 / 15, frames=20)
    assert sc.slams >= 1
    app.feed("4", "backspace", "backspace", "backspace", "backspace", "backspace", "1", "2", "space", "q", "enter",
             "m", "tab")
    app.step(dt=0)
    assert sc.typed == "12 q\nm" and sc.page == 3 and sc.gradient == 1    # everything typed is text
    app.step(dt=1 / 15, frames=2)
    app.feed("escape")
    app.step(dt=0)
    assert sc.page == 0
    app.feed("m", "space")
    app.step(dt=0)
    assert sc.mode != "quadrant" and sc.paused
    app.feed("q")
    app.step(dt=0)
    assert not app.running
