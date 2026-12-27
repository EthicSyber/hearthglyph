"""Dungeons drawn as text, walked in first person.

A dungeon is a text level (:class:`~hearthglyph.engine.leveledit.LevelFile`): ``; key: value``
details on top, then rows of characters seen from above, one character a square of floor or wall.
:func:`build_dungeon` turns it into a sector :class:`~hearthglyph.engine.sector.Level` with its
things, doors, lifts, keys, start and way out; :class:`DungeonWalk` plays it; the dungeon editor
(:mod:`hearthglyph.engine.dungeonedit`) paints it with a live view of the inside.

    ##########
    #@..t..#E#          # wall   . floor    @ start   E the way out
    #.~~...d.#          ~ water  t torch    D door    d locked door (K is its key)
    #..K...#.#          r g w W creatures, h p pickups: :mod:`hearthglyph.engine.crawl` brings them alive
    ##########

The characters (:data:`DUNGEON_BRUSHES`) and what each becomes (:data:`DUNGEON_LEGEND`) can be
replaced: a legend entry is a wall (``{"wall": colour, "texture": ...}``), a room (``floor``,
``ceil``, colours, textures, ``light``, ``sky``, ``effect``; ``ceil`` left out follows the
dungeon's ``ceiling`` detail, or ``rise`` above it) or a thing standing on a room
(``{"thing": look name, "under": "."}``, with ``"look": (frames, palette, width, z, fps)`` for a look
not in :data:`LOOKS`). Rooms with ``"door"``, ``"lift"`` or ``"exit"`` become
those (a door with ``"key"`` is locked, one with ``"shut"`` opens only when the game starts it);
touching cells of a door or lift move as one.

Details: ``name``, ``light`` (bright, dim, dark), ``ceiling`` (low, normal, high), ``intro``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from ..errors import CorruptSaveError, HearthValueError
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from .leveledit import EMPTY, Brush, LevelFile, check_level
from .sector import Level, Machines, Mover, SectorView, Thing, bricks, flagstones, grass, planks
from ..term.words import translated

CELL = 2.0                                   # world units across one character
HEADROOM = 2.2                               # room above a floor that you can step off onto

# ------------------------------------------------------------------------------- looks
#: The textures the dungeon characters use.
TEXTURES = {
    "stone": flagstones(("#5a5450", "#4e4844", "#66605a", "#2a2624"), size=2.0, seed=7),
    "brick": bricks(),
    "blue": bricks(("#4a5a7a", "#40506e", "#56668a", "#2a3040"), seed=5),
    "moss": flagstones(("#4a5a44", "#425038", "#56664c", "#263020"), size=2.2, seed=13),
    "flagstone": flagstones(),
    "planks": planks(),
    "grass": grass(),
    "water": grass(("#2a5a8a", "#2e6290", "#26527e", "#4a7aa8"), size=3, seed=9),
    "beams": planks(("#3a3028", "#342a22", "#42382e", "#1e1814"), size=3, seed=8),
    "door": planks(("#6a4a2a", "#5a3e24", "#7a5634", "#2a1e12"), size=1.5, seed=11),
    "iron": bricks(("#5a5a62", "#4e4e56", "#6a6a72", "#2a2a30"), seed=17),
    "gold": flagstones(("#8a7a3a", "#7a6a30", "#9a8a48", "#4a3e1a"), size=1.5, seed=19),
}

TORCH = [[".a.", "aba", ".b.", ".c.", ".c.", ".c."],
         [".a.", "bab", ".b.", ".c.", ".c.", ".c."]]
TORCH_PAL = {"a": "#ffe080", "b": "#ff8a2a", "c": "#5a4030"}
BARREL = [".aaaa.", "abbbba", "cccccc", "abbbba", "abbbba", "cccccc", "abbbba", ".aaaa."]
BARREL_PAL = {"a": "#6a4a2a", "b": "#8a6038", "c": "#4a4a50"}
TREE = ["...aaa...", ".aabaaaa.", "aaaabbaaa", "abaaaaaba", ".aaabaaa.", "...aaa...", "....c....",
        "....c....", "....c....", "...ccc..."]
TREE_PAL = {"a": "#3a7a2a", "b": "#5a9a3a", "c": "#5a3a22"}
STATUE = ["..a..", ".aba.", "..a..", ".aaa.", "a.a.a", "..a..", ".a.a.", ".a.a.", "ccccc"]
STATUE_PAL = {"a": "#b8b0a0", "b": "#8a8274", "c": "#6a6458"}
BONES = ["..aa..", ".a..a.", "..aa..", "aaaaaa", ".a..a."]
BONES_PAL = {"a": "#d8d0b8"}
KEY = [[".aa.....", "a..a....", "a..aaaaa", ".aa..a.a"],
       [".bb.....", "b..b....", "b..bbbbb", ".bb..b.b"]]
KEY_PAL = {"a": "#ffd24a", "b": "#fff0a0"}
BEACON = [["..a..", ".aba.", "abcba", ".aba.", "..a.."], ["..b..", ".bcb.", "bcccb", ".bcb.", "..b.."]]
BEACON_PAL = {"a": "#ff8a2a", "b": "#ffd040", "c": "#fff4c0"}

RAT_WALK = [["........", "..aa....", ".aaaab..", "aaaaaaab", ".c..c..d"],
            ["........", "..aa....", ".aaaab..", "aaaaaaab", "c..c...d"]]
RAT_BITE = [["....aa..", "...aaaa.", "..aaaaab", "aaaaaaae", ".c..c..d"]]
RAT_DEAD = [["........", "........", "........", "dbaaaaaa", "..c.c..."]]
RAT_PAL = {"a": "#7a6a5a", "b": "#d08080", "c": "#5a4a3a", "d": "#c09090", "e": "#ffffff"}

GHOUL_WALK = [["..aaa..", ".aeaea.", "..aaa..", ".bbbbb.", "a.bbb.a", "a.bbb.a", "..bbb..", "..b.b..",
               "..b.b..", ".cc.cc."],
              ["..aaa..", ".aeaea.", "..aaa..", ".bbbbb.", "a.bbb.a", ".abbba.", "..bbb..", "..b.b..",
               ".b...b.", "cc...cc"]]
GHOUL_HIT = [["a.aaa.a", "aaeaeaa", "..aaa..", ".bbbbb.", "..bbb..", "..bbb..", "..bbb..", "..b.b..",
              "..b.b..", ".cc.cc."]]
GHOUL_DEAD = [[".......", ".......", ".......", ".......", ".......", ".......", ".......", ".......",
               "a.bbbaa", "abbbbbe"]]
GHOUL_PAL = {"a": "#8aa080", "b": "#4a5a48", "c": "#2a2a26", "e": "#ff4a2a"}

WISP_FLOAT = [["..a..", ".aba.", "abcba", ".aba.", "..a.."], [".....", ".aba.", ".bcb.", ".aba.", "....."]]
WISP_THROW = [["a.a.a", ".bcb.", "accca", ".bcb.", "a.a.a"]]
WISP_DEAD = [[".....", ".....", "..a..", ".....", "....."]]
WISP_PAL = {"a": "#6ab0ff", "b": "#a0d8ff", "c": "#f0ffff"}

WARDEN_PAL = {"a": "#c8a070", "b": "#6a2a1a", "c": "#2a1a14", "e": "#ffd040"}
HEART = [[".aa.aa.", "abbabba", "abbbbba", ".abbba.", "..aba..", "...a..."],
         [".aa.aa.", "acbabba", "abbbbba", ".abbba.", "..aba..", "...a..."]]
HEART_PAL = {"a": "#a01818", "b": "#e83a3a", "c": "#ffc0c0"}
FLASK = [["..aa..", "..bb..", ".bccb.", "bcddcb", "bcddcb", ".bccb."], ["..aa..", "..bb..", ".bccb.", "bcdecb",
         "bcddcb", ".bccb."]]
FLASK_PAL = {"a": "#7a5634", "b": "#a0b8c8", "c": "#ff8a2a", "d": "#ffd040", "e": "#fff4c0"}

#: What things look like: ``name → (frames, palette, width, z, fps)``.
LOOKS: dict[str, tuple[list, dict, float, float, float]] = {
    "torch": (TORCH, TORCH_PAL, 0.4, 1.2, 5.0),
    "barrel": ([BARREL], BARREL_PAL, 0.9, 0.0, 0.0),
    "statue": ([STATUE], STATUE_PAL, 1.2, 0.0, 0.0),
    "tree": ([TREE], TREE_PAL, 2.6, 0.0, 0.0),
    "bones": ([BONES], BONES_PAL, 0.9, 0.0, 0.0),
    "key": (KEY, KEY_PAL, 0.7, 0.7, 3.0),
    "beacon": (BEACON, BEACON_PAL, 0.8, 0.9, 4.0),
    "heart": (HEART, HEART_PAL, 0.6, 0.4, 2.0),
    "flask": (FLASK, FLASK_PAL, 0.55, 0.2, 3.0),
    "rat": (RAT_WALK, RAT_PAL, 0.8, 0.0, 8.0),
    "ghoul": (GHOUL_WALK, GHOUL_PAL, 1.1, 0.0, 4.0),
    "wisp": (WISP_FLOAT, WISP_PAL, 0.7, 0.9, 6.0),
    "warden": (GHOUL_WALK, WARDEN_PAL, 1.9, 0.0, 3.0),
}

# ------------------------------------------------------------------------- characters
#: The dungeon editor's characters (the first ten are on the number keys).
DUNGEON_BRUSHES: tuple[Brush, ...] = (
    Brush("#", "stone wall", "█", "#7a6a5a"),
    Brush(".", "floor", "·", "#8a7a64"),
    Brush("D", "door", "▥", "#c08a4a"),
    Brush("@", "the start", "@", "bold #ffd27a", unique=True, required=True),
    Brush("E", "the way out", "◎", "bold #ffd040", required=True),
    Brush("t", "a torch", "¡", "bold #ffa040"),
    Brush("K", "the key", "⚷", "bold #ffd24a"),
    Brush("d", "a locked door (needs the key)", "▤", "#e0b040"),
    Brush("~", "water", "≈", "#4a8ad8"),
    Brush("^", "a dais (a step up)", "▴", "#b09060"),
    Brush("B", "brick wall", "█", "#a05a40"),
    Brush("b", "blue wall", "█", "#5a6a9a"),
    Brush("m", "mossy wall", "█", "#5a7a4a"),
    Brush("=", "plank floor", "═", "#a07a4a"),
    Brush(",", "a courtyard (open sky)", "\"", "#5aa04a"),
    Brush("H", "a high ledge", "▀", "#c8b8a0"),
    Brush("L", "a lift up to a ledge", "⇡", "bold #d0c0a0"),
    Brush("o", "a barrel", "o", "#b08050"),
    Brush("s", "a statue", "Ω", "#d0c8b8"),
    Brush("T", "a tree", "♣", "#5aa04a"),
    Brush("x", "bones", "x", "#e0d8c0"),
    Brush("r", "a rat", "r", "bold #c0a080"),
    Brush("g", "a ghoul", "g", "bold #8aa080"),
    Brush("w", "a wisp (throws sparks)", "w", "bold #6ab0ff"),
    Brush("W", "the crypt warden", "W", "bold #ffd040"),
    Brush("h", "a heart", "♥", "bold #e83a3a"),
    Brush("p", "an ember flask", "!", "bold #ffb040"),
)

_ROOM = {"floor_color": "#4a4038", "ceil_color": "#2a2620", "floor_texture": TEXTURES["flagstone"],
         "ceil_texture": TEXTURES["beams"]}

#: What each character becomes. Characters missing from it (and the empty space) are solid rock.
DUNGEON_LEGEND: dict[str, dict[str, Any]] = {
    "#": {"wall": "#7a6a5a", "texture": TEXTURES["stone"]},
    "B": {"wall": "#a05a40", "texture": TEXTURES["brick"]},
    "b": {"wall": "#5a6a8a", "texture": TEXTURES["blue"]},
    "m": {"wall": "#5a7a4a", "texture": TEXTURES["moss"]},
    ".": {"floor": 0.0, **_ROOM},
    "=": {"floor": 0.0, **_ROOM, "floor_color": "#7a5a3a", "floor_texture": TEXTURES["planks"]},
    "~": {"floor": -0.5, **_ROOM, "floor_color": "#2a4a7a", "floor_texture": TEXTURES["water"], "effect": "pulse",
          "name": "water"},
    "^": {"floor": 0.5, **_ROOM, "floor_color": "#6a5a3a", "floor_texture": TEXTURES["planks"], "name": "dais"},
    ",": {"floor": 0.0, "rise": 3.0, "sky": True, "floor_color": "#3a6a2a", "floor_texture": TEXTURES["grass"],
          "name": "courtyard"},
    "H": {"floor": 2.0, "rise": 2.0, **_ROOM, "name": "ledge"},
    "L": {"floor": 0.0, "rise": 2.0, **_ROOM, "floor_color": "#6a5a48", "floor_texture": TEXTURES["planks"],
          "name": "lift", "lift": True},
    "D": {"floor": 0.0, **_ROOM, "floor_color": "#3a3a3a", "name": "door", "door": True, "wall_texture": "door"},
    "d": {"floor": 0.0, **_ROOM, "floor_color": "#3a3a3a", "name": "locked door", "door": True, "key": "gold",
          "wall_texture": "iron"},
    "E": {"floor": 0.0, **_ROOM, "floor_color": "#8a7a3a", "floor_texture": TEXTURES["gold"], "effect": "pulse",
          "speed": 0.6, "light": 1.0, "name": "the way out", "exit": True, "thing": "beacon"},
    "@": {"floor": 0.0, **_ROOM, "start": True},
    "t": {"thing": "torch", "under": "."},
    "K": {"thing": "key", "under": ".", "data": {"key": "gold"}},
    "o": {"thing": "barrel", "under": "."},
    "s": {"thing": "statue", "under": "."},
    "T": {"thing": "tree", "under": ","},
    "x": {"thing": "bones", "under": "."},
    "r": {"thing": "rat", "under": ".", "data": {"creature": "rat"}},
    "g": {"thing": "ghoul", "under": ".", "data": {"creature": "ghoul"}},
    "w": {"thing": "wisp", "under": ".", "data": {"creature": "wisp"}},
    "W": {"thing": "warden", "under": ".", "data": {"creature": "warden"}},
    "h": {"thing": "heart", "under": ".", "data": {"pickup": "heart"}},
    "p": {"thing": "flask", "under": ".", "data": {"pickup": "flask"}},
}

#: ``light`` detail → (how bright, how far you see).
LIGHTS = {"bright": (1.0, 42.0), "dim": (0.8, 30.0), "dark": (0.6, 18.0)}
#: ``ceiling`` detail → the height of an ordinary room's ceiling.
CEILINGS = {"low": 2.4, "normal": 3.0, "high": 4.5}
#: The details the dungeon editor offers.
DUNGEON_FIELDS = (("name", "Name"), ("light", "Light", tuple(LIGHTS)), ("ceiling", "Ceiling", tuple(CEILINGS)),
                  ("intro", "Intro"))


# ----------------------------------------------------------------------------- dungeon
@dataclass
class Dungeon:
    """A dungeon built from text (see :func:`build_dungeon`)."""
    rows: list[str]
    meta: dict[str, str]
    level: Level
    things: list[Thing]
    start: tuple[float, float, float]                     # x, y, facing
    cells: dict[tuple[int, int], int]                     # grid cell → sector
    cell: float = CELL
    doors: dict[str, dict[str, Any]] = field(default_factory=dict)    # tag → {"cells", "key"}
    lifts: list[str] = field(default_factory=list)                    # tags
    exits: list[int] = field(default_factory=list)                    # sectors
    fog_end: float = 30.0

    @property
    def name(self) -> str:
        return self.meta.get("name") or "A dungeon"

    @property
    def keys(self) -> list[Thing]:
        """The things that are keys (``data["key"]`` names which)."""
        return [t for t in self.things if t.data.get("key")]

    def cell_of(self, x: float, y: float) -> tuple[int, int]:
        """The grid cell a world point is in."""
        return int(math.floor(x / self.cell)), int(math.floor(y / self.cell))

    def centre(self, cx: int, cy: int) -> tuple[float, float]:
        """The world point at the middle of a grid cell."""
        return (cx + 0.5) * self.cell, (cy + 0.5) * self.cell

    def view(self, **kw) -> SectorView:
        """A :class:`~hearthglyph.engine.sector.SectorView` for it, fogged by its light."""
        kw.setdefault("fog", "#06060a")
        kw.setdefault("fog_end", self.fog_end)
        kw.setdefault("sky", ("#1a2a6a", "#8aa8d8"))
        return SectorView(self.level, **kw)

    def machines(self, on_change=None, wait: float = 3.0) -> Machines:
        """Its doors (each opening together, locked ones needing their key) and lifts."""
        m = Machines(self.level, on_change)
        for tag, door in self.doors.items():
            m.door(tag, wait=None if door.get("shut") else wait, key=door["key"], by_hand=not door.get("shut"))
        for tag in self.lifts:
            m.lift(tag, wait=wait)
        return m


def _groups(rows: Sequence[str], chars: str) -> list[list[tuple[int, int]]]:
    """Touching cells of the same character (across and down), in reading order."""
    seen: set[tuple[int, int]] = set()
    out = []
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch not in chars or (x, y) in seen:
                continue
            group, todo = [], [(x, y)]
            seen.add((x, y))
            while todo:
                cx, cy = todo.pop()
                group.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if (nx, ny) not in seen and 0 <= ny < len(rows) and 0 <= nx < len(rows[ny]) \
                            and rows[ny][nx] == ch:
                        seen.add((nx, ny))
                        todo.append((nx, ny))
            out.append(sorted(group, key=lambda p: (p[1], p[0])))
    return out


def _plain(spec: Mapping[str, Any] | None) -> bool:
    """A room with nothing special about it (something can stand on it)."""
    return spec is not None and "floor" in spec and not any(spec.get(k) for k in ("door", "lift", "exit", "start",
                                                                                   "thing"))


def _floors(rows: Sequence[str], legend: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The rows with each thing (and the start) swapped for the floor it stands on: the floor
    most of its neighbours have (so a key on a ledge is up on the ledge), else its ``under``."""
    out = [list(r) for r in rows]
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            spec = legend.get(ch)
            if spec is None or not (("thing" in spec and "floor" not in spec) or spec.get("start")):
                continue
            count: dict[str, int] = {}
            for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if 0 <= ny < len(rows) and 0 <= nx < len(rows[ny]) and _plain(legend.get(rows[ny][nx])):
                    count[rows[ny][nx]] = count.get(rows[ny][nx], 0) + 1
            if count:
                best = max(count.values())
                under = spec.get("under", ".")
                out[y][x] = under if count.get(under) == best else min(c for c, n in count.items() if n == best)
            else:
                out[y][x] = spec.get("under", ".")
    return ["".join(r) for r in out]


