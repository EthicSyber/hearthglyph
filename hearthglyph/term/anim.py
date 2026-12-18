"""Animation: easing, tweens, timelines, colour, text effects, particles and scene transitions.

Everything here is driven by time you pass in, usually the ``dt`` your scene's ``update`` gets,
so animations run at the same speed at any frame rate and are exact in headless tests.

* **Easing**: :data:`EASINGS` and :func:`ease`. Curves map 0..1 progress to 0..1 motion.
* **Tweens**: :class:`Tween` moves a number, a tuple of numbers or a colour from A to B.
* **Timelines**: :class:`Timeline` runs tweens one after another or together, with waits and
  callbacks.
* **Animator**: :class:`Animator` animates attributes of your objects (``anim.to(box, "x", 40)``).
* **Frames**: :class:`Frames` steps through sprite frames at a rate, looping or ping-ponging.
* **Colour**: :func:`lerp_color`, :class:`Gradient` and :func:`pulse`.
* **Text effects**: :func:`typewriter`, :func:`scramble`, :func:`draw_gradient`, :func:`draw_wave`.
* **Particles**: :class:`Particles`, an emitter of sparks, embers, snow or confetti.
* **Transitions**: :func:`transition` changes scene with a fade, slide, wipe or dissolve.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthTypeError, HearthValueError, Registry
from .app import Scene
from .buffer import CONT, Buffer, Surface
from .color import Color, Style

# ======================================================================= easing
EASINGS: Registry = Registry("easing")


def _register(name: str):
    def deco(fn):
        EASINGS[name] = fn
        return fn
    return deco


@_register("linear")
def linear(k: float) -> float:
    """Constant speed."""
    return k


@_register("in_quad")
def in_quad(k: float) -> float:
    """Start slow."""
    return k * k


@_register("out_quad")
def out_quad(k: float) -> float:
    """End slow."""
    return 1 - (1 - k) * (1 - k)


@_register("in_out_quad")
def in_out_quad(k: float) -> float:
    """Slow at both ends."""
    return 2 * k * k if k < 0.5 else 1 - (-2 * k + 2) ** 2 / 2


@_register("in_cubic")
def in_cubic(k: float) -> float:
    """Start slower."""
    return k ** 3


@_register("out_cubic")
def out_cubic(k: float) -> float:
    """End slower: the natural default for things arriving."""
    return 1 - (1 - k) ** 3


@_register("in_out_cubic")
def in_out_cubic(k: float) -> float:
    """Slower at both ends."""
    return 4 * k ** 3 if k < 0.5 else 1 - (-2 * k + 2) ** 3 / 2


@_register("in_out_sine")
def in_out_sine(k: float) -> float:
    """Gentle at both ends, like breathing."""
    return -(math.cos(math.pi * k) - 1) / 2


@_register("out_back")
def out_back(k: float) -> float:
    """Overshoot slightly, then settle."""
    c1 = 1.70158
    return 1 + (c1 + 1) * (k - 1) ** 3 + c1 * (k - 1) ** 2


@_register("out_elastic")
def out_elastic(k: float) -> float:
    """Spring past the end and wobble to rest."""
    if k in (0.0, 1.0):
        return k
    return 2 ** (-10 * k) * math.sin((k * 10 - 0.75) * (2 * math.pi) / 3) + 1


@_register("out_bounce")
def out_bounce(k: float) -> float:
    """Drop and bounce to rest."""
    n, d = 7.5625, 2.75
    if k < 1 / d:
        return n * k * k
    if k < 2 / d:
        k -= 1.5 / d
        return n * k * k + 0.75
    if k < 2.5 / d:
        k -= 2.25 / d
        return n * k * k + 0.9375
    k -= 2.625 / d
    return n * k * k + 0.984375


@_register("step")
def step(k: float) -> float:
    """Jump straight to the end when time is up."""
    return 1.0 if k >= 1 else 0.0


Easing = Callable[[float], float]


def ease(curve: "str | Easing") -> Easing:
    """An easing function by name (``"out_cubic"``) or passed straight through if it's callable.

    :raises RegistryError: for an unknown name, suggesting close matches
    :raises HearthTypeError: for anything that's neither
    """
    if callable(curve):
        return curve
    if isinstance(curve, str):
        return EASINGS[curve]
    raise HearthTypeError(f"easing must be a name or a function, not {type(curve).__name__}", value=curve)


# ======================================================================== colour
def _rgb(c: "str | Color") -> tuple[int, int, int]:
    col = c if isinstance(c, Color) else Color.parse(c)
    return col.rgb()


def _hex(rgb: Iterable[float]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, round(v))) for v in rgb))


def lerp(a: float, b: float, k: float) -> float:
    """``a`` at ``k = 0``, ``b`` at ``k = 1`` (and beyond, for overshooting easings)."""
    return a + (b - a) * k


def lerp_color(a: "str | Color", b: "str | Color", k: float, space: str = "rgb") -> str:
    """Blend two colours (names, ``#hex``, ``rgb()`` or palette indexes) and return ``#rrggbb``.

    :param space: ``"rgb"`` (plain, the default) or any space :func:`hearthglyph.term.chroma.mix`
        takes; ``"oklab"`` looks more even and ``"oklch"`` stays vivid
    """
    if space != "rgb":
        from .chroma import mix
        return mix(a, b, k, space)
    ra, rb = _rgb(a), _rgb(b)
    return _hex(lerp(x, y, k) for x, y in zip(ra, rb))


class Gradient:
    """A colour gradient: evenly spaced colours, or ``(position, colour)`` stops from 0 to 1.

        fire = Gradient("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a")
        fire.at(0.5)        # a colour halfway along
        fire.colors(8)      # 8 evenly spaced colours

    ``space`` is how colours between the stops are mixed: ``"rgb"`` (the default), or
    ``"oklab"``/``"oklch"`` for gradients that don't go grey in the middle (see
    :func:`hearthglyph.term.chroma.mix`).
    """

    def __init__(self, *stops: "str | tuple[float, str]", space: str = "rgb"):
        self.space = space
        if not stops:
            raise HearthValueError("a gradient needs at least one colour")
        pts: list[tuple[float, tuple[int, int, int]]] = []
        for i, s in enumerate(stops):
            if isinstance(s, tuple):
                pos, col = s
                if not 0.0 <= float(pos) <= 1.0:
                    raise HearthValueError(f"gradient stop position {pos!r} is outside 0..1", value=pos)
            else:
                pos, col = (i / (len(stops) - 1) if len(stops) > 1 else 0.0), s
            pts.append((float(pos), _rgb(col)))
        self.stops = sorted(pts, key=lambda p: p[0])

    def at(self, k: float) -> str:
        """The colour at position ``k`` (clamped to 0..1)."""
        k = min(1.0, max(0.0, k))
        pts = self.stops
        if k <= pts[0][0]:
            return _hex(pts[0][1])
        for (p0, c0), (p1, c1) in zip(pts, pts[1:]):
            if k <= p1:
                f = 0.0 if p1 == p0 else (k - p0) / (p1 - p0)
                if self.space != "rgb":
                    return lerp_color(c0, c1, f, self.space)
                return _hex(lerp(x, y, f) for x, y in zip(c0, c1))
        return _hex(pts[-1][1])

    def colors(self, n: int) -> list[str]:
        """``n`` evenly spaced colours along the gradient."""
        if n < 1:
            return []
        return [self.at(i / (n - 1) if n > 1 else 0.0) for i in range(n)]

    def cycle(self, k: float) -> str:
        """Like :meth:`at`, but wraps around and back (a seamless loop for palette cycling)."""
        k = k % 2.0
        return self.at(k if k <= 1 else 2 - k)


def pulse(a: "str | Color", b: "str | Color", t: float, speed: float = 1.0, space: str = "rgb") -> str:
    """A colour that breathes between ``a`` and ``b`` (``speed`` cycles per second)."""
    return lerp_color(a, b, (1 - math.cos(t * speed * 2 * math.pi)) / 2, space)


# ======================================================================== tweens
def _check_duration(d: float, what: str = "duration") -> float:
    try:
        d = float(d)
    except (TypeError, ValueError):
        raise HearthTypeError(f"{what} must be a number of seconds, not {d!r}", value=d) from None
    if d < 0 or math.isnan(d):
        raise HearthValueError(f"{what} can't be negative", value=d)
    return d


def _interp(a: Any, b: Any) -> Callable[[float], Any]:
    """An interpolator between two values of the same shape."""
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return lambda k: lerp(a, b, k)
    if isinstance(a, (str, Color)) and isinstance(b, (str, Color)):
        ra, rb = _rgb(a), _rgb(b)                      # parse once; ColorError if invalid
        return lambda k: _hex(lerp(x, y, k) for x, y in zip(ra, rb))
    if isinstance(a, (tuple, list)) and isinstance(b, (tuple, list)):
        if len(a) != len(b):
            raise HearthValueError(f"can't tween between {len(a)} and {len(b)} values", value=(a, b))
        parts = [_interp(x, y) for x, y in zip(a, b)]
        cls = type(a) if isinstance(a, tuple) and type(a) is not tuple else (tuple if isinstance(a, tuple) else list)
        if cls not in (tuple, list):                   # named tuples, Vec...
            return lambda k: cls(*(p(k) for p in parts))
        return lambda k: cls(p(k) for p in parts)
    raise HearthTypeError(f"can't tween from {type(a).__name__} to {type(b).__name__}",
                          hint="use numbers, colours, or tuples/lists of those", value=(a, b))


class Tween:
    """A value moving from ``start`` to ``end`` over ``duration`` seconds.

    Values can be numbers, colours (``"#ff8c42"``, ``"red"``) or tuples/lists of those::

        t = Tween(0, 40, 0.5, "out_back")
        t.update(dt)     # each tick
        t.value          # where it is now

    :param ease: an easing name from :data:`EASINGS` or a function of 0..1
    :param delay: seconds to wait before starting
    :param repeat: extra runs after the first (``-1`` repeats forever)
    :param yoyo: run backwards on every other repeat
    :param on_update: called with the value whenever it changes
    :param on_done: called once when the tween finishes
    """

    def __init__(self, start: Any, end: Any, duration: float, ease: "str | Easing" = "out_cubic",
                 delay: float = 0.0, repeat: int = 0, yoyo: bool = False,
                 on_update: Callable[[Any], Any] | None = None, on_done: Callable[[], Any] | None = None):
        self.start, self.end = start, end
        self.duration = _check_duration(duration)
        self.delay = _check_duration(delay, "delay")
        if not isinstance(repeat, int) or repeat < -1:
            raise HearthValueError("repeat must be a whole number, -1 for forever", value=repeat)
        self.repeat, self.yoyo = repeat, yoyo
        self.curve = globals()["ease"](ease)
        self._f = _interp(start, end)
        self.on_update, self.on_done = on_update, on_done
        self.t = 0.0
        self._fired = False
        self.value = start

    @property
    def total(self) -> float:
        """Total running time including the delay and repeats (``inf`` when repeating forever)."""
        if self.repeat == -1:
            return math.inf
        return self.delay + self.duration * (self.repeat + 1)

    @property
    def done(self) -> bool:
        """True once the tween (and all its repeats) has finished."""
        return self.t >= self.total

    @property
    def progress(self) -> float:
        """How far through the current run, 0..1 (before easing)."""
        local = max(0.0, self.t - self.delay)
        if self.duration == 0:
            return 1.0 if self.t >= self.delay else 0.0
        if self.done:
            return 1.0
        return (local % self.duration) / self.duration

    def seek(self, t: float) -> Any:
        """Jump to time ``t`` (seconds since the start) and return the value there."""
        self.t = max(0.0, t)
        local = self.t - self.delay
        if local < 0:
            k, run = 0.0, 0
        elif self.duration == 0 or self.done:
            run = self.repeat if self.repeat >= 0 else 0
            k = 1.0
        else:
            run = int(local // self.duration)
            k = (local - run * self.duration) / self.duration
        if self.yoyo and run % 2 == 1:
            k = 1 - k
        value = self._f(self.curve(k))
        if value != self.value:
            self.value = value
            if self.on_update:
                self.on_update(value)
        if self.done and not self._fired:
            self._fired = True
            if self.on_done:
                self.on_done()
        return self.value

    def update(self, dt: float) -> Any:
        """Advance by ``dt`` seconds and return the value."""
        return self.seek(self.t + max(0.0, dt))

    def reset(self) -> "Tween":
        """Back to the start (callbacks fire again)."""
        self._fired = False
        self.seek(0.0)
        return self

    def reverse(self) -> "Tween":
        """Swap start and end, and start over."""
        self.start, self.end = self.end, self.start
        self._f = _interp(self.start, self.end)
        return self.reset()


class _Call:
    """A callback at a point on a timeline."""
    duration = 0.0

    def __init__(self, fn: Callable[[], Any]):
        self.fn, self.fired = fn, False

    def seek(self, t: float) -> None:
        if t >= 0 and not self.fired:
            self.fired = True
            self.fn()
        elif t < 0:
            self.fired = False

    @property
    def total(self) -> float:
        return 0.0


class Timeline:
    """Tweens and callbacks arranged in time.

    Items are added after everything so far by default, or alongside the previous item with
    ``together=True``, or at an explicit time with ``at``::

        tl = (Timeline()
              .add(Tween(0, 10, 0.4))                  # 0.0 - 0.4
              .add(Tween("#000", "#ff8c42", 0.4), together=True)
              .wait(0.2)
              .call(lambda: app.toast("Ta-da!")))      # at 0.6

    :param repeat: extra runs after the first (``-1`` forever)
    """

    def __init__(self, repeat: int = 0):
        if not isinstance(repeat, int) or repeat < -1:
            raise HearthValueError("repeat must be a whole number, -1 for forever", value=repeat)
        self.items: list[tuple[float, Any]] = []
        self.repeat = repeat
        self.t = 0.0
        self._cursor = 0.0          # where the next sequential item starts
        self._last_start = 0.0

    @property
    def duration(self) -> float:
        """Length of one run."""
        ends = [start + it.total for start, it in self.items if math.isfinite(it.total)]
        return max([self._cursor] + ends) if self.items or self._cursor else 0.0

    @property
    def total(self) -> float:
        """Total running time including repeats."""
        return math.inf if self.repeat == -1 else self.duration * (self.repeat + 1)

    @property
    def done(self) -> bool:
        """True once everything has finished."""
        return self.t >= self.total

    def add(self, item: "Tween | Timeline", together: bool = False, at: float | None = None) -> "Timeline":
        """Add a tween (or a nested timeline)."""
        if not hasattr(item, "seek") or not hasattr(item, "total"):
            raise HearthTypeError(f"a timeline holds tweens and timelines, not {type(item).__name__}", value=item)
        if not math.isfinite(item.total):
            raise HearthValueError("an item that repeats forever can't go on a timeline",
                                   hint="repeat the timeline instead")
        if at is not None:
            start = _check_duration(at, "at")
        elif together:
            start = self._last_start
        else:
            start = self._cursor
        self.items.append((start, item))
        self._last_start = start
        self._cursor = max(self._cursor, start + item.total)
        return self

    def wait(self, seconds: float) -> "Timeline":
        """A pause before the next item."""
        self._cursor += _check_duration(seconds, "wait")
        self._last_start = self._cursor
        return self

    def call(self, fn: Callable[[], Any]) -> "Timeline":
        """Call ``fn`` at this point."""
        if not callable(fn):
            raise HearthTypeError("call() needs a function", value=fn)
        self.items.append((self._cursor, _Call(fn)))
        self._last_start = self._cursor
        return self

    def _place(self, local: float) -> None:
        for start, it in sorted(self.items, key=lambda p: p[0]):
            it.seek(local - start)

    def _rearm(self) -> None:
        for _, it in self.items:
            if isinstance(it, _Call):
                it.fired = False

    def seek(self, t: float) -> None:
        """Jump to time ``t``. Moving forward, every callback passed on the way fires once per run."""
        t = max(0.0, t)
        d = self.duration
        if d == 0:
            self.t = t
            self._place(0.0)
            return
        last = self.repeat if self.repeat >= 0 else math.inf
        def split(x: float) -> tuple[float, float]:
            if x >= self.total:
                return last, d
            run = int(x // d)
            return run, x - run * d
        old_run, _ = split(self.t) if t >= self.t else (None, None)
        run, local = split(t)
        if old_run is None:                            # seeking backwards: start the run afresh
            self._rearm()
            self._place(-1.0)
        elif run != old_run:                           # finish the old run, then each skipped one
            self._place(d)
            skipped = min(run - old_run - 1, 3) if math.isfinite(run - old_run) else 0
            for _ in range(int(skipped)):
                self._rearm()
                self._place(-1.0)
                self._place(d)
            self._rearm()
            self._place(-1.0)
        self.t = t
        self._place(local)

    def update(self, dt: float) -> None:
        """Advance by ``dt`` seconds."""
        self.seek(self.t + max(0.0, dt))


class Animator:
    """Runs animations and animates attributes of your objects.

        anim = Animator()                              # keep one on your scene
        anim.to(self.panel, "x", 40, 0.5, "out_back")  # slide a value
        anim.to(self, "colour", "#ff8c42", 1.0)        # fade a colour
        anim.update(dt)                                # in Scene.update

    Starting a new animation on the same object and attribute replaces the old one.
    """

    def __init__(self):
        self._running: list[tuple[Any, Any, Any]] = []   # (item, target, key)

    @property
    def busy(self) -> bool:
        """True while anything is running."""
        return bool(self._running)

    def run(self, item: "Tween | Timeline") -> "Tween | Timeline":
        """Run a tween or timeline until it's done."""
        if not hasattr(item, "update"):
            raise HearthTypeError(f"can't run a {type(item).__name__}", value=item)
        self._running.append((item, None, None))
        return item

    def to(self, target: Any, key: str, end: Any, duration: float, ease: "str | Easing" = "out_cubic",
           **kw) -> Tween:
        """Tween ``target.key`` (or ``target[key]`` for dicts) from its current value to ``end``."""
        get = (lambda: target[key]) if isinstance(target, dict) else (lambda: getattr(target, key))
        try:
            start = get()
        except (KeyError, AttributeError):
            raise HearthValueError(f"{type(target).__name__} has no {key!r} to animate", value=key) from None
        if isinstance(target, dict):
            def setter(v):
                target[key] = v
        else:
            def setter(v):
                setattr(target, key, v)
        self.cancel(target, key)
        tw = Tween(start, end, duration, ease, on_update=setter, **kw)
        self._running.append((tw, target, key))
        return tw

    def cancel(self, target: Any = None, key: str | None = None) -> None:
        """Stop animations (all of them, all on ``target``, or just ``target.key``)."""
        self._running = [r for r in self._running
                         if not ((target is None or r[1] is target) and (key is None or r[2] == key))]

    def update(self, dt: float) -> None:
        """Advance everything by ``dt``; finished animations are dropped."""
        for item, _, _ in list(self._running):
            item.update(dt)
        self._running = [r for r in self._running if not r[0].done]


