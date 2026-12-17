"""Effects in pixels: a particle system, and lightning, lasers, explosions, shockwaves, auras,
trails, portals, light rays and dramatic entrances built on it. Everything draws on a
:class:`~hearthglyph.term.pixels.PixelCanvas`, blends its colours (glowing things add light,
smoke mixes in), can light a :class:`~hearthglyph.term.light.LightMap`, and can ask for a screen
flash or shake.

Particles come from an :class:`Emitter`, or from one of the ready-made :data:`PRESETS`::

    fx = FX()
    fx.add(emitter("embers", x=40, y=60))                  # keeps going until stopped
    fx.add(Lightning((10, 0), (70, 58), branches=3))       # strikes, flickers, fades
    fx.add(Beam((8, 30), (90, 30), color="#ff3a5a"))        # charges, fires, fades
    fx.add(Explosion(60, 40, radius=14))
    fx.update(dt)
    fx.draw(canvas)                                         # after drawing the scene
    fx.light(lightmap, cell=8)                              # effects light what's round them
    flash, trauma = fx.flash, fx.take_trauma()             # for a screen flash and a Shake

Coordinates are pixels on the canvas, angles degrees (0 right, 90 down). Effects that are done
are dropped by :class:`FX`. With :func:`~hearthglyph.term.motion.reduce_motion` on there's no
screen flash or shake and lightning strikes once without flickering; the particles still move.
"""
from __future__ import annotations

import math
import random
from typing import Any, Callable, Sequence

from ..errors import HearthValueError
from .light import Light
from .motion import reduce_motion

__all__ = ["Emitter", "PRESETS", "emitter", "Effect", "Lightning", "Beam", "Explosion", "Shockwave", "Aura",
           "Trail", "Portal", "Rays", "Entrance", "Slash", "Projectile", "Delay", "FX", "blend", "draw_line", "EFFECTS"]

Point = tuple[float, float]
RGB = tuple[int, int, int]


# ------------------------------------------------------------------------ colours and pixels
def _rgb(c: str) -> RGB:
    h = c.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(max(0, min(255, int(r + 0.5))), max(0, min(255, int(g + 0.5))),
                                        max(0, min(255, int(b + 0.5))))


_BLEND: dict[tuple, str] = {}


def blend(under: str | None, over: str, k: float, mode: str = "add") -> str:
    """``over`` laid on ``under`` with strength ``k`` (0 to 1): ``"add"`` lights it up (glows,
    sparks), ``"mix"`` covers it partly (smoke, dust), ``"solid"`` replaces it."""
    if mode == "solid" or under is None and mode == "mix":
        return over
    key = (under, over, int(k * 32), mode)
    hit = _BLEND.get(key)
    if hit is not None:
        return hit
    if len(_BLEND) > 50000:
        _BLEND.clear()
    q = key[2] / 32
    o = _rgb(over)
    u = _rgb(under) if under is not None else (0, 0, 0)
    if mode == "add":
        out = _hex(u[0] + o[0] * q, u[1] + o[1] * q, u[2] + o[2] * q)
    else:
        out = _hex(u[0] + (o[0] - u[0]) * q, u[1] + (o[1] - u[1]) * q, u[2] + (o[2] - u[2]) * q)
    _BLEND[key] = out
    return out


def _put(canvas, x: float, y: float, color: str, k: float = 1.0, mode: str = "add") -> None:
    xi, yi = int(math.floor(x)), int(math.floor(y))
    if 0 <= xi < canvas.width and 0 <= yi < canvas.height and k > 0:
        i = yi * canvas.width + xi
        canvas.px[i] = blend(canvas.px[i], color, min(1.0, k), mode)


def draw_line(canvas, a: Point, b: Point, color: str, k: float = 1.0, mode: str = "add", glow: float = 0.0,
              glow_color: str | None = None) -> None:
    """A line of pixels from ``a`` to ``b`` (with ``glow``, a fainter edge beside it)."""
    x0, y0 = a
    x1, y1 = b
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    for i in range(n + 1):
        t = i / max(1, n)
        x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        _put(canvas, x, y, color, k, mode)
        if glow:
            gc = glow_color or color
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                _put(canvas, x + dx, y + dy, gc, k * glow, "add")


def _ramp(colors: Sequence[str], k: float) -> str:
    if len(colors) == 1:
        return colors[0]
    pos = min(0.9999, max(0.0, k)) * (len(colors) - 1)
    i = int(pos)
    f = pos - i
    if f < 0.02:
        return colors[i]
    a, b = _rgb(colors[i]), _rgb(colors[i + 1])
    return _hex(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f)


