"""Cyber looks (hearthglyph.term.cyber), the [glitch] text effect, the cyber theme and gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.color import Style
from hearthglyph.term.cyber import (BINARY, GREEN, HEX, BootLog, DigitalRain, Glitch, HackerTyper, Hologram, Radar,
                                    brackets, draw_neon, neon_box)
from hearthglyph.term.layout import Rect
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.post import apply
from hearthglyph.term.textfx import EffectText
from hearthglyph.term.theme import THEMES


def text_of(buf):
    return "".join(buf.chars)


def test_digital_rain_falls_and_lights_a_message():
    rain = DigitalRain(30, 12, density=1.0, seed=2)
    rain.message("HELLO", 10, 6)
    for _ in range(90):
        rain.update(1 / 15)
    assert rain.drops and all(0 <= d[0] < 30 for d in rain.drops)
    buf = Buffer(30, 12)
    rain.draw(Surface(buf))
    assert sum(1 for ch in buf.chars if ch != " ") > 40
    assert set(rain.shown.values()) <= set("HELLO") and len(rain.shown) >= 3
    assert buf.get(0, 0) is not None and any(s.fg is not None and s.fg.rgb() == (232, 255, 232) for s in buf.styles)
    rain.resize(10, 5)
    rain.update(1 / 15)
    assert all(d[0] < 10 for d in rain.drops) and len(rain.grid) == 5
    rain.clear_message()
    assert not rain.shown


def test_rain_up_hex_and_bad_settings():
    up = DigitalRain(8, 10, chars=HEX, direction="up", density=1.0, seed=1)
    for _ in range(30):
        up.update(1 / 15)
    assert all(ch in HEX for row in up.grid for ch in row)
    assert any(d[1] < 10 for d in up.drops)
    bits = DigitalRain(4, 4, chars=BINARY)
    assert {ch for row in bits.grid for ch in row} <= {"0", "1"}
    for bad in (dict(chars=""), dict(direction="sideways"), dict(colors=("#fff",))):
        with pytest.raises(HearthValueError):
            DigitalRain(4, 4, **bad)


def filled(w=30, h=10):
    b = Buffer(w, h, Style.parse("#e8e0d4 on #101010"))
    for i in range(w * h):
        b.chars[i] = "abcdefghij"[i % 10]
    return b


def test_glitch_tears_and_corrupts_sometimes():
    clean = text_of(filled())
    changed = 0
    for frame in range(60):
        b = filled()
        apply(b, [Glitch(1.0, seed=4)], t=frame / 12)
        changed += text_of(b) != clean or any(s.fg.rgb() != (232, 224, 212) for s in b.styles)
    assert 10 < changed < 60                                   # bursts, not all the time
    b = filled()
    apply(b, [Glitch(0.0)], t=1.0)
    assert text_of(b) == clean
    set_reduce_motion(True)
    try:
        b = filled()
        for frame in range(20):
            apply(b, [Glitch(1.0)], t=frame / 12)
        assert text_of(b) == clean
    finally:
        set_reduce_motion(False)
    c = PixelCanvas(20, 10)
    for x in range(20):
        c.fill(f"#{x * 12:02x}0000", x, 0, 1, 10)
    before = list(c.px)
    for frame in range(30):
        apply(c, [Glitch(1.0, seed=1)], t=frame / 12)
    assert c.px != before


def test_hologram_tints_and_bands():
    b = filled()
    apply(b, [Hologram("#3ae8ff")], t=0.5)
    blues = [s.fg.rgb() for s in b.styles]
    assert all(bl[2] >= bl[0] for bl in blues)                 # in the hologram's cyan
    assert len({s.fg.rgb() for s in b.styles}) > 1             # bands of interference


def test_neon_and_frames():
    buf = Buffer(20, 5)
    s = Surface(buf)
    assert draw_neon(s, 2, 2, "OPEN", "#ff3aa0", t=0.0) == 4
    assert "OPEN" in buf.lines()[2]
    assert buf.get(1, 1)[1].bg is not None and buf.get(6, 3)[1].bg is not None and buf.get(7, 3)[1].bg is None
    flickers = set()
    for k in range(200):
        b2 = Buffer(20, 5)
        draw_neon(Surface(b2), 2, 2, "HOTEL", "#ffe83a", t=k / 15, flicker=1.0, seed=3)
        flickers.add(tuple(st.fg.rgb() for st in b2.styles[2 * 20 + 2:2 * 20 + 7]))
    assert len(flickers) > 1                                   # a dead letter stutters
    box = Buffer(12, 5)
    neon_box(Surface(box), Rect(0, 0, 12, 5), "#3ae8ff")
    assert box.get(0, 0)[0] == "╭" and box.get(11, 4)[0] == "╯" and box.get(1, 1)[1].bg is not None
    hud = Buffer(12, 6)
    brackets(Surface(hud), Rect(0, 0, 12, 6), size=2)
    assert hud.lines()[0].startswith("┌──") and hud.lines()[0].endswith("──┐") and hud.get(0, 1)[0] == "│"
    heavy = Buffer(8, 4)
    brackets(Surface(heavy), Rect(0, 0, 8, 4), heavy=True)
    assert heavy.get(0, 0)[0] == "┏"


def test_radar_boot_log_and_hacker_typer():
    r = Radar([(0.5, 0.2)])
    a0 = r.angle
    r.update(0.5)
    assert r.angle != a0
    buf = Buffer(20, 10)
    r.draw(Surface(buf), 0, 0, 20, 10, mode="quadrant")
    assert sum(1 for ch in buf.chars if ch != " ") > 20
    log = BootLog(["one", "two", "three"], rate=10, seed=1)
    assert log.shown == 0 and not log.done
    log.update(1.0)
    assert log.done
    b = Buffer(10, 2)
    log.draw(Surface(b), 0, 0, rows=2)
    assert b.lines() == ["two", "three"]
    typer = HackerTyper("ab\ncd", per_key=3)
    typer.key()
    assert typer.text() == "ab\n"
    typer.key()
    typer.key()
    assert typer.text() == "ab\ncdab\nc"                     # round and round
    auto = HackerTyper("xyz", cps=10)
    auto.update(0.5)
    assert auto.text() == "xyzxy"
    with pytest.raises(HearthValueError):
        HackerTyper("")


def test_glitch_text_effect():
    fx = EffectText("[glitch=4]ACCESS DENIED[/]", cps=None, seed=2)
    seen = set()
    for k in range(60):
        fx.t = k / 12
        b = Buffer(20, 1)
        fx.draw(Surface(b), 0, 0)
        seen.add(b.lines()[0])
    assert "ACCESS DENIED" in seen and len(seen) > 2


def test_cyber_theme_and_gallery():
    assert "cyber" in THEMES and THEMES["cyber"].accent.fg.rgb() == (58, 232, 255)
    assert build_parser().parse_args(["--theme", "cyber"]).theme == "cyber"
    scene, title = _scene("cyber", build_parser().parse_args(["cyber"]))
    assert title == "cyber"
    from hearthglyph.bench.cyber_ui import CyberScene
    sc = CyberScene()
    app = App(sc, headless=(90, 24))
    app.step(dt=1 / 15, frames=40)
    for key, words in (("2", "ICE/BREAKER"), ("3", "NOODLES"), ("4", "TARGET"), ("6", "OK")):
        app.feed(key)
        app.step(dt=1 / 15, frames=40)
        assert words in app.snapshot(), key
    app.feed("1", "c", "x", "up")
    app.step(dt=1 / 15, frames=5)
    assert sc.rain.colors != GREEN and set(sc.rain.chars) == set(HEX)
    app.feed("q")
    app.step()
    assert not app.running
