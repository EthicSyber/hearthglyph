"""Motion that feels physical: bezier easing, springs, paths, sprite clips with events, and the
small effects that make a hit land (shake, flash, a moment's freeze, numbers that pop up). All
of it honours :func:`reduce_motion`, for people who find movement on screen uncomfortable.

Easing curves as CSS writes them, by four numbers, join :data:`~hearthglyph.term.anim.EASINGS`
(``"ease"``, ``"ease_in"``, ``"ease_out"``, ``"ease_in_out"``), and :func:`cubic_bezier` makes
any other::

    Tween(0, 30, 0.6, cubic_bezier(0.2, 1.4, 0.4, 1))   # overshoots, then settles

A :class:`Spring` follows a target with momentum, so it can be interrupted at any moment and
never jumps::

    x = Spring(0, stiffness=300, damping=24)
    x.target = 12            # it heads there…
    x.kick(-40)              # …or is knocked back, and returns
    x.update(dt); x.value

A :class:`Path` goes through points (smoothly) or along bezier curves, at an even speed, and
:func:`along` moves something on it. A :class:`ClipPlayer` plays named runs of frames
(``idle``, ``attack``, ``hurt``), tells you about events on particular frames (``"hit"`` on the
swing's third frame) and goes back to ``idle`` when a one-off clip ends.

For impact: :class:`Shake` (trauma that decays: big hits shake much more than small ones),
:class:`Flash` (a colour washed over something for a moment), :class:`HitStop` (a few
hundredths of a second when time stops, so a blow feels heavy) and :class:`Popups` (numbers
that rise and fade).

With :func:`reduce_motion` on (``set_reduce_motion(True)``, the Options screen, or
``HEARTHGLYPH_REDUCE_MOTION=1``): shakes don't move anything, nothing freezes, springs and paths
arrive at once, pop-ups stay put, and flashes are a single soft glow instead of strobing.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from .anim import EASINGS, Tween, lerp_color

__all__ = ["reduce_motion", "set_reduce_motion", "cubic_bezier", "steps", "Spring", "SPRINGS", "Path", "along",
           "Clip", "ClipPlayer", "Shake", "Flash", "HitStop", "Popup", "Popups"]

Point = tuple[float, float]

# ------------------------------------------------------------------------ reduce motion
_reduce = os.environ.get("HEARTHGLYPH_REDUCE_MOTION", "").strip().lower() in ("1", "true", "yes", "on")


def reduce_motion() -> bool:
    """True when movement on screen should be kept to a minimum."""
    return _reduce


def set_reduce_motion(on: bool) -> None:
    """Turn reduced motion on or off for everything in this process."""
    global _reduce
    _reduce = bool(on)


# ------------------------------------------------------------------------ bezier easing
def cubic_bezier(x1: float, y1: float, x2: float, y2: float) -> Callable[[float], float]:
    """An easing curve given as CSS does: the curve from (0, 0) to (1, 1) with control points
    ``(x1, y1)`` and ``(x2, y2)``. ``x1`` and ``x2`` must be between 0 and 1; the ``y`` values
    may go past it, to overshoot or anticipate."""
    for v in (x1, x2):
        if not 0 <= v <= 1:
            raise HearthValueError("x1 and x2 must be between 0 and 1", value=v)

    def coord(t: float, a: float, b: float) -> float:
        return 3 * a * (1 - t) ** 2 * t + 3 * b * (1 - t) * t * t + t ** 3

    def slope(t: float, a: float, b: float) -> float:
        return 3 * a * (1 - t) ** 2 + 6 * (b - a) * (1 - t) * t + 3 * (1 - b) * t * t

    def curve(k: float) -> float:
        if k <= 0:
            return 0.0
        if k >= 1:
            return 1.0
        t = k
        for _ in range(8):                         # Newton: find t where x(t) = k
            d = slope(t, x1, x2)
            if abs(d) < 1e-7:
                break
            t -= (coord(t, x1, x2) - k) / d
        if not 0 <= t <= 1 or abs(coord(t, x1, x2) - k) > 1e-5:
            lo, hi = 0.0, 1.0                      # bisection when Newton wanders off
            for _ in range(40):
                t = (lo + hi) / 2
                if coord(t, x1, x2) < k:
                    lo = t
                else:
                    hi = t
        return coord(t, y1, y2)

    curve.__name__ = f"cubic_bezier({x1:g}, {y1:g}, {x2:g}, {y2:g})"
    return curve


def steps(n: int, jump_end: bool = True) -> Callable[[float], float]:
    """An easing that moves in ``n`` jumps instead of smoothly (like CSS ``steps()``): for
    flip-book motion, or a clock's ticking hand."""
    if n < 1:
        raise HearthValueError("steps needs at least 1 step", value=n)

    def curve(k: float) -> float:
        if k >= 1:
            return 1.0
        return (math.floor(k * n) + (0 if jump_end else 1)) / n
    curve.__name__ = f"steps({n})"
    return curve


