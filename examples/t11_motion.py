"""Tutorial 11 - motion: easing, tweens, text effects, particles and transitions.

    python examples/t11_motion.py

Keys: ↑ ↓ pick an easing, space replays it, b bursts sparks, t shows a transition, q quits.
"""
from hearthglyph.term import App, Key, Scene, Surface, panel
from hearthglyph.term.anim import (EASINGS, Animator, Gradient, Particles, Timeline, Tween, draw_gradient, draw_wave,
                                   pulse, scramble, transition, typewriter)

FIRE = Gradient("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a2a14")
TITLE = Gradient("#ffcf5a", "#ff8c42", "#e04a1a", "#ff8c42")
CURVES = ["linear", "out_cubic", "in_out_sine", "out_back", "out_elastic", "out_bounce"]
LINE = "Every frame is a function of time: same speed everywhere."


class Motion(Scene):
    animated = True                      # keep drawing even when no keys arrive

    def __init__(self) -> None:
        self.t = 0.0
        self.pick = 1
        self.ball = {"x": 0.0}           # Animator can tween dict entries as well as attributes
        self.glow = "#3a2a20"
        self.anim = Animator()
        self.fire = Particles(rate=28, life=(0.5, 1.3), speed=(1.5, 4.0), angle=(250, 290),
                              gravity=-2.0, colors=FIRE, glyphs="✦*•·", spread=(1.5, 0), seed=7)
        self.replay()

    def replay(self) -> None:
        """Run the ball across with the chosen curve, then flash the track."""
        self.ball["x"] = 0.0
        self.anim.to(self.ball, "x", 1.0, 1.2, CURVES[self.pick])
        self.anim.run(Timeline()
                      .wait(1.2)
                      .add(Tween("#ffcf5a", "#3a2a20", 0.6, on_update=lambda c: setattr(self, "glow", c))))

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            self.pick = (self.pick + (1 if ev == "down" else -1)) % len(CURVES)
            self.replay()
        elif ev == "space":
            self.replay()
        elif ev == "b":
            self.fire.burst(40)
        elif ev == "t":
            transition(self.app, Card(), "slide_left", 0.5, replace=True)
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        self.t += dt
        self.anim.update(dt)
        self.fire.update(dt)

    def draw(self, s: Surface) -> None:
        box = panel(s, s.bounds.centered(min(s.width, 64), min(s.height, 19)), "Motion", focus=True)
        w = box.width
        title = "HEARTHGLYPH"
        draw_gradient(box, (w - len(title)) // 2, 1, title, TITLE, offset=self.t * 0.4, span=8)
        box.aligned(2, scramble("tweens · particles · transitions", self.t, 1.4, seed=2), "dim")

        # easing picker and the ball that uses it
        for i, name in enumerate(CURVES):
            mark = "▸" if i == self.pick else " "
            box.text(2, 4 + i, f"{mark} {name}", "bold" if i == self.pick else "dim")
        track_x, track_w = 18, w - 21
        box.text(track_x, 6, "─" * track_w, self.glow)
        x = track_x + round(self.ball["x"] * (track_w - 1))
        box.text(x, 6, "●", pulse("#ffcf5a", "#ff8c42", self.t, 1.5))

        # a campfire of particles, emitted from a point inside the panel
        self.fire.x, self.fire.y = track_x + track_w // 2, 11
        self.fire.draw(box)
        box.text(self.fire.x - 1, 12, "▟█▙", "#6a3a20")

        draw_wave(box, 2, 13, "~ ember wave ~", self.t, spread=0.35, style="#ff8c42")
        box.text(2, 15, typewriter(LINE, self.t, cps=24)[: w - 4])
        box.aligned(box.height - 1, "[dim]↑↓ easing · space replay · b burst · t transition · q quit[/]", markup=True)


class Card(Scene):
    """A second scene to show a transition into (and back out of)."""

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            transition(self.app, Motion(), "dissolve", 0.5, replace=True)
            return True
        return False

    def draw(self, s: Surface) -> None:
        box = panel(s, s.bounds.centered(40, 7), "Hello from another scene", focus=True)
        box.aligned(2, "Any key dissolves back.")


def make_scene() -> Scene:
    return Motion()


assert all(c in EASINGS for c in CURVES)

if __name__ == "__main__":
    App(make_scene(), title="Motion").run()
