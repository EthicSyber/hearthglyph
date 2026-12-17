"""A spatial hash: which things are near a point or inside an area, without checking them all.

Space is cut into square buckets ``cell`` units wide. Each thing (any hashable key) is kept in
the buckets its box covers, so a question about a small area only looks at a few buckets. With
hundreds of units on a map, "who is within 6 of this tower?" checks a handful, not every unit::

    grid = SpatialHash(cell=8)
    grid.insert("tower", 10, 4, 1, 1)          # key, x, y, width, height
    grid.insert("orc", 14.5, 6)                # width and height 0: a point
    grid.near(10, 4, 6)                        # ['tower', 'orc']
    grid.query(0, 0, 12, 12)                   # whatever overlaps that rectangle

Boxes cover ``x`` up to (not including) ``x + w``, like cells on a screen; a point with no size
sits at its ``x, y``. Results come in a fixed order (buckets in order, then insertion order), so
games that use them stay the same from run to run.
"""
from __future__ import annotations

import math
from typing import Hashable, Iterator

from ..errors import HearthValueError

Box = tuple[float, float, float, float]


def _span(a0: float, a1: float, b0: float, b1: float) -> bool:
    """Do [a0, a1) and [b0, b1) overlap? An empty span is a point that must sit inside the other."""
    if a1 <= a0 and b1 <= b0:
        return a0 == b0
    if a1 <= a0:
        return b0 <= a0 < b1
    if b1 <= b0:
        return a0 <= b0 < a1
    return a0 < b1 and b0 < a1


def overlaps(a: Box, b: Box) -> bool:
    """Do two ``(x, y, w, h)`` boxes overlap? (Sizes of 0 are points.)"""
    return _span(a[0], a[0] + a[2], b[0], b[0] + b[2]) and _span(a[1], a[1] + a[3], b[1], b[1] + b[3])


def box_distance(box: Box, x: float, y: float) -> float:
    """How far the point ``x, y`` is from the nearest part of a box (0 inside it)."""
    bx, by, bw, bh = box
    dx = max(bx - x, 0.0, x - (bx + bw))
    dy = max(by - y, 0.0, y - (by + bh))
    return math.hypot(dx, dy)


def _number(v, name: str) -> float:
    if type(v) is float and v - v == 0.0:              # the usual case, quickly (inf and nan fail)
        return v
    if type(v) is int:
        return float(v)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (math.inf, -math.inf):
        raise HearthValueError(f"{name} must be a number, got {v!r}", value=v)
    return float(v)