for _name, _args in (("ease", (0.25, 0.1, 0.25, 1)), ("ease_in", (0.42, 0, 1, 1)), ("ease_out", (0, 0, 0.58, 1)),
                     ("ease_in_out", (0.42, 0, 0.58, 1)), ("anticipate", (0.36, -0.4, 0.6, 1)),
                     ("overshoot", (0.3, 1.45, 0.45, 1))):
    EASINGS[_name] = cubic_bezier(*_args)


# ------------------------------------------------------------------------ springs
#: Named springs: ``(stiffness, damping)`` with a mass of 1.
SPRINGS = {"gentle": (120.0, 14.0), "snappy": (320.0, 26.0), "bouncy": (200.0, 9.0), "stiff": (500.0, 45.0),
           "slow": (60.0, 13.0)}


class Spring:
    """A value pulled towards :attr:`target` as if by a spring: it speeds up, slows down, and
    (if the damping is low) overshoots and wobbles before settling. Change the target or
    :meth:`kick` it at any time and it carries on smoothly from where it is.

    The value can be a number or a tuple of numbers (a position). ``preset`` names one of
    :data:`SPRINGS` instead of giving ``stiffness`` and ``damping``.
    """

    def __init__(self, value: "float | Sequence[float]" = 0.0, target: "float | Sequence[float] | None" = None,
                 stiffness: float = 320.0, damping: float = 26.0, mass: float = 1.0, preset: str | None = None,
                 precision: float = 0.01):
        if preset is not None:
            if preset not in SPRINGS:
                raise HearthValueError(f"no spring called {preset!r}", hint=f"one of {', '.join(SPRINGS)}")
            stiffness, damping = SPRINGS[preset]
        if stiffness <= 0 or damping < 0 or mass <= 0:
            raise HearthValueError("stiffness and mass must be above 0, damping 0 or more")
        self.vector = not isinstance(value, (int, float))
        self._x = [float(v) for v in value] if self.vector else [float(value)]  # type: ignore[union-attr]
        self._v = [0.0] * len(self._x)
        self._t = list(self._x)
        self.stiffness, self.damping, self.mass, self.precision = stiffness, damping, mass, precision
        if target is not None:
            self.target = target

    def _out(self, xs: list[float]) -> Any:
        return tuple(xs) if self.vector else xs[0]

    @property
    def value(self) -> Any:
        """Where it is now."""
        return self._out(self._x)

    @value.setter
    def value(self, v: Any) -> None:
        self._x = [float(c) for c in v] if self.vector else [float(v)]
        self._v = [0.0] * len(self._x)

    @property
    def velocity(self) -> Any:
        return self._out(self._v)

    @property
    def target(self) -> Any:
        """Where it's heading."""
        return self._out(self._t)

    @target.setter
    def target(self, v: Any) -> None:
        t = [float(c) for c in v] if self.vector else [float(v)]
        if len(t) != len(self._x):
            raise HearthValueError("the target needs as many numbers as the value")
        self._t = t
        if reduce_motion():
            self._x, self._v = list(t), [0.0] * len(t)

    def kick(self, velocity: Any) -> None:
        """Add to its speed (a knock): it moves off, then the spring brings it back."""
        if reduce_motion():
            return
        v = [float(c) for c in velocity] if self.vector else [float(velocity)]
        self._v = [a + b for a, b in zip(self._v, v)]

    @property
    def settled(self) -> bool:
        """True once it's at its target and (nearly) still."""
        return all(abs(x - t) < self.precision and abs(v) < self.precision * 10
                   for x, t, v in zip(self._x, self._t, self._v))

    def update(self, dt: float) -> Any:
        """Move on by ``dt`` seconds (in small steps, so big frames stay stable)."""
        if dt <= 0:
            return self.value
        if self.settled:
            self._x, self._v = list(self._t), [0.0] * len(self._t)
            return self.value
        n = max(1, math.ceil(dt / (1 / 240)))
        h = dt / n
        k, c, m = self.stiffness, self.damping, self.mass
        for _ in range(n):
            for i in range(len(self._x)):
                a = (-k * (self._x[i] - self._t[i]) - c * self._v[i]) / m
                self._v[i] += a * h                   # semi-implicit Euler: stable for springs
                self._x[i] += self._v[i] * h
        return self.value


