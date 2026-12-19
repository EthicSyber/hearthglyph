"""Mode 7 floors: a texture laid flat and seen in perspective from a camera that moves and
turns over it, the way kart racers and old overworld maps did it, with things standing on it::

    from hearthglyph.term.mode7 import Billboard, Mode7, Texture, checker

    floor = Mode7(Texture(TRACK, PALETTE, scale=2), x=40, y=60, angle=90, fog="#a8c8f0")
    floor.turn(30 * dt)
    floor.move(12 * dt)                                   # forward along where it faces
    floor.draw(canvas)
    floor.billboards(canvas, [Billboard(52, 60, TREE, TREE_PALETTE, width=3)])

The texture's ``x`` runs to the right along its rows and ``y`` down them. An ``angle`` of 0
faces up the texture (towards smaller ``y``), 90 to the right; turning is clockwise.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from ..errors import HearthValueError
from .pixels import PixelCanvas, TRANSPARENT


class Texture:
    """A floor: rows of palette letters, each letter ``scale`` world units across, repeating
    for ever when ``wrap`` (else ``void`` past its edges, None to show nothing there)."""

    def __init__(self, rows: Sequence[str], palette: Mapping[str, str], scale: float = 1.0, wrap: bool = True,
                 void: str | None = None):
        if not rows or not rows[0]:
            raise HearthValueError("a texture needs at least one row")
        if scale <= 0:
            raise HearthValueError("a texture's scale must be more than 0", value=scale)
        width = max(len(r) for r in rows)
        self.grid = [[None if ch in TRANSPARENT else palette.get(ch) for ch in r.ljust(width, ".")] for r in rows]
        missing = sorted({ch for r in rows for ch in r if ch not in TRANSPARENT and ch not in palette})
        if missing:
            raise HearthValueError(f"letter {missing[0]!r} has no colour in the palette", value=missing[0])
        self.width, self.height = width, len(rows)
        self.scale, self.wrap, self.void = float(scale), wrap, void

    @property
    def size(self) -> tuple[float, float]:
        """How big it is in world units."""
        return self.width * self.scale, self.height * self.scale

    def sample(self, x: float, y: float) -> str | None:
        """The colour at world point ``(x, y)``."""
        i, j = math.floor(x / self.scale), math.floor(y / self.scale)
        if self.wrap:
            return self.grid[j % self.height][i % self.width]
        if 0 <= i < self.width and 0 <= j < self.height:
            return self.grid[j][i]
        return self.void


def checker(a: str = "#4a7a3a", b: str = "#5a8a44", size: int = 4) -> Texture:
    """A checkerboard floor, squares ``size`` world units across."""
    return Texture(["ab", "ba"], {"a": a, "b": b}, scale=size)


@dataclass(eq=False)
class Billboard:
    """Something standing on the floor, always facing the camera: pixel art ``width`` world
    units wide (its height in proportion), its bottom middle at ``(x, y)``, ``z`` above the floor."""
    x: float
    y: float
    pixels: Sequence[str] = ()
    palette: Mapping[str, str] = field(default_factory=dict)
    width: float = 2.0
    z: float = 0.0


class Mode7:
    """A camera over a floor.

    :param floor: a :class:`Texture`, or a function ``(x, y) → colour``
    :param x, y: where the camera is, in world units
    :param angle: which way it faces, in degrees clockwise from up the texture
    :param height: how high it is above the floor
    :param horizon: where the horizon is, as a share of the canvas's height
    :param fov: how wide it sees, in degrees across
    :param fog: a colour the floor fades into towards the horizon (or None)
    :param fog_start, fog_end: where the fade starts and where it is complete, in world units
    :param sky: colours from the top of the canvas down to the horizon (or None to leave it)
    """

    def __init__(self, floor: "Texture | Callable[[float, float], str | None]", x: float = 0.0, y: float = 0.0,
                 angle: float = 0.0, height: float = 6.0, horizon: float = 0.35, fov: float = 70.0,
                 fog: str | None = None, fog_start: float = 20.0, fog_end: float = 120.0,
                 sky: Sequence[str] | None = None):
        if not 1 <= fov <= 170:
            raise HearthValueError("fov must be 1 to 170 degrees", value=fov)
        self.floor = floor
        self.x, self.y, self.angle = float(x), float(y), float(angle)
        self.height, self.horizon, self.fov = float(height), float(horizon), float(fov)
        self.fog, self.fog_start, self.fog_end = fog, float(fog_start), float(fog_end)
        self.sky = tuple(sky) if sky else None
        self._fogged: dict[tuple[str, int], str] = {}

    # ------------------------------------------------------------------ moving
    @property
    def facing(self) -> tuple[float, float]:
        """A unit step forward, in world units."""
        a = math.radians(self.angle)
        return math.sin(a), -math.cos(a)

    def move(self, forward: float, right: float = 0.0) -> None:
        """Move ``forward`` along where it faces and ``right`` across."""
        fx, fy = self.facing
        self.x += fx * forward - fy * right
        self.y += fy * forward + fx * right

    def turn(self, degrees: float) -> None:
        """Turn clockwise (negative: anticlockwise)."""
        self.angle = (self.angle + degrees) % 360

    # ------------------------------------------------------------------ seeing
    def _lens(self, canvas: PixelCanvas) -> tuple[float, float, float]:
        fx = (canvas.width / 2) / math.tan(math.radians(self.fov) / 2)
        return fx, fx / canvas.aspect, self.horizon * canvas.height

    def project(self, canvas: PixelCanvas, x: float, y: float, z: float = 0.0) -> tuple[float, float, float] | None:
        """Where world point ``(x, y)``, ``z`` above the floor, is on the canvas, and how many
        pixels across a world unit there is: ``(px, py, scale)``, or None behind the camera."""
        fx, fy, hy = self._lens(canvas)
        dx, dy = x - self.x, y - self.y
        f0, f1 = self.facing
        depth = dx * f0 + dy * f1
        if depth <= 0.05:
            return None
        side = dx * -f1 + dy * f0
        return canvas.width / 2 + side * fx / depth, hy + (self.height - z) * fy / depth, fx / depth

    def unproject(self, canvas: PixelCanvas, px: float, py: float) -> tuple[float, float] | None:
        """The floor point under canvas pixel ``(px, py)`` (None above the horizon)."""
        fx, fy, hy = self._lens(canvas)
        p = py + 0.5 - hy
        if p <= 0:
            return None
        depth = self.height * fy / p
        side = (px + 0.5 - canvas.width / 2) * depth / fx
        f0, f1 = self.facing
        return self.x + f0 * depth - f1 * side, self.y + f1 * depth + f0 * side

    def _fog(self, colour: str, k: int) -> str:
        key = (colour, k)
        got = self._fogged.get(key)
        if got is None:
            from .chroma import mix
            got = self._fogged[key] = mix(colour, self.fog, k / 16)
            if len(self._fogged) > 20000:
                self._fogged.clear()
        return got

    def draw(self, canvas: PixelCanvas) -> None:
        """Paint the sky (if any) and the floor."""
        W, H = canvas.width, canvas.height
        fx, fy, hy = self._lens(canvas)
        px = canvas.px
        top = max(0, min(H, math.ceil(hy - 0.5)))
        if self.sky:
            from .retro import ramp
            cols = ramp(self.sky, max(2, top))
            for y in range(top):
                px[y * W:(y + 1) * W] = [cols[min(len(cols) - 1, y)]] * W
        f0, f1 = self.facing
        r0, r1 = -f1, f0
        tex = self.floor if isinstance(self.floor, Texture) else None
        sample = self.floor if tex is None else None
        fog, fs, fe = self.fog, self.fog_start, self.fog_end
        for y in range(top, H):
            p = y + 0.5 - hy
            if p <= 0:
                continue
            depth = self.height * fy / p
            step = depth / fx
            off = (0.5 - W / 2) * step
            u = self.x + f0 * depth + r0 * off
            v = self.y + f1 * depth + r1 * off
            su, sv = r0 * step, r1 * step
            k = 0
            if fog is not None and depth > fs:
                k = min(16, int((depth - fs) / max(1e-6, fe - fs) * 16))
            row = y * W
            if tex is not None:
                grid, tw, th, sc = tex.grid, tex.width, tex.height, tex.scale
                inv = 1.0 / sc
                u, v, su, sv = u * inv, v * inv, su * inv, sv * inv
                wrap, void = tex.wrap, tex.void
                for x in range(W):
                    i, j = math.floor(u), math.floor(v)
                    if wrap:
                        c = grid[j % th][i % tw]
                    elif 0 <= i < tw and 0 <= j < th:
                        c = grid[j][i]
                    else:
                        c = void
                    if c is not None:
                        px[row + x] = self._fog(c, k) if k else c
                    u += su
                    v += sv
            else:
                for x in range(W):
                    c = sample(u, v)
                    if c is not None:
                        px[row + x] = self._fog(c, k) if k else c
                    u += su
                    v += sv

    def billboards(self, canvas: PixelCanvas, things: Sequence[Billboard], near: float = 0.5,
                   far: float | None = None) -> None:
        """Draw things standing on the floor, far ones first, sized for their distance (closer
        than ``near`` or further than ``far`` world units: not drawn)."""
        seen = []
        for b in things:
            got = self.project(canvas, b.x, b.y, b.z)
            if got is None:
                continue
            depth = got[2]
            dist = (canvas.width / 2) / math.tan(math.radians(self.fov) / 2) / depth
            if dist < near or (far is not None and dist > far):
                continue
            seen.append((dist, got, b))
        seen.sort(key=lambda e: -e[0])
        for dist, (sx, sy, scale), b in seen:
            w = max((len(r) for r in b.pixels), default=0)
            if not w:
                continue
            pw = b.width * scale
            if pw < 1:
                continue
            ph = pw * len(b.pixels) / w / canvas.aspect                # square art, in proportion
            canvas.blit_scaled(sx - pw / 2, sy - ph, b.pixels, b.palette, pw, ph)


__all__ = ["Mode7", "Texture", "Billboard", "checker"]
