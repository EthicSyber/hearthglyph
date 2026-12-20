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
    """Chase the player while they're within ``sight`` and in view (by A*, round walls and
    others), with a ``fakeout`` chance of a random move. Lose sight of them, and it goes to where
    it last saw them (``hunt``) before wandering again."""
    interval = 0.45
    hunt = True

    def __init__(self, sight: int = 6, fakeout: float = 0.2, interval: float | None = None):
        self.sight = sight
        self.fakeout = fakeout
        if interval:
            self.interval = interval

    def step(self, ent, area, target, rng):
        dist = ent.pos.manhattan(target)
        if dist <= self.sight and area.map.line_of_sight(ent.pos, target):
            ent.seen = target
            if rng.random() < self.fakeout:
                return rng.choice(CARDINALS)
            way = self.toward(ent, area, target)
            if way is not None:
                return way
            dx, dy = target.x - ent.pos.x, target.y - ent.pos.y
            return Vec((dx > 0) - (dx < 0), 0) if abs(dx) >= abs(dy) else Vec(0, (dy > 0) - (dy < 0))
        if self.hunt and ent.seen is not None:
            way = None if ent.pos == ent.seen else self.toward(ent, area, ent.seen)
            if way is not None:
                return way
            ent.seen = None                               # there, or no way there: give up
        return rng.choice(CARDINALS) if rng.random() < 0.5 else None

    @staticmethod
    def toward(ent, area, goal: Vec) -> Vec | None:
        """The first step of the way to ``goal`` (None: no way within reach)."""
        path = area.map.path(ent.pos, goal, blocked=area.blocked_cells(exclude=ent), max_nodes=400)
        return path[0] - ent.pos if path else None


class Guard(Chase):
    """Stays put until the player comes close, then chases; never hunts."""
    hunt = False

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
    kind: str = "monster"         # monster | elite | boss | chest | npc | item
    blocks: bool = True
    brain: Brain | None = None
    tier: str = "meadow"          # encounter table for monsters
    data: dict[str, Any] = field(default_factory=dict)
    stun: float = 0.0
    timer: float = 0.0
    seen: Vec | None = None       # where it last saw the player (its brain's memory; not saved)

    @property
    def hostile(self) -> bool:
        """True for monsters, named elites and bosses."""
        return self.kind in ("monster", "elite", "boss")


def chest(pos, contents: str, n: int = 1, name: str = "Chest") -> Entity:
    return Entity(name, "■", "#d8a040", Vec(*pos), "chest", data={"item": contents, "n": n, "open": False})


def npc(pos, name: str, lines: list[str] | None = None, glyph: str = "☺", color: str = "#ffd27a",
        gift: str | None = None, quest: str | None = None, portrait: str | None = None,
        shop: str | None = None, inn: int | None = None) -> Entity:
    """A person. With ``quest``, talking to them offers, tracks and rewards that quest; with
    ``shop`` (a key in :data:`~hearthglyph.realm.shops.SHOPS`), they trade too; with ``inn`` (a
    price), they keep an inn: a night's rest restores the party and becomes the respawn point."""
    data = {"lines": lines or [], "gift": gift, "quest": quest, "portrait": portrait, "shop": shop}
    if inn is not None:
        data["inn"] = int(inn)
    return Entity(name, glyph, color, Vec(*pos), "npc", data=data)


def elite(pos, name: str, glyph: str, color: str, encounter: list[str], tier: str, scale: float = 1.0,
          sight: int = 3) -> Entity:
    """A named foe on the map that leads a fixed group of monsters (``encounter``) into battle."""
    return Entity(name, glyph, color, Vec(*pos), "elite", brain=Guard(sight=sight, fakeout=0.0, interval=0.8),
                  tier=tier, data={"encounter": encounter, "scale": scale})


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
    sprites: dict[str, Any] = field(default_factory=dict)  # a map file's own sprites (name → file or data)
    tiles: dict[str, Any] = field(default_factory=dict)    # a map file's own tiles (name → what they are)
    tile_names: dict[str, str] = field(default_factory=dict)  # their keys in TILES → their names
    dialogues: dict[str, Any] = field(default_factory=dict)  # a map file's named conversations
    events: list[Any] = field(default_factory=list)          # a map file's events (realm.events)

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


