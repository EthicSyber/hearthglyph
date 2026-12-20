"""Places: names that sound like they belong together, overworlds with towns and roads, and
towns laid out street by street. Everything is seeded.

- :class:`Names` learns how a set of example names is spelt (a Markov chain over letters) and
  makes new ones in the same style; :data:`NAME_STYLES` has a few to start from;
- :func:`overworld` makes land (:func:`~hearthglyph.engine.generate.terrain`), settles towns
  on good ground away from each other, names them, and joins them with roads that go round
  mountains and over the shortest bridges;
- :func:`town` lays out a town: a market square, streets, and buildings with doors onto the
  street, each with a job (an inn, a smithy, a temple, homes) and a name for the ones with signs.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Iterable

from ..errors import HearthValueError
from .generate import Map, Room, terrain
from .paths import Grid, astar

# ---------------------------------------------------------------------- names
#: Example names in a few styles, for :class:`Names`.
NAME_STYLES: dict[str, tuple[str, ...]] = {
    "towns": ("Ashford", "Brackenridge", "Coldwater", "Dunmere", "Elmstead", "Fernhollow", "Greywick",
              "Harrowgate", "Ironbridge", "Kettlewell", "Larkspur", "Marrowby", "Netherfield", "Oakhurst",
              "Pellbrook", "Ravensholm", "Saltmarsh", "Thornbury", "Underhill", "Westmoor", "Wickham", "Yarrowby",
              "Ambleside", "Barrowford", "Cinderford", "Dovecote", "Emberley", "Foxley", "Glenmorrow", "Hollins",
              "Kingsbarrow", "Lowfield", "Millbrook", "Northam", "Stonehaven", "Thistlewood", "Whitby", "Ashcombe"),
    "people": ("Ada", "Alder", "Bram", "Brenna", "Cass", "Corin", "Dara", "Edda", "Elric", "Fenna", "Garrick",
               "Greta", "Hal", "Hollis", "Ida", "Jory", "Kestrel", "Lena", "Lorin", "Maren", "Milo", "Nell",
               "Orin", "Perrin", "Pip", "Quill", "Rowan", "Sable", "Tamsin", "Tobin", "Una", "Wren", "Ysolde",
               "Bryn", "Cora", "Daven", "Esme", "Finch", "Gwen", "Isolde", "Jasper", "Linnea", "Merrick", "Odette"),
    "dwarves": ("Bofrin", "Dagna", "Durgan", "Grundi", "Hrolda", "Kazrik", "Thorgar", "Brunhild", "Gimra",
                "Dvalin", "Orsk", "Tharkun", "Brokka", "Hildur", "Norri", "Skaldi", "Vornak", "Gudrik", "Ragna",
                "Thrain", "Kildra", "Morgrim", "Bardin", "Ulfra"),
    "elves": ("Aelindra", "Caelith", "Elorien", "Faelar", "Ilythra", "Lethariel", "Mirael", "Naerith", "Sylvaris",
              "Thalion", "Vaelora", "Yllarin", "Aerendil", "Celebris", "Elowyn", "Galathil", "Isilme", "Lirael",
              "Nimloth", "Raelith", "Sirelle", "Tauriel", "Vanyth", "Ithildin"),
    "beasts": ("Grashk", "Vrokk", "Snagga", "Thrugg", "Gnarlak", "Skrit", "Mogrul", "Zagnak", "Brugga", "Kruk",
               "Ratchit", "Nagrob", "Gorza", "Urzak", "Drekka", "Shazzik", "Muglug", "Brakka", "Grimnak", "Skulk"),
}


class Names:
    """Makes names in the style of ``examples``: each next letter is picked by how often it
    follows the last ``order`` letters there.

    :param order: letters remembered (2: looser and stranger, 3: close to the examples)
    :param shortest: names shorter than this are thrown back; ``longest`` likewise
    :param new: never hand back one of the examples
    """

    def __init__(self, examples: Iterable[str], order: int = 3, shortest: int = 4, longest: int = 12, new: bool = True):
        self.examples = [e.strip() for e in examples if e.strip()]
        if len(self.examples) < 3:
            raise HearthValueError("names need at least three examples")
        if order < 1:
            raise HearthValueError("order is 1 or more", value=order)
        self.order, self.shortest, self.longest, self.new = order, shortest, longest, new
        self.known = {e.lower() for e in self.examples}
        self.chain: dict[str, dict[str, int]] = {}
        for e in self.examples:
            word = "^" * order + e.lower() + "$"
            for i in range(len(word) - order):
                after = self.chain.setdefault(word[i:i + order], {})
                after[word[i + order]] = after.get(word[i + order], 0) + 1

    @classmethod
    def style(cls, name: str, **kw) -> "Names":
        """Names in one of :data:`NAME_STYLES`."""
        if name not in NAME_STYLES:
            raise HearthValueError(f"no name style {name!r}", hint="styles: " + ", ".join(NAME_STYLES))
        return cls(NAME_STYLES[name], **kw)

    def make(self, rng: "random.Random | int | None" = None, tries: int = 200) -> str:
        """One new name (capitalised)."""
        rng = rng if isinstance(rng, random.Random) else random.Random(rng)
        for _ in range(tries):
            out, key = "", "^" * self.order
            while len(out) <= self.longest:
                after = self.chain.get(key)
                if not after:
                    break
                letters = sorted(after)
                ch = rng.choices(letters, [after[c] for c in letters])[0]
                if ch == "$":
                    break
                out += ch
                key = key[1:] + ch
            if self.shortest <= len(out) <= self.longest and not (self.new and self._copied(out)):
                return out[:1].upper() + out[1:]
        return rng.choice(self.examples)

    def _copied(self, name: str) -> bool:
        """An example, or one cut short by a letter or two (*Coldwate*)."""
        return name in self.known or any(k.startswith(name) and len(k) - len(name) <= 2 for k in self.known)

    def many(self, n: int, rng: "random.Random | int | None" = None) -> list[str]:
        """``n`` different names, no two starting with the same five letters (fewer if the
        style can't make that many)."""
        rng = rng if isinstance(rng, random.Random) else random.Random(rng)
        out: list[str] = []
        starts: set[str] = set()
        for _ in range(n * 20):
            if len(out) >= n:
                break
            name = self.make(rng)
            if name[:5].lower() not in starts:
                out.append(name)
                starts.add(name[:5].lower())
        return out


#: Words for inn and shop signs.
SIGN_WORDS = (("Sleepy", "Golden", "Crooked", "Merry", "Rusty", "Silver", "Laughing", "Drowned", "Lucky", "Old",
               "Copper", "Wandering", "Red", "Quiet", "Hollow", "Bright"),
              ("Lantern", "Kettle", "Fox", "Anvil", "Goose", "Barrel", "Crown", "Hearth", "Lamb", "Stag", "Moth",
               "Wheel", "Bell", "Pike", "Oak", "Ember"))


def sign_name(rng: "random.Random | int | None" = None) -> str:
    """A name for a sign: *The Crooked Kettle*."""
    rng = rng if isinstance(rng, random.Random) else random.Random(rng)
    return f"The {rng.choice(SIGN_WORDS[0])} {rng.choice(SIGN_WORDS[1])}"


# ------------------------------------------------------------------ overworld
TOWN, CITY, ROAD, BRIDGE = "o", "O", "=", "H"
#: How hard each kind of land is to build a road over (missing: can't).
ROAD_COSTS = {".": 1.0, ":": 1.2, "T": 2.5, "n": 3.0, "^": 9.0, "-": 14.0, "=": 0.3, "H": 0.3, "o": 0.3, "O": 0.3}
SETTLE = ".:Tn"          # land a town can stand on


@dataclass
class Settlement:
    """A town on the overworld: its name, where it is, and how big (1 a village, 2 a town, 3 the
    city); ``seed`` lays it out with :func:`town`."""
    name: str
    at: tuple[int, int]
    size: int = 1
    seed: int = 0

    @property
    def kind(self) -> str:
        return ("village", "town", "city")[max(1, min(self.size, 3)) - 1]


@dataclass
class World:
    """An overworld: the land as a :class:`~hearthglyph.engine.generate.Map` with towns and
    roads drawn in, the towns, and the roads as lists of cells."""
    map: Map
    towns: list[Settlement]
    roads: list[list[tuple[int, int]]] = field(default_factory=list)

    def town_at(self, x: int, y: int, near: int = 0) -> Settlement | None:
        for t in self.towns:
            if abs(t.at[0] - x) <= near and abs(t.at[1] - y) <= near:
                return t
        return None


def overworld(width: int = 80, height: int = 30, seed: int = 0, towns: int = 7, spacing: int = 8,
              names: "Names | str" = "towns", island: float = 0.7, scale: float = 16.0) -> World:
    """Land with ``towns`` towns (fewer if there isn't room ``spacing`` apart), named in the
    ``names`` style, joined by roads (each town to its nearest, so all are reachable over land
    and bridges). Towns are ``o`` (``O`` for the biggest), roads ``=``, bridges ``H``."""
    if towns < 0:
        raise HearthValueError("towns is 0 or more", value=towns)
    rng = random.Random(seed)
    land = terrain(width, height, seed, scale=scale, island=island)
    rows = land.rows
    good = [(x, y) for y in range(2, height - 2) for x in range(2, width - 2) if rows[y][x] in SETTLE
            and sum(rows[y + dy][x + dx] in SETTLE for dx in (-1, 0, 1) for dy in (-1, 0, 1)) >= 7]
    rng.shuffle(good)
    good.sort(key=lambda c: rows[c[1]][c[0]] != ".")           # grassland first, the rest after
    spots: list[tuple[int, int]] = []
    for c in good:
        if len(spots) >= towns:
            break
        if all(abs(c[0] - s[0]) + abs(c[1] - s[1]) >= spacing for s in spots):
            spots.append(c)
    namer = names if isinstance(names, Names) else Names.style(names)
    picked = namer.many(len(spots), rng)
    places = [Settlement(picked[i] if i < len(picked) else f"Town {i + 1}", at, 0, rng.randrange(1 << 30))
              for i, at in enumerate(spots)]
    m = Map(list(rows), seed, "overworld")
    roads: list[list[tuple[int, int]]] = []
    if len(places) > 1:                                       # Prim's tree over road costs
        joined = [places[0]]
        rest = places[1:]
        while rest:
            best = None
            for a in joined:
                for b in rest:
                    d = abs(a.at[0] - b.at[0]) + abs(a.at[1] - b.at[1])
                    if best is None or d < best[0]:
                        best = (d, a, b)
            _, a, b = best
            grid = Grid.from_rows(m.rows, walls="~", costs=ROAD_COSTS)
            way = astar(grid, a.at, b.at)
            if way:
                roads.append(way)
                for x, y in way:
                    ch = m.at(x, y)
                    if ch not in (TOWN, CITY):
                        m.put(x, y, BRIDGE if ch in "-~" else ROAD)
                a.size += 1
                b.size += 1
            joined.append(b)
            rest.remove(b)
    biggest = max(places, key=lambda t: (t.size, -places.index(t)), default=None)
    for t in places:                     # roads met: one a village, two or more a town
        t.size = 1 if t.size <= 1 else 2
        if t is biggest and len(places) > 2:
            t.size = 3
        m.put(*t.at, CITY if t.size == 3 else TOWN)
    return World(m, places, roads)


# ----------------------------------------------------------------------- towns
WALL, FLOOR, DOOR, STREET, GRASS, SQUARE, WELL = "#", ".", "+", ":", '"', ",", "o"

#: Jobs for a town's buildings, in the order they're handed out (the rest are homes).
TRADES = ("inn", "smithy", "shop", "temple", "bakery", "stables", "guild")
SIGNED = ("inn", "shop", "bakery", "guild")


@dataclass
class Building:
    """A building in a town: what it's for, its name (signs and people's homes), its walls
    as a room (outer edge), and its door."""
    kind: str
    name: str
    room: Room
    door: tuple[int, int]

    @property
    def inside(self) -> list[tuple[int, int]]:
        r = self.room
        return [(x, y) for y in range(r.y + 1, r.y + r.h - 1) for x in range(r.x + 1, r.x + r.w - 1)]


@dataclass
class Town:
    """A town laid out: its rows, buildings, the market square, and where you come in."""
    name: str
    map: Map
    buildings: list[Building]
    square: Room
    gate: tuple[int, int]

    def find(self, kind: str) -> list[Building]:
        return [b for b in self.buildings if b.kind == kind]


def town(name: str = "", seed: int = 0, size: int = 2, width: int | None = None, height: int | None = None,
         people: "Names | str" = "people") -> Town:
    """A town: a square in the middle with a well, two streets crossing there (more for bigger
    towns), and buildings along them, each with its door onto a street.

    :param size: 1 a village, 2 a town, 3 a city (more streets and buildings)
    """
    if size not in (1, 2, 3):
        raise HearthValueError("size is 1, 2 or 3", value=size)
    rng = random.Random(seed)
    w = width or (36, 52, 70)[size - 1]
    h = height or (18, 24, 30)[size - 1]
    if w < 20 or h < 12:
        raise HearthValueError("a town needs at least 20 × 12", value=(w, h))
    g = [[GRASS] * w for _ in range(h)]
    cx, cy = w // 2, h // 2
    sq = Room(cx - 4 - size, cy - 2 - size // 2, 9 + 2 * size, 5 + size)
    streets: list[tuple[str, int]] = [("row", cy), ("col", cx)]
    if size >= 2:
        streets.append(("row", max(3, cy - rng.randint(6, 8))))
        streets.append(("col", rng.choice((max(4, cx - rng.randint(12, 16)), min(w - 5, cx + rng.randint(12, 16))))))
    if size >= 3:
        streets.append(("row", min(h - 4, cy + rng.randint(6, 8))))
        other = streets[3][1]                              # the third street goes the other side
        streets.append(("col", max(4, cx - rng.randint(18, 24)) if other > cx else min(w - 5, cx + rng.randint(18, 24))))
    for kind, at in streets:
        if kind == "row":
            for x in range(w):
                g[at][x] = STREET
        else:
            for y in range(h):
                g[y][at] = STREET
    for x, y in sq.cells():
        g[y][x] = SQUARE
    g[cy][cx] = WELL
    taken = [[c != GRASS for c in row] for row in g]
    rooms: list[tuple[Room, tuple[int, int]]] = []
    near = _distance(g)                                   # build along the streets first
    spots = [(x, y) for y in range(1, h - 1) for x in range(1, w - 1) if g[y][x] == GRASS]
    rng.shuffle(spots)
    spots.sort(key=lambda c: near[c[1]][c[0]])
    for x, y in spots:
        if taken[y][x]:
            continue
        bw, bh = rng.randint(5, 8), rng.randint(4, 5)
        for r in (Room(x, y, bw, bh), Room(x - bw + 1, y, bw, bh), Room(x, y - bh + 1, bw, bh),
                  Room(x - bw + 1, y - bh + 1, bw, bh)):          # the spot as each corner
            if r.x < 1 or r.y < 1 or r.x + r.w > w - 1 or r.y + r.h > h - 1:
                continue
            # keep a gap of grass round every building (a street or the square may run beside it)
            if any(taken[yy][xx] for yy in range(r.y - 1, r.y + r.h + 1) for xx in range(r.x - 1, r.x + r.w + 1)
                   if 0 <= xx < w and 0 <= yy < h and not (g[yy][xx] in (STREET, SQUARE) and not r.contains(xx, yy))):
                continue
            door = _door_to_street(g, r)
            if door is not None:
                break
        else:
            continue
        rooms.append((r, door))
        for xx, yy in r.cells():
            taken[yy][xx] = True
        for yy in range(max(0, r.y - 3), min(h, r.y + r.h + 3)):       # its path to the street
            for xx in range(max(0, r.x - 3), min(w, r.x + r.w + 3)):
                if g[yy][xx] == STREET:
                    taken[yy][xx] = True
    rng.shuffle(rooms)
    rooms.sort(key=lambda rd: abs(rd[0].centre[0] - cx) + abs(rd[0].centre[1] - cy))   # trades near the square
    namer = people if isinstance(people, Names) else Names.style(people)
    folk = namer.many(len(rooms), rng)
    if len(folk) < len(rooms):                                      # a looser chain makes more
        folk += [n for n in Names(namer.examples, 2, namer.shortest, namer.longest).many(len(rooms) * 2, rng)
                 if n not in folk][:len(rooms) - len(folk)]
    buildings = []
    for i, (r, door) in enumerate(rooms):
        kind = TRADES[i] if i < len(TRADES) and i < len(rooms) - max(1, len(rooms) // 3) else "home"
        if kind in SIGNED:
            label = sign_name(rng)
        elif kind == "home":
            label = f"{folk[i % len(folk)] if folk else 'Someone'}'s house"
        else:
            label = f"the {kind}"
        for x, y in r.cells():
            edge = x in (r.x, r.x + r.w - 1) or y in (r.y, r.y + r.h - 1)
            g[y][x] = WALL if edge else FLOOR
        g[door[1]][door[0]] = DOOR
        buildings.append(Building(kind, label, r, door))
    gate = (0, cy)
    m = Map(["".join(row) for row in g], seed, "town", [b.room for b in buildings], gate, (w - 1, cy))
    return Town(name or Names.style("towns").make(rng), m, buildings, sq, gate)


def _distance(g: list[list[str]]) -> list[list[int]]:
    """Steps from each cell to the nearest street or square."""
    from collections import deque
    h, w = len(g), len(g[0])
    d = [[10 ** 6] * w for _ in range(h)]
    q = deque()
    for y in range(h):
        for x in range(w):
            if g[y][x] in (STREET, SQUARE):
                d[y][x] = 0
                q.append((x, y))
    while q:
        x, y = q.popleft()
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if 0 <= nx < w and 0 <= ny < h and d[ny][nx] > d[y][x] + 1:
                d[ny][nx] = d[y][x] + 1
                q.append((nx, ny))
    return d


def _door_to_street(g: list[list[str]], r: Room) -> tuple[int, int] | None:
    """A door in the middle third of a wall that faces a street within two cells."""
    h, w = len(g), len(g[0])
    best = None
    for side, cells, step in (("top", [(x, r.y) for x in range(r.x + 1, r.x + r.w - 1)], (0, -1)),
                              ("bottom", [(x, r.y + r.h - 1) for x in range(r.x + 1, r.x + r.w - 1)], (0, 1)),
                              ("left", [(r.x, y) for y in range(r.y + 1, r.y + r.h - 1)], (-1, 0)),
                              ("right", [(r.x + r.w - 1, y) for y in range(r.y + 1, r.y + r.h - 1)], (1, 0))):
        for x, y in cells:
            for n in (1, 2):
                sx, sy = x + step[0] * n, y + step[1] * n
                if 0 <= sx < w and 0 <= sy < h and g[sy][sx] in (STREET, SQUARE):
                    middle = abs((x - r.x) - r.w // 2) + abs((y - r.y) - r.h // 2)
                    if best is None or (n, middle) < best[0]:
                        best = ((n, middle), (x, y), (sx, sy), step)
                    break
    if best is None:
        return None
    _, door, street, step = best
    x, y = door[0] + step[0], door[1] + step[1]           # a path from the door to the street
    while (x, y) != street:
        if g[y][x] == GRASS:
            g[y][x] = STREET
        x, y = x + step[0], y + step[1]
    return door


__all__ = ["BRIDGE", "Building", "CITY", "NAME_STYLES", "Names", "ROAD", "ROAD_COSTS", "SIGN_WORDS", "SIGNED",
           "Settlement", "TOWN", "TRADES", "Town", "World", "overworld", "sign_name", "town"]
