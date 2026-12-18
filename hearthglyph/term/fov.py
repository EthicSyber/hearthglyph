"""Field of view on a grid: what can be seen from a cell, and what's been seen before.

:func:`fov` is symmetric shadowcasting (Albert Ford's): if a cell can see another, that one can
see it back, so a monster you see can see you, and walls are seen whole without gaps through
corners. It takes ``opaque(x, y)``, so any grid works (a tile map, an engine ``Tiles``, a set of
walls), limits sight to a radius (a circle, square or diamond) and can look along a cone, like a
guard's torch::

    seen = fov(px, py, 8, lambda x, y: grid[y][x] == "#", width, height)
    torch = fov(gx, gy, 10, is_wall, width, height, cone=(facing_degrees, 70))

:class:`Vision` keeps what's in view now and what has been seen before (and what it looked
like then), for fog of war: cells in view are drawn as they are, remembered ones faded, the rest
left dark. It saves to plain data, and can shade a pixel canvas or colour a text grid::

    vision = Vision(width, height)
    vision.look(px, py, 8, is_wall)                   # call after each move
    style = vision.tint("#c8b090", x, y)              # faded if remembered, None if never seen

:func:`line_of_sight` answers one pair quickly, symmetrically.
"""
from __future__ import annotations

import math
from fractions import Fraction
from typing import Any, Callable, Iterable, Iterator

from ..errors import CorruptSaveError, HearthValueError

Opaque = Callable[[int, int], bool]

#: Shapes the radius can have: ``circle`` (Euclidean), ``square`` (8-way moves) or ``diamond`` (4-way).
SHAPES = ("circle", "square", "diamond")

#: :meth:`Vision.state` values.
UNKNOWN, REMEMBERED, VISIBLE = 0, 1, 2

_QUADRANTS = ((0, -1), (0, 1), (1, 0), (-1, 0))        # north, south, east, west


def _within(dx: int, dy: int, radius: float, shape: str) -> bool:
    if shape == "square":
        return max(abs(dx), abs(dy)) <= radius
    if shape == "diamond":
        return abs(dx) + abs(dy) <= radius
    return dx * dx + dy * dy <= radius * (radius + 1)          # a little round, not spiky at the axes


def _round_up(n: Fraction) -> int:
    return math.floor(n + Fraction(1, 2))


def _round_down(n: Fraction) -> int:
    return math.ceil(n - Fraction(1, 2))


def fov(x: int, y: int, radius: float, opaque: Opaque, width: int | None = None, height: int | None = None,
        shape: str = "circle", cone: tuple[float, float] | None = None) -> set[tuple[int, int]]:
    """Every cell seen from ``(x, y)``, itself included, out to ``radius``.

    :param opaque: ``opaque(x, y)`` is True for cells that block sight (they're seen themselves)
    :param width: with ``height``, the grid's size (cells outside it block sight and aren't seen)
    :param shape: ``"circle"``, ``"square"`` or ``"diamond"``
    :param cone: ``(direction, width)`` in degrees (0 east, 90 south, as on screen): only cells
        within that angle are seen, plus the viewer's own
    """
    if shape not in SHAPES:
        raise HearthValueError(f"no shape {shape!r}", hint=", ".join(SHAPES))
    if radius < 0:
        raise HearthValueError("radius can't be negative", value=radius)
    bounded = width is not None and height is not None

    def inside(cx: int, cy: int) -> bool:
        return not bounded or (0 <= cx < width and 0 <= cy < height)    # type: ignore[operator]

    def blocks(cx: int, cy: int) -> bool:
        return not inside(cx, cy) or bool(opaque(cx, cy))

    seen: set[tuple[int, int]] = set()
    if inside(x, y):
        seen.add((x, y))
    if cone is not None:
        direction, spread = float(cone[0]), float(cone[1]) / 2

        def in_cone(dx: int, dy: int) -> bool:
            off = abs((math.degrees(math.atan2(dy, dx)) - direction + 180) % 360 - 180)
            return off <= spread + 1e-9
    far = math.floor(radius)
    for qx, qy in _QUADRANTS:
        def place(depth: int, col: int) -> tuple[int, int]:
            if qx == 0:                                   # north or south: rows go up or down
                return x + col, y + qy * depth
            return x + qx * depth, y + col               # east or west

        def reveal(depth: int, col: int) -> None:
            cx, cy = place(depth, col)
            dx, dy = cx - x, cy - y
            if inside(cx, cy) and _within(dx, dy, radius, shape) and (cone is None or in_cone(dx, dy)):
                seen.add((cx, cy))

        rows = [(1, Fraction(-1), Fraction(1))]
        while rows:
            depth, start, end = rows.pop()
            if depth > far:
                continue
            prev_wall: bool | None = None
            for col in range(_round_up(depth * start), _round_down(depth * end) + 1):
                wall = blocks(*place(depth, col))
                if wall or (depth * start <= col <= depth * end):     # walls always; floors when symmetric
                    reveal(depth, col)
                if prev_wall and not wall:
                    start = Fraction(2 * col - 1, 2 * depth)
                if prev_wall is False and wall:
                    rows.append((depth + 1, start, Fraction(2 * col - 1, 2 * depth)))
                prev_wall = wall
            if prev_wall is False:
                rows.append((depth + 1, start, end))
    return seen


