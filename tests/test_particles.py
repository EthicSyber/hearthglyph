"""Particles 2.0 (hearthglyph.term.particles): shapes, behaviours, ramps, trails, sub-emitters,
layers, blending and the pool."""
import math
import random

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Scene
from hearthglyph.term.particles import (DIRECTION_GLYPHS, Attract, Bounce, Circle, Cone, Drag, Emitter, Gravity,
                                        Homing, Line, Orbit, Outline, ParticleSystem, Path, Point, Rect, Ring,
                                        Turbulence, Vortex, Wind, noise)

DT = 1 / 60


def run(fx, seconds):
    for _ in range(round(seconds / DT)):
        fx.update(DT)


def spots(e):
    return [(e.xs[i], e.ys[i]) for i in range(e.n)]


def test_noise_is_smooth_repeatable_and_in_range():
    vals = [noise(x / 10, 3.3, seed=4) for x in range(200)]
    assert all(0 <= v <= 1 for v in vals) and max(vals) - min(vals) > 0.3
    assert max(abs(a - b) for a, b in zip(vals, vals[1:])) < 0.15          # nearby points, nearby values
    assert noise(1.234, 5.6, 7) == noise(1.234, 5.6, 7) != noise(1.234, 5.6, 8)


def test_shapes_put_particles_where_they_say():
    r = random.Random(1)
    for _ in range(200):
        x, y, n = Ring(4, aspect=0.5).sample(r)
        assert abs(math.hypot(x, y * 2) - 4) < 1e-9 and abs(math.hypot(*n) - 1) < 1e-9
        x, y, _ = Circle(4).sample(r)
        assert math.hypot(x, y * 2) <= 4 + 1e-9
        x, y, n = Rect(10, 4, edge=True).sample(r)
        assert abs(x) == 5 or abs(y) == 2
        x, y, _ = Rect(10, 4).sample(r)
        assert abs(x) <= 5 and abs(y) <= 2
        x, y, n = Line(0, 0, 10, 0).sample(r)
        assert 0 <= x <= 10 and y == 0 and n == (0.0, -1.0)                 # left to right: out is up
        x, y, n = Cone(270, 20).sample(r)
        assert (x, y) == (0, 0) and -1 <= n[1] < -0.9
        x, y, _ = Path([(0, 0), (10, 0), (10, 5)]).sample(r)
        assert (0 <= x <= 10 and y == 0) or (x == 10 and 0 <= y <= 5)
    assert Point().sample(r) == (0.0, 0.0, None)
    hero = Outline([" ## ", "####", " ## "])
    assert set(hero.cells) == {(1, 0), (2, 0), (0, 1), (3, 1), (1, 2), (2, 2)}  # the middle isn't edge
    for _ in range(50):
        x, y, n = hero.sample(r)
        assert -0.5 <= x <= 3.5 and -0.5 <= y <= 2.5
    with pytest.raises(HearthValueError):
        Outline(["   "])
    with pytest.raises(HearthValueError):
        Path([(0, 0)])


def test_bursts_rates_and_the_same_seed_the_same_particles():
    def make(seed):
        fx = ParticleSystem(seed=seed)
        fx.add(Emitter(Ring(3), rate=30, burst=20, life=(1, 1), speed=(2, 4), angle="out", at=(20, 10)))
        run(fx, 0.5)
        return fx
    a, b, c = make(5), make(5), make(6)
    assert len(a) == 20 + 15
    assert spots(a.emitters[0]) == spots(b.emitters[0]) != spots(c.emitters[0])
    e = a.emitters[0]
    for i in range(20):                          # "out" from a ring: moving away from its middle
        assert (e.xs[i] - 20) * e.vx[i] >= -1e-9


def test_a_burst_without_a_rate_finishes_and_is_dropped():
    fx = ParticleSystem(seed=1)
    e = fx.add(Emitter(rate=0, burst=10, life=(0.2, 0.3)))
    run(fx, 0.1)
    assert len(fx) == 10 and not e.running
    run(fx, 0.5)
    assert e.done and fx.emitters == [] and len(fx) == 0
    timed = fx.add(Emitter(rate=100, duration=0.25, life=(0.1, 0.1)))
    run(fx, 1)
    assert timed.done and fx.emitters == []


def test_gravity_drag_and_wind():
    fx = ParticleSystem(seed=1)
    e = fx.add(Emitter(rate=0, burst=5, speed=(0, 0), life=(9, 9), behaviours=[Gravity(10)]))
    run(fx, 1)
    assert all(abs(e.vy[i] - 10) < 0.2 for i in range(e.n)) and all(abs(e.vx[i]) < 1e-9 for i in range(e.n))
    d = fx.add(Emitter(rate=0, burst=5, speed=(10, 10), angle=(0, 0), life=(9, 9), behaviours=[Drag(2)]))
    run(fx, 1)
    assert all(abs(d.vx[i] - 10 * math.exp(-2)) < 0.05 for i in range(d.n))
    w = fx.add(Emitter(rate=0, burst=3, speed=(0, 0), life=(9, 9), behaviours=[Wind(6, 0)]))
    run(fx, 1)
    assert all(abs(w.vx[i] - 6) < 0.2 for i in range(w.n))


