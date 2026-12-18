"""Weather (hearthglyph.term.weather), animated tiles, and the weather gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.particles import Wind
from hearthglyph.term.post import Fade, Fog, Tint
from hearthglyph.term.sound import Player
from hearthglyph.term.weather import TILE_ANIMS, WEATHER, TileAnim, Weather


def run(w, seconds, size=(60, 20), dt=1 / 15):
    for _ in range(round(seconds / dt)):
        w.update(dt, *size)


def test_every_kind_falls():
    for kind in WEATHER:
        w = Weather(kind, seed=1)
        run(w, 3)
        assert (w.particles > 20) == (kind != "clear"), kind
    with pytest.raises(HearthValueError):
        Weather("hail")
    with pytest.raises(HearthValueError):
        Weather("rain", intensity=9)


def test_heavier_and_wind():
    light, heavy = Weather("rain", 0.4, seed=2), Weather("rain", 2.0, seed=2)
    run(light, 2)
    run(heavy, 2)
    assert heavy.particles > light.particles * 2
    w = Weather("snow", wind=0, seed=3)
    run(w, 1)
    w.set("snow", wind=6, fade=0)
    run(w, 0.1)
    winds = [b.wx for lay in w._layers for b in lay["emitter"].behaviours if isinstance(b, Wind)]
    assert winds and all(x > 5 for x in winds)


def test_one_weather_fades_into_the_next():
    w = Weather("rain", seed=4)
    run(w, 2)
    w.set("snow", fade=2)
    run(w, 1)
    levels = {lay["layer"].preset: round(lay["level"], 1) for lay in w._layers}
    assert 0.3 < levels["raindrop"] < 0.7 and 0.3 < levels["snowflake"] < 0.7
    run(w, 1.5)
    assert [lay["layer"].preset for lay in w._layers] == ["snowflake"] and w.kind == "snow"


def test_storms_strike_and_thunder_follows():
    heard = []
    w = Weather("storm", seed=5)
    w.on_event = heard.append
    run(w, 15)
    assert "lightning" in heard and "thunder" in heard and heard.index("lightning") < heard.index("thunder")
    w.flash = 1.0
    assert any(isinstance(p, Fade) for p in w.passes()) and any(isinstance(p, Tint) for p in w.passes())
    set_reduce_motion(True)
    try:
        assert not any(isinstance(p, Fade) for p in w.passes())            # no flashes with reduced motion
    finally:
        set_reduce_motion(False)
    fog = Weather("fog", seed=6)
    run(fog, 1)
    assert any(isinstance(p, Fog) for p in fog.passes())
    assert Weather("clear").passes() == []


def test_rain_splashes_on_the_floor_of_the_screen():
    w = Weather("rain", seed=7)
    run(w, 3, size=(40, 12))
    e = w._layers[0]["emitter"]
    assert all(y < 12 for y in e.ys[:e.n])
    run(w, 1, size=(40, 30))                                               # the screen grew: it follows
    assert w.height == 30 and max(e.ys[:e.n]) > 14


def test_animated_tiles():
    water = TILE_ANIMS["water"]
    looks = {water.look(x, 3, t) for x in range(20) for t in (0, 0.5, 1.0)}
    assert len(looks) > 3 and all(ch in water.glyphs for ch, _ in looks) and all(" on #" in st for _, st in looks)
    assert water(1, 2, 0.3) == water.look(1, 2, 0.3)
    torch = TILE_ANIMS["torch"]
    assert torch.look(4, 4, 0.0) != torch.look(4, 4, 0.4) or torch.look(4, 4, 0.0) != torch.look(4, 4, 0.8)
    assert set(TILE_ANIMS) >= {"water", "deep_water", "lava", "torch", "fire", "grass", "waterfall", "sparkle"}
    set_reduce_motion(True)
    try:
        assert water.look(3, 3, 0.0) == water.look(3, 3, 5.0)              # still with reduced motion
    finally:
        set_reduce_motion(False)
    mine = TileAnim("ab", ("#000000",), speed=1)
    assert mine.look(0, 0, 0)[1] == "#000000"


def test_engine_tiles_draw_animated_ones():
    from hearthglyph.engine import Tiles
    from hearthglyph.term.buffer import Buffer, Surface
    tiles = Tiles(["#==", "#=="])
    buf = Buffer(3, 2)
    tiles.draw(Surface(buf), look={"solid": ("█", "#5a4c43"), "one_way": TILE_ANIMS["lava"]}, t=0.7)
    assert buf.get(0, 0)[0] == "█" and buf.get(1, 0)[0] in TILE_ANIMS["lava"].glyphs


def test_the_gallery():
    scene, title = _scene("weather", build_parser().parse_args(["weather"]))
    assert title == "weather"
    from hearthglyph.bench.weather_ui import WeatherScene
    heard = []
    sc = WeatherScene(sounds=Player(command=heard.append, enabled=True))
    app = App(sc, headless=(80, 24))
    app.step(dt=1 / 15, frames=10)
    assert "rain" in app.snapshot() and "falling" in app.snapshot()
    app.feed("4")
    app.step(dt=1 / 15, frames=40)
    assert sc.weather.kind == "snow" and "snow" in app.snapshot()
    app.feed("right", "up", "t", "d")
    app.step(dt=1 / 15, frames=2)
    assert sc.weather.wind == 3.0 and sc.weather.intensity == 1.2 and sc.cycle and sc.hour > 15
    app.feed("3")
    app.step(dt=1 / 15, frames=15 * 15)
    assert heard                                                           # thunder
    app.feed("q")
    app.step()
    assert not app.running
