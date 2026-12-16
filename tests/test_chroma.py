"""The colour library."""
import random

import pytest

from hearthglyph.errors import ColorError, HearthValueError
from hearthglyph.term import Color
from hearthglyph.term import chroma as c


def _hue_gap(a, b):
    return abs((a - b + 180) % 360 - 180)


def _rand(n=200, seed=3):
    rng = random.Random(seed)
    return [c.to_hex(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(n)]


# ------------------------------------------------------------------ spaces
def test_anything_color_parse_takes_is_a_colour():
    assert c.rgb("#f84") == (255, 136, 68) and c.rgb((1, 2, 3)) == (1, 2, 3)
    assert c.rgb(Color.parse("#102030")) == (16, 32, 48) and c.rgb("rgb(9,8,7)") == (9, 8, 7)
    assert c.lighten("red", 0) == c.to_hex(*Color.parse("red").rgb())
    with pytest.raises(ColorError):
        c.rgb("default")
    with pytest.raises(ColorError):
        c.mix("#nope", "#fff")


def test_oklab_matches_the_reference_values():
    L, a, b = c.to_oklab("#ff0000")
    assert (round(L, 3), round(a, 3), round(b, 3)) == (0.628, 0.225, 0.126)
    assert c.to_oklab("#ffffff")[0] == pytest.approx(1, abs=1e-4)
    assert c.to_oklch("#808080")[1] < 1e-4                          # greys have no chroma


@pytest.mark.parametrize("space", ["oklab", "oklch", "hsl", "hsv"])
def test_colours_survive_a_round_trip(space):
    there = {"oklab": c.to_oklab, "oklch": c.to_oklch, "hsl": c.to_hsl, "hsv": c.to_hsv}[space]
    back = {"oklab": c.from_oklab, "oklch": c.from_oklch, "hsl": c.from_hsl, "hsv": c.from_hsv}[space]
    for x in _rand():
        y = back(*there(x))
        assert max(abs(p - q) for p, q in zip(c.rgb(x), c.rgb(y))) <= 1, (space, x, y)


def test_colours_beyond_the_screen_keep_their_hue():
    out = c.from_oklch(0.7, 0.4, 150)                               # far too vivid for sRGB
    L, C, h = c.to_oklch(out)
    assert C < 0.4 and _hue_gap(h, 150) < 3 and abs(L - 0.7) < 0.02


# ------------------------------------------------------------------ mixing
def test_mixing():
    assert c.mix("#000000", "#ffffff", 0.5, "rgb") == "#808080"
    assert c.mix("#000000", "#ffffff", 0.5) == "#636363"            # halfway in how light it looks
    assert c.mix("#123456", "#abcdef", 0) == "#123456" and c.mix("#123456", "#abcdef", 1) == "#abcdef"
    # blue to yellow: plain RGB goes grey in the middle, OKLCH keeps its colour
    assert c.to_oklch(c.mix("#2040ff", "#ffe020", 0.5, "rgb"))[1] < c.to_oklch(
        c.mix("#2040ff", "#ffe020", 0.5, "oklch"))[1] / 2
    with pytest.raises(HearthValueError):
        c.mix("#000", "#fff", 0.5, "cmyk")


def test_gradients():
    g = c.gradient(["#ff0000", "#00ff00", "#0000ff"], 5)
    assert len(g) == 5 and g[0] == "#ff0000" and g[2] == "#00ff00" and g[4] == "#0000ff"
    assert c.gradient(["#fff", "#000"], 1) == ["#ffffff"] and c.gradient(["#fff", "#000"], 0) == []
    with pytest.raises(HearthValueError):
        c.gradient(["#fff"], 3)


def test_distance_and_nearest():
    assert c.distance("#000", "#fff") == pytest.approx(1, abs=1e-3) and c.distance("#abc", "#abc") == 0
    assert c.nearest("#d84020", ["#00ff00", "#e04a1a", "#0000ff"]) == "#e04a1a"
    assert c.nearest("#d84020", {"grass": "#3e9a3a", "tunic": "#e04a1a"}) == "tunic"
    with pytest.raises(HearthValueError):
        c.nearest("#fff", [])


# ------------------------------------------------------------------ adjusting
def test_adjustments_change_one_thing_at_a_time():
    base = "#3a68a8"
    L, C, h = c.to_oklch(base)
    up = c.to_oklch(c.lighten(base, 0.15))
    assert up[0] == pytest.approx(L + 0.15, abs=0.01) and _hue_gap(up[2], h) < 3
    assert c.to_oklch(c.darken(base, 0.15))[0] == pytest.approx(L - 0.15, abs=0.01)
    assert c.to_oklch(c.saturate(base))[1] > C > c.to_oklch(c.desaturate(base))[1]
    assert c.to_oklch(c.desaturate(base, 1))[1] < 0.002 and c.to_oklch(c.grayscale(base))[1] < 0.002
    assert c.rotate(base, 360) == base
    assert c.invert("#102030") == "#efdfcf"


def test_warm_and_cool_turn_toward_light_and_shadow_but_never_past():
    blue = "#3a68a8"
    h = c.to_oklch(blue)[2]
    assert _hue_gap(c.to_oklch(c.warm(blue, 20))[2], c.WARM_HUE) < _hue_gap(h, c.WARM_HUE)
    assert _hue_gap(c.to_oklch(c.cool("#e04a1a", 20))[2], c.COOL_HUE) < _hue_gap(c.to_oklch("#e04a1a")[2], c.COOL_HUE)
    assert _hue_gap(c.to_oklch(c.cool(blue, 300))[2], c.COOL_HUE) < 3    # stops at the cool hue


# ------------------------------------------------------------------ shading
@pytest.mark.parametrize("base", ["#e04a1a", "#3e9a3a", "#8a96a8", "#f2c29a", "#3a68a8", "#ffd24a"])
def test_ramps_shade_like_a_painter(base):
    r = c.ramp(base, 5)
    assert len(r) == 5 and r[2] == base                               # the colour itself in the middle
    lights = [c.to_oklch(x)[0] for x in r]
    assert lights == sorted(lights) and len(set(r)) == 5             # darkest first, all different
    h = c.to_oklch(base)[2]
    assert _hue_gap(c.to_oklch(r[0])[2], c.COOL_HUE) <= _hue_gap(h, c.COOL_HUE) + 1   # shadows turn cool
    assert _hue_gap(c.to_oklch(r[-1])[2], c.WARM_HUE) <= _hue_gap(h, c.WARM_HUE) + 1  # light turns warm


def test_ramps_of_greys_stay_grey_and_tones_read_light_to_dark():
    assert all(c.to_oklch(x)[1] < 0.01 for x in c.ramp("#808080", 5))
    t = c.tones("#e04a1a")
    assert t.base == "#e04a1a" and c.luminance(t.light) > c.luminance(t.base) > c.luminance(t.shadow)
    assert c.ramp("#123456", 1) == ["#123456"] and len(c.ramp("#000000", 4)) == 4
    with pytest.raises(HearthValueError):
        c.ramp("#fff", 0)


# ------------------------------------------------------------------ harmonies
def test_harmonies():
    comp = c.harmony("#e04a1a")
    assert comp[0] == "#e04a1a" and _hue_gap(c.to_oklch(comp[1])[2], c.to_oklch(comp[0])[2]) > 170
    assert [len(c.harmony("#e04a1a", k)) for k in c.HARMONIES] == [2, 3, 3, 3, 4, 4]
    assert c.harmony("#e04a1a", "analogous")[1] == "#e04a1a"
    with pytest.raises(HearthValueError):
        c.harmony("#fff", "clashing")


# ------------------------------------------------------------------ contrast
def test_contrast_and_readable_text():
    assert c.contrast("#000", "#fff") == pytest.approx(21) and c.contrast("#abc", "#abc") == 1
    assert c.luminance("#fff") == pytest.approx(1) and c.luminance("#000") == 0
    assert c.readable("#1d1815") == "#ffffff" and c.readable("#ffe27a") == "#000000"
    assert c.meets("#767676", "#ffffff") and not c.meets("#777777", "#ffffff", "AAA")
    assert c.meets("#949494", "#ffffff", large=True) and not c.meets("#949494", "#ffffff")
    fixed = c.readable("#3a68a8", ["#5a80c0"], level="AA")             # too close: pushed until it reads
    assert c.meets(fixed, "#3a68a8") and fixed != "#5a80c0"
    with pytest.raises(HearthValueError):
        c.meets("#000", "#fff", "AAAA")


# ------------------------------------------------------------------ seeing it
def test_colour_blindness_previews():
    for v in c.VISION:
        g = c.simulate("#808080", v)
        assert max(abs(p - q) for p, q in zip(c.rgb(g), (128, 128, 128))) <= 2, v      # greys stay grey
    assert c.to_oklch(c.simulate("#e04a1a", "achromatopsia"))[1] < 0.002
    pairs = c.confusable({"danger": "#d83a2a", "safe": "#4a9a2a", "info": "#2a5ad8"})
    assert ("danger", "safe") in pairs and all("info" not in p for p in pairs)
    assert c.confusable(["#000000", "#ffffff"]) == []
    with pytest.raises(HearthValueError):
        c.simulate("#fff", "x-ray")


# ------------------------------------------------------------------ palettes
def test_palettes():
    p = c.Palette({"skin": "#f2c29a", "tunic": "#e04a1a"})
    assert p["skin"] == "#f2c29a" and "tunic" in p and len(p) == 2 and list(p) == ["skin", "tunic"]
    assert p.add_ramp("tunic", 3) == ["tunic_1", "tunic", "tunic_3"] and len(p) == 4
    assert p.nearest("#d84020") == "tunic"
    assert p.sorted("lightness").names()[0] == "tunic_1"
    assert set(p.simulate("deuteranopia").names()) == set(p.names())
    p["sky"] = (100, 150, 255)
    assert p["sky"] == "#6496ff" and p.to_dict()["sky"] == "#6496ff"
    del p["sky"]
    assert "sky" not in p and c.Palette(["#000", "#fff"]).names() == ["0", "1"]
    assert c.Palette({"a": "#fff"}) == c.Palette({"a": "#ffffff"})
    with pytest.raises(HearthValueError):
        p.sorted("smell")


def test_animation_colours_can_mix_in_any_space():
    from hearthglyph.term.anim import Gradient, lerp_color, pulse
    assert lerp_color("#000000", "#ffffff", 0.5) == "#808080"                    # unchanged by default
    assert lerp_color("#000000", "#ffffff", 0.5, "oklab") == "#636363"
    g = Gradient("#2040ff", "#ffe020", space="oklch")
    assert g.at(0.5) == c.mix("#2040ff", "#ffe020", 0.5, "oklch") and g.at(0) == "#2040ff"
    assert pulse("#000", "#fff", 0.5, space="oklab") == "#ffffff"
