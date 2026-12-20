"""TileMap: a grid of tile keys with field of view, pathfinding and flood fill."""
from __future__ import annotations

from collections import deque
from typing import Iterable, Iterator

from .geometry import CARDINALS, Vec
from .tiles import TILES, Tile


class TileMap:
    """A grid of tile keys with field of view, pathfinding and flood fill."""
    def __init__(self, width: int, height: int, fill: str = "wall"):
        self.width, self.height = width, height
        self.tiles: list[str] = [fill] * (width * height)
        self.explored = bytearray(width * height)

    # ------------------------------------------------------------ access
    def in_bounds(self, x: int, y: int) -> bool:
        """True if x, y is on the map."""
        return 0 <= x < self.width and 0 <= y < self.height

    def key(self, x: int, y: int) -> str:
        """The tile key at x, y (``"void"`` off the map)."""
        return self.tiles[y * self.width + x] if self.in_bounds(x, y) else "void"

    def __getitem__(self, pos) -> Tile:
        return TILES[self.key(pos[0], pos[1])]

    def __setitem__(self, pos, key: str) -> None:
        x, y = pos
        if self.in_bounds(x, y):
            self.tiles[y * self.width + x] = key

    def walkable(self, x: int, y: int) -> bool:
        """True if the tile can be walked on."""
        return self.in_bounds(x, y) and TILES[self.tiles[y * self.width + x]].walkable

    def transparent(self, x: int, y: int) -> bool:
        """True if the tile lets light through."""
        return self.in_bounds(x, y) and TILES[self.tiles[y * self.width + x]].transparent

    def fill_rect(self, x: int, y: int, w: int, h: int, key: str) -> None:
        """Set a rectangle of tiles."""
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self[xx, yy] = key

    def cells(self) -> Iterator[Vec]:
        """Every position on the map."""
        for y in range(self.height):
            for x in range(self.width):
                yield Vec(x, y)

    def find(self, key: str) -> list[Vec]:
        """Positions of every tile with this key."""
        return [Vec(i % self.width, i // self.width) for i, k in enumerate(self.tiles) if k == key]

    def explore(self, cells: Iterable[tuple[int, int]]) -> None:
        """Mark cells as explored (remembered)."""
        for x, y in cells:
            if self.in_bounds(x, y):
                self.explored[y * self.width + x] = 1

    def is_explored(self, x: int, y: int) -> bool:
        """True if the cell has been seen."""
        return self.in_bounds(x, y) and bool(self.explored[y * self.width + x])

    @classmethod
    def from_strings(cls, rows: list[str], legend: dict[str, str]) -> "TileMap":
        """Build a map from text rows, mapping each character to a tile key via ``legend``."""
        h, w = len(rows), max(len(r) for r in rows)
        m = cls(w, h, "void")
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                m[x, y] = legend.get(ch, "void")
        return m

    # --------------------------------------------------------------- FOV
    def opaque(self, x: int, y: int) -> bool:
        """True if the tile blocks sight (off the map counts as blocking)."""
        return not self.transparent(x, y)

    def fov(self, ox: int, oy: int, radius: int) -> set[Vec]:
        """Visible cells, by symmetric shadowcasting (:func:`hearthglyph.term.fov.fov`): if you
        can see a floor cell, it can see you. Walls are seen themselves."""
        from ..term.fov import fov
        return {Vec(x, y) for x, y in fov(ox, oy, radius, self.opaque, self.width, self.height)}

    def line_of_sight(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """True if no opaque tile lies strictly between a and b, the same from either end
        (:func:`hearthglyph.term.fov.line_of_sight`)."""
        from ..term.fov import line_of_sight
        return line_of_sight(tuple(a), tuple(b), self.opaque)

    # ------------------------------------------------------------ search
    def grid(self, also: "tuple[int, int] | None" = None):
        """The map as an engine :class:`~hearthglyph.engine.paths.Grid` (walkable tiles open),
        with ``also`` open too (a door to walk up to)."""
        from ..engine.paths import Grid
        also = tuple(also) if also is not None else None
        return Grid(self.width, self.height, lambda x, y: self.walkable(x, y) or (x, y) == also)

    def path(self, start: tuple[int, int], goal: tuple[int, int], blocked: set | None = None,
             max_nodes: int = 4000) -> list[Vec]:
        """A* over walkable tiles (4-way, :func:`hearthglyph.engine.paths.astar`). Returns the
        steps without the start; [] if there's no way. A door can be the goal."""
        from ..engine.paths import astar
        start, goal = Vec(*start), Vec(*goal)
        if start == goal:
            return []
        door = not self.walkable(*goal) and self.in_bounds(*goal) and self[goal].has("door")
        found = astar(self.grid(goal if door else None), tuple(start), tuple(goal),
                      [tuple(b) for b in blocked or ()], limit=max_nodes)
        return [Vec(*c) for c in found[1:]] if found else []

    def flood(self, start: tuple[int, int], passable=None) -> dict[Vec, int]:
        """BFS distances from start over walkable (or ``passable(tile)``) cells."""
        passable = passable or (lambda t: t.walkable)
        start = Vec(*start)
        dist = {start: 0}
        q = deque([start])
        while q:
            cur = q.popleft()
            for d in CARDINALS:
                nxt = cur + d
                if nxt not in dist and self.in_bounds(*nxt) and passable(self[nxt]):
                    dist[nxt] = dist[cur] + 1
                    q.append(nxt)
        return dist