class Frames:
    """Steps through frames at ``fps``: looping, ping-ponging, or stopping on the last one.

        walk = Frames(["◐", "◓", "◑", "◒"], fps=8)
        walk.at(t)           # the frame for time t
    """

    def __init__(self, frames: Sequence[Any], fps: float = 8.0, loop: bool = True, pingpong: bool = False):
        if not frames:
            raise HearthValueError("Frames needs at least one frame")
        if fps <= 0:
            raise HearthValueError("fps must be positive", value=fps)
        self.frames, self.fps, self.loop, self.pingpong = list(frames), float(fps), loop, pingpong
        self.t = 0.0

    def index(self, t: float) -> int:
        """Which frame to show at time ``t``."""
        n = len(self.frames)
        i = int(max(0.0, t) * self.fps)
        if n == 1:
            return 0
        if self.pingpong:
            period = 2 * n - 2
            i = i % period if self.loop else min(i, period)
            return i if i < n else period - i
        return i % n if self.loop else min(i, n - 1)

    def at(self, t: float) -> Any:
        """The frame at time ``t``."""
        return self.frames[self.index(t)]

    @property
    def current(self) -> Any:
        """The frame at the internal clock (advanced by :meth:`update`)."""
        return self.at(self.t)

    def update(self, dt: float) -> Any:
        """Advance the internal clock and return the current frame."""
        self.t += max(0.0, dt)
        return self.current