def test_attract_pulls_and_a_negative_strength_pushes():
    for strength, closer in ((30, True), (-30, False)):
        fx = ParticleSystem(seed=1)
        e = fx.add(Emitter(Ring(6), rate=0, burst=20, speed=(0, 0), life=(9, 9), at=(20, 10),
                           behaviours=[Attract((20, 10), strength)]))
        run(fx, DT)
        before = sum(math.hypot(x - 20, (y - 10) * 2) for x, y in spots(e))
        run(fx, 0.3)
        after = sum(math.hypot(x - 20, (y - 10) * 2) for x, y in spots(e))
        assert (after < before) == closer


def test_vortex_swirls_and_orbit_keeps_its_distance():
    fx = ParticleSystem(seed=1)
    v = fx.add(Emitter(rate=0, burst=1, speed=(0, 0), life=(9, 9), at=(25, 10), behaviours=[Vortex((20, 10), 40, 12)]))
    run(fx, 0.1)
    assert v.vy[0] > 0 and abs(v.vx[0]) < abs(v.vy[0])           # clockwise on screen: right of it goes down
    o = fx.add(Emitter(rate=0, burst=1, speed=(0, 0), life=(9, 9), at=(25, 10), behaviours=[Orbit((20, 10), 0.25)]))
    run(fx, 1.0)                                                  # a quarter turn
    assert math.hypot(o.xs[0] - 20, (o.ys[0] - 10) * 2) == pytest.approx(5, abs=0.05)
    assert o.xs[0] == pytest.approx(20, abs=0.1) and o.ys[0] > 10


def test_turbulence_wanders_repeatably():
    def make():
        fx = ParticleSystem(seed=3)
        e = fx.add(Emitter(rate=0, burst=30, speed=(0, 0), life=(9, 9), at=(20, 10),
                           shape=Rect(20, 6), behaviours=[Turbulence(10, seed=2)]))
        run(fx, 1)
        return e
    a, b = make(), make()
    assert spots(a) == spots(b)
    angles = {round(math.degrees(math.atan2(a.vy[i], a.vx[i])) / 45) for i in range(a.n)}
    assert len(angles) >= 3                                       # not all one way


def test_homing_reaches_its_target_and_sets_off_its_death_burst():
    fx = ParticleSystem(seed=1)
    puff = Emitter(rate=0, life=(0.3, 0.3), speed=(1, 2), glyphs="°")
    target = type("T", (), {"x": 40.0, "y": 10.0})()
    e = fx.add(Emitter(rate=0, burst=5, speed=(5, 5), angle=(180, 180), life=(9, 9), at=(10, 10),
                       behaviours=[Homing(target, speed=30, turn=6)], on_death=(puff, 3)))
    seen = 0
    for _ in range(round(3 / DT)):
        fx.update(DT)
        seen = max(seen, sum(x.n for x in fx.emitters if x is not e))
    assert e.n == 0 and seen >= 3


def test_bounce_off_a_floor_walls_and_tiles_and_on_hit():
    fx = ParticleSystem(seed=1)
    dust = Emitter(rate=0, life=(0.2, 0.2), speed=(0, 1), glyphs=".")
    e = fx.add(Emitter(rate=0, burst=20, speed=(0, 0), life=(9, 9), at=(20, 5),
                       behaviours=[Gravity(40), Bounce(floor=12, bounce=0.5)], on_hit=(dust, 1)))
    lowest, dusts = 0.0, 0
    for _ in range(round(2 / DT)):
        fx.update(DT)
        lowest = max([lowest] + [e.ys[i] for i in range(e.n)])
        dusts = max(dusts, sum(x.n for x in fx.emitters if x is not e))
    assert lowest < 12 and dusts >= 1

    class Tiles:                                                # a game's tiles: a wall at x >= 30
        def solid_at(self, x, y):
            return x >= 30
    w = fx.add(Emitter(rate=0, burst=10, speed=(20, 20), angle=(0, 0), life=(9, 9), at=(20, 5),
                       behaviours=[Bounce(solid=Tiles(), bounce=0.8)]))
    run(fx, 1)
    assert all(w.xs[i] < 30 and w.vx[i] < 0 for i in range(w.n))
    k = fx.add(Emitter(rate=0, burst=10, speed=(20, 20), angle=(0, 0), life=(9, 9), at=(20, 5),
                       behaviours=[Bounce(walls=(0, 25), kill=True)]))
    run(fx, 1)
    assert k.done
    with pytest.raises(HearthValueError):
        Bounce(solid=42)