# ------------------------------------------------------------------------ particles
class Emitter:
    """Particles from a point (or an area): sparks, embers, smoke, rain…

    :param rate: particles a second while it's running (``burst`` adds some at once)
    :param life: ``(shortest, longest)`` seconds each lives
    :param speed: ``(slowest, fastest)`` pixels a second
    :param angle: ``(from, to)`` degrees they set off at (0 right, 90 down)
    :param gravity: pixels a second² pulling down (negative rises)
    :param drag: how quickly they slow (0 not at all, 3 a lot)
    :param wind: pixels a second² pushing sideways
    :param colors: colours over each particle's life, first to last
    :param size: ``(at birth, at death)`` in pixels (1 to 3)
    :param shape: ``"dot"``, ``"spark"`` (a streak along its motion) or ``"flake"`` (drifts side to side)
    :param mode: ``"add"`` (glows), ``"mix"`` (covers, like smoke) or ``"solid"``
    :param area: ``(width, height)`` they're born across, centred on the emitter
    :param glow: how much light each one gives (0: none) when lighting a :class:`LightMap`
    :param duration: seconds it runs, then stops (None: until :meth:`stop`)
    """

    def __init__(self, x: float = 0.0, y: float = 0.0, rate: float = 30.0, life: tuple[float, float] = (0.5, 1.2),
                 speed: tuple[float, float] = (10.0, 30.0), angle: tuple[float, float] = (0.0, 360.0),
                 gravity: float = 0.0, drag: float = 0.0, wind: float = 0.0,
                 colors: Sequence[str] = ("#fff0b0", "#ffcf5a", "#ff8c42", "#a02000"),
                 size: tuple[float, float] = (1.0, 1.0), shape: str = "dot", mode: str = "add",
                 area: tuple[float, float] = (0.0, 0.0), glow: float = 0.0, duration: float | None = None,
                 burst: int = 0, max_particles: int = 1200, fade: bool = True, seed: int | None = None):
        if rate < 0:
            raise HearthValueError("rate can't be negative", value=rate)
        for name, pair in (("life", life), ("speed", speed), ("size", size)):
            if len(pair) != 2 or pair[0] < 0 or (name != "size" and pair[1] < pair[0]):
                raise HearthValueError(f"{name} is (low, high), both 0 or more", value=pair)
        if shape not in ("dot", "spark", "flake"):
            raise HearthValueError(f"unknown shape {shape!r}", hint="dot, spark or flake")
        if mode not in ("add", "mix", "solid"):
            raise HearthValueError(f"unknown blend mode {mode!r}", hint="add, mix or solid")
        if not colors:
            raise HearthValueError("an emitter needs at least one colour")
        self.x, self.y = float(x), float(y)
        self.rate, self.life, self.speed, self.angle = float(rate), life, speed, angle
        self.gravity, self.drag, self.wind = gravity, drag, wind
        self.colors = [c.lower() for c in colors]
        self.size, self.shape, self.mode, self.area, self.glow = size, shape, mode, area, glow
        self.duration, self.max, self.fade = duration, max_particles, fade
        self.rng = random.Random(seed)
        self.running = True
        self.t = 0.0
        self._carry = 0.0
        # one list per property: quicker than an object per particle
        self.px: list[float] = []
        self.py: list[float] = []
        self.vx: list[float] = []
        self.vy: list[float] = []
        self.age: list[float] = []
        self.lifes: list[float] = []
        self.phase: list[float] = []
        if burst:
            self.burst(burst)

    def __len__(self) -> int:
        return len(self.px)

    @property
    def done(self) -> bool:
        """Stopped, and every particle gone."""
        return not self.running and not self.px

    def stop(self) -> None:
        """No new particles (the ones flying finish their lives)."""
        self.running = False

    def move(self, x: float, y: float) -> None:
        self.x, self.y = float(x), float(y)

    def burst(self, n: int, x: float | None = None, y: float | None = None) -> None:
        """``n`` particles at once (from the emitter, or from ``x, y``)."""
        r = self.rng
        bx = self.x if x is None else x
        by = self.y if y is None else y
        aw, ah = self.area
        for _ in range(max(0, int(n))):
            if len(self.px) >= self.max:
                return
            a = math.radians(r.uniform(*self.angle))
            sp = r.uniform(*self.speed)
            self.px.append(bx + r.uniform(-aw / 2, aw / 2))
            self.py.append(by + r.uniform(-ah / 2, ah / 2))
            self.vx.append(math.cos(a) * sp)
            self.vy.append(math.sin(a) * sp)
            self.age.append(0.0)
            self.lifes.append(max(0.01, r.uniform(*self.life)))
            self.phase.append(r.uniform(0, math.tau))

    def update(self, dt: float) -> None:
        dt = max(0.0, min(dt, 0.1))                # a hitch doesn't fling them across the screen
        self.t += dt
        if self.duration is not None and self.t >= self.duration:
            self.running = False
        if self.running and self.rate:
            self._carry += self.rate * dt
            n = int(self._carry)
            self._carry -= n
            self.burst(n)
        damp = max(0.0, 1 - self.drag * dt)
        g, wind = self.gravity * dt, self.wind * dt
        keep = [i for i in range(len(self.px)) if self.age[i] + dt < self.lifes[i]]
        if len(keep) != len(self.px):
            for name in ("px", "py", "vx", "vy", "age", "lifes", "phase"):
                arr = getattr(self, name)
                setattr(self, name, [arr[i] for i in keep])
        px, py, vx, vy, age, ph = self.px, self.py, self.vx, self.vy, self.age, self.phase
        flake = self.shape == "flake"
        for i in range(len(px)):
            age[i] += dt
            vy[i] = (vy[i] + g) * damp
            vx[i] = (vx[i] + wind) * damp
            px[i] += vx[i] * dt + (math.sin(self.t * 2.5 + ph[i]) * 6 * dt if flake else 0.0)
            py[i] += vy[i] * dt

    def draw(self, canvas) -> None:
        cols, mode, shape = self.colors, self.mode, self.shape
        s0, s1 = self.size
        for i in range(len(self.px)):
            k = self.age[i] / self.lifes[i]
            c = _ramp(cols, k)
            strength = (1 - k) if self.fade and mode != "solid" else 1.0
            if mode == "mix":
                strength = 0.7 * (1 - k)
            x, y = self.px[i], self.py[i]
            if shape == "spark":
                tail = 0.05
                draw_line(canvas, (x - self.vx[i] * tail, y - self.vy[i] * tail), (x, y), c, strength, mode)
                continue
            size = s0 + (s1 - s0) * k
            _put(canvas, x, y, c, strength, mode)
            if size >= 1.5:
                for dx, dy in ((1, 0), (0, 1), (1, 1)):
                    _put(canvas, x + dx, y + dy, c, strength * (0.8 if size >= 2.5 else 0.5), mode)
            if size >= 2.5:
                for dx, dy in ((-1, 0), (0, -1), (2, 1), (1, 2)):
                    _put(canvas, x + dx, y + dy, c, strength * 0.4, mode)

    def lights(self) -> list[Light]:
        """A few lights for the glowing ones (the brightest, so a shower of sparks lights things
        round it without a light per spark)."""
        if not self.glow or not self.px:
            return []
        n = len(self.px)
        picks = range(0, n, max(1, n // 6))
        share = self.glow * min(1.0, n / 8) / max(1, len(picks)) * 2.5      # the glow shared between them
        out = []
        for i in picks:
            k = self.age[i] / self.lifes[i]
            out.append(Light(self.px[i], self.py[i], 10 + 20 * self.glow, _ramp(self.colors, k), share * (1 - k)))
        return out


def _p(**kw: Any) -> dict[str, Any]:
    return kw


#: Ready-made emitters, by name: ``emitter("embers", x, y)``.
PRESETS: dict[str, dict[str, Any]] = {
    "embers": _p(rate=18, life=(1.2, 2.6), speed=(4, 14), angle=(250, 290), gravity=-6, drag=0.4, wind=2,
                 colors=("#fff0b0", "#ffb040", "#e04a1a", "#5a1a0a"), area=(10, 2), glow=0.3),
    "sparks": _p(rate=0, burst=40, life=(0.3, 0.8), speed=(30, 90), angle=(180, 360), gravity=120, drag=1.2,
                 colors=("#ffffff", "#ffe08a", "#ff9a3a", "#a03000"), shape="spark", glow=0.5, duration=0.0),
    "fire": _p(rate=70, life=(0.35, 0.8), speed=(8, 22), angle=(255, 285), gravity=-30, drag=0.5,
               colors=("#fff6c8", "#ffcf5a", "#ff8c42", "#e04a1a", "#5a1a0a"), size=(2.5, 1), area=(8, 2),
               glow=0.6),
    "smoke": _p(rate=10, life=(1.5, 3.0), speed=(4, 10), angle=(255, 285), gravity=-6, drag=0.3, wind=3,
                colors=("#6a625a", "#4a4440", "#2a2624"), size=(2, 3), mode="mix", area=(6, 2)),
    "dust": _p(rate=0, burst=24, life=(0.4, 1.0), speed=(6, 24), angle=(180, 360), gravity=20, drag=2.5,
               colors=("#c8b08a", "#8a7a5a"), size=(1.5, 1), mode="mix", duration=0.0),
    "rain": _p(rate=160, life=(0.5, 0.8), speed=(140, 170), angle=(100, 104), colors=("#8ab4e8", "#5a7aa8"),
               shape="spark", area=(200, 4), mode="add"),
    "snow": _p(rate=40, life=(3, 6), speed=(6, 14), angle=(80, 100), colors=("#ffffff", "#c8d8ff"),
               shape="flake", area=(200, 4), mode="solid", fade=False),
    "magic": _p(rate=26, life=(0.8, 1.8), speed=(3, 12), angle=(0, 360), gravity=-4, drag=0.8,
                colors=("#ffffff", "#c8a0ff", "#7a5aff", "#2a1a6a"), size=(1.5, 1), area=(14, 10), glow=0.4),
    "heal": _p(rate=30, life=(0.8, 1.6), speed=(6, 16), angle=(260, 280), gravity=-14, drag=0.6,
               colors=("#ffffff", "#c8ffb0", "#5acf6a", "#1a5a2a"), size=(1.5, 1), area=(14, 4), glow=0.35),
    "bubbles": _p(rate=8, life=(1.2, 2.4), speed=(6, 14), angle=(260, 280), gravity=-10, colors=("#c8ffb0", "#5a9a3a"),
                  shape="flake", size=(1.5, 2.5), area=(10, 2)),
    "leaves": _p(rate=6, life=(3, 5), speed=(8, 16), angle=(60, 120), gravity=4, wind=6,
                 colors=("#e8a040", "#c86a2a", "#8a4a1a"), shape="flake", size=(1.5, 1.5), mode="solid",
                 area=(160, 2), fade=False),
    "confetti": _p(rate=0, burst=80, life=(1.5, 3), speed=(40, 110), angle=(220, 320), gravity=70, drag=1.6,
                   colors=("#ff5a8a", "#ffd24a", "#5ad0ff", "#7cf07a", "#c88aff"), shape="flake", mode="solid",
                   size=(1.5, 1.5), fade=False, duration=0.0),
    "frost": _p(rate=0, burst=36, life=(0.5, 1.1), speed=(20, 60), angle=(0, 360), drag=2.2,
                colors=("#ffffff", "#c8f0ff", "#6ab8ff", "#1a3a6a"), shape="spark", glow=0.4, duration=0.0),
    "poison": _p(rate=16, life=(0.9, 1.8), speed=(4, 10), angle=(250, 290), gravity=-8, colors=("#d8ff7a", "#7aca3a",
                 "#2a5a1a"), shape="flake", size=(2, 1), area=(14, 6), glow=0.2),
}


def emitter(name: str, x: float = 0.0, y: float = 0.0, **overrides: Any) -> Emitter:
    """A ready-made :class:`Emitter` from :data:`PRESETS` (change anything with keywords)."""
    if name not in PRESETS:
        from difflib import get_close_matches
        close = get_close_matches(name, PRESETS, 1)
        raise HearthValueError(f"no particles called {name!r}",
                               hint=f"did you mean {close[0]!r}?" if close else f"one of {', '.join(PRESETS)}")
    return Emitter(x, y, **{**PRESETS[name], **overrides})


# ------------------------------------------------------------------------ effects
class Effect:
    """Something that plays out over time: :meth:`update`, :meth:`draw`, then :attr:`done`.
    :attr:`flash` (0 to 1) asks for the whole screen to flash, and :attr:`trauma` for a shake
    (:class:`FX` collects both)."""

    duration = 1.0

    def __init__(self):
        self.t = 0.0
        self.trauma = 0.0

    @property
    def done(self) -> bool:
        return self.t >= self.duration

    @property
    def flash(self) -> float:
        return 0.0

    def update(self, dt: float) -> None:
        self.t += dt

    def draw(self, canvas) -> None:
        pass

    def lights(self) -> list[Light]:
        return []


def _jagged(a: Point, b: Point, rough: float, rng: random.Random, depth: int = 5) -> list[Point]:
    """A crooked line from ``a`` to ``b`` by midpoint displacement."""
    pts = [a, b]
    off = rough
    for _ in range(depth):
        nxt = [pts[0]]
        for p, q in zip(pts, pts[1:]):
            mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2
            dx, dy = q[0] - p[0], q[1] - p[1]
            length = math.hypot(dx, dy) or 1
            n = rng.uniform(-off, off)
            nxt += [(mx - dy / length * n, my + dx / length * n), q]
        pts = nxt
        off /= 2
    return pts


class Lightning(Effect):
    """A bolt from ``start`` to ``end``: it strikes with a flash, flickers (striking again a
    little differently) and fades to an afterglow. ``branches`` fork off it; ``chain`` makes it
    jump on through more points (chain lightning)."""

    def __init__(self, start: Point, end: Point, color: str = "#b8d8ff", core: str = "#ffffff", branches: int = 2,
                 rough: float | None = None, strikes: int = 3, duration: float = 0.7,
                 chain: Sequence[Point] = (), seed: int | None = None):
        super().__init__()
        self.points = [start, end, *chain]
        self.color, self.core, self.branches = color.lower(), core.lower(), branches
        self.rough = rough if rough is not None else max(4.0, math.dist(start, end) * 0.18)
        self.strikes = 1 if reduce_motion() else max(1, strikes)
        self.duration = duration
        self.rng = random.Random(seed)
        self._bolt: list[list[Point]] = []
        self._strike = -1
        self.trauma = 0.35
        self._make()

    def _make(self) -> None:
        r = self.rng
        bolts = []
        for a, b in zip(self.points, self.points[1:]):
            main = _jagged(a, b, self.rough, r)
            bolts.append(main)
            for _ in range(self.branches):
                i = r.randrange(len(main) // 4, max(len(main) // 4 + 1, len(main) * 3 // 4))
                p = main[i]
                ang = math.atan2(b[1] - a[1], b[0] - a[0]) + r.choice((-1, 1)) * r.uniform(0.4, 1.0)
                length = math.dist(a, b) * r.uniform(0.15, 0.35)
                q = (p[0] + math.cos(ang) * length, p[1] + math.sin(ang) * length)
                bolts.append(_jagged(p, q, self.rough * 0.4, r, 4))
        self._bolt = bolts

    @property
    def _phase(self) -> tuple[int, float]:
        """Which strike, and how bright now (1 at each strike, fading between)."""
        strike_time = self.duration * 0.45
        if self.t < strike_time:
            gap = strike_time / self.strikes
            n = min(self.strikes - 1, int(self.t / gap))
            return n, 1 - (self.t - n * gap) / gap * 0.6
        return self.strikes - 1, max(0.0, 0.4 * (1 - (self.t - strike_time) / (self.duration - strike_time)))

    def update(self, dt: float) -> None:
        super().update(dt)
        n, _ = self._phase
        if n != self._strike:
            if self._strike >= 0:
                self._make()                       # each flicker strikes a slightly different way
            self._strike = n

    @property
    def flash(self) -> float:
        n, k = self._phase
        if self.t > self.duration * 0.45:
            return 0.0
        return (0.15 if reduce_motion() else 0.55) * max(0.0, k - 0.4) / 0.6

    def draw(self, canvas) -> None:
        if self.done:
            return
        _, k = self._phase
        for j, bolt in enumerate(self._bolt):
            main = j % (self.branches + 1) == 0
            for p, q in zip(bolt, bolt[1:]):
                draw_line(canvas, p, q, self.core if main else self.color, k * (1.0 if main else 0.75), "add",
                          glow=0.45 if main else 0.25, glow_color=self.color)

    def lights(self) -> list[Light]:
        if self.done:
            return []
        _, k = self._phase
        pts = self.points
        out = []
        for a, b in zip(pts, pts[1:]):
            for f in (0.2, 0.5, 0.8):
                out.append(Light(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, 40, self.color, 1.2 * k))
        return out


class Beam(Effect):
    """A laser: it gathers (``charge`` seconds, a thin flickering line and motes drawn in),
    fires (``hold`` seconds: a white core with a coloured glow, sparks where it hits,
    sweeping towards ``sweep_to`` if given) and fades."""

    def __init__(self, start: Point, end: Point, color: str = "#ff3a5a", width: int = 3, charge: float = 0.45,
                 hold: float = 0.6, fade: float = 0.3, sweep_to: Point | None = None, seed: int | None = None):
        super().__init__()
        self.start, self.end, self.sweep_to = start, end, sweep_to
        self.color, self.width = color.lower(), max(1, width)
        self.charge, self.hold, self.fade = charge, hold, fade
        self.duration = charge + hold + fade
        self.rng = random.Random(seed)
        self.gather = Emitter(start[0], start[1], rate=60, life=(0.25, 0.45), speed=(0, 0), area=(30, 30),
                              colors=("#ffffff", self.color), seed=seed)
        self.impact = Emitter(end[0], end[1], rate=90, life=(0.2, 0.5), speed=(30, 80), angle=(0, 360),
                              gravity=60, drag=1.5, colors=("#ffffff", "#ffe08a", self.color), shape="spark",
                              seed=seed)
        self.impact.running = False
        self.trauma = 0.0
        self._shook = False

    @property
    def tip(self) -> Point:
        """Where the beam ends now (it moves while sweeping)."""
        if self.sweep_to is None or self.t <= self.charge:
            return self.end
        k = min(1.0, (self.t - self.charge) / self.hold)
        k = k * k * (3 - 2 * k)
        return (self.end[0] + (self.sweep_to[0] - self.end[0]) * k, self.end[1] + (self.sweep_to[1] - self.end[1]) * k)

    def update(self, dt: float) -> None:
        super().update(dt)
        firing = self.charge <= self.t < self.charge + self.hold
        # the motes gather in towards the start while it charges
        g = self.gather
        if self.t >= self.charge:
            g.stop()
        for i in range(len(g.px)):
            g.vx[i] = (self.start[0] - g.px[i]) * 6
            g.vy[i] = (self.start[1] - g.py[i]) * 6
        g.update(dt)
        self.impact.running = firing
        self.impact.move(*self.tip)
        self.impact.update(dt)
        if firing and not self._shook:
            self._shook = True
            self.trauma = 0.25

    @property
    def done(self) -> bool:
        return self.t >= self.duration and not len(self.impact)

    @property
    def flash(self) -> float:
        if self.charge <= self.t < self.charge + 0.08:
            return 0.1 if reduce_motion() else 0.3
        return 0.0

    def draw(self, canvas) -> None:
        self.gather.draw(canvas)
        t = self.t
        a, b = self.start, self.tip
        if t < self.charge:
            k = t / self.charge
            if reduce_motion() or int(t * 30) % 2:
                draw_line(canvas, a, b, self.color, 0.25 + 0.35 * k, "add")
        elif t < self.charge + self.hold + self.fade:
            k = 1.0 if t < self.charge + self.hold else 1 - (t - self.charge - self.hold) / self.fade
            wobble = 0 if reduce_motion() else math.sin(t * 40) * 0.5
            w = max(1.0, (self.width + wobble) * k)
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy) or 1
            nx, ny = -dy / length, dx / length
            half = int(math.ceil(w / 2)) + 1
            for o in range(-half, half + 1):
                d = abs(o) / max(0.5, w / 2)
                if d > 1.6:
                    continue
                col = "#ffffff" if d < 0.45 else self.color
                strength = k * (1.0 if d < 1 else (1.6 - d) / 0.6 * 0.5)
                draw_line(canvas, (a[0] + nx * o, a[1] + ny * o), (b[0] + nx * o, b[1] + ny * o), col, strength,
                          "add")
        self.impact.draw(canvas)

    def lights(self) -> list[Light]:
        t = self.t
        if not self.charge <= t < self.charge + self.hold + self.fade:
            return self.impact.lights()
        a, b = self.start, self.tip
        return [Light(a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, 28, self.color, 1.1) for f in (0.1, 0.5, 0.95)]


class Shockwave(Effect):
    """A ring that races out from ``(x, y)`` to ``radius`` and fades (``squash`` < 1 flattens it,
    like a wave along the ground)."""

    def __init__(self, x: float, y: float, radius: float = 24, color: str = "#ffe8b0", duration: float = 0.45,
                 thickness: int = 2, squash: float = 1.0):
        super().__init__()
        self.x, self.y, self.radius, self.color = x, y, radius, color.lower()
        self.duration, self.thickness, self.squash = duration, thickness, squash

    def draw(self, canvas) -> None:
        if self.done:
            return
        k = self.t / self.duration
        r = self.radius * (1 - (1 - k) ** 3)
        strength = (1 - k) ** 1.5
        steps = max(24, int(r * 6))
        for th in range(self.thickness):
            rr = max(0.0, r - th)
            for i in range(steps):
                a = math.tau * i / steps
                _put(canvas, self.x + math.cos(a) * rr, self.y + math.sin(a) * rr * self.squash, self.color,
                     strength * (1 if th == 0 else 0.5), "add")


class Explosion(Effect):
    """A blast at ``(x, y)``: a flash of fire swelling and dying, a shockwave, sparks and debris
    flung out, and smoke left rising. It asks for a screen flash and a good shake."""

    def __init__(self, x: float, y: float, radius: float = 14, colors: Sequence[str] = ("#ffffff", "#ffe08a",
                 "#ff8c42", "#c0300a", "#3a1408"), smoke: bool = True, seed: int | None = None):
        super().__init__()
        self.x, self.y, self.radius = x, y, radius
        self.colors = [c.lower() for c in colors]
        self.duration = 0.55
        self.trauma = min(1.0, 0.25 + radius / 40)
        self.ring = Shockwave(x, y, radius * 2.2, "#ffe8b0", 0.5, squash=0.8)
        self.sparks = Emitter(x, y, rate=0, life=(0.4, 1.0), speed=(radius * 3, radius * 8), angle=(180, 360),
                              gravity=radius * 9, drag=1.0, colors=("#ffffff", "#ffe08a", "#ff8c42", "#802000"),
                              shape="spark", glow=0.5, duration=0.0, seed=seed)
        self.sparks.burst(int(20 + radius * 3))
        self.smoke = emitter("smoke", x, y, rate=0, burst=int(6 + radius), duration=0.0,
                             area=(radius, radius / 2), seed=seed) if smoke else None

    @property
    def done(self) -> bool:
        return self.t >= self.duration and self.sparks.done and (self.smoke is None or self.smoke.done)

    @property
    def flash(self) -> float:
        if self.t > 0.12:
            return 0.0
        return (0.2 if reduce_motion() else 0.7) * (1 - self.t / 0.12)

    def update(self, dt: float) -> None:
        super().update(dt)
        self.ring.update(dt)
        self.sparks.update(dt)
        if self.smoke is not None:
            self.smoke.update(dt)

    def draw(self, canvas) -> None:
        if self.smoke is not None:
            self.smoke.draw(canvas)
        k = self.t / self.duration
        if k < 1:
            r = self.radius * (0.4 + 0.6 * min(1.0, k * 4)) * (1 - max(0.0, k - 0.5) * 0.6)
            ri = int(math.ceil(r * 1.3))
            seed = self.t * 7
            for dy in range(-ri, ri + 1):
                for dx in range(-ri, ri + 1):
                    ang = math.atan2(dy, dx)
                    # a ragged, churning edge: the radius wobbles round the ball and over time
                    edge = r * (1 + 0.25 * math.sin(ang * 5 + seed) + 0.15 * math.sin(ang * 9 - seed * 1.7))
                    d = math.hypot(dx, dy) / max(1.0, edge)
                    if d > 1:
                        continue
                    churn = 0.18 * math.sin(dx * 1.3 + dy * 0.9 + seed * 3) * math.sin(dy * 1.1 - dx * 0.7 + seed * 2)
                    c = _ramp(self.colors, min(1.0, max(0.0, d * 0.9 + k * 1.1 + churn)))
                    _put(canvas, self.x + dx, self.y + dy, c, (1 - k) * (0.9 - d * 0.5), "add")
        self.ring.draw(canvas)
        self.sparks.draw(canvas)

    def lights(self) -> list[Light]:
        k = self.t / self.duration
        out = self.sparks.lights()
        if k < 1:
            out.append(Light(self.x, self.y, self.radius * 4, "#ffb060", 1.2 * (1 - k)))
        return out


class Aura(Effect):
    """A glow round ``(x, y)`` with motes circling it: a buff, a charm, a boss's power. It lasts
    ``duration`` seconds (None: until :meth:`stop`)."""

    def __init__(self, x: float, y: float, radius: float = 10, color: str = "#ffd24a", duration: float | None = None,
                 motes: int = 14, seed: int | None = None):
        super().__init__()
        self.x, self.y, self.radius, self.color = x, y, radius, color.lower()
        self.duration = math.inf if duration is None else duration
        rng = random.Random(seed)
        self.motes = [(rng.uniform(0, math.tau), rng.uniform(0.6, 1.1), rng.uniform(1.2, 2.4)) for _ in range(motes)]

    def stop(self) -> None:
        self.duration = self.t + 0.4

    def move(self, x: float, y: float) -> None:
        self.x, self.y = x, y

    def _k(self) -> float:
        fade_in = min(1.0, self.t / 0.3)
        fade_out = 1.0 if self.duration == math.inf else max(0.0, min(1.0, (self.duration - self.t) / 0.4))
        return fade_in * fade_out

    def draw(self, canvas) -> None:
        k = self._k()
        if k <= 0:
            return
        pulse = 0.85 + 0.15 * math.sin(self.t * 4)
        r = int(self.radius)
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                d = math.hypot(dx, dy * 1.3) / self.radius
                if d < 1:
                    _put(canvas, self.x + dx, self.y + dy, self.color, k * pulse * 0.5 * (1 - d) ** 1.5, "add")
        for a0, rr, spd in self.motes:
            a = a0 + self.t * spd
            mx, my = self.x + math.cos(a) * self.radius * rr, self.y + math.sin(a) * self.radius * rr * 0.6
            bright = "#ffffff" if int(self.t * 6 + a0 * 3) % 4 == 0 else self.color
            _put(canvas, mx, my, bright, k, "add")
            _put(canvas, mx - math.sin(a) * 1.2, my + math.cos(a) * 0.7, self.color, k * 0.5, "add")   # a short tail

    def lights(self) -> list[Light]:
        return [Light(self.x, self.y, self.radius * 2.5, self.color, 0.6 * self._k())]


class Trail(Effect):
    """A fading streak behind something moving: :meth:`move` it each frame and it draws where
    it has been for the last ``length`` seconds."""

    def __init__(self, x: float, y: float, color: str = "#ffcf5a", length: float = 0.35, width: int = 1,
                 duration: float | None = None):
        super().__init__()
        self.color, self.length, self.width = color.lower(), length, width
        self.points: list[tuple[float, float, float]] = [(self.t, x, y)]
        self.duration = math.inf if duration is None else duration

    def move(self, x: float, y: float) -> None:
        self.points.append((self.t, x, y))

    def stop(self) -> None:
        self.duration = self.t + self.length

    def update(self, dt: float) -> None:
        super().update(dt)
        self.points = [p for p in self.points if self.t - p[0] <= self.length] or self.points[-1:]

    def draw(self, canvas) -> None:
        pts = self.points
        for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
            k = max(0.0, 1 - (self.t - t1) / self.length)
            draw_line(canvas, (x0, y0), (x1, y1), self.color, k, "add", glow=0.3 * self.width)


class Portal(Effect):
    """A swirling ring of light at ``(x, y)``, ``rx``×``ry`` across, opening, turning and (after
    ``duration``) closing."""

    def __init__(self, x: float, y: float, rx: float = 10, ry: float = 14, color: str = "#8a5aff",
                 duration: float = 2.5, seed: int | None = None):
        super().__init__()
        self.x, self.y, self.rx, self.ry, self.color, self.duration = x, y, rx, ry, color.lower(), duration
        rng = random.Random(seed)
        self.bits = [(rng.uniform(0, math.tau), rng.uniform(0.85, 1.1), rng.uniform(2, 4)) for _ in range(60)]

    def _open(self) -> float:
        return min(1.0, self.t / 0.4, max(0.0, (self.duration - self.t) / 0.4))

    def draw(self, canvas) -> None:
        o = self._open()
        if o <= 0:
            return
        rx, ry = self.rx * o, self.ry * o
        for dy in range(-int(ry), int(ry) + 1):
            for dx in range(-int(rx), int(rx) + 1):
                d = (dx / max(1, rx)) ** 2 + (dy / max(1, ry)) ** 2
                if d < 1:
                    _put(canvas, self.x + dx, self.y + dy, "#0a0618", 0.6 * o, "mix")
                    _put(canvas, self.x + dx, self.y + dy, self.color, 0.25 * d * o, "add")
        for a0, rr, spd in self.bits:
            a = a0 + self.t * spd
            _put(canvas, self.x + math.cos(a) * rx * rr, self.y + math.sin(a) * ry * rr,
                 "#ffffff" if rr > 1.05 else self.color, o, "add")

    def lights(self) -> list[Light]:
        return [Light(self.x, self.y, max(self.rx, self.ry) * 2.5, self.color, 0.8 * self._open())]


class Rays(Effect):
    """Shafts of light from ``(x, y)``: ``count`` of them fanned around ``angle`` across
    ``spread`` degrees, ``length`` long, wavering gently: light through a window, or something
    holy arriving."""

    def __init__(self, x: float, y: float, angle: float = 90, spread: float = 50, length: float = 60, count: int = 5,
                 color: str = "#fff2c0", duration: float | None = 2.0, width: float = 4, seed: int | None = None):
        super().__init__()
        self.x, self.y, self.angle, self.spread, self.length = x, y, angle, spread, length
        self.count, self.color, self.width = max(1, count), color.lower(), width
        self.duration = math.inf if duration is None else duration
        rng = random.Random(seed)
        self.offsets = [rng.uniform(0, math.tau) for _ in range(self.count)]

    def _k(self) -> float:
        return min(1.0, self.t / 0.5, max(0.0, (self.duration - self.t) / 0.6))

    def draw(self, canvas) -> None:
        k = self._k()
        if k <= 0:
            return
        for i in range(self.count):
            frac = 0.5 if self.count == 1 else i / (self.count - 1)
            sway = 0 if reduce_motion() else math.sin(self.t * 0.9 + self.offsets[i]) * 3
            a = math.radians(self.angle - self.spread / 2 + self.spread * frac + sway)
            ux, uy = math.cos(a), math.sin(a)
            nx, ny = -uy, ux
            shimmer = 1.0 if reduce_motion() else 0.75 + 0.25 * math.sin(self.t * 2.3 + self.offsets[i] * 2)
            steps = int(self.length)
            for s in range(steps):
                f = s / steps
                w = self.width * (0.4 + f)
                along = k * shimmer * 0.35 * (1 - f) ** 1.3
                for o in range(-int(w), int(w) + 1):
                    across = 1 - (abs(o) / max(1.0, w)) ** 2
                    _put(canvas, self.x + ux * s + nx * o, self.y + uy * s + ny * o, self.color, along * across, "add")

    def lights(self) -> list[Light]:
        k = self._k()
        a = math.radians(self.angle)
        return [Light(self.x + math.cos(a) * self.length * f, self.y + math.sin(a) * self.length * f,
                      self.length * 0.5, self.color, 0.5 * k) for f in (0.3, 0.7)]


class Entrance(Effect):
    """A dramatic entrance for whatever stands at ``(x, y)`` on a ``width``×``height`` stage: the
    stage darkens, a spotlight and shafts of light come down on it, motes rise round it, and a
    title card appears (draw :attr:`title` and :attr:`subtitle` yourself, as much as
    :meth:`title_shown` says). Lasts ``duration`` seconds, then lets the light back."""

    def __init__(self, x: float, y: float, width: int, height: int, title: str = "", subtitle: str = "",
                 color: str = "#ffd890", duration: float = 3.2, seed: int | None = None):
        super().__init__()
        self.x, self.y, self.w, self.h = x, y, width, height
        self.title, self.subtitle, self.color = title, subtitle, color.lower()
        self.duration = duration
        self.rays = Rays(x, -4, angle=90, spread=24, length=y + 12, count=4, color=self.color,
                         duration=duration - 0.4, width=3, seed=seed)
        self.motes = emitter("magic", x, y + 4, rate=34, colors=("#ffffff", self.color, "#8a5a2a"), area=(18, 4),
                             seed=seed)
        self.trauma = 0.0
        self._boom = False

    def _dark(self) -> float:
        t, d = self.t, self.duration
        return 0.75 * min(1.0, t / 0.35, max(0.0, (d - t) / 0.5))

    def title_shown(self) -> float:
        """How much of the title card to show, 0 to 1 (it arrives after the light)."""
        return max(0.0, min(1.0, (self.t - 0.9) / 0.8, (self.duration - self.t) / 0.4))

    def update(self, dt: float) -> None:
        super().update(dt)
        self.rays.update(dt)
        if self.t > self.duration - 0.6:
            self.motes.stop()
        self.motes.update(dt)
        if not self._boom and self.t >= 0.9:
            self._boom = True
            self.trauma = 0.3

    @property
    def done(self) -> bool:
        return self.t >= self.duration and self.motes.done

    def draw(self, canvas) -> None:
        dark = self._dark()
        spot = min(1.0, max(0.0, (self.t - 0.3) / 0.5)) * min(1.0, max(0.0, (self.duration - self.t) / 0.5))
        if dark > 0:
            px, W = canvas.px, canvas.width
            for yy in range(canvas.height):
                for xx in range(W):
                    i = yy * W + xx
                    c = px[i]
                    if c is None:
                        continue
                    d = math.hypot((xx - self.x) / 1.0, (yy - self.y) * 1.4) / 22
                    lit = spot * max(0.0, 1 - d * d)
                    px[i] = blend(c, "#000000", dark * (1 - lit), "mix")
        self.rays.draw(canvas)
        self.motes.draw(canvas)

    def lights(self) -> list[Light]:
        spot = min(1.0, max(0.0, (self.t - 0.3) / 0.5))
        return self.rays.lights() + [Light(self.x, self.y, 30, self.color, 1.2 * spot)]


class Slash(Effect):
    """A blade's arc across ``(x, y)``: a bright crescent drawn quickly at ``angle`` degrees,
    ``length`` pixels long, that thins and fades (a weapon hit, a claw, a bite)."""

    def __init__(self, x: float, y: float, angle: float = -35, length: float = 18, color: str = "#ffffff",
                 duration: float = 0.28, width: int = 2, curve: float = 0.18):
        super().__init__()
        self.x, self.y, self.angle, self.length = x, y, angle, length
        self.color, self.duration, self.width, self.curve = color.lower(), duration, width, curve

    def _point(self, u: float) -> Point:
        a = math.radians(self.angle)
        dx, dy = math.cos(a), math.sin(a)
        bend = math.sin(u * math.pi) * self.curve * self.length       # bowed, like a swing
        along = (u - 0.5) * self.length
        return self.x + dx * along - dy * bend, self.y + dy * along + dx * bend

    def draw(self, canvas) -> None:
        if self.done:
            return
        k = self.t / self.duration
        head = min(1.0, k * 3.5)                     # sweeps across in the first part
        tail = max(0.0, (k - 0.35) / 0.65)           # then the far end catches up
        fade = 1 - max(0.0, k - 0.5) * 2
        steps = max(6, int(self.length))
        prev = None
        for i in range(steps + 1):
            u = tail + (head - tail) * i / steps
            pt = self._point(u)
            if prev is not None:
                mid = 1 - abs(u - 0.5) * 2               # thickest in the middle
                draw_line(canvas, prev, pt, "#ffffff" if mid > 0.5 else self.color, fade * (0.5 + mid * 0.5), "add",
                          glow=0.35 * self.width * mid, glow_color=self.color)
            prev = pt

    def lights(self) -> list[Light]:
        k = 1 - self.t / self.duration
        return [Light(self.x, self.y, 10, self.color, 0.8 * k)] if k > 0 else []


class Projectile(Effect):
    """Something flying from ``start`` to ``end`` in ``duration`` seconds (a fireball, an ice
    shard, a thrown flask): a glowing head, a trail of ``particles`` (a :data:`PRESETS` name, or
    None), along an ``arc`` that many pixels high. When it arrives, ``then(x, y)`` may return
    effects or emitters to set off there (an :class:`FX` adds them)."""

    def __init__(self, start: Point, end: Point, color: str = "#ffcf5a", duration: float = 0.35,
                 size: float = 2.0, particles: str | None = "embers", arc: float = 0.0,
                 then: Callable[[float, float], Sequence[Any]] | None = None, seed: int | None = None):
        super().__init__()
        self.start, self.end, self.color = start, end, color.lower()
        self.flight, self.size, self.arc, self.then = max(0.01, duration), size, arc, then
        self.duration = self.flight
        self.spawned: list[Any] = []
        self.trail = emitter(particles, *start, rate=90, area=(1, 1), seed=seed) if particles else None
        if self.trail is not None:
            self.trail.speed = (2.0, 8.0)
            self.trail.angle = (0.0, 360.0)
            self.trail.life = (0.15, 0.4)
        self.streak = Trail(*start, color=self.color, length=0.12, width=int(size))
        self._landed = False

    @property
    def pos(self) -> Point:
        k = min(1.0, self.t / self.flight)
        k = k * k * (3 - 2 * k) if self.arc else k
        (x0, y0), (x1, y1) = self.start, self.end
        return x0 + (x1 - x0) * k, y0 + (y1 - y0) * k - math.sin(k * math.pi) * self.arc

    def update(self, dt: float) -> None:
        super().update(dt)
        x, y = self.pos
        self.streak.move(x, y)
        self.streak.update(dt)
        if self.trail is not None:
            self.trail.move(x, y)
            self.trail.update(dt)
        if not self._landed and self.t >= self.flight:
            self._landed = True
            if self.trail is not None:
                self.trail.stop()
            self.streak.stop()
            if self.then is not None:
                self.spawned.extend(self.then(*self.end) or ())

    @property
    def landed(self) -> bool:
        return self._landed

    @property
    def done(self) -> bool:
        return self._landed and (self.trail is None or self.trail.done) and self.streak.done

    def draw(self, canvas) -> None:
        if self.trail is not None:
            self.trail.draw(canvas)
        self.streak.draw(canvas)
        if self._landed:
            return
        x, y = self.pos
        r = self.size
        for dy in range(-int(r) - 1, int(r) + 2):
            for dx in range(-int(r) - 1, int(r) + 2):
                d = math.hypot(dx, dy) / (r + 0.5)
                if d <= 1.0:
                    _put(canvas, x + dx, y + dy, "#ffffff" if d < 0.45 else self.color, 1.0 - d * 0.4, "add")
                elif d <= 1.6:
                    _put(canvas, x + dx, y + dy, self.color, (1.6 - d) * 0.6, "add")

    def lights(self) -> list[Light]:
        out = self.trail.lights() if self.trail is not None else []
        if not self._landed:
            out.append(Light(*self.pos, 12, self.color, 0.9))
        return out


class Delay(Effect):
    """Starts ``item`` (an effect or emitter) after ``seconds``: for strikes that land one after
    another. Nothing shows until then."""

    def __init__(self, seconds: float, item: Any):
        super().__init__()
        self.wait, self.item = max(0.0, seconds), item
        self.duration = self.wait

    def update(self, dt: float) -> None:
        before = self.t
        super().update(dt)
        if self.t >= self.wait:
            self.item.update(self.t - max(before, self.wait))
            tr = getattr(self.item, "trauma", 0.0)
            if tr:
                self.trauma += tr
                self.item.trauma = 0.0
            self.spawned = getattr(self.item, "spawned", [])

    @property
    def started(self) -> bool:
        return self.t >= self.wait

    @property
    def done(self) -> bool:
        return self.started and self.item.done

    @property
    def flash(self) -> float:
        return getattr(self.item, "flash", 0.0) if self.started else 0.0

    def draw(self, canvas) -> None:
        if self.started:
            self.item.draw(canvas)

    def lights(self) -> list[Light]:
        return self.item.lights() if self.started else []


# ------------------------------------------------------------------------ all of them
class FX:
    """Runs emitters and effects together and drops the finished ones."""

    def __init__(self):
        self.items: list[Any] = []
        self._trauma = 0.0

    def add(self, item):
        """Add an :class:`Emitter` or :class:`Effect` (returned, to keep hold of it)."""
        self.items.append(item)
        return item

    def clear(self) -> None:
        self.items.clear()

    def __len__(self) -> int:
        return len(self.items)

    def update(self, dt: float) -> None:
        born: list[Any] = []
        for it in self.items:
            it.update(dt)
            tr = getattr(it, "trauma", 0.0)
            if tr:
                self._trauma += tr
                it.trauma = 0.0
            spawned = getattr(it, "spawned", None)
            if spawned:                              # a projectile landing sets things off
                born += spawned
                spawned.clear()
        self.items = [it for it in self.items if not it.done] + born

    def draw(self, canvas) -> None:
        for it in self.items:
            it.draw(canvas)

    @property
    def flash(self) -> float:
        """How much the screen should flash white now, 0 to 1."""
        return min(1.0, sum(getattr(it, "flash", 0.0) for it in self.items))

    def take_trauma(self) -> float:
        """Shake asked for since the last call (none with reduced motion)."""
        t, self._trauma = self._trauma, 0.0
        return 0.0 if reduce_motion() else min(1.0, t)

    def lights(self) -> list[Light]:
        out: list[Light] = []
        for it in self.items:
            out += it.lights()
        return out

    def light(self, lightmap, cell: float = 1.0, ox: float = 0.0, oy: float = 0.0, t: float = 0.0,
              strength: float = 0.6) -> None:
        """Add every effect's light to ``lightmap`` (its cells ``cell`` pixels across, its
        origin at canvas pixel ``ox, oy``), at ``strength`` (lower it in a bright scene)."""
        for lt in self.lights():
            k = lt.intensity * strength
            if k <= 0.01:
                continue
            lightmap.add(Light((lt.x - ox) / cell - 0.5, (lt.y - oy) / cell - 0.5, max(0.5, lt.radius / cell),
                               lt.color, k, lt.flicker, lt.pulse, lt.speed, lt.cone, lt.falloff, lt.seed), t)

    def flash_canvas(self, canvas, color: str = "#ffffff", scale: float = 1.0) -> None:
        """Wash the whole canvas towards ``color`` by :attr:`flash` (times ``scale``: lower it
        where effects come often, like a battle)."""
        k = min(1.0, self.flash * scale)
        if k <= 0.01:
            return
        px = canvas.px
        for i in range(len(px)):
            px[i] = blend(px[i] or "#000000", color, k, "mix")


#: Every effect by name, with what makes a good demo of it on a ``w``×``h`` stage.
EFFECTS: dict[str, Callable[[int, int, int], Any]] = {
    "lightning": lambda w, h, s: Lightning((w * 0.45, 0), (w * 0.62, h * 0.62), branches=3, seed=s),
    "chain lightning": lambda w, h, s: Lightning((w * 0.08, h * 0.1), (w * 0.3, h * 0.66),
                                                 chain=((w * 0.62, h * 0.62), (w * 0.88, h * 0.66)), branches=1,
                                                 duration=0.9, seed=s),
    "laser": lambda w, h, s: Beam((w * 0.1, h * 0.6), (w * 0.6, h * 0.6), "#ff3a5a", seed=s),
    "sweeping laser": lambda w, h, s: Beam((w * 0.08, h * 0.25), (w * 0.4, h * 0.78), "#5ad0ff", width=2,
                                           hold=1.0, sweep_to=(w * 0.92, h * 0.78), seed=s),
    "slash": lambda w, h, s: Slash(w * 0.62, h * 0.62, -35, length=20),
    "fireball": lambda w, h, s: Projectile((w * 0.15, h * 0.55), (w * 0.62, h * 0.62), "#ff9a3a", 0.5, 2.0, "fire",
                                           arc=10, then=lambda x, y: [Explosion(x, y, radius=9, seed=s)], seed=s),
    "explosion": lambda w, h, s: Explosion(w * 0.62, h * 0.62, radius=12, seed=s),
    "shockwave": lambda w, h, s: Shockwave(w * 0.62, h * 0.76, radius=w * 0.45, squash=0.35),
    "aura": lambda w, h, s: Aura(w * 0.62, h * 0.62, radius=13, duration=3.0, seed=s),
    "portal": lambda w, h, s: Portal(w * 0.35, h * 0.55, 9, 15, seed=s),
    "light rays": lambda w, h, s: Rays(w * 0.4, -2, angle=78, spread=26, length=h + 10, count=5, duration=3.0,
                                       seed=s),
    "entrance": lambda w, h, s: Entrance(w * 0.62, h * 0.62, w, h, "THE FOREMAN", "Slag Golem · Ember Mine",
                                         seed=s),
}