# =================================================================== text effects
def typewriter(text: str, t: float, cps: float = 30.0, cursor: str = "▌") -> str:
    """``text`` as typed so far at ``t`` seconds (``cps`` characters per second), with a blinking cursor.

    The cursor disappears a moment after the text is complete.
    """
    if cps <= 0:
        raise HearthValueError("cps must be positive", value=cps)
    n = int(max(0.0, t) * cps)
    shown = text[:n]
    done_for = t - len(text) / cps
    if cursor and (done_for < 0.8) and int(t * 2.5) % 2 == 0:
        shown += cursor
    return shown


SCRAMBLE_CHARS = "!<>-_\\/[]{}=+*^?#ABCDEFGHJKLMNPQRSTUVWXYZ0123456789"


def scramble(text: str, t: float, duration: float = 1.0, chars: str = SCRAMBLE_CHARS, seed: int = 0,
             fps: float = 20.0) -> str:
    """``text`` decoding itself: random characters that settle left to right over ``duration`` seconds.

    Spaces stay spaces. The noise changes ``fps`` times a second and is reproducible for a ``seed``.
    """
    duration = _check_duration(duration)
    if not chars:
        raise HearthValueError("scramble needs some characters to scramble with")
    if t >= duration or not text:
        return text
    out = []
    frame = int(max(0.0, t) * fps)
    n = len(text)
    for i, ch in enumerate(text):
        settle = duration * (0.35 + 0.65 * (i + 1) / n)
        if ch.isspace() or t >= settle:
            out.append(ch)
        else:
            out.append(chars[random.Random(seed * 7919 + i * 104729 + frame).randrange(len(chars))])
    return "".join(out)