def test_colour_and_glyph_ramps():
    e = Emitter(colors=("#ffffff", "#000000"), glyphs="abc", life=(1, 1))
    e._push(0, 0, 0, 0, 1.0, 0.0)
    assert e.color(0) == (255, 255, 255) and e.glyph(0) == "a"
    e.age[0] = 0.99
    assert e.color(0) == (0, 0, 0) and e.glyph(0) == "c"
    s = Emitter(glyphs="ab", glyph_by="speed", fast=10)
    s._push(0, 0, 1, 0, 1.0, 0.0)
    s._push(0, 0, 9, 0, 1.0, 0.0)
    assert (s.glyph(0), s.glyph(1)) == ("a", "b")
    d = Emitter(glyph_by="direction")
    assert d.glyphs == DIRECTION_GLYPHS
    for vx, vy, want in ((5, 0, "─"), (0, 5, "│"), (5, 2.5, "╲"), (-5, 2.5, "╱")):
        d._push(0, 0, vx, vy, 1.0, 0.0)
        assert d.glyph(d.n - 1) == want
    r = Emitter(glyphs="xyz", glyph_by="random")
    r._push(0, 0, 0, 0, 1.0, 0.5)
    assert r.glyph(0) == "y"


def draw(fx, size=(40, 12), under=None, **kw):
    class S(Scene):
        def draw(self, s):
            if under:
                under(s)
            fx.draw(s, **kw)
    app = App(S(), headless=size)
    app.step()
    return app


def test_drawing_with_an_origin_trails_and_layers():
    fx = ParticleSystem(seed=1)
    a = fx.add(Emitter(rate=0, burst=1, speed=(0, 0), life=(9, 9), glyphs="A", at=(110, 52), layer=0))
    b = fx.add(Emitter(rate=0, burst=1, speed=(10, 10), angle=(0, 0), life=(9, 9), glyphs="B", at=(105, 55),
                       layer=1, trail=4))
    run(fx, DT)
    app = draw(fx, origin=(100, 50))
    lines = app.snapshot().split("\n")
    assert lines[2][10] == "A" and lines[5][5] == "B" and lines[5][1:5].count("·") >= 3
    assert "A" not in draw(fx, origin=(100, 50), layer=1).snapshot()
    assert "B" not in draw(fx, origin=(100, 50), layer=0).snapshot()
    assert a.n == b.n == 1


def test_add_brightens_and_glow_lights_the_cell():
    fx = ParticleSystem(seed=1)
    fx.add(Emitter(rate=0, burst=1, speed=(0, 0), life=(9, 9), glyphs="*", colors=("#404040",), at=(3, 1),
                   mode="add"))
    fx.add(Emitter(rate=0, burst=1, speed=(0, 0), life=(9, 9), glyphs="*", colors=("#ff0000",), at=(6, 1),
                   mode="glow"))
    run(fx, DT)
    app = draw(fx, under=lambda s: s.text(0, 1, "##########", "#202020 on #000040"))
    buf = app.screen.front
    _, add = buf.get(3, 1)
    assert add.fg.value[0] > 0x40 and add.fg.value[0] >= 0x20 + 0x40 * 0.9
    _, glow = buf.get(6, 1)
    assert glow.fg.value == (255, 0, 0) and glow.bg.value[0] > 0 and glow.bg.value[2] >= 0x40


def test_the_pool_and_the_limits():
    fx = ParticleSystem(max_particles=50, seed=1)
    e = fx.add(Emitter(rate=1000, life=(0.5, 0.5), max_particles=40))
    run(fx, 0.2)
    assert e.n == 40 == len(fx)
    other = fx.add(Emitter(rate=1000, life=(0.5, 0.5)))
    run(fx, 0.1)
    assert len(fx) == 50 and other.n == 10                       # the system's limit
    size = len(e.xs)
    run(fx, 2)
    assert len(fx) == 50 and len(e.xs) == size                   # dead ones are reused, not grown
    fx.remove(other)
    assert len(fx) == e.n
    fx.clear()
    assert len(fx) == 0 and fx.emitters == []


def test_clone_spawn_and_mistakes():
    fx = ParticleSystem(seed=1)
    boom = Emitter(rate=0, burst=0, life=(0.2, 0.2), speed=(5, 9), colors=("#ffffff", "#ff4000"))
    e = fx.spawn(boom, 25, 10, 5)
    run(fx, DT)
    assert e.n == 25 and (e.x, e.y) == (10, 5) and boom.n == 0
    c = boom.clone(glyphs="+")
    assert c.glyphs == "+" and c.colors == boom.colors and c is not boom
    other = ParticleSystem()
    with pytest.raises(HearthValueError):
        other.add(e)
    for bad in (dict(mode="multiply"), dict(angle="up"), dict(life=(2, 1)), dict(glyph_by="size"),
                dict(colors=()), dict(on_death=("x", 3)), dict(rate=-1), dict(colors=("red",))):
        with pytest.raises(HearthValueError):
            Emitter(**bad)
    with pytest.raises(HearthValueError):
        ParticleSystem(max_particles=0)


def test_a_moving_emitter_hands_on_its_movement():
    fx = ParticleSystem(seed=1)
    e = fx.add(Emitter(rate=60, speed=(0, 0), life=(9, 9), inherit=1.0, at=(0, 5)))
    for i in range(30):
        e.move(i * 0.5, 5)                                        # 30 cells a second
        fx.update(DT)
    assert e.n > 10 and all(abs(e.vx[i] - 30) < 1 for i in range(1, e.n))
