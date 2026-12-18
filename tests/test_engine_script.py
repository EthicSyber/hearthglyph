"""Scripted sequences: waiting, events, timers, walking and gliding, speech, camera pans, clips,
running things together, sub-scripts, cancelling, pausing with the game, and the event bus."""
from __future__ import annotations

import pytest

from hearthglyph.engine import (Animation, Body, Box, Bus, Camera, Command, Director, GameScene, Physics, Position,
                                Solid, Sprite, Tiles, World, call, emit, move_to, next_step, pan_to, play, race,
                                say, together, wait, wait_for, wait_until, walk_to)
from hearthglyph.engine.sample import kindle
from hearthglyph.errors import HearthValueError, StateError
from hearthglyph.term import App, Scene

DT = 1 / 60


def run(d, seconds, world=None):
    for _ in range(round(seconds / DT)):
        (world.step if world is not None else d.step)(DT)


# ------------------------------------------------------------------------------------ bus
def test_the_bus_calls_handlers_in_order():
    bus = Bus()
    got = []
    off = bus.on("coin", lambda value: got.append(("a", value)))
    bus.on("coin", lambda value: got.append(("b", value)))
    bus.once("coin", lambda value: got.append(("once", value)))
    bus.on("*", lambda name, data: got.append(("*", name, data)))
    assert bus.emit("coin", value=5) == 4
    assert got == [("a", 5), ("b", 5), ("once", 5), ("*", "coin", {"value": 5})]
    off()
    got.clear()
    bus.emit("coin", value=1)
    assert got == [("b", 1), ("*", "coin", {"value": 1})] and bus.handlers("coin") == 1
    assert not bus.off("coin", print)
    bus.post("later", n=1)
    got.clear()
    assert got == [] and bus.flush() == 1 and got == [("*", "later", {"n": 1})]

    def chain(name, data):
        if name == "a":
            bus.post("b")
    bus.on("*", chain)
    bus.post("a")
    assert bus.flush() == 2                                    # posted while flushing: delivered too
    with pytest.raises(HearthValueError):
        bus.on("", print)
    with pytest.raises(HearthValueError):
        bus.on("x", 5)


# -------------------------------------------------------------------------------- waiting
def test_waiting_in_every_way():
    d = Director()
    log = []

    def script(d):
        log.append(("start", round(d.time, 3)))
        yield wait(0.5)
        log.append(("waited", round(d.time, 3)))
        yield 0.25                                             # seconds work too
        log.append(("number", round(d.time, 3)))
        yield None                                             # the next step
        yield next_step()
        log.append(("steps", round(d.time, 3)))
        got = yield wait_until(lambda: d.time >= 1.0 and "late")
        log.append(("until", got))
        missed = yield wait_until(lambda: False, timeout=0.1)
        log.append(("timeout", missed))
        data = yield wait_for("door", where=lambda **k: k.get("open"))
        log.append(("event", data))
        none = yield wait_for("never", timeout=0.2)
        log.append(("event timeout", none))
        result = yield call(lambda a, b=0: a + b, 2, b=3)
        log.append(("call", result))
        heard = yield emit("ping")
        log.append(("emit", heard))
        return "end"

    task = d.start(script, name="test")
    d.events.on("ping", lambda: None)
    run(d, 1.25)
    d.events.emit("door", open=False)                          # not the one it waits for
    d.events.emit("door", open=True)
    run(d, 0.3)
    assert log == [("start", round(DT, 3)), ("waited", 0.5), ("number", 0.75), ("steps", 0.783), ("until", "late"),
                   ("timeout", None), ("event", {"open": True}), ("event timeout", None), ("call", 5), ("emit", 1)]
    assert task.done and task.result == "end" and not d.running("test") and d.tasks == []
    assert "done" in repr(task) and d.events.handlers("door") == 0     # waiting stopped listening


def test_bad_yields_and_scripts():
    d = Director()
    for bad in (True, "soon", [1]):
        def s(d, bad=bad):
            yield bad
        d.start(s)
        with pytest.raises(HearthValueError):
            d.step(DT)
        d.stop_all()

    def forever(d):
        while True:
            yield call(lambda: None)                           # never waits
    d.start(forever)
    with pytest.raises(StateError):
        d.step(DT)
    d.stop_all()
    for bad in (lambda: d.start(print), lambda: d.start((x for x in ()), 1), lambda: wait(-1),
                lambda: wait_until(5), lambda: call(5), lambda: d.every(0, print),
                lambda: together(), lambda: say(5), lambda: say("x", cps=0)):
        with pytest.raises(HearthValueError):
            bad()


