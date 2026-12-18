"""Particles 2.0: emitters of any shape, behaviours that stack, ramps over a particle's life,
trails, particles that spawn particles, layers, blending, and a pool that keeps thousands quick.

    from hearthglyph.term.particles import (ParticleSystem, Emitter, Ring, Gravity, Drag,
                                            Turbulence, Bounce)

    fx = ParticleSystem(seed=1)
    sparks = fx.add(Emitter(Ring(3), rate=0, burst=60, speed=(6, 14), angle="out",
                            behaviours=[Gravity(12), Drag(1.5), Bounce(floor=20)],
                            colors=("#ffffff", "#ffcf5a", "#ff8c42", "#5a1a0a"), glyphs="✦*·",
                            at=(40, 12)))
    fx.update(dt)                       # each step (or frame)
    fx.draw(surface, origin=(0, 0))     # each frame, after the scene (or per layer)

Everything is in cells: ``x`` across, ``y`` down, speeds in cells a second, angles in degrees
(0 right, 90 down). Cells are about twice as tall as they're wide, so an emitter squashes the
up-and-down part of the speeds it gives (``aspect=0.5``) and a ring of sparks looks round.

**Shapes** say where particles are born and which way is "out": :class:`Point`, :class:`Line`,
:class:`Circle`, :class:`Ring`, :class:`Rect`, :class:`Cone`, :class:`Path` and :class:`Outline`
(the edge of a sprite drawn as text). **Behaviours** act on every particle each step, in order:
:class:`Gravity`, :class:`Drag`, :class:`Wind`, :class:`Attract` (and repel), :class:`Vortex`,
:class:`Turbulence`, :class:`Orbit`, :class:`Homing` and :class:`Bounce` (off a floor, walls or a
game's tiles). Colour and glyph follow ramps over each particle's life (or its speed, or which
way it's going). An emitter can leave a ``trail`` and set off another emitter where a particle
dies or hits something (``on_death``, ``on_hit``). Everything random comes from one seed.
"""
from __future__ import annotations

import math
import random
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from .color import Color, Style

__all__ = ["ParticleSystem", "Emitter", "Shape", "Point", "Line", "Circle", "Ring", "Rect", "Cone", "Path",
           "Outline", "Behaviour", "Gravity", "Drag", "Wind", "Attract", "Vortex", "Turbulence", "Orbit", "Homing",
           "Bounce", "noise", "MODES", "DIRECTION_GLYPHS", "PRESETS", "preset", "spark", "ember", "flame", "smoke",
           "dust", "debris", "ash", "splash", "bubble", "ice_shard", "frost_mist", "leaf", "petal", "snowflake",
           "raindrop", "magic_mote", "rune", "energy_arc", "shockwave", "hit_spark", "heal_glow", "SHAPES",
           "BEHAVIOURS", "shape_from_data", "behaviour_from_data", "changes_from_data"]

RGB = tuple[int, int, int]
Target = Any            # (x, y), something with .x and .y, or a function returning (x, y)

#: How a particle's colour meets what's already in its cell: drawn over it, added to its colour
#: (glows brighten what's there), or glowing (the cell's background is lit too).
MODES = ("over", "add", "glow")
#: Glyphs for ``glyph_by="direction"``: right, down-right, down, down-left (and back the same).
DIRECTION_GLYPHS = "─╲│╱"
_STEPS = 24                                         # colours along a ramp, worked out once


def _rgb(c: "str | RGB") -> RGB:
    if isinstance(c, tuple):
        return c
    col = Color.parse(c)
    if col.kind != "rgb":
        raise HearthValueError(f"particle colours are #rrggbb, not {c!r}", value=c)
    return col.value


def _target(t: Target) -> tuple[float, float]:
    if callable(t):
        t = t()
    if hasattr(t, "x") and hasattr(t, "y"):
        return float(t.x), float(t.y)
    return float(t[0]), float(t[1])


# ------------------------------------------------------------------------------- noise
def _hash(ix: int, iy: int, seed: int) -> float:
    h = (ix * 374761393 + iy * 668265263 + seed * 2147483647) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFF) / 65535.0


def noise(x: float, y: float, seed: int = 0) -> float:
    """Smooth value noise in 0..1: nearby points give nearby values (for turbulence, flicker)."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = _hash(ix, iy, seed), _hash(ix + 1, iy, seed)
    c, d = _hash(ix, iy + 1, seed), _hash(ix + 1, iy + 1, seed)
    top, bottom = a + (b - a) * sx, c + (d - c) * sx
    return top + (bottom - top) * sy


# ------------------------------------------------------------------------------ shapes
class Shape:
    """Where particles are born, relative to the emitter. :meth:`sample` gives a spot and the
    way out from the shape there (a unit vector), or None where there's no "out"."""

    def sample(self, rng: random.Random) -> tuple[float, float, tuple[float, float] | None]:
        return 0.0, 0.0, None


class Point(Shape):
    """One spot."""


class Line(Shape):
    """A line from ``(x0, y0)`` to ``(x1, y1)``; "out" is square to it (to the right going
    from the first end to the second: up, for a line drawn left to right)."""

    def __init__(self, x0: float, y0: float, x1: float, y1: float):
        self.a, self.b = (float(x0), float(y0)), (float(x1), float(y1))
        dx, dy = x1 - x0, y1 - y0
        n = math.hypot(dx, dy) or 1.0
        self.normal = (dy / n, -dx / n)

    def sample(self, rng):
        t = rng.random()
        return self.a[0] + (self.b[0] - self.a[0]) * t, self.a[1] + (self.b[1] - self.a[1]) * t, self.normal


class Circle(Shape):
    """A filled circle of ``radius`` cells (squashed by ``aspect`` up and down); "out" is away
    from the middle."""

    def __init__(self, radius: float, aspect: float = 0.5):
        if radius < 0:
            raise HearthValueError("a radius can't be negative", value=radius)
        self.radius, self.aspect = float(radius), float(aspect)

    def _at(self, r: float, a: float):
        c, s = math.cos(a), math.sin(a)
        return c * r, s * r * self.aspect, (c, s)

    def sample(self, rng):
        return self._at(self.radius * math.sqrt(rng.random()), rng.uniform(0, math.tau))


class Ring(Circle):
    """The rim of a circle, ``width`` cells thick."""

    def __init__(self, radius: float, width: float = 0.0, aspect: float = 0.5):
        super().__init__(radius, aspect)
        self.width = float(width)

    def sample(self, rng):
        return self._at(self.radius + rng.uniform(-self.width / 2, self.width / 2), rng.uniform(0, math.tau))


