"""The animation toolkit: easing, tweens, timelines, colour, text effects, particles, transitions."""
import math

import pytest

from hearthglyph import errors as E
from hearthglyph.term import App, Key, Scene, Surface
from hearthglyph.term.anim import (EASINGS, TRANSITIONS, Animator, Frames, Gradient, Particles, Timeline, Tween,
                                   draw_gradient, draw_wave, ease, lerp_color, pulse, scramble, transition, typewriter)
from hearthglyph.term.buffer import Buffer


# --------------------------------------------------------------------- easing
@pytest.mark.parametrize("name", sorted(EASINGS))
def test_every_easing_starts_at_0_and_ends_at_1(name):
    f = EASINGS[name]
    assert abs(f(0.0)) < 1e-9 or name == "step"
    assert abs(f(1.0) - 1.0) < 1e-9
    for i in range(101):                                  # finite everywhere
        assert math.isfinite(f(i / 100))


def test_ease_lookup_and_errors():
    assert ease("out_cubic")(0.5) == EASINGS["out_cubic"](0.5)
    assert ease(lambda k: k)(0.3) == 0.3
    with pytest.raises(E.RegistryError) as info:
        ease("out_cubik")
    assert "out_cubic" in str(info.value)
    with pytest.raises(E.HearthTypeError):
        ease(42)


# --------------------------------------------------------------------- tweens
def test_tween_numbers_colours_and_tuples():
    t = Tween(0, 100, 1.0, "linear")
    assert t.update(0.25) == 25 and not t.done
    assert t.update(1.0) == 100 and t.done
    c = Tween("#000000", "#ffffff", 1.0, "linear")
    assert c.update(0.5) in ("#808080", "#7f7f7f")
    assert Tween("red", "blue", 1, "linear").seek(1) == lerp_color("red", "blue", 1)
    v = Tween((0, 0), (10, 20), 1.0, "linear")
    assert v.seek(0.5) == (5.0, 10.0)


def test_tween_delay_repeat_yoyo_and_callbacks():
    seen, done = [], []
    t = Tween(0, 10, 1.0, "linear", delay=0.5, repeat=1, yoyo=True, on_update=seen.append,
              on_done=lambda: done.append(1))
    assert t.seek(0.25) == 0 and t.total == 2.5
    assert t.seek(1.0) == 5                  # halfway through the first run
    assert t.seek(1.75) == 7.5               # second run goes backwards
    t.seek(10)
    assert t.done and t.value == 0 and done == [1]
    t.seek(20)
    assert done == [1]                       # on_done fires once
    t.reset()
    assert t.value == 0 and not t.done


def test_tween_forever_and_zero_duration():
    t = Tween(0, 1, 0.5, "linear", repeat=-1)
    t.seek(100.25)
    assert not t.done and t.total == math.inf and abs(t.value - 0.5) < 1e-9
    z = Tween(3, 7, 0)
    assert z.update(0) == 7 and z.done


def test_tween_rejects_bad_input():
    with pytest.raises(E.HearthValueError):
        Tween(0, 1, -1)
    with pytest.raises(E.HearthTypeError):
        Tween(0, 1, "soon")
    with pytest.raises(E.HearthValueError):
        Tween(0, 1, 1, repeat=-2)
    with pytest.raises(E.HearthTypeError):
        Tween(0, "x", 1)
    with pytest.raises(E.HearthValueError):
        Tween((1, 2), (1, 2, 3), 1)
    with pytest.raises(E.ColorError):
        Tween("#000000", "not-a-colour", 1)


# ------------------------------------------------------------------- timelines
def test_timeline_sequence_together_wait_and_call():
    log = []
    a = Tween(0, 10, 1, "linear")
    b = Tween(0, 1, 0.5, "linear")
    c = Tween(0, 4, 1, "linear")
    tl = Timeline().add(a).add(b, together=True).wait(0.5).call(lambda: log.append("hi")).add(c)
    assert tl.duration == 2.5
    tl.seek(0.5)
    assert a.value == 5 and b.value == 1 and c.value == 0 and log == []
    tl.seek(1.5)
    assert log == ["hi"]
    tl.update(0.5)
    assert c.value == 2
    tl.seek(5)
    assert tl.done and c.value == 4 and log == ["hi"]


def test_timeline_repeats_rearm_callbacks():
    log = []
    tl = Timeline(repeat=2).add(Tween(0, 1, 1, "linear")).call(lambda: log.append(1))
    for _ in range(40):
        tl.update(0.1)
    assert log == [1, 1, 1] and tl.done


def test_timeline_rejects_forever_items():
    with pytest.raises(E.HearthValueError):
        Timeline().add(Tween(0, 1, 1, repeat=-1))
    with pytest.raises(E.HearthTypeError):
        Timeline().add("tween")


# -------------------------------------------------------------------- animator
def test_animator_attributes_dicts_and_replacement():
    class Box:
        x = 0.0
        colour = "#000000"
    box, d = Box(), {"alpha": 0.0}
    anim = Animator()
    anim.to(box, "x", 10, 1.0, "linear")
    anim.to(box, "colour", "#ffffff", 1.0, "linear")
    anim.to(d, "alpha", 1.0, 0.5, "linear")
    anim.update(0.5)
    assert box.x == 5 and box.colour != "#000000" and d["alpha"] == 1.0
    anim.to(box, "x", 0, 1.0, "linear")          # replaces the running x tween
    anim.update(1.0)
    assert box.x == 0 and not anim.busy
    with pytest.raises(E.HearthValueError):
        anim.to(box, "nope", 1, 1)


