"""The ready-made particles (hearthglyph.term.particles PRESETS) and the gallery."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.particles_ui import ParticlesScene, make
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Scene
from hearthglyph.term.particles import PRESETS, Bounce, Emitter, ParticleSystem, preset

BURSTS = {"spark", "dust", "debris", "splash", "ice_shard", "shockwave", "hit_spark"}


def test_every_preset_makes_particles_and_draws():
    assert len(PRESETS) == 21
    for name in PRESETS:
        fx = ParticleSystem(seed=1)
        e = fx.add(preset(name, at=(30, 10)))
        peak = 0
        for _ in range(60):
            fx.update(1 / 30)
            peak = max(peak, len(fx))

        class S(Scene):
            def draw(self, s):
                fx.draw(s)
        assert peak > 0, name
        assert isinstance(e, Emitter) and e.name == name
        if name in BURSTS:
            for _ in range(150):
                fx.update(1 / 30)
            assert len(fx) == 0 and fx.emitters == [], name          # a burst is over by itself
        else:
            assert e.running and len(fx) > 0, name
            app = App(S(), headless=(60, 20))
            app.step()
            assert app.snapshot().strip(), name


def test_each_call_is_a_fresh_emitter_and_keywords_change_it():
    a, b = preset("smoke"), preset("smoke")
    assert a is not b and a.behaviours[1] is not b.behaviours[1]   # its own turbulence
    wide = preset("snowflake", width=100, glyphs="*")
    assert wide.shape.w == 100 and wide.glyphs == "*"
    rain = preset("raindrop", floor=18)
    assert isinstance(rain.behaviours[-1], Bounce) and rain.on_hit is not None
    assert preset("energy_arc", to=(5, 5)).shape.b == (5.0, 5.0)
    with pytest.raises(HearthValueError) as err:
        preset("sparks")
    assert "spark" in str(err.value.hint)


def test_the_same_seed_the_same_fire():
    def run():
        fx = ParticleSystem(seed=9)
        e = fx.add(preset("flame", at=(20, 15)))
        for _ in range(45):
            fx.update(1 / 30)
        return [(round(e.xs[i], 6), round(e.ys[i], 6)) for i in range(e.n)]
    assert run() == run()


def test_the_gallery_plays_each_and_copies_the_python():
    scene, title = _scene("particles", build_parser().parse_args(["particles"]))
    assert isinstance(scene, ParticlesScene) and title == "particles"
    app = App(scene, headless=(90, 24))
    app.step(frames=10)
    assert "spark" in app.snapshot() and len(scene.fx) > 0
    app.feed("down", "down")
    app.step(frames=20)
    assert scene.name == "flame" and "flame ·" in app.snapshot() and "A fire width cells across" in app.snapshot()
    code = scene.code()
    assert "preset('flame', at=" in code and "width=8" in code
    ns: dict = {}
    exec(code.split("fx.update")[0], ns)                             # the Python runs as it is
    assert len(ns["fx"].emitters) == 1
    app.feed("space")
    app.step()
    n = len(scene.fx)
    app.step(frames=10)
    assert scene.paused and len(scene.fx) == n
    app.feed("space", "a")
    app.step(frames=5)
    assert len({e.name for e in scene.fx.emitters}) >= 15
    app.feed("x")
    app.step()
    assert len(scene.fx) == 0
    emitter, code = make("raindrop", 60, 20)
    assert "floor=19" in code and "width=60" in code
