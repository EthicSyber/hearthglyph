"""Cameras: which part of the world is on screen, following the hero smoothly; parallax backgrounds;
cutscene pans; shake; and split screen for two players.

A :class:`Camera` is a point in the world: the world position shown at the top-left of the
view. Each step it moves towards its target (an entity, usually the hero), letting the target
roam inside a *deadzone* in the middle of the view without moving, so small steps don't make the
whole screen slide. It eases into place rather than jumping, looks ahead the way the target is
moving, and stays inside the level's *bounds*, so nothing beyond the edges shows::

    from hearthglyph.engine import Camera

    cam = Camera(follow=hero, deadzone=(8, 4), bounds=Camera.bounds_of(tiles))

    def fixed_update(self, dt):
        self.world.step(dt)
        cam.update(dt)                                 # after things have moved

    def draw(self, s):
        ox, oy = cam.origin(self.alpha, s)             # blended, shaken, rounded to cells
        tiles.draw(s, (ox, oy))
        self.world.draw(s, self.alpha, origin=(ox, oy))

:class:`Layer` draws a background that moves slower than the world (mountains, clouds) for depth,
and :func:`split` cuts a surface in two for a camera each.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..errors import HearthValueError, StateError
from ..term.anim import ease as _ease
from ..term.buffer import Surface
from ..term.layout import Rect
from ..term.motion import Shake
from .entities import Entity, Position, Velocity

DEFAULT_VIEW = (80, 24)
Bounds = tuple[float, float, float, float]


def _pair(value: Any, name: str) -> tuple[float, float]:
    try:
        a, b = value
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        raise HearthValueError(f"{name} must be two numbers, got {value!r}", value=value) from None
    if a < 0 or b < 0 or a != a or b != b:
        raise HearthValueError(f"{name} can't be negative, got {value!r}", value=value)
    return a, b


class Camera:
    """A view of the world that follows a target.

    :param follow: what to keep in view: an entity (its box's centre), a
        :class:`~hearthglyph.engine.entities.Position`, a function returning ``(x, y)``, or None
    :param deadzone: width and height of the area in the middle of the view where the target can
        move without the camera moving
    :param smoothing: seconds to cover most of the way to where it should be (0: no easing)
    :param lookahead: seconds of the target's velocity to look ahead by (0: none)
    :param bounds: ``(left, top, right, bottom)`` of the world the camera may show, or None for
        no limit; :meth:`bounds_of` makes them from tiles
    :param offset: where in the view the target sits, from the centre (``(0, 4)``: lower down)
    """

    def __init__(self, follow: Any = None, *, deadzone: tuple[float, float] = (0, 0), smoothing: float = 0.15,
                 lookahead: float = 0.0, bounds: Bounds | None = None, offset: tuple[float, float] = (0, 0),
                 view: tuple[int, int] | None = None, shake: Shake | None = None):
        self.deadzone = _pair(deadzone, "deadzone")
        if isinstance(smoothing, bool) or not isinstance(smoothing, (int, float)) or not 0 <= smoothing <= 10:
            raise HearthValueError(f"smoothing must be seconds from 0 to 10, got {smoothing!r}", value=smoothing)
        if isinstance(lookahead, bool) or not isinstance(lookahead, (int, float)) or not 0 <= lookahead <= 10:
            raise HearthValueError(f"lookahead must be seconds from 0 to 10, got {lookahead!r}", value=lookahead)
        self.smoothing = float(smoothing)
        self.lookahead = float(lookahead)
        self.offset = (float(offset[0]), float(offset[1]))
        self.bounds = self._check_bounds(bounds)
        self.view = DEFAULT_VIEW if view is None else (int(view[0]), int(view[1]))
        self.shaker = shake or Shake()
        self.shake_scale = 1.0              # the player's screen-shake setting (0 to 1)
        self.target = follow
        self.x = self.y = 0.0               # top-left of the view, in world units
        self.px = self.py = 0.0             # before the latest update (for blending)
        self._pan: dict | None = None
        self._snapped = False

    # ------------------------------------------------------------------ settings
    @staticmethod
    def _check_bounds(bounds: Any) -> Bounds | None:
        if bounds is None:
            return None
        try:
            x0, y0, x1, y1 = (float(v) for v in bounds)
        except (TypeError, ValueError):
            raise HearthValueError(f"bounds are (left, top, right, bottom), got {bounds!r}", value=bounds) from None
        if x1 < x0 or y1 < y0:
            raise HearthValueError(f"bounds have right below left or bottom above top: {bounds!r}", value=bounds)
        return x0, y0, x1, y1

    @staticmethod
    def bounds_of(tiles: Any) -> Bounds:
        """The bounds of a :class:`~hearthglyph.engine.physics.Tiles` grid (or anything with
        ``width``, ``height`` and optionally ``tw``, ``th``)."""
        tw, th = getattr(tiles, "tw", 1.0), getattr(tiles, "th", 1.0)
        return 0.0, 0.0, tiles.width * tw, tiles.height * th

    def follow(self, target: Any, snap: bool = False) -> None:
        """Follow something else (or None to stay put). ``snap=True`` jumps there at once."""
        self.target = target
        self._pan = None
        if snap:
            self.snap()

    # ------------------------------------------------------------------- where
    def _target_point(self) -> tuple[float, float] | None:
        t = self.target
        if t is None:
            return None
        if isinstance(t, Entity):
            box = t.world.box_of(t) if t.alive else None
            if box is None:
                return None
            x, y = box[0] + box[2] / 2, box[1] + box[3] / 2
            vel = t.get(Velocity)
            if vel is not None and self.lookahead:
                x += vel.dx * self.lookahead
                y += vel.dy * self.lookahead
            return x, y
        if isinstance(t, Position):
            return t.x, t.y
        if callable(t):
            x, y = t()
            return float(x), float(y)
        x, y = t
        return float(x), float(y)

    def _clamp(self, x: float, y: float) -> tuple[float, float]:
        if self.bounds is None:
            return x, y
        x0, y0, x1, y1 = self.bounds
        w, h = self.view
        x = (x0 + x1 - w) / 2 if x1 - x0 <= w else min(max(x, x0), x1 - w)
        y = (y0 + y1 - h) / 2 if y1 - y0 <= h else min(max(y, y0), y1 - h)
        return x, y

    def wanted(self) -> tuple[float, float]:
        """Where the camera would like to be now (its top-left), before easing."""
        p = self._target_point()
        if p is None:
            return self.x, self.y
        w, h = self.view
        cx, cy = self.x + w / 2 + self.offset[0], self.y + h / 2 + self.offset[1]
        dw, dh = self.deadzone[0] / 2, self.deadzone[1] / 2
        nx, ny = self.x, self.y
        if p[0] < cx - dw:
            nx += p[0] - (cx - dw)
        elif p[0] > cx + dw:
            nx += p[0] - (cx + dw)
        if p[1] < cy - dh:
            ny += p[1] - (cy - dh)
        elif p[1] > cy + dh:
            ny += p[1] - (cy + dh)
        return self._clamp(nx, ny)

    def snap(self) -> None:
        """Jump straight to the target (the start of a level, after a teleport)."""
        p = self._target_point()
        if p is not None:
            w, h = self.view
            self.x, self.y = self._clamp(p[0] - w / 2 - self.offset[0], p[1] - h / 2 - self.offset[1])
        else:
            self.x, self.y = self._clamp(self.x, self.y)
        self.px, self.py = self.x, self.y
        self._snapped = True

    def look_at(self, x: float, y: float) -> None:
        """Put the point ``x, y`` in the middle of the view at once (within the bounds)."""
        w, h = self.view
        self.x, self.y = self._clamp(x - w / 2, y - h / 2)
        self.px, self.py = self.x, self.y

    # ------------------------------------------------------------------ pans
    def pan_to(self, x: float, y: float, seconds: float = 1.0, ease: "str | Callable" = "in_out_sine",
               then: str = "hold", on_done: Callable[[], Any] | None = None) -> None:
        """Glide so the point ``x, y`` is in the middle of the view, over ``seconds`` (cutscenes).

        :param then: afterwards, ``"hold"`` there or ``"follow"`` the target again (gliding back)
        :param on_done: called when the pan arrives
        """
        if then not in ("hold", "follow"):
            raise HearthValueError(f"then must be 'hold' or 'follow', got {then!r}", value=then)
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0:
            raise HearthValueError(f"seconds can't be negative, got {seconds!r}", value=seconds)
        w, h = self.view
        end = self._clamp(x - w / 2, y - h / 2)
        self._pan = {"start": (self.x, self.y), "end": end, "t": 0.0, "length": float(seconds),
                     "ease": _ease(ease), "then": then, "on_done": on_done}

    def pan_to_entity(self, e: Entity, seconds: float = 1.0, **kw) -> None:
        """Glide to an entity's centre (then hold, or ``then="follow"`` the old target)."""
        box = e.world.box_of(e)
        if box is None:
            raise StateError("the entity needs a Position to pan to")
        self.pan_to(box[0] + box[2] / 2, box[1] + box[3] / 2, seconds, **kw)

    @property
    def panning(self) -> bool:
        """True during a pan, and while holding after one (until :meth:`release` or :meth:`follow`)."""
        return self._pan is not None

    def release(self) -> None:
        """End a pan or hold: follow the target again (easing back)."""
        self._pan = None

    def shake(self, amount: float = 0.5) -> None:
        """Shake the view (0 to 1: a hit is 0.3, an explosion 0.8), times :attr:`shake_scale`.
        Off with reduced motion."""
        if self.shake_scale > 0:
            self.shaker.add(amount * self.shake_scale)

    # ------------------------------------------------------------------- step
    def update(self, dt: float) -> None:
        """Move one step towards where the camera should be. Call it each step, after the world."""
        if not self._snapped:
            self.snap()
        self.px, self.py = self.x, self.y
        self.shaker.update(dt)
        pan = self._pan
        if pan is not None and not pan.get("held"):
            pan["t"] += dt
            k = 1.0 if pan["length"] <= 0 else min(1.0, pan["t"] / pan["length"])
            e = pan["ease"](k)
            (sx, sy), (ex, ey) = pan["start"], pan["end"]
            self.x, self.y = sx + (ex - sx) * e, sy + (ey - sy) * e
            if k >= 1.0:
                if pan["then"] == "follow":
                    self._pan = None
                else:
                    pan["held"] = True
                if pan["on_done"] is not None:
                    pan["on_done"]()
            return
        if pan is not None:
            return                                  # holding after a pan
        wx, wy = self.wanted()
        if self.smoothing <= 0:
            self.x, self.y = wx, wy
        else:
            k = 1.0 - math.exp(-dt * 3.0 / self.smoothing)     # most of the way in `smoothing` seconds
            self.x += (wx - self.x) * k
            self.y += (wy - self.y) * k
            if abs(wx - self.x) < 1e-3 and abs(wy - self.y) < 1e-3:
                self.x, self.y = wx, wy

    # ------------------------------------------------------------------ drawing
    def resize(self, width: int, height: int) -> None:
        """The view's size in cells (done for you by :meth:`origin` with a surface)."""
        new = (max(1, int(width)), max(1, int(height)))
        if new != self.view:
            # keep the middle of the view where it was
            dx, dy = (self.view[0] - new[0]) / 2, (self.view[1] - new[1]) / 2
            self.view = new
            self.x, self.y = self._clamp(self.x + dx, self.y + dy)
            self.px, self.py = self._clamp(self.px + dx, self.py + dy)

    def origin(self, alpha: float = 1.0, s: Surface | None = None) -> tuple[int, int]:
        """The world point to draw at the view's top-left: blended between steps by ``alpha``,
        shaken, and rounded to whole cells so tiles and sprites line up. Passing the surface
        keeps the view size up to date."""
        if s is not None:
            self.resize(s.width, s.height)
        k = min(max(alpha, 0.0), 1.0)
        x = self.px + (self.x - self.px) * k
        y = self.py + (self.y - self.py) * k
        dx, dy = self.shaker.offset()
        return math.floor(x + 0.5) + dx, math.floor(y + 0.5) + dy

    def to_screen(self, x: float, y: float, alpha: float = 1.0) -> tuple[int, int]:
        """Where a world point is drawn in the view."""
        ox, oy = self.origin(alpha)
        return math.floor(x - ox + 0.5), math.floor(y - oy + 0.5)

    def to_world(self, sx: int, sy: int, alpha: float = 1.0) -> tuple[float, float]:
        """The world point under a cell of the view (a mouse click)."""
        ox, oy = self.origin(alpha)
        return sx + ox, sy + oy

    def sees(self, x: float, y: float, w: float = 0.0, h: float = 0.0, margin: float = 0.0) -> bool:
        """Is any of the box ``x, y, w, h`` in view (within ``margin`` cells)?"""
        vw, vh = self.view
        return (x + w >= self.x - margin and x < self.x + vw + margin and
                y + h >= self.y - margin and y < self.y + vh + margin)

    @property
    def area(self) -> tuple[float, float, float, float]:
        """The world rectangle in view: ``(x, y, w, h)``."""
        return self.x, self.y, float(self.view[0]), float(self.view[1])

    def __repr__(self) -> str:
        return f"Camera(x={self.x:.1f}, y={self.y:.1f}, view={self.view[0]}×{self.view[1]})"


# ------------------------------------------------------------------------------ parallax
@dataclass
class Layer:
    """A background drawn behind the world, moving at ``factor`` of the camera's speed: 0 stays
    still (a sky), 0.3 is far away (mountains), 1 moves with the world.

    :param rows: lines of text; spaces are see-through
    :param style: the style to draw them in (``"#4a5a7a"``), or a dict of character → style
    :param factor: ``(across, down)`` speeds, or one number for across (down then 0)
    :param repeat: tile the rows across (and ``"both"`` down too) to fill the view
    :param at: where the rows' top-left sits in the world when the camera is at 0, 0
    """
    rows: Sequence[str]
    style: "str | dict[str, str] | None" = None
    factor: "float | tuple[float, float]" = 0.5
    repeat: "bool | str" = True
    at: tuple[float, float] = (0.0, 0.0)
    _width: int = field(default=0, repr=False)

    def __post_init__(self):
        self.rows = list(self.rows)
        if not self.rows:
            raise HearthValueError("a layer needs at least one row")
        self._width = max(len(r) for r in self.rows)
        if self._width == 0:
            raise HearthValueError("a layer needs something in its rows")
        if self.repeat not in (True, False, "both"):
            raise HearthValueError(f"repeat must be True, False or 'both', got {self.repeat!r}")

    def draw(self, s: Surface, origin: tuple[float, float]) -> None:
        """Draw the part of the layer that shows from a camera at ``origin``."""
        fx, fy = (self.factor, 0.0) if isinstance(self.factor, (int, float)) else self.factor
        ox = math.floor(origin[0] * fx - self.at[0] + 0.5)
        oy = math.floor(origin[1] * fy - self.at[1] + 0.5)
        h, w = len(self.rows), self._width
        styles = self.style if isinstance(self.style, dict) else None
        for sy in range(s.height):
            ry = sy + oy
            if self.repeat == "both":
                ry %= h
            elif not 0 <= ry < h:
                continue
            row = self.rows[ry]
            for sx in range(s.width):
                rx = sx + ox
                if self.repeat:
                    rx %= w
                elif not 0 <= rx < w:
                    continue
                ch = row[rx] if rx < len(row) else " "
                if ch != " ":
                    st = styles.get(ch) if styles is not None else self.style
                    s.text(sx, sy, ch, st)


def draw_layers(s: Surface, layers: Sequence[Layer], origin: tuple[float, float]) -> None:
    """Draw parallax layers far to near (in the order given)."""
    for layer in layers:
        layer.draw(s, origin)


# --------------------------------------------------------------------------- split screen
def split(s: Surface, parts: int = 2, across: bool = True, gap: int = 1,
          divider: str | None = "│", style: str | None = "#555555") -> list[Surface]:
    """Cut a surface into ``parts`` views side by side (``across``) or stacked, with a ``gap``
    between them (where ``divider`` is drawn). Each gets a camera of its own::

        left, right = split(s)
        for view, cam in ((left, cam1), (right, cam2)):
            o = cam.origin(alpha, view)
            world.draw(view, alpha, origin=o)
    """
    if isinstance(parts, bool) or not isinstance(parts, int) or not 1 <= parts <= 8:
        raise HearthValueError(f"parts must be 1 to 8, got {parts!r}", value=parts)
    if gap < 0:
        raise HearthValueError(f"gap can't be negative, got {gap!r}", value=gap)
    total = s.width if across else s.height
    room = total - gap * (parts - 1)
    if room < parts:
        raise HearthValueError(f"{total} cells won't split into {parts} views")
    views, start = [], 0
    for i in range(parts):
        size = room // parts + (1 if i < room % parts else 0)
        views.append(s.sub(Rect(start, 0, size, s.height)) if across else s.sub(Rect(0, start, s.width, size)))
        start += size
        if i < parts - 1 and gap:
            if divider:
                ch = divider if across or divider != "│" else "─"
                line = s.sub(Rect(start, 0, gap, s.height)) if across else s.sub(Rect(0, start, s.width, gap))
                for y in range(line.height):
                    line.text(0, y, ch * line.width, style)
            start += gap
    return views
