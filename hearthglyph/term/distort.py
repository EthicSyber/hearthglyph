"""Distortion: passes that move pixels (or whole characters) about rather than recolour them.
Shockwave rings, ripples on water, heat haze, an underwater wobble, a swirl and a lens.

They are post-processing passes (:mod:`hearthglyph.term.post`), so they go in a scene's
``post`` list or :func:`~hearthglyph.term.post.apply` runs them over a pixel canvas or the
screen's cells::

    from hearthglyph.term.distort import HeatHaze, Shockwave, Underwater

    boom = Shockwave(0.5, 0.6, start=self.t)                # a ring from that spot, now
    apply(canvas, [boom, HeatHaze(area=(0.3, 0.5, 0.4, 0.5))], self.t)
    self.post = [Underwater()]                              # the whole scene, under water

Places are shares of the area (``0.5, 0.5`` is its middle) and sizes are in cells across, so
an effect looks the same on a pixel canvas in any mode as on plain text; up and down, a cell
counts as two, as it is twice as tall as it is wide. Reduced motion leaves everything still.
"""
from __future__ import annotations

import math
from typing import Any

from .pixels import MODES
from .post import Pass


def _still() -> bool:
    from .motion import reduce_motion
    return reduce_motion()


class Warp(Pass):
    """A pass that moves things about. A warp says, for a point ``(u, v)`` of an area ``W``
    across and ``H`` down (in cells across, half-cells down), where to take what shows there
    from: ``warp(u, v, W, H, t) → (du, dv)``. ``bounds`` limits the work to a box, and warps
    that shift whole rows or columns give ``row_shift``/``col_shift`` instead, which is quicker.
    On cells (text) only the rows of those move, as columns moving up and down break up words."""

    def warp(self, u: float, v: float, W: float, H: float, t: float) -> tuple[float, float] | None:
        """Where to look from point ``(u, v)``: an offset, or None to leave it."""
        return None

    def bounds(self, W: float, H: float, t: float) -> tuple[float, float, float, float] | None:
        """The box ``(u0, v0, u1, v1)`` the warp can touch at time ``t`` (None: nothing)."""
        return (0.0, 0.0, W, H)

    def done(self, t: float) -> bool:
        """Whether it has finished (a shockwave that has spread out); a pass can then be dropped."""
        return False

    row_shift: Any = None
    col_shift: Any = None

    # ------------------------------------------------------------------ pixels
    def on_pixels(self, canvas: Any, t: float, region) -> None:
        """Move the pixels of ``region`` for time ``t``."""
        if _still():
            return
        cpc, rpc = MODES.get(canvas.mode, (1, 2))
        x0, y0, w, h = region
        if w <= 0 or h <= 0:
            return
        W, H = w / cpc, h / rpc * 2
        if self.row_shift is not None or self.col_shift is not None:
            self._separable(canvas.px, canvas.width, x0, y0, w, h, W, H, t, cpc, rpc / 2)
            return
        box = self.bounds(W, H, t)
        if box is None:
            return
        u0, v0, u1, v1 = box
        bx0, bx1 = max(0, math.floor(u0 * cpc)), min(w, math.ceil(u1 * cpc))
        by0, by1 = max(0, math.floor(v0 * rpc / 2)), min(h, math.ceil(v1 * rpc / 2))
        if bx1 <= bx0 or by1 <= by0:
            return
        CW, px = canvas.width, canvas.px
        src = px[:]
        for y in range(by0, by1):
            v = (y + 0.5) / rpc * 2
            row = (y0 + y) * CW + x0
            for x in range(bx0, bx1):
                d = self.warp((x + 0.5) / cpc, v, W, H, t)
                if d is None:
                    continue
                sx = min(w - 1, max(0, math.floor(x + d[0] * cpc)))
                sy = min(h - 1, max(0, math.floor(y + d[1] * rpc / 2)))
                px[row + x] = src[(y0 + sy) * CW + x0 + sx]

    def _separable(self, px: list, CW: int, x0: int, y0: int, w: int, h: int, W: float, H: float, t: float,
                   per_u: float, per_v: float) -> None:
        if self.row_shift is not None:                      # each row slides across
            for y in range(h):
                du = self.row_shift((y + 0.5) / per_v, W, H, t)
                n = round(du * per_u) if du else 0
                if n:
                    i = (y0 + y) * CW + x0
                    seg = px[i:i + w]
                    n = max(-w + 1, min(w - 1, n))
                    px[i:i + w] = seg[n:] + [seg[-1]] * n if n > 0 else [seg[0]] * -n + seg[:n]
        if self.col_shift is not None:                      # each column slides up or down
            for x in range(w):
                dv = self.col_shift((x + 0.5) / per_u, W, H, t)
                n = round(dv * per_v) if dv else 0
                if n:
                    col = [px[(y0 + y) * CW + x0 + x] for y in range(h)]
                    n = max(-h + 1, min(h - 1, n))
                    col = col[n:] + [col[-1]] * n if n > 0 else [col[0]] * -n + col[:n]
                    for y in range(h):
                        px[(y0 + y) * CW + x0 + x] = col[y]

    # ------------------------------------------------------------------ cells
    def on_cells(self, buf: Any, t: float, region) -> None:
        """Move whole characters of ``region`` for time ``t`` (coarser, for text and widgets)."""
        if _still():
            return
        x0, y0, w, h = region
        if w <= 0 or h <= 0:
            return
        W, H = float(w), float(h * 2)
        BW = buf.width
        if self.row_shift is not None or self.col_shift is not None:
            if self.row_shift is None:                       # columns moving would break up words:
                return                                       # on cells, only rows sway
            col, self.col_shift = self.col_shift, None
            try:
                self._separable(buf.chars, BW, x0, y0, w, h, W, H, t, 1.0, 2.0)
                self._separable(buf.styles, BW, x0, y0, w, h, W, H, t, 1.0, 2.0)
            finally:
                self.col_shift = col
            return
        box = self.bounds(W, H, t)
        if box is None:
            return
        u0, v0, u1, v1 = box
        chars, styles = buf.chars, buf.styles
        src_c, src_s = chars[:], styles[:]
        for y in range(max(0, math.floor(v0 / 2)), min(h, math.ceil(v1 / 2))):
            for x in range(max(0, math.floor(u0)), min(w, math.ceil(u1))):
                d = self.warp(x + 0.5, (y + 0.5) * 2, W, H, t)
                if d is None:
                    continue
                sx = min(w - 1, max(0, math.floor(x + 0.5 + d[0])))
                sy = min(h - 1, max(0, math.floor(y + 0.5 + d[1] / 2)))
                if (sx, sy) != (x, y):
                    i, j = (y0 + y) * BW + x0 + x, (y0 + sy) * BW + x0 + sx
                    chars[i], styles[i] = src_c[j], src_s[j]