class SpatialHash:
    """Things kept in square buckets by where their boxes are.

    :param cell: bucket size in world units. About the size of the things kept, or of the
        distances usually asked about, works best.
    """

    def __init__(self, cell: float = 8.0):
        cell = _number(cell, "cell")
        if cell <= 0:
            raise HearthValueError(f"cell must be more than 0, got {cell!r}", value=cell)
        self.cell = cell
        self._buckets: dict[tuple[int, int], dict[Hashable, None]] = {}
        self._where: dict[Hashable, tuple[Box, tuple[int, int, int, int]]] = {}

    # -------------------------------------------------------------------- keeping
    def _range(self, x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
        c = self.cell
        x0, y0 = math.floor(x / c), math.floor(y / c)
        x1 = math.floor((x + w) / c) if w <= 0 else math.ceil((x + w) / c) - 1
        y1 = math.floor((y + h) / c) if h <= 0 else math.ceil((y + h) / c) - 1
        return x0, y0, max(x0, x1), max(y0, y1)

    def insert(self, key: Hashable, x: float, y: float, w: float = 0.0, h: float = 0.0) -> None:
        """Put ``key`` at the box ``x, y, w, h``, or move it there if it's already in."""
        box = (_number(x, "x"), _number(y, "y"), _number(w, "w"), _number(h, "h"))
        if box[2] < 0 or box[3] < 0:
            raise HearthValueError(f"a box can't have a negative size, got {w!r} × {h!r}")
        rng = self._range(*box)
        old = self._where.get(key)
        if old is not None and old[1] == rng:
            self._where[key] = (box, rng)          # same buckets: just the box changes
            return
        if old is not None:
            self._unbucket(key, old[1])
        self._where[key] = (box, rng)
        x0, y0, x1, y1 = rng
        for cy in range(y0, y1 + 1):
            for cx in range(x0, x1 + 1):
                self._buckets.setdefault((cx, cy), {})[key] = None

    update = insert

    def _unbucket(self, key: Hashable, rng: tuple[int, int, int, int]) -> None:
        x0, y0, x1, y1 = rng
        for cy in range(y0, y1 + 1):
            for cx in range(x0, x1 + 1):
                b = self._buckets.get((cx, cy))
                if b is not None:
                    b.pop(key, None)
                    if not b:
                        del self._buckets[(cx, cy)]

    def remove(self, key: Hashable) -> bool:
        """Take ``key`` out; False if it wasn't in."""
        old = self._where.pop(key, None)
        if old is None:
            return False
        self._unbucket(key, old[1])
        return True

    def clear(self) -> None:
        self._buckets.clear()
        self._where.clear()

    def box(self, key: Hashable) -> Box | None:
        """The box ``key`` was put at, or None."""
        found = self._where.get(key)
        return found[0] if found else None

    def __contains__(self, key: Hashable) -> bool:
        return key in self._where

    def __len__(self) -> int:
        return len(self._where)

    def __iter__(self) -> Iterator[Hashable]:
        return iter(self._where)

    @property
    def buckets(self) -> int:
        """How many buckets hold something (for the developer overlay and tests)."""
        return len(self._buckets)

    # ------------------------------------------------------------------ questions
    def _candidates(self, x: float, y: float, w: float, h: float) -> Iterator[Hashable]:
        seen: dict[Hashable, None] = {}
        x0, y0, x1, y1 = self._range(x, y, w, h)
        if (x1 - x0 + 1) * (y1 - y0 + 1) > 4 * max(1, len(self._buckets)):
            cells = sorted((k for k in self._buckets if x0 <= k[0] <= x1 and y0 <= k[1] <= y1),
                           key=lambda k: (k[1], k[0]))          # row by row, as the loop below
        else:
            cells = ((cx, cy) for cy in range(y0, y1 + 1) for cx in range(x0, x1 + 1))
        for cell in cells:
            b = self._buckets.get(cell)
            if b:
                for key in b:
                    if key not in seen:
                        seen[key] = None
                        yield key

    def query(self, x: float, y: float, w: float = 0.0, h: float = 0.0) -> list[Hashable]:
        """Everything whose box overlaps the box ``x, y, w, h`` (a point when ``w`` and ``h`` are 0)."""
        area = (_number(x, "x"), _number(y, "y"), _number(w, "w"), _number(h, "h"))
        return [k for k in self._candidates(*area) if overlaps(self._where[k][0], area)]

    def near(self, x: float, y: float, radius: float) -> list[Hashable]:
        """Everything whose box comes within ``radius`` of the point ``x, y``, nearest first."""
        x, y, r = _number(x, "x"), _number(y, "y"), _number(radius, "radius")
        if r < 0:
            raise HearthValueError(f"radius can't be negative, got {radius!r}", value=radius)
        found = []
        for i, k in enumerate(self._candidates(x - r, y - r, 2 * r, 2 * r)):
            d = box_distance(self._where[k][0], x, y)
            if d <= r:
                found.append((d, i, k))
        found.sort(key=lambda t: (t[0], t[1]))
        return [k for _, _, k in found]

    def nearest(self, x: float, y: float, radius: float = math.inf,
                where=None) -> Hashable | None:
        """The nearest thing to ``x, y`` within ``radius`` (for which ``where(key)`` is true), or None.

        Looks in widening rings of buckets, so it stays quick when the nearest is close."""
        x, y = _number(x, "x"), _number(y, "y")
        if not self._where:
            return None
        reach = self.cell
        while True:
            r = min(reach, radius)
            for k in self.near(x, y, r):
                if where is None or where(k):
                    return k
            if r >= radius or r > self._extent(x, y):
                return None
            reach *= 2

    def _extent(self, x: float, y: float) -> float:
        """A distance from ``x, y`` past which there is nothing at all."""
        far = 0.0
        for bx, by in self._buckets:
            c = self.cell
            far = max(far, abs(bx * c - x) + c, abs(by * c - y) + c)
        return far * 1.5

    def pairs(self) -> list[tuple[Hashable, Hashable]]:
        """Every two things whose boxes overlap, each pair once (the first step of collision checks)."""
        order = {k: i for i, k in enumerate(self._where)}
        out: dict[tuple[Hashable, Hashable], None] = {}
        for cell in sorted(self._buckets):
            keys = list(self._buckets[cell])
            for i, a in enumerate(keys):
                for b in keys[i + 1:]:
                    pair = (a, b) if order[a] < order[b] else (b, a)
                    if pair not in out and overlaps(self._where[a][0], self._where[b][0]):
                        out[pair] = None
        return sorted(out, key=lambda p: (order[p[0]], order[p[1]]))

    def __repr__(self) -> str:
        return f"SpatialHash(cell={self.cell:g}, {len(self)} things in {self.buckets} buckets)"
