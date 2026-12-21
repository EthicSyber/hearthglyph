"""A sky for 3D worlds: colours from the horizon up, a sun or moon, drifting clouds and stars::

    from hearthglyph.engine.sky3d import SKIES, Sky

    world.sky = SKIES["dusk"]
    world.sky = Sky(("#8aa8c8", "#24448a"), clouds=0.4, sun=(-1, 1, 1))

It's painted only where nothing was drawn, so it costs nothing behind walls.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Sequence

from ..errors import HearthValueError
from ..term.chroma import gradient, mix
from .generate import _hash
from .math3d import Vec3, _vec
from .render3d import Camera3D

_SIDE = 64
_BANDS = 25
_THICK = 7


@dataclass(frozen=True)
class Sky:
    """What's overhead.

    ``colors`` go from the horizon up. ``clouds`` is how much of it they cover, 0 to 1, in
    ``cloud_color``, blown by ``wind`` (cloud heights a second, east and south). ``sun`` is the
    direction to the sun or moon (None for neither), ``sun_size`` how many degrees across, and
    it's lit all round by ``halo``. ``stars`` is how many there are."""
    colors: Sequence[str] = ("#8aa8d8", "#1a2a6a")
    clouds: float = 0.0
    cloud_color: str = "#f0f0f4"
    wind: tuple[float, float] = (0.03, 0.01)
    sun: Sequence[float] | None = None
    sun_color: str = "#fff4c8"
    sun_size: float = 7.0
    halo: float = 0.5
    stars: int = 0
    seed: int = 1

    def __post_init__(self) -> None:
        if not self.colors or not 0 <= self.clouds <= 1:
            raise HearthValueError("a sky needs a colour, and clouds from 0 to 1")
        object.__setattr__(self, "colors", tuple(self.colors))
        object.__setattr__(self, "sun", None if self.sun is None else tuple(_vec(self.sun, "the sun's direction")))

    def paint(self, canvas: Any, camera: Camera3D, depth: Sequence[float] | None = None, t: float = 0.0) -> None:
        """Paint it behind what's been drawn: wherever ``depth`` (a renderer's, if you have one)
        is 0. ``t`` moves the clouds."""
        W, H, px = canvas.width, canvas.height, canvas.px
        if not W or not H:
            return
        right, up, ahead = camera.axes()
        k = math.tan(math.radians(camera.fov) / 2)
        tall = k * H * canvas.aspect / W
        bands, map_ = _bands(self.colors, self.cloud_color, self.sun_color if self.sun else None), _cloud_map(self.seed)
        cover = 1 - self.clouds
        drift_x, drift_z = t * self.wind[0], t * self.wind[1]
        sun = Vec3(*self.sun).normalized() if self.sun else None
        edge = math.cos(math.radians(self.sun_size / 2))
        glow = math.cos(math.radians(min(80.0, self.sun_size * 4)))
        for y in range(H):
            row = y * W
            if depth is not None:
                line = depth[row:row + W]
                if min(line) > 0:
                    continue
            else:
                line = None
            b = tall * (1 - (y + 0.5) * 2 / H)
            sx, sy, sz = ahead.x + up.x * b, ahead.y + up.y * b, ahead.z + up.z * b
            # two pixels at a time, unless there are few: clouds are soft, and it's half the work
            wide = 2 if W >= 80 else 1
            step, first = k * 2 * wide / W, k * (wide / W - 1)
            dx, dy, dz = right.x * step, right.y * step, right.z * step
            vx, vy, vz = sx + right.x * first, sy + right.y * first, sz + right.z * first
            for x in range(0, W, wide):
                other = x + wide - 1
                if line is None or not line[x] or (other < W and not line[other]):
                    long = math.sqrt(vx * vx + vy * vy + vz * vz)
                    high = vy / long
                    band = int(high * 1.15 * (_BANDS - 1)) if high > 0 else 0
                    if band >= _BANDS:
                        band = _BANDS - 1
                    thick = warm = 0
                    if self.clouds and high > 0.05:
                        u, v = vx / vy + drift_x, vz / vy + drift_z
                        i, j = int(u * 9) % _SIDE, int(v * 9) % _SIDE
                        c = (map_[j][i] - cover) * 14
                        if c > 0:
                            thick = min(_THICK, 1 + int(c))
                            if high < 0.2:                       # they thin out towards the horizon
                                thick = int(thick * high * 5)
                    if sun is not None:
                        near = (vx * sun.x + vy * sun.y + vz * sun.z) / long
                        if near > edge and thick < 4:
                            for i in range(x, min(W, x + wide)):
                                if line is None or not line[i]:
                                    px[row + i] = self.sun_color
                            vx += dx
                            vy += dy
                            vz += dz
                            continue
                        if near > glow:
                            warm = int((near - glow) / (edge - glow) * self.halo * 8)
                            if warm > 7:
                                warm = 7
                    color = bands[band][thick][warm]
                    if line is None or not line[x]:
                        px[row + x] = color
                    if x < other < W and (line is None or not line[other]):
                        px[row + other] = color
                vx += dx
                vy += dy
                vz += dz
        for star, color in _stars(self.stars, self.seed):
            w = star.dot(ahead)
            if w > 0.05:
                x = int((star.dot(right) / w / k + 1) * W / 2)
                y = int((1 - star.dot(up) / w / tall) * H / 2)
                if 0 <= x < W and 0 <= y < H and not (depth and depth[y * W + x]):
                    if not self.clouds or map_[int(star.z / star.y * 9 + drift_z * 9) % _SIDE][int(star.x / star.y * 9 + drift_x * 9) % _SIDE] < cover:
                        px[y * W + x] = color