# ------------------------------------------------------------------------ paths
class Path:
    """A route through 2D space, travelled at an even speed: ``at(0)`` is the start,
    ``at(1)`` the end, ``at(0.5)`` halfway *along* it (not halfway through its points)."""

    SAMPLES = 24                                    # per segment, for measuring its length

    def __init__(self, segments: Sequence[tuple[Point, Point, Point, Point]]):
        if not segments:
            raise HearthValueError("a path needs at least one segment")
        self.segments = [tuple((float(p[0]), float(p[1])) for p in seg) for seg in segments]
        self._table: list[tuple[float, int, float]] = []    # (distance so far, segment, t)
        total = 0.0
        prev = self._point(0, 0.0)
        self._table.append((0.0, 0, 0.0))
        for s in range(len(self.segments)):
            for i in range(1, self.SAMPLES + 1):
                t = i / self.SAMPLES
                p = self._point(s, t)
                total += math.dist(prev, p)
                self._table.append((total, s, t))
                prev = p
        self.length = total

    # making them -----------------------------------------------------------
    @classmethod
    def line(cls, *points: Point) -> "Path":
        """Straight lines from point to point."""
        pts = [tuple(p) for p in points]
        if len(pts) < 2:
            raise HearthValueError("a line needs two points or more")
        segs = []
        for a, b in zip(pts, pts[1:]):
            segs.append((a, _mix(a, b, 1 / 3), _mix(a, b, 2 / 3), b))
        return cls(segs)  # type: ignore[arg-type]

    @classmethod
    def bezier(cls, p0: Point, p1: Point, p2: Point, p3: Point) -> "Path":
        """One cubic bezier curve from ``p0`` to ``p3``, pulled towards ``p1`` and ``p2``."""
        return cls([(p0, p1, p2, p3)])

    @classmethod
    def through(cls, *points: Point, closed: bool = False, tension: float = 0.5) -> "Path":
        """A smooth curve through every point (Catmull–Rom). ``closed`` joins the end to the
        start; ``tension`` 0 is straight lines, 0.5 a natural curve, higher is rounder."""
        pts = [tuple(map(float, p)) for p in points]
        if len(pts) < 2:
            raise HearthValueError("a path needs two points or more")
        if closed:
            pts = pts + [pts[0]]
        segs = []
        n = len(pts)
        for i in range(n - 1):
            p0 = pts[i - 1] if i > 0 else (pts[-2] if closed else pts[0])
            p1, p2 = pts[i], pts[i + 1]
            p3 = pts[i + 2] if i + 2 < n else (pts[1] if closed else pts[-1])
            c1 = (p1[0] + (p2[0] - p0[0]) * tension / 3, p1[1] + (p2[1] - p0[1]) * tension / 3)
            c2 = (p2[0] - (p3[0] - p1[0]) * tension / 3, p2[1] - (p3[1] - p1[1]) * tension / 3)
            segs.append((p1, c1, c2, p2))
        return cls(segs)  # type: ignore[arg-type]

    @classmethod
    def arc(cls, centre: Point, radius: float, start: float, end: float, ry: float | None = None) -> "Path":
        """Part of a circle (or, with ``ry``, an ellipse) from angle ``start`` to ``end`` in
        degrees, 0 pointing right and 90 down (screen coordinates)."""
        n = max(1, math.ceil(abs(end - start) / 90))
        ry = radius if ry is None else ry
        segs = []
        cx, cy = centre
        for i in range(n):
            a0 = math.radians(start + (end - start) * i / n)
            a1 = math.radians(start + (end - start) * (i + 1) / n)
            k = 4 / 3 * math.tan((a1 - a0) / 4)
            p0 = (cx + radius * math.cos(a0), cy + ry * math.sin(a0))
            p3 = (cx + radius * math.cos(a1), cy + ry * math.sin(a1))
            p1 = (p0[0] - k * radius * math.sin(a0), p0[1] + k * ry * math.cos(a0))
            p2 = (p3[0] + k * radius * math.sin(a1), p3[1] - k * ry * math.cos(a1))
            segs.append((p0, p1, p2, p3))
        return cls(segs)

    def then(self, other: "Path") -> "Path":
        """This path followed by ``other``."""
        return Path(list(self.segments) + list(other.segments))  # type: ignore[arg-type]

    # using them ------------------------------------------------------------
    def _point(self, s: int, t: float) -> Point:
        p0, p1, p2, p3 = self.segments[s]
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        return (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1])

    def _locate(self, k: float) -> tuple[int, float]:
        k = min(1.0, max(0.0, k))
        want = k * self.length
        table = self._table
        lo, hi = 0, len(table) - 1
        while lo < hi:                               # the first sample at least that far along
            mid = (lo + hi) // 2
            if table[mid][0] < want:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return 0, 0.0
        d0, s0, t0 = table[lo - 1]
        d1, s1, t1 = table[lo]
        f = 0.0 if d1 == d0 else (want - d0) / (d1 - d0)
        if s1 != s0:                                 # across a segment boundary
            t0 = 0.0
        return s1, t0 + (t1 - t0) * f

    def at(self, k: float) -> Point:
        """The point ``k`` of the way along (0 to 1, measured by distance)."""
        return self._point(*self._locate(k))

    def angle(self, k: float) -> float:
        """Which way it's heading at ``k``, in degrees (0 right, 90 down)."""
        a, b = self.at(max(0.0, k - 0.002)), self.at(min(1.0, k + 0.002))
        return math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))

    def points(self, n: int) -> list[Point]:
        """``n`` points evenly along it (for drawing it)."""
        return [self.at(i / max(1, n - 1)) for i in range(n)]


