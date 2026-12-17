"""Effects: particles, presets, lightning, lasers, explosions and the rest, the FX runner, and
the hearthglyph fx playground."""
from __future__ import annotations

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term.fx import (EFFECTS, FX, PRESETS, Aura, Beam, Delay, Emitter, Entrance, Explosion, Lightning,
                                 Portal, Projectile, Rays, Shockwave, Slash, Trail, blend, draw_line, emitter)
from hearthglyph.term.light import LightMap
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.pixels import PixelCanvas

DARK = "#100c08"


def _canvas(w=120, h=70):
    return PixelCanvas(w, h, DARK)


def _run(item, seconds, dt=1 / 30):
    for _ in range(int(seconds / dt)):
        item.update(dt)


def _changed(c):
    return sum(1 for p in c.px if p != DARK)


# ------------------------------------------------------------------------------ pixels
def test_blending():
    assert blend("#000000", "#ff0000", 1, "add") == "#ff0000"
    assert blend("#404040", "#404040", 1, "add") == "#808080"
    assert blend("#ffffff", "#ffffff", 1, "add") == "#ffffff"          # stays in range
    assert blend("#000000", "#ffffff", 0.5, "mix") == "#808080"
    assert blend("#123456", "#abcdef", 0.3, "solid") == "#abcdef"
    assert blend(None, "#abcdef", 0.5, "mix") == "#abcdef"
    c = PixelCanvas(10, 3, DARK)
    draw_line(c, (0, 1), (9, 1), "#ffffff", glow=0.5)
    assert all(c.get(x, 1) != DARK for x in range(10)) and c.get(4, 0) != DARK


# ------------------------------------------------------------------------------ particles
def test_emitters_emit_move_age_and_stop():
    e = Emitter(50, 50, rate=60, life=(0.5, 0.5), speed=(20, 20), angle=(270, 270), gravity=0, seed=1)
    _run(e, 0.25)
    assert 12 <= len(e) <= 16
    assert all(y < 50 for y in e.py)                                    # angle 270 is up
    _run(e, 0.5)
    assert 25 <= len(e) <= 32                                           # the oldest are gone
    e.stop()
    _run(e, 0.6)
    assert e.done and len(e) == 0
    burst = Emitter(10, 10, rate=0, burst=25, seed=2)
    assert len(burst) == 25
    c = _canvas()
    burst.draw(c)
    assert _changed(c)


def test_gravity_drag_wind_and_shapes():
    falling = Emitter(50, 10, rate=0, burst=10, life=(2, 2), speed=(0, 0), gravity=100, seed=3)
    windy = Emitter(50, 10, rate=0, burst=10, life=(2, 2), speed=(0, 0), wind=100, seed=3)
    _run(falling, 0.5)
    _run(windy, 0.5)
    assert min(falling.py) > 15 and min(windy.px) > 55
    slow = Emitter(50, 50, rate=0, burst=10, life=(2, 2), speed=(50, 50), angle=(0, 0), drag=4, seed=4)
    _run(slow, 1.0)
    assert max(slow.px) < 50 + 50                                       # dragged to a stop well short
    for shape in ("dot", "spark", "flake"):
        e = Emitter(60, 30, rate=0, burst=20, speed=(30, 30), shape=shape, size=(2.5, 2.5), seed=5)
        e.update(0.05)
        c = _canvas()
        e.draw(c)
        assert _changed(c) > 8, shape


def test_bad_emitters():
    for kw in ({"rate": -1}, {"life": (2, 1)}, {"shape": "star"}, {"mode": "multiply"}, {"colors": ()}):
        with pytest.raises(HearthValueError):
            Emitter(**kw)
    with pytest.raises(HearthValueError, match="did you mean 'sparks'"):
        emitter("sparkz")


@pytest.mark.parametrize("name", list(PRESETS))
def test_every_preset_runs_and_draws(name):
    e = emitter(name, 60, 30, seed=1)
    c = _canvas()
    for _ in range(20):
        e.update(1 / 30)
    e.draw(c)
    assert _changed(c), name
    one_off = not PRESETS[name]["rate"]
    if one_off:
        _run(e, 6)
        assert e.done


def test_glowing_particles_light_things_up_without_blowing_out():
    sparks = emitter("fire", 20, 20, seed=1)
    _run(sparks, 0.5)
    lights = sparks.lights()
    assert 1 <= len(lights) <= 8
    assert sum(lt.intensity for lt in lights) < 2.5
    assert emitter("smoke").lights() == []