class Rect(Shape):
    """A ``w`` × ``h`` rectangle centred on the emitter, filled or just its ``edge``; "out" is
    away from the middle (straight out of the nearest side, along the edge)."""

    def __init__(self, w: float, h: float, edge: bool = False):
        if w < 0 or h < 0:
            raise HearthValueError("a rectangle's size can't be negative", value=(w, h))
        self.w, self.h, self.edge = float(w), float(h), edge

    def sample(self, rng):
        w, h = self.w, self.h
        if not self.edge:
            x, y = rng.uniform(-w / 2, w / 2), rng.uniform(-h / 2, h / 2)
            n = math.hypot(x, y)
            return x, y, ((x / n, y / n) if n else None)
        t = rng.uniform(0, 2 * (w + h))
        if t < w:
            return t - w / 2, -h / 2, (0.0, -1.0)
        if t < 2 * w:
            return t - w - w / 2, h / 2, (0.0, 1.0)
        t -= 2 * w
        if t < h:
            return -w / 2, t - h / 2, (-1.0, 0.0)
        return w / 2, t - h - h / 2, (1.0, 0.0)


class Cone(Shape):
    """One spot, with "out" anywhere within ``width`` degrees of ``direction``: a jet, a spray,
    a muzzle flash."""

    def __init__(self, direction: float = 270.0, width: float = 30.0):
        self.direction, self.width = float(direction), float(width)

    def sample(self, rng):
        a = math.radians(self.direction + rng.uniform(-self.width / 2, self.width / 2))
        return 0.0, 0.0, (math.cos(a), math.sin(a))


class Path(Shape):
    """Anywhere along a line through ``points`` (each part as likely as its length); "out" is
    square to the line where it's born."""

    def __init__(self, points: Sequence[tuple[float, float]]):
        pts = [(float(x), float(y)) for x, y in points]
        if len(pts) < 2:
            raise HearthValueError("a path needs at least two points", value=points)
        self.parts = [Line(*a, *b) for a, b in zip(pts, pts[1:])]
        self.lengths = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        self.total = sum(self.lengths) or 1.0

    def sample(self, rng):
        t = rng.random() * self.total
        for part, length in zip(self.parts, self.lengths):
            if t <= length or part is self.parts[-1]:
                return part.sample(rng)
            t -= length
        return self.parts[-1].sample(rng)       # pragma: no cover - floating point


class Outline(Shape):
    """The edge of a sprite drawn as text (``rows``, spaces see-through): particles are born on
    its outermost cells and fly away from its middle. ``(0, 0)`` is the sprite's top-left, so put
    the emitter where the sprite is drawn."""

    def __init__(self, rows: Sequence[str]):
        rows = list(rows)
        filled = {(x, y) for y, r in enumerate(rows) for x, ch in enumerate(r) if ch != " "}
        if not filled:
            raise HearthValueError("an outline needs a sprite with something in it")
        edge = [(x, y) for x, y in filled
                if any((x + dx, y + dy) not in filled for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))]
        self.cells = sorted(edge, key=lambda p: (p[1], p[0]))
        self.cx = sum(x for x, _ in filled) / len(filled)
        self.cy = sum(y for _, y in filled) / len(filled)

    def sample(self, rng):
        x, y = self.cells[rng.randrange(len(self.cells))]
        dx, dy = x - self.cx, (y - self.cy) * 2
        n = math.hypot(dx, dy)
        return x + rng.random() - 0.5, y + rng.random() - 0.5, ((dx / n, dy / n * 0.5) if n else None)


# -------------------------------------------------------------------------- behaviours
class Behaviour:
    """Acts on an emitter's particles each step: ``apply(emitter, dt)``. Ones of your own read and
    change the lists ``emitter.xs``, ``.ys``, ``.vx``, ``.vy``, ``.age`` and ``.lives`` for the
    first ``emitter.n`` particles (setting ``age`` to ``lives`` ends one)."""

    def apply(self, e: "Emitter", dt: float) -> None:      # pragma: no cover - the interface
        pass


class Gravity(Behaviour):
    """A pull of ``strength`` cells a second², downwards (or at ``angle`` degrees)."""

    def __init__(self, strength: float = 10.0, angle: float = 90.0):
        a = math.radians(angle)
        self.ax, self.ay = math.cos(a) * strength, math.sin(a) * strength

    def apply(self, e, dt):
        ax, ay, vx, vy = self.ax * dt, self.ay * dt, e.vx, e.vy
        for i in range(e.n):
            vx[i] += ax
            vy[i] += ay


class Drag(Behaviour):
    """Slows them: ``amount`` 0 not at all, 1 a little, 5 a lot."""

    def __init__(self, amount: float = 1.0):
        if amount < 0:
            raise HearthValueError("drag can't be negative", value=amount)
        self.amount = float(amount)

    def apply(self, e, dt):
        k = math.exp(-self.amount * dt)
        vx, vy = e.vx, e.vy
        for i in range(e.n):
            vx[i] *= k
            vy[i] *= k


class Wind(Behaviour):
    """A push of ``x, y`` cells a second², with ``gusts`` (0 to 1) that come and go."""

    def __init__(self, x: float = 6.0, y: float = 0.0, gusts: float = 0.0, seed: int = 0):
        self.wx, self.wy, self.gusts, self.seed = float(x), float(y), float(gusts), seed
        self.t = 0.0

    def apply(self, e, dt):
        self.t += dt
        k = 1.0 + self.gusts * (noise(self.t * 0.7, 0.5, self.seed) * 2 - 1)
        ax, ay, vx, vy = self.wx * k * dt, self.wy * k * dt, e.vx, e.vy
        for i in range(e.n):
            vx[i] += ax
            vy[i] += ay


class Attract(Behaviour):
    """Pulls them towards ``target`` (a point, something with ``x`` and ``y``, or a function),
    harder up close, within ``radius`` (None: everywhere). A negative ``strength`` pushes away."""

    def __init__(self, target: Target, strength: float = 20.0, radius: float | None = None):
        self.target, self.strength, self.radius = target, float(strength), radius

    def apply(self, e, dt):
        tx, ty = _target(self.target)
        r2 = None if self.radius is None else self.radius * self.radius
        s = self.strength * dt
        xs, ys, vx, vy = e.xs, e.ys, e.vx, e.vy
        for i in range(e.n):
            dx, dy = tx - xs[i], (ty - ys[i]) * 2         # cells are taller than wide
            d2 = dx * dx + dy * dy
            if d2 < 0.25 or (r2 is not None and d2 > r2):
                continue
            d = math.sqrt(d2)
            f = s / max(1.0, d * 0.25)
            vx[i] += dx / d * f
            vy[i] += dy / d * f * 0.5


