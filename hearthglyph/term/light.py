"""Light on a grid: coloured light sources that fall off softly, flicker or pulse, are stopped by
walls, aim like spotlights, or stream in as beams; and a :class:`LightMap` that adds them up and
lights a :class:`~hearthglyph.term.pixels.PixelCanvas` with them, pixel by pixel.

A light map is a grid of light levels (one per tile, or per cell: whatever grid you use). Each
level is an ``(r, g, b)`` multiplier: ``(1, 1, 1)`` leaves a colour as it is, ``(0, 0, 0)`` makes
it black, and a warm light like ``(1.2, 0.9, 0.6)`` turns things orange and a little brighter::

    lights = LightMap(40, 20, ambient=0.05)              # a dark cave
    lights.add(Light(12, 8, radius=6, color="#ffb050", flicker=0.4), t=clock, opaque=is_wall)
    lights.add(Light(30, 4, radius=10, cone=(90, 40)))   # a spotlight pointing down
    lights.add_ray(0, 0, angle=35, length=30, width=3, color="#fff2c0", intensity=0.5)
    lights.shade(canvas, cell=8)                          # light every pixel of the canvas
    lights.level(12, 8)                                   # how bright one tile is, 0 and up

Light between tiles is blended, so a torch's glow is a smooth circle even with eight pixels to
a tile. Colours in ``emissive`` (lava, flames) shine whatever the light. With
:func:`~hearthglyph.term.motion.reduce_motion` on, flickering slows to a gentle breathing.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable

from ..errors import HearthValueError
from .motion import reduce_motion

__all__ = ["Light", "LightMap", "shadowcast", "FALLOFFS"]

RGB = tuple[float, float, float]
Opaque = Callable[[int, int], bool]


def _rgb(c: "str | RGB") -> RGB:
    if isinstance(c, str):
        h = c.lstrip("#")
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in h):
            raise HearthValueError(f"a light's colour is #rrggbb, not {c!r}")
        return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    return float(c[0]), float(c[1]), float(c[2])


#: How light fades with distance (``d`` is the distance over the radius, 0 to 1).
FALLOFFS: dict[str, Callable[[float], float]] = {
    "smooth": lambda d: (1 - d * d) ** 2,
    "linear": lambda d: 1 - d,
    "soft": lambda d: 1 - d * d * (3 - 2 * d),
    "hard": lambda d: 1.0 if d < 0.9 else (1 - d) * 10,
}


@dataclass
class Light:
    """A light at ``(x, y)`` reaching ``radius`` cells. Coordinates are cells, measured
    centre to centre: a light at ``(12, 8)`` sits in the middle of cell (12, 8); fractions
    place it between cells.

    :param color: its colour (``#ffb050`` is a warm flame)
    :param intensity: how strong it is at its centre (1 lights a colour fully)
    :param flicker: 0 to 1, how much it flickers like a flame
    :param pulse: 0 to 1, how much it swells and fades (``speed`` times a second)
    :param cone: ``(direction, width)`` in degrees for a spotlight (0 right, 90 down)
    :param falloff: one of :data:`FALLOFFS`
    """
    x: float
    y: float
    radius: float = 6.0
    color: str = "#ffd8a8"
    intensity: float = 1.0
    flicker: float = 0.0
    pulse: float = 0.0
    speed: float = 1.0
    cone: tuple[float, float] | None = None
    falloff: str = "smooth"
    seed: int = 0

    def __post_init__(self):
        if self.radius <= 0:
            raise HearthValueError("a light's radius must be above 0", value=self.radius)
        if self.falloff not in FALLOFFS:
            raise HearthValueError(f"unknown falloff {self.falloff!r}", hint=f"one of {', '.join(FALLOFFS)}")
        _rgb(self.color)

    def strength(self, t: float = 0.0) -> float:
        """How strong it is at time ``t`` (flicker and pulse included)."""
        k = self.intensity
        s = self.seed * 1.37
        if self.flicker:
            if reduce_motion():
                wave = 0.5 + 0.5 * math.sin(t * 1.3 + s)             # a slow breath, no flicker
            else:
                wave = (0.5 + 0.25 * math.sin(t * 9.1 + s) + 0.15 * math.sin(t * 23.7 + s * 2)
                        + 0.1 * math.sin(t * 41.3 + s * 3))
            k *= 1 - self.flicker * 0.45 * (1 - wave)
        if self.pulse:
            k *= 1 - self.pulse * 0.5 * (1 - math.sin(t * self.speed * math.tau + s))    # between 1 - pulse and 1
        return max(0.0, k)

    def reach(self, dx: float, dy: float) -> float:
        """How much of its light reaches an offset ``(dx, dy)`` from it, 0 to 1 (distance and
        the spotlight's cone; walls are the light map's business)."""
        d = math.hypot(dx, dy) / self.radius
        if d >= 1:
            return 0.0
        k = FALLOFFS[self.falloff](d)
        if self.cone is not None and (dx or dy):
            direction, width = self.cone
            ang = math.degrees(math.atan2(dy, dx))
            off = abs((ang - direction + 180) % 360 - 180)
            half = width / 2
            if off > half + 8:
                return 0.0
            if off > half:
                k *= 1 - (off - half) / 8                          # a soft edge to the beam
        return k


def shadowcast(ox: int, oy: int, radius: int, opaque: Opaque, width: int, height: int) -> set[tuple[int, int]]:
    """Every cell within ``radius`` that can be seen from ``(ox, oy)`` past ``opaque`` cells
    (which are themselves seen, so walls get lit). Recursive shadowcasting, eight octants."""
    seen = {(ox, oy)}
    r2 = radius * radius

    def cast(row: int, start: float, end: float, xx: int, xy: int, yx: int, yy: int) -> None:
        if start < end:
            return
        new_start = start
        for dist in range(row, radius + 1):
            blocked = False
            dy = -dist
            for dx in range(-dist, 1):
                l_slope = (dx - 0.5) / (dy + 0.5)
                r_slope = (dx + 0.5) / (dy - 0.5)
                if start < r_slope:
                    continue
                if end > l_slope:
                    break
                mx, my = ox + dx * xx + dy * xy, oy + dx * yx + dy * yy
                inside = 0 <= mx < width and 0 <= my < height
                if dx * dx + dy * dy <= r2 and inside:
                    seen.add((mx, my))
                wall = not inside or opaque(mx, my)
                if blocked:
                    if wall:
                        new_start = r_slope
                    else:
                        blocked = False
                        start = new_start
                elif wall and dist < radius:
                    blocked = True
                    cast(dist + 1, start, l_slope, xx, xy, yx, yy)
                    new_start = r_slope
            if blocked:
                break

    for xx, xy, yx, yy in ((1, 0, 0, 1), (0, 1, 1, 0), (0, -1, 1, 0), (-1, 0, 0, 1),
                           (-1, 0, 0, -1), (0, -1, -1, 0), (0, 1, -1, 0), (1, 0, 0, -1)):
        cast(1, 1.0, 0.0, xx, xy, yx, yy)
    return seen


class LightMap:
    """Light levels over a ``width``×``height`` grid. ``ambient`` is the light everywhere before
    any source is added: a number (0 dark, 1 daylight) or a colour (``"#202838"``, moonlight)."""

    def __init__(self, width: int, height: int, ambient: "float | str | RGB" = 0.0):
        if width < 0 or height < 0:
            raise HearthValueError("a light map can't have a negative size")
        self.width, self.height = width, height
        self._shadows: dict[tuple, list[tuple[int, float]]] = {}
        self.clear(ambient)

    def clear(self, ambient: "float | str | RGB | None" = None) -> None:
        """Back to just the ambient light (optionally a new one)."""
        if ambient is not None:
            self.ambient: RGB = (float(ambient),) * 3 if isinstance(ambient, (int, float)) else _rgb(ambient)
        n = self.width * self.height
        ar, ag, ab = self.ambient
        self.r, self.g, self.b = [ar] * n, [ag] * n, [ab] * n
        self.touched: set[int] = set()

    # ------------------------------------------------------------- adding light
    def _cells(self, light: Light, opaque: Opaque | None, key) -> list[tuple[int, float]]:
        """``[(index, how much reaches it)]`` for a light, its shadows worked out once per key."""
        cache_key = None if key is None else (key, light.x, light.y, light.radius, light.cone, light.falloff)
        if cache_key is not None and cache_key in self._shadows:
            return self._shadows[cache_key]
        cx, cy = int(math.floor(light.x)), int(math.floor(light.y))
        r = int(math.ceil(light.radius))
        visible = shadowcast(cx, cy, r, opaque, self.width, self.height) if opaque is not None else None
        out = []
        for y in range(max(0, cy - r), min(self.height, cy + r + 1)):
            for x in range(max(0, cx - r), min(self.width, cx + r + 1)):
                if visible is not None and (x, y) not in visible:
                    continue
                k = light.reach(x - light.x, y - light.y)
                if k > 0:
                    out.append((y * self.width + x, k))
        if cache_key is not None:
            if len(self._shadows) > 512:
                self._shadows.clear()
            self._shadows[cache_key] = out
        return out

    def add(self, light: Light, t: float = 0.0, opaque: Opaque | None = None, key=None) -> None:
        """Add one light (at time ``t``, for flicker). With ``opaque(x, y)`` it casts shadows;
        give a ``key`` (anything naming the walls, like the map) and its shadows are worked out
        once and reused while it stays put."""
        s = light.strength(t)
        if s <= 0:
            return
        lr, lg, lb = _rgb(light.color)
        lr, lg, lb = lr * s, lg * s, lb * s
        r, g, b, touched = self.r, self.g, self.b, self.touched
        for i, k in self._cells(light, opaque, key):
            r[i] += lr * k
            g[i] += lg * k
            b[i] += lb * k
            touched.add(i)

    def add_all(self, lights: Iterable[Light], t: float = 0.0, opaque: Opaque | None = None, key=None) -> None:
        for light in lights:
            self.add(light, t, opaque, key)

    def add_ray(self, x: float, y: float, angle: float, length: float, width: float = 2.0,
                color: str = "#fff4d0", intensity: float = 0.6, t: float = 0.0, shimmer: float = 0.0) -> None:
        """A beam of light from ``(x, y)`` heading ``angle`` degrees (0 right, 90 down) for
        ``length`` cells, ``width`` cells across, fading along it and to its edges: light
        through a window, a searchlight, a holy shaft from above. ``shimmer`` makes it waver."""
        lr, lg, lb = _rgb(color)
        a = math.radians(angle)
        ux, uy = math.cos(a), math.sin(a)
        if shimmer and not reduce_motion():
            intensity *= 1 - shimmer * 0.3 * (0.5 + 0.5 * math.sin(t * 3.1 + x))
        half = max(0.5, width / 2)
        reach = length + half
        x0, x1 = int(math.floor(min(x, x + ux * length) - half)), int(math.ceil(max(x, x + ux * length) + half))
        y0, y1 = int(math.floor(min(y, y + uy * length) - half)), int(math.ceil(max(y, y + uy * length) + half))
        for cy in range(max(0, y0), min(self.height, y1 + 1)):
            for cx in range(max(0, x0), min(self.width, x1 + 1)):
                px, py = cx + 0.5 - x, cy + 0.5 - y
                along = px * ux + py * uy
                if not 0 <= along <= reach:
                    continue
                across = abs(px * uy - py * ux)
                if across > half:
                    continue
                k = intensity * (1 - along / reach) * (1 - (across / half) ** 2)
                if k <= 0:
                    continue
                i = cy * self.width + cx
                self.r[i] += lr * k
                self.g[i] += lg * k
                self.b[i] += lb * k
                self.touched.add(i)

    # ------------------------------------------------------------- reading it
    def at(self, x: int, y: int) -> RGB:
        """The light at a cell as an ``(r, g, b)`` multiplier (the ambient light off the grid)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            i = y * self.width + x
            return self.r[i], self.g[i], self.b[i]
        return self.ambient

    def level(self, x: int, y: int) -> float:
        """How bright a cell is: 0 black, 1 fully lit (it can go above 1)."""
        r, g, b = self.at(x, y)
        return 0.3 * r + 0.55 * g + 0.15 * b

    def lit(self, threshold: float = 0.12) -> set[tuple[int, int]]:
        """Every cell at least ``threshold`` bright."""
        w = self.width
        out = set()
        for i in range(self.width * self.height):
            if 0.3 * self.r[i] + 0.55 * self.g[i] + 0.15 * self.b[i] >= threshold:
                out.add((i % w, i // w))
        return out

    def apply(self, color: str, light: RGB) -> str:
        """``color`` under ``light``: multiplied, with a little extra glow where the light is
        brighter than full."""
        return _apply(color, light)

    def shade(self, canvas, cell: int = 1, ox: int = 0, oy: int = 0, smooth: bool = True,
              only: Callable[[int, int], bool] | None = None, emissive: "set[str] | frozenset[str]" = frozenset()) -> None:
        """Light every pixel of a :class:`~hearthglyph.term.pixels.PixelCanvas`. Grid cell
        ``(x, y)`` covers canvas pixels from ``(x * cell + ox, y * cell + oy)``, ``cell`` wide.
        ``smooth`` blends the light between cells; ``only(x, y)`` limits it to some cells (the
        others are left as they are); pixels whose colour is in ``emissive`` aren't changed."""
        W, H, px = canvas.width, canvas.height, canvas.px
        w, h = self.width, self.height
        amb = self.ambient
        identity = amb == (1.0, 1.0, 1.0)
        R, G, B = self.r, self.g, self.b
        cache = _cache
        if len(cache) > 60000:
            cache.clear()
        for py in range(H):
            gy = (py - oy) / cell - 0.5
            row = py * W
            ty = int(math.floor((py - oy) / cell))
            for pxx in range(W):
                c = px[row + pxx]
                if c is None or c in emissive:
                    continue
                tx = int(math.floor((pxx - ox) / cell))
                if only is not None and not only(tx, ty):
                    continue
                if smooth and cell > 1:
                    gx = (pxx - ox) / cell - 0.5
                    x0, y0 = int(math.floor(gx)), int(math.floor(gy))
                    fx, fy = gx - x0, gy - y0
                    acc = [0.0, 0.0, 0.0]
                    any_touched = False
                    for (xx, yy, wgt) in ((x0, y0, (1 - fx) * (1 - fy)), (x0 + 1, y0, fx * (1 - fy)),
                                          (x0, y0 + 1, (1 - fx) * fy), (x0 + 1, y0 + 1, fx * fy)):
                        if 0 <= xx < w and 0 <= yy < h:
                            i = yy * w + xx
                            if i in self.touched:
                                any_touched = True
                            acc[0] += R[i] * wgt
                            acc[1] += G[i] * wgt
                            acc[2] += B[i] * wgt
                        else:
                            acc[0] += amb[0] * wgt
                            acc[1] += amb[1] * wgt
                            acc[2] += amb[2] * wgt
                    if identity and not any_touched:
                        continue
                    light = (acc[0], acc[1], acc[2])
                else:
                    if not (0 <= tx < w and 0 <= ty < h):
                        light = amb
                    else:
                        i = ty * w + tx
                        if identity and i not in self.touched:
                            continue
                        light = (R[i], G[i], B[i])
                key = (c, int(light[0] * 32), int(light[1] * 32), int(light[2] * 32))
                out = cache.get(key)
                if out is None:
                    out = cache[key] = _apply(c, (key[1] / 32, key[2] / 32, key[3] / 32))
                px[row + pxx] = out


_cache: dict[tuple, str] = {}


def _apply(color: str, light: RGB) -> str:
    h = color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    lr, lg, lb = light
    extra = max(0.0, (lr + lg + lb) / 3 - 1) * 0.35      # over-bright light glows a little
    out = []
    for c, l in ((r, lr), (g, lg), (b, lb)):
        v = c * min(l, 1.6) + 255 * extra * min(1.0, l)
        out.append(max(0, min(255, int(v + 0.5))))
    return "#{:02x}{:02x}{:02x}".format(*out)
