"""Pathfinding on a grid: A*, Dijkstra maps and flow fields, for chasing, fleeing and flanking.

Everything works on a :class:`Grid`: which cells can be walked on, what each step costs, and
whether moves go diagonally. Make one from text rows (``Grid.from_rows``), from a function, or
from an engine :class:`~hearthglyph.engine.physics.Tiles` map (``Grid.from_tiles``).

- :func:`astar` finds the cheapest path from one cell to another: for one walker going one
  place.
- :class:`DijkstraMap` holds, for every cell, the cost to the nearest of its goals: a walker
  rolls downhill to get there (:meth:`DijkstraMap.step`). Many walkers can share one map. A
  *fleeing* map (:meth:`DijkstraMap.flee`) runs away cleverly: round corners and out of dead
  ends, not just straight away.
- :class:`FlowField` turns a Dijkstra map into a direction for every cell, for crowds
  (``field.direction(x, y)``).
- :func:`flank` gives each of several hunters its own map, the others' routes made dearer, so
  they come at the target from different sides.

``hearthglyph paths`` shows them all: hunters chasing you round a maze, others fleeing, and the
maps themselves.
"""
from __future__ import annotations

import heapq
import math
from typing import Callable, Iterable, Iterator, Sequence

from ..errors import HearthValueError

Cell = tuple[int, int]
#: The four and eight neighbours, as (dx, dy).
ORTHOGONAL = ((1, 0), (-1, 0), (0, 1), (0, -1))
DIAGONAL = ORTHOGONAL + ((1, 1), (1, -1), (-1, 1), (-1, -1))
#: A cell that can't be reached, in a Dijkstra map.
UNREACHED = math.inf
SQRT2 = math.sqrt(2)


class Grid:
    """A grid to find paths on.

    :param width: cells across; ``height`` down
    :param walkable: ``fn(x, y)`` → can it be walked on (only asked inside the grid)
    :param cost: ``fn(x, y)`` → the cost of stepping onto the cell (1 by default; mud might be 3)
    :param diagonal: moves may go diagonally (never cutting a wall's corner), costing √2 times
    """

    def __init__(self, width: int, height: int, walkable: Callable[[int, int], bool],
                 cost: Callable[[int, int], float] | None = None, diagonal: bool = False):
        if width < 1 or height < 1:
            raise HearthValueError("a grid needs at least one cell", value=(width, height))
        self.width, self.height, self.diagonal = width, height, diagonal
        self._open = bytearray(1 if walkable(x, y) else 0 for y in range(height) for x in range(width))
        self._cost = None if cost is None else [float(cost(x, y)) for y in range(height) for x in range(width)]

    @classmethod
    def from_rows(cls, rows: Sequence[str], walls: str = "#", costs: dict[str, float] | None = None,
                  diagonal: bool = False) -> "Grid":
        """A grid from text rows: ``walls`` characters block, ``costs`` gives some characters a
        cost (``{"~": 3}`` for slow water); rows shorter than the longest are blocked beyond."""
        width = max((len(r) for r in rows), default=0)
        at = lambda x, y: rows[y][x] if x < len(rows[y]) else walls[:1] or "#"
        return cls(width, len(rows), lambda x, y: at(x, y) not in walls,
                   (lambda x, y: costs.get(at(x, y), 1.0)) if costs else None, diagonal)

    @classmethod
    def from_tiles(cls, tiles, width: int | None = None, height: int | None = None, diagonal: bool = False) -> "Grid":
        """A grid from an engine :class:`~hearthglyph.engine.physics.Tiles` map: solid tiles block."""
        w = width if width is not None else tiles.width
        h = height if height is not None else len(tiles.rows)
        return cls(w, h, lambda x, y: not tiles.solid_at(x, y), diagonal=diagonal)

    # ----------------------------------------------------------------- cells
    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def walkable(self, x: int, y: int) -> bool:
        return self.inside(x, y) and self._open[y * self.width + x] == 1

    def set(self, x: int, y: int, walkable: bool) -> None:
        """Open or block a cell (a door, a wall knocked down). Maps made before don't change."""
        if self.inside(x, y):
            self._open[y * self.width + x] = 1 if walkable else 0

    def cost(self, x: int, y: int) -> float:
        return 1.0 if self._cost is None else self._cost[y * self.width + x]

    def neighbours(self, x: int, y: int) -> Iterator[tuple[int, int, float]]:
        """The cells one step from ``(x, y)`` that can be walked on, with the step's cost."""
        for dx, dy in (DIAGONAL if self.diagonal else ORTHOGONAL):
            nx, ny = x + dx, y + dy
            if not self.walkable(nx, ny):
                continue
            if dx and dy:
                if not (self.walkable(x + dx, y) and self.walkable(x, y + dy)):
                    continue                              # no cutting corners
                yield nx, ny, self.cost(nx, ny) * SQRT2
            else:
                yield nx, ny, self.cost(nx, ny)

    def cells(self) -> Iterator[Cell]:
        """Every cell that can be walked on."""
        w = self.width
        for i, v in enumerate(self._open):
            if v:
                yield i % w, i // w

    def heuristic(self, a: Cell, b: Cell) -> float:
        """A guess at the cost from ``a`` to ``b`` that never overestimates (with costs ≥ 1)."""
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        if self.diagonal:
            return (dx + dy) + (SQRT2 - 2) * min(dx, dy)
        return dx + dy


