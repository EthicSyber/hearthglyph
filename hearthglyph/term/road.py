"""Pseudo-3D roads, the way arcade racers drew them: the road is a string of short segments,
each projected as a band of grass, kerb, road and lane lines, with curves and hills that ease
in and out, and things beside the road shrinking into the distance::

    from hearthglyph.term.road import Road, RoadView

    road = Road()
    road.straight(40)
    road.curve(60, 4)                  # bends right (negative: left)
    road.hill(50, 20)                  # up and down again; a negative height dips
    road.scenery(TREE, TREE_PALETTE, every=6, side=-1.6, width=900)

    view = RoadView(road)
    view.draw(canvas, z=self.z, x=self.x)          # how far along, and where across (−1 to 1)

Distances are in world units: a segment is ``segment_length`` long and the road ``width`` wide
(from the middle to each edge); ``x`` across the road is −1 at the left edge and 1 at the right.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from ..errors import HearthValueError
from .pixels import PixelCanvas

#: Colours for a road: the light and dark bands alternate down the road.
COLOURS = {"grass": ("#4a8a3a", "#428032"), "kerb": ("#e8e8e8", "#c83a2a"), "road": ("#6a6a72", "#646470"),
           "lane": ("#e8e8e0", None), "sky": ("#3a6ac8", "#a8d0f8"), "fog": None}


@dataclass(eq=False)
class Sprite:
    """Something beside (or on) the road: pixel art ``width`` world units wide at ``offset``
    across the road (−1 the left edge, 1 the right, beyond for the verges)."""
    offset: float
    pixels: Sequence[str]
    palette: Mapping[str, str]
    width: float = 600.0
    name: str = ""


@dataclass(eq=False)
class Segment:
    """One short stretch of road: where it starts (``z``), how high its ends are, how much it
    bends, and what stands beside it."""
    index: int
    z: float
    y1: float
    y2: float
    curve: float
    sprites: list[Sprite] = field(default_factory=list)

    @property
    def light(self) -> bool:
        """Whether it's one of the lighter bands."""
        return (self.index // 3) % 2 == 0


def _ease_in(a: float, b: float, k: float) -> float:
    return a + (b - a) * k * k


def _ease_out(a: float, b: float, k: float) -> float:
    return a + (b - a) * (1 - (1 - k) * (1 - k))


def _ease_in_out(a: float, b: float, k: float) -> float:
    return a + (b - a) * (-math.cos(k * math.pi) / 2 + 0.5)


class Road:
    """A road, built a piece at a time.

    :param segment_length: how long each segment is
    :param width: half the road's width (the middle to an edge)
    :param lanes: how many lanes (lines between them)
    """

    def __init__(self, segment_length: float = 200.0, width: float = 2000.0, lanes: int = 3):
        if segment_length <= 0 or width <= 0 or lanes < 1:
            raise HearthValueError("segment_length and width must be more than 0, lanes at least 1",
                                   value=(segment_length, width, lanes))
        self.segment_length, self.width, self.lanes = float(segment_length), float(width), lanes
        self.segments: list[Segment] = []

    # ------------------------------------------------------------------ building
    @property
    def length(self) -> float:
        """How long it is, start to end (it loops round after)."""
        return len(self.segments) * self.segment_length

    def _height(self) -> float:
        return self.segments[-1].y2 if self.segments else 0.0

    def _add(self, curve: float, y: float) -> None:
        i = len(self.segments)
        self.segments.append(Segment(i, i * self.segment_length, self._height(), y, curve))

    def add(self, enter: int, hold: int, leave: int, curve: float = 0.0, hill: float = 0.0) -> "Road":
        """A piece of road: ``enter`` segments easing into the bend and climb, ``hold`` at full
        bend, ``leave`` easing out. ``hill`` is how far it climbs in all, in segment lengths
        (negative goes down)."""
        if min(enter, hold, leave) < 0 or enter + hold + leave == 0:
            raise HearthValueError("a piece needs some segments, none negative", value=(enter, hold, leave))
        start = self._height()
        end = start + hill * self.segment_length
        total = enter + hold + leave
        for n in range(enter):
            self._add(_ease_in(0, curve, n / max(1, enter)), _ease_in_out(start, end, (n + 1) / total))
        for n in range(hold):
            self._add(curve, _ease_in_out(start, end, (enter + n + 1) / total))
        for n in range(leave):
            self._add(_ease_out(curve, 0, n / max(1, leave)), _ease_in_out(start, end, (enter + hold + n + 1) / total))
        return self

    def straight(self, n: int = 25) -> "Road":
        """A straight, level piece."""
        return self.add(0, n, 0)

    def curve(self, n: int = 50, amount: float = 4.0, hill: float = 0.0) -> "Road":
        """A bend (to the right; negative bends left), easing in and out."""
        third = max(1, n // 3)
        return self.add(third, n - 2 * third, third, amount, hill)

    def hill(self, n: int = 50, height: float = 20.0) -> "Road":
        """Up ``height`` segment lengths and back down (negative: a dip)."""
        half = max(1, n // 2)
        self.add(half // 2, half - half // 2 * 2, half // 2, 0, height)
        return self.add(half // 2, (n - half) - half // 2 * 2, half // 2, 0, -height)

    def level(self, n: int = 30) -> "Road":
        """Back down (or up) to height 0 over ``n`` segments, so the road can loop."""
        return self.add(n // 3, n - 2 * (n // 3), n // 3, 0, -self._height() / self.segment_length)

    def scenery(self, pixels: Sequence[str], palette: Mapping[str, str], every: int = 8, side: float = -1.5,
                width: float = 600.0, start: int = 0, both: bool = False, name: str = "") -> "Road":
        """Put a sprite beside the road every ``every`` segments, ``side`` across (beyond ±1 is
        off the road), on both sides with ``both``."""
        if every < 1:
            raise HearthValueError("every must be at least 1", value=every)
        for i in range(start, len(self.segments), every):
            self.segments[i].sprites.append(Sprite(side, pixels, palette, width, name))
            if both:
                self.segments[i].sprites.append(Sprite(-side, pixels, palette, width, name))
        return self

    def segment_at(self, z: float) -> Segment:
        """The segment at distance ``z`` (looping round)."""
        if not self.segments:
            raise HearthValueError("the road has no segments yet")
        return self.segments[int(z // self.segment_length) % len(self.segments)]

    def height_at(self, z: float) -> float:
        """How high the road is at distance ``z``."""
        seg = self.segment_at(z)
        k = (z % self.segment_length) / self.segment_length
        return seg.y1 + (seg.y2 - seg.y1) * k


@dataclass
class _P:
    x: float
    y: float
    w: float
    scale: float


class RoadView:
    """The camera on a :class:`Road`.

    :param height: how high the camera is
    :param fov: how wide it sees, in degrees
    :param distance: how many segments ahead to draw
    :param colours: as :data:`COLOURS` (some or all)
    :param fog: a colour far segments fade into (or None)
    """

    def __init__(self, road: Road, height: float = 1000.0, fov: float = 100.0, distance: int = 200,
                 colours: Mapping[str, object] | None = None, fog: str | None = None):
        self.road, self.height, self.fov, self.distance = road, float(height), float(fov), int(distance)
        self.colours = dict(COLOURS)
        self.colours.update(colours or {})
        self.fog = fog
        self.depth = 1 / math.tan(math.radians(self.fov) / 2)
        self.drawn: list[tuple[Segment, float, float, float, float]] = []

    def _project(self, canvas: PixelCanvas, wx: float, wy: float, wz: float, cx: float, cy: float,
                 cz: float) -> _P | None:
        dz = wz - cz
        if dz <= 1e-6:
            return None
        scale = self.depth / dz
        W, H = canvas.width, canvas.height
        sx = W / 2 + scale * (wx - cx) * W / 2
        sy = H / 2 - scale * (wy - cy) * W / 2 / canvas.aspect
        return _P(sx, sy, scale * self.road.width * W / 2, scale)

    def draw(self, canvas: PixelCanvas, z: float, x: float = 0.0, sky: bool = True,
             traffic: Sequence[tuple[float, Sprite]] = ()) -> None:
        """Draw the road as seen from distance ``z`` along it and ``x`` across it (−1 to 1),
        then the things beside it, far ones first. ``traffic`` is things that move, as
        ``(distance along the road, Sprite)`` (other cars), drawn with the scenery."""
        road = self.road
        if not road.segments:
            return
        W, H = canvas.width, canvas.height
        col = self.colours
        if sky and col.get("sky"):
            from .retro import ramp
            top, bottom = col["sky"]
            cols = ramp((top, bottom), max(2, H // 2 + 1))
            for yy in range(H):
                canvas.px[yy * W:(yy + 1) * W] = [cols[min(len(cols) - 1, yy)]] * W
        n = len(road.segments)
        L = road.segment_length
        base = road.segment_at(z)
        k = (z % L) / L
        cam_y = self.height + road.height_at(z)
        cam_x = x * road.width
        dx = -base.curve * k                                 # bends add up as they come
        bx = 0.0
        clip = float(H)
        self.drawn = []
        for i in range(self.distance):
            seg = road.segments[(base.index + i) % n]
            loop = road.length if seg.index < base.index else 0.0
            p1 = self._project(canvas, 0.0, seg.y1, seg.z + loop, cam_x - bx, cam_y, z)
            p2 = self._project(canvas, 0.0, seg.y2, seg.z + L + loop, cam_x - bx - dx, cam_y, z)
            bx += dx
            dx += seg.curve
            if p1 is None or p2 is None:
                continue
            self.drawn.append((seg, p1.x, p1.y, p1.scale, clip))  # what was already in front of it
            if p2.y >= p1.y or p2.y >= clip:                   # behind a hill, or facing away
                continue
            self._segment(canvas, seg, p1, p2, i)
            clip = p2.y
        moving: dict[int, list[tuple[float, Sprite]]] = {}
        for tz, sp in traffic:
            seg = road.segment_at(tz)
            moving.setdefault(seg.index, []).append(((tz % L) / L, sp))
        self._sprites(canvas, moving)

    def _band(self, seg: Segment, name: str) -> str | None:
        light, dark = self.colours[name]
        return light if seg.light else dark

    def _shade(self, colour: str | None, i: int) -> str | None:
        if colour is None or not self.fog:
            return colour
        from .chroma import mix
        return mix(colour, self.fog, min(1.0, (i / max(1, self.distance)) ** 1.5))

    def _segment(self, canvas: PixelCanvas, seg: Segment, p1: _P, p2: _P, i: int) -> None:
        W = canvas.width
        grass = self._shade(self._band(seg, "grass"), i)
        y1, y2 = p1.y, p2.y
        canvas.polygon([(0, y2), (W, y2), (W, y1), (0, y1)], grass, outline=False)

        def trap(w1: float, w2: float, colour: str | None, at: float = 0.0) -> None:
            if colour is None:
                return
            canvas.polygon([(p1.x + at * p1.w - w1, y1), (p1.x + at * p1.w + w1, y1),
                            (p2.x + at * p2.w + w2, y2), (p2.x + at * p2.w - w2, y2)], colour, outline=False)
        trap(p1.w * 1.15, p2.w * 1.15, self._shade(self._band(seg, "kerb"), i))
        trap(p1.w, p2.w, self._shade(self._band(seg, "road"), i))
        lane = self._band(seg, "lane")
        if lane and self.road.lanes > 1:
            lane = self._shade(lane, i)
            for n in range(1, self.road.lanes):
                at = -1 + 2 * n / self.road.lanes
                trap(max(0.4, p1.w / 32), max(0.4, p2.w / 32), lane, at)

    def _sprites(self, canvas: PixelCanvas, moving: Mapping[int, list[tuple[float, Sprite]]]) -> None:
        drawn = self.drawn
        for n in range(len(drawn) - 1, -1, -1):                  # far ones first
            seg, sx, sy, scale, clip = drawn[n]
            if seg.index in moving and n + 1 < len(drawn):         # partway along: between this end and the next
                _, nx, ny, nscale, _ = drawn[n + 1]
                for k, sp in sorted(moving[seg.index], key=lambda e: -e[0]):
                    self._sprite(canvas, sp, sx + (nx - sx) * k, sy + (ny - sy) * k,
                                 scale + (nscale - scale) * k, clip)
            for sp in seg.sprites:
                self._sprite(canvas, sp, sx, sy, scale, clip)

    def _sprite(self, canvas: PixelCanvas, sp: Sprite, sx: float, sy: float, scale: float, clip: float) -> None:
        w = max((len(r) for r in sp.pixels), default=0)
        px_w = sp.width * scale * canvas.width / 2
        if not w or px_w < 1:
            return
        x = sx + sp.offset * self.road.width * scale * canvas.width / 2
        px_h = px_w * len(sp.pixels) / w / canvas.aspect             # square art, in proportion
        canvas.blit_scaled(x - px_w / 2, sy - px_h, sp.pixels, sp.palette, px_w, px_h, bottom=clip)

    def sprite_at(self, x: float, z: float, reach: float = 0.3) -> Sprite | None:
        """A sprite within ``reach`` (in road widths) of ``x`` across in the segment at ``z``
        (for hitting a tree when off the road)."""
        for sp in self.road.segment_at(z).sprites:
            half = sp.width / self.road.width / 2
            if abs(sp.offset - x) < half + reach:
                return sp
        return None


class RoadCar:
    """A car on a :class:`Road`: speed and steering, bends pushing it outward, grass slowing it,
    and crashes. Hit something beside the road and it spins out, slides back to the road's edge
    and can go again a moment later; run into the back of another car and it's bumped aside
    and slowed. ``update`` returns what happened: ``"crash"``, ``"bump"``, ``"grass"`` (just
    left the road), ``"road"`` (back on it) and ``"lap"``.

    :param max_speed: top speed, in road units a second
    :param grip: how quickly it steers across (road widths a second at top speed)
    :param centrifugal: how hard bends push it outward (0 for cars that keep to their lane)
    :param width: how wide it is, in road widths (−1 to 1 is the road)
    :param spin: how long a crash lasts, in seconds
    """

    def __init__(self, road: Road, z: float = 0.0, x: float = 0.0, max_speed: float = 12000.0, grip: float = 2.2,
                 centrifugal: float = 0.3, width: float = 0.45, spin: float = 1.1, name: str = ""):
        self.road, self.z, self.x, self.speed = road, float(z), float(x), 0.0
        self.max_speed, self.grip, self.centrifugal, self.width = float(max_speed), grip, centrifugal, width
        self.spin_time = spin
        self.name = name
        self.state = "driving"                      # driving, spinning or recovering
        self.timer = 0.0
        self.angle = 0.0                            # how far it has spun (or wobbles), in degrees, for drawing
        self.rumble = 0                             # −1, 0 or 1: a pixel of judder on the grass
        self.lap, self.lap_time, self.best = 1, 0.0, None
        self._from = self._to = 0.0
        self._dir = 1
        self._wobble = 0.0
        self._clock = 0.0

    @property
    def off_road(self) -> bool:
        """Whether it's on the grass."""
        return abs(self.x) > 1.0

    @property
    def crashed(self) -> bool:
        """Whether it's spinning out after a crash (and can't be driven)."""
        return self.state == "spinning"

    def hit(self, ahead: float = 1.0) -> Sprite | None:
        """Scenery it's touching, within ``ahead`` segments in front."""
        road = self.road
        for n in range(int(ahead) + 1):
            for sp in road.segment_at(self.z + n * road.segment_length).sprites:
                if abs(sp.offset - self.x) < sp.width / road.width / 2 * 0.7 + self.width / 2:
                    return sp
        return None

    def crash(self, toward: float | None = None) -> None:
        """Spin out now, ending up ``toward`` across the road (its nearer edge by default)."""
        side = 1 if self.x >= 0 else -1
        self.state, self.timer = "spinning", self.spin_time
        self.speed = 0.0
        self._from = self.x
        self._to = side * 0.8 if toward is None else toward
        self._dir = -side

    def update(self, dt: float, steer: float = 0.0, gas: bool = False, brake: bool = False,
               traffic: "Sequence[RoadCar]" = ()) -> list[str]:
        """Drive for ``dt`` seconds: ``steer`` −1 to 1, ``gas`` and ``brake`` held or not;
        ``traffic`` is the other cars, which it can run into the back of."""
        events: list[str] = []
        road = self.road
        if not road.segments:
            return events
        self._clock += dt
        was_off = self.off_road
        if self.state == "spinning":
            self.timer -= dt
            k = 1 - max(0.0, self.timer) / self.spin_time
            ease = 1 - (1 - k) ** 3
            self.x = self._from + (self._to - self._from) * ease
            self.angle = self._dir * 720 * ease
            if self.timer <= 1e-9:                               # (sums of dt don't land on 0 exactly)
                self.state, self.timer, self.angle = "recovering", 0.8, 0.0
            self._lap(0.0, dt, events)
            return events
        if self.state == "recovering":
            self.timer -= dt
            if self.timer <= 1e-9:
                self.state = "driving"
        pct = self.speed / self.max_speed
        turn = dt * self.grip * max(0.35, pct)                    # always some steering, even crawling
        seg = road.segment_at(self.z)
        self.x += steer * turn - dt * self.grip * pct * pct * seg.curve * self.centrifugal
        if brake:
            self.speed -= self.max_speed * dt
        elif gas:
            self.speed += self.max_speed / 5 * dt
        else:
            self.speed -= self.max_speed / 5 * dt
        if self.off_road and self.speed > self.max_speed / 4:      # the grass slows it
            self.speed -= self.max_speed / 2 * dt
        self.x = max(-2.5, min(2.5, self.x))
        self.speed = max(0.0, min(self.max_speed, self.speed))
        if self.state == "driving" and self.off_road and self.hit() is not None:
            self.crash()
            events.append("crash")
            self._lap(0.0, dt, events)
            return events
        for other in traffic:
            if other is self:
                continue
            gap = (other.z - self.z) % road.length
            if gap < road.segment_length * 1.5 and abs(other.x - self.x) < (self.width + other.width) / 2 \
                    and self.speed > other.speed:
                self.speed = other.speed * 0.7
                self.x += (0.18 if self.x >= other.x else -0.18)
                self._wobble = 0.4
                events.append("bump")
                break
        if self._wobble > 0:
            self._wobble = max(0.0, self._wobble - dt)
            self.angle = math.sin(self._wobble * 40) * 14 * self._wobble / 0.4
        else:
            self.angle = 0.0
        self.rumble = (1 if int(self._clock * 24) % 2 else -1) if self.off_road and self.speed > 0 else 0
        if self.off_road != was_off:
            events.append("grass" if self.off_road else "road")
        self._lap(self.speed * dt, dt, events)
        return events

    def _lap(self, move: float, dt: float, events: list[str]) -> None:
        before = self.z
        self.z = (self.z + move) % self.road.length
        self.lap_time += dt
        if self.z < before:
            self.best = self.lap_time if self.best is None else min(self.best, self.lap_time)
            self.lap += 1
            self.lap_time = 0.0
            events.append("lap")


__all__ = ["Road", "RoadView", "RoadCar", "Segment", "Sprite", "COLOURS"]
