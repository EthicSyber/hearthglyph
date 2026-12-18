"""Cameras: the deadzone, easing, look-ahead, bounds, pans, shake, screen and world points;
parallax layers; split screen; and every example in docs/ENGINE.md, played."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from hearthglyph.engine import Body, Box, Camera, Layer, Position, Velocity, World, draw_layers, split
from hearthglyph.errors import HearthValueError, StateError
from hearthglyph.term import App, Scene, motion

DT = 1 / 60


def hero_world(x=10.0, y=10.0):
    w = World()
    return w, w.spawn(Position(x, y), Box(1, 2), Velocity())


def steps(cam, n=1):
    for _ in range(n):
        cam.update(DT)


# ------------------------------------------------------------------------------- following
def test_the_deadzone_lets_the_target_roam():
    w, hero = hero_world()
    cam = Camera(hero, deadzone=(10, 4), view=(40, 12), smoothing=0)
    steps(cam)                                                  # snaps on the first update
    assert (cam.x, cam.y) == (-9.5, 5.0)                        # hero's centre in the middle
    hero[Position].x += 4                                       # still inside the deadzone
    steps(cam)
    assert cam.x == -9.5
    hero[Position].x += 4                                       # 3 past its right edge
    steps(cam)
    assert cam.x == pytest.approx(-6.5)
    assert cam.to_screen(18.5, 11) == (25, 6)                   # sits on the deadzone's edge


def test_easing_and_look_ahead():
    w, hero = hero_world()
    cam = Camera(hero, view=(40, 12), smoothing=0.2)
    steps(cam)
    hero[Position].x += 20
    steps(cam)
    assert -9.5 < cam.x < 0                                     # on its way, not there
    steps(cam, 60)
    assert cam.x == pytest.approx(10.5)                         # arrives (and settles exactly)
    ahead = Camera(hero, view=(40, 12), smoothing=0, lookahead=0.5)
    hero[Velocity].dx = 10
    steps(ahead)
    assert ahead.x == pytest.approx(cam.x + 5)                  # half a second ahead


def test_bounds_keep_the_edges_in_and_small_levels_centred():
    w, hero = hero_world(2, 2)
    cam = Camera(hero, view=(40, 12), smoothing=0, bounds=(0, 0, 100, 30))
    steps(cam)
    assert (cam.x, cam.y) == (0, 0)
    hero[Position].jump(99, 29)
    steps(cam)
    assert (cam.x, cam.y) == (60, 18)
    small = Camera(hero, view=(40, 12), bounds=(0, 0, 20, 8))
    steps(small)
    assert (small.x, small.y) == (-10, -2)                      # the level sits in the middle
    from hearthglyph.engine import Tiles
    assert Camera.bounds_of(Tiles(["#" * 30] * 5, size=(2, 1))) == (0, 0, 60, 5)


def test_targets_of_every_kind_and_switching():
    point = Position(50, 50)
    cam = Camera(point, view=(10, 10), smoothing=0)
    steps(cam)
    assert (cam.x, cam.y) == (45, 45)
    cam.follow(lambda: (0, 0), snap=True)
    assert (cam.x, cam.y) == (-5, -5)
    cam.follow((100, 20))
    steps(cam)
    assert (cam.x, cam.y) == (95, 15)
    cam.follow(None)
    steps(cam)
    assert (cam.x, cam.y) == (95, 15)                           # stays put
    w, hero = hero_world()
    cam.follow(hero, snap=True)
    hero.destroy()
    steps(cam)                                                  # a target that's gone: stay put
    cam.look_at(0, 0)
    assert (cam.x, cam.y) == (-5, -5) and (cam.px, cam.py) == (-5, -5)


def test_drawing_origin_blends_rounds_and_follows_resizes():
    w, hero = hero_world()
    cam = Camera(hero, view=(40, 12), smoothing=0)
    steps(cam)
    hero[Position].x += 30
    steps(cam)
    assert cam.origin(0.0) == (-9, 5) and cam.origin(1.0) == (21, 5)   # -9.5 rounds up, as cells do
    assert cam.origin(0.5) == (6, 5)
    assert cam.to_world(0, 0) == (21, 5)
    assert cam.sees(21, 5) and not cam.sees(70, 5) and cam.sees(70, 5, margin=10)
    assert cam.area == (20.5, 5.0, 40.0, 12.0)

    class View(Scene):
        def draw(self, s):
            self.o = cam.origin(1.0, s)
    v = View()
    App(v, headless=(20, 6)).step()
    assert cam.view == (20, 6) and "20×6" in repr(cam)


def test_settings_are_checked():
    for bad in (dict(deadzone=(-1, 0)), dict(deadzone=5), dict(smoothing=-1), dict(lookahead=True),
                dict(bounds=(0, 0, -1, 5)), dict(bounds="all")):
        with pytest.raises(HearthValueError):
            Camera(**bad)


# --------------------------------------------------------------------------- pans and shake
def test_pans_glide_hold_and_hand_back():
    w, hero = hero_world()
    cam = Camera(hero, view=(20, 10), smoothing=0)
    steps(cam)
    done = []
    cam.pan_to(100, 5, 1.0, on_done=lambda: done.append(1))
    steps(cam, 30)
    assert cam.panning and 0 < cam.x < 90 and not done
    steps(cam, 31)
    assert cam.x == pytest.approx(90) and done == [1] and cam.panning      # holding there
    steps(cam, 30)
    assert cam.x == pytest.approx(90)
    cam.release()
    steps(cam)
    assert cam.x == pytest.approx(0.5) and not cam.panning
    gate = w.spawn(Position(40, 4))
    cam.pan_to_entity(gate, 0.5, then="follow")
    steps(cam, 31)                                              # 30 steps of 1/60 fall a hair short
    assert not cam.panning
    steps(cam)
    assert not cam.panning and cam.x == pytest.approx(0.5)                # straight back to the hero
    cam.pan_to(0, 0, 0)
    steps(cam)
    assert cam.x == -10 and cam.panning
    with pytest.raises(HearthValueError):
        cam.pan_to(0, 0, then="wander")
    with pytest.raises(HearthValueError):
        cam.pan_to(0, 0, -1)
    with pytest.raises(StateError):
        cam.pan_to_entity(w.spawn())


def test_shake_moves_the_view_and_dies_away():
    w, hero = hero_world()
    cam = Camera(hero, view=(20, 10), smoothing=0)
    steps(cam)
    still = cam.origin()
    cam.shake(1.0)
    seen = set()
    for _ in range(20):
        steps(cam)
        seen.add(cam.origin())
    assert len(seen) > 1
    steps(cam, 120)
    assert cam.origin() == still
    motion.set_reduce_motion(True)
    try:
        cam.shake(1.0)
        steps(cam)
        assert cam.origin() == still
    finally:
        motion.set_reduce_motion(False)


# --------------------------------------------------------------------------- layers, split
def _draw(fn, size=(12, 4)) -> list[str]:
    class View(Scene):
        def draw(self, s):
            fn(s)
    return App(View(), headless=size).step().split("\n")


def test_parallax_layers_move_slower_and_repeat():
    hills = Layer(["/\\  "], factor=0.5, at=(0, 2))
    assert _draw(lambda s: hills.draw(s, (0, 0)))[2] == "/\\  /\\  /\\"
    assert _draw(lambda s: hills.draw(s, (2, 0)))[2] == "\\  /\\  /\\  /"     # camera 2, hills 1
    moved = _draw(lambda s: hills.draw(s, (4, 0)))[2]           # the camera moves 4, the hills 2
    assert moved.startswith("  /\\")
    sky = Layer(["*"], factor=0, repeat="both")
    assert _draw(lambda s: sky.draw(s, (99, 99)))[3] == "*" * 12
    once = Layer(["ab", "cd"], style={"a": "#ff0000"}, factor=(1, 1), repeat=False, at=(3, 1))
    rows = _draw(lambda s: draw_layers(s, [sky, once], (1, 0)))
    assert rows[1][2:4] == "ab" and rows[2][2:4] == "cd" and rows[0] == "*" * 12
    for bad in (lambda: Layer([]), lambda: Layer([""]), lambda: Layer(["x"], repeat="sideways")):
        with pytest.raises(HearthValueError):
            bad()


def test_split_screen():
    views = []

    def cut(s):
        views.extend(split(s))
    rows = _draw(cut, (21, 3))
    a, b = views
    assert (a.width, b.width, a.height) == (10, 10, 3) and rows[0][10] == "│"
    views.clear()
    _draw(lambda s: views.extend(split(s, 3, across=False, gap=0)), (10, 8))
    assert [v.height for v in views] == [3, 3, 2]
    views.clear()
    rows = _draw(lambda s: views.extend(split(s, 2, across=False)), (10, 7))
    assert rows[3] == "─" * 10 and [v.height for v in views] == [3, 3]
    for bad in (dict(parts=0), dict(parts=9), dict(gap=-1)):
        with pytest.raises(Exception, match="parts must|gap can't"):
            _draw(lambda s: split(s, **bad))
    with pytest.raises(Exception, match="won't split"):
        _draw(lambda s: split(s, 5), (6, 2))


def test_two_cameras_in_split_screen_follow_their_own_heroes():
    w = World()
    one = w.spawn(Position(5, 2))
    two = w.spawn(Position(95, 2))
    from hearthglyph.engine import Sprite
    one.add(Sprite("1"))
    two.add(Sprite("2"))
    cams = [Camera(one, smoothing=0), Camera(two, smoothing=0)]

    def draw(s):
        for view, cam in zip(split(s), cams):
            cam.update(DT)
            w.draw(view, 1.0, origin=cam.origin(1.0, view))
    rows = _draw(draw, (21, 5))
    left, right = rows[2][:10], rows[2][11:]
    assert "1" in left and "2" in right and "2" not in left


# ---------------------------------------------------------------------- the guide's examples
ENGINE_MD = Path(__file__).resolve().parent.parent / "docs" / "ENGINE.md"


def _examples() -> list[str]:
    return re.findall(r"```python\n(.*?)```", ENGINE_MD.read_text(encoding="utf-8"), re.S)


def test_every_example_in_the_engine_guide_runs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                                 # some write files
    ran = 0
    for code in _examples():
        if code.startswith("def ") or "seconds_since_last_frame" in code or code.startswith("world.add_system") \
                or ("self." in code and "class " not in code):
            continue                                            # fragments of a class, not programs
        code = re.sub(r"^App\(.*\)\.run\(\)$", "", code, flags=re.M)
        exec(compile(code, "ENGINE.md", "exec"), {})
        ran += 1
    assert ran >= 5


def _scene(name: str):
    code = next(c for c in _examples() if f"class {name}" in c)
    ns: dict = {}
    exec(compile(code, "ENGINE.md", "exec"), ns)
    return ns[name]()


@pytest.mark.parametrize("releases", [True, False])
def test_the_guides_level_plays_through(releases):
    scene = _scene("Level")
    app = App(scene, headless=(40, 8), fps=30)
    if releases:
        app.term.feed("\x1b[?27u\x1b[1;1:1C")
    for i in range(150):
        if not releases and i % 2 == 0:
            app.feed("right")
        if i in (40, 70):
            app.term.feed("\x1b[1;1:1A") if releases else app.feed("up")
        if releases and i in (48, 78):
            app.term.feed("\x1b[1;1:3A")
        app.step()
    assert scene.hero[Position].x == 38 and scene.world.count("coin") == 0
    assert "@" in app.snapshot()


def test_the_guides_scroller_pans_to_the_door_and_reaches_the_end():
    scene = _scene("Scroller")
    app = App(scene, headless=(60, 12), fps=30)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")
    panned, unseen = False, 0
    for i in range(560):
        if i in (84, 245):
            app.term.feed("\x1b[1;1:1A")
        if i in (95, 256):
            app.term.feed("\x1b[1;1:3A")
        app.step()
        panned = panned or scene.camera.panning
        if "@" not in app.snapshot() and not scene.camera.panning:
            unseen += 1                                         # easing back from the door
    assert unseen < 15 and panned and scene.world.count("key") == 0 and scene.hero[Position].x == 198
    assert "/\\" in app.snapshot() and "~~" in app.snapshot()


def test_a_running_jump_carries_on_without_key_releases():
    scene = _scene("Level")
    app = App(scene, headless=(40, 8), fps=30)
    for i in range(30):                                         # run right: the key repeats
        if i % 3 == 0:
            app.feed("right")
        app.step()
    x0 = scene.hero[Position].x
    app.feed("up")                                              # jump; right goes quiet
    for _ in range(15):                                         # half a second in the air
        app.step()
    assert scene.hero[Position].x >= x0 + 3.5                   # still running forwards
    assert not scene.hero[Body].on_ground or scene.hero[Position].y < 4
