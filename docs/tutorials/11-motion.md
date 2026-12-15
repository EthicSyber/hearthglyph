# 11. Motion

**You'll build** a small motion playground: a ball that crosses a track using the easing curve
you pick, a shimmering title, a campfire of particles, and a transition to another scene and
back. The finished program is [`examples/t11_motion.py`](../../examples/t11_motion.py).

![The motion playground](../images/motion.gif)

Everything here lives in `hearthglyph.term.anim` and is driven by the `dt` your scene's
`update` receives. Nothing reads the wall clock, so animations run at the same speed at any
frame rate, and headless tests step through them exactly.

## Animated scenes

The app normally redraws only when something happens. A scene that moves on its own says so:

```python
class Motion(Scene):
    animated = True

    def update(self, dt: float) -> None:
        self.t += dt
```

`self.t` is enough for anything that's a pure function of time. The text effects below are.

## Easing

An easing curve maps progress (0 to 1) to motion (usually 0 to 1, with some overshooting).
They're in the `EASINGS` registry, and `ease()` looks one up by name. A misspelt name raises a
`RegistryError` that suggests the right one.

| Curve | Feels like |
|---|---|
| `linear` | constant speed |
| `out_cubic` | arriving: fast, then settling (the default) |
| `in_out_sine` | breathing |
| `out_back` | a slight overshoot |
| `out_elastic` | a spring |
| `out_bounce` | a dropped ball |

`in_quad`, `out_quad`, `in_out_quad`, `in_cubic`, `in_out_cubic` and `step` are there too, and
anywhere a curve is accepted you can pass your own function instead.

## Tweens and the Animator

A `Tween` moves a value from A to B over a time. Values can be numbers, colours or tuples:

```python
t = Tween(0, 40, 0.5, "out_back")
t.update(dt)                       # each tick; t.value is where it is now
Tween("#000000", "#ff8c42", 1.0)   # colours blend through RGB
Tween((0, 0), (10, 5), 1.0)        # so do tuples, element by element
```

`delay`, `repeat` (`-1` for forever), `yoyo`, `on_update` and `on_done` cover the usual needs.

Most of the time you want to animate something you already have. An `Animator` does that, and
starting a new animation on the same attribute replaces the old one:

```python
self.anim = Animator()
self.anim.to(self.ball, "x", 1.0, 1.2, "out_bounce")   # attributes, or dict keys
self.anim.update(dt)                                   # in update()
```

## Timelines

A `Timeline` arranges tweens in time: one after another by default, alongside the previous
one with `together=True`, after a `wait`, with a `call` anywhere you need a callback:

```python
self.anim.run(Timeline()
              .wait(1.2)
              .add(Tween("#ffcf5a", "#3a2a20", 0.6, on_update=self.set_glow))
              .call(lambda: self.app.toast("Done")))
```

## Colour

`lerp_color(a, b, k)` blends two colours. A `Gradient` holds several: `at(k)` reads a point,
`colors(n)` samples it, and `cycle(k)` wraps around for palette cycling. `pulse(a, b, t)`
breathes between two colours.

## Text effects

These are pure functions of time, so they need nothing but `self.t`:

```python
draw_gradient(box, x, 1, "HEARTHGLYPH", TITLE, offset=self.t * 0.4)  # a shimmer
box.aligned(2, scramble("tweens · particles", self.t, 1.4))          # decoding text
draw_wave(box, 2, 13, "~ ember wave ~", self.t)                       # bobbing letters
box.text(2, 15, typewriter(LINE, self.t, cps=24))                     # typing, with a cursor
```

## Particles

A `Particles` emitter shoots glyphs out of a point. Colour and glyph follow each particle's
life, so embers start bright and fade to soot:

```python
self.fire = Particles(rate=28, speed=(1.5, 4.0), angle=(250, 290), gravity=-2.0,
                      colors=FIRE, glyphs="✦*•·", seed=7)
self.fire.x, self.fire.y = 40, 11
self.fire.update(dt)
self.fire.draw(box)
self.fire.burst(40)          # an explosion on demand
```

Angles are in degrees, with 0 pointing right and 90 pointing down. `draw_pixels(canvas)` draws
onto a `PixelCanvas` instead, for twice the vertical smoothness. A `seed` makes runs
reproducible, `max_particles` caps the count, and a long hitch in `dt` is clamped so nothing
flies off to infinity.

## Transitions

`transition(app, scene, kind)` switches scenes with an animation. `App.push` and `App.replace`
take one too:

```python
transition(self.app, Card(), "slide_left", 0.5, replace=True)
self.app.push(Settings(), transition="fade")
```

The kinds are `fade` (through black), `dissolve`, `wipe`, and `slide_left`, `slide_right`,
`slide_up` and `slide_down`. Input waits until the new scene is in place.

## Testing motion

Headless apps step time exactly, so motion is as testable as anything else:

```python
app = App(Motion(), headless=(70, 22))
screen = app.step(dt=0.05, frames=60)          # three seconds
assert "Every frame" in screen                 # the typewriter has finished
```

See `test_t11_motion` in [`tests/test_examples.py`](../../tests/test_examples.py).