def draw_gradient(s: Surface, x: int, y: int, text: str, gradient: Gradient, offset: float = 0.0,
                  span: float | None = None, style: str = "bold", bg: str | None = None) -> int:
    """Draw ``text`` coloured along a gradient. Animate ``offset`` (e.g. ``t * 0.5``) for a shimmer.

    :param span: how many characters one pass of the gradient covers (default: the text's length)
    :returns: the x after the text
    """
    span = span or max(1, len(text))
    base = Style.parse(style) if style else Style()
    for i, ch in enumerate(text):
        col = gradient.cycle(i / span + offset)
        x = s.text(x, y, ch, base + Style.parse(col + (f" on {bg}" if bg else "")))
    return x


def draw_wave(s: Surface, x: int, y: int, text: str, t: float, height: int = 1, speed: float = 6.0,
              spread: float = 0.55, style: "str | Style | None" = None) -> None:
    """Draw ``text`` with each letter bobbing up and down in a travelling wave (``height`` rows)."""
    for i, ch in enumerate(text):
        dy = round(math.sin(t * speed - i * spread) * height)
        s.text(x + i, y + dy, ch, style if style is not None else Style())


# ======================================================================== particles
@dataclass
class Particle:
    """One particle (positions and velocities are in cells and cells per second)."""
    x: float
    y: float
    vx: float
    vy: float
    life: float
    age: float = 0.0
    glyph: str = "·"

    @property
    def k(self) -> float:
        """How far through its life, 0..1."""
        return min(1.0, self.age / self.life) if self.life > 0 else 1.0


