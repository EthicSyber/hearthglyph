"""Procedural generation: dungeons, caves, terrain and maps learned from an example, all seeded.

Every generator returns a :class:`Map`: text rows, one character a cell, plus what it made
(rooms, regions, a start and an exit) and the seed that made it. The same seed always makes
the same map, so a seed can be shared, and a map can go straight into anything that reads text
rows (the platformer's levels, the dungeon builder, :class:`~hearthglyph.engine.paths.Grid`).

- :func:`rooms` cuts the space in two again and again (a BSP tree), puts a room in each piece
  and joins the pieces with corridors, so every room can be reached;
- :func:`caves` grows caves from noise by a cellular automaton, keeps the biggest (or joins
  them all with tunnels);
- :func:`terrain` makes land from fractal noise: height and moisture give deep water, shallows,
  sand, grass, forest, hills, mountains and snow;
- :func:`learn` / :func:`wfc` (wave function collapse) learns which characters sit next to
  which from a small example drawing and makes as much more as you like that follows the same
  rules.

:func:`place` scatters things on floor cells, :func:`ends` puts a start and an exit far apart,
and :func:`regions` finds the separate open areas. ``hearthglyph genlab`` tunes them all with a
seed you can flip.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Iterable, Sequence

from ..errors import HearthValueError

WALL, FLOOR, DOOR, CORRIDOR = "#", ".", "+", ","


@dataclass
class Room:
    """A rectangle of floor: its top-left cell and size."""
    x: int
    y: int
    w: int
    h: int

    @property
    def centre(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def cells(self) -> list[tuple[int, int]]:
        return [(x, y) for y in range(self.y, self.y + self.h) for x in range(self.x, self.x + self.w)]

    def contains(self, x: int, y: int) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h


@dataclass
class Map:
    """What a generator made: ``rows`` of text, and what it knows about them."""
    rows: list[str]
    seed: int
    kind: str
    rooms: list[Room] = field(default_factory=list)
    start: tuple[int, int] | None = None
    exit: tuple[int, int] | None = None

    @property
    def width(self) -> int:
        return len(self.rows[0]) if self.rows else 0

    @property
    def height(self) -> int:
        return len(self.rows)

    def at(self, x: int, y: int) -> str:
        return self.rows[y][x] if 0 <= y < self.height and 0 <= x < self.width else WALL

    def text(self) -> str:
        return "\n".join(self.rows)

    def count(self, chars: str) -> int:
        """How many cells are one of ``chars``."""
        return sum(r.count(c) for r in self.rows for c in set(chars))

    def put(self, x: int, y: int, ch: str) -> None:
        row = self.rows[y]
        self.rows[y] = row[:x] + ch + row[x + 1:]


def _grid(w: int, h: int, ch: str = WALL) -> list[list[str]]:
    return [[ch] * w for _ in range(h)]


def _rows(g: list[list[str]]) -> list[str]:
    return ["".join(r) for r in g]


def _check(width: int, height: int, least: int = 5) -> None:
    if width < least or height < least:
        raise HearthValueError(f"a map needs to be at least {least} × {least}", value=(width, height))
    if width * height > 1_000_000:
        raise HearthValueError("a map that big would take too long to make", value=(width, height))


# ------------------------------------------------------------------- rooms (BSP)
def rooms(width: int, height: int, seed: int = 0, smallest: int = 4, largest: int = 12, split: int = 8,
          bent: float = 0.5, doors: float = 0.6, loops: float = 0.1) -> Map:
    """Rooms and corridors.

    :param smallest: a room's least width and height; ``largest`` its most
    :param split: a piece smaller than this across is not cut again
    :param bent: the chance a corridor turns a corner the other way round (0: always across
        first)
    :param doors: the chance a corridor meeting a room gets a door ``+``
    :param loops: the chance of an extra corridor between neighbouring rooms (more ways round)
    """
    _check(width, height, 8)
    if not 3 <= smallest <= largest:
        raise HearthValueError("rooms need 3 ≤ smallest ≤ largest", value=(smallest, largest))
    rng = random.Random(seed)
    g = _grid(width, height)
    made: list[Room] = []

    def cut(x: int, y: int, w: int, h: int) -> list[Room]:
        """Rooms in this piece (joined up), from a BSP split."""
        wide, tall = w >= max(split, smallest + 2) * 2, h >= max(split, smallest + 2) * 2
        if (wide or tall) and (w * h > (largest + 2) ** 2 or rng.random() < 0.75):
            across = wide and (not tall or w > h * 1.25 or (w >= h * 0.8 and rng.random() < 0.5))
            if across:
                at = rng.randint(w * 2 // 5, w * 3 // 5)
                a, b = cut(x, y, at, h), cut(x + at, y, w - at, h)
            else:
                at = rng.randint(h * 2 // 5, h * 3 // 5)
                a, b = cut(x, y, w, at), cut(x, y + at, w, h - at)
            if a and b:
                _join(g, rng.choice(a), rng.choice(b), rng, bent)
            return a + b
        rw = rng.randint(min(smallest, w - 2), max(min(smallest, w - 2), min(largest, w - 2)))
        rh = rng.randint(min(smallest, h - 2), max(min(smallest, h - 2), min(largest, h - 2)))
        if rw < 3 or rh < 3:
            return []
        rx, ry = x + 1 + rng.randint(0, w - 2 - rw), y + 1 + rng.randint(0, h - 2 - rh)
        room = Room(rx, ry, rw, rh)
        for cx, cy in room.cells():
            g[cy][cx] = FLOOR
        made.append(room)
        return [room]
    cut(0, 0, width, height)
    for i, a in enumerate(made):                           # a few extra ways round
        for b in made[i + 1:]:
            if rng.random() < loops and abs(a.centre[0] - b.centre[0]) + abs(a.centre[1] - b.centre[1]) < largest * 3:
                _join(g, a, b, rng, bent)
    if doors:
        _doors(g, made, rng, doors)
    m = Map(_rows(g), seed, "rooms", made)
    ends(m)
    return m


def _join(g, a: Room, b: Room, rng: random.Random, bent: float) -> None:
    """An L-shaped corridor from somewhere in ``a`` to somewhere in ``b``."""
    (x1, y1), (x2, y2) = a.centre, b.centre
    if rng.random() < bent:
        path = [(x, y1) for x in _span(x1, x2)] + [(x2, y) for y in _span(y1, y2)]
    else:
        path = [(x1, y) for y in _span(y1, y2)] + [(x, y2) for x in _span(x1, x2)]
    for x, y in path:
        if g[y][x] == WALL:
            g[y][x] = CORRIDOR


def _span(a: int, b: int) -> range:
    return range(a, b + 1) if a <= b else range(a, b - 1, -1)


def _doors(g, made: list[Room], rng: random.Random, chance: float) -> None:
    """Doors where a corridor meets a room's edge (inside the room's first row or column out)."""
    h, w = len(g), len(g[0])
    for r in made:
        edge = [(x, r.y - 1) for x in range(r.x, r.x + r.w)] + [(x, r.y + r.h) for x in range(r.x, r.x + r.w)] + \
               [(r.x - 1, y) for y in range(r.y, r.y + r.h)] + [(r.x + r.w, y) for y in range(r.y, r.y + r.h)]
        for x, y in edge:
            if 0 <= x < w and 0 <= y < h and g[y][x] == CORRIDOR and rng.random() < chance:
                vertical = y in (r.y - 1, r.y + r.h)        # a door in a top or bottom wall
                sides = ((x - 1, y), (x + 1, y)) if vertical else ((x, y - 1), (x, y + 1))
                if all(0 <= sx < w and 0 <= sy < h and g[sy][sx] == WALL for sx, sy in sides):
                    g[y][x] = DOOR


# ------------------------------------------------------------------- caves (CA)
def caves(width: int, height: int, seed: int = 0, fill: float = 0.45, steps: int = 5, birth: int = 5,
          survive: int = 4, keep: str = "largest", smallest: int = 12) -> Map:
    """Caves grown by a cellular automaton: random rock at ``fill``, then ``steps`` rounds where a
    cell becomes rock with at least ``birth`` rock neighbours (of 8) and stays rock with at least
    ``survive``.

    :param keep: ``"largest"`` keeps only the biggest cave, ``"join"`` digs tunnels between all
        of them (those under ``smallest`` cells are filled in), ``"all"`` keeps them as they are
    """
    _check(width, height)
    if keep not in ("largest", "join", "all"):
        raise HearthValueError("keep is largest, join or all", value=keep)
    if not 0 < fill < 1:
        raise HearthValueError("fill is between 0 and 1", value=fill)
    rng = random.Random(seed)
    rock = [[x in (0, width - 1) or y in (0, height - 1) or rng.random() < fill for x in range(width)]
            for y in range(height)]
    for _ in range(steps):
        nxt = [row[:] for row in rock]
        for y in range(1, height - 1):
            for x in range(1, width - 1):
                n = sum(rock[y + dy][x + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy)
                nxt[y][x] = n >= birth if not rock[y][x] else n >= survive
        rock = nxt
    g = [[WALL if r else FLOOR for r in row] for row in rock]
    parts = regions(_rows(g))
    if keep == "largest" and parts:
        for part in parts[1:]:                             # (biggest first)
            for x, y in part:
                g[y][x] = WALL
    elif keep == "join":
        big = [p for p in parts if len(p) >= smallest] or parts[:1]
        for part in parts[len(big):]:                      # (biggest first) the crumbs filled in
            for x, y in part:
                g[y][x] = WALL
        parts = big
        joined = [parts[0]] if parts else []
        for part in parts[1:]:                             # tunnel each to the nearest joined cave
            a = rng.choice(part)
            b = min((c for p in joined for c in p), key=lambda c: abs(c[0] - a[0]) + abs(c[1] - a[1]))
            _tunnel(g, a, b, rng)
            joined.append(part)
    m = Map(_rows(g), seed, "caves")
    ends(m)
    return m


def _tunnel(g, a: tuple[int, int], b: tuple[int, int], rng: random.Random) -> None:
    """A wandering tunnel from ``a`` to ``b``."""
    x, y = a
    h, w = len(g), len(g[0])
    while (x, y) != b:
        if rng.random() < 0.7:
            if x != b[0] and (y == b[1] or rng.random() < 0.5):
                x += 1 if b[0] > x else -1
            else:
                y += 1 if b[1] > y else -1
        elif rng.random() < 0.5:                           # a wander, one way at a time
            x = min(w - 2, max(1, x + rng.choice((-1, 1))))
        else:
            y = min(h - 2, max(1, y + rng.choice((-1, 1))))
        g[y][x] = FLOOR


# ------------------------------------------------------------------- noise terrain
def _hash(x: int, y: int, seed: int) -> float:
    n = (x * 374761393 + y * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    n = (n ^ (n >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFFFF) / 0xFFFFFF


def value_noise(x: float, y: float, seed: int = 0) -> float:
    """Smooth noise in 0..1 at any point (nearby points, nearby values)."""
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    sx, sy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = _hash(ix, iy, seed), _hash(ix + 1, iy, seed)
    c, d = _hash(ix, iy + 1, seed), _hash(ix + 1, iy + 1, seed)
    top, bottom = a + (b - a) * sx, c + (d - c) * sx
    return top + (bottom - top) * sy


def fractal(x: float, y: float, seed: int = 0, octaves: int = 4, roughness: float = 0.5) -> float:
    """Noise in 0..1 made of ``octaves`` layers, each twice as fine and ``roughness`` as strong."""
    total, amp, norm, f = 0.0, 1.0, 0.0, 1.0
    for i in range(octaves):
        total += value_noise(x * f, y * f, seed + i * 101) * amp
        norm += amp
        amp *= roughness
        f *= 2
    return total / norm


#: Land by height (to the next limit) and moisture: (limit, dry, wet).
BIOMES = ((0.30, "~", "~"), (0.38, "-", "-"), (0.42, ":", ":"), (0.60, ".", "T"), (0.72, "n", "T"),
          (0.84, "^", "^"), (1.01, "*", "*"))


def terrain(width: int, height: int, seed: int = 0, scale: float = 18.0, octaves: int = 5, roughness: float = 0.5,
            sea: float = 0.0, island: float = 0.0) -> Map:
    """Land from fractal noise: ``~`` deep water, ``-`` shallows, ``:`` sand, ``.`` grass, ``T``
    forest (where it's wet), ``n`` hills, ``^`` mountains, ``*`` snow.

    :param scale: cells across a broad feature (bigger: wider land and seas)
    :param sea: raises (or lowers, below 0) the water
    :param island: 0 to 1: how much the edges sink, for an island in the sea
    """
    _check(width, height)
    if scale <= 0:
        raise HearthValueError("scale is above 0", value=scale)
    out = []
    for y in range(height):
        row = []
        for x in range(width):
            h = fractal(x / scale, y / scale, seed, octaves, roughness) - sea
            if island:
                dx, dy = (x / max(1, width - 1)) * 2 - 1, (y / max(1, height - 1)) * 2 - 1
                h -= island * max(0.0, math.hypot(dx, dy) - 0.35) * 0.9
            wet = fractal(x / scale + 400, y / scale + 400, seed + 7, 3, 0.5)
            for limit, dry, damp in BIOMES:
                if h < limit:
                    row.append(damp if wet > 0.55 else dry)
                    break
        out.append("".join(row))
    return Map(out, seed, "terrain")


# --------------------------------------------------------- wave function collapse
@dataclass
class Rules:
    """What :func:`learn` found in an example: its ``n`` × ``n`` patterns, how often each is
    seen, and which may sit beside which (``fits[d][i]``: the patterns that can be one step in
    direction ``d`` from pattern ``i``, for right, down, left, up)."""
    n: int
    patterns: list[tuple[str, ...]]
    weights: list[int]
    fits: list[list[set[int]]]


_STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))


def learn(example: Sequence[str], n: int = 3, wrap: bool = True) -> Rules:
    """The patterns of an example drawing: every ``n`` × ``n`` window (wrapping round its edges
    if ``wrap``), how often each comes, and which overlap so they can sit side by side.

    :raises HearthValueError: the example's rows differ in length, or it's smaller than ``n``
    """
    rows = [r for r in example if r]
    if not rows or len({len(r) for r in rows}) != 1:
        raise HearthValueError("an example is rows of the same length")
    if not 1 <= n <= min(len(rows), len(rows[0])):
        raise HearthValueError("n is from 1 to the example's size", value=n)
    h, w = len(rows), len(rows[0])
    index: dict[tuple[str, ...], int] = {}
    weights: list[int] = []
    for y in range(h if wrap else h - n + 1):
        for x in range(w if wrap else w - n + 1):
            pat = tuple("".join(rows[(y + j) % h][(x + i) % w] for i in range(n)) for j in range(n))
            if pat not in index:
                index[pat] = len(index)
                weights.append(0)
            weights[index[pat]] += 1
    patterns = list(index)

    def agrees(a: tuple[str, ...], b: tuple[str, ...], dx: int, dy: int) -> bool:
        for j in range(n):
            for i in range(n):
                bi, bj = i - dx, j - dy
                if 0 <= bi < n and 0 <= bj < n and a[j][i] != b[bj][bi]:
                    return False
        return True
    fits = [[{q for q, b in enumerate(patterns) if agrees(a, b, dx, dy)} for a in patterns] for dx, dy in _STEPS]
    return Rules(n, patterns, weights, fits)


def wfc(example: "Sequence[str] | Rules", width: int, height: int, seed: int = 0, n: int = 3, tries: int = 20) -> Map:
    """More of what's in ``example`` (wave function collapse): every cell starts able to be any
    of the example's ``n`` × ``n`` patterns; the most certain cell is settled (by how often its
    patterns come) and whatever can't sit beside it is ruled out, spreading, until all are
    settled. A dead end starts again on the next try, up to ``tries`` times. ``n`` = 2 follows
    the example loosely, 3 closely.

    :raises HearthValueError: no way was found in ``tries`` goes (the example too strict)
    """
    _check(width, height, 2)
    rules = example if isinstance(example, Rules) else learn(example, n)
    for attempt in range(tries):
        rng = random.Random(seed * 1000 + attempt)
        got = _collapse(rules, width, height, rng)
        if got is not None:
            return Map(got, seed, "wfc")
    raise HearthValueError(f"no way to fill {width} × {height} from this example in {tries} tries",
                           hint="a bigger, more varied example helps, or a smaller n")


def _collapse(rules: Rules, w: int, h: int, rng: random.Random) -> list[str] | None:
    count = len(rules.patterns)
    every = range(count)
    cells: list[set[int]] = [set(every) for _ in range(w * h)]
    weights = rules.weights
    while True:
        best, pick = None, []
        for i, c in enumerate(cells):                       # the most certain unsettled cell
            k = len(c)
            if k == 0:
                return None
            if k > 1:
                e = k + rng.random() * 0.1                  # (a little noise breaks ties)
                if best is None or e < best:
                    best, pick = e, [i]
        if best is None:
            break
        i = pick[0]
        options = sorted(cells[i])
        r = rng.random() * sum(weights[p] for p in options)
        for choice in options:
            r -= weights[choice]
            if r <= 0:
                break
        cells[i] = {choice}
        stack = [i]
        while stack:                                        # rule out what can't sit beside it
            j = stack.pop()
            x, y = j % w, j // w
            here = cells[j]
            for d, (dx, dy) in enumerate(_STEPS):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < w and 0 <= ny < h):
                    continue
                k = ny * w + nx
                fits = rules.fits[d]
                ok = set().union(*(fits[p] for p in here))
                if not cells[k] <= ok:
                    cells[k] &= ok
                    if not cells[k]:
                        return None
                    stack.append(k)
    pats = rules.patterns
    return ["".join(pats[next(iter(cells[y * w + x]))][0][0] for x in range(w)) for y in range(h)]


# ----------------------------------------------------------------- helpers
def regions(rows: Sequence[str], open_chars: str | None = None) -> list[list[tuple[int, int]]]:
    """The separate open areas (cells joined up, down, left or right), biggest first. Open means
    in ``open_chars``, or by default anything but ``#``."""
    h = len(rows)
    w = max((len(r) for r in rows), default=0)
    seen = [[False] * w for _ in range(h)]
    is_open = (lambda c: c in open_chars) if open_chars is not None else (lambda c: c != WALL)
    out = []
    for y in range(h):
        for x in range(len(rows[y])):
            if seen[y][x] or not is_open(rows[y][x]):
                continue
            part, stack = [], [(x, y)]
            seen[y][x] = True
            while stack:
                cx, cy = stack.pop()
                part.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= ny < h and 0 <= nx < len(rows[ny]) and not seen[ny][nx] and is_open(rows[ny][nx]):
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            out.append(part)
    out.sort(key=len, reverse=True)
    return out


