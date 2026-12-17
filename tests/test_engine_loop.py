"""The fixed-timestep loop: steady steps whatever the frame rate, blending between them,
input on step boundaries, pausing, slow motion, and recordings that come out the same."""
from __future__ import annotations

import pytest

from hearthglyph.engine import FixedStep, GameScene, Smooth
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from hearthglyph.term.keys import Key
from hearthglyph.term.record import record_script


# ------------------------------------------------------------------------------ FixedStep
def test_frames_become_whole_steps_and_the_rest_carries_over():
    clock = FixedStep(rate=60)
    assert clock.dt == pytest.approx(1 / 60)
    assert list(clock.steps(1 / 30)) == [0, 1]              # 1/30 s is exactly two steps, not 1.9999
    assert clock.tick == 2 and clock.alpha == pytest.approx(0, abs=1e-6)
    assert list(clock.steps(0.025)) == [2]                  # 1.5 steps: one now, half waiting
    assert clock.alpha == pytest.approx(0.5)
    assert list(clock.steps(0.01)) == [3]                   # the waiting half plus 0.6 makes 1.1
    assert clock.alpha == pytest.approx(0.1)
    assert clock.time == pytest.approx(4 / 60)


def test_a_steady_rate_whatever_the_frame_rate():
    for fps in (7, 20, 30, 45, 60, 144, 240):
        clock = FixedStep(rate=50)
        for _ in range(fps * 3):                             # three seconds of frames
            list(clock.steps(1 / fps))
        assert clock.tick == 150, fps


def test_slow_frames_drop_time_instead_of_piling_up():
    clock = FixedStep(rate=60, max_steps=5)
    assert clock.run(1.0, lambda dt: None) == 5
    assert clock.tick == 5
    assert clock.dropped == pytest.approx(1.0 - 5 / 60, abs=1e-6)
    assert 0 <= clock.alpha < 1


def test_run_calls_the_step_with_the_fixed_dt_and_break_keeps_the_rest():
    clock = FixedStep(rate=10)
    seen = []
    assert clock.run(0.35, seen.append) == 3
    assert seen == [0.1] * 3
    for tick in clock.steps(0.3):                           # 0.05 waiting + 0.3: three due
        break
    assert tick == 3 and clock.tick == 3                    # the one not finished runs next frame
    assert list(clock.steps(0)) == [3, 4, 5]
    clock.reset()
    assert (clock.tick, clock.carry, clock.dropped) == (0, 0.0, 0.0)
    assert "rate=10" in repr(clock)


@pytest.mark.parametrize("kw", [{"rate": 0}, {"rate": 2000}, {"rate": True}, {"rate": "60"},
                                {"max_steps": 0}, {"max_steps": 2.5}])
def test_bad_settings_are_refused(kw):
    with pytest.raises(HearthValueError):
        FixedStep(**kw)


@pytest.mark.parametrize("elapsed", [-0.1, float("nan"), "1", None])
def test_bad_elapsed_times_are_refused(elapsed):
    with pytest.raises(HearthValueError):
        list(FixedStep().steps(elapsed))


# ------------------------------------------------------------------------------ Smooth
def test_smooth_blends_between_the_last_two_steps():
    pos = Smooth(0.0, 10.0)
    pos.save()
    pos.set(4.0, 12.0)
    assert pos.prev == (0.0, 10.0) and pos.value == (4.0, 12.0)
    assert pos.at(0.0) == (0.0, 10.0) and pos.at(1.0) == (4.0, 12.0)
    assert pos.at(0.25) == (1.0, 10.5)
    assert pos.at(5) == (4.0, 12.0)                          # clamped
    pos.save()
    pos.move(1, -2)
    assert pos.value == (5.0, 10.0) and (pos.x, pos.y) == (5.0, 10.0)
    pos.jump(40, 3)
    assert pos.at(0.5) == (40.0, 3.0)                        # a teleport doesn't slide


def test_smooth_one_number_and_errors():
    h = Smooth(1)
    h.save()
    h.set(3)
    assert h.value == 3.0 and h.at(0.5) == 2.0 and repr(h) == "Smooth(3)"
    assert Smooth((1, 2)).value == (1.0, 2.0)                # a tuple works too
    with pytest.raises(HearthValueError):
        h.y
    with pytest.raises(HearthValueError):
        h.set(1, 2)                                          # holds one number
    with pytest.raises(HearthValueError):
        Smooth()
    with pytest.raises(HearthValueError):
        Smooth("a")