class Vortex(Behaviour):
    """Swirls them round ``target``: positive ``strength`` clockwise (on screen), fading out
    by ``radius``."""

    def __init__(self, target: Target, strength: float = 20.0, radius: float = 12.0):
        self.target, self.strength, self.radius = target, float(strength), float(radius)

    def apply(self, e, dt):
        tx, ty = _target(self.target)
        s, rad = self.strength * dt, self.radius
        xs, ys, vx, vy = e.xs, e.ys, e.vx, e.vy
        for i in range(e.n):
            dx, dy = xs[i] - tx, (ys[i] - ty) * 2
            d = math.hypot(dx, dy)
            if d < 0.5 or d > rad:
                continue
            f = s * (1 - d / rad)
            vx[i] += -dy / d * f
            vy[i] += dx / d * f * 0.5


class Turbulence(Behaviour):
    """Pushes them about along a smooth field that drifts over time: smoke curling, embers
    wandering. ``scale`` is how many cells a swirl spans."""

    def __init__(self, strength: float = 8.0, scale: float = 6.0, speed: float = 0.5, seed: int = 0):
        self.strength, self.scale, self.speed, self.seed = float(strength), float(scale), float(speed), seed
        self.t = 0.0

    def apply(self, e, dt):
        self.t += dt
        z, inv, s = self.t * self.speed, 1.0 / max(0.1, self.scale), self.strength * dt
        xs, ys, vx, vy, seed = e.xs, e.ys, e.vx, e.vy, self.seed
        for i in range(e.n):
            a = noise(xs[i] * inv + z, ys[i] * inv * 2, seed) * 2 * math.tau
            vx[i] += math.cos(a) * s
            vy[i] += math.sin(a) * s * 0.5


class Orbit(Behaviour):
    """Carries them round ``target`` at ``speed`` turns a second (on top of their own motion):
    motes round a mage, shields round a ship."""

    def __init__(self, target: Target, speed: float = 0.5):
        self.target, self.speed = target, float(speed)

    def apply(self, e, dt):
        tx, ty = _target(self.target)
        a = self.speed * math.tau * dt
        c, s = math.cos(a), math.sin(a)
        xs, ys = e.xs, e.ys
        for i in range(e.n):
            dx, dy = xs[i] - tx, (ys[i] - ty) * 2
            xs[i] = tx + dx * c - dy * s
            ys[i] = ty + (dx * s + dy * c) * 0.5


class Homing(Behaviour):
    """Steers them to ``target`` at ``speed`` cells a second, turning by ``turn`` (0 to 1: how
    quickly they swing round). Ones that reach it (within ``reach``) die there, setting off
    ``on_death``."""

    def __init__(self, target: Target, speed: float = 20.0, turn: float = 4.0, reach: float = 0.8):
        self.target, self.speed, self.turn, self.reach = target, float(speed), float(turn), float(reach)

    def apply(self, e, dt):
        tx, ty = _target(self.target)
        k = min(1.0, self.turn * dt)
        xs, ys, vx, vy, age, life = e.xs, e.ys, e.vx, e.vy, e.age, e.lives
        for i in range(e.n):
            dx, dy = tx - xs[i], (ty - ys[i]) * 2
            d = math.hypot(dx, dy)
            if d <= self.reach:
                age[i] = life[i]                            # arrived: dies this step
                continue
            want_x, want_y = dx / d * self.speed, dy / d * self.speed * 0.5
            vx[i] += (want_x - vx[i]) * k
            vy[i] += (want_y - vy[i]) * k


class Bounce(Behaviour):
    """Stops them going through things: a ``floor`` (a row), ``walls`` (``(left, right)``
    columns) and ``solid`` (``fn(x, y) -> bool``, or a game's tiles: anything with
    ``solid_at``). They bounce with ``bounce`` of their speed (0: they stop dead) and keep
    ``friction`` of it along the surface; with ``kill`` they die where they hit. Each hit can set
    off the emitter's ``on_hit``.

    Put it last: it checks where the others have sent them."""

    def __init__(self, floor: float | None = None, walls: tuple[float, float] | None = None,
                 solid: "Callable[[float, float], bool] | Any" = None, bounce: float = 0.4,
                 friction: float = 0.8, kill: bool = False):
        self.floor, self.walls, self.bounce, self.friction, self.kill = floor, walls, bounce, friction, kill
        if solid is not None and not callable(solid):
            if not hasattr(solid, "solid_at"):
                raise HearthValueError("solid is a function (x, y) -> bool or has solid_at(x, y)", value=solid)
            solid = solid.solid_at
        self.solid = solid

    def hit(self, x: float, y: float) -> bool:
        if self.floor is not None and y >= self.floor:
            return True
        if self.walls is not None and not (self.walls[0] <= x < self.walls[1]):
            return True
        return bool(self.solid and self.solid(x, y))

    def collide(self, e: "Emitter", i: int, ox: float, oy: float) -> bool:
        """Particle ``i`` moved from ``ox, oy`` to where it is: if that's inside something, put it
        back and bounce it. True if it hit."""
        x, y = e.xs[i], e.ys[i]
        if not self.hit(x, y):
            return False
        across = self.hit(x, oy)
        down = self.hit(ox, y)
        if not across and not down:                 # only diagonally: treat as both
            across = down = True
        if across:
            e.xs[i] = ox
            e.vx[i] = -e.vx[i] * self.bounce
            e.vy[i] *= self.friction
        if down:
            e.ys[i] = oy
            e.vy[i] = -e.vy[i] * self.bounce
            e.vx[i] *= self.friction
        if self.kill:
            e.age[i] = e.lives[i]
        return True