def _bump(d: float, width: float) -> float:
    """1 at 0, falling smoothly to 0 at ±width."""
    if abs(d) >= width:
        return 0.0
    k = 1 - abs(d) / width
    return k * k * (3 - 2 * k)


class Shockwave(Warp):
    """A ring that spreads from ``(x, y)`` (shares of the area) from time ``start``, pushing
    what it passes outward, and fades.

    :param speed: cells a second it spreads
    :param width: how thick the ring is, in cells
    :param strength: how far it pushes, in cells
    :param life: seconds until it has gone
    """

    def __init__(self, x: float = 0.5, y: float = 0.5, start: float = 0.0, speed: float = 30.0,
                 width: float = 3.0, strength: float = 1.5, life: float = 1.2):
        self.x, self.y, self.start = x, y, start
        self.speed, self.width, self.strength, self.life = speed, width, strength, life

    def done(self, t: float) -> bool:
        """Whether the ring has faded away."""
        return t - self.start >= self.life

    def _ring(self, t: float) -> tuple[float, float] | None:
        age = t - self.start
        if age < 0 or age >= self.life:
            return None
        return age * self.speed, self.strength * (1 - age / self.life) ** 1.5

    def bounds(self, W, H, t):
        """The ring's box."""
        got = self._ring(t)
        if got is None or got[1] <= 0.01:
            return None
        r = got[0] + self.width
        cu, cv = self.x * W, self.y * H
        return cu - r, cv - r, cu + r, cv + r

    def warp(self, u, v, W, H, t):
        """Pushed outward where the ring is."""
        r, s = self._ring(t) or (0.0, 0.0)
        du, dv = u - self.x * W, v - self.y * H
        d = math.hypot(du, dv)
        k = _bump(d - r, self.width) * s
        if k <= 0.01 or d < 1e-6:
            return None
        return -du / d * k, -dv / d * k


class Ripple(Warp):
    """Rings rolling out of ``(x, y)`` for as long as it lasts (a stone in a pond, a drip),
    ``wavelength`` cells apart, out to ``radius`` cells."""

    def __init__(self, x: float = 0.5, y: float = 0.5, radius: float = 14.0, wavelength: float = 4.0,
                 speed: float = 6.0, strength: float = 0.7):
        self.x, self.y, self.radius, self.wavelength = x, y, radius, wavelength
        self.speed, self.strength = speed, strength

    def bounds(self, W, H, t):
        """A box round the rings."""
        cu, cv = self.x * W, self.y * H
        return cu - self.radius, cv - self.radius, cu + self.radius, cv + self.radius

    def warp(self, u, v, W, H, t):
        """Pushed in and out along the rings."""
        du, dv = u - self.x * W, v - self.y * H
        d = math.hypot(du, dv)
        if d >= self.radius or d < 1e-6:
            return None
        k = math.sin((d - t * self.speed) * 2 * math.pi / self.wavelength) * self.strength * (1 - d / self.radius)
        return du / d * k, dv / d * k