def test_timers_on_game_time():
    d = Director()
    ticks, once = [], []
    d.every(0.5, lambda: ticks.append(round(d.time, 2)), times=3)
    d.after(0.3, lambda: once.append(round(d.time, 2)))
    forever = d.every(1.0, lambda: None, name="clock")
    run(d, 2.0)
    assert ticks == [0.5, 1.0, 1.5] and once == [0.3]
    assert d.running("clock") and d.running() and d.stop("clock") == 1 and not d.running("clock")
    assert forever.cancelled


# ------------------------------------------------------------------------- sub-scripts
def test_sub_scripts_together_race_and_joining():
    d = Director()
    log = []

    def part(n):
        yield wait(n)
        log.append(n)
        return n * 10

    def main(d):
        got = yield part(0.2)                                  # run to its end, get its value
        both = yield together(part(0.3), wait(0.1))
        first = yield race(part(1.0), part(0.2))
        other = d.start(part(0.1))
        joined = yield other
        return got, both, first, joined

    t = d.start(main)
    run(d, 2.0)
    assert t.result == (2.0, [3.0, None], [None, 2.0], 1.0) and log == [0.2, 0.3, 0.2, 0.1]
    assert 1.0 not in log                                      # the loser of the race was stopped


def test_cancelling_and_pausing():
    d = Director()
    w = World()
    d.world = w
    talker = w.spawn(Position(0, 0))
    seen = []

    def talk(d):
        try:
            yield say("hello", who=talker)
        finally:
            seen.append("closed")

    t = d.start(talk)
    d.step(DT)
    assert d.talking and len(d.speech) == 1
    t.paused = True
    run(d, 1.0)
    assert d.speech[0].t == pytest.approx(DT) and "paused" in repr(t)
    t.cancel()
    t.cancel()
    assert not d.talking and seen == ["closed"] and t.cancelled and "cancelled" in repr(t)
    d.start(talk)
    d.step(DT)
    d.stop_all()
    assert d.tasks == [] and d.speech == []


# ------------------------------------------------------------------------- in the world
def level():
    w = World()
    Physics(Tiles([" " * 40] * 5 + ["#" * 40])).attach(w)
    d = Director().attach(w)
    return w, d


def test_walking_under_physics_and_gliding_through_things():
    w, d = level()
    hero = w.spawn(Position(2, 2), Box(4, 3), Body(), kindle())
    states = set()
    w.add_system(lambda world, dt: states.add(hero[Animation].state), order=95)
    got = []

    def go(d):
        got.append((yield walk_to(hero, 12.5)))
        w.spawn(Position(20, 3), Box(1, 2), Sprite("#"), Solid())
        got.append((yield walk_to(hero, 30)))                  # a wall in the way
        yield move_to(hero, 30, -3, seconds=0.5)               # a glide straight through it
        got.append(tuple(hero[Position]))

    d.start(go)
    run(d, 6.0, w)
    assert got[0] is True and got[1] is False and got[2] == (30.0, -3.0)
    assert {"run", "idle"} <= states                           # walking animated like the player
    with pytest.raises(HearthValueError):
        move_to(hero, 0, 0)
    with pytest.raises(HearthValueError):
        walk_to(hero, 0, speed=0)


def test_move_to_at_a_speed_exactly():
    d = Director()
    w = World(systems=False)
    thing = w.spawn(Position(0, 0))

    def go(d):
        yield move_to(thing, 3, 4, speed=5)                    # 5 units at 5 a second
    d.start(go)
    run(d, 0.5)
    assert thing[Position].x == pytest.approx(1.5, abs=0.1)
    run(d, 0.6)
    assert tuple(thing[Position]) == (3.0, 4.0)


def test_a_thing_destroyed_mid_move_ends_its_commands():
    d = Director()
    w = World(systems=False)
    bat, walker, ghost = w.spawn(Position(0, 0)), w.spawn(Position(0, 0)), w.spawn(Position(0, 0), kindle())
    seen = []

    def fly(d):
        yield move_to(bat, 10, 0, seconds=1)
        seen.append("flown")

    def walk(d):
        seen.append((yield walk_to(walker, 10)))

    def fade(d):
        yield play(ghost, "attack")
        seen.append("played")
    d.start(fly), d.start(walk), d.start(fade)
    run(d, 0.2)
    bat.destroy(), walker.destroy(), ghost.destroy()
    w.step(0)                                                  # the destroyed are cleared away
    run(d, 0.1)
    assert sorted(map(str, seen)) == ["False", "flown", "played"] and not d.running()
    d.start(fly)                                               # and one that starts on a gone thing
    run(d, 0.1)
    assert seen[-1] == "flown"


