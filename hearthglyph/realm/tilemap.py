"""TileMap: a grid of tile keys with field of view, pathfinding and flood fill."""
from __future__ import annotations

import heapq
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
    def fov(self, ox: int, oy: int, radius: int) -> set[Vec]:
        """Visible cells via recursive shadowcasting (symmetric enough for games,
        walls themselves are visible)."""
        visible = {Vec(ox, oy)}
        r2 = radius * radius

        def cast(row: int, start: float, end: float, xx: int, xy: int, yx: int, yy: int) -> None:
            if start < end:
                return
            new_start = start
            for dist in range(row, radius + 1):
                blocked = False
                dy = -dist
                for dx in range(-dist, 1):
                    l_slope = (dx - 0.5) / (dy + 0.5)
                    r_slope = (dx + 0.5) / (dy - 0.5)
                    if start < r_slope:
                        continue
                    if end > l_slope:
                        break
                    mx, my = ox + dx * xx + dy * xy, oy + dx * yx + dy * yy
                    if dx * dx + dy * dy <= r2 and self.in_bounds(mx, my):
                        visible.add(Vec(mx, my))
                    opaque = not self.transparent(mx, my)
                    if blocked:
                        if opaque:
                            new_start = r_slope
                        else:
                            blocked = False
                            start = new_start
                    elif opaque and dist < radius:
                        blocked = True
                        cast(dist + 1, start, l_slope, xx, xy, yx, yy)
                        new_start = r_slope
                if blocked:
                    break

        for xx, xy, yx, yy in ((1, 0, 0, 1), (0, 1, 1, 0), (0, -1, 1, 0), (-1, 0, 0, 1),
                               (-1, 0, 0, -1), (0, -1, -1, 0), (0, 1, -1, 0), (1, 0, 0, -1)):
            cast(1, 1.0, 0.0, xx, xy, yx, yy)
        return visible

    def line_of_sight(self, a: tuple[int, int], b: tuple[int, int]) -> bool:
        """Bresenham line; True if no opaque tile lies strictly between a and b."""
        (x0, y0), (x1, y1) = a, b
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while (x0, y0) != (x1, y1):
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy
            if (x0, y0) != (x1, y1) and not self.transparent(x0, y0):
                return False
        return True

    # ------------------------------------------------------------ search
    def path(self, start: tuple[int, int], goal: tuple[int, int], blocked: set | None = None,
             max_nodes: int = 4000) -> list[Vec]:
        """A* over walkable tiles (4-way). Returns steps excluding start; [] if none."""
        start, goal = Vec(*start), Vec(*goal)
        if start == goal:
            return []
        blocked = blocked or set()
        openq = [(start.manhattan(goal), 0, start)]
        came: dict[Vec, Vec] = {}
        cost = {start: 0}
        n = 0
        while openq and n < max_nodes:
            _, g, cur = heapq.heappop(openq)
            n += 1
            if cur == goal:
                out = []
                while cur != start:
                    out.append(cur)
                    cur = came[cur]
                return out[::-1]
            for d in CARDINALS:
                nxt = cur + d
                if nxt != goal and (not self.walkable(*nxt) or nxt in blocked):
                    continue
                if nxt == goal and not self.walkable(*nxt) and not self[nxt].has("door"):
                    continue
                ng = g + 1
                if ng < cost.get(nxt, 1 << 30):
                    cost[nxt] = ng
                    came[nxt] = cur
                    heapq.heappush(openq, (ng + nxt.manhattan(goal), ng, nxt))
        return []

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