SCENERY = {
    # biome: (ground, edge, [(tile, weight)], blobs)
    "meadow": ("grass", "tree", [("tree", 3), ("pine", 1), ("tall_grass", 4), ("flowers", 3), ("rock", 1),
                                 ("water", 1)], 10),
    "forest": ("grass", "pine", [("tree", 3), ("pine", 6), ("tall_grass", 2), ("flowers", 1), ("rock", 1)], 22),
    "lake": ("grass", "tree", [("tree", 2), ("pine", 1), ("tall_grass", 2), ("flowers", 2), ("rock", 1),
                               ("reeds", 2)], 8),
    "hills": ("grass", "tree", [("tree", 1), ("pine", 1), ("tall_grass", 2), ("flowers", 1), ("rock", 4)], 10),
    "marsh": ("grass", "dead_tree", [("bog", 5), ("reeds", 4), ("dead_tree", 3), ("tall_grass", 2),
                                     ("water", 1)], 18),
    "scorch": ("ash", "mountain", [("ember_vent", 3), ("rock", 3), ("dead_tree", 2), ("mountain", 1)], 12),
}


def overworld_screen(sx: int, sy: int, grid: tuple[int, int], rng: random.Random, biome: str) -> TileMap:
    """A screen with a border, exits toward neighbours, dirt paths and scenery for its biome."""
    gw, gh = grid
    ground, edge, kinds, density = SCENERY.get(biome, SCENERY["meadow"])
    m = TileMap(SW, SH, ground)
    for x in range(SW):
        m[x, 0] = m[x, SH - 1] = edge
    for y in range(SH):
        m[0, y] = m[SW - 1, y] = edge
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
    names, weights = zip(*kinds)
    for _ in range(density):
        bx, by = rng.randrange(2, SW - 2), rng.randrange(2, SH - 2)
        kind = rng.choices(names, weights=weights)[0]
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
    if biome == "marsh":                       # stagnant pools ringed with bog
        for _ in range(3):
            px, py = rng.randrange(6, SW - 6), rng.randrange(3, SH - 3)
            for y in range(1, SH - 1):
                for x in range(1, SW - 1):
                    d = ((x - px) / 5) ** 2 + ((y - py) / 2.2) ** 2
                    if d < 1:
                        m[x, y] = "water" if d < 0.35 else "bog"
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
             ("grass", "tall_grass", "flowers", "floor", "sand", "path", "graveyard", "ash", "chapel_floor",
              "bog", "reeds")
             and all(p.manhattan(a) >= min_gap for a in avoid) and area.entity_at(p) is None]
    rng.shuffle(cells)
    return cells


def _monster(pos, tier: str, rng: random.Random) -> Entity:
    look = {
        "meadow": [("Slime", "o", "#ff9a5a"), ("Goblin", "g", "#8fd06a"), ("Bat", "w", "#c08aff")],
        "fields": [("Slime", "o", "#ff9a5a"), ("Slime", "o", "#ff9a5a"), ("Bat", "w", "#c08aff")],
        "forest": [("Goblin", "g", "#8fd06a"), ("Spore Cap", "f", "#d0a0ff"), ("Shaman", "G", "#6fd0b0")],
        "graves": [("Shade", "S", "#9a88e8"), ("Shade", "S", "#9a88e8"), ("Skeleton", "z", "#e8e0d4"),
                   ("Wraith", "W", "#7a6ab0")],
        "marsh": [("Slime", "o", "#ff9a5a"), ("Spore Cap", "f", "#d0a0ff"), ("Bat", "w", "#c08aff")],
        "deep1": [("Skeleton", "z", "#e8e0d4"), ("Bats", "w", "#c08aff"), ("Wisp", "*", "#ffe14a"),
                  ("Ogre", "O", "#c08a4a"), ("Shade", "S", "#9a88e8"), ("Wraith", "W", "#7a6ab0")],
        "deep2": [("Skeletons", "z", "#e8e0d4"), ("Wisps", "*", "#ffe14a"), ("Ogre", "O", "#c08a4a"),
                  ("Abomination", "A", "#a8c070"), ("Shades", "S", "#9a88e8")],
    }[tier]
    name, glyph, color = rng.choice(look)
    brain: Brain = Chase(sight=5 if tier in ("meadow",) else 7, fakeout=0.25,
                         interval=rng.uniform(0.38, 0.6)) if rng.random() < 0.75 else Wander()
    return Entity(name, glyph, color, Vec(*pos), "monster", brain=brain, tier=tier)