def _resolve(legend: Mapping[str, Mapping[str, Any]], ch: str, depth: int = 0) -> Mapping[str, Any] | None:
    spec = legend.get(ch)
    if spec is not None and "thing" in spec and "floor" not in spec and depth < 4:
        return _resolve(legend, spec.get("under", "."), depth + 1)
    return spec


def build_dungeon(source: "str | LevelFile", legend: Mapping[str, Mapping[str, Any]] | None = None,
                  cell: float = CELL) -> Dungeon:
    """Build a dungeon from its text (or a :class:`LevelFile`).

    :raises CorruptSaveError: there's no start, or the start isn't on a floor
    """
    lf = source if isinstance(source, LevelFile) else LevelFile.parse(source)
    legend = DUNGEON_LEGEND if legend is None else legend
    rows = list(lf.rows)
    meta = dict(lf.meta)
    bright, fog_end = LIGHTS.get(meta.get("light", "dim"), LIGHTS["dim"])
    ceiling = CEILINGS.get(meta.get("ceiling", "normal"), CEILINGS["normal"])

    # every character a room or a wall, things standing on what's under them
    floors = _floors(rows, legend)
    rooms: dict[str, dict[str, Any]] = {}
    for ch in {c for r in floors for c in r}:
        spec = _resolve(legend, ch)
        if spec is None:
            continue
        spec = dict(spec)
        if "wall" not in spec:
            if "ceil" not in spec:
                spec["ceil"] = ceiling + float(spec.get("rise", 0.0))
            spec["light"] = float(spec.get("light", 1.0)) * bright
        rooms[ch] = spec
    level = Level.from_grid(floors, rooms, cell)

    cells: dict[tuple[int, int], int] = {}
    for y, row in enumerate(floors):                       # from_grid adds rooms in reading order
        for x, ch in enumerate(row):
            if ch in rooms and "wall" not in rooms[ch]:
                cells[(x, y)] = len(cells)

    things: list[Thing] = []
    start: tuple[float, float, float] | None = None
    exits: list[int] = []
    for (x, y), si in cells.items():
        ch = rows[y][x]
        spec = legend.get(ch, {})
        room = rooms[floors[y][x]]
        look = spec.get("thing") or room.get("thing")
        cx, cy = (x + 0.5) * cell, (y + 0.5) * cell
        if look:
            own = spec.get("look") or room.get("look")
            if own is None and look not in LOOKS:
                raise HearthValueError(f"no look called {look!r} for {ch!r}", value=look,
                                       hint="add it to LOOKS, or give the character its own \"look\"")
            frames, pal, width, z, fps = own if own is not None else LOOKS[look]
            things.append(Thing(cx, cy, frames=[list(f) for f in frames], palette=dict(pal), width=width, z=z,
                                fps=fps, name=look, data=dict(spec.get("data", room.get("data", {})))))
        if room.get("start") or spec.get("start"):
            start = (cx, cy, 0.0)
        if room.get("exit"):
            exits.append(si)
            level.sectors[si].tag = "exit"
    if start is None:
        raise CorruptSaveError("the dungeon has no start (@) on a floor")

    doors: dict[str, dict[str, Any]] = {}
    lifts: list[str] = []
    door_chars = "".join(ch for ch, r in rooms.items() if r.get("door"))
    lift_chars = "".join(ch for ch, r in rooms.items() if r.get("lift"))
    counts: dict[str, int] = {}
    for group in _groups(rows, door_chars) if door_chars else []:
        room = rooms[rows[group[0][1]][group[0][0]]]
        name = room.get("name", "door")
        counts[name] = counts.get(name, 0) + 1
        tag = f"{name} {counts[name]}"
        tex = TEXTURES.get(room.get("wall_texture", ""), None)
        for gx, gy in group:
            si = cells[(gx, gy)]
            level.sectors[si].tag = tag
            for n in level.neighbours(si):                 # the door's face, seen from beside it
                for wi in level.sectors[n].walls:
                    w = level.walls[wi]
                    if w.portal == si:
                        w.texture, w.upper = tex, "#6a4a2a"
        doors[tag] = {"cells": group, "key": room.get("key"), "shut": bool(room.get("shut"))}
    for i, group in enumerate(_groups(rows, lift_chars) if lift_chars else []):
        tag = f"lift {i + 1}"
        secs = [cells[p] for p in group]
        for s in secs:
            level.sectors[s].tag = tag
        beside = {n for s in secs for n in level.neighbours(s) if n not in secs}
        if any(level.sectors[n].floor > level.sectors[secs[0]].floor for n in beside):
            lifts.append(tag)                              # (a lift with nothing higher is just a floor)
    # room to step down off a ledge: a cell beside a higher floor gets the headroom it needs
    tall = {si: max([level.sectors[n].floor for n in level.neighbours(si)] + [level.sectors[si].floor]) + HEADROOM
            for si in cells.values()}
    for si, need in tall.items():
        sec = level.sectors[si]
        if not sec.sky and sec.ceil < need and level.walls and si not in doors_and_lifts(doors, lifts, level):
            sec.ceil = need
    # steps, ledges and lintels: faced like the walls round them
    first = next((spec for spec in legend.values() if "wall" in spec), {})
    for w in level.walls:
        if w.portal is not None and w.texture is None:
            w.texture = first.get("texture")
            w.upper = w.lower = first.get("wall", "#7a6a5a")
    # face the longest way open from the start
    sx, sy = int(start[0] // cell), int(start[1] // cell)
    best, facing = -1, 0.0
    for angle, (dx, dy) in ((90.0, (1, 0)), (180.0, (0, 1)), (270.0, (-1, 0)), (0.0, (0, -1))):
        n = 0
        while (sx + dx * (n + 1), sy + dy * (n + 1)) in cells:
            n += 1
        if n > best:
            best, facing = n, angle
    return Dungeon(rows, meta, level, things, (start[0], start[1], facing), cells, cell, doors, lifts, exits,
                   fog_end)


def doors_and_lifts(doors: Mapping[str, Any], lifts: Sequence[str], level: Level) -> set[int]:
    """The sectors that are doors or lifts (their heights move)."""
    return {s for tag in list(doors) + list(lifts) for s in level.tagged(tag)}


def check_dungeon(level: LevelFile, brushes: Sequence[Brush] | None = None,
                  legend: Mapping[str, Mapping[str, Any]] | None = None) -> list[str]:
    """:func:`~hearthglyph.engine.leveledit.check_level` (with :data:`DUNGEON_BRUSHES` unless
    given), and: can you get from the start to the way out, is there a key for each locked door,
    does each lift have somewhere to go up to."""
    problems = check_level(level, DUNGEON_BRUSHES if brushes is None else brushes)
    if any(p.startswith("error: ") for p in problems):
        return problems
    legend = DUNGEON_LEGEND if legend is None else legend
    rows = level.rows

    def room(ch: str):
        spec = _resolve(legend, ch)
        return spec if spec is not None and "wall" not in spec else None

    starts = level.find("@")
    if starts:
        x0, y0 = starts[0]
        seen, todo = {(x0, y0)}, [(x0, y0)]
        while todo:
            cx, cy = todo.pop()
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if (nx, ny) in seen or not (0 <= ny < len(rows) and 0 <= nx < len(rows[ny])):
                    continue
                if room(rows[ny][nx]) is not None:
                    seen.add((nx, ny))
                    todo.append((nx, ny))
        exits = [p for ch, spec in legend.items() if spec.get("exit") for p in level.find(ch)]
        if exits and not any(p in seen for p in exits):
            problems.append("warning: the way out can't be reached from the start")
    locks = {spec.get("key") for ch, spec in legend.items() if spec.get("key") and level.find(ch)}
    keys = {spec.get("data", {}).get("key") for ch, spec in legend.items()
            if spec.get("data", {}).get("key") and level.find(ch)}
    for k in sorted(k for k in locks - keys if k):
        problems.append(f"warning: a locked door needs the {k} key, and there isn't one")
    for ch, spec in legend.items():
        if not spec.get("lift"):
            continue
        for group in _groups(rows, ch):
            here = float(spec.get("floor", 0.0))
            higher = False
            for gx, gy in group:
                for nx, ny in ((gx + 1, gy), (gx - 1, gy), (gx, gy + 1), (gx, gy - 1)):
                    if 0 <= ny < len(rows) and 0 <= nx < len(rows[ny]):
                        r = room(rows[ny][nx])
                        if r is not None and float(r.get("floor", 0.0)) > here:
                            higher = True
            if not higher:
                gx, gy = group[0]
                problems.append(f"warning: the lift at {gx},{gy} has no higher floor beside it")
    return problems


def load_dungeon(path: Any, legend=None) -> Dungeon:
    """Build a dungeon from a file.

    :raises StorageError: it can't be read
    :raises CorruptSaveError: it isn't a dungeon
    """
    return build_dungeon(LevelFile.load(Path(path)), legend)


# --------------------------------------------------------------------------- walking
class DungeonWalk(Scene):
    """Walk a dungeon: find the key, open the doors, ride the lifts, reach the way out.

    :param dungeon: a :class:`Dungeon`, or its text
    :param back: called to leave (the editor's playtest); otherwise the scene pops itself
    :param on_finish: ``fn(seconds)`` when the way out is reached
    :param sounds: a :class:`~hearthglyph.term.sound.Player` for doors, keys and the end
    :param mode: the pixel mode (the terminal's best by default)
    :param legend: what the characters become, for building it again (:data:`DUNGEON_LEGEND`)
    """
    animated = True
    key_releases = True
    key_latch = 0.4                    # without releases, walking stops soon after you turn

    def __init__(self, dungeon: "Dungeon | str | LevelFile", back: Callable[[], None] | None = None,
                 on_finish: Callable[[float], Any] | None = None, sounds=None, mode: str | None = None,
                 legend: Mapping[str, Mapping[str, Any]] | None = None):
        self.source = dungeon
        self.legend = legend
        self.back = back
        self.on_finish = on_finish
        self.sounds = sounds
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.map = False
        self.restart()

    def restart(self) -> None:
        """From the start again (doors shut, keys back where they were)."""
        if isinstance(self.source, Dungeon) and not hasattr(self, "dungeon"):
            d = self.source
        else:
            src = self.source
            if isinstance(src, Dungeon):
                src = LevelFile(src.rows, src.meta)
            d = build_dungeon(src, self.legend)
        self.dungeon = d
        self.view = d.view()
        x, y, a = d.start
        self.you = Mover(d.level, x, y, angle=a)
        self.machines = d.machines(self._changed)
        self.machines.on_enter("exit", lambda who, s: self.finish(), once=True)
        self.keys: set[str] = set()
        self.clock = 0.0
        self.time = 0.0
        self.finished = False
        self.after = 0.0
        self.message = d.meta.get("intro", "")

    # -------------------------------------------------------------- events
    def _changed(self, event: str, thing) -> None:
        sound = {"opening": "whoosh", "closing": "thud", "locked": "bump", "rising": "hum"}.get(event)
        if sound:
            self.play(sound)

    def play(self, name: str) -> None:
        """Play a sound, if there's a player."""
        if self.sounds is not None:
            try:
                self.sounds.play(name)
            except Exception:                              # sound is never worth stopping for
                pass

    def say(self, text: str) -> None:
        """A line for the player."""
        self.message = text = translated(text)
        if getattr(self, "app", None) is not None:
            self.app.toast(text, "info", 2.5)

    def finish(self) -> None:
        """Out: the time stops and ``on_finish`` hears it."""
        if self.finished:
            return
        self.finished = True
        self.say(f"You found the way out in {self.time:.1f} s!")
        self.play("fanfare")
        if self.on_finish is not None:
            self.on_finish(self.time)

    def leave(self) -> None:
        """Back to the editor, or off the screen."""
        if self.back is not None:
            self.back()
        elif self.app is not None:
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()

    # --------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("space", "e"):
            said = self.machines.use(self.you, keys=self.keys)
            if said == "shut":
                self.say(self.locked(None))
            elif said and said.startswith("locked"):
                self.say(self.locked(said.split("the ", 1)[1].rsplit(" key", 1)[0]))
        elif k == "tab":
            self.map = not self.map
        elif k == "c":
            self.you.pitch = 0.0
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
        elif k == "enter" and self.finished and self.back is None:
            self.restart()
        elif k in ("escape", "q"):
            self.leave()
        elif k in ("left", "right", "up", "down", "a", "d", "r", "f"):
            pass                                           # read as held keys in update
        else:
            return False
        return True

    def locked(self, key: str | None) -> str:
        """What's said at a door that needs ``key``, or (None) that only the game opens; change
        it for doors of your own."""
        if key is None:
            return "It won't open from here."
        return f"Locked: it needs the {key} key."

    def held(self, name: str) -> bool:
        """Is this key held down?"""
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.clock += dt
        you = self.you
        if not self.finished:
            self.time += dt
            turn = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
            ahead = (1 if self.held("up") else 0) - (1 if self.held("down") else 0)
            aside = (1 if self.held("d") else 0) - (1 if self.held("a") else 0)
            look = (1 if self.held("r") else 0) - (1 if self.held("f") else 0)
            you.turn(turn * 110 * dt)
            you.look(look * 50 * dt)
            if ahead or aside:
                you.walk(ahead * 5.0 * dt, aside * 3.5 * dt)
        self.machines.update(dt, [you])
        you.update(dt)
        for t in self.dungeon.keys:
            if t.visible and math.hypot(t.x - you.x, t.y - you.y) < 1.0:
                t.visible = False
                self.keys.add(t.data["key"])
                self.say(f"You pick up the {t.data['key']} key.")
                self.play("coin")
        if self.finished and self.back is not None:
            self.after += dt
            if self.after >= 2.5:
                self.back()

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        self.view.draw(c, self.you.camera, self.dungeon.things, self.clock)
        if self.map:
            self.draw_map(c)
        else:
            mx, my = c.width // 2, c.height // 2
            for dx in (-2, -1, 1, 2):
                c.set(mx + dx, my, "#f0e0c0")
            for dy in (-1, 1):
                c.set(mx, my + dy, "#f0e0c0")
        c.draw(s, 0, 1)
        s.text(0, 0, " " * W, "on #10141c")
        keys = "  ".join("⚷ " + k for k in sorted(self.keys))
        s.text(1, 0, f"{self.dungeon.name} · {self.time:5.1f} s" + (f" · {keys}" if keys else ""),
               "#e0d0b0 on #10141c")
        if self.message:
            s.text(1, s.height - 2, self.message[: W - 2], "#f0e0c0 on #10141c")
        if self.finished and self.back is None:
            key_hints(s, s.height - 1, [("enter", "again"), ("q", "leave")], 1)
        else:
            key_hints(s, s.height - 1, [("↑↓", "walk"), ("←→", "turn"), ("a d", "aside"), ("r f", "look"),
                                        ("space", "open"), ("tab", "map"), ("m", "pixels"),
                                        ("esc", "back" if self.back else "leave")], 1)

    def draw_map(self, c: PixelCanvas) -> None:
        """The dungeon from above, round where you are, a few pixels to a cell."""
        d = self.dungeon
        size = int(min(c.width, c.height * c.aspect) * 0.5)
        k = max(2, size // 20)                             # pixels across a cell
        across, down = size // k, int(size / c.aspect) // k
        ox, oy = c.width - across * k - 2, 2
        ux, uy = d.cell_of(self.you.x, self.you.y)
        colours = {b.char: (b.style or "#808080").split()[-1] for b in DUNGEON_BRUSHES}
        for gy in range(down):
            for gx in range(across):
                cx, cy = ux - across // 2 + gx, uy - down // 2 + gy
                ch = d.rows[cy][cx] if 0 <= cy < len(d.rows) and 0 <= cx < len(d.rows[cy]) else EMPTY
                room = (cx, cy) in d.cells
                colour = "#2a2a34" if room else "#0a0a10"
                if room and ch not in ".@":
                    colour = colours.get(ch, colour)
                elif not room and ch != EMPTY:
                    colour = colours.get(ch, "#5a5048")
                if (cx, cy) == (ux, uy):
                    colour = "#ff5a3a"
                for py in range(int(k / c.aspect) or 1):
                    for px in range(k):
                        c.set(ox + gx * k + px, oy + int(gy * k / c.aspect) + py, colour)


#: A small dungeon to start from: a cellar under the hearth, its key behind the water.
EMBER_CELLAR = """; name: The Ember Cellar
; light: dim
; intro: The cellar door shuts behind you. Somewhere ahead, a light.
##########################
#@...#.......t#,,,,,,,,,,#
#....D...~~~..#,,,T,,,,,,#
#..t.#...~~~..D,,,,,,,T,,#
#....#........#,,,,,,,,,,#
###D##..o.o...#####D######
#....#........#HHHH..x...#
#.^^.####d#####HHHH......#
#.^^.#t.....t#.LL........#
#..s.#.......#.LL...bbbb.#
#....#...E...#......b..K.#
#....d.......#.t....b....#
##########################
"""


__all__ = ["CEILINGS", "CELL", "DUNGEON_BRUSHES", "DUNGEON_FIELDS", "DUNGEON_LEGEND", "Dungeon", "DungeonWalk",
           "EMBER_CELLAR", "LIGHTS", "LOOKS", "TEXTURES", "build_dungeon", "check_dungeon", "load_dungeon"]
