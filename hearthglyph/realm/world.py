"""Areas, entities, AI brains and world generation.

* An :class:`Area` is one map (an overworld *screen* or a dungeon *floor*) plus
  the entities on it. Positions live on entities only - the map never stores
  actors - so map and actors can never get out of sync.
* Overworld areas sit on a grid of screens; walking off an edge moves to the
  neighbouring screen (Zelda-style). Dungeon floors are larger than the view and
  scroll, are dark, and use field of view (roguelike-style).
* :func:`ashen_deep` builds the demo adventure.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from .dungeon import bsp_dungeon
from .geometry import CARDINALS, Vec
from .tilemap import TileMap


# ------------------------------------------------------------------- brains
class Brain:
    """Decides an entity's next step. Return a direction Vec or None to wait."""
    interval = 0.5  # seconds between moves

    def step(self, ent: "Entity", area: "Area", target: Vec, rng: random.Random) -> Vec | None:
        """Return a direction Vec to move, or None to wait."""
        return None


class Idle(Brain):
    pass


class Wander(Brain):
    """Moves randomly, sometimes standing still."""
    interval = 0.7

    def __init__(self, restless: float = 0.6):
        self.restless = restless

    def step(self, ent, area, target, rng):
        if rng.random() > self.restless:
            return None
        return rng.choice(CARDINALS)


class Chase(Brain):
    """"Grid sight": chase the player when they are within
    ``sight`` and visible, with a ``fakeout`` chance of a random move."""
    interval = 0.45

    def __init__(self, sight: int = 6, fakeout: float = 0.2, interval: float | None = None):
        self.sight = sight
        self.fakeout = fakeout
        if interval:
            self.interval = interval

    def step(self, ent, area, target, rng):
        dist = ent.pos.manhattan(target)
        if dist <= self.sight and area.map.line_of_sight(ent.pos, target):
            if rng.random() < self.fakeout:
                return rng.choice(CARDINALS)
            path = area.map.path(ent.pos, target, blocked=area.blocked_cells(exclude=ent), max_nodes=400)
            if path:
                return path[0] - ent.pos
            dx, dy = target.x - ent.pos.x, target.y - ent.pos.y
            return Vec((dx > 0) - (dx < 0), 0) if abs(dx) >= abs(dy) else Vec(0, (dy > 0) - (dy < 0))
        return rng.choice(CARDINALS) if rng.random() < 0.5 else None


class Guard(Chase):
    """Stays put until the player comes close, then chases."""

    def step(self, ent, area, target, rng):
        if ent.pos.manhattan(target) > self.sight:
            return None
        return super().step(ent, area, target, rng)


# ------------------------------------------------------------------ entities
@dataclass(eq=False)
class Entity:
    name: str
    glyph: str
    color: str
    pos: Vec
    kind: str = "monster"         # monster | boss | chest | npc | item
    blocks: bool = True
    brain: Brain | None = None
    tier: str = "meadow"          # encounter table for monsters
    data: dict[str, Any] = field(default_factory=dict)
    stun: float = 0.0
    timer: float = 0.0

    @property
    def hostile(self) -> bool:
        """True for monsters and bosses."""
        return self.kind in ("monster", "boss")


def chest(pos, contents: str, n: int = 1, name: str = "Chest") -> Entity:
    return Entity(name, "■", "#d8a040", Vec(*pos), "chest", data={"item": contents, "n": n, "open": False})


def npc(pos, name: str, lines: list[str], glyph: str = "☺", color: str = "#ffd27a", gift: str | None = None) -> Entity:
    return Entity(name, glyph, color, Vec(*pos), "npc", data={"lines": lines, "gift": gift})