def _near(area: Area, target: Vec, avoid: list[Vec] | None = None) -> Vec:
    """The reachable open cell closest to ``target`` (for placing people and foes)."""
    reach = area.map.flood(Vec(SW // 2, SH // 2))
    ok = ("grass", "tall_grass", "flowers", "sand", "path", "graveyard", "ash", "chapel_floor", "bog", "reeds",
          "crops")
    cells = [p for p in reach if area.map.key(*p) in ok and area.entity_at(p) is None
             and all(p != a for a in (avoid or []))]
    return min(cells, key=lambda p: (p.x - target.x) ** 2 + 2 * (p.y - target.y) ** 2)


def _cottage(m: TileMap, x: int, y: int, w: int = 7) -> Vec:
    """A cottage with a roof, a window and a door on its south wall; returns the doorstep."""
    for i in range(w):
        m[x + i, y] = "roof"
        m[x + i, y + 1] = "house"
        m[x + i, y + 2] = "house"
    m[x + 1, y + 1] = m[x + w - 2, y + 1] = "window"
    door = Vec(x + w // 2, y + 2)
    m[door] = "door"
    return door + Vec(0, 1)


def ashen_deep(seed: int = 7) -> World:
    """The demo adventure: a 3x3 overworld with seven people to help, a two-floor dungeon and a dragon."""
    rng = random.Random(seed)
    grid = (3, 3)
    biomes = {(0, 0): "lake", (1, 0): "meadow", (2, 0): "forest",
              (0, 1): "meadow", (1, 1): "meadow", (2, 1): "forest",
              (0, 2): "marsh", (1, 2): "hills", (2, 2): "scorch"}
    names = {(0, 0): "Mirror Lake", (1, 0): "North Fields", (2, 0): "Pinewood",
             (0, 1): "Hollow Graves", (1, 1): "Hearthstead", (2, 1): "Deepwood",
             (0, 2): "Gloam Marsh", (1, 2): "Ashen Foothills", (2, 2): "The Scorch"}
    tiers = {(0, 0): "meadow", (1, 0): "fields", (2, 0): "forest", (0, 1): "graves", (1, 1): "meadow",
             (2, 1): "forest", (0, 2): "marsh", (1, 2): "meadow", (2, 2): "forest"}
    areas: dict[str, Area] = {}
    for (sx, sy), biome in biomes.items():
        m = overworld_screen(sx, sy, grid, rng, biome)
        a = Area(f"ow:{sx},{sy}", names[(sx, sy)], m, kind="overworld", tier=tiers[(sx, sy)], screen=Vec(sx, sy))
        areas[a.key] = a
    cx, cy = SW // 2, SH // 2

    # --- Hearthstead (start): two cottages, a well, a garden and the campfire
    home = areas["ow:1,1"]
    hm = home.map
    hm.fill_rect(2, 1, SW - 4, SH - 2, "grass")
    for x in range(1, SW - 1):
        hm[x, cy] = "path"
    for y in range(1, SH - 1):
        hm[cx, y] = "path"
    bram_door = _cottage(hm, cx - 13, 2)
    mara_door = _cottage(hm, cx + 6, 2)
    for x in range(cx - 13, cx):
        hm[x, 6] = "path" if x == bram_door.x else hm.key(x, 6)
    hm[cx - 3, cy - 3] = "well"
    for x in range(cx - 14, cx - 4):
        hm[x, cy + 2] = hm[x, cy + 6] = "fence"
    hm.fill_rect(cx - 13, cy + 3, 8, 3, "flowers")
    hm[cx - 14, cy + 4] = hm[cx - 5, cy + 4] = "fence"
    hm[cx - 9, cy + 2] = "path"                           # garden gate
    hm.fill_rect(cx + 3, cy + 2, 7, 4, "grass")
    fire = Vec(cx + 6, cy + 3)
    hm[fire] = "campfire"
    home.safe.append(fire)
    sign = Vec(cx - 2, cy + 1)
    hm[sign] = "sign"
    home.signs[sign] = ("HEARTHSTEAD\n\nRest at the campfire to recover.\n"
                        "Talk to the villagers: they need help (J shows your quests).\n"
                        "Mara sells remedies; Orla's forge is out in the foothills.\n"
                        "The Ashen Deep lies beyond the foothills to the south-east.")
    home.entities.append(npc(bram_door + Vec(0, 1), "Old Bram", quest="lantern", portrait="bram",
                             color="#e8e0d4", gift="potion"))
    home.entities.append(npc(mara_door + Vec(0, 1), "Mara", quest="spores", portrait="mara", color="#7ee06a",
                             shop="remedies"))
    home.entities.append(npc(Vec(SW - 4, cy - 1), "Sir Aldric", quest="bones", portrait="aldric",
                             color="#b0bccc"))                       # guarding the east road
    start = Vec(cx + 3, cy + 1)

    # --- North Fields: Tobin's wheat, fenced top and bottom
    north = areas["ow:1,0"]
    nm = north.map
    for x in range(cx + 2, SW - 3):
        for y in range(cy - 4, cy + 3):
            if nm.key(x, y) != "path":
                nm[x, y] = "crops"
        nm[x, cy - 5] = "fence"
        nm[x, cy + 3] = "fence"
    north.entities.append(npc(_near(north, Vec(cx - 2, cy - 2)), "Tobin", quest="slimes", portrait="tobin",
                              color="#ffd24a"))

    # --- Mirror Lake: Wynn's hut on the shore
    lake = areas["ow:0,0"]
    wynn_at = _near(lake, Vec(cx + 6, cy + 5))
    lake.entities.append(npc(wynn_at, "Wynn", quest="marsh", portrait="wynn", color="#6fb8ff"))

    # --- Hollow Graves: rows of stones and a ruined chapel
    graves = areas["ow:0,1"]
    gm = graves.map
    gm.fill_rect(4, 2, 16, 12, "graveyard")
    for y in range(3, 13, 2):
        for x in range(5, 19, 3):
            gm[x, y] = "grave"
    for x in range(28, 40):
        gm[x, 2] = gm[x, 7] = "ruin"
    for y in range(2, 8):
        gm[28, y] = gm[39, y] = "ruin"
    gm.fill_rect(29, 3, 10, 4, "chapel_floor")
    gm[33, 7] = gm[34, 7] = "chapel_floor"                 # the broken doorway
    for x, y in ((30, 2), (36, 2), (39, 4), (28, 5)):
        gm[x, y] = "graveyard"                              # gaps where the wall fell
    graves.entities.append(npc(Vec(33, 4), "Sister Elwen", quest="shades", portrait="elwen", color="#fff2b0"))

    # --- Gloam Marsh: the Bog Abomination
    marsh = areas["ow:0,2"]
    marsh.entities.append(elite(_near(marsh, Vec(8, SH - 4)), "Bog Abomination", "A", "#a8c070",
                                ["slime", "abomination", "slime"], "marsh", scale=1.35))

    # --- Pinewood: Ranger Hask, and Warchief Grub's camp in a clearing
    pine = areas["ow:2,0"]
    pine.map.fill_rect(cx + 8, cy + 1, 9, 5, "grass")
    pine.map[cx + 12, cy + 3] = "campfire"
    pine.entities.append(elite(Vec(cx + 10, cy + 3), "Warchief Grub", "G", "#ff6a4a",
                               ["goblin", "shaman", "goblin"], "forest", scale=1.0))
    pine.entities.append(npc(_near(pine, Vec(cx - 4, cy + 2)), "Ranger Hask", quest="warband", portrait="hask",
                             color="#8fd06a"))

    # --- Ashen Foothills: Orla's forge camp
    hills = areas["ow:1,2"]
    hills.map.fill_rect(cx + 4, cy + 1, 7, 4, "ash")
    hills.map[cx + 7, cy + 2] = "anvil"
    forge_fire = Vec(cx + 9, cy + 3)
    hills.map[forge_fire] = "campfire"
    hills.safe.append(forge_fire)
    hills.entities.append(npc(Vec(cx + 6, cy + 3), "Orla", quest="forge", portrait="orla", color="#ff8c42",
                        shop="forge"))

    # --- treasures on the overworld
    lake.entities.append(chest(_open_cells(lake, rng, [Vec(cx, cy), wynn_at], 6)[0], "lantern"))
    pine.entities.append(chest(_open_cells(pine, rng, [Vec(cx, cy)], 5)[0], "iron_sword"))
    marsh.entities.append(chest(_open_cells(marsh, rng, [Vec(cx, cy)], 5)[0], "chain_mail"))
    north.entities.append(chest(_open_cells(north, rng, [Vec(cx, cy)], 5)[0], "ether", 2))
    graves.entities.append(chest(_open_cells(graves, rng, [Vec(cx, cy)], 5)[0], "oak_staff"))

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

    # --- wandering monsters on the overworld (none in the village)
    for key, a in areas.items():
        if key == "ow:1,1":
            continue
        n = {"meadow": 2, "fields": 3, "graves": 3, "marsh": 2}.get(a.tier, 3)
        people = [e.pos for e in a.entities]
        for pos in _open_cells(a, rng, [Vec(cx, cy), Vec(cx, 1), Vec(1, cy), Vec(SW - 2, cy), Vec(cx, SH - 2),
                                        *people], 4)[:n]:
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

    # --- Ashen Deep, floor 2 (the dragon's hall)
    d2 = bsp_dungeon(52, 24, rng, min_leaf=9, max_depth=3)
    f2 = Area("deep2", "Ashen Deep · B2", d2.map, kind="dungeon", dark=True, tier="deep2")
    f2.map[d2.start] = "stairs_up"
    boss_room = d2.room_at(d2.exit) or d2.rooms[-1]
    f2.map.fill_rect(boss_room.x, boss_room.y, boss_room.w, boss_room.h, "rubble")
    corners = [Vec(x, y) for x in (boss_room.x, boss_room.x + boss_room.w - 1)
               for y in (boss_room.y, boss_room.y + boss_room.h - 1)]
    _place_if_connected(f2.map, [c for c in corners if c != d2.exit], "lava", d2.start)
    f2.entities.append(Entity("Ashmaw", "D", "#ff5a2a", d2.exit, "boss",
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
    _add_vault(world, seed)
    _add_mine(world, seed)
    return world


def _add_vault(world: World, seed: int) -> None:
    """The Drowned Vault: a hand-made dungeon (``realm/maps/vault.json``) under Mirror Lake."""
    _add_builtin(world, "vault", "ow:0,0", random.Random(seed * 7919 + 17),
                 "THE DROWNED VAULT\n\nThe old lake-folk sealed their treasures below.\nIt is dark down there, and wet.")


def _add_mine(world: World, seed: int) -> None:
    """The Ember Mine: a hand-made dungeon (``realm/maps/mine.json``) in the Ashen Foothills, with
    Hollis's waystation (an inn) and Pip the peddler at the top of it."""
    _add_builtin(world, "mine", "ow:1,2", random.Random(seed * 7919 + 29),
                 "THE EMBER MINE\n\nThe miners are gone. The waystation is not:\na bed, a hot meal, "
                 "and Pip's pack of odds and ends.")


def _add_builtin(world: World, name: str, where: str, rng: random.Random, sign_text: str) -> None:
    """Link a map that ships with hearthglyph into the world, through a cave somewhere open in
    area ``where``, with a sign beside it. Each map has its own random stream, so adding one
    changes nothing else about the world."""
    from .maps import builtin, map_to_area
    area, start = map_to_area(builtin(name))
    world.areas[area.key] = area
    over = world.areas[where]
    cx, cy = SW // 2, SH // 2
    avoid = [e.pos for e in over.entities] + [Vec(cx, cy), Vec(cx, 1), Vec(1, cy), Vec(SW - 2, cy), Vec(cx, SH - 2)]
    for spot in _open_cells(over, rng, avoid, 5):
        over.map[spot] = "cave"
        sign = next((spot + d for d in (Vec(1, 0), Vec(-1, 0), Vec(0, 1)) if over.map.key(*(spot + d)) in
                     ("grass", "tall_grass", "flowers", "sand") and over.entity_at(spot + d) is None), None)
        if sign is not None and _place_if_connected(over.map, [sign], "sign", Vec(cx, cy)):
            over.signs[sign] = sign_text
        world.link((where, spot), (area.key, start))
        return