class Particles:
    """An emitter of particles: sparks, embers, snow, confetti...

        sparks = Particles(rate=30, speed=(2, 6), angle=(240, 300), gravity=4, seed=1)
        sparks.x, sparks.y = 40, 12             # where they come from (cells)
        sparks.update(dt)                        # each tick
        sparks.draw(surface)                     # each frame
        sparks.burst(50)                         # an explosion

    Colour follows ``colors`` (a :class:`Gradient` or colours) over each particle's life, and so
    does the glyph, through ``glyphs``. Angles are in degrees, 0 to the right and 90 downwards.
    """

    def __init__(self, rate: float = 20.0, life: tuple[float, float] = (0.6, 1.4),
                 speed: tuple[float, float] = (2.0, 6.0), angle: tuple[float, float] = (0.0, 360.0),
                 gravity: float = 0.0, drag: float = 0.0,
                 colors: "Gradient | Sequence[str]" = ("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a2a14"),
                 glyphs: str = "✦*·", spread: tuple[float, float] = (0.0, 0.0), max_particles: int = 600,
                 seed: int | None = None):
        if rate < 0:
            raise HearthValueError("rate can't be negative", value=rate)
        for name, (lo, hi) in (("life", life), ("speed", speed)):
            if lo < 0 or hi < lo:
                raise HearthValueError(f"{name} must be (low, high) with 0 <= low <= high", value=(lo, hi))
        if not glyphs:
            raise HearthValueError("glyphs can't be empty")
        self.rate, self.life, self.speed, self.angle = float(rate), life, speed, angle
        self.gravity, self.drag, self.spread = gravity, drag, spread
        self.gradient = colors if isinstance(colors, Gradient) else Gradient(*colors)
        self.glyphs = glyphs
        self.max = max_particles
        self.rng = random.Random(seed)
        self.particles: list[Particle] = []
        self.x = self.y = 0.0
        self.active = True
        self._carry = 0.0

    def _spawn(self, x: float, y: float) -> None:
        if len(self.particles) >= self.max:
            return
        r = self.rng
        a = math.radians(r.uniform(*self.angle))
        sp = r.uniform(*self.speed)
        self.particles.append(Particle(
            x + r.uniform(-self.spread[0], self.spread[0]), y + r.uniform(-self.spread[1], self.spread[1]),
            math.cos(a) * sp, math.sin(a) * sp * 0.5, r.uniform(*self.life)))   # cells are ~2:1 tall

    def burst(self, n: int, x: float | None = None, y: float | None = None) -> None:
        """Emit ``n`` particles at once (at the emitter, or at ``x, y``)."""
        for _ in range(max(0, int(n))):
            self._spawn(self.x if x is None else x, self.y if y is None else y)

    def update(self, dt: float) -> None:
        """Emit (while ``active``), move and age particles."""
        dt = max(0.0, min(dt, 0.25))          # big hitches don't fling particles across the screen
        if self.active and self.rate:
            self._carry += self.rate * dt
            n = int(self._carry)
            self._carry -= n
            self.burst(n)
        keep = []
        damp = max(0.0, 1 - self.drag * dt)
        for p in self.particles:
            p.age += dt
            if p.age >= p.life:
                continue
            p.vy += self.gravity * dt * 0.5
            p.vx *= damp
            p.vy *= damp
            p.x += p.vx * dt
            p.y += p.vy * dt
            keep.append(p)
        self.particles = keep

    @property
    def alive(self) -> int:
        """How many particles are flying."""
        return len(self.particles)

    def draw(self, s: Surface, bg: str | None = None) -> None:
        """Draw the particles as glyphs into ``s`` (positions relative to it)."""
        g, glyphs = self.gradient, self.glyphs
        for p in self.particles:
            k = p.k
            ch = glyphs[min(len(glyphs) - 1, int(k * len(glyphs)))]
            col = g.at(k)
            s.text(round(p.x), round(p.y), ch, Style.parse(col + (f" on {bg}" if bg else "")))

    def draw_pixels(self, canvas) -> None:
        """Draw the particles as single pixels on a :class:`~hearthglyph.term.PixelCanvas`
        (one cell = 1×2 pixels, so they move twice as smoothly up and down)."""
        g = self.gradient
        for p in self.particles:
            canvas.set(round(p.x), round(p.y * 2), g.at(p.k))