# ----------------------------------------------------------------------------- emitter
class Emitter:
    """A source of particles and how they behave.

    :param shape: where they're born (a :class:`Shape`; :class:`Point` unless given)
    :param rate: particles a second while it runs
    :param burst: particles all at once when it starts
    :param duration: seconds it runs (None: until :meth:`stop`; 0: just the burst)
    :param life: ``(shortest, longest)`` seconds each lives
    :param speed: ``(slowest, fastest)`` cells a second they set off at
    :param angle: ``(from, to)`` degrees, or ``"out"`` / ``"in"`` (from the shape), with
        ``spread`` degrees either side
    :param behaviours: :class:`Behaviour` s, applied in order each step
    :param colors: colours over each particle's life, first to last
    :param glyphs: characters, chosen along the life (or see ``glyph_by``)
    :param glyph_by: ``"life"``, ``"speed"`` (slowest first, up to ``fast`` cells a second),
        ``"direction"`` (the way it's going, from ``"─╲│╱"`` unless ``glyphs`` has four) or
        ``"random"`` (each keeps one)
    :param trail: cells of fading trail behind each (0: none)
    :param mode: ``"over"``, ``"add"`` or ``"glow"`` (see :data:`MODES`)
    :param layer: which :meth:`ParticleSystem.draw` call draws them (0 unless given)
    :param on_death: ``(emitter, n)``: ``n`` of that emitter's particles where each one dies
    :param on_hit: ``(emitter, n)``: where each one hits something (with :class:`Bounce`)
    :param at: where the emitter is, ``(x, y)``
    :param aspect: how much the up-and-down part of the starting speed is squashed (cells are
        taller than wide)
    :param inherit: the share of the emitter's own movement each new particle starts with
    :param max_particles: the most alive at once
    """

    def __init__(self, shape: Shape | None = None, rate: float = 20.0, burst: int = 0, duration: float | None = None,
                 life: tuple[float, float] = (0.6, 1.2), speed: tuple[float, float] = (2.0, 6.0),
                 angle: "tuple[float, float] | str" = (0.0, 360.0), spread: float = 0.0,
                 behaviours: Iterable[Behaviour] = (),
                 colors: Sequence[str] = ("#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a2a14"),
                 glyphs: str = "✦*·", glyph_by: str = "life", fast: float = 20.0, trail: int = 0,
                 mode: str = "over", layer: int = 0, on_death: "tuple[Emitter, int] | None" = None,
                 on_hit: "tuple[Emitter, int] | None" = None, at: tuple[float, float] = (0.0, 0.0),
                 aspect: float = 0.5, inherit: float = 0.0, max_particles: int = 2000, name: str = ""):
        if rate < 0 or burst < 0:
            raise HearthValueError("rate and burst can't be negative", value=(rate, burst))
        for label, pair in (("life", life), ("speed", speed)):
            if len(pair) != 2 or pair[0] < 0 or pair[1] < pair[0]:
                raise HearthValueError(f"{label} is (low, high), both 0 or more", value=pair)
        if isinstance(angle, str) and angle not in ("out", "in"):
            raise HearthValueError(f"angle is (from, to) degrees, \"out\" or \"in\", not {angle!r}", value=angle)
        if glyph_by not in ("life", "speed", "direction", "random"):
            raise HearthValueError(f"unknown glyph_by {glyph_by!r}", hint="life, speed, direction or random")
        if mode not in MODES:
            raise HearthValueError(f"unknown blend mode {mode!r}", hint=", ".join(MODES))
        if not colors or not glyphs:
            raise HearthValueError("an emitter needs at least one colour and one glyph")
        for label, sub in (("on_death", on_death), ("on_hit", on_hit)):
            if sub is not None and (len(sub) != 2 or not isinstance(sub[0], Emitter)):
                raise HearthValueError(f"{label} is (emitter, how many)", value=sub)
        self.shape = shape or Point()
        self.rate, self.burst_n, self.duration = float(rate), int(burst), duration
        self.life, self.speed, self.angle, self.spread = life, speed, angle, float(spread)
        self.behaviours = list(behaviours)
        self.colors = [c.lower() for c in colors]
        self.ramp: list[RGB] = _ramp([_rgb(c) for c in self.colors], _STEPS)
        if glyph_by == "direction" and len(glyphs) != 4:
            glyphs = DIRECTION_GLYPHS
        self.glyphs, self.glyph_by, self.fast = glyphs, glyph_by, float(fast)
        self.trail, self.mode, self.layer = int(trail), mode, layer
        self.on_death, self.on_hit = on_death, on_hit
        self.x, self.y = float(at[0]), float(at[1])
        self.aspect, self.inherit = float(aspect), float(inherit)
        self.max, self.name = int(max_particles), name
        self.rng = random.Random(0)
        self.system: "ParticleSystem | None" = None
        self.running, self.t, self._carry = True, 0.0, 0.0
        self._last = (self.x, self.y)
        self._styles: dict[RGB, Style] = {}
        self._bounce = next((b for b in self.behaviours if isinstance(b, Bounce)), None)
        # the pool: one list per value, the first n alive
        self.n = 0
        self.xs: list[float] = []
        self.ys: list[float] = []
        self.vx: list[float] = []
        self.vy: list[float] = []
        self.age: list[float] = []
        self.lives: list[float] = []
        self.pick: list[float] = []
        self._started = False

    def __len__(self) -> int:
        return self.n

    @property
    def done(self) -> bool:
        """Stopped, and every particle gone."""
        return not self.running and self.n == 0

    def stop(self) -> None:
        """No new particles; the ones flying live out their lives."""
        self.running = False

    def move(self, x: float, y: float) -> None:
        """Put the emitter somewhere else (``inherit`` passes its movement on to new particles)."""
        self.x, self.y = float(x), float(y)

    def clone(self, **changes: Any) -> "Emitter":
        """A fresh emitter like this one (behaviours shared), with ``changes`` to its settings."""
        kw = dict(shape=self.shape, rate=self.rate, burst=self.burst_n, duration=self.duration, life=self.life,
                  speed=self.speed, angle=self.angle, spread=self.spread, behaviours=self.behaviours,
                  colors=self.colors, glyphs=self.glyphs, glyph_by=self.glyph_by, fast=self.fast, trail=self.trail,
                  mode=self.mode, layer=self.layer, on_death=self.on_death, on_hit=self.on_hit, at=(self.x, self.y),
                  aspect=self.aspect, inherit=self.inherit, max_particles=self.max, name=self.name)
        kw.update(changes)
        return Emitter(**kw)

    # --------------------------------------------------------------- spawning
    def emit(self, n: int, x: float | None = None, y: float | None = None, vx: float = 0.0, vy: float = 0.0) -> int:
        """``n`` particles now (from the emitter, or born around ``x, y``), starting with ``vx,
        vy`` on top of their own speed. Returns how many there was room for."""
        bx = self.x if x is None else x
        by = self.y if y is None else y
        room = self.max - self.n
        if self.system is not None:
            room = min(room, self.system.room)
        n = max(0, min(int(n), room))
        r, shape, aspect = self.rng, self.shape, self.aspect
        lo, hi = self.speed
        out = self.angle if isinstance(self.angle, str) else None
        for _ in range(n):
            sx, sy, normal = shape.sample(r)
            if out is not None and normal is not None:
                a = math.atan2(normal[1], normal[0]) + math.radians(r.uniform(-self.spread, self.spread))
                if out == "in":
                    a += math.pi
            elif out is not None:
                a = r.uniform(0, math.tau)
            else:
                a = math.radians(r.uniform(*self.angle) + r.uniform(-self.spread, self.spread))
            sp = r.uniform(lo, hi)
            self._push(bx + sx, by + sy, math.cos(a) * sp + vx, math.sin(a) * sp * aspect + vy,
                       r.uniform(*self.life), r.random())
        if self.system is not None:
            self.system._alive += n
        return n

    def _push(self, x, y, vx, vy, life, pick) -> None:
        i = self.n
        if i < len(self.xs):
            self.xs[i], self.ys[i], self.vx[i], self.vy[i] = x, y, vx, vy
            self.age[i], self.lives[i], self.pick[i] = 0.0, max(0.01, life), pick
        else:
            self.xs.append(x)
            self.ys.append(y)
            self.vx.append(vx)
            self.vy.append(vy)
            self.age.append(0.0)
            self.lives.append(max(0.01, life))
            self.pick.append(pick)
        self.n = i + 1

    def _kill(self, i: int) -> None:
        """Swap the last particle into ``i`` (the pool keeps the live ones first)."""
        j = self.n - 1
        if i != j:
            self.xs[i], self.ys[i], self.vx[i], self.vy[i] = self.xs[j], self.ys[j], self.vx[j], self.vy[j]
            self.age[i], self.lives[i], self.pick[i] = self.age[j], self.lives[j], self.pick[j]
        self.n = j

    # ---------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        """Emit, run the behaviours, move, age, and retire the dead (setting off ``on_death``)."""
        dt = max(0.0, min(dt, 0.1))                 # a hitch doesn't fling them across the screen
        if not self._started:
            self._started = True
            if self.burst_n:
                self.emit(self.burst_n)
        mvx = mvy = 0.0
        if dt > 0 and self.inherit:
            mvx, mvy = (self.x - self._last[0]) / dt * self.inherit, (self.y - self._last[1]) / dt * self.inherit
        self._last = (self.x, self.y)
        self.t += dt
        if self.running and ((self.duration is not None and self.t >= self.duration) or not self.rate):
            self.running = False                    # (a burst with no rate is done when they are)
        if self.running and self.rate:
            self._carry += self.rate * dt
            k = int(self._carry)
            self._carry -= k
            if k:
                self.emit(k, vx=mvx, vy=mvy)
        for b in self.behaviours:
            if b is not self._bounce:
                b.apply(self, dt)
        xs, ys, vx, vy, age = self.xs, self.ys, self.vx, self.vy, self.age
        bounce, hits = self._bounce, []
        for i in range(self.n):
            ox, oy = xs[i], ys[i]
            xs[i] = ox + vx[i] * dt
            ys[i] = oy + vy[i] * dt
            age[i] += dt
            if bounce is not None and bounce.collide(self, i, ox, oy) and self.on_hit is not None:
                hits.append((xs[i], ys[i]))
        deaths = []
        i, life = 0, self.lives
        while i < self.n:
            if age[i] >= life[i]:
                if self.on_death is not None:
                    deaths.append((xs[i], ys[i]))
                self._kill(i)
                if self.system is not None:
                    self.system._alive -= 1
            else:
                i += 1
        if self.system is not None:
            for x, y in hits:
                self._child(self.on_hit[0]).emit(self.on_hit[1], x, y)
            for x, y in deaths:
                self._child(self.on_death[0]).emit(self.on_death[1], x, y)

    def _child(self, template: "Emitter") -> "Emitter":
        """The emitter this one's ``on_death`` / ``on_hit`` particles go into (one for each, kept
        while it's busy, so a shower of sparks doesn't make an emitter per spark)."""
        kids = self.__dict__.setdefault("_kids", {})
        e = kids.get(id(template))
        system = self.system
        if e is None or e.system is not system or e not in system.emitters:
            e = kids[id(template)] = system.add(template.clone(rate=0.0, burst=0, duration=None, at=(self.x, self.y)))
            e._started = True
        return e

    # ------------------------------------------------------------------ draw
    def _style(self, rgb: RGB) -> Style:
        st = self._styles.get(rgb)
        if st is None:
            st = self._styles[rgb] = Style(fg=Color("rgb", rgb))
        return st

    def glyph(self, i: int) -> str:
        """The glyph particle ``i`` shows now."""
        g = self.glyphs
        if len(g) == 1:
            return g
        by = self.glyph_by
        if by == "life":
            k = self.age[i] / self.lives[i]
        elif by == "speed":
            k = math.hypot(self.vx[i], self.vy[i] * 2) / self.fast
        elif by == "random":
            k = self.pick[i]
        else:
            a = math.degrees(math.atan2(self.vy[i] * 2, self.vx[i])) % 180
            return g[int((a + 22.5) // 45) % 4]
        return g[min(len(g) - 1, max(0, int(k * len(g))))]

    def color(self, i: int) -> RGB:
        """The colour particle ``i`` is now."""
        return self.ramp[min(_STEPS - 1, int(self.age[i] / self.lives[i] * _STEPS))]


def _ramp(colors: list[RGB], steps: int) -> list[RGB]:
    if len(colors) == 1:
        return colors * steps
    out = []
    for s in range(steps):
        pos = s / (steps - 1) * (len(colors) - 1)
        i = min(int(pos), len(colors) - 2)
        f = pos - i
        a, b = colors[i], colors[i + 1]
        out.append((round(a[0] + (b[0] - a[0]) * f), round(a[1] + (b[1] - a[1]) * f), round(a[2] + (b[2] - a[2]) * f)))
    return out


def _add(a: RGB, b: RGB, k: float = 1.0) -> RGB:
    return (min(255, int(a[0] + b[0] * k)), min(255, int(a[1] + b[1] * k)), min(255, int(a[2] + b[2] * k)))


# ------------------------------------------------------------------------------ system
class ParticleSystem:
    """Every emitter of a scene, updated and drawn together.

    :param max_particles: the most alive at once across every emitter (new ones wait for room)
    :param seed: makes everything random repeatable (each emitter gets its own stream from it)
    """

    def __init__(self, max_particles: int = 6000, seed: int | None = None):
        if max_particles < 1:
            raise HearthValueError("max_particles must be 1 or more", value=max_particles)
        self.max = int(max_particles)
        self.rng = random.Random(seed)
        self.emitters: list[Emitter] = []
        self._alive = 0

    def __len__(self) -> int:
        return self._alive

    @property
    def count(self) -> int:
        """Particles alive."""
        return self._alive

    @property
    def room(self) -> int:
        return self.max - self._alive

    def add(self, emitter: Emitter) -> Emitter:
        """Start an emitter (it gets its own random stream from the system's seed). Returns it."""
        if emitter.system is not None and emitter.system is not self:
            raise HearthValueError("that emitter belongs to another particle system; clone() it")
        emitter.system = self
        emitter.rng = random.Random(self.rng.getrandbits(32))
        self._alive += emitter.n
        if emitter not in self.emitters:
            self.emitters.append(emitter)
        return emitter

    def remove(self, emitter: Emitter) -> None:
        """Take an emitter away at once, particles and all."""
        if emitter in self.emitters:
            self.emitters.remove(emitter)
            self._alive -= emitter.n
            emitter.system = None

    def spawn(self, template: Emitter, n: int, x: float, y: float) -> Emitter:
        """A one-off burst of ``n`` of ``template``'s particles at ``x, y`` (an explosion, a puff
        where a spark lands). Returns the emitter, which goes when they're gone."""
        e = template.clone(rate=0.0, burst=int(n), duration=0.0, at=(x, y))
        return self.add(e)

    def clear(self) -> None:
        """Every emitter and particle gone."""
        for e in self.emitters:
            e.system = None
        self.emitters.clear()
        self._alive = 0

    def update(self, dt: float) -> None:
        """Move everything on by ``dt`` seconds; finished emitters are dropped."""
        for e in list(self.emitters):
            e.update(dt)
        self.emitters = [e for e in self.emitters if not e.done]

    # ------------------------------------------------------------------ draw
    def draw(self, s, origin: tuple[float, float] = (0, 0), layer: int | None = None) -> int:
        """Draw the particles (of one ``layer``, or all) onto a surface, with the world's
        ``origin`` (a camera's) at the surface's top-left. Returns how many cells were drawn."""
        buf, rect, clip = s.buffer, s.rect, s.clip
        ox, oy = origin
        drawn = 0
        for e in self.emitters:
            if layer is not None and e.layer != layer:
                continue
            drawn += self._draw_emitter(e, buf, rect, clip, ox, oy)
        return drawn

    def _draw_emitter(self, e: Emitter, buf, rect, clip, ox: float, oy: float) -> int:
        mode, drawn = e.mode, 0
        cx0, cy0, cx1, cy1 = clip.x, clip.y, clip.x + clip.w, clip.y + clip.h
        bx, by = rect.x - ox, rect.y - oy
        width = buf.width
        for i in range(e.n):
            rgb = e.color(i)
            fade = 1.0 - e.age[i] / e.lives[i]
            if e.trail:
                drawn += self._trail(e, i, rgb, buf, bx, by, (cx0, cy0, cx1, cy1))
            ax, ay = int(math.floor(e.xs[i] + bx + 0.5)), int(math.floor(e.ys[i] + by + 0.5))
            if not (cx0 <= ax < cx1 and cy0 <= ay < cy1):
                continue
            ch = e.glyph(i)
            if mode == "over":
                st = e._style(rgb)
            else:
                _old_ch, old = buf.get(ax, ay)
                under_fg = old.fg.value if old.fg is not None and old.fg.kind == "rgb" else (0, 0, 0)
                fg = _add(under_fg, rgb, 0.6 + 0.4 * fade) if mode == "add" else rgb
                bg = None
                if mode == "glow":
                    under_bg = old.bg.value if old.bg is not None and old.bg.kind == "rgb" else (0, 0, 0)
                    bg = Color("rgb", _add(under_bg, rgb, 0.35 * fade))
                st = Style(fg=Color("rgb", fg), bg=bg)
            buf._set(ay * width + ax, ax, ch, st)
            drawn += 1
        return drawn

    def _trail(self, e: Emitter, i: int, rgb: RGB, buf, bx: float, by: float, box) -> int:
        """Dots back along where the particle came from, dimming."""
        cx0, cy0, cx1, cy1 = box
        vx, vy = e.vx[i], e.vy[i]
        sp = math.hypot(vx, vy * 2)
        if sp < 0.5:
            return 0
        drawn, x, y = 0, e.xs[i], e.ys[i]
        ux, uy = vx / sp, vy / sp
        seen = set()
        for step in range(1, e.trail + 1):
            tx, ty = x - ux * step, y - uy * step
            ax, ay = int(math.floor(tx + bx + 0.5)), int(math.floor(ty + by + 0.5))
            if (ax, ay) in seen or not (cx0 <= ax < cx1 and cy0 <= ay < cy1):
                continue
            seen.add((ax, ay))
            k = 1 - step / (e.trail + 1)
            dim = (int(rgb[0] * k * 0.7), int(rgb[1] * k * 0.7), int(rgb[2] * k * 0.7))
            buf._set(ay * buf.width + ax, ax, "·", e._style(dim))
            drawn += 1
        return drawn


# ------------------------------------------------------------------------- ready-made
def _make(defaults: dict[str, Any], at: tuple[float, float], changes: dict[str, Any]) -> Emitter:
    more = changes.pop("add_behaviours", None)
    kw = {**defaults, **changes}
    if more:
        kw["behaviours"] = list(kw.get("behaviours", ())) + list(more)
    kw["at"] = at
    return Emitter(**kw)


def spark(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """A shower of bright sparks that fall and bounce (give ``floor``: the row they land on)."""
    floor = changes.pop("floor", None)
    return _make(dict(rate=0, burst=40, life=(0.4, 0.9), speed=(8, 22), angle=(200, 340), glyph_by="direction",
                      behaviours=[Gravity(30), Drag(1.2)] + ([Bounce(floor=floor, bounce=0.35)] if floor else []),
                      colors=("#ffffff", "#ffe08a", "#ff9a3a", "#a03000"), mode="add", name="spark"), at, changes)


def ember(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Embers drifting up and wandering, from a ``width`` of fire."""
    w = changes.pop("width", 6)
    return _make(dict(shape=Rect(w, 0.5), rate=10, life=(1.5, 3.0), speed=(1, 3), angle=(250, 290),
                      behaviours=[Gravity(-1.5), Turbulence(5, scale=4, seed=1), Drag(0.6)], glyphs="•·",
                      colors=("#fff0b0", "#ffb040", "#e04a1a", "#5a1a0a"), mode="glow", name="ember"), at, changes)


def flame(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """A fire ``width`` cells across, licking upwards."""
    w = changes.pop("width", 4)
    return _make(dict(shape=Rect(w, 0.5), rate=50 * max(1, w / 4), life=(0.4, 0.9), speed=(3, 7), angle=(255, 285),
                      behaviours=[Gravity(-6), Turbulence(6, scale=2, speed=2, seed=2), Drag(1.5)],
                      glyphs="▲^'·", colors=("#fff6c8", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a1a0a"),
                      mode="glow", name="flame"), at, changes)


def smoke(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Smoke rising, curling and spreading as it thins."""
    return _make(dict(shape=Rect(2, 0.5), rate=6, life=(2.0, 4.0), speed=(0.5, 1.5), angle=(260, 280),
                      behaviours=[Gravity(-1.2), Turbulence(3, scale=6, speed=0.4, seed=3), Wind(0.6), Drag(0.8)],
                      glyphs="@Oo°·", colors=("#8a827a", "#5a5450", "#33302e"), name="smoke"), at, changes)


def dust(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """A puff of dust (a landing, a footstep, a hit on stone), settling low."""
    return _make(dict(shape=Rect(2, 0), rate=0, burst=14, life=(0.3, 0.8), speed=(2, 6), angle=(190, 350),
                      behaviours=[Gravity(6), Drag(4)], glyphs="°·", colors=("#c8b08a", "#8a7a5a", "#4a4030"),
                      name="dust"), at, changes)


def debris(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Chunks thrown out that fall and tumble (give ``floor`` to have them land)."""
    floor = changes.pop("floor", None)
    return _make(dict(rate=0, burst=16, life=(0.8, 1.6), speed=(6, 16), angle=(200, 340), glyph_by="random",
                      behaviours=[Gravity(35)] + ([Bounce(floor=floor, bounce=0.3, friction=0.5)] if floor else []),
                      glyphs="▪▫▴▘▝", colors=("#b0a090", "#7a6a5a", "#4a4038"), name="debris"), at, changes)


def ash(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Grey ash drifting down over a ``width``."""
    w = changes.pop("width", 60)
    return _make(dict(shape=Rect(w, 0), rate=w / 6, life=(4, 7), speed=(0.5, 1.5), angle=(80, 100),
                      behaviours=[Turbulence(1.5, scale=8, seed=4), Wind(0.4, gusts=0.6, seed=4)], glyphs="·˙",
                      colors=("#9a9490", "#6a6460", "#3a3634"), name="ash"), at, changes)


def splash(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Water thrown up where something lands in it, falling back (``floor``: the water's top)."""
    floor = changes.pop("floor", None)
    return _make(dict(shape=Rect(2, 0), rate=0, burst=24, life=(0.5, 1.0), speed=(6, 14), angle=(220, 320),
                      behaviours=[Gravity(30)] + ([Bounce(floor=floor, kill=True)] if floor else []),
                      glyphs="°'.", colors=("#e0f4ff", "#8ac8f0", "#3a78b0"), mode="add", name="splash"), at, changes)


def bubble(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Bubbles rising and wobbling."""
    return _make(dict(shape=Rect(4, 0), rate=3, life=(2, 4), speed=(1, 2), angle=(265, 275),
                      behaviours=[Gravity(-1), Turbulence(2, scale=2, speed=1, seed=5)], glyphs="oO°",
                      glyph_by="random", colors=("#c8f0ff", "#8ac8e8", "#4a88b0"), name="bubble"), at, changes)


def ice_shard(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Shards of ice bursting outwards and slowing hard."""
    return _make(dict(shape=Ring(1), rate=0, burst=24, life=(0.4, 0.9), speed=(10, 24), angle="out",
                      behaviours=[Drag(4)], glyph_by="direction",
                      colors=("#ffffff", "#c8f0ff", "#6ab8ff", "#1a3a6a"), mode="add", name="ice_shard"), at, changes)


def frost_mist(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Cold mist spreading low and slowly over a ``width``."""
    w = changes.pop("width", 10)
    return _make(dict(shape=Rect(w, 1), rate=w, life=(1.5, 3.0), speed=(0.3, 1.5), angle=(160, 200), spread=180,
                      behaviours=[Turbulence(1.5, scale=5, speed=0.3, seed=6), Drag(1)], glyphs="░·",
                      colors=("#e8f8ff", "#a8d8f0", "#5a88a8"), mode="glow", name="frost_mist"), at, changes)


def leaf(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Autumn leaves tumbling down across a ``width``, blown about."""
    w = changes.pop("width", 60)
    return _make(dict(shape=Rect(w, 0), rate=w / 20, life=(5, 8), speed=(1, 2), angle=(80, 100), glyph_by="random",
                      behaviours=[Gravity(0.6), Wind(1.5, gusts=0.8, seed=7), Turbulence(3, scale=5, seed=7),
                                  Drag(0.8)],
                      glyphs="❦❧♣⁎", colors=("#e8a040", "#c86a2a", "#8a4a1a"), name="leaf"), at, changes)


def petal(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Blossom petals drifting on the wind across a ``width``."""
    w = changes.pop("width", 60)
    return _make(dict(shape=Rect(w, 0), rate=w / 12, life=(5, 8), speed=(1, 2), angle=(70, 110), glyph_by="random",
                      behaviours=[Gravity(0.3), Wind(2, gusts=0.7, seed=8), Turbulence(2.5, scale=4, seed=8),
                                  Drag(0.8)],
                      glyphs="✿❀·", colors=("#ffe0ec", "#ffb0cc", "#e07aa0"), name="petal"), at, changes)


def snowflake(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Snow falling softly across a ``width``."""
    w = changes.pop("width", 60)
    return _make(dict(shape=Rect(w, 0), rate=w / 3, life=(6, 10), speed=(1, 2), angle=(85, 95), glyph_by="random",
                      behaviours=[Turbulence(1.5, scale=6, seed=9), Wind(0.3, gusts=0.5, seed=9)], glyphs="*·❄",
                      colors=("#ffffff", "#e0ecff", "#a8c0e0"), name="snowflake"), at, changes)


def raindrop(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Rain across a ``width``, slanting with ``wind``; give ``floor`` for little splashes."""
    w, floor, wind = changes.pop("width", 60), changes.pop("floor", None), changes.pop("wind", 4.0)
    hit = (splash(burst=0, life=(0.15, 0.3), speed=(2, 4)), 2) if floor else None
    return _make(dict(shape=Rect(w, 0), rate=w * 1.5, life=(1, 1.6), speed=(26, 30), angle=(88, 92),
                      behaviours=[Wind(wind)] + ([Bounce(floor=floor, kill=True)] if floor else []),
                      glyph_by="direction", colors=("#a8c8f0", "#5a7aa8"), on_hit=hit, name="raindrop"), at, changes)


def magic_mote(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Twinkling motes swirling round a point (a spell, a shrine, a fairy)."""
    return _make(dict(shape=Circle(4), rate=12, life=(1, 2), speed=(0, 1),
                      behaviours=[Orbit(at, 0.3), Turbulence(1.5, scale=2, speed=1, seed=10)], glyphs="✦✧·",
                      colors=("#ffffff", "#c8a0ff", "#7a5aff", "#2a1a6a"), mode="glow", name="magic_mote"), at, changes)


def rune(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Runes rising slowly from a circle on the ground and fading."""
    return _make(dict(shape=Ring(4, aspect=0.4), rate=8, life=(1.2, 2.0), speed=(0.5, 1), angle=(268, 272),
                      glyph_by="random", glyphs="ᚠᚢᚦᚨᚱᚲᚷᚹᚺᚾ", colors=("#e0d0ff", "#a080ff", "#4a2a9a"), mode="glow",
                      name="rune"), at, changes)


def energy_arc(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Crackling energy along a line from ``at`` to ``to`` (relative to ``at``)."""
    tx, ty = changes.pop("to", (12.0, 0.0))
    return _make(dict(shape=Line(0, 0, tx, ty), rate=50, life=(0.05, 0.15), speed=(0, 3), glyph_by="random",
                      glyphs="╱╲─│⚡", colors=("#ffffff", "#c8e8ff", "#5aa8ff"), mode="glow", name="energy_arc"),
                 at, changes)


def shockwave(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """A ring blasting outwards from a point and fading."""
    r = changes.pop("radius", 1.0)
    return _make(dict(shape=Ring(r), rate=0, burst=72, life=(0.35, 0.45), speed=(22, 24), angle="out",
                      behaviours=[Drag(2.5)], glyph_by="direction", colors=("#ffffff", "#ffe0a0", "#a06030"),
                      mode="add", name="shockwave"), at, changes)


def hit_spark(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """The quick flash of a blow landing: a few sharp streaks, gone in a moment."""
    return _make(dict(rate=0, burst=10, life=(0.08, 0.2), speed=(10, 20), glyph_by="direction",
                      colors=("#ffffff", "#ffe08a", "#ff7a3a"), mode="add", name="hit_spark"), at, changes)


def heal_glow(at=(0.0, 0.0), **changes: Any) -> Emitter:
    """Soft green motes rising round someone being healed."""
    return _make(dict(shape=Rect(4, 2), rate=14, life=(0.8, 1.6), speed=(1, 2.5), angle=(262, 278),
                      behaviours=[Gravity(-2), Drag(0.5)], glyphs="+✚·", colors=("#ffffff", "#c8ffb0", "#5acf6a",
                                                                                 "#1a5a2a"),
                      mode="glow", name="heal_glow"), at, changes)


#: The ready-made particles, by name: ``PRESETS["flame"](at=(x, y), width=6)``. Each call makes
#: a fresh emitter (with its own behaviours); keywords change any :class:`Emitter` setting.
PRESETS: dict[str, Callable[..., Emitter]] = {f.__name__: f for f in (
    spark, ember, flame, smoke, dust, debris, ash, splash, bubble, ice_shard, frost_mist, leaf, petal, snowflake,
    raindrop, magic_mote, rune, energy_arc, shockwave, hit_spark, heal_glow)}


def preset(name: str, at: tuple[float, float] = (0.0, 0.0), **changes: Any) -> Emitter:
    """A ready-made emitter from :data:`PRESETS` by name."""
    if name not in PRESETS:
        from difflib import get_close_matches
        close = get_close_matches(name, PRESETS, 1)
        raise HearthValueError(f"no particles called {name!r}",
                               hint=f"did you mean {close[0]!r}?" if close else ", ".join(PRESETS))
    return PRESETS[name](at, **changes)


# ------------------------------------------------------------------------ shapes and behaviours as data
#: Shapes by name, for describing an emitter as data: ``{"Ring": {"radius": 3}}``.
SHAPES: dict[str, type] = {c.__name__: c for c in (Point, Line, Circle, Ring, Rect, Cone, Path, Outline)}
#: Behaviours by name, for data: ``{"Gravity": {"strength": 12}}``. Ones that act towards
#: something take ``"target": [x, y]`` (or a name a caller resolves, such as ``"target"``).
BEHAVIOURS: dict[str, type] = {c.__name__: c for c in (Gravity, Drag, Wind, Attract, Vortex, Turbulence, Orbit,
                                                         Homing, Bounce)}


def _one(spec: dict, table: dict[str, type], what: str) -> tuple[type, dict]:
    if not isinstance(spec, dict) or len(spec) != 1:
        raise HearthValueError(f"a {what} is {{name: {{settings}}}}, not {spec!r}", value=spec)
    (name, kw), = spec.items()
    if name not in table:
        raise HearthValueError(f"no {what} called {name!r}", hint=", ".join(table), value=spec)
    if not isinstance(kw, dict):
        raise HearthValueError(f"a {what}'s settings are a dict, not {kw!r}", value=spec)
    return table[name], kw


def shape_from_data(spec: dict) -> Shape:
    """A shape from data: ``{"Ring": {"radius": 3, "width": 1}}``."""
    cls, kw = _one(spec, SHAPES, "shape")
    try:
        return cls(**kw)
    except TypeError as e:
        raise HearthValueError(f"{cls.__name__} doesn't take those settings: {e}", value=spec) from e


def behaviour_from_data(spec: dict, places: Callable[[str], Any] | None = None) -> Behaviour:
    """A behaviour from data: ``{"Attract": {"target": "caster", "strength": 30}}``. A
    ``target`` that's a name is looked up with ``places(name)`` (a :class:`~hearthglyph.term.
    abilityfx.Cast` turns ``"caster"`` into wherever the caster is)."""
    cls, kw = _one(spec, BEHAVIOURS, "behaviour")
    kw = dict(kw)
    t = kw.get("target")
    if isinstance(t, str):
        if places is None:
            raise HearthValueError(f"nothing to say where {t!r} is", value=spec)
        name = t
        kw["target"] = lambda: places(name)
    elif isinstance(t, list):
        kw["target"] = tuple(t)
    if isinstance(kw.get("walls"), list):
        kw["walls"] = tuple(kw["walls"])
    try:
        return cls(**kw)
    except TypeError as e:
        raise HearthValueError(f"{cls.__name__} doesn't take those settings: {e}", value=spec) from e


def changes_from_data(changes: dict, places: Callable[[str], Any] | None = None) -> dict:
    """Emitter settings from data, as an ability's cues hold them: ``"shape"`` and
    ``"behaviours"`` (replacing the preset's) or ``"add_behaviours"`` (on top of them) become
    objects, and lists become the pairs emitters take."""
    out = dict(changes)
    if "shape" in out:
        out["shape"] = shape_from_data(out["shape"])
    for key in ("behaviours", "add_behaviours"):
        if key in out:
            if not isinstance(out[key], list):
                raise HearthValueError(f"{key} is a list of behaviours", value=out[key])
            out[key] = [behaviour_from_data(b, places) for b in out[key]]
    for key in ("life", "speed", "at"):
        if isinstance(out.get(key), list):
            out[key] = tuple(out[key])
    return out