# --------------------------------------------------------------------- areas
@dataclass(eq=False)
class Area:
    key: str
    name: str
    map: TileMap
    entities: list[Entity] = field(default_factory=list)
    kind: str = "overworld"       # overworld | dungeon
    dark: bool = False
    tier: str = "meadow"
    screen: Vec | None = None     # position on the overworld grid
    signs: dict[Vec, str] = field(default_factory=dict)
    safe: list[Vec] = field(default_factory=list)  # monsters keep away from these (campfires)

    def entity_at(self, p, blocking_only: bool = False) -> Entity | None:
        """The entity at ``p`` (only blocking ones if asked)."""
        for e in self.entities:
            if e.pos == p and (e.blocks or not blocking_only):
                return e
        return None

    def blocked_cells(self, exclude: Entity | None = None) -> set[Vec]:
        """Cells occupied by blocking entities."""
        return {e.pos for e in self.entities if e.blocks and e is not exclude}

    def remove(self, e: Entity) -> None:
        """Remove an entity."""
        if e in self.entities:
            self.entities.remove(e)

    def monster_can_enter(self, p: Vec) -> bool:
        """True if a monster may step onto ``p``."""
        t = self.map[p]
        if not t.walkable or t.has("stairs") or t.has("door") and self.map.key(*p) == "door":
            return False
        return all(p.manhattan(s) > 2 for s in self.safe) and self.entity_at(p, True) is None


@dataclass
class World:
    areas: dict[str, Area]
    start_area: str
    start_pos: Vec
    grid: tuple[int, int] = (1, 1)
    links: dict[tuple[str, Vec], tuple[str, Vec]] = field(default_factory=dict)
    seed: int = 0
    flags: dict[str, Any] = field(default_factory=dict)

    def screen_at(self, x: int, y: int) -> Area | None:
        """The overworld screen at grid x, y."""
        return self.areas.get(f"ow:{x},{y}")

    def link(self, a: tuple[str, tuple], b: tuple[str, tuple], both: bool = True) -> None:
        """Connect two (area, position) pairs (both ways by default)."""
        self.links[(a[0], Vec(*a[1]))] = (b[0], Vec(*b[1]))
        if both:
            self.links[(b[0], Vec(*b[1]))] = (a[0], Vec(*a[1]))


# --------------------------------------------------------- overworld screens
SW, SH = 48, 17  # overworld screen size (fits an 80x24 terminal beside the sidebar)