def _mix(a: Point, b: Point, k: float) -> Point:
    return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k


def along(path: Path, duration: float, ease: Any = "in_out_sine", on_update: Callable[[Point], Any] | None = None,
          on_done: Callable[[], Any] | None = None, **kw: Any) -> Tween:
    """A :class:`~hearthglyph.term.anim.Tween` whose value is a point moving along ``path``
    (with reduced motion it arrives at once)."""
    if reduce_motion():
        duration = 0.0
    tw = Tween(0.0, 1.0, duration, ease, on_done=on_done, **kw)
    base = tw._f
    tw._f = lambda k: path.at(base(k))                # type: ignore[method-assign]
    tw.value = path.at(0.0)
    tw.on_update = on_update
    return tw


# ------------------------------------------------------------------------ sprite clips
@dataclass
class Clip:
    """A named run of frames: ``frames`` are whatever the drawing code wants (indexes, sprite
    rows…). ``events`` maps a frame's position in the clip to an event name, reported when that
    frame starts (``{2: "hit"}``). A clip that doesn't ``loop`` goes on to ``next`` when it
    ends (if given). ``priority``: while a one-off clip plays, only a clip of the same or
    higher priority can interrupt it (a ``hurt`` of 2 interrupts an ``attack`` of 1)."""
    frames: Sequence[Any]
    fps: float = 8.0
    loop: bool = True
    events: dict[int, str] = field(default_factory=dict)
    next: str | None = None
    priority: int = 0

    def __post_init__(self):
        if not self.frames:
            raise HearthValueError("a clip needs at least one frame")
        if self.fps <= 0:
            raise HearthValueError("fps must be above 0", value=self.fps)