@lru_cache(maxsize=32)
def _bands(colors: tuple[str, ...], cloud: str, sun: str | None) -> list[list[list[str]]]:
    """Each band of the sky, by how thick the cloud over it is and how near the sun."""
    sky = gradient(list(colors) * (2 if len(colors) == 1 else 1), _BANDS)
    out = []
    for i, c in enumerate(sky):
        rows = []
        for thick in range(_THICK + 1):
            # thin cloud lets the sky through; the thickest is a little darker underneath
            shade = c if not thick else mix(c, cloud, min(1.0, 0.25 + thick * 0.17))
            if thick >= 5:
                shade = mix(shade, c, (thick - 4) * 0.1)
            rows.append([shade if not warm or sun is None else mix(shade, sun, warm / 10) for warm in range(8)])
        out.append(rows)
    return out


@lru_cache(maxsize=16)
def _cloud_map(seed: int) -> list[list[float]]:
    """Soft noise from 0 to 1, spread evenly, that wraps round."""
    grid = [[0.0] * _SIDE for _ in range(_SIDE)]
    for step, weight in ((16, 0.5), (8, 0.28), (4, 0.15), (2, 0.07)):
        n = _SIDE // step
        for y in range(_SIDE):
            j, fy = divmod(y, step)
            ky = fy / step
            ky = ky * ky * (3 - 2 * ky)
            for x in range(_SIDE):
                i, fx = divmod(x, step)
                kx = fx / step
                kx = kx * kx * (3 - 2 * kx)
                a, b = _hash(i, j, seed + step), _hash((i + 1) % n, j, seed + step)
                c, d = _hash(i, (j + 1) % n, seed + step), _hash((i + 1) % n, (j + 1) % n, seed + step)
                grid[y][x] += weight * ((a + (b - a) * kx) * (1 - ky) + (c + (d - c) * kx) * ky)
    order = sorted(v for row in grid for v in row)                # so that ``clouds`` is the share covered
    rank = {v: i / (len(order) - 1) for i, v in enumerate(order)}
    return [[rank[v] for v in row] for row in grid]


@lru_cache(maxsize=16)
def _stars(n: int, seed: int) -> list[tuple[Vec3, str]]:
    out = []
    for i in range(n):
        a, y = _hash(i, 1, seed) * 2 * math.pi, 0.04 + 0.96 * _hash(i, 2, seed)
        r = math.sqrt(max(0.0, 1 - y * y))
        out.append((Vec3(r * math.sin(a), y, r * math.cos(a)), ("#8a90b0", "#b8c0e0", "#f0f0ff", "#ffe8c8")[int(_hash(i, 3, seed) * 4) % 4]))
    return out


#: Skies ready to use.
SKIES: dict[str, Sky] = {
    "day": Sky(("#a8c0d8", "#6a94cc", "#3a64ac"), 0.38, sun=(-1.2, 1.4, 1)),
    "overcast": Sky(("#a0a4a8", "#8a9098", "#747c88"), 0.8, "#b8bcc0", (0.05, 0.02)),
    "dusk": Sky(("#e88a4a", "#b0607a", "#4a3a78", "#1a1c48"), 0.34, "#f0a080", sun=(-1, 0.22, -0.6), sun_color="#ffd890", sun_size=9,
                halo=0.9, stars=40),
    "night": Sky(("#1a2444", "#0e1430", "#06081c"), 0.22, "#2a3454", (0.02, 0.01), (0.8, 0.9, -1), "#e8ecf8", 6, 0.25, 260),
}

__all__ = ["Sky", "SKIES"]
