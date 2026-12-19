"""Turning, scaling and colour cycling for pixel sprites (rows of letters and a palette, as for
:meth:`~hearthglyph.term.pixels.PixelCanvas.blit`)::

    from hearthglyph.term.sprites import PaletteCycle, transform

    canvas.blit_transformed(40, 20, SHIP, PALETTE, angle=30, scale=1.5)     # turned about its middle
    canvas.blit_transformed(40, 20, SHIP, PALETTE, angle=30, smooth=True)   # cleaner edges

    falls = PaletteCycle(("1234", 8))           # these four colours step round 8 times a second
    canvas.blit(0, 0, WATERFALL, falls.palette(PALETTE, t))

Angles are in degrees, clockwise (as the screen's y runs down). The canvas's pixel ``aspect``
is taken into account, so a sprite keeps its shape on screen even where pixels are twice as
tall as they are wide, and a quarter turn looks like a quarter turn.
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence

from ..errors import HearthValueError
from .pixels import TRANSPARENT

_cache: dict[tuple, tuple[tuple[str, ...], tuple[float, float]]] = {}


def _rows(pixels: Sequence[str]) -> tuple[str, ...]:
    width = max((len(r) for r in pixels), default=0)
    return tuple(r.ljust(width, ".") for r in pixels)


def scale2x(pixels: Sequence[str]) -> list[str]:
    """Twice the size, with Scale2x (EPX) smoothing: diagonal steps are filled in where two
    neighbours agree, so edges come out smoother than plain doubling."""
    rows = _rows(pixels)
    h = len(rows)
    w = len(rows[0]) if rows else 0
    out = []
    for y in range(h):
        top, bottom = [], []
        for x in range(w):
            p = rows[y][x]
            a = rows[y - 1][x] if y > 0 else p
            b = rows[y][x + 1] if x < w - 1 else p
            c = rows[y][x - 1] if x > 0 else p
            d = rows[y + 1][x] if y < h - 1 else p
            if c == a and c != d and a != b:
                e0 = a
            else:
                e0 = p
            e1 = b if (a == b and a != c and b != d) else p
            e2 = c if (d == c and d != b and c != a) else p
            e3 = d if (b == d and b != a and d != c) else p
            top += (e0, e1)
            bottom += (e2, e3)
        out += ["".join(top), "".join(bottom)]
    return out


def transform(pixels: Sequence[str], angle: float = 0.0, scale: "float | tuple[float, float]" = 1.0,
              aspect: float = 1.0, smooth: bool = False, flip: bool = False,
              pivot: tuple[float, float] | None = None) -> tuple[list[str], tuple[float, float]]:
    """A sprite turned ``angle`` degrees clockwise and scaled (one number, or across and down).

    :param aspect: how tall a pixel is for its width (the canvas's :attr:`aspect`)
    :param smooth: blow the sprite up ×8 with :func:`scale2x` first and sample that (RotSprite's
        trick), for cleaner edges when turned; no new colours are made
    :param flip: mirror it first
    :param pivot: the point to turn about, in the sprite's pixels (its middle by default)
    :returns: the new rows (``.`` for transparent) and where the pivot is in them
    """
    sx, sy = (scale, scale) if isinstance(scale, (int, float)) else scale
    if sx <= 0 or sy <= 0 or aspect <= 0:
        raise HearthValueError("scale and aspect must be more than 0", value=(scale, aspect))
    rows = _rows(pixels)
    if flip:
        rows = tuple(r[::-1] for r in rows)
    h = len(rows)
    w = len(rows[0]) if rows else 0
    if pivot is None:
        px, py = w / 2, h / 2
    else:
        px, py = (w - float(pivot[0]) if flip else float(pivot[0])), float(pivot[1])
    key = (rows, round(angle % 360, 2), round(sx, 4), round(sy, 4), round(aspect, 4), smooth, px, py)
    got = _cache.get(key)
    if got is not None:
        return list(got[0]), got[1]
    if not w or not h:
        return [], (0.0, 0.0)
    src, k = rows, 1
    if smooth:
        for _ in range(3):
            src = tuple(scale2x(src))
        k = 8
    a = math.radians(angle % 360)
    ca, sa = math.cos(a), math.sin(a)
    # a sprite pixel (x, y) from the pivot sits on screen at (x·sx, y·sy·aspect); turned, then
    # back into canvas pixels by dividing the height by the aspect
    corners = []
    for cx, cy in ((-px, -py), (w - px, -py), (w - px, h - py), (-px, h - py)):
        X, Y = cx * sx, cy * sy * aspect
        corners.append((X * ca - Y * sa, (X * sa + Y * ca) / aspect))
    x0 = math.floor(min(c[0] for c in corners))
    x1 = math.ceil(max(c[0] for c in corners))
    y0 = math.floor(min(c[1] for c in corners))
    y1 = math.ceil(max(c[1] for c in corners))
    sw, sh = len(src[0]), len(src)
    fx, fy = 0.5 - px % 1, 0.5 - py % 1                       # output pixels line up with the sprite's
    out = []
    for oy in range(y0, y1 + 1):
        line = []
        Y = (oy + fy) * aspect
        for ox in range(x0, x1 + 1):
            X = ox + fx
            u = (X * ca + Y * sa) / sx                    # turned back, in sprite pixels from the pivot
            v = (-X * sa + Y * ca) / (sy * aspect)
            tx, ty = math.floor((u + px) * k + 1e-9), math.floor((v + py) * k + 1e-9)
            line.append(src[ty][tx] if 0 <= tx < sw and 0 <= ty < sh else ".")
        out.append("".join(line))
    while out and set(out[0]) <= TRANSPARENT:                 # trim empty edges
        out.pop(0)
        y0 += 1
    while out and set(out[-1]) <= TRANSPARENT:
        out.pop()
    if out:
        left = min(len(r) - len(r.lstrip(". ")) for r in out)
        right = max(len(r.rstrip(". ")) for r in out)
        out = [r[left:right] for r in out]
        x0 += left
    where = (-x0 - fx + 0.5, -y0 - fy + 0.5)
    if len(_cache) > 4000:
        _cache.clear()
    _cache[key] = (tuple(out), where)
    return out, where


class PaletteCycle:
    """Colour cycling, the old way to make water run and fire flicker without redrawing: runs
    of palette letters whose colours step round, each at its own rate.

    :param runs: ``(letters, steps a second)``; a negative rate runs backwards
    """

    def __init__(self, *runs: tuple[str, float]):
        self.runs: list[tuple[str, float]] = []
        for run in runs:
            if isinstance(run, str) or len(run) != 2:
                raise HearthValueError("each run is (letters, steps a second)", value=run)
            letters, rate = run
            if len(letters) < 2 or len(set(letters)) != len(letters):
                raise HearthValueError("a run needs two or more different letters", value=letters)
            self.runs.append((letters, float(rate)))

    def steps(self, t: float) -> list[int]:
        """How far round each run is at time ``t``."""
        from .motion import reduce_motion
        if reduce_motion():
            t = 0.0
        return [math.floor(t * rate) % len(letters) for letters, rate in self.runs]

    def palette(self, palette: Mapping[str, str], t: float) -> dict[str, str]:
        """``palette`` with its runs stepped round for time ``t``."""
        out = dict(palette)
        for (letters, _), k in zip(self.runs, self.steps(t)):
            if k:
                missing = [ch for ch in letters if ch not in palette]
                if missing:
                    raise HearthValueError(f"letter {missing[0]!r} has no colour in the palette", value=missing[0])
                for i, ch in enumerate(letters):
                    out[ch] = palette[letters[(i - k) % len(letters)]]
        return out



def cycle_colours(colours: Sequence[str], t: float, rate: float) -> dict[str, str]:
    """Colour cycling for a canvas rather than a sprite: which colour each of ``colours``
    becomes at time ``t``, stepping round ``rate`` times a second (for
    :meth:`~hearthglyph.term.pixels.PixelCanvas.recolor`)."""
    from .motion import reduce_motion
    cols = list(colours)
    if len(cols) < 2:
        return {}
    k = 0 if reduce_motion() else math.floor(t * rate) % len(cols)
    return {c: cols[(i - k) % len(cols)] for i, c in enumerate(cols)} if k else {}


__all__ = ["transform", "scale2x", "PaletteCycle", "cycle_colours"]