class ClipPlayer:
    """Plays one clip at a time from a set of named clips, and reports frame events::

        player = ClipPlayer({"idle": Clip([0, 1], fps=2),
                             "attack": Clip([2, 3, 4, 3], fps=12, loop=False, events={2: "hit"}, next="idle")})
        player.play("attack")
        for event in player.update(dt):      # "hit", then "end:attack"
            ...
        frame = player.frame
    """

    def __init__(self, clips: dict[str, Clip], start: str | None = None,
                 on_event: Callable[[str], Any] | None = None):
        if not clips:
            raise HearthValueError("a ClipPlayer needs at least one clip")
        self.clips = dict(clips)
        self.on_event = on_event
        self.name = ""
        self.t = 0.0
        self.finished = False
        self._done_frames = -1                       # frames whose events have been reported
        self._pending: list[str] = []
        self.play(start or next(iter(self.clips)))

    @property
    def clip(self) -> Clip:
        return self.clips[self.name]

    def play(self, name: str, restart: bool = False, force: bool = False) -> bool:
        """Switch to clip ``name`` (from its first frame). Playing the clip already playing
        carries on unless ``restart``. Returns False if the current one-off clip is more
        important (see :attr:`Clip.priority`) and ``force`` isn't given."""
        if name not in self.clips:
            from ..errors import RegistryError
            raise RegistryError(f"no clip called {name!r}", hint=f"one of {', '.join(self.clips)}")
        if name == self.name and not restart and not self.finished:
            return True
        if self.name and not force and not self.clip.loop and not self.finished and \
                self.clips[name].priority < self.clip.priority:
            return False
        self.name, self.t, self.finished, self._done_frames = name, 0.0, False, -1
        self._report_up_to(0)
        return True

    @property
    def index(self) -> int:
        """Which frame of the clip is showing (0 for the first)."""
        n = len(self.clip.frames)
        raw = int(self.t * self.clip.fps + 1e-9)
        return raw % n if self.clip.loop else min(raw, n - 1)

    @property
    def frame(self) -> Any:
        """The frame showing now."""
        return self.clip.frames[self.index]

    def _report_up_to(self, raw: int) -> None:
        clip = self.clip
        n = len(clip.frames)
        for r in range(self._done_frames + 1, raw + 1):
            ev = clip.events.get(r % n)
            if ev:
                self._pending.append(ev)
        self._done_frames = max(self._done_frames, raw)

    def update(self, dt: float) -> list[str]:
        """Move on by ``dt`` seconds. Returns the events that happened, in order (frame events,
        and ``"end:NAME"`` when a one-off clip finishes), also passing each to ``on_event``."""
        if dt > 0:
            self.t += dt
            for _ in range(64):                       # a long dt may run through several clips
                clip = self.clip
                n = len(clip.frames)
                raw = int(self.t * clip.fps + 1e-9)
                if clip.loop or raw < n:
                    self._report_up_to(raw)
                    break
                if self.finished:
                    break
                self._report_up_to(n - 1)
                self.finished = True
                self._pending.append(f"end:{self.name}")
                if not clip.next:
                    break
                leftover = self.t - n / clip.fps
                self.play(clip.next, restart=True, force=True)
                self.t = leftover
        fired, self._pending = self._pending, []
        if self.on_event:
            for e in fired:
                self.on_event(e)
        return fired


# ------------------------------------------------------------------------ impact
def _noise(seed: float, t: float) -> float:
    """Smooth noise in -1..1 from a few sines (cheap, and the same every run)."""
    return (math.sin(t * 13.1 + seed * 7.3) * 0.5 + math.sin(t * 29.7 + seed * 3.1) * 0.3
            + math.sin(t * 47.3 + seed * 11.7) * 0.2)


class Shake:
    """Screen shake with *trauma*: :meth:`add` some (0 to 1) on a hit; it decays over time, and
    the shake grows with its square, so a big hit shakes much more than a small one, and
    several small ones add up. :meth:`offset` is how far to move things now, in cells."""

    def __init__(self, max_x: int = 3, max_y: int = 1, decay: float = 1.6, seed: float = 0.0):
        self.max_x, self.max_y, self.decay, self.seed = max_x, max_y, decay, seed
        self.trauma = 0.0
        self.t = 0.0

    def add(self, amount: float) -> None:
        self.trauma = min(1.0, self.trauma + max(0.0, amount))

    def update(self, dt: float) -> None:
        self.t += dt
        self.trauma = max(0.0, self.trauma - self.decay * dt)

    @property
    def active(self) -> bool:
        return self.trauma > 0

    def offset(self) -> tuple[int, int]:
        """``(dx, dy)`` in cells (``(0, 0)`` with reduced motion)."""
        if reduce_motion() or not self.trauma:
            return 0, 0
        k = self.trauma * self.trauma
        return (round(self.max_x * k * _noise(self.seed, self.t)),
                round(self.max_y * k * _noise(self.seed + 40, self.t)))


