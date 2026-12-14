"""Procedural dungeons: BSP rooms-and-corridors and cellular-automaton caves."""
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
    """Binary space partition: split the map recursively, put a room in each leaf,
    connect sibling subtrees with corridors (so every room is reachable)."""
    m = TileMap(width, height, "wall")
    rooms: list[Room] = []

    def split(x: int, y: int, w: int, h: int, depth: int) -> list[Room]:
        can_h = h >= 2 * min_leaf
        can_v = w >= 2 * min_leaf
        if depth >= max_depth or not (can_h or can_v):
            rw = rng.randint(max(4, w // 2), max(4, w - 2))
            rh = rng.randint(max(3, h // 2), max(3, h - 2))
            rw, rh = min(rw, w - 2), min(rh, h - 2)
            rx = x + rng.randint(1, max(1, w - rw - 1))
            ry = y + rng.randint(1, max(1, h - rh - 1))
            room = Room(rx, ry, rw, rh)
            m.fill_rect(rx, ry, rw, rh, "floor")
            rooms.append(room)
            return [room]
        vertical = can_v and (not can_h or (w > h * 1.4) or (w * 1.4 >= h and rng.random() < 0.5))
        if vertical:
            cut = rng.randint(min_leaf, w - min_leaf)
            a = split(x, y, cut, h, depth + 1)
            b = split(x + cut, y, w - cut, h, depth + 1)
        else:
            cut = rng.randint(min_leaf, h - min_leaf)
            a = split(x, y, w, cut, depth + 1)
            b = split(x, y + cut, w, h - cut, depth + 1)
        ra = min(a, key=lambda r: min(abs(r.center.x - s.center.x) + abs(r.center.y - s.center.y) for s in b))
        rb = min(b, key=lambda s: abs(ra.center.x - s.center.x) + abs(ra.center.y - s.center.y))
        _corridor(m, ra.center, rb.center, rng)
        return a + b

    split(0, 0, width, height, 0)
    # doors where a corridor enters a room
    for room in rooms:
        for x in range(room.x - 1, room.x + room.w + 1):
            for y in (room.y - 1, room.y + room.h):
                _maybe_door(m, x, y, rng, door_chance, horizontal=True)
        for y in range(room.y, room.y + room.h):
            for x in (room.x - 1, room.x + room.w):
                _maybe_door(m, x, y, rng, door_chance, horizontal=False)
    start = rooms[0].center
    dist = m.flood(start, passable=lambda t: t.walkable or t.has("door"))
    far = max(rooms, key=lambda r: dist.get(r.center, -1))
    return Dungeon(m, rooms, start, far.center, dist)


def _corridor(m: TileMap, a: Vec, b: Vec, rng: random.Random) -> None:
    x, y = a
    horizontal_first = rng.random() < 0.5
    legs = [(b.x, y), (b.x, b.y)] if horizontal_first else [(x, b.y), (b.x, b.y)]
    for tx, ty in legs:
        while (x, y) != (tx, ty):
            x += (tx > x) - (tx < x)
            y += (ty > y) - (ty < y)
            if m.key(x, y) == "wall":
                m[x, y] = "floor"


def _maybe_door(m: TileMap, x: int, y: int, rng, chance: float, horizontal: bool) -> None:
    if m.key(x, y) != "floor":
        return
    # a doorway is a floor cell with walls on both sides across the opening
    if horizontal:
        sides = (m.key(x - 1, y), m.key(x + 1, y))
    else:
        sides = (m.key(x, y - 1), m.key(x, y + 1))
    if sides == ("wall", "wall") and rng.random() < chance:
        m[x, y] = "door"


def cave(width: int, height: int, rng: random.Random, fill: float = 0.45, steps: int = 5) -> TileMap:
    """Organic caves (4-5 rule cellular automaton); only the largest region is kept."""
    alive = [[rng.random() < fill or x in (0, width - 1) or y in (0, height - 1)
              for x in range(width)] for y in range(height)]
    for _ in range(steps):
        nxt = [[False] * width for _ in range(height)]
        for y in range(height):
            for x in range(width):
                n = sum(alive[yy][xx] if 0 <= yy < height and 0 <= xx < width else True
                        for yy in (y - 1, y, y + 1) for xx in (x - 1, x, x + 1) if (xx, yy) != (x, y))
                nxt[y][x] = n >= 5 or (alive[y][x] and n >= 4)
        alive = nxt
    m = TileMap(width, height, "wall")
    for y in range(height):
        for x in range(width):
            if not alive[y][x]:
                m[x, y] = "floor"
    regions, seen = [], set()
    for p in m.cells():
        if p not in seen and m.walkable(*p):
            reg = set(m.flood(p))
            seen |= reg
            regions.append(reg)
    if regions:
        keep = max(regions, key=len)
        for reg in regions:
            if reg is not keep:
                for p in reg:
                    m[p] = "wall"
    return m


def render_ascii(m: TileMap) -> str:
    """Debug view of a map using each tile's glyph."""
    return "\n".join("".join(m[x, y].glyph for x in range(m.width)) for y in range(m.height))
