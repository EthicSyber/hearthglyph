"""Procedural dungeons for the realm: rooms and corridors, and caves, made by the engine's
generators (:mod:`hearthglyph.engine.generate`) and turned into realm maps."""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from .geometry import Vec
from .tilemap import TileMap


@dataclass
class Room:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> Vec:
        """The centre cell."""
        return Vec(self.x + self.w // 2, self.y + self.h // 2)

    def contains(self, p) -> bool:
        """True if ``p`` is inside."""
        return self.x <= p[0] < self.x + self.w and self.y <= p[1] < self.y + self.h

    def cells(self) -> list[Vec]:
        """Every cell of the room."""
        return [Vec(x, y) for y in range(self.y, self.y + self.h) for x in range(self.x, self.x + self.w)]

    def random_cell(self, rng: random.Random) -> Vec:
        """A random cell of the room."""
        return Vec(rng.randrange(self.x, self.x + self.w), rng.randrange(self.y, self.y + self.h))


@dataclass
class Dungeon:
    map: TileMap
    rooms: list[Room]
    start: Vec
    exit: Vec
    distances: dict[Vec, int] = field(default_factory=dict)

    def room_at(self, p) -> Room | None:
        """The room containing ``p`` (or None)."""
        return next((r for r in self.rooms if r.contains(p)), None)

    def rooms_by_distance(self) -> list[Room]:
        """Rooms ordered from nearest to farthest (walking distance) from the start."""
        return sorted(self.rooms, key=lambda r: self.distances.get(r.center, 10 ** 6))


def bsp_dungeon(width: int, height: int, rng: random.Random, min_leaf: int = 9, max_depth: int = 5,
                door_chance: float = 0.5) -> Dungeon:
    """Rooms and corridors from the engine's generator
    (:func:`hearthglyph.engine.generate.rooms`), as a realm map: every room can be reached, some
    corridors end in a door, and the start and exit are the centres of rooms far apart.

    :param min_leaf: a piece of the map smaller than this across is not cut again (larger: fewer,
        bigger rooms)
    :param max_depth: kept for older code; the generator decides how far to cut
    """
    from ..engine.generate import CORRIDOR, DOOR, WALL, rooms
    made = rooms(width, height, rng.randrange(1 << 30), smallest=5, largest=12, split=min_leaf,
                 doors=door_chance, loops=0.1)
    m = _tilemap(made.rows, {WALL: "wall", DOOR: "door", CORRIDOR: "floor"})
    rms = [Room(r.x, r.y, r.w, r.h) for r in made.rooms]
    first = next((r for r in rms if r.contains(made.start)), rms[0]) if made.start else rms[0]
    start = first.center
    dist = m.flood(start, passable=lambda t: t.walkable or t.has("door"))
    far = max(rms, key=lambda r: dist.get(r.center, -1))
    return Dungeon(m, rms, start, far.center, dist)


def cave(width: int, height: int, rng: random.Random, fill: float = 0.45, steps: int = 5) -> TileMap:
    """Organic caves from the engine's cellular automaton
    (:func:`hearthglyph.engine.generate.caves`); only the largest cave is kept."""
    from ..engine.generate import WALL, caves
    made = caves(width, height, rng.randrange(1 << 30), fill=fill, steps=steps, keep="largest")
    return _tilemap(made.rows, {WALL: "wall"})


def _tilemap(rows: list[str], legend: dict[str, str]) -> TileMap:
    m = TileMap(len(rows[0]), len(rows), "floor")
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            m[x, y] = legend.get(ch, "floor")
    return m


def render_ascii(m: TileMap) -> str:
    """Debug view of a map using each tile's glyph."""
    return "\n".join("".join(m[x, y].glyph for x in range(m.width)) for y in range(m.height))