# ------------------------------------------------------------------------------ GameScene
class Faller(GameScene):
    """A ball falling and bouncing, steered left and right by keys held back to step boundaries."""

    rate = 60

    def __init__(self):
        self.pos = self.smooth(10.0, 0.0)
        self.vy = 0.0
        self.log: list[tuple[int, str]] = []

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("left", "right"):
            self.defer(ev)
            return True
        return False

    def on_input(self, ev):
        self.log.append((self.tick, str(ev)))
        self.pos.move(-1 if ev == "left" else 1, 0)

    def fixed_update(self, dt):
        self.vy += 40 * dt
        x, y = self.pos.value
        y += self.vy * dt
        if y > 10:
            y, self.vy = 20 - y, -self.vy * 0.8
        self.pos.set(x, y)

    def draw(self, s):
        x, y = self.pos.at(self.alpha)
        s.text(round(x), round(y), "o")


def _run(fps: int, seconds: float) -> Faller:
    scene = Faller()
    app = App(scene, headless=(30, 14), fps=fps)
    for _ in range(round(seconds * fps)):
        app.step()
    return scene


def test_the_same_game_at_any_frame_rate():
    runs = [_run(fps, 3) for fps in (10, 20, 30, 60, 120)]
    assert {r.tick for r in runs} == {180}
    assert len({r.pos.value for r in runs}) == 1             # exactly equal, not just close
    assert len({r.vy for r in runs}) == 1


def test_drawing_blends_between_steps():
    scene = Faller()
    app = App(scene, headless=(30, 14), fps=40)              # 1.5 steps a frame
    app.step()
    assert scene.tick == 1 and scene.alpha == pytest.approx(0.5)
    x, y = scene.pos.at(scene.alpha)
    assert scene.pos.prev[1] < y < scene.pos.value[1]
    assert scene.animated


def test_input_lands_on_the_next_step():
    scene = Faller()
    app = App(scene, headless=(30, 14), fps=60)
    app.step(frames=5)
    app.feed("right", "right", "x")
    app.step()
    assert scene.log == [(5, "right"), (5, "right")]
    assert scene.pos.x == 12.0
    app.feed("left")
    app.step(dt=0.001)                                      # no step due yet: the key waits
    assert len(scene.log) == 2
    app.step(dt=1 / 60)
    assert scene.log[-1] == (6, "left")


def test_pause_step_once_and_slow_motion():
    scene = Faller()
    app = App(scene, headless=(30, 14), fps=30)
    app.step(frames=3)
    assert scene.tick == 6 and scene.game_time == pytest.approx(0.1)
    scene.paused = True
    app.step(frames=10)
    assert scene.tick == 6 and scene.paused
    scene.step_once()
    assert scene.tick == 7 and scene.paused
    scene.paused = False
    app.speed = 0.5
    app.step(frames=4)                                      # 4/30 s at half speed: 4 steps
    assert scene.tick == 11


def test_forget_stops_saving_and_state_needs_no_super_init():
    scene = Faller()
    extra = scene.smooth(1.0)
    scene.forget(extra)
    scene.forget(extra)                                     # twice is fine
    extra.set(5.0)
    App(scene, headless=(10, 5)).step()
    assert extra.prev == 1.0                                 # not saved any more
    assert isinstance(scene.loop, FixedStep) and scene.loop.rate == 60


def test_slow_frames_in_a_scene_stay_bounded():
    class Slow(GameScene):
        rate = 120
        max_steps = 3

        def __init__(self):
            self.steps = 0

        def fixed_update(self, dt):
            self.steps += 1

    scene = Slow()
    App(scene, headless=(10, 5)).step(dt=0.25)
    assert scene.steps == 3 and scene.loop.dropped > 0.2


def test_recordings_of_a_game_come_out_the_same(tmp_path):
    casts = []
    for name in ("a", "b"):
        path = tmp_path / f"{name}.cast"
        record_script(Faller(), path, "wait:0.5 right wait:0.3 left left wait:0.5", size=(30, 14))
        casts.append(path.read_text(encoding="utf-8").splitlines()[1:])   # the header has the date
    assert casts[0] == casts[1] and len(casts[0]) > 10