# ------------------------------------------------------------------------------ effects
@pytest.mark.parametrize("name", list(EFFECTS))
def test_every_effect_plays_and_finishes(name):
    fx = FX()
    fx.add(EFFECTS[name](120, 70, 3))
    drawn = 0
    for _ in range(600):
        if not len(fx):
            break
        fx.update(1 / 30)
        c = _canvas()
        fx.draw(c)
        drawn = max(drawn, _changed(c))
    assert not len(fx), f"{name} never finished"
    assert drawn > 10


def test_lightning_strikes_flickers_and_lights():
    bolt = Lightning((10, 0), (60, 60), branches=2, strikes=3, duration=0.6, seed=1)
    fx = FX()
    fx.add(bolt)
    fx.update(0.01)
    assert fx.flash > 0.3 and fx.take_trauma() > 0 and fx.take_trauma() == 0
    first = [list(b) for b in bolt._bolt]
    fx.update(0.1)
    assert bolt._bolt != first                                          # struck again, a new path
    assert bolt.lights()
    lm = LightMap(30, 20)
    fx.light(lm, cell=4)
    assert lm.touched
    chain = Lightning((0, 0), (20, 20), chain=[(40, 10), (60, 30)], branches=0, seed=2)
    assert len(chain._bolt) == 3


def test_a_laser_charges_fires_sweeps_and_sparks():
    beam = Beam((10, 30), (70, 30), sweep_to=(70, 60), charge=0.3, hold=0.6, fade=0.2, seed=1)
    _run(beam, 0.1)
    assert len(beam.gather) and not len(beam.impact) and beam.flash == 0
    _run(beam, 0.25)
    assert beam.flash > 0
    c = _canvas()
    beam.draw(c)
    assert c.get(40, 30) != DARK and c.get(40, 31) != DARK                # a thick beam with a white core
    _run(beam, 0.3)
    assert len(beam.impact) and beam.tip[1] > 30                         # sparks where it hits, and it sweeps
    _run(beam, 2)
    assert beam.done


def test_explosions_shockwaves_and_the_rest():
    boom = Explosion(50, 40, radius=10, seed=1)
    fx = FX()
    fx.add(boom)
    fx.update(0.02)
    assert fx.flash > 0.4 and fx.take_trauma() > 0.4 and len(boom.sparks) > 30
    c = _canvas()
    fx.draw(c)
    assert c.get(50, 40) != DARK
    ring = Shockwave(60, 35, radius=20, squash=0.5)
    ring.update(0.2)
    c = _canvas()
    ring.draw(c)
    assert _changed(c) > 20 and c.get(60, 35) == DARK                   # a ring, not a disc
    aura = Aura(30, 30, duration=None, seed=1)
    _run(aura, 5)
    assert not aura.done
    aura.stop()
    _run(aura, 0.5)
    assert aura.done
    trail = Trail(0, 0)
    for x in range(0, 40, 4):
        trail.move(x, x / 2)
        trail.update(0.05)
    c = _canvas()
    trail.draw(c)
    assert _changed(c) > 10
    trail.stop()
    _run(trail, 1)
    assert trail.done
    assert Portal(40, 30, duration=1.0).lights() and Rays(10, 0, duration=None).duration == float("inf")


def test_entrances_darken_spotlight_and_show_a_title():
    ent = Entrance(60, 40, 120, 70, "THE FOREMAN", "Slag Golem")
    assert ent.title_shown() == 0
    _run(ent, 1.4)
    assert 0 < ent.title_shown() <= 1
    c = PixelCanvas(120, 70, "#808080")
    ent.draw(c)
    assert c.get(5, 5) < "#404040" and c.get(60, 40) > c.get(5, 5)     # dark round the edges, lit in the middle
    _run(ent, 5)
    assert ent.done


def test_reduced_motion_calms_effects():
    set_reduce_motion(True)
    bolt = Lightning((0, 0), (40, 40), strikes=4, seed=1)
    assert bolt.strikes == 1
    fx = FX()
    fx.add(bolt)
    fx.add(Explosion(20, 20))
    fx.update(0.01)
    assert fx.flash <= 0.4 and fx.take_trauma() == 0


def test_flash_canvas_and_clearing():
    fx = FX()
    fx.add(Explosion(20, 20))
    fx.update(0.01)
    c = _canvas()
    fx.flash_canvas(c)
    assert c.get(0, 0) > "#808080"
    fx.clear()
    assert not len(fx) and fx.flash == 0