class Flash:
    """A colour washed over things for a moment, by key (a fighter, a tile…)::

        flash.hit(enemy, "#ffffff", 0.2)
        colour = flash.tint(enemy, colour)   # in the drawing code

    Normally it flickers between the flash colour and a second one (``alt``) while it lasts;
    with reduced motion it's one soft glow that fades, with no flickering."""

    RATE = 16                                       # flickers per second

    def __init__(self):
        self._on: dict[Any, list] = {}               # key → [time left, duration, colour, alt]
        self.t = 0.0

    def hit(self, key: Any, color: str = "#ffffff", duration: float = 0.2, alt: str | None = None) -> None:
        self._on[_key(key)] = [duration, duration, color, alt]

    def update(self, dt: float) -> None:
        self.t += dt
        for k in list(self._on):
            self._on[k][0] -= dt
            if self._on[k][0] <= 0:
                del self._on[k]

    def active(self, key: Any) -> bool:
        return _key(key) in self._on

    def amount(self, key: Any) -> float:
        """How strong the flash on ``key`` is now, 0 to 1."""
        e = self._on.get(_key(key))
        if e is None:
            return 0.0
        k = e[0] / e[1] if e[1] else 0.0
        return 0.5 * k if reduce_motion() else max(0.4, k)

    def color(self, key: Any) -> str | None:
        """The flash colour showing on ``key`` this moment (None when there's no flash)."""
        e = self._on.get(_key(key))
        if e is None:
            return None
        if e[3] and not reduce_motion() and int(self.t * self.RATE) % 2:
            return e[3]
        return e[2]

    def tint(self, key: Any, color: str) -> str:
        """``color`` with the flash mixed in."""
        c = self.color(key)
        if c is None:
            return color
        return lerp_color(color, c, self.amount(key))


def _key(k: Any) -> Any:
    try:
        hash(k)
        return k
    except TypeError:
        return id(k)


class HitStop:
    """A moment when time stops, so a blow feels heavy: :meth:`freeze` for a few hundredths of
    a second, and pass the game's ``dt`` through :meth:`scale` (it's 0 while frozen). Freezes
    don't stack up: a new one only lengthens what's left. Off with reduced motion."""

    def __init__(self, longest: float = 0.25):
        self.left = 0.0
        self.longest = longest

    def freeze(self, seconds: float) -> None:
        if not reduce_motion():
            self.left = min(self.longest, max(self.left, seconds))

    @property
    def frozen(self) -> bool:
        return self.left > 0

    def scale(self, dt: float) -> float:
        """The ``dt`` the game should use: 0 while frozen (and what's left over after)."""
        if self.left <= 0:
            return dt
        used = min(self.left, dt)
        self.left -= used
        return dt - used


@dataclass
class Popup:
    """One rising, fading label (see :class:`Popups`)."""
    key: Any
    text: str
    style: str
    duration: float = 1.0
    rise: float = 2.0
    big: bool = False
    age: float = 0.0

    @property
    def k(self) -> float:
        return min(1.0, self.age / self.duration) if self.duration else 1.0

    @property
    def dy(self) -> int:
        """How many rows above its spot it is now (it eases up, then stops)."""
        if reduce_motion():
            return 0
        k = min(1.0, self.age / (self.duration * 0.6))
        return -round(self.rise * (1 - (1 - k) ** 3))

    @property
    def fading(self) -> bool:
        return self.k > 0.75


class Popups:
    """Numbers and words that pop up over things and drift away: damage, healing, "miss",
    "WEAK!". Add them by key; when drawing each thing, draw its :meth:`for_key` labels at
    ``y + popup.dy``. Several on one key stack instead of overlapping."""

    def __init__(self, duration: float = 1.0, rise: float = 2.0):
        self.items: list[Popup] = []
        self.duration, self.rise = duration, rise

    def add(self, key: Any, text: str, style: str = "bold", big: bool = False,
            duration: float | None = None) -> Popup:
        p = Popup(_key(key), text, style, duration or self.duration, self.rise + (1 if big else 0), big)
        self.items.append(p)
        return p

    def update(self, dt: float) -> None:
        for p in self.items:
            p.age += dt
        self.items = [p for p in self.items if p.age < p.duration]

    def for_key(self, key: Any) -> list[tuple[Popup, int]]:
        """``[(popup, extra rows up)]`` for ``key``: the newest at its own height, older ones
        pushed up a row each, so they don't sit on top of each other."""
        mine = [p for p in self.items if p.key == _key(key)]
        out = []
        for i, p in enumerate(reversed(mine)):
            out.append((p, i))
        return list(reversed(out))

    def style(self, p: Popup) -> str:
        """The popup's style, dimmed as it fades out."""
        return p.style + (" dim" if p.fading else "")

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self) -> Iterable[Popup]:  # type: ignore[override]
        return iter(self.items)