class HeatHaze(Warp):
    """Air shimmering over something hot: rows wavering side to side, strongest at the bottom
    of ``area`` (shares of the region: x, y, width, height) and fading upward."""

    def __init__(self, strength: float = 0.8, area: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
                 speed: float = 9.0, scale: float = 1.3, seed: int = 0):
        self.strength, self.area, self.speed, self.scale, self.seed = strength, area, speed, scale, seed

    def row_shift(self, v: float, W: float, H: float, t: float) -> float:
        """How far row ``v`` slides across."""
        ax, ay, aw, ah = self.area
        top, bottom = ay * H, (ay + ah) * H
        if not top <= v < bottom or ah <= 0:
            return 0.0
        k = (v - top) / max(1e-6, bottom - top)            # 0 at the top of the area, 1 at the bottom
        wobble = (math.sin(v * self.scale + t * self.speed + self.seed)
                  + 0.5 * math.sin(v * self.scale * 2.7 - t * self.speed * 1.6 + self.seed * 3))
        return wobble / 1.5 * self.strength * k

    def on_pixels(self, canvas: Any, t: float, region) -> None:
        """Shimmer the rows of ``area`` within ``region``."""
        x0, y0, w, h = region
        ax, ay, aw, ah = self.area
        super().on_pixels(canvas, t, (x0 + round(ax * w), y0, max(0, round(aw * w)), h))

    def on_cells(self, buf: Any, t: float, region) -> None:
        """Shimmer whole characters (rows sliding by a cell at a time)."""
        x0, y0, w, h = region
        ax, ay, aw, ah = self.area
        super().on_cells(buf, t, (x0 + round(ax * w), y0, max(0, round(aw * w)), h))


class Underwater(Warp):
    """Everything wavering as if seen through water: rows sway side to side and columns bob up
    and down, in slow waves ``wavelength`` cells long (on text, only the rows sway)."""

    def __init__(self, strength: float = 0.9, wavelength: float = 12.0, speed: float = 2.2):
        self.strength, self.wavelength, self.speed = strength, wavelength, speed

    def row_shift(self, v: float, W: float, H: float, t: float) -> float:
        """How far row ``v`` sways."""
        return math.sin(v * 2 * math.pi / self.wavelength + t * self.speed) * self.strength

    def col_shift(self, u: float, W: float, H: float, t: float) -> float:
        """How far column ``u`` bobs."""
        return math.sin(u * 2 * math.pi / (self.wavelength * 1.6) - t * self.speed * 0.8) * self.strength * 0.8


class Swirl(Warp):
    """A twist about ``(x, y)``, ``angle`` degrees at the middle and none at ``radius`` cells
    (a portal, a whirlpool, a spell going off); ``spin`` turns it further each second."""

    def __init__(self, x: float = 0.5, y: float = 0.5, radius: float = 12.0, angle: float = 120.0,
                 spin: float = 0.0):
        self.x, self.y, self.radius, self.angle, self.spin = x, y, radius, angle, spin

    def bounds(self, W, H, t):
        """The swirl's box."""
        cu, cv = self.x * W, self.y * H
        return cu - self.radius, cv - self.radius, cu + self.radius, cv + self.radius

    def warp(self, u, v, W, H, t):
        """Turned about the middle, more the nearer it is."""
        du, dv = u - self.x * W, v - self.y * H
        d = math.hypot(du, dv)
        if d >= self.radius:
            return None
        a = math.radians(self.angle + self.spin * t) * (1 - d / self.radius) ** 2
        ca, sa = math.cos(a), math.sin(a)
        return du * ca - dv * sa - du, du * sa + dv * ca - dv


class Lens(Warp):
    """A round lens at ``(x, y)``, ``radius`` cells across: ``power`` above 0 magnifies (a
    magnifying glass, a bubble), below 0 pinches (a black hole)."""

    def __init__(self, x: float = 0.5, y: float = 0.5, radius: float = 8.0, power: float = 0.6):
        self.x, self.y, self.radius, self.power = x, y, radius, power

    def bounds(self, W, H, t):
        """The lens's box."""
        cu, cv = self.x * W, self.y * H
        return cu - self.radius, cv - self.radius, cu + self.radius, cv + self.radius

    def warp(self, u, v, W, H, t):
        """Drawn in towards the middle (or pushed out)."""
        du, dv = u - self.x * W, v - self.y * H
        d = math.hypot(du, dv)
        if d >= self.radius:
            return None
        k = d / self.radius
        scale = 1 - self.power * (1 - k * k)                # 1 at the rim, 1 − power at the middle
        return du * scale - du, dv * scale - dv


__all__ = ["Warp", "Shockwave", "Ripple", "HeatHaze", "Underwater", "Swirl", "Lens"]