# ------------------------------------------------------------------------------ the playground
def test_the_playground_plays_changes_and_copies():
    from hearthglyph.bench.fx_ui import ITEMS, FXScene, build
    from hearthglyph.term import App
    sc = FXScene()
    app = App(sc, headless=(110, 34))
    app.step()
    assert "Lightning" in app.snapshot() and "Dramatic entrance" in app.snapshot()
    names = [i.name for i in ITEMS]
    assert len(ITEMS) == len(EFFECTS) + len(PRESETS)

    app.feed("enter")
    app.step(dt=1 / 30)
    assert any(isinstance(x, Lightning) for x in sc.fx.items)
    assert "fx.add(Lightning(start=" in app.snapshot()

    sc.index = names.index("Embers")
    app.feed("enter")
    app.step(dt=1 / 30)
    assert "Embers" in sc.running
    app.feed("c", "+")
    app.step(dt=1 / 30)
    assert "colors=('#ffd24a'" in sc.code() and "rate=27.0" in sc.code()
    app.feed("enter")                                                  # stops them
    app.step(dt=1 / 30)
    assert "Embers" not in sc.running

    app.feed("y")
    app.step()
    assert app.clipboard.startswith("fx.add(emitter('embers'")
    app.feed("a", "l", "m", "x")
    app.step()
    assert sc.repeat and not sc.lit and not len(sc.fx) and "reduced motion" in app.snapshot()

    for it in ITEMS:                                                    # the code it shows really works
        _, code = build(it, 100, 50)
        ns = {}
        exec("from hearthglyph.term.fx import *\nfx = FX()\n" + code, ns)
        assert len(ns["fx"]) == 1, it.name


def test_the_playground_repeats_and_shows_the_entrance_title():
    from hearthglyph.bench.fx_ui import ITEMS, FXScene
    from hearthglyph.term import App
    sc = FXScene()
    app = App(sc, headless=(110, 34))
    app.step()
    sc.index = [i.name for i in ITEMS].index("Dramatic entrance")
    app.feed("enter")
    for _ in range(50):
        app.step(dt=1 / 30)
    assert "THE FOREMAN" in app.snapshot()
    sc.index = 0
    sc.repeat = True
    sc.play()
    first = sc.last[1]
    for _ in range(60):
        app.step(dt=1 / 30)
    assert sc.last[1] is not first                                     # played again by itself


def test_cli_fx_target():
    from hearthglyph.__main__ import TARGETS
    assert "fx" in TARGETS


def test_slashes_projectiles_and_delays():
    cut = Slash(50, 30, -35, length=20)
    cut.update(0.08)
    c = _canvas()
    cut.draw(c)
    assert _changed(c) > 5 and cut.lights()
    _run(cut, 0.5)
    assert cut.done

    landed = []
    shot = Projectile((10, 30), (90, 30), "#ff9a3a", 0.3, 2.0, "fire", arc=8,
                      then=lambda x, y: landed.append((x, y)) or [Explosion(x, y, radius=6, seed=1)], seed=1)
    fx = FX()
    fx.add(shot)
    fx.update(0.15)
    assert 30 < shot.pos[0] < 70 and shot.pos[1] < 30        # half way, up on its arc
    c = _canvas()
    fx.draw(c)
    assert c.get(round(shot.pos[0]), round(shot.pos[1])) != DARK
    assert not landed
    fx.update(0.2)
    assert landed == [(90, 30)] and any(isinstance(x, Explosion) for x in fx.items)
    _run(fx, 3)
    assert not len(fx)

    later = Delay(0.5, Lightning((0, 0), (20, 20), seed=1))
    fx.add(later)
    fx.update(0.2)
    c = _canvas()
    fx.draw(c)
    assert _changed(c) == 0 and not later.lights() and fx.flash == 0
    fx.update(0.35)
    assert later.started and fx.flash > 0 and fx.take_trauma() > 0
    _run(fx, 2)
    assert not len(fx)


def test_a_gentler_flash():
    fx = FX()
    fx.add(Explosion(20, 20))
    fx.update(0.01)
    full, soft = _canvas(), _canvas()
    fx.flash_canvas(full)
    fx.flash_canvas(soft, scale=0.3)
    assert soft.get(0, 0) < full.get(0, 0)