def test_speech_advances_on_a_key_or_by_itself():
    w, d = level()
    warden = w.spawn(Position(10, 2), Box(1, 3), Sprite("W"))
    order = []

    def talk(d):
        yield say("Halt! Who goes there?", who=warden)
        order.append("first")
        yield say("Pass.", seconds=0.5)
        order.append("second")

    d.start(talk)
    run(d, 0.1, w)
    assert d.speech[0].shown().startswith("Hal") and not d.speech[0].typed   # 40 characters a second
    assert d.advance() and d.speech[0].typed and order == []   # first press: all of it
    run(d, 2.0, w)
    assert order == []                                         # it waits for the key
    assert d.advance()
    run(d, 0.1, w)
    assert order == ["first"]
    run(d, 0.5, w)
    assert order == ["first", "second"] and not d.advance()


def test_speech_draws_bubbles_and_captions():
    w, d = level()
    warden = w.spawn(Position(10, 3), Box(1, 2), Sprite("W"))

    def talk(d):
        yield together(say("Who goes there?", who=warden), say("A wind blows."))
    d.start(talk)
    run(d, 1.0, w)

    class V(Scene):
        def draw(self, s):
            w.draw(s, 1.0)
            d.draw_speech(s)
    rows = App(V(), headless=(30, 10)).step().splitlines()
    assert "Who goes there?" in rows[1] and rows[2][10] == "▼" and rows[3][10] == "W"
    assert "A wind blows." in rows[8]


def test_pans_and_clips():
    w, d = level()
    hero = w.spawn(Position(2, 2), Box(4, 3), Body(), kindle())
    cam = Camera(hero, view=(20, 8), smoothing=0)
    w.add_system(lambda world, dt: cam.update(dt), order=95)
    log = []

    def show(d):
        yield pan_to(cam, 30, 3, 0.5)
        log.append(("panned", round(cam.x, 1), cam.panning))
        cam.release()
        yield play(hero, "attack")
        log.append(("swung", hero[Animation].state))
        yield play(hero[Animation], "hurt", wait=False)
        log.append(("hurt", hero[Animation].state))

    d.start(show)
    run(d, 2.0, w)
    assert log == [("panned", 20.0, True), ("swung", "idle"), ("hurt", "hurt")]


def test_a_boss_pattern_stops_with_the_game():
    class Arena(GameScene):
        def __init__(self):
            self.world = World()
            self.director = Director().attach(self.world)
            self.shots = []
            self.director.events.on("fire", lambda angle: self.shots.append((self.tick, angle)))
            self.director.start(self.pattern, name="boss")

        def pattern(self, d):
            while True:
                for angle in (0, 90, 180, 270):
                    d.events.emit("fire", angle=angle)
                    yield wait(0.1)
                yield wait(0.5)

        def fixed_update(self, dt):
            self.world.step(dt)

    a = Arena()
    app = App(a, headless=(10, 3), fps=30)
    app.step(frames=30)
    shots = list(a.shots)
    assert [s[1] for s in shots[:5]] == [0, 90, 180, 270, 0]
    a.paused = True
    app.step(frames=30)
    assert a.shots == shots                                    # paused with the game
    a.paused = False
    again = Arena()
    app2 = App(again, headless=(10, 3), fps=60)
    app2.step(frames=60)
    assert again.shots == shots                                # same steps, same shots, any frame rate


def test_commands_of_your_own():
    class Blink(Command):
        def __init__(self, times):
            self.times = times

        def update(self, director, dt):
            self.times -= 1
            self.result = self.times
            return self.times <= 0

    d = Director()
    out = []

    def s(d):
        out.append((yield Blink(3)))
    d.start(s)
    run(d, 0.1)
    assert out == [0] and repr(d) == "Director(0 scripts, 0 lines)"
    w = World()
    d.attach(w)
    d.attach(w)                                                # once only
    assert w.systems.count("director") == 1


def test_the_guides_gatehouse():
    import re
    from pathlib import Path
    md = Path(__file__).resolve().parent.parent / "docs" / "ENGINE.md"
    code = next(c for c in re.findall(r"```python\n(.*?)```", md.read_text(encoding="utf-8"), re.S)
                if "class Gatehouse" in c)
    ns: dict = {}
    exec(compile(code, "ENGINE.md", "exec"), ns)
    scene = ns["Gatehouse"]()
    app = App(scene, headless=(50, 10), fps=30)
    app.step(frames=100)                                       # walked in, and the line typed out
    assert "Halt! Who goes there?" in app.snapshot() and scene.director.running("cutscene")
    app.feed("right")
    app.step(frames=10)
    assert scene.hero[Position].x == 16                       # no control during the cutscene
    for i in range(300):
        if i % 40 == 0:
            app.feed("enter")
        app.step()
    assert not scene.director.running("cutscene") and scene.director.running("turret")
    assert not scene.gate.alive and scene.world.count("spark") > 0