# ------------------------------------------------------------------------------ A*
def astar(grid: Grid, start: Cell, goal: Cell, blocked: Iterable[Cell] = (), limit: int | None = None,
          ) -> list[Cell] | None:
    """The cheapest path from ``start`` to ``goal`` (both included), or None if there's none.

    :param blocked: cells to treat as walls this time (other walkers, say); the goal is never
        blocked
    :param limit: give up after looking at this many cells (None: no limit)
    """
    if not grid.walkable(*goal) or not grid.inside(*start):
        return None
    if start == goal:
        return [start]
    stop = set(blocked) - {goal}
    came: dict[Cell, Cell] = {}
    best: dict[Cell, float] = {start: 0.0}
    tie = 0
    todo: list[tuple[float, float, int, Cell]] = [(grid.heuristic(start, goal), -0.0, tie, start)]
    seen = 0
    while todo:
        _, neg, _, cell = heapq.heappop(todo)       # (ties go to the one further along)
        g = -neg
        if cell == goal:
            path = [cell]
            while cell in came:
                cell = came[cell]
                path.append(cell)
            return path[::-1]
        if g > best.get(cell, math.inf):
            continue
        seen += 1
        if limit is not None and seen > limit:
            return None
        for nx, ny, step in grid.neighbours(*cell):
            nxt = (nx, ny)
            if nxt in stop:
                continue
            ng = g + step
            if ng < best.get(nxt, math.inf):
                best[nxt] = ng
                came[nxt] = cell
                tie += 1
                heapq.heappush(todo, (ng + grid.heuristic(nxt, goal), -ng, tie, nxt))
    return None


def path_cost(grid: Grid, path: Sequence[Cell]) -> float:
    """What walking ``path`` costs."""
    total = 0.0
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        total += grid.cost(bx, by) * (SQRT2 if ax != bx and ay != by else 1.0)
    return total