def ends(m: Map) -> Map:
    """Put a start and an exit on ``m`` as far apart as walking goes (in its biggest area); sets
    ``m.start`` and ``m.exit`` (the rows are left as they are)."""
    parts = regions(m.rows)
    if not parts:
        return m
    from .paths import DijkstraMap, Grid
    grid = Grid.from_rows(m.rows)
    a = parts[0][0]
    far = DijkstraMap(grid, [a])
    start = max(parts[0], key=lambda c: far.at(*c))
    back = DijkstraMap(grid, [start])
    m.start, m.exit = start, max(parts[0], key=lambda c: back.at(*c))
    return m


def place(m: Map, things: "dict[str, int] | Iterable[str]", seed: int | None = None, on: str = FLOOR + CORRIDOR,
          away: int = 3) -> Map:
    """Scatter ``things`` (``{"r": 5, "$": 8}``, or characters, one each) on cells that are one
    of ``on``, at least ``away`` steps from the start, and write them into the rows."""
    rng = random.Random(m.seed if seed is None else seed)
    wanted = dict(things) if isinstance(things, dict) else {c: 1 for c in things}
    free = [(x, y) for y, row in enumerate(m.rows) for x, ch in enumerate(row) if ch in on
            and (m.start is None or abs(x - m.start[0]) + abs(y - m.start[1]) >= away)
            and (x, y) != m.exit]
    rng.shuffle(free)
    for ch, n in wanted.items():
        for _ in range(n):
            if not free:
                return m
            x, y = free.pop()
            m.put(x, y, ch)
    return m


__all__ = ["BIOMES", "CORRIDOR", "DOOR", "FLOOR", "Map", "Room", "Rules", "WALL", "caves", "ends", "fractal",
           "learn", "place", "regions", "rooms", "terrain", "value_noise", "wfc"]
