"""Synthwave and the demoscene, drawn into a :class:`~hearthglyph.term.pixels.PixelCanvas`.

:class:`Synthwave` is the neon sunset: a sky fading from violet to pink, a striped sun, wire
mountains, and a grid floor scrolling towards the horizon. :class:`Starfield` flies through
stars, stretching them into streaks at warp speed. The classics from the demoscene are here too:
:class:`Plasma`, a :class:`Tunnel`, :class:`Fire` and a :class:`Rotozoom` of any picture.
Each draws a whole canvas for a moment ``t``, in whatever mode the canvas is (octants give
the most detail)::

    c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
    scene = Synthwave()

    def draw(self, s):
        scene.draw(c, self.t)
        c.draw(s)

:func:`ramp` makes the colour palettes they use. With reduced motion, time stands still for
them (the picture stays, without moving).
"""
from __future__ import annotations

import math
import random
from typing import Any, Sequence

from ..errors import HearthValueError
from .color import Color

RGB = tuple[int, int, int]


def _rgb(c: str) -> RGB:
    return Color.parse(c).rgb()


def _hex(c: Sequence[float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


def ramp(colors: Sequence[str], n: int = 64) -> list[str]:
    """``n`` colours running smoothly through ``colors``."""
    if not colors:
        raise HearthValueError("a ramp needs at least one colour")
    if len(colors) == 1 or n == 1:
        return [_hex(_rgb(colors[0]))] * n
    rgbs = [_rgb(c) for c in colors]
    out = []
    for i in range(n):
        pos = i / (n - 1) * (len(rgbs) - 1)
        j = min(int(pos), len(rgbs) - 2)
        f = pos - j
        out.append(_hex([a + (b - a) * f for a, b in zip(rgbs[j], rgbs[j + 1])]))
    return out


def _now(t: float) -> float:
    from .motion import reduce_motion
    return 0.0 if reduce_motion() else t


#: Palettes for the effects.
SUNSET = ("#1a0a3a", "#5a1a7a", "#c02a8a", "#ff6a7a", "#ffb060")
NEON = ("#000010", "#2a0a6a", "#c02ad4", "#ff3aa0", "#ffe83a", "#ffffff")
FIRE = ("#000000", "#3a0a04", "#a02000", "#e04a1a", "#ff8c42", "#ffcf5a", "#fff6c8")
OCEAN = ("#02061a", "#0a2a6a", "#1a78c0", "#3ae8ff", "#e0ffff")


# ------------------------------------------------------------------------------ synthwave
class Synthwave:
    """A neon sunset over a grid: ``speed`` is how fast the floor scrolls, ``horizon`` where
    the sky meets it (0 to 1 down), and the colours can all change."""

    def __init__(self, horizon: float = 0.58, speed: float = 1.0, sky: Sequence[str] = ("#0a0420", "#3a0a5a",
                 "#c02a8a", "#ff7a5a"), sun: Sequence[str] = ("#ffe83a", "#ff8c42", "#ff3aa0"),
                 grid: str = "#ff3aa0", floor: str = "#0a0418", mountains: str = "#140828", seed: int = 3):
        self.horizon, self.speed = float(horizon), float(speed)
        self.sky, self.sun, self.grid, self.floor, self.mountains = tuple(sky), tuple(sun), grid, floor, mountains
        rng = random.Random(seed)
        self._peaks = [(rng.uniform(0, 1), rng.uniform(0.08, 0.3), rng.uniform(0.06, 0.16)) for _ in range(9)]

    def draw(self, c: Any, t: float = 0.0) -> None:
        t = _now(t)
        W, H = c.width, c.height
        hy = int(H * self.horizon)
        sky = ramp(self.sky, max(2, hy))
        for y in range(hy):
            c.fill(sky[y], 0, y, W, 1)
        sx, sr = W * 0.5, min(W * 0.22, hy * 0.75 * c.aspect)    # the sun, striped low down
        sun = ramp(self.sun, 32)
        for y in range(max(0, int(hy - sr / c.aspect * 1.6)), hy):
            dy = (y - (hy - sr / c.aspect * 0.55)) * c.aspect
            if abs(dy) > sr:
                continue
            k = (y - (hy - sr / c.aspect * 1.6)) / max(1, sr / c.aspect * 1.6)
            if k > 0.45 and int((k - 0.45) * 18 + t * 2) % 3 == 0:
                continue                                        # the stripes
            half = math.sqrt(max(0.0, sr * sr - dy * dy))
            c.fill(sun[min(31, int(k * 31))], int(sx - half), y, int(half * 2) + 1, 1)
        hm = int(hy - 1)                                       # mountains: peaks along the horizon
        tops = [hm] * W
        for px, height, width in self._peaks:
            cx = px * W
            for x in range(W):
                d = abs(x - cx) / max(1, W * width)
                if d < 1:
                    top = hy - (1 - d) * height * H
                    tops[x] = min(tops[x], int(top))
        edge = ramp((self.grid, "#ffffff"), 3)[1]
        for x in range(W):
            for y in range(max(0, tops[x]), hy):
                c.set(x, y, self.mountains)
            if tops[x] < hy - 1:
                c.set(x, tops[x], edge)
        c.fill(self.floor, 0, hy, W, H - hy)                    # the floor and its grid
        depth = H - hy
        if depth <= 0:
            return
        shift = (t * self.speed) % 1.0
        last = H + 10.0
        for k in range(1, 60):                                  # lines across, closer together far away
            z = (k - shift) * 0.25
            if z <= 0:
                continue
            y = hy + depth * (0.35 / z)
            if y >= H:
                continue
            if last - y < 2.5:                                  # too close to the last: the haze takes over
                break
            last = y
            fade = max(0.25, min(1.0, (y - hy) / depth * 1.6))
            col = _hex([a * fade + b * (1 - fade) for a, b in zip(_rgb(self.grid), _rgb(self.floor))])
            c.fill(col, 0, int(y), W, 1)
        vx = W / 2                                               # lines running to the vanishing point
        for k in range(-12, 13):
            x_far = vx + k * W * 0.04
            x_near = vx + k * W * 0.32
            c.line(x_far, hy, x_near, H - 1, self.grid)


# ------------------------------------------------------------------------------ stars
class Starfield:
    """Flying through ``count`` stars; ``speed`` how fast (past 3 they stretch into warp
    streaks), ``color`` the brightest of them."""

    def __init__(self, count: int = 300, speed: float = 1.0, color: str = "#ffffff", seed: int = 0):
        self.rng = random.Random(seed)
        self.speed = float(speed)
        self.color = color
        self.stars = [self._star(self.rng.uniform(0.05, 1.0)) for _ in range(count)]
        self._last = 0.0

    def _star(self, z: float = 1.0) -> list[float]:
        return [self.rng.uniform(-1, 1), self.rng.uniform(-1, 1), z]

    def update(self, dt: float) -> None:
        from .motion import reduce_motion
        if reduce_motion():
            dt *= 0.15
        for s in self.stars:
            s[2] -= dt * 0.25 * self.speed
            if s[2] <= 0.02:
                s[:] = self._star(1.0)

    def draw(self, c: Any, bg: str = "#02030a") -> None:
        W, H = c.width, c.height
        c.fill(bg)
        cx, cy = W / 2, H / 2
        scale = min(W, H * c.aspect) * 0.5
        shades = ramp((bg, self.color), 16)
        warp = self.speed > 3
        for x, y, z in self.stars:
            px, py = cx + x / z * scale, cy + y / z * scale / c.aspect
            if not (0 <= px < W and 0 <= py < H):
                continue
            col = shades[min(15, int((1 - z) * 16))]
            if warp:
                z2 = min(1.0, z + 0.06 * self.speed / 3)
                c.line(cx + x / z2 * scale, cy + y / z2 * scale / c.aspect, px, py, col)
            else:
                c.set(int(px), int(py), col)
                if z < 0.25:
                    c.set(int(px) + 1, int(py), col)


# ------------------------------------------------------------------------------ the classics
class Plasma:
    """Swirling sine-wave colour, through ``palette`` (:func:`ramp` colours)."""

    def __init__(self, palette: Sequence[str] = NEON, scale: float = 1.0):
        self.palette = ramp(palette, 128)
        self.scale = float(scale)
        self._tables: tuple | None = None

    def _prepare(self, W: int, H: int, a: float) -> tuple:
        if self._tables is None or self._tables[0] != (W, H, a):
            s = 8.0 / max(8, W) * self.scale * 6
            xs = [x * s for x in range(W)]
            ys = [y * a * s for y in range(H)]
            dist = [[math.sqrt((x - 6) ** 2 + (y - 4) ** 2) * 1.2 for x in xs] for y in ys]
            self._tables = ((W, H, a), xs, ys,
                            [math.sin(x * 0.7) for x in xs], [math.cos(x * 0.7) for x in xs],
                            [[math.sin(d) for d in row] for row in dist], [[math.cos(d) for d in row] for row in dist])
        return self._tables

    def draw(self, c: Any, t: float = 0.0) -> None:
        t = _now(t)
        W, H, px, pal = c.width, c.height, c.px, self.palette
        _, xs, ys, sx7, cx7, sd, cd = self._prepare(W, H, c.aspect)
        cols = [math.sin(x + t) for x in xs]
        ct, st = math.cos(t * 1.7), math.sin(t * 1.7)
        for y in range(H):
            yy = ys[y]
            ry = math.sin(yy * 1.3 + t * 0.7)
            b = yy * 0.7 + t * 1.3
            sb, cb = math.sin(b), math.cos(b)
            sdy, cdy = sd[y], cd[y]
            row = y * W
            for x in range(W):                          # sines of sums, from the tables: no sin per pixel
                v = cols[x] + ry + sx7[x] * cb + cx7[x] * sb + sdy[x] * ct - cdy[x] * st
                px[row + x] = pal[int((v + 4) * 15.999)]


class Tunnel:
    """Flying down a tunnel of rings and stripes, through ``palette``."""

    def __init__(self, palette: Sequence[str] = OCEAN, twist: float = 0.4):
        self.palette = ramp(palette, 64)
        self.twist = float(twist)
        self._table: tuple[int, int, float, list[tuple[float, float]]] | None = None

    def _tables(self, W: int, H: int, aspect: float) -> list[tuple[float, float]]:
        if self._table is None or self._table[:3] != (W, H, aspect):
            cx, cy = W / 2, H / 2
            cells = []
            for y in range(H):
                for x in range(W):
                    dx, dy = x - cx, (y - cy) * aspect
                    d = math.hypot(dx, dy)
                    cells.append((32.0 * W / 4 / max(0.5, d), math.atan2(dy, dx) / math.pi))
            self._table = (W, H, aspect, cells)
        return self._table[3]

    def draw(self, c: Any, t: float = 0.0) -> None:
        t = _now(t)
        W, H, px, pal = c.width, c.height, c.px, self.palette
        cells = self._tables(W, H, c.aspect)
        for i, (depth, angle) in enumerate(cells):
            u = depth + t * 30
            v = angle * 8 + t * self.twist * 4 + depth * 0.02
            shade = min(1.0, 90.0 / max(1.0, depth) * 0.6)         # dark far down the tunnel
            k = ((int(u / 6) + int(v)) & 1) * 0.55 + 0.45
            px[i] = pal[min(63, int(k * shade * 63))]


class Fire:
    """The old flame effect: heat rising from the bottom row, cooling as it climbs."""

    def __init__(self, palette: Sequence[str] = FIRE, seed: int = 0, cooling: float = 1.0):
        self.palette = ramp(palette, 37)
        self.rng = random.Random(seed)
        self.cooling = float(cooling)
        self.heat: list[int] = []
        self.size = (0, 0)

    def update(self, W: int, H: int) -> None:
        if (W, H) != self.size:
            self.size = (W, H)
            self.heat = [0] * (W * H)
            for x in range(W):
                if H:
                    self.heat[(H - 1) * W + x] = 36
        heat, rng = self.heat, self.rng
        for y in range(1, H):
            row = y * W
            for x in range(W):
                h = heat[row + x]
                if h == 0:
                    heat[row - W + x] = 0
                    continue
                r = rng.random()
                drift = int(r * 3) - 1
                cool = 1 if r < 0.55 * self.cooling else 0
                heat[row - W + max(0, min(W - 1, x + drift))] = max(0, h - cool)

    def draw(self, c: Any, t: float = 0.0) -> None:
        if _now(1.0) or self.size != (c.width, c.height):        # still with reduced motion
            self.update(c.width, c.height)
        pal = self.palette
        c.px[:] = [pal[h] for h in self.heat]


class Rotozoom:
    """A picture turning and zooming, tiled forever: ``texture`` is rows of palette letters
    (a sprite) or an :class:`~hearthglyph.term.image.Image`. A checkerboard if none."""

    def __init__(self, texture: Any = None, palette: dict[str, str] | None = None, speed: float = 1.0):
        if texture is None:
            texture = ["aaaabbbb"] * 4 + ["bbbbaaaa"] * 4
            palette = {"a": "#ff3aa0", "b": "#2a0a6a"}
        if hasattr(texture, "data") and hasattr(texture, "width"):
            img = texture
            self.tex = [[_hex(img.get(x, y)[:3]) for x in range(img.width)] for y in range(img.height)]
        else:
            if not palette:
                raise HearthValueError("a sprite texture needs its palette")
            self.tex = [[palette.get(ch, "#000000") for ch in row] for row in texture]
        if not self.tex or not self.tex[0]:
            raise HearthValueError("the texture is empty")
        self.speed = float(speed)

    def draw(self, c: Any, t: float = 0.0) -> None:
        t = _now(t) * self.speed
        W, H, px, tex = c.width, c.height, c.px, self.tex
        th, tw = len(tex), len(tex[0])
        ang = t * 0.6
        zoom = (0.12 + 0.08 * (1 + math.sin(t * 0.8))) * 8 / max(8, min(len(tex[0]), len(tex)) * 1.0) * 1.6
        ca, sa = math.cos(ang) * zoom, math.sin(ang) * zoom
        cx, cy = W / 2, H / 2
        a = c.aspect
        for y in range(H):
            dy = (y - cy) * a
            bu, bv = -cx * ca - dy * sa + t * 4, cx * sa - dy * ca
            for x in range(W):
                u, v = bu + x * ca, bv - x * sa
                px[y * W + x] = tex[int(v) % th][int(u) % tw]


__all__ = ["Synthwave", "Starfield", "Plasma", "Tunnel", "Fire", "Rotozoom", "ramp", "SUNSET", "NEON", "FIRE",
           "OCEAN"]