# ====================================================================== transitions
TRANSITIONS = ("fade", "dissolve", "wipe", "slide_left", "slide_right", "slide_up", "slide_down", "dither", "iris",
               "diamond")


def _render(scene, w: int, h: int, app) -> Buffer:
    buf = Buffer(w, h)
    if scene is not None:
        if getattr(scene, "app", None) is None:
            scene.app = app
        scene.draw(Surface(buf))
    return buf


def _fade_style(st: Style, k: float, to: tuple[int, int, int]) -> Style:
    def f(c: Color | None, fallback: tuple[int, int, int]) -> Color:
        rgb = c.rgb() if c is not None else fallback
        return Color("rgb", tuple(round(lerp(a, b, k)) for a, b in zip(rgb, to)))
    return Style(f(st.fg, (232, 224, 212)), f(st.bg, (0, 0, 0)), st.attrs, st.link)


def _hash(x: int, y: int) -> float:
    h = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFF) / 0xFFFF


class TransitionScene(Scene):
    """Draws the switch from one scene to another, then hands over. Made by :func:`transition`."""
    opaque = True
    animated = True

    def __init__(self, old, new, kind: str, duration: float, replace_old: bool, ease_name: str = "in_out_cubic"):
        if kind not in TRANSITIONS:
            from difflib import get_close_matches
            close = get_close_matches(kind, TRANSITIONS, 1)
            raise HearthValueError(f"unknown transition {kind!r}",
                                   hint=f"did you mean {close[0]!r}?" if close else "one of " + ", ".join(TRANSITIONS))
        self.old, self.new, self.kind = old, new, kind
        self.duration = max(0.01, _check_duration(duration))
        self.replace_old = replace_old
        self.curve = ease(ease_name)
        self.t = 0.0
        self._finished = False

    def handle(self, ev) -> bool:
        """Input waits until the new scene is in place."""
        return True

    def update(self, dt: float) -> None:
        """Advance the transition; at the end, swap in the new scene."""
        self.t += dt
        if self.t >= self.duration:
            self.finish()

    def finish(self) -> None:
        """Complete the switch now (also used when another transition starts before this one ends)."""
        if self._finished:
            return
        self._finished = True
        app = self.app
        # Take this scene (and the one being replaced) out without popping: popping the last
        # scene ends the app, and the old scene may be the only one under this transition.
        for gone in (self, self.old if self.replace_old else None):
            if gone is not None and gone in app.stack:
                app.stack.remove(gone)
                app._guard(gone, "on_exit", gone.on_exit)
        app.push(self.new)

    def draw(self, s: Surface) -> None:
        """Compose the old and new scenes for the current moment."""
        w, h = s.width, s.height
        k = self.curve(min(1.0, self.t / self.duration))
        a = _render(self.old, w, h, self.app)
        b = _render(self.new, w, h, self.app)

        def put(x: int, y: int, src: Buffer, sx: int, sy: int, style_fn=None) -> None:
            if not (0 <= sx < src.width and 0 <= sy < src.height):
                return
            ch, st = src.get(sx, sy)
            if ch == CONT:
                return
            s.text(x, y, ch, style_fn(st) if style_fn else st)

        kind = self.kind
        if kind == "fade":                         # old fades to black, then new fades in
            src = a if k < 0.5 else b
            amount = k * 2 if k < 0.5 else (1 - k) * 2
            for y in range(h):
                for x in range(w):
                    put(x, y, src, x, y, lambda st: _fade_style(st, amount, (0, 0, 0)))
        elif kind in ("dither", "iris", "diamond"):    # the new scene shows through a dithered pattern
            from .post import wipe_at
            pattern = "dissolve" if kind == "dither" else kind
            for y in range(h):
                for x in range(w):
                    put(x, y, b if wipe_at(pattern, x, y, w, h) < k else a, x, y)
        elif kind in ("dissolve", "wipe"):
            for y in range(h):
                for x in range(w):
                    edge = _hash(x, y) if kind == "dissolve" else (x / max(1, w - 1)) * 0.9 + _hash(x, y) * 0.1
                    put(x, y, b if edge < k else a, x, y)
        else:                                      # the old scene slides out, the new one follows it in
            dx, dy = {"slide_left": (-1, 0), "slide_right": (1, 0), "slide_up": (0, -1), "slide_down": (0, 1)}[kind]
            sx_, sy_ = round(dx * w * k), round(dy * h * k)
            for y in range(h):
                for x in range(w):
                    ox, oy = x - sx_, y - sy_
                    if 0 <= ox < w and 0 <= oy < h:
                        put(x, y, a, ox, oy)
                    else:
                        put(x, y, b, ox + dx * w, oy + dy * h)


