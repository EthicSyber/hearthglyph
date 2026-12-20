"""``hearthglyph colors``: descriptions, exports, the command line and the workbench."""
import json

import pytest

from hearthglyph.__main__ import main
from hearthglyph.bench import colors as bc
from hearthglyph.bench.colors_ui import TABS, ColorsScene, _parse
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Mouse, chroma


# ------------------------------------------------------------------ the pieces
def test_a_colour_in_every_form():
    d = bc.describe("#e04a1a")
    assert d["hex"] == "#e04a1a" and d["rgb"] == "rgb(224 74 26)" and d["hsl"] == "hsl(15 79% 49%)"
    assert d["oklch"].startswith("oklch(61.4% 0.194 36.") and d["text"] == "#000000"
    assert d["on_black"] > d["on_white"]
    assert bc.grade("#000", "#fff") == {"ratio": 21.0, "AA": True, "AA_large": True, "AAA": True, "AAA_large": True}
    assert bc.grade("#777777", "#ffffff")["AA_large"] and not bc.grade("#777777", "#ffffff")["AAA"]


@pytest.mark.parametrize("fmt", list(bc.EXPORTS))
def test_palettes_export_in_every_format(fmt):
    out = bc.export_palette({"Ember Red": "#e04a1a", "grass": "#3e9a3a"}, fmt)
    assert out.endswith("\n") and (("e04a1a" in out and "3e9a3a" in out) or fmt == "gpl")
    if fmt == "json":
        assert json.loads(out) == {"ember_red": "#e04a1a", "grass": "#3e9a3a"}
    if fmt == "gpl":
        assert out.startswith("GIMP Palette") and "224  74  26\tember_red" in out
    if fmt == "css":
        assert "--ember-red: #e04a1a;" in out
    if fmt == "python":
        ns = {}
        exec(out, ns)
        assert ns["PALETTE"]["grass"] == "#3e9a3a"
    with pytest.raises(HearthValueError):
        bc.export_palette(["#fff"], "pdf")


def test_typed_colours_include_oklch():
    assert _parse("ember") == chroma.to_hex(*chroma.rgb("ember"))
    assert _parse("oklch(0.7 0.15 150)") == _parse("oklch(70% 0.15 150°)") == chroma.from_oklch(0.7, 0.15, 150)
    with pytest.raises(HearthValueError):
        _parse("oklch(0.7)")


# ------------------------------------------------------------------ the command line
def test_the_command_line_describes_colours(capsys):
    assert main(["colors", "#e04a1a", "--ramp", "3", "--harmony", "triadic", "--contrast", "#fff",
                 "--simulate", "deuteranopia"]) == 0
    out = capsys.readouterr().out
    assert "#e04a1a" in out and "ramp:" in out and "triadic:" in out and "on #ffffff: 4.07:1" in out
    assert "with deuteranopia:" in out and "\x1b[" not in out                # no swatches when not a terminal
    assert main(["colors", "#000", "#fff", "--format", "json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert [g["hex"] for g in got] == ["#000000", "#ffffff"]
    assert main(["colors", "ember", "--ramp", "5", "--export", "hex"]) == 0
    assert len(capsys.readouterr().out.split()) == 5


@pytest.mark.parametrize("argv,msg", [
    (["colors", "#zzz", "--ramp", "3"], "bad hex"),
    (["colors", "#fff", "--harmony", "clash"], "--harmony is one of"),
    (["colors", "#fff", "--simulate", "x-ray"], "--simulate is one of"),
    (["colors", "#fff", "--export", "pdf"], "--export is one of"),
    (["colors", "--ramp", "3"], "give one or more colours"),
])
def test_the_command_line_explains_mistakes(argv, msg, capsys):
    with pytest.raises(SystemExit):
        main(argv)
    assert msg in capsys.readouterr().err


# ------------------------------------------------------------------ the workbench
def _bench(color="#e04a1a", size=(110, 32)):
    sc = ColorsScene(color, seed=1)
    app = App(sc, headless=size)
    app.step()
    return sc, app


def test_sliders_move_the_colour_in_oklch():
    sc, app = _bench()
    L, C, H = sc.lch()
    app.feed("right", "right")                                    # lightness up two steps
    app.step()
    assert sc.lch()[0] == pytest.approx(L + 0.02, abs=0.005) and abs(sc.lch()[2] - H) < 2
    app.feed("down", "down", "shift+right")                       # hue, five steps
    app.step()
    assert sc.lch()[2] == pytest.approx(H + 10, abs=2)
    app.feed("ctrl+z", "ctrl+z", "ctrl+z")
    app.step()
    assert sc.color == "#e04a1a"


def test_typing_a_colour_and_every_tab_draws():
    sc, app = _bench()
    app.feed("/", *["backspace"] * 7, *"#3a68a8", "enter")
    app.step()
    assert sc.color == "#3a68a8"
    for i, name in enumerate(TABS):
        app.feed(str(i + 1))
        app.step()
        assert sc.tab == i and f"{i + 1} {name}" in app.snapshot()
    app.feed("tab")
    app.step()
    assert sc.tab == 0


def test_clicking_a_swatch_picks_it():
    sc, app = _bench()
    sc.tab = TABS.index("Harmony")
    app.step()
    target = chroma.harmony("#e04a1a", "triadic")[1]
    x, y, w, h, c = next(hit for hit in sc._hits if hit[4] == target)
    app.feed(Mouse(x + 1, y, "left", "press"))
    app.step()
    assert sc.color == target


def test_the_palette_is_kept_between_runs_and_exported():
    sc, app = _bench()
    app.feed("a", "right", "a")
    app.step()
    assert len(sc.palette) == 2
    app.feed("q")
    app.step()
    again, app2 = _bench(None)
    assert again.palette == sc.palette and again.color == sc.color          # remembered
    again.tab = 0
    app2.feed("A")                                                          # keep the whole ramp
    app2.step()
    assert len(again.palette) >= 5
    app2.feed("e")
    app2.step()
    app2.feed(*"copy as gpl", "enter")
    app2.step()
    assert app2.clipboard.startswith("GIMP Palette")
    app2.feed("d")
    app2.step()
    assert again.color not in again.palette


def test_contrast_and_the_theme_stay_readable():
    sc, app = _bench("#e04a1a")
    sc.bg = "#ffffff"
    sc.tab = TABS.index("Contrast")
    app.step()
    assert "4.07:1" in app.snapshot() and "nearest that passes AA" in app.snapshot()
    app.feed("x")                                                           # swap
    app.step()
    assert sc.color == "#ffffff" and sc.bg == "#e04a1a"
    for c in ("#e04a1a", "#3a68a8", "#2a1c14", "#ffe27a", "#808080"):
        sc.color = c
        t = sc.theme_colors()
        for k in ("text", "muted", "accent"):
            assert chroma.meets(t[k], t["panel"]), (c, k)
        assert chroma.meets(t["on_accent"], t["accent"], large=True)


def test_vision_warns_about_colours_that_look_alike():
    sc, app = _bench()
    sc.palette = ["#d83a2a", "#4a9a2a", "#2a5ad8"]
    sc.tab = TABS.index("Vision")
    app.step()
    assert "look alike with deuteranopia" in app.snapshot()
    sc.palette = ["#000000", "#ffffff"]
    app.step()
    assert "no two colours look alike" in app.snapshot()


def test_random_colours_are_repeatable_with_a_seed():
    a, _ = _bench()
    b, _ = _bench()
    a.random_color()
    b.random_color()
    assert a.color == b.color != "#e04a1a"