def line_of_sight(a: tuple[int, int], b: tuple[int, int], opaque: Opaque) -> bool:
    """True when nothing opaque lies strictly between ``a`` and ``b`` along a straight line, going
    either way (so it's the same answer from both ends). A cell can always see itself."""
    if tuple(a) == tuple(b):
        return True
    return _clear(a, b, opaque) or _clear(b, a, opaque)


def _clear(a: tuple[int, int], b: tuple[int, int], opaque: Opaque) -> bool:
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    while True:
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        if (x0, y0) == (x1, y1):
            return True
        if opaque(x0, y0):
            return False


# ------------------------------------------------------------------------------ memory
class Vision:
    """What's in view now (:attr:`visible`) and what's been seen (:meth:`seen`), on a
    ``width`` × ``height`` grid, with what each remembered cell looked like when last seen.

    :param fade: how faded remembered cells are drawn by :meth:`tint` and :meth:`shade` (0 to 1)
    """

    def __init__(self, width: int, height: int, fade: float = 0.55):
        if width < 0 or height < 0:
            raise HearthValueError(f"a grid can't be {width}×{height}")
        self.width, self.height = width, height
        self.visible: set[tuple[int, int]] = set()
        self._seen = bytearray(width * height)
        self._memory: dict[tuple[int, int], Any] = {}
        self.fade = fade

    # ---------------------------------------------------------------- looking
    def look(self, x: int, y: int, radius: float, opaque: Opaque, add: bool = False, shape: str = "circle",
             cone: tuple[float, float] | None = None) -> set[tuple[int, int]]:
        """See from ``(x, y)`` (see :func:`fov`): what's in view now becomes that, or, with
        ``add``, that as well (for several viewers, or a lantern on top of a torch). Everything
        in view is marked seen. Returns what's in view."""
        got = fov(x, y, radius, opaque, self.width, self.height, shape, cone)
        if add:
            self.visible |= got
        else:
            self.visible = got
        self.reveal(got)
        return self.visible

    def reveal(self, cells: Iterable[tuple[int, int]]) -> None:
        """Mark cells seen without seeing them now (a map, a scroll of magic mapping)."""
        W, H, seen = self.width, self.height, self._seen
        for cx, cy in cells:
            if 0 <= cx < W and 0 <= cy < H:
                seen[cy * W + cx] = 1

    def reveal_all(self) -> None:
        """Every cell seen."""
        self._seen[:] = b"\x01" * len(self._seen)

    def forget(self, cells: Iterable[tuple[int, int]] | None = None) -> None:
        """Forget cells (all of them by default), and what they looked like."""
        if cells is None:
            self._seen[:] = bytes(len(self._seen))
            self._memory.clear()
            self.visible = set()
            return
        for cx, cy in cells:
            if 0 <= cx < self.width and 0 <= cy < self.height:
                self._seen[cy * self.width + cx] = 0
                self._memory.pop((cx, cy), None)
                self.visible.discard((cx, cy))

    # ---------------------------------------------------------------- asking
    def is_visible(self, x: int, y: int) -> bool:
        return (x, y) in self.visible

    def is_seen(self, x: int, y: int) -> bool:
        """Seen now or before."""
        return 0 <= x < self.width and 0 <= y < self.height and bool(self._seen[y * self.width + x])

    def state(self, x: int, y: int) -> int:
        """:data:`VISIBLE`, :data:`REMEMBERED` or :data:`UNKNOWN`."""
        if (x, y) in self.visible:
            return VISIBLE
        return REMEMBERED if self.is_seen(x, y) else UNKNOWN

    def seen(self) -> Iterator[tuple[int, int]]:
        """Every cell seen, now or before, row by row."""
        W = self.width
        for i, v in enumerate(self._seen):
            if v:
                yield i % W, i // W

    def count(self) -> int:
        """How many cells have been seen (for an explored-so-far percentage)."""
        return sum(self._seen)

    # ---------------------------------------------------------------- memory
    def remember(self, x: int, y: int, what: Any) -> None:
        """Keep what a cell looked like (a tile, a glyph, a monster last seen there)."""
        self._memory[(x, y)] = what

    def recall(self, x: int, y: int, default: Any = None) -> Any:
        """What :meth:`remember` kept for a cell."""
        return self._memory.get((x, y), default)

    def remember_visible(self, what: Callable[[int, int], Any]) -> None:
        """Remember ``what(x, y)`` for every cell in view (call after :meth:`look`)."""
        for cx, cy in self.visible:
            self._memory[(cx, cy)] = what(cx, cy)

    # ---------------------------------------------------------------- drawing
    def tint(self, color: str, x: int, y: int) -> str | None:
        """``color`` as a cell should be drawn: as it is in view, faded (darker and greyer) when
        only remembered, None when never seen."""
        st = self.state(x, y)
        if st == VISIBLE:
            return color
        if st == UNKNOWN:
            return None
        return _faded(color, self.fade)

    def shade(self, canvas: Any, cell: int = 1, ox: int = 0, oy: int = 0, fog: str | None = None) -> None:
        """Shade a :class:`~hearthglyph.term.pixels.PixelCanvas` drawn ``cell`` pixels to a grid
        cell, grid cell ``(x, y)`` starting at pixel ``(x * cell + ox, y * cell + oy)``: remembered
        cells faded, unseen ones ``fog`` (transparent by default), cells in view left alone."""
        W, H, px = canvas.width, canvas.height, canvas.px
        cache: dict[str, str] = {}
        for py in range(H):
            gy = (py - oy) // cell
            row = py * W
            for pxx in range(W):
                gx = (pxx - ox) // cell
                st = self.state(gx, gy)
                if st == VISIBLE:
                    continue
                if st == UNKNOWN:
                    px[row + pxx] = fog
                    continue
                c = px[row + pxx]
                if c is not None:
                    f = cache.get(c)
                    if f is None:
                        f = cache[c] = _faded(c, self.fade)
                    px[row + pxx] = f

    # ---------------------------------------------------------------- saving
    def to_data(self) -> dict:
        """What's been seen (packed), and what was remembered when it's plain data."""
        from .store import pack_bytes
        out: dict = {"width": self.width, "height": self.height, "seen": pack_bytes(bytes(self._seen))}
        mem = [[cx, cy, v] for (cx, cy), v in sorted(self._memory.items())
               if isinstance(v, (str, int, float, bool)) or v is None]
        if mem:
            out["memory"] = mem
        return out

    @classmethod
    def from_data(cls, data: dict, fade: float = 0.55) -> "Vision":
        """:raises CorruptSaveError: it isn't what :meth:`to_data` gave"""
        from .store import unpack_bytes
        try:
            v = cls(int(data["width"]), int(data["height"]), fade)
            seen = unpack_bytes(data["seen"])
            if len(seen) != len(v._seen):
                raise ValueError("the seen cells don't fit the size")
            v._seen[:] = seen
            for cx, cy, what in data.get("memory", []):
                v._memory[(int(cx), int(cy))] = what
            return v
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a vision: {e}", cause=e) from e


_fade_cache: dict[tuple[str, float], str] = {}


def _faded(color: str, fade: float) -> str:
    key = (color, fade)
    got = _fade_cache.get(key)
    if got is None:
        from .chroma import darken, desaturate
        if len(_fade_cache) > 4096:
            _fade_cache.clear()
        got = _fade_cache[key] = darken(desaturate(color, fade), fade * 0.35)
    return got


__all__ = ["fov", "line_of_sight", "Vision", "SHAPES", "UNKNOWN", "REMEMBERED", "VISIBLE"]
