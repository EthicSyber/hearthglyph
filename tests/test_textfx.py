"""Text effects (hearthglyph.term.textfx): effect markup, typing, wrapping and drawing."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Scene
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.textfx import EffectText, draw_effects, layout, parse_effects


def rows(buf):
    return [line.rstrip() for line in buf.lines()]


def drawn(fx, w=30, h=6, **kw):
    buf = Buffer(w, h)
    fx.draw(Surface(buf), 0, 0, **kw)
    return buf


def test_markup_styles_effects_and_literal_brackets():
    gs = parse_effects("a [bold #ff0000]b [wave=2]c[/] d[/] [[x] [A] [shake]e[/shake]")
    text = "".join(g.char for g in gs)
    assert text == "a b c d [x] [A] e"
    by = {g.char: g for g in gs}
    assert by["a"].effects == () and by["b"].style.fg.rgb() == (255, 0, 0)
    assert by["c"].effects == (("wave", 2.0),) and by["c"].style.fg.rgb() == (255, 0, 0)
    assert by["d"].effects == () and by["d"].style.fg.rgb() == (255, 0, 0)
    assert by["e"].effects == (("shake", 1.0),)
    pulse = parse_effects("[pulse]x[/][pulse=#00ff00]y[/]")
    assert pulse[0].effects == (("pulse", "#ffffff"),) and pulse[1].effects == (("pulse", "#00ff00"),)
    nested = parse_effects("[wave][shake]a[/wave]b[/]c")                  # [/wave] closes the wave alone
    assert nested[0].effects == (("wave", 1.0), ("shake", 1.0)) and nested[1].effects == (("shake", 1.0),)
    assert nested[2].effects == ()
    with pytest.raises(HearthValueError):
        parse_effects("[pause=soon]x")
    with pytest.raises(HearthValueError):
        parse_effects("[speed=0]x")
    with pytest.raises(HearthValueError):
        parse_effects("x", cps=0)


def test_typing_times_pauses_and_speed():
    gs = parse_effects("ab, cd. e.g. f", cps=10)
    at = {i: round(g.at, 3) for i, g in enumerate(gs)}
    assert at[0] == 0 and at[1] == 0.1 and at[2] == 0.2
    assert at[3] == round(0.3 + 0.12, 3)                       # a comma then a space: a short pause
    assert round(gs[8].at - gs[7].at, 3) == 0.1                # "e.g." doesn't stop at each dot
    slow = parse_effects("a[speed=0.5]bc[/]d", cps=10)
    assert [round(g.at, 3) for g in slow] == [0, 0.1, 0.3, 0.5]
    paused = parse_effects("a[pause=1]b", cps=10)
    assert round(paused[1].at, 3) == 1.1


def test_typing_out_and_hearing_each_letter():
    heard = []
    fx = EffectText("Hi there.", cps=10, on_char=heard.append)
    assert fx.shown == 1 and fx.typed() == "H" and not fx.done and fx.plain == "Hi there."
    fx.update(0.35)
    assert fx.typed() == "Hi t" and heard == ["H", "i", "t"]
    fx.skip()
    assert fx.done and fx.typed() == "Hi there." and heard == ["H", "i", "t"]   # no burst after a skip
    fx.update(1.0)
    assert heard == ["H", "i", "t"]
    fx.restart()
    assert fx.shown == 1
    assert EffectText("all at once", cps=None).done


def test_wrapping():
    gs = parse_effects("one two three\nfour")
    pos = layout(gs, 8)
    words = {}
    for g, (c, r) in zip(gs, pos):
        words.setdefault(r, []).append((c, g.char))
    assert [ "".join(ch for _, ch in sorted(words[r])).strip() for r in sorted(words)] == ["one two", "three", "four"]
    long = layout(parse_effects("abcdefghij"), 4)
    assert [r for _, r in long] == [0, 0, 0, 0, 1, 1, 1, 1, 2, 2]
    wide = layout(parse_effects("漢字x"))
    assert wide == [(0, 0), (2, 0), (4, 0)]
    fx = EffectText("one [wave]two[/] three", cps=None)
    assert fx.lines(8) == ["one two", "three"] and fx.size(8) == (7, 2) and fx.size() == (13, 1)


def test_drawing_what_is_typed():
    fx = EffectText("[#ff0000]Hello[/] world", cps=10, fade_in=0)
    assert rows(drawn(fx))[0] == "H"
    fx.update(0.65)
    buf = drawn(fx)
    assert rows(buf)[0] == "Hello w" and buf.get(0, 0)[1].fg.rgb() == (255, 0, 0)
    fx.skip()
    assert rows(drawn(fx, w=6, width=6))[:2] == ["Hello", "world"]
    fading = EffectText("ab", cps=10, fade_in=0.2)
    assert drawn(fading).get(0, 0)[1].fg.rgb() != (232, 224, 212)          # still coming up from dim


def test_waves_need_room():
    one = EffectText("[wave]abcdefgh[/]", cps=None)
    one.t = 0.3
    buf = drawn(one, h=3)
    assert set(rows(buf)[0] + rows(buf)[1]) - {" "} == set("abcdefgh")    # a title: down into the row below
    assert rows(buf)[0] and rows(buf)[1]
    packed = EffectText("[wave]abc defg[/] hij", cps=None)
    packed.t = 0.3
    buf = drawn(packed, w=8, h=3, width=8)
    assert rows(buf) == ["abc defg", "hij", ""]                          # packed: they stay, and ripple
    assert len({buf.get(i, 0)[1].fg.rgb() for i in range(3)}) > 1
    spaced = EffectText("[wave]abc defg[/] hij", cps=None)
    spaced.t = 0.3
    buf = drawn(spaced, w=8, h=4, width=8, spacing=2)
    assert rows(buf)[1].strip() and rows(buf)[2] == "hij"                # room between lines
    set_reduce_motion(True)
    try:
        assert rows(drawn(one, h=3))[1] == ""
    finally:
        set_reduce_motion(False)


def test_shake_pulse_rainbow_and_scramble():
    shaky = EffectText("x [shake=2]boo[/] y", cps=None, seed=3)
    moved = 0
    for k in range(30):
        shaky.t = k / 14
        line = rows(drawn(shaky))[0]
        assert "boo" in line                                             # the word moves together
        moved += line.index("boo") != 2
    assert moved > 3
    pulse = EffectText("[pulse=#ff0000]a[/]", cps=None)
    colours = set()
    for k in range(10):
        pulse.t = k * 0.1
        colours.add(drawn(pulse).get(0, 0)[1].fg.rgb())
    assert len(colours) > 3
    rainbow = EffectText("[rainbow]abc[/]", cps=None)
    buf = drawn(rainbow)
    assert len({buf.get(i, 0)[1].fg.rgb() for i in range(3)}) == 3
    scr = EffectText("[scramble]SIGNAL[/]", cps=100, fade_in=0)
    scr.update(0.06)
    early = rows(drawn(scr))[0]
    assert len(early) == 6 and early != "SIGNAL"                         # all out, still settling
    scr.update(2.0)
    assert rows(drawn(scr))[0] == "SIGNAL"


def test_draw_effects_and_speech():
    buf = Buffer(20, 2)
    assert draw_effects(Surface(buf), 0, 0, "[bold]Ember[/] [rainbow]Arena[/]", 1.0) == 1
    assert rows(buf)[0] == "Ember Arena"
    from hearthglyph.engine import Director, say

    class Talk(Scene):
        def __init__(self):
            self.director = Director()
            self.director.start(lambda d: (yield say("[shake]Who[/] goes [wave]there[/]?")))

        def update(self, dt):
            self.director.step(dt)

        def draw(self, s):
            self.director.draw_speech(s)
    app = App(Talk(), headless=(40, 6))
    app.step(dt=0.1, frames=30)
    shot = app.snapshot()
    assert "Who goes there?" in shot and "[" not in shot                 # in a box, waves ripple instead


def test_mark_shine_and_glow():
    marked = EffectText("a [mark=#2a5a2a]big deal[/] b", cps=20, fade_in=0)
    marked.update(0.3)                                                    # typed to "big", stroke behind it
    buf = drawn(marked)
    bgs = [buf.get(x, 0)[1].bg for x in range(12)]
    assert bgs[2] is not None and bgs[2].rgb() == (42, 90, 42) and bgs[0] is None
    marked.skip()
    marked.update(1.0)
    buf = drawn(marked)
    assert all(buf.get(x, 0)[1].bg.rgb() == (42, 90, 42) for x in range(2, 10))   # the space inside too
    assert buf.get(10, 0)[1].bg is None
    shine = EffectText("[shine]legendary[/]", cps=None)
    seen = set()
    for k in range(60):
        shine.t = k / 15
        b = drawn(shine)
        seen.update(b.get(x, 0)[1].fg.rgb() if b.get(x, 0)[1].fg else None for x in range(9))
    assert len(seen) > 3                                                  # the band sweeps across
    glow = EffectText("[glow=#5a3a8a]sealed[/]", cps=None)
    tones = set()
    for k in range(10):
        glow.t = k * 0.15
        tones.add(drawn(glow).get(0, 0)[1].bg.rgb())
    assert len(tones) > 3
    set_reduce_motion(True)
    try:
        fresh = EffectText("[mark]now[/]", cps=10, fade_in=0)
        assert drawn(fresh).get(0, 0)[1].bg is not None                  # no stroke to wait for
    finally:
        set_reduce_motion(False)
