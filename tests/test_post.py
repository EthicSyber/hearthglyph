"""Post-processing passes (hearthglyph.term.post), scenes' and the app's post lists, and the
dithered transitions."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas, Scene, Surface
from hearthglyph.term.anim import TRANSITIONS, transition
from hearthglyph.term.buffer import Buffer
from hearthglyph.term.color import Style
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.post import (BAYER, GAMEBOY, WIPES, Fade, Fog, Palette, Scanlines, Tint, Vignette, Wipe,
                                   apply, bayer, day_night, wipe_at)


def filled(w, h, bg="#808080", ch=" "):
    b = Buffer(w, h, Style.parse(f"#ffffff on {bg}"))
    for i in range(w * h):
        b.chars[i] = ch
    return b


def rgb(style, part="bg"):
    c = getattr(style, part)
    return c.rgb()


def test_uniform_passes():
    b = filled(4, 2)
    apply(b, [Fade(1.0)])
    assert all(rgb(s) == (0, 0, 0) and rgb(s, "fg") == (0, 0, 0) for s in b.styles)
    b = filled(4, 2)
    apply(b, [Fade(0.5, "#ffffff")])
    assert rgb(b.styles[0]) == (192, 192, 192)
    b = filled(4, 2, "#ffffff")
    apply(b, [Tint("#ff0000", 1.0)])
    assert rgb(b.styles[0]) == (255, 0, 0) and rgb(b.styles[0], "fg") == (255, 0, 0)
    b = filled(4, 2)
    apply(b, [Tint("#ff0000", 0.0)])
    assert rgb(b.styles[0]) == (128, 128, 128)


def test_vignette_darkens_the_edges():
    b = filled(21, 9)
    apply(b, [Vignette(1.0, inner=0.3)])
    centre, corner = b.get(10, 4), b.get(0, 0)
    assert centre == (" ", b.styles[4 * 21 + 10]) and rgb(centre[1]) == (128, 128, 128)
    assert sum(rgb(corner[1], "fg")) < sum(rgb(centre[1])) and corner[0] in (" ", "▀")


def test_scanlines_dim_the_bottom_half_of_each_cell():
    b = filled(3, 2)
    apply(b, [Scanlines(0.5)])
    ch, st = b.get(1, 1)
    assert ch == "▀" and rgb(st, "fg") == (128, 128, 128) and rgb(st, "bg") == (64, 64, 64)
    half = filled(2, 1, ch="▄")                         # a half block keeps its halves the right way up
    half.styles = [Style.parse("#ff0000 on #0000ff")] * 2
    apply(half, [Scanlines(0.5)])
    assert half.chars[0] == "▄" and rgb(half.styles[0], "fg") == (128, 0, 0) and rgb(half.styles[0]) == (0, 0, 255)
    c = PixelCanvas(2, 4, fill="#808080")
    apply(c, [Scanlines(0.5)])
    assert [c.get(0, y) for y in range(4)] == ["#808080", "#404040", "#808080", "#404040"]


def test_fog_thickens_away_from_a_lantern():
    b = filled(30, 10)
    apply(b, [Fog("#ffffff", 1.0, around=(5, 5), radius=6, drift=0)])
    assert rgb(b.get(5, 5)[1]) == (128, 128, 128) and rgb(b.get(29, 0)[1]) == (255, 255, 255)
    b = filled(10, 4)
    apply(b, [Fog("#ffffff", 0.5, drift=0)])
    assert rgb(b.get(3, 3)[1]) == (192, 192, 192)
    b = filled(10, 4)
    apply(b, [Fog("#ffffff", 1.0, depth=lambda x, y: x / 9, drift=0)])
    assert rgb(b.get(0, 0)[1]) == (128, 128, 128) and rgb(b.get(9, 0)[1]) == (255, 255, 255)
    drifting = filled(30, 10)
    apply(drifting, [Fog("#ffffff", 0.6, drift=0.5)], t=2.0)
    assert len({rgb(s) for s in drifting.styles}) > 3                    # patchy as it drifts


def test_palette_with_and_without_dithering():
    c = PixelCanvas(4, 4, fill="#7a9a10")
    apply(c, [Palette(GAMEBOY)])
    assert set(c.px) == {"#8bac0f"}
    c = PixelCanvas(4, 4, fill="#5a7a20")                   # between two greens: a checked mix of both
    apply(c, [Palette(GAMEBOY, dither=True)])
    assert set(c.px) == {"#306230", "#8bac0f"}
    with pytest.raises(HearthValueError):
        Palette([])


def test_wipes():
    assert len(BAYER) == 4 and sorted(v for row in BAYER for v in row) == [(i + 0.5) / 16 for i in range(16)]
    assert 0 < bayer(5, 7) < 1
    for kind in WIPES:
        none, half, all_ = filled(20, 10), filled(20, 10), filled(20, 10)
        apply(none, [Wipe(kind, 0.0, "#000000")])
        apply(half, [Wipe(kind, 0.5, "#000000")])
        apply(all_, [Wipe(kind, 1.01, "#000000")])
        assert all(rgb(s) == (128, 128, 128) for s in none.styles), kind
        assert all(rgb(s) == (0, 0, 0) for s in all_.styles) and set(all_.chars) == {" "}, kind
        dark = sum(1 for s in half.styles if rgb(s) == (0, 0, 0))                # whole cells covered
        assert 0 < dark < 200, kind
    iris = filled(20, 10)
    apply(iris, [Wipe("iris", 0.4)])
    assert rgb(iris.get(10, 5)[1]) == (0, 0, 0) and rgb(iris.get(0, 0)[1]) == (128, 128, 128)
    left = filled(20, 10)
    apply(left, [Wipe("left", 0.3, soft=0)])
    assert rgb(left.get(0, 5)[1]) == (0, 0, 0) and rgb(left.get(19, 5)[1]) == (128, 128, 128)
    assert wipe_at("down", 0, 0, 10, 10, soft=0) < wipe_at("down", 0, 9, 10, 10, soft=0)
    with pytest.raises(HearthValueError):
        Wipe("spiral")


def test_day_and_night():
    noon, night, dusk, dawn = day_night(12), day_night(23), day_night(19), day_night(6.5)
    assert noon.amount == 0 and night.amount > 0.5 and dusk.amount > 0.2 and dawn.amount > 0.2
    nr, ng, nb = night._rgb
    dr, dg, db = dusk._rgb
    assert nb > nr and dr > db                                             # night blue, dusk warm
    assert day_night(36).amount == day_night(12).amount and day_night(12, strength=0.5).amount == 0


def test_surfaces_and_regions_only_touch_their_area():
    b = filled(10, 4)
    apply(Surface(b).sub(2, 1, 3, 2), [Fade(1.0)])
    dark = {(i % 10, i // 10) for i, s in enumerate(b.styles) if rgb(s) == (0, 0, 0)}
    assert dark == {(x, y) for x in range(2, 5) for y in range(1, 3)}
    c = PixelCanvas(4, 4, fill="#808080")
    c.set(0, 0, None)
    apply(c, [Fade(1.0)], region=(0, 0, 2, 2))
    assert c.get(0, 0) is None and c.get(1, 1) == "#000000" and c.get(3, 3) == "#808080"


class Lit(Scene):
    def __init__(self, post=()):
        self.post = list(post)

    def draw(self, s):
        s.fill(" ", "on #808080")


class Note(Scene):
    opaque = False

    def draw(self, s):
        s.text(0, 0, "hi", "#ffffff on #808080")


def test_a_scenes_post_runs_before_what_is_drawn_above_it():
    app = App(Lit([Fade(1.0)]), headless=(6, 2))
    app.step()
    assert all(rgb(st) == (0, 0, 0) for st in app.screen.front.styles)
    app.push(Note())
    app.step()
    assert rgb(app.screen.front.get(0, 0)[1]) == (128, 128, 128)              # the note isn't faded
    assert rgb(app.screen.front.get(5, 1)[1]) == (0, 0, 0)
    app.post.append(Tint("#ff0000", 1.0))
    app.dirty = True
    app.step()
    assert rgb(app.screen.front.get(0, 0)[1]) == (128, 0, 0)                  # the app's runs over everything


def test_dithered_transitions():
    for kind in ("dither", "iris", "diamond"):
        assert kind in TRANSITIONS
        app = App(Lit(), headless=(20, 8))
        app.step()
        tr = transition(app, Note(), kind, duration=0.5)
        app.step(dt=0.25)
        assert app.stack[-1] is tr
        app.step(dt=0.3)
        assert isinstance(app.scene, Note)
    set_reduce_motion(True)
    try:
        app = App(Lit(), headless=(20, 8))
        app.step()
        assert transition(app, Note(), "iris").kind == "fade"
        assert transition(app, Note(), "dither").kind == "dither"
    finally:
        set_reduce_motion(False)
