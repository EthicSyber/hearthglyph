"""Rectangles and simple constraint layout."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Union

from ..errors import HearthTypeError, LayoutError

Spec = Union[int, float, None, str]


@dataclass(frozen=True, slots=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        """x just past the right edge."""
        return self.x + self.w

    @property
    def bottom(self) -> int:
        """y just past the bottom edge."""
        return self.y + self.h

    @property
    def empty(self) -> bool:
        """True when the rect has no area."""
        return self.w <= 0 or self.h <= 0

    def contains(self, x: int, y: int) -> bool:
        """True if the point is inside."""
        return self.x <= x < self.right and self.y <= y < self.bottom

    def inset(self, dx: int = 1, dy: int | None = None) -> "Rect":
        """Shrink by ``dx`` (and ``dy``) on every side."""
        dy = dx if dy is None else dy
        return Rect(self.x + dx, self.y + dy, max(0, self.w - 2 * dx), max(0, self.h - 2 * dy))

    def intersect(self, o: "Rect") -> "Rect":
        """The overlapping part of two rects (possibly empty)."""
        x, y = max(self.x, o.x), max(self.y, o.y)
        r, b = min(self.right, o.right), min(self.bottom, o.bottom)
        return Rect(x, y, max(0, r - x), max(0, b - y))

    def move(self, dx: int, dy: int) -> "Rect":
        """The same rect shifted by ``dx, dy``."""
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def centered(self, w: int, h: int) -> "Rect":
        """A ``w`` × ``h`` rect centred inside this one."""
        w, h = min(w, self.w), min(h, self.h)
        return Rect(self.x + (self.w - w) // 2, self.y + (self.h - h) // 2, w, h)

    def split_rows(self, *specs: Spec, gap: int = 0) -> list["Rect"]:
        """Split top-to-bottom. Sizes: int cells, float fraction, None/'*' flex, '2*' weighted."""
        sizes = _solve(self.h, specs, gap)
        out, y = [], self.y
        for s in sizes:
            out.append(Rect(self.x, y, self.w, s))
            y += s + gap
        return out

    def split_cols(self, *specs: Spec, gap: int = 0) -> list["Rect"]:
        """Split left-to-right. Same size rules as :meth:`split_rows`."""
        sizes = _solve(self.w, specs, gap)
        out, x = [], self.x
        for s in sizes:
            out.append(Rect(x, self.y, s, self.h))
            x += s + gap
        return out


def _solve(total: int, specs: tuple[Spec, ...], gap: int) -> list[int]:
    """Resolve sizes: int = fixed cells, float in (0,1] = fraction of the space,
    ``None``/``"*"`` = share what is left equally, ``"2*"`` = weighted share."""
    avail = max(0, total - gap * max(0, len(specs) - 1))
    sizes: list[int | None] = []
    weights: list[float] = []
    used = 0
    for s in specs:
        if isinstance(s, bool):
            raise HearthTypeError("bool is not a size", value=s)
        if isinstance(s, int) and s < 0:
            raise LayoutError(f"negative size {s}", value=s)
        if isinstance(s, float) and not 0 <= s <= 1:
            raise LayoutError(f"fraction {s} must be between 0 and 1", value=s)
        if isinstance(s, str) and s != "*" and not (s.endswith("*") and _is_number(s[:-1])):
            raise LayoutError(f"bad size spec {s!r}", hint="use an int, a float 0-1, None, '*' or e.g. '2*'", value=s)
        if s is not None and not isinstance(s, (int, float, str)):
            raise HearthTypeError(f"bad size spec type {type(s).__name__}", value=s)
        if isinstance(s, int):
            sizes.append(s)
            weights.append(0)
            used += s
        elif isinstance(s, float):
            v = int(avail * s)
            sizes.append(v)
            weights.append(0)
            used += v
        else:
            w = 1.0
            if isinstance(s, str) and s.endswith("*") and s[:-1]:
                w = float(s[:-1])
            sizes.append(None)
            weights.append(w)
    rest = max(0, avail - used)
    total_w = sum(weights) or 1
    flex = [i for i, v in enumerate(sizes) if v is None]
    given = 0
    for n, i in enumerate(flex):
        v = rest - given if n == len(flex) - 1 else int(rest * weights[i] / total_w)
        sizes[i] = v
        given += v
    # clamp so fixed sizes never overflow the space
    out, acc = [], 0
    for v in sizes:
        v = max(0, min(v or 0, avail - acc))
        out.append(v)
        acc += v
    return out


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True