def overworld_screen(sx: int, sy: int, grid: tuple[int, int], rng: random.Random, biome: str) -> TileMap:
    """A screen with tree borders, exits toward neighbours, dirt paths and scenery."""
    gw, gh = grid
    m = TileMap(SW, SH, "grass")
    edge_tree = "pine" if biome == "forest" else "tree"
    for x in range(SW):
        m[x, 0] = m[x, SH - 1] = edge_tree
    for y in range(SH):
        m[0, y] = m[SW - 1, y] = edge_tree
    cx, cy = SW // 2, SH // 2
    exits = []
    if sy > 0:
        exits.append(Vec(cx, 0))
    if sy < gh - 1:
        exits.append(Vec(cx, SH - 1))
    if sx > 0:
        exits.append(Vec(0, cy))
    if sx < gw - 1:
        exits.append(Vec(SW - 1, cy))
    # scenery blobs
    density = {"meadow": 10, "forest": 22, "lake": 8, "hills": 10}.get(biome, 10)
    for _ in range(density):
        bx, by = rng.randrange(2, SW - 2), rng.randrange(2, SH - 2)
        kind = rng.choices(["tree", "pine", "tall_grass", "flowers", "rock", "water"],
                           weights={"meadow": [3, 1, 4, 3, 1, 1], "forest": [3, 6, 2, 1, 1, 0],
                                    "lake": [2, 1, 2, 2, 1, 1], "hills": [1, 1, 2, 1, 4, 0]}[biome])[0]
        size = rng.randint(2, 5)
        for _ in range(size * 3):
            x, y = bx + rng.randint(-size, size), by + rng.randint(-size // 2, size // 2)
            if 1 <= x < SW - 1 and 1 <= y < SH - 1:
                m[x, y] = kind
    if biome == "lake":
        lx, ly = SW // 2 + rng.randint(-8, 8), SH // 2 + rng.randint(-2, 2)
        for y in range(1, SH - 1):
            for x in range(1, SW - 1):
                d = ((x - lx) / 11) ** 2 + ((y - ly) / 4.5) ** 2
                if d < 1:
                    m[x, y] = "water" if d < 0.7 else "shallows"
    if biome == "hills":
        for x in range(1, SW - 1):
            top = int(3 + 2 * abs(((x * 7) % 11) / 11 - 0.5))
            for y in range(1, top):
                m[x, y] = "mountain"
    # paths from each exit to the centre (bridges over water)
    for e in exits:
        x, y = e
        while (x, y) != (cx, cy):
            if x != cx and (y == cy or rng.random() < 0.6):
                x += 1 if cx > x else -1
            elif y != cy:
                y += 1 if cy > y else -1
            m[x, y] = "bridge" if m.key(x, y) in ("water", "shallows") else "path"
        m[e] = "path"
    m[cx, cy] = "path"
    return m


def _connected_count(m: TileMap, start: Vec) -> int:
    return len(m.flood(start, passable=lambda t: t.walkable or t.has("door") or t.has("locked")))


def _place_if_connected(m: TileMap, cells: list[Vec], key: str, start: Vec) -> int:
    """Set tiles one at a time, undoing any that would cut part of the map off."""
    before = _connected_count(m, start)
    placed = 0
    for c in cells:
        old = m.key(*c)
        m[c] = key
        if _connected_count(m, start) < before - 1:
            m[c] = old
        else:
            before -= 1
            placed += 1
    return placed


def _open_cells(area: Area, rng: random.Random, avoid: list[Vec], min_gap: int = 4) -> list[Vec]:
    reach = area.map.flood(Vec(SW // 2, SH // 2)) if area.kind == "overworld" else None
    cells = [p for p in area.map.cells() if (reach is None or p in reach) and area.map.walkable(*p)
             and area.map.key(*p) in
             ("grass", "tall_grass", "flowers", "floor", "sand", "path")
             and all(p.manhattan(a) >= min_gap for a in avoid) and area.entity_at(p) is None]
    rng.shuffle(cells)
    return cells


def _monster(pos, tier: str, rng: random.Random) -> Entity:
    look = {
        "meadow": [("Slime", "o", "#ff9a5a"), ("Goblin", "g", "#8fd06a"), ("Bat", "w", "#c08aff")],
        "forest": [("Goblin", "g", "#8fd06a"), ("Spore Cap", "f", "#d0a0ff"), ("Shaman", "G", "#6fd0b0")],
        "deep1": [("Skeleton", "z", "#e8e0d4"), ("Bats", "w", "#c08aff"), ("Wisp", "*", "#ffe14a"), ("Ogre", "O", "#c08a4a")],
        "deep2": [("Skeletons", "z", "#e8e0d4"), ("Wisps", "*", "#ffe14a"), ("Ogre", "O", "#c08a4a")],
    }[tier]
    name, glyph, color = rng.choice(look)
    brain: Brain = Chase(sight=5 if tier in ("meadow",) else 7, fakeout=0.25,
                         interval=rng.uniform(0.38, 0.6)) if rng.random() < 0.75 else Wander()
    return Entity(name, glyph, color, Vec(*pos), "monster", brain=brain, tier=tier)


def ashen_deep(seed: int = 7) -> World:
    """The demo adventure: a 3x3 overworld, a two-floor dungeon and a boss."""
    rng = random.Random(seed)
    grid = (3, 3)
    biomes = {(0, 0): "lake", (1, 0): "meadow", (2, 0): "forest",
              (0, 1): "meadow", (1, 1): "meadow", (2, 1): "forest",
              (0, 2): "meadow", (1, 2): "hills", (2, 2): "hills"}
    names = {(0, 0): "Mirror Lake", (1, 0): "North Fields", (2, 0): "Pinewood",
             (0, 1): "West Meadow", (1, 1): "Hearthstead", (2, 1): "Deepwood",
             (0, 2): "Bramble Vale", (1, 2): "Ashen Foothills", (2, 2): "The Scorch"}
    areas: dict[str, Area] = {}
    for (sx, sy), biome in biomes.items():
        m = overworld_screen(sx, sy, grid, rng, biome)
        tier = "forest" if biome == "forest" or (sx, sy) == (2, 2) else "meadow"
        a = Area(f"ow:{sx},{sy}", names[(sx, sy)], m, kind="overworld", tier=tier, screen=Vec(sx, sy))
        areas[a.key] = a

    # --- Hearthstead (start): campfire, cottage, the keeper
    home = areas["ow:1,1"]
    cx, cy = SW // 2, SH // 2
    for x in range(cx - 9, cx - 3):
        for y in range(cy - 6, cy - 3):
            home.map[x, y] = "roof" if y == cy - 6 else "house"
    home.map[cx - 6, cy - 4] = "path"
    home.map.fill_rect(cx + 2, cy - 2, 5, 5, "grass")
    home.map[cx + 4, cy] = "campfire"
    home.safe.append(Vec(cx + 4, cy))
    home.map[cx - 2, cy + 3] = "sign"
    home.signs[Vec(cx - 2, cy + 3)] = ("HEARTHSTEAD\n\nRest at the campfire to recover.\n"
                                       "The Ashen Deep lies beyond the foothills to the south-east.")
    home.entities.append(npc((cx - 6, cy - 3), "Old Bram", [
        "Bram: Embers again, rising from the Deep. Haven't seen that in forty winters.",
        "Bram: Something down there is waking. Something with a crown of fire.",
        "Bram: You'll want light. My old lantern's out by Mirror Lake, north-west. Lost it fishing.",
        "Bram: Take these, and rest by the fire whenever you pass through.",
    ], gift="potion"))
    start = Vec(cx + 2, cy + 1)

    # --- treasures on the overworld
    lake = areas["ow:0,0"]
    p = _open_cells(lake, rng, [Vec(cx, cy)], 6)[0]
    lake.entities.append(chest(p, "lantern"))
    pine = areas["ow:2,0"]
    pine.entities.append(chest(_open_cells(pine, rng, [Vec(cx, cy)], 5)[0], "iron_sword"))
    bramble = areas["ow:0,2"]
    bramble.entities.append(chest(_open_cells(bramble, rng, [Vec(cx, cy)], 5)[0], "chain_mail"))
    north = areas["ow:1,0"]
    north.entities.append(chest(_open_cells(north, rng, [Vec(cx, cy)], 5)[0], "ether", 2))
    west = areas["ow:0,1"]
    west.entities.append(chest(_open_cells(west, rng, [Vec(cx, cy)], 5)[0], "oak_staff"))

    # --- the cave entrance in The Scorch, with a campfire outside
    scorch = areas["ow:2,2"]
    cave_pos = Vec(SW - 10, SH // 2 + 3)
    scorch.map.fill_rect(cave_pos.x - 3, cave_pos.y - 3, 7, 4, "mountain")
    scorch.map[cave_pos] = "cave"
    scorch.map.fill_rect(cave_pos.x - 1, cave_pos.y + 1, 3, 2, "path")
    for x in range(cx, cave_pos.x + 1):
        scorch.map[x, cave_pos.y + 1] = "path"
    for y in range(cy, cave_pos.y + 2):
        scorch.map[cx, y] = "path"
    fire = Vec(cave_pos.x - 5, cave_pos.y + 2)
    scorch.map[fire] = "campfire"
    scorch.safe.append(fire)
    sign = Vec(cave_pos.x + 3, cave_pos.y + 2)
    scorch.map[sign] = "sign"
    scorch.signs[sign] = "THE ASHEN DEEP\n\nTurn back.\n\n(Someone has scratched underneath: 'bring a lantern')"

    # --- wandering monsters on the overworld (none on the home screen)
    for key, a in areas.items():
        if key == "ow:1,1":
            continue
        n = 2 if a.tier == "meadow" else 3
        for pos in _open_cells(a, rng, [Vec(cx, cy), Vec(cx, 1), Vec(1, cy), Vec(SW - 2, cy), Vec(cx, SH - 2)], 4)[:n]:
            a.entities.append(_monster(pos, a.tier, rng))

    world = World(areas, "ow:1,1", start, grid, seed=seed)

    # --- Ashen Deep, floor 1
    d1 = bsp_dungeon(64, 26, rng, min_leaf=9, max_depth=4)
    f1 = Area("deep1", "Ashen Deep · B1", d1.map, kind="dungeon", dark=True, tier="deep1")
    f1.map[d1.start] = "stairs_up"
    f1.map[d1.exit] = "sealed"
    order = [r for r in d1.rooms_by_distance() if not r.contains(d1.start) and not r.contains(d1.exit)]
    key_room = order[len(order) // 2] if order else d1.rooms[0]
    f1.entities.append(chest(key_room.random_cell(rng), "small_key"))
    if len(order) > 2:
        f1.entities.append(chest(order[-1].random_cell(rng), "heart_vessel"))
        f1.entities.append(chest(order[0].random_cell(rng), "hi_potion", 2))
    for room in d1.rooms:
        if room.contains(d1.start):
            continue
        for _ in range(rng.choice((0, 1, 1, 2))):
            p = room.random_cell(rng)
            if f1.entity_at(p) is None and f1.map.walkable(*p) and p != d1.exit:
                f1.entities.append(_monster(p, "deep1", rng))
    spots = [room.random_cell(rng) for room in rng.sample(d1.rooms, min(4, len(d1.rooms)))]
    _place_if_connected(f1.map, [c for c in spots if f1.map.key(*c) == "floor" and f1.entity_at(c) is None],
                        "brazier", d1.start)
    areas["deep1"] = f1
    world.link(("ow:2,2", cave_pos), ("deep1", d1.start))

    # --- Ashen Deep, floor 2 (the wyrm's hall)
    d2 = bsp_dungeon(52, 24, rng, min_leaf=9, max_depth=3)
    f2 = Area("deep2", "Ashen Deep · B2", d2.map, kind="dungeon", dark=True, tier="deep2")
    f2.map[d2.start] = "stairs_up"
    boss_room = d2.room_at(d2.exit) or d2.rooms[-1]
    f2.map.fill_rect(boss_room.x, boss_room.y, boss_room.w, boss_room.h, "rubble")
    corners = [Vec(x, y) for x in (boss_room.x, boss_room.x + boss_room.w - 1)
               for y in (boss_room.y, boss_room.y + boss_room.h - 1)]
    _place_if_connected(f2.map, [c for c in corners if c != d2.exit], "lava", d2.start)
    f2.entities.append(Entity("Cinder Wyrm", "W", "#ff5a2a", d2.exit, "boss",
                              brain=Guard(sight=3, fakeout=0.0, interval=0.9), tier="boss"))
    order2 = [r for r in d2.rooms_by_distance() if r is not boss_room and not r.contains(d2.start)]
    if order2:
        f2.entities.append(chest(order2[-1].random_cell(rng), "flame_blade"))
        f2.entities.append(chest(order2[0].random_cell(rng), "tonic", 2))
    for room in d2.rooms:
        if room is boss_room or room.contains(d2.start):
            continue
        for _ in range(rng.choice((1, 1, 2))):
            p = room.random_cell(rng)
            if f2.entity_at(p) is None and f2.map.walkable(*p):
                f2.entities.append(_monster(p, "deep2", rng))
    campfire2 = d2.start + Vec(1, 0) if d2.map.walkable(*(d2.start + Vec(1, 0))) else d2.start + Vec(-1, 0)
    f2.map[campfire2] = "campfire"
    f2.safe.append(campfire2)
    areas["deep2"] = f2
    world.link(("deep1", d1.exit), ("deep2", d2.start))
    return world
