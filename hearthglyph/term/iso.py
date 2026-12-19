"""Isometric tile maps on the pixel canvas: diamond tiles drawn back to front, with heights,
walls and roofs, things standing on them, four ways to turn the map, and picking the tile
under a pixel or a terminal cell (for the mouse)::

    from hearthglyph.term.iso import IsoMap, IsoTile, IsoPawn

    LEGEND = {".": IsoTile("#5f9b4a", "#6b4a2a"), "~": IsoTile(rippling(WATER)),
              "#": IsoTile("#9a9a9a", height=2, walkable=False)}
    m = IsoMap(["~~~~", "~..~", "~.#~", "~~~~"], LEGEND)
    hero = IsoPawn(1.5, 1.5, "#4a8ae0")

    def draw(self, s):
        c = PixelCanvas.for_cells(s.width, s.height, pixel_mode())
        m.draw(c, things=[hero], t=self.t)
        c.draw(s)

    def handle(self, ev):            # a click: which tile?
        tile = m.pick_cell(canvas, ev.x, ev.y)

Map coordinates: ``x`` runs to the right along a row and ``y`` down the rows, tile ``(x, y)``
covering ``x .. x + 1`` and ``y .. y + 1``. Heights count in levels; the view says how many
pixels a level is. The map's :attr:`IsoMap.view` holds the camera, the tile size and the turn.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthValueError
from functools import lru_cache

from . import chroma
from .pixels import MODES, PixelCanvas

#: Ready colours for tops. The shades of each are close: a tile is only a few pixels deep, so
#: shades far apart look like streaks rather than texture.
GRASS = ("#5f9b4a", "#5d984a", "#619d4c")
SAND = ("#d8c48a", "#d5c187", "#dac78d")
STONE = ("#8e8e94", "#8b8b91", "#919197")
DIRT = "#6b4a2a"
WATER = ("#2e66a6", "#316cac", "#3472b2", "#316cac")
LAVA = ("#d03a0c", "#dc4a10", "#e85c16", "#dc4a10")


@lru_cache(maxsize=4096)
def lighten(c: str, amount: float) -> str:
    return chroma.lighten(c, amount)


@lru_cache(maxsize=4096)
def darken(c: str, amount: float) -> str:
    return chroma.darken(c, amount)


@lru_cache(maxsize=4096)
def mix(a: str, b: str, k: float) -> str:
    return chroma.mix(a, b, k)


def _hash(x: int, y: int, seed: int = 0) -> int:
    h = (x * 374761393 + y * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return h ^ (h >> 16)


def rippling(colors: Sequence[str], speed: float = 1.2, scale: float = 0.8) -> Callable[[int, int, float], str]:
    """A top whose colour runs through ``colors`` in waves across the map (water, lava)."""
    cols = list(colors)
    if not cols:
        raise HearthValueError("rippling needs at least one colour")

    def top(x: int, y: int, t: float) -> str:
        from .motion import reduce_motion
        if reduce_motion():
            t = 0.0
        k = (math.sin(x * scale + t * speed) + math.sin(y * scale * 1.3 - t * speed * 0.7)) / 4 + 0.5
        return cols[min(len(cols) - 1, int(k * len(cols)))]
    return top


@dataclass
class IsoTile:
    """One kind of tile.

    :param top: the colour of its top: one colour, a list (each tile picks one, the same every
        frame) or a function ``(x, y, t) → colour`` for animated tops (:func:`rippling`)
    :param side: the colour of its sides (the left side is drawn a little lighter than the
        right, as if lit from the left); a darker top colour when not given
    :param height: its height in levels (added to the map's own heights)
    :param walkable: whether things may stand on it (for :meth:`IsoMap.walkable`)
    :param roof: a pyramid roof in this colour on top (towers, tents)
    :param name: what to call it
    """
    top: Any = "#5f9b4a"
    side: str | None = None
    height: int = 0
    walkable: bool = True
    roof: str | None = None
    name: str = ""

    def colour(self, x: int, y: int, t: float = 0.0) -> str:
        """The top's colour at tile ``(x, y)`` and time ``t``."""
        top = self.top
        if isinstance(top, str):
            return top
        if callable(top):
            return top(x, y, t)
        return top[_hash(x, y) % len(top)]

    def sides(self, x: int, y: int) -> tuple[str, str]:
        """The left and right side colours."""
        base = self.side or darken(self.colour(x, y), 0.18)
        return lighten(base, 0.04), darken(base, 0.1)


@dataclass
class IsoView:
    """How a map is seen: the camera, the zoom, the turn.

    :param tile: a tile's width in cells (its height follows, so it looks twice as wide as deep)
    :param level: how tall a level is, as a share of a tile's height on screen
    :param turn: 0–3, quarter turns of the map clockwise
    :param x, y: the map point at the middle of the canvas (the map's middle when not set)
    :param grid: a colour to outline every top in (or None)
    :param base: how far the map's edges go down, in levels (a slab under the map)
    """
    tile: float = 8
    level: float = 0.75
    turn: int = 0
    x: float | None = None
    y: float | None = None
    grid: str | None = None
    base: float = 1.0


@dataclass
class _Proj:
    tw: float
    th: float
    lv: float
    aspect: float
    cx: float
    cy: float
    crx: float
    cry: float


class IsoMap:
    """A map of :class:`IsoTile` drawn isometrically on a :class:`~hearthglyph.term.pixels.PixelCanvas`.

    :param rows: one string per row, one letter per tile; a space is no tile (a hole)
    :param legend: letter → :class:`IsoTile`
    :param heights: extra height per tile, as rows of digits (``0``–``9``, then ``a``–``z`` for
        10–35) or rows of numbers; missing ones are 0
    :param view: an :class:`IsoView` (a new one when not given)
    """

    def __init__(self, rows: Sequence[str], legend: Mapping[str, IsoTile],
                 heights: "Sequence[str] | Sequence[Sequence[int]] | None" = None, view: IsoView | None = None):
        if not rows:
            raise HearthValueError("an iso map needs at least one row")
        self.legend = dict(legend)
        self.width = max(len(r) for r in rows)
        self.height = len(rows)
        self.rows = [r.ljust(self.width) for r in rows]
        for y, row in enumerate(self.rows):
            for x, ch in enumerate(row):
                if ch != " " and ch not in self.legend:
                    raise HearthValueError(f"tile {ch!r} at {x}, {y} isn't in the legend",
                                           hint="add it to the legend, or use a space for no tile", value=ch)
        self.extra = [[0] * self.width for _ in range(self.height)]
        if heights is not None:
            for y, row in enumerate(list(heights)[:self.height]):
                for x, v in enumerate(list(row)[:self.width]):
                    if isinstance(v, str):
                        if v in " .":
                            continue
                        if not v.isalnum():
                            raise HearthValueError(f"height {v!r} at {x}, {y} isn't 0–9 or a–z", value=v)
                        v = int(v, 36)
                    self.extra[y][x] = int(v)
        self.view = view or IsoView()

    # ------------------------------------------------------------------ the map
    def tile(self, x: int, y: int) -> IsoTile | None:
        """The tile at ``(x, y)`` (None outside the map or in a hole)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            ch = self.rows[y][x]
            return None if ch == " " else self.legend[ch]
        return None

    def set(self, x: int, y: int, ch: str) -> None:
        """Change the tile at ``(x, y)`` to the legend's ``ch`` (a space for none)."""
        if ch != " " and ch not in self.legend:
            raise HearthValueError(f"tile {ch!r} isn't in the legend", value=ch)
        if 0 <= x < self.width and 0 <= y < self.height:
            r = self.rows[y]
            self.rows[y] = r[:x] + ch + r[x + 1:]

    def level(self, x: float, y: float) -> int:
        """The height of the ground at map point ``(x, y)`` in levels (0 off the map)."""
        tx, ty = math.floor(x), math.floor(y)
        t = self.tile(tx, ty)
        return 0 if t is None else t.height + self.extra[ty][tx]

    def raise_(self, x: int, y: int, by: int = 1) -> None:
        """Raise (or lower, with a negative ``by``) the ground at ``(x, y)``."""
        if 0 <= x < self.width and 0 <= y < self.height:
            self.extra[y][x] += by

    def walkable(self, x: int, y: int) -> bool:
        """Whether a thing may stand on ``(x, y)``."""
        t = self.tile(x, y)
        return t is not None and t.walkable

    def neighbours(self, x: int, y: int, climb: int = 1) -> list[tuple[int, int]]:
        """The walkable tiles next to ``(x, y)`` (four ways) no more than ``climb`` levels up or down."""
        here = self.level(x, y)
        return [(nx, ny) for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                if self.walkable(nx, ny) and abs(self.level(nx, ny) - here) <= climb]

    def reach(self, x: int, y: int, steps: int, climb: int = 1,
              blocked: Iterable[tuple[int, int]] = ()) -> dict[tuple[int, int], int]:
        """Every tile within ``steps`` moves of ``(x, y)``, with how many moves it takes."""
        blocked = set(blocked)
        got = {(x, y): 0}
        edge = [(x, y)]
        for n in range(1, steps + 1):
            nxt = []
            for tx, ty in edge:
                for p in self.neighbours(tx, ty, climb):
                    if p not in got and p not in blocked:
                        got[p] = n
                        nxt.append(p)
            edge = nxt
        return got

    def path(self, start: tuple[int, int], goal: tuple[int, int], climb: int = 1,
             blocked: Iterable[tuple[int, int]] = ()) -> list[tuple[int, int]] | None:
        """The shortest walk from ``start`` to ``goal`` (both included), or None (breadth first;
        the A* and flow fields of a later release are for big maps)."""
        blocked = set(blocked) - {start}
        if goal in blocked or not self.walkable(*goal):
            return None
        came: dict[tuple[int, int], tuple[int, int] | None] = {start: None}
        edge = [start]
        while edge and goal not in came:
            nxt = []
            for p in edge:
                for q in self.neighbours(*p, climb=climb):
                    if q not in came and q not in blocked:
                        came[q] = p
                        nxt.append(q)
            edge = nxt
        if goal not in came:
            return None
        out, p = [], goal
        while p is not None:
            out.append(p)
            p = came[p]
        return out[::-1]

    # ------------------------------------------------------------------ turning
    @property
    def turned_size(self) -> tuple[int, int]:
        """The map's width and height as seen, after the view's turn."""
        return (self.height, self.width) if self.view.turn % 2 else (self.width, self.height)

    def turn(self, x: float, y: float) -> tuple[float, float]:
        """Map point → the point as seen after the view's turn."""
        W, H, t = self.width, self.height, self.view.turn % 4
        if t == 0:
            return x, y
        if t == 1:
            return H - y, x
        if t == 2:
            return W - x, H - y
        return y, W - x

    def unturn(self, u: float, v: float) -> tuple[float, float]:
        """The other way from :meth:`turn`."""
        W, H, t = self.width, self.height, self.view.turn % 4
        if t == 0:
            return u, v
        if t == 1:
            return v, H - u
        if t == 2:
            return W - u, H - v
        return W - v, u

    def _tile_of_turned(self, a: int, b: int) -> tuple[int, int]:
        x, y = self.unturn(a + 0.5, b + 0.5)
        return math.floor(x), math.floor(y)

    # ------------------------------------------------------------------ projection
    def _proj(self, canvas: PixelCanvas) -> _Proj:
        v = self.view
        cols = MODES[canvas.mode][0]
        tw = max(2.0, v.tile * cols)
        th = tw / (2 * canvas.aspect)
        cx = self.width / 2 if v.x is None else v.x
        cy = self.height / 2 if v.y is None else v.y
        crx, cry = self.turn(cx, cy)
        return _Proj(tw, th, th * v.level, canvas.aspect, canvas.width / 2, canvas.height / 2, crx, cry)

    @staticmethod
    def _at(p: _Proj, u: float, v: float, z: float) -> tuple[float, float]:
        du, dv = u - p.crx, v - p.cry
        return p.cx + (du - dv) * p.tw / 2, p.cy + (du + dv) * p.th / 2 - z * p.lv

    def project(self, canvas: PixelCanvas, x: float, y: float, z: float | None = None) -> tuple[float, float]:
        """The canvas pixel of map point ``(x, y)`` at height ``z`` levels (the ground there when None)."""
        p = self._proj(canvas)
        u, v = self.turn(x, y)
        return self._at(p, u, v, self.level(x, y) if z is None else z)

    def cell_of(self, canvas: PixelCanvas, x: float, y: float, z: float | None = None) -> tuple[int, int]:
        """The terminal cell (relative to where the canvas is drawn) over map point ``(x, y, z)``:
        where to put a name or a health bar."""
        px, py = self.project(canvas, x, y, z)
        cols, rows = MODES[canvas.mode]
        return math.floor(px / cols), math.floor(py / rows)

    def scroll(self, dx: float, dy: float) -> None:
        """Move the camera by ``dx`` tiles across the screen and ``dy`` down it, whatever the turn."""
        v = self.view
        cx = self.width / 2 if v.x is None else v.x
        cy = self.height / 2 if v.y is None else v.y
        u, w = self.turn(cx, cy)
        u, w = u + dx + dy, w - dx + dy                    # screen right is +u −v, down is +u +v
        x, y = self.unturn(u, w)
        v.x = max(0.0, min(float(self.width), x))
        v.y = max(0.0, min(float(self.height), y))

    def look_at(self, x: float, y: float) -> None:
        """Put map point ``(x, y)`` in the middle of the canvas."""
        self.view.x, self.view.y = float(x), float(y)

    # ------------------------------------------------------------------ drawing
    def _corners(self, p: _Proj, a: int, b: int, z: float) -> list[tuple[float, float]]:
        at = self._at
        return [at(p, a, b, z), at(p, a + 1, b, z), at(p, a + 1, b + 1, z), at(p, a, b + 1, z)]

    def _turned_level(self, a: int, b: int) -> float | None:
        W, H = self.turned_size
        if not (0 <= a < W and 0 <= b < H):
            return None
        x, y = self._tile_of_turned(a, b)
        if self.tile(x, y) is None:
            return None
        return self.level(x, y)

    def _shapes(self, p: _Proj, a: int, b: int) -> tuple[list, list | None, list | None, float]:
        """The top, left side and right side polygons of turned tile (a, b), and its level."""
        h = self._turned_level(a, b)
        assert h is not None
        base = -self.view.base
        top = self._corners(p, a, b, h)
        T, R, B, L = top
        front_l = self._turned_level(a, b + 1)
        front_r = self._turned_level(a + 1, b)
        low_l = base if front_l is None else front_l
        low_r = base if front_r is None else front_r
        left = right = None
        if low_l < h:
            left = [L, B, self._at(p, a + 1, b + 1, low_l), self._at(p, a, b + 1, low_l)]
        if low_r < h:
            right = [B, R, self._at(p, a + 1, b, low_r), self._at(p, a + 1, b + 1, low_r)]
        return top, left, right, h

    def draw(self, canvas: PixelCanvas, things: Iterable[Any] = (), t: float = 0.0,
             marks: Mapping[tuple[int, int], str] | None = None, mark_amount: float = 0.45) -> None:
        """Draw the map and ``things`` onto ``canvas``, back to front.

        :param things: anything with ``x`` and ``y`` (map coordinates), an optional ``z`` (levels
            above the ground there) and ``draw(canvas, sx, sy, look)``, called with the pixel its
            feet are on (:class:`IsoPawn`, :class:`IsoTree` and :class:`IsoSprite` are ready made)
        :param t: the time, for animated tops
        :param marks: tiles to tint, ``{(x, y): colour}`` (where a unit can move, say)
        """
        p = self._proj(canvas)
        look = IsoLook(p.tw, p.th, p.lv, p.aspect)
        W, H = self.turned_size
        marks = marks or {}
        grid = self.view.grid
        cw, ch = canvas.width, canvas.height
        by_depth: dict[int, list] = {}
        for th_ in things:
            z = getattr(th_, "z", None)
            ground = self.level(th_.x, th_.y)
            u, v = self.turn(th_.x, th_.y)
            sx, sy = self._at(p, u, v, ground + (z or 0))
            by_depth.setdefault(math.floor(u) + math.floor(v), []).append((u + v, sx, sy, th_))
        top_lv = max((self.level(x, y) for y in range(self.height) for x in range(self.width)), default=0)
        for d in range(0, W + H - 1):
            for a in range(max(0, d - H + 1), min(W, d + 1)):
                b = d - a
                x, y = self._tile_of_turned(a, b)
                tile = self.tile(x, y)
                if tile is None:
                    continue
                sx, sy = self._at(p, a + 0.5, b + 0.5, 0)
                if sx + p.tw < 0 or sx - p.tw > cw or sy + p.th + p.lv * (self.view.base + 1) < 0 \
                        or sy - p.th - p.lv * (top_lv + 2) > ch:
                    continue
                top, left, right, h = self._shapes(p, a, b)
                colour = tile.colour(x, y, t)
                if (x, y) in marks:
                    colour = mix(colour, marks[(x, y)], mark_amount)
                lc, rc = tile.sides(x, y)
                if left:
                    canvas.polygon(left, lc, outline=False)
                if right:
                    canvas.polygon(right, rc, outline=False)
                canvas.polygon(top, colour, outline=False)
                if grid:
                    canvas.lines(top, grid, closed=True)
                if tile.roof:
                    self._roof(canvas, p, a, b, h, tile.roof)
            for _, sx, sy, th_ in sorted(by_depth.get(d, ()), key=lambda e: e[0]):
                th_.draw(canvas, sx, sy, look)
        for d in sorted(k for k in by_depth if not 0 <= k < W + H - 1):      # things off the map
            for _, sx, sy, th_ in sorted(by_depth[d], key=lambda e: e[0]):
                th_.draw(canvas, sx, sy, look)

    def _roof(self, canvas: PixelCanvas, p: _Proj, a: int, b: int, h: float, colour: str) -> None:
        T, R, B, L = self._corners(p, a, b, h)
        apex = self._at(p, a + 0.5, b + 0.5, h + 2.2)
        canvas.polygon([T, R, apex], lighten(colour, 0.06), outline=False)
        canvas.polygon([L, T, apex], lighten(colour, 0.12), outline=False)
        canvas.polygon([L, B, apex], colour, outline=False)
        canvas.polygon([B, R, apex], darken(colour, 0.14), outline=False)

    def outline(self, canvas: PixelCanvas, x: int, y: int, colour: str = "#ffffff") -> None:
        """Outline the top of tile ``(x, y)`` (the one under the mouse, say)."""
        if self.tile(x, y) is None:
            return
        p = self._proj(canvas)
        u, v = self.turn(x + 0.5, y + 0.5)
        canvas.lines(self._corners(p, math.floor(u), math.floor(v), self.level(x, y)), colour, closed=True)

    # ------------------------------------------------------------------ picking
    def pick(self, canvas: PixelCanvas, px: float, py: float) -> tuple[int, int] | None:
        """The tile whose top or sides are under canvas pixel ``(px, py)``, front ones first."""
        p = self._proj(canvas)
        W, H = self.turned_size
        px, py = px + 0.5, py + 0.5
        for d in range(W + H - 2, -1, -1):
            for a in range(min(W, d + 1) - 1, max(0, d - H + 1) - 1, -1):
                b = d - a
                x, y = self._tile_of_turned(a, b)
                if self.tile(x, y) is None:
                    continue
                top, left, right, _ = self._shapes(p, a, b)
                for poly in (top, left, right):
                    if poly and _inside(poly, px, py):
                        return x, y
        return None

    def pick_cell(self, canvas: PixelCanvas, col: int, row: int, left: int = 0, top: int = 0) -> tuple[int, int] | None:
        """The tile under terminal cell ``(col, row)``, for a canvas drawn at cell ``(left, top)``
        (a mouse event's ``x`` and ``y``)."""
        cols, rows = MODES[canvas.mode]
        return self.pick(canvas, (col - left) * cols + (cols - 1) / 2, (row - top) * rows + (rows - 1) / 2)


def _inside(poly: Sequence[tuple[float, float]], x: float, y: float) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


@dataclass(frozen=True)
class IsoLook:
    """What a thing needs to know to draw itself at the right size: a tile's ``width`` and
    ``depth`` in pixels, a ``level`` in pixels, and the canvas's pixel ``aspect`` (how tall a
    pixel is for its width)."""
    width: float
    depth: float
    level: float
    aspect: float

    def up(self, tiles: float) -> float:
        """How many pixels tall something ``tiles`` tile-widths tall looks."""
        return tiles * self.width / self.aspect


def _shadow(canvas: PixelCanvas, cx: float, cy: float, rx: float, ry: float, amount: float = 0.35) -> None:
    for y in range(math.floor(cy - ry), math.ceil(cy + ry) + 1):
        for x in range(math.floor(cx - rx), math.ceil(cx + rx) + 1):
            if ((x + 0.5 - cx) / max(rx, 0.5)) ** 2 + ((y + 0.5 - cy) / max(ry, 0.5)) ** 2 <= 1:
                c = canvas.get(x, y)
                if c is not None:
                    canvas.set(x, y, darken(c, amount))


@dataclass(eq=False)
class IsoPawn:
    """A game piece standing on the map: a body and a head in ``color``, a shadow, and a ring
    round its feet when ``ring`` is a colour (to show it's chosen).

    :param size: its width as a share of a tile's width
    :param tall: its height in tile widths
    """
    x: float
    y: float
    color: str = "#4a8ae0"
    ring: str | None = None
    size: float = 0.3
    tall: float = 0.55
    z: float | None = None
    name: str = ""

    def draw(self, canvas: PixelCanvas, sx: float, sy: float, look: IsoLook) -> None:
        """Draw it with its feet at pixel ``(sx, sy)``."""
        w = max(2.0, look.width * self.size)
        h = max(3.0, look.up(self.tall))
        _shadow(canvas, sx, sy, w * 0.6, w * 0.3 / look.aspect)
        if self.ring:
            canvas.ellipse(sx, sy, w * 0.75, max(1.0, w * 0.375 / look.aspect), self.ring)
        head = max(1.0, w * 0.32)
        body_top = sy - h + head * 2 / look.aspect
        canvas.polygon([(sx - w / 2, sy), (sx + w / 2, sy), (sx + w * 0.3, body_top), (sx - w * 0.3, body_top)],
                       self.color)
        canvas.polygon([(sx - w / 2, sy), (sx - w * 0.1, sy), (sx - w * 0.12, body_top), (sx - w * 0.3, body_top)],
                       lighten(self.color, 0.08))
        canvas.ellipse(sx, body_top - head / look.aspect, head, head / look.aspect, lighten(self.color, 0.12),
                       fill=True)


@dataclass(eq=False)
class IsoTree:
    """A tree: a trunk and a round crown in ``color``, ``tall`` tile widths high."""
    x: float
    y: float
    color: str = "#3f7a34"
    tall: float = 0.7
    trunk: str = "#5a3a1e"
    z: float | None = None

    def draw(self, canvas: PixelCanvas, sx: float, sy: float, look: IsoLook) -> None:
        """Draw it standing at pixel ``(sx, sy)``."""
        h = max(4.0, look.up(self.tall))
        r = max(1.5, look.width * 0.22)
        _shadow(canvas, sx, sy, r, r * 0.5 / look.aspect)
        tw = max(1.0, r * 0.3)
        canvas.fill(self.trunk, round(sx - tw / 2), round(sy - h * 0.45), max(1, round(tw)), max(1, round(h * 0.45)))
        cy = sy - h + r / look.aspect
        canvas.ellipse(sx, cy, r, r / look.aspect, self.color, fill=True)
        canvas.ellipse(sx - r * 0.3, cy - r * 0.3 / look.aspect, r * 0.45, r * 0.45 / look.aspect,
                       lighten(self.color, 0.1), fill=True)


@dataclass(eq=False)
class IsoSprite:
    """Pixel art standing on the map, its bottom middle on the spot (``pixels`` and ``palette``
    as for :meth:`PixelCanvas.blit`)."""
    x: float
    y: float
    pixels: Sequence[str] = ()
    palette: Mapping[str, str] = field(default_factory=dict)
    scale: int = 1
    flip: bool = False
    shadow: bool = True
    z: float | None = None

    def draw(self, canvas: PixelCanvas, sx: float, sy: float, look: IsoLook) -> None:
        """Draw it with its bottom middle at pixel ``(sx, sy)``."""
        w = max((len(r) for r in self.pixels), default=0) * self.scale
        h = len(self.pixels) * self.scale
        if self.shadow and w:
            _shadow(canvas, sx, sy, w * 0.5, max(1.0, w * 0.25 / look.aspect))
        canvas.blit(round(sx - w / 2), round(sy - h), self.pixels, self.palette, scale=self.scale, flip=self.flip)


__all__ = ["IsoMap", "IsoTile", "IsoView", "IsoLook", "IsoPawn", "IsoTree", "IsoSprite", "rippling",
           "GRASS", "SAND", "STONE", "DIRT", "WATER", "LAVA"]
