"""Time controls: slow motion that plays the same game, pausing that shows the latest step,
stepping one at a time, the keys and the note in the corner."""
from __future__ import annotations

import pytest

from hearthglyph.engine import SPEEDS, DevOverlay, GameScene, TimeControls
from hearthglyph.errors import HearthValueError, StateError
from hearthglyph.term import App


class Ball(GameScene):
    rate = 60

    def __init__(self):
        self.pos = self.smooth(0.0, 0.0)
        self.vy = 0.0

    def fixed_update(self, dt):
        self.vy += 30 * dt
        x, y = self.pos.value
        self.pos.set(x + 3 * dt, y + self.vy * dt)


def test_slow_motion_plays_the_same_game_more_slowly():
    fast, slow = Ball(), Ball()
    a = App(fast, headless=(10, 3), fps=30)
    b = App(slow, headless=(10, 3), fps=30)
    slow.time_scale = 0.25
    a.step(frames=30)                                          # one second
    b.step(frames=120)                                         # four seconds at a quarter speed
    assert fast.tick == slow.tick == 60 and fast.pos.value == slow.pos.value
    for bad in (0, -1, 17, True, "fast"):
        with pytest.raises(HearthValueError):
            slow.time_scale = bad


def test_paused_drawing_shows_the_latest_step_and_steps_go_one_at_a_time():
    ball = Ball()
    app = App(ball, headless=(10, 3), fps=40)                  # 1.5 steps a frame: mid-blend
    app.step()
    assert 0 < ball.alpha < 1
    ball.paused = True
    assert ball.alpha == 1.0 and ball.pos.at(ball.alpha) == ball.pos.value
    before = ball.tick
    ball.time_scale = 0.25
    ball.step_once()
    assert ball.tick == before + 1 and ball.paused and ball.time_scale == 0.25   # a whole step, still slowed


def test_the_keys_pause_step_and_change_speed():
    ball = Ball()
    app = App(ball, headless=(40, 3), fps=30)
    tc = TimeControls(ball).attach(app)
    app.step(frames=3)
    assert tc.label == "" and "paused" not in app.snapshot()
    app.feed("f5")
    app.step(frames=5)
    tick = ball.tick
    assert ball.paused and tc.label == f"⏸ paused · tick {tick}" and "⏸ paused" in app.snapshot()
    app.feed("f6", "f6", "f6")
    app.step()
    assert ball.tick == tick + 3 and tc.stepped == 3
    app.feed("f5", "f7", "f7")
    app.step()
    assert not ball.paused and ball.time_scale == 0.25 and tc.label == "▶ ×1/4"
    app.feed("f8", "f8", "f8")                               # 1/2, 1, 2
    app.step()
    assert ball.time_scale == 2.0 and tc.label == "▶ ×2"
    for _ in range(5):
        tc.faster()
    assert ball.time_scale == SPEEDS[-1]
    for _ in range(9):
        tc.slower()
    assert ball.time_scale == SPEEDS[0]
    ball.paused = True
    assert tc.label.endswith("×1/16")
    app.feed("f9")
    app.step()
    assert ball.time_scale == 1.0 and not ball.paused and tc.label == ""
    tc.step()                                                  # stepping while running pauses first
    assert ball.paused
    with pytest.raises(StateError):
        tc.attach(app)
    tc.detach()
    tc.detach()
    assert "f5" not in app.global_keys and tc.draw not in app.overlays


def test_keys_can_be_chosen_and_speeds_checked():
    ball = Ball()
    app = App(ball, headless=(20, 3))
    TimeControls(ball, pause="p", step=None, normal=None).attach(app)
    assert "p" in app.global_keys and "f6" not in app.global_keys and "f9" not in app.global_keys
    for bad in ((), (0.5, 2.0), (2.0, 1.0)):
        with pytest.raises(HearthValueError):
            TimeControls(ball, speeds=bad)


def test_the_overlay_shows_the_speed():
    ball = Ball()
    app = App(ball, headless=(70, 8), fps=30)
    dev = DevOverlay(scene=ball, shown=True).attach(app)
    ball.time_scale = 0.5
    app.step(frames=3)
    logic = next(t for t, _ in dev.lines() if t.startswith("logic"))
    assert "×0.5" in logic and "/30 a second" in logic