def transition(app, scene, kind: str = "fade", duration: float = 0.4, replace: bool = False,
               ease: str = "in_out_cubic"):
    """Switch to ``scene`` with an animated transition.

    :param kind: ``"fade"`` (through black), ``"dissolve"``, ``"wipe"``, ``"slide_left"`` /
        ``"slide_right"`` / ``"slide_up"`` / ``"slide_down"``, or a dithered pattern from
        :mod:`hearthglyph.term.post`: ``"dither"`` (an even dissolve), ``"iris"`` (a circle opening
        from the middle) or ``"diamond"``
    :param replace: replace the current scene instead of opening ``scene`` on top of it
        (with :func:`~hearthglyph.term.motion.reduce_motion` on, slides and wipes become fades)
    :returns: the transition scene (input is ignored until it finishes)
    """
    from .app import Scene
    if not isinstance(scene, Scene):
        raise HearthTypeError(f"transition() needs a Scene, got {type(scene).__name__}", value=scene)
    from .motion import reduce_motion
    if reduce_motion() and kind not in ("fade", "dissolve", "dither"):
        kind = "fade"                          # slides and wipes move the whole screen; a fade doesn't
    if app.stack and isinstance(app.stack[-1], TransitionScene):
        app.stack[-1].finish()                 # one at a time: land the previous switch first
    old = app.stack[-1] if app.stack else None
    tr = TransitionScene(old, scene, kind, duration, replace, ease)
    scene.app = app
    app.push(tr)
    return tr


__all__ = [
    "EASINGS", "ease", "lerp", "lerp_color", "Gradient", "pulse", "Tween", "Timeline", "Animator", "Frames",
    "typewriter", "scramble", "SCRAMBLE_CHARS", "draw_gradient", "draw_wave", "Particle", "Particles",
    "TRANSITIONS", "TransitionScene", "transition",
] + [name for name in ("linear", "in_quad", "out_quad", "in_out_quad", "in_cubic", "out_cubic", "in_out_cubic",
                       "in_out_sine", "out_back", "out_elastic", "out_bounce", "step")]
