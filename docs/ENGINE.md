# The game engine

`hearthglyph.engine` is for real-time games: platformers, fighters, strategy games and the like.
It grows a piece at a time; each part has its section here and its entry in the [API](API.md).

- [The game loop](#the-game-loop): logic in fixed steps, drawing between them

## The game loop

A terminal app redraws when it can: 30 times a second on one computer, 12 on a slow link,
sometimes with a long pause while the terminal catches up. If a game moved things by "speed
× time since the last frame", it would jump differently each time, collisions would be missed
in long frames, and the same keys would not give the same game twice.

So a game's logic runs in **fixed steps**: always 1/60 of a second (or whatever `rate` you set),
as many steps as the time that has passed calls for. A frame 1/30 s long runs two steps; one
1/40 s long runs one, and keeps the half step left over for the next frame. The game plays the
same at any frame rate, and the same input on the same steps gives the same game, which is
what replays and online play need.

Drawing then sits between two steps. `alpha` says how far the next step has got (0 just after a
step, 0.5 halfway), and values made with `smooth` are drawn blended between where they were
before the last step and where they are now. Movement looks smooth even when the logic rate and
the frame rate don't line up.

### A falling ball

```python
from hearthglyph.engine import GameScene
from hearthglyph.term import App
from hearthglyph.term.keys import Key


class Ball(GameScene):
    rate = 60                                   # logic steps a second

    def __init__(self):
        self.pos = self.smooth(20.0, 1.0)       # saved before each step, blended when drawn
        self.vy = 0.0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("left", "right", "space"):
            self.defer(ev)                      # used at the start of the next step
            return True
        if ev == "q":
            self.app.quit()
        return False

    def on_input(self, ev):
        if ev == "space":
            self.vy = -25.0
        else:
            self.pos.move(-2 if ev == "left" else 2, 0)

    def fixed_update(self, dt):                 # dt is always 1/60
        self.vy += 50 * dt
        x, y = self.pos.value
        y += self.vy * dt
        if y > 20:
            y, self.vy = 20.0, -self.vy * 0.7   # bounce
        self.pos.set(x, y)

    def draw(self, s):
        x, y = self.pos.at(self.alpha)          # between the last two steps
        s.text(round(x), round(y), "●")


App(Ball(), fps=30).run()
```

### What `GameScene` gives you

| | |
|---|---|
| `rate`, `max_steps` | class settings: steps a second (default 60), most steps for one frame (default 8) |
| `fixed_update(dt)` | your logic, once per step, `dt` always `1 / rate` |
| `draw(s)` | draw with `alpha` and `Smooth.at(alpha)` |
| `smooth(x, y)` | a `Smooth` value saved before every step; `forget(value)` stops that |
| `defer(event)`, `on_input(event)` | hold an event back and get it at the start of the next step |
| `tick`, `game_time` | steps run so far, and that in seconds |
| `paused`, `step_once()` | stop the steps (drawing carries on); run exactly one |
| `loop` | the `FixedStep` clock underneath (`dt`, `alpha`, `dropped`, `last_steps`) |

A `Smooth` holds one number or several. `set` and `move` change it during a step; `jump` sets it
with no blending, for teleports and respawns, so the drawing doesn't slide across the screen.
`value` is where it is now and `prev` where it was before the step.

### Speed, pauses and slow frames

`app.speed` scales time before it reaches the loop, so `app.speed = 0.5` runs half as many steps
a second: slow motion with the same logic. While `paused` is set no steps run; `step_once()`
runs one, for looking at a game a step at a time.

If a frame takes very long (the computer slept, a debugger stopped the program), running every
missed step at once would make the next frame long too. At most `max_steps` steps run for one
frame; the rest is dropped and counted in `loop.dropped`, and the game slows down for a moment
instead of freezing.

### Input on steps

Keys arrive between steps. Passing them to `defer` puts them on the next step: `on_input` gets
them at its start, before `fixed_update`, with `tick` saying which step it is. A game handled this
way does the same thing every time it gets the same keys on the same steps, at any frame rate.

### Testing and recording

Headless apps step the loop like a live one: `app.step()` advances `1 / fps` seconds, and
`app.step(dt=...)` any amount. A test can run a game at several frame rates and check the
results are equal, not just close. Recordings made with `record_script` come out the same each
time.

### Without a scene

`FixedStep` is the clock on its own:

```python
from hearthglyph.engine import FixedStep

clock = FixedStep(rate=50)
for tick in clock.steps(seconds_since_last_frame):
    world.step(clock.dt)
draw(world, clock.alpha)
```