def test_frames_loop_pingpong_once():
    f = Frames("abcd", fps=1)
    assert [f.at(t) for t in range(6)] == list("abcdab")
    p = Frames("abc", fps=1, pingpong=True)
    assert [p.at(t) for t in range(6)] == list("abcbab")
    once = Frames("abc", fps=1, loop=False)
    assert once.at(99) == "c"
    with pytest.raises(E.HearthValueError):
        Frames([], fps=1)


# ---------------------------------------------------------------------- colour
def test_colour_helpers():
    assert lerp_color("#000000", "#ff0000", 0.5) in ("#800000", "#7f0000")
    g = Gradient("#000000", "#ffffff")
    assert g.at(0) == "#000000" and g.at(1) == "#ffffff" and g.at(2) == "#ffffff"
    assert len(g.colors(5)) == 5 and g.colors(0) == []
    assert g.cycle(1.5) == g.at(0.5)
    stops = Gradient((0.0, "red"), (0.2, "green"), (1.0, "blue"))
    assert stops.at(0.2) == lerp_color("green", "green", 0)
    assert pulse("#000000", "#ffffff", 0.0) == "#000000" and pulse("#000000", "#ffffff", 0.5) == "#ffffff"
    with pytest.raises(E.HearthValueError):
        Gradient()
    with pytest.raises(E.HearthValueError):
        Gradient((1.5, "red"))


# ----------------------------------------------------------------- text effects
def test_typewriter_and_scramble():
    assert typewriter("hello", 0.1, cps=20, cursor="") == "he"
    assert typewriter("hello", 99, cps=20) == "hello"            # cursor gone when done
    assert scramble("Ember", 5) == "Ember"
    mid = scramble("Ember glow", 0.3, duration=1.0, seed=3)
    assert len(mid) == len("Ember glow") and mid[5] == " " and mid != "Ember glow"
    assert scramble("abc", 0.2, seed=1) == scramble("abc", 0.2, seed=1)   # reproducible
    with pytest.raises(E.HearthValueError):
        typewriter("x", 1, cps=0)


def test_draw_gradient_and_wave():
    s = Surface(Buffer(20, 5))
    end = draw_gradient(s, 1, 1, "shimmer", Gradient("#ff0000", "#0000ff"), offset=0.3)
    assert end == 8 and s.buffer.text().splitlines()[1].strip() == "shimmer"
    draw_wave(s, 2, 3, "wave", t=0.4, height=1)
    assert sorted("".join(s.buffer.text().splitlines()[2:5]).replace(" ", "")) == sorted("wave")


# -------------------------------------------------------------------- particles
def test_particles_emit_move_age_and_draw():
    p = Particles(rate=50, life=(0.5, 0.5), speed=(4, 4), angle=(0, 0), seed=1)
    p.x, p.y = 5, 5
    p.update(0.2)
    assert p.alive == 10 and all(q.x > 5 for q in p.particles)
    p.active = False
    p.update(0.25)
    p.update(0.25)
    assert p.alive == 0
    p.burst(20, 3, 3)
    s = Surface(Buffer(12, 8))
    p.draw(s)
    assert s.buffer.text().strip()
    for bad in (dict(rate=-1), dict(life=(2, 1)), dict(glyphs="")):
        with pytest.raises(E.HearthValueError):
            Particles(**bad)


def test_particles_cap_and_huge_dt():
    p = Particles(rate=10_000, max_particles=100, seed=2)
    p.update(5.0)                                 # a big hitch: capped, nothing flies off to infinity
    assert p.alive <= 100 and all(math.isfinite(q.x) and abs(q.x) < 100 for q in p.particles)


# ------------------------------------------------------------------ transitions
class Solid(Scene):
    def __init__(self, ch):
        self.ch = ch

    def draw(self, s):
        s.fill(self.ch, "on #203040")

    def handle(self, ev):
        return isinstance(ev, Key)


@pytest.mark.parametrize("kind", TRANSITIONS)
def test_every_transition_reaches_the_new_scene(kind):
    a, b = Solid("A"), Solid("B")
    app = App(a, headless=(20, 6))
    app.step()
    transition(app, b, kind, duration=0.3)
    mid = app.step(dt=0.15)
    assert ("A" in mid or "B" in mid) or kind == "fade"
    app.step(dt=0.1, frames=4)
    assert app.scene is b and "B" in app.snapshot() and "A" not in app.snapshot()
    assert app.stack == [a, b]


def test_transition_replace_and_errors():
    a, b = Solid("A"), Solid("B")
    app = App(a, headless=(10, 4))
    app.step()
    exits = []
    a.on_exit = lambda: exits.append("A")
    transition(app, b, "dissolve", 0.2, replace=True)
    app.feed("x")                      # ignored mid-transition
    app.step(dt=0.1, frames=3)
    assert app.stack == [b] and exits == ["A"]
    assert app.running                 # replacing the only scene mustn't end the app
    with pytest.raises(E.HearthValueError) as info:
        transition(app, Solid("C"), "fadee")
    assert "fade" in str(info.value)
    with pytest.raises(E.HearthTypeError):
        transition(app, "scene")


def test_app_push_and_replace_take_a_transition():
    a, b, c = Solid("A"), Solid("B"), Solid("C")
    app = App(a, headless=(10, 4))
    app.step()
    app.push(b, transition="slide_left", duration=0.2)
    app.step(dt=0.1, frames=3)
    assert app.stack == [a, b]
    app.replace(c, transition="wipe", duration=0.2)
    app.step(dt=0.1, frames=3)
    assert app.stack == [a, c]


def test_a_transition_started_during_another_lands_both():
    a, b, c = Solid("A"), Solid("B"), Solid("C")
    app = App(a, headless=(10, 4))
    app.step()
    app.push(b, transition="fade", duration=1.0)
    app.step(dt=0.1)
    app.replace(c, transition="wipe", duration=0.2)
    app.step(dt=0.1, frames=4)
    assert app.stack == [a, c]