# ----------------------------------------------------------------- Dijkstra maps
class DijkstraMap:
    """For every cell, the cost to the nearest goal (``UNREACHED`` where there's no way).

    :param goals: cells, or ``{cell: starting value}`` (a lower value pulls harder: a treasure
        at -5 is worth a walk of five more than one at 0)
    :param extra: ``fn(x, y)`` → more cost for stepping onto a cell (danger, being seen)

    A cell's value is what walking from it to the goal costs: each step costs the cell stepped
    onto, as with :func:`astar`.
    :param reach: stop spreading past this cost (None: everywhere)
    """

    def __init__(self, grid: Grid, goals: "Iterable[Cell] | dict[Cell, float]",
                 extra: Callable[[int, int], float] | None = None, reach: float | None = None):
        self.grid = grid
        self.extra = extra
        self.reach = reach
        self.values = [UNREACHED] * (grid.width * grid.height)
        starts = dict(goals) if isinstance(goals, dict) else {g: 0.0 for g in goals}
        self._spread(starts)

    def _spread(self, starts: dict[Cell, float]) -> None:
        g, w, vals = self.grid, self.grid.width, self.values
        todo: list[tuple[float, int, int]] = []
        for (x, y), v in starts.items():
            if g.walkable(x, y) and v < vals[y * w + x]:
                vals[y * w + x] = v
                todo.append((v, x, y))
        heapq.heapify(todo)
        extra = self.extra
        while todo:
            v, x, y = heapq.heappop(todo)
            if v > vals[y * w + x]:
                continue
            if self.reach is not None and v > self.reach:
                continue
            here = g.cost(x, y) + (extra(x, y) if extra else 0.0)     # walking from a neighbour onto this cell
            for nx, ny, _ in g.neighbours(x, y):
                nv = v + (here * SQRT2 if nx != x and ny != y else here)
                i = ny * w + nx
                if nv < vals[i]:
                    vals[i] = nv
                    heapq.heappush(todo, (nv, nx, ny))

    @classmethod
    def from_values(cls, grid: Grid, values: dict[Cell, float]) -> "DijkstraMap":
        """A map spread out from starting ``values`` (each cell's own starting cost)."""
        return cls(grid, values)

    def at(self, x: int, y: int) -> float:
        """The cost from ``(x, y)`` to the nearest goal (``UNREACHED`` outside or cut off)."""
        if not self.grid.inside(x, y):
            return UNREACHED
        return self.values[y * self.grid.width + x]

    def step(self, x: int, y: int, blocked: Iterable[Cell] = ()) -> Cell | None:
        """The neighbour to move to, downhill (None: already at the bottom, or nowhere lower):
        the one whose value plus the step's cost is least, so slow cells are walked round as
        they should be. Ties go to the first in neighbour order, so walkers don't jitter."""
        here = self.at(x, y)
        stop = set(blocked)
        best, pick = math.inf, None
        for nx, ny, step in self.grid.neighbours(x, y):
            v = self.at(nx, ny)
            if v < here and (nx, ny) not in stop and v + step < best:
                best, pick = v + step, (nx, ny)
        return pick

    def path(self, x: int, y: int, longest: int = 10_000) -> list[Cell]:
        """Downhill from ``(x, y)`` until the bottom: the whole way to the nearest goal."""
        out = [(x, y)]
        for _ in range(longest):
            nxt = self.step(*out[-1])
            if nxt is None:
                break
            out.append(nxt)
        return out

    def flee(self, bravery: float = 1.2) -> "DijkstraMap":
        """A map for running away from these goals: each reachable cell's value times
        ``-bravery``, spread again. Rolling downhill on it heads for the furthest, most open
        places (round corners, out of dead ends), not just straight away."""
        if bravery <= 0:
            raise HearthValueError("bravery is above 0", value=bravery)
        g, w = self.grid, self.grid.width
        starts = {(i % w, i // w): -v * bravery for i, v in enumerate(self.values) if v != UNREACHED}
        return DijkstraMap(g, starts, self.extra)

    @staticmethod
    def combine(*maps: tuple["DijkstraMap", float]) -> "DijkstraMap":
        """Maps added together, each times its weight (a cell unreached in any stays
        unreached): to want gold *and* avoid the guard, say."""
        if not maps:
            raise HearthValueError("combine needs at least one map")
        first = maps[0][0]
        out = DijkstraMap.__new__(DijkstraMap)
        out.grid, out.extra, out.reach = first.grid, None, None
        out.values = [sum(m.values[i] * k for m, k in maps) if all(m.values[i] != UNREACHED for m, _ in maps)
                      else UNREACHED for i in range(len(first.values))]
        return out


# ----------------------------------------------------------------- flow fields
class FlowField:
    """A direction for every cell, towards the goals: for crowds, who all just look up which way
    to go. Made from a :class:`DijkstraMap` (or from goals, making one)."""

    def __init__(self, source: "DijkstraMap | Grid", goals: Iterable[Cell] = ()):
        dmap = source if isinstance(source, DijkstraMap) else DijkstraMap(source, goals)
        self.map = dmap
        g, w = dmap.grid, dmap.grid.width
        self.dirs: list[tuple[int, int]] = [(0, 0)] * (w * g.height)
        for x, y in g.cells():
            nxt = dmap.step(x, y)
            if nxt is not None:
                self.dirs[y * w + x] = (nxt[0] - x, nxt[1] - y)

    def direction(self, x: int, y: int) -> tuple[int, int]:
        """Which way to step from ``(x, y)``: ``(dx, dy)``, ``(0, 0)`` at a goal or nowhere."""
        g = self.map.grid
        return self.dirs[y * g.width + x] if g.inside(x, y) else (0, 0)

    def towards(self, x: float, y: float) -> tuple[float, float]:
        """A unit vector for a walker at a position between cells (its cell's direction)."""
        dx, dy = self.direction(int(x), int(y))
        n = math.hypot(dx, dy)
        return (dx / n, dy / n) if n else (0.0, 0.0)


# ------------------------------------------------------------------------ flanking
def flank(grid: Grid, target: Cell, hunters: Sequence[Cell], spread: float = 6.0, width: int = 1
          ) -> list[DijkstraMap]:
    """A map each for ``hunters`` closing on ``target``, so they come from different sides: the
    first goes the quickest way; each next one finds the cells on the routes taken before
    ``spread`` dearer (``width`` cells either side), so it goes round another way if there is
    one."""
    taken: dict[Cell, float] = {}
    maps = []
    for h in hunters:
        extra = (lambda x, y: taken.get((x, y), 0.0)) if taken else None
        dmap = DijkstraMap(grid, [target], extra=extra)
        maps.append(dmap)
        for cx, cy in dmap.path(*h)[1:-1]:
            for dx in range(-width, width + 1):
                for dy in range(-width, width + 1):
                    taken[(cx + dx, cy + dy)] = spread
        dmap.extra = None
    return maps


def chase_step(grid: Grid, here: Cell, target: Cell, blocked: Iterable[Cell] = ()) -> Cell | None:
    """One step for a single chaser, by A* (None: no way, or already there)."""
    path = astar(grid, here, target, blocked)
    return path[1] if path and len(path) > 1 else None


__all__ = ["Cell", "DIAGONAL", "DijkstraMap", "FlowField", "Grid", "ORTHOGONAL", "UNREACHED", "astar",
           "chase_step", "flank", "path_cost"]
