"""Metroidvanias, with no screen: a world of rooms joined at their edges, a hero who runs, jumps
and strikes, powers found along the way that open the places she couldn't reach before, foes,
bosses, save shrines and a map of the rooms found.

A world is data, read by :func:`load_world` from a dict (a JSON file's contents). Its rooms are
laid on a grid of screens (``"screen": [32, 18]`` tiles each): a room ``"at": [2, 1]`` with
``"size": [2, 1]`` takes two screens side by side, and its ``tiles`` are rows of that many
tiles. Walk off a room's edge and you're in whichever room lies there::

    {"title": "The deep", "screen": [32, 18], "start": {"room": "gate", "x": 3, "y": 15},
     "rooms": {"gate": {"area": "halls", "at": [0, 0], "tiles": ["####...", ...],
                        "things": [{"kind": "power", "power": "dash", "x": 20, "y": 15}]}},
     "foes": {"wisp": {"hp": 2, "move": "fly"}}}

The tiles: ``#`` wall, ``.`` (or a space) air, ``=`` a ledge you can jump up through and stand
on, ``^`` spikes (they hurt, and put you back where you last stood), ``>`` and ``<`` traps that
shoot bolts that way, and the gates in ``"gates"`` (``{"C": "edge"}``: a ``C`` tile is a wall
until it's struck by someone with the power ``edge``); ``B`` walls stand while the room's boss
lives. The powers this engine knows (:data:`POWERS`): ``double`` (a second jump in the air),
``dash``, ``climb`` (cling to walls and jump off them), ``shield`` (held up, it stops bolts and
blows from in front), ``light`` (dark rooms can be seen), ``map`` (every room of an area shows
on the map once you've been in it) and any other name a gate asks for.

A room's ``things``: ``power`` (``"power": "dash"``), ``heart`` (one more heart), ``shrine``
(rest: full health, and the game is kept), ``foe`` and ``boss`` (``"foe": "wisp"``; when the
boss falls, its room's ``B`` walls go). :class:`Vania` plays it: :meth:`Vania.step` with the
:class:`Controls` held this frame; :attr:`Vania.events` says what happened, for the screen.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.motion import reduce_motion
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.width import wrap
from ..term.words import tr

__all__ = ["Room", "Thing", "FoeKind", "World", "load_world", "Controls", "Hero", "Foe", "Bolt", "Vania",
           "POWERS", "MOVES", "SOLID", "SOUNDS", "check_world", "route", "VaniaArt", "VaniaScene"]

#: The powers this engine gives a meaning to (a gate may ask for any other name too).
POWERS = ("double", "dash", "climb", "shield", "light", "map")
#: How foes move: on the ground back and forth, through the air towards you, standing and shooting,
#: hopping at you, or as a boss (all of those in turn).
MOVES = ("walk", "fly", "turret", "jump", "boss")
SOLID = "#"
_TILES = set("#.=^<> B")
_THINGS = ("power", "heart", "shrine", "foe", "boss")

# The hero's moves, in tiles and seconds.
RUN, JUMP, GRAVITY, FALL = 8.0, 21.5, 42.0, 22.0
DASH_SPEED, DASH_TIME = 22.0, 0.17
CLING_FALL, WALL_KICK = 2.5, 9.0
STRIKE_TIME, STRIKE_REST = 0.16, 0.34
HURT_TIME = 1.0
HERO_W, HERO_H = 0.75, 1.75
BOLT_SPEED = 11.0


def _fail(where: str, message: str) -> HearthValueError:
    return HearthValueError(f"{where}: {message}")


@dataclass
class Thing:
    """Something in a room: its ``kind`` (power, heart, shrine, foe or boss), where it is (tiles),
    and its ``power`` or ``foe``; ``id`` names it across the world (``"gate:2"``)."""
    kind: str
    x: float
    y: float
    power: str = ""
    foe: str = ""
    id: str = ""


@dataclass
class Room:
    """A room: its ``key``, ``area``, place on the grid of screens (``at``) and ``size`` in screens,
    its ``tiles`` (rows), whether it's ``dark``, and its ``things``. A ``hint`` (power, words) is said
    on coming in without that power, so a player knows a way across needs something not found yet."""
    key: str
    area: str
    at: tuple[int, int]
    size: tuple[int, int]
    tiles: list[str]
    things: list[Thing] = field(default_factory=list)
    dark: bool = False
    name: str = ""
    hint: tuple[str, str] | None = None

    @property
    def width(self) -> int:
        return len(self.tiles[0]) if self.tiles else 0

    @property
    def height(self) -> int:
        return len(self.tiles)

    def cells(self) -> list[tuple[int, int]]:
        """The screens of the grid it covers."""
        return [(self.at[0] + i, self.at[1] + j) for j in range(self.size[1]) for i in range(self.size[0])]


@dataclass(frozen=True)
class FoeKind:
    """A kind of foe: its ``hp``, how it ``move``\\ s (one of :data:`MOVES`), ``speed``,
    ``damage`` (hearts a touch costs), ``size`` in tiles, and ``art``."""
    key: str
    name: str
    hp: int = 2
    move: str = "walk"
    speed: float = 3.0
    damage: int = 1
    size: tuple[float, float] = (1.0, 1.0)
    art: str = ""


@dataclass
class World:
    """Everything a metroidvania is made of: the ``rooms`` (by key), the ``foes``, the ``screen``
    size in tiles, where you ``start`` (room, x, y), your starting ``hearts``, the ``gates`` (a
    tile's letter → the power that breaks it), the ``areas``' names, and the ``final`` foe."""
    title: str
    screen: tuple[int, int]
    rooms: dict[str, Room]
    foes: dict[str, FoeKind]
    start: tuple[str, float, float]
    hearts: int = 5
    gates: dict[str, str] = field(default_factory=dict)
    areas: dict[str, str] = field(default_factory=dict)
    final: str = ""                   # the foe whose fall ends it (every boss, if none is named)

    def room_at(self, gx: int, gy: int) -> Room | None:
        """The room covering screen (gx, gy) of the grid, if any."""
        for r in self.rooms.values():
            if r.at[0] <= gx < r.at[0] + r.size[0] and r.at[1] <= gy < r.at[1] + r.size[1]:
                return r
        return None

    def powers(self) -> list[str]:
        """Every power to be found, in the order the rooms list them."""
        return [t.power for r in self.rooms.values() for t in r.things if t.kind == "power"]


def load_world(data: Mapping[str, Any]) -> World:
    """Read a metroidvania's world from plain data (a JSON file's contents).

    :raises HearthValueError: for a mistake, naming where it is
    """
    if not isinstance(data, Mapping):
        raise HearthValueError("a world is a JSON object with screen, start, rooms and foes")
    screen = data.get("screen", [32, 18])
    if not (isinstance(screen, (list, tuple)) and len(screen) == 2 and all(isinstance(n, int) and 8 <= n <= 200
                                                                          for n in screen)):
        raise _fail("screen", "two whole numbers from 8 to 200: [width, height] in tiles")
    sw, sh = screen
    gates = dict(data.get("gates") or {})
    for ch, power in gates.items():
        if not isinstance(ch, str) or len(ch) != 1 or ch in _TILES or not isinstance(power, str) or not power:
            raise _fail("gates", f"each gate is one letter (not one of {''.join(sorted(_TILES))}) and a power")
    foes: dict[str, FoeKind] = {}
    for key, f in (data.get("foes") or {}).items():
        where = f"foe {key}"
        if not isinstance(f, Mapping):
            raise _fail(where, "a foe is an object")
        move = f.get("move", "walk")
        if move not in MOVES:
            raise _fail(where, f"move is one of {', '.join(MOVES)}")
        hp, damage = f.get("hp", 2), f.get("damage", 1)
        if not isinstance(hp, int) or hp < 1 or not isinstance(damage, int) or damage < 0:
            raise _fail(where, "hp is a whole number from 1, damage from 0")
        size = f.get("size", [1, 1])
        if not (isinstance(size, (list, tuple)) and len(size) == 2 and all(isinstance(n, (int, float)) and 0.3 <= n <= 8
                                                                          for n in size)):
            raise _fail(where, "size is [width, height] in tiles, each from 0.3 to 8")
        foes[key] = FoeKind(key, str(f.get("name", key)), hp, move, float(f.get("speed", 3.0)), damage,
                            (float(size[0]), float(size[1])), str(f.get("art", key)))
    rooms: dict[str, Room] = {}
    taken: dict[tuple[int, int], str] = {}
    for key, r in (data.get("rooms") or {}).items():
        where = f"room {key}"
        if not isinstance(r, Mapping):
            raise _fail(where, "a room is an object")
        at, size = r.get("at"), r.get("size", [1, 1])
        if not (isinstance(at, (list, tuple)) and len(at) == 2 and all(isinstance(n, int) for n in at)):
            raise _fail(where, "at is its place on the grid of screens: [x, y]")
        if not (isinstance(size, (list, tuple)) and len(size) == 2 and all(isinstance(n, int) and 1 <= n <= 8
                                                                          for n in size)):
            raise _fail(where, "size is how many screens wide and high: [1, 1] to [8, 8]")
        tiles = [str(row).replace(" ", ".") for row in r.get("tiles") or []]
        if len(tiles) != sh * size[1] or any(len(row) != sw * size[0] for row in tiles):
            raise _fail(where, f"tiles are {sh * size[1]} rows of {sw * size[0]} (its size {size[0]}×{size[1]} "
                               f"screens of {sw}×{sh})")
        for y, row in enumerate(tiles):
            for x, ch in enumerate(row):
                if ch not in _TILES and ch not in gates:
                    raise _fail(where, f"row {y + 1}, column {x + 1}: {ch!r} isn't a tile (# . = ^ < > B, or a gate)")
        hint = r.get("hint")
        if hint is not None:
            if not (isinstance(hint, dict) and hint.get("power") in POWERS and isinstance(hint.get("text"), str)
                    and hint["text"].strip()):
                raise _fail(where, "hint is {\"power\": one of " + ", ".join(POWERS) + ", \"text\": words to say}")
            hint = (hint["power"], hint["text"])
        room = Room(key, str(r.get("area", "")), (at[0], at[1]), (size[0], size[1]), tiles, [], bool(r.get("dark")),
                    str(r.get("name", "")), hint)
        for cell in room.cells():
            if cell in taken:
                raise _fail(where, f"it overlaps room {taken[cell]} at screen {list(cell)}")
            taken[cell] = key
        for i, t in enumerate(r.get("things") or []):
            tw = f"{where}, thing {i + 1}"
            if not isinstance(t, Mapping) or t.get("kind") not in _THINGS:
                raise _fail(tw, f"kind is one of {', '.join(_THINGS)}")
            x, y = t.get("x"), t.get("y")
            if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or not (0 <= x < room.width
                                                                                          and 0 <= y < room.height):
                raise _fail(tw, "x and y are inside the room, in tiles")
            kind = t["kind"]
            if kind == "power" and not t.get("power"):
                raise _fail(tw, "a power needs its name (\"power\": \"dash\")")
            if kind in ("foe", "boss") and t.get("foe") not in foes:
                raise _fail(tw, f"there's no foe called {t.get('foe')!r}")
            room.things.append(Thing(kind, float(x), float(y), str(t.get("power", "")), str(t.get("foe", "")),
                                     f"{key}:{i}"))
        rooms[key] = room
    if not rooms:
        raise HearthValueError("a world needs rooms")
    start = data.get("start") or {}
    if start.get("room") not in rooms:
        raise _fail("start", f"there's no room called {start.get('room')!r}")
    sr = rooms[start["room"]]
    sx, sy = start.get("x", 2), start.get("y", 2)
    if not (isinstance(sx, (int, float)) and isinstance(sy, (int, float)) and 0 <= sx < sr.width and 0 <= sy < sr.height):
        raise _fail("start", "x and y are inside the room, in tiles")
    hearts = data.get("hearts", 5)
    if not isinstance(hearts, int) or not 1 <= hearts <= 20:
        raise _fail("hearts", "a whole number from 1 to 20")
    areas = {str(k): str(v) for k, v in (data.get("areas") or {}).items()}
    final = str(data.get("final", ""))
    if final and final not in foes:
        raise _fail("final", f"there's no foe called {final!r}")
    return World(str(data.get("title", "")), (sw, sh), rooms, foes, (start["room"], float(sx), float(sy)), hearts,
                 gates, areas, final)


def check_world(world: World) -> list[str]:
    """What looks wrong with a world, if anything: edges that open onto nothing or onto another
    room's wall, and gates whose power is nowhere to be found."""
    out = []
    found = set(world.powers())
    for ch, power in world.gates.items():
        if power not in found and any(ch in row for r in world.rooms.values() for row in r.tiles):
            out.append(f"gate {ch!r} needs the power {power!r}, which no room has")
    sw, sh = world.screen
    for r in world.rooms.values():
        for side, cells in (("left", [(0, y) for y in range(r.height)]), ("right", [(r.width - 1, y) for y in range(r.height)]),
                            ("top", [(x, 0) for x in range(r.width)]), ("bottom", [(x, r.height - 1) for x in range(r.width)])):
            open_ = [c for c in cells if r.tiles[c[1]][c[0]] != SOLID]
            if not open_:
                continue
            step = {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}[side]
            walled = []
            for x, y in open_:
                wx, wy = r.at[0] * sw + x + step[0], r.at[1] * sh + y + step[1]
                beyond = world.room_at(math.floor(wx / sw), math.floor(wy / sh))
                if beyond is None:
                    out.append(f"room {r.key}: its {side} edge is open but no room lies beyond it")
                    break
                if beyond.tiles[wy - beyond.at[1] * sh][wx - beyond.at[0] * sw] == SOLID:
                    walled.append((x, y, beyond.key))
            if walled:
                x, y, key = walled[0]
                out.append(f"room {r.key}: its {side} edge opens onto a wall of room {key} "
                           f"(at column {x + 1}, row {y + 1})")
    return out


# --------------------------------------------------------------------------------------------- play
@dataclass
class Controls:
    """What's held this frame: the arrows, ``jump`` (held), and the presses this frame
    (``jumped``, ``strike``, ``dash``); ``shield`` while held."""
    left: bool = False
    right: bool = False
    up: bool = False
    down: bool = False
    jump: bool = False
    jumped: bool = False
    strike: bool = False
    dash: bool = False
    shield: bool = False


@dataclass
class Hero:
    """Where the hero is (``x``, ``y``: the middle of her feet, in tiles), how she's moving, her
    hearts, and what she's doing (``state``: stand, run, jump, fall, cling, dash, strike, hurt)."""
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    face: int = 1
    hp: int = 5
    max_hp: int = 5
    ground: bool = False
    jumps: int = 0
    cling: int = 0                    # -1 or 1 while clinging to a wall on that side
    dash_left: float = 0.0
    dash_ready: bool = True
    strike_left: float = 0.0
    strike_rest: float = 0.0
    hurt_left: float = 0.0
    shielding: bool = False
    kick_left: float = 0.0            # pushed off a wall: the arrows wait a moment
    drop_left: float = 0.0            # dropping through a ledge
    safe: tuple[float, float] = (0.0, 0.0)
    state: str = "stand"

    def box(self) -> tuple[float, float, float, float]:
        return (self.x - HERO_W / 2, self.y - HERO_H, self.x + HERO_W / 2, self.y)


@dataclass
class Foe:
    """A foe in the room: its ``kind``, where it is (``x``, ``y``: the middle of its feet), ``hp``,
    which way it faces, and the ``thing`` it came from."""
    kind: FoeKind
    x: float
    y: float
    hp: int
    thing: str = ""
    boss: bool = False
    face: int = -1
    vx: float = 0.0
    vy: float = 0.0
    clock: float = 0.0
    phase: int = 0
    hurt_left: float = 0.0
    home: tuple[float, float] = (0.0, 0.0)

    def box(self) -> tuple[float, float, float, float]:
        w, h = self.kind.size
        return (self.x - w / 2, self.y - h, self.x + w / 2, self.y)


@dataclass
class Bolt:
    """A bolt flying through the room."""
    x: float
    y: float
    vx: float
    vy: float
    life: float = 3.0
    damage: int = 1


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class Vania:
    """A metroidvania being played: the ``world``, the ``room`` she's in, the ``hero``, the
    ``powers`` found, the ``foes`` and ``bolts`` in the room, the rooms ``seen``, and the
    ``events`` of the last step (``("power", "dash")``, ``("hurt", 1)``, ``("room", key)``,
    ``("strike",)``, ``("hit", foe)``, ``("kill", foe)``, ``("break", x, y)``, ``("boss", key)``,
    ``("heart",)``, ``("shrine",)``, ``("jump",)``, ``("land",)``, ``("dash",)``, ``("block",)``,
    ``("dead",)``, ``("won",)``). Keep it with :meth:`save` (done at shrines) and :meth:`load`."""

    def __init__(self, world: World, seed: Any = None):
        self.world = world
        self.rng = random.Random(seed)
        self.powers: list[str] = []
        self.taken: set[str] = set()          # powers and hearts picked up
        self.beaten: set[str] = set()         # bosses (their thing ids)
        self.broken: set[tuple[str, int, int]] = set()
        self.seen: set[str] = set()
        self.events: list[tuple] = []
        self.shrine: tuple[str, float, float] = world.start
        self.time = 0.0
        self.deaths = 0
        room, x, y = world.start
        self.hero = Hero(x, y, hp=world.hearts, max_hp=world.hearts)
        self.room: Room = world.rooms[room]
        self.foes: list[Foe] = []
        self.bolts: list[Bolt] = []
        self.trap_clock = 0.0
        self.resting: set[str] = set()
        self.won = False
        self._enter(self.room, x, y)

    # ------------------------------------------------------------------ the room
    def has(self, power: str) -> bool:
        return power in self.powers

    def tile(self, x: float, y: float) -> str:
        """The tile at (x, y) of the room (past its edge, the tile of the room that lies beyond,
        or '#' where there's none)."""
        tx, ty = math.floor(x), math.floor(y)
        r = self.room
        if 0 <= ty < r.height and 0 <= tx < r.width:
            return self._tile_in(r, tx, ty)
        sw, sh = self.world.screen
        wx, wy = r.at[0] * sw + tx, r.at[1] * sh + ty           # where that is in the whole world
        other = self.world.room_at(math.floor(wx / sw), math.floor(wy / sh))
        if other is None:
            return SOLID
        return self._tile_in(other, wx - other.at[0] * sw, wy - other.at[1] * sh)

    def _tile_in(self, r: Room, tx: int, ty: int) -> str:
        ch = r.tiles[ty][tx]
        if (r.key, tx, ty) in self.broken:
            return "."
        if ch == "B" and self.boss_beaten(r):
            return "."
        return ch

    def solid(self, x: float, y: float) -> bool:
        ch = self.tile(x, y)
        return ch == SOLID or ch == "B" or ch in self.world.gates

    def boss_beaten(self, room: Room) -> bool:
        bosses = [t.id for t in room.things if t.kind == "boss"]
        return bool(bosses) and all(b in self.beaten for b in bosses)

    def dark(self) -> bool:
        """Is the room too dark to see (a dark room, without the light)?"""
        return self.room.dark and not self.has("light")

    def _enter(self, room: Room, x: float, y: float) -> None:
        self.room = room
        self.hero.x, self.hero.y = x, y
        self.hero.safe = (x, y)
        self.seen.add(room.key)
        self.foes = [Foe(self.world.foes[t.foe], t.x + 0.5, t.y + 1.0, self.world.foes[t.foe].hp, t.id,
                         t.kind == "boss", home=(t.x + 0.5, t.y + 1.0))
                     for t in room.things if t.kind in ("foe", "boss") and t.id not in self.beaten]
        self.bolts = []
        self.events.append(("room", room.key))

    def _leave(self) -> bool:
        """Into the next room, if she's gone off an edge; True if she did."""
        h, r = self.hero, self.room
        mid = h.y - HERO_H / 2
        if 0 <= h.x < r.width and 0 <= mid < r.height:
            return False
        sw, sh = self.world.screen
        wx, wy = r.at[0] * sw + h.x, r.at[1] * sh + mid
        nxt = self.world.room_at(math.floor(wx / sw), math.floor(wy / sh))
        if nxt is None or nxt is r:
            h.x = min(max(h.x, 0.4), r.width - 0.4)       # nowhere to go: the edge holds her
            return False
        nx = min(max(wx - nxt.at[0] * sw, 0.4), nxt.width - 0.4)
        ny = wy - nxt.at[1] * sh + HERO_H / 2
        vx, vy = h.vx, h.vy
        self._enter(nxt, nx, ny)
        h.vx, h.vy = vx, vy
        return True

    # ------------------------------------------------------------------ moving
    def _move_x(self, h: Hero, dx: float) -> bool:
        """Move sideways, stopping at walls; True if a wall stopped her."""
        if not dx:
            return False
        h.x += dx
        x0, y0, x1, y1 = h.box()
        edge = x1 if dx > 0 else x0
        for ty in range(math.floor(y0 + 0.05), math.floor(y1 - 0.05) + 1):
            if self.solid(edge, ty + 0.5):
                tx = math.floor(edge)
                h.x = tx - HERO_W / 2 - 0.001 if dx > 0 else tx + 1 + HERO_W / 2 + 0.001
                return True
        return False

    def _move_y(self, h: Hero, dy: float, through: bool) -> bool:
        """Move up or down, stopping on floors (and ledges, falling onto them); True if stopped."""
        if not dy:
            return False
        before = h.y
        h.y += dy
        x0, y0, x1, y1 = h.box()
        for tx in range(math.floor(x0 + 0.05), math.floor(x1 - 0.05) + 1):
            if dy > 0:
                ty = math.floor(y1)
                ch = self.tile(tx + 0.5, y1)
                ledge = ch == "=" and not through and before <= ty + 0.001
                if self.solid(tx + 0.5, y1) or ledge:
                    h.y = ty
                    return True
            elif self.solid(tx + 0.5, y0):
                h.y = math.floor(y0) + 1 + HERO_H
                return True
        return False

    def _mantle(self, h: Hero, side: int) -> bool:
        """With the climb power, pull up onto the top of a wall just above her feet."""
        x = h.x + side * (HERO_W / 2 + 0.08)
        if not self.solid(x, h.y - 0.3):
            return False
        top = math.floor(h.y - 0.3)
        while self.solid(x, top - 0.5):                    # up the wall to its top (in the room above too)
            top -= 1
            if h.y - top > 1.9:
                return False
        if h.y - top > 1.9:
            return False
        nx = math.floor(x) + 0.5 + side * 0.1
        if any(self.solid(nx + dx, top - 0.5 - dy) for dx in (-0.3, 0.3) for dy in (0, 1)):
            return False
        h.x, h.y, h.vx, h.vy = nx, float(top), 0.0, 0.0
        h.ground, h.cling, h.jumps, h.dash_ready = True, 0, 0, True
        return True

    def _wall(self, h: Hero, side: int) -> bool:
        x = h.x + side * (HERO_W / 2 + 0.08)
        return self.solid(x, h.y - HERO_H * 0.3) and self.solid(x, h.y - HERO_H * 0.8)

    def step(self, dt: float, c: Controls | None = None) -> None:
        """One step of ``dt`` seconds with ``c`` held."""
        self.events = []
        if self.won:
            return
        c = c or Controls()
        dt = min(dt, 0.05)
        self.time += dt
        h = self._hero(dt, c)
        if self._leave():
            return
        self._touch(h)
        self._foes(dt, h)
        self._bolts(dt, h)
        self._traps(dt)
        if h.hp <= 0:
            self._die()

    def _hero(self, dt: float, c: Controls) -> Hero:
        h = self.hero
        h.hurt_left = max(0.0, h.hurt_left - dt)
        h.strike_left = max(0.0, h.strike_left - dt)
        h.strike_rest = max(0.0, h.strike_rest - dt)
        h.shielding = c.shield and self.has("shield") and h.ground
        want = (1 if c.right else 0) - (1 if c.left else 0)
        if want:
            h.face = want
        if c.dash and self.has("dash") and h.dash_ready and h.dash_left <= 0:
            h.dash_left, h.dash_ready, h.cling = DASH_TIME, False, 0
            self.events.append(("dash",))
        if h.dash_left > 0:                                    # dashing: straight and fast
            h.dash_left -= dt
            h.vx, h.vy = DASH_SPEED * h.face, 0.0
        else:
            speed = RUN * (0.35 if h.shielding else 1.0)
            h.kick_left = max(0.0, h.kick_left - dt)
            h.drop_left = max(0.0, h.drop_left - dt)
            if h.hurt_left < HURT_TIME - 0.25 and h.kick_left <= 0:
                h.vx = want * speed
            if c.jumped and c.down and h.ground and self.tile(h.x, h.y + 0.05) == "=":
                h.drop_left, h.ground = 0.25, False            # down through the ledge
                h.y += 0.05
            elif c.jumped:
                if h.ground:
                    h.vy, h.ground = -JUMP, False
                    h.jumps = 1
                    self.events.append(("jump",))
                elif h.cling:                                  # off the wall, away from it
                    h.vy, h.vx = -JUMP * 0.95, -h.cling * WALL_KICK
                    h.face, h.cling, h.jumps, h.kick_left = -h.cling, 0, 1, 0.16
                    self.events.append(("jump",))
                elif self.has("double") and h.jumps < 2:
                    h.vy, h.jumps = -JUMP * 0.9, 2
                    self.events.append(("jump",))
            if h.vy < 0 and not c.jump:
                h.vy = max(h.vy, -JUMP * 0.45)                 # let go early, a shorter jump
            h.vy = min(FALL, h.vy + GRAVITY * dt)
            if h.cling:
                h.vy = min(h.vy, CLING_FALL)
        was_ground = h.ground
        if self._move_x(h, h.vx * dt):
            h.vx = 0.0 if h.dash_left <= 0 else h.vx
            if h.dash_left > 0:
                h.dash_left = 0.0
        stopped = self._move_y(h, h.vy * dt, through=h.drop_left > 0)
        if stopped and h.vy > 0:
            h.ground, h.jumps, h.vy, h.dash_ready, h.cling = True, 0, 0.0, True, 0
            if not was_ground:
                self.events.append(("land",))
        else:
            if stopped:
                h.vy = 0.0
            h.ground = self.solid(h.x - HERO_W / 2 + 0.05, h.y + 0.05) or self.solid(h.x + HERO_W / 2 - 0.05, h.y + 0.05) \
                or (self.tile(h.x, h.y + 0.05) == "=" and abs(h.y - round(h.y)) < 0.01 and h.vy >= 0
                    and h.drop_left <= 0)
            if h.ground:
                h.jumps, h.dash_ready = 0, True
        if self.has("climb") and not h.ground and h.dash_left <= 0:
            side = want or h.cling
            h.cling = side if side and self._wall(h, side) and h.vy > -JUMP * 0.5 else 0
            if side and not h.cling and self._mantle(h, side):      # over the top of the wall
                self.events.append(("land",))
        else:
            h.cling = 0
        if h.ground and not self._spiked(h, margin=0.6):
            h.safe = (h.x, h.y)
        if c.strike and h.strike_rest <= 0 and not h.shielding:
            h.strike_left, h.strike_rest = STRIKE_TIME, STRIKE_REST
            self.events.append(("strike",))
            self._strike(h)
        h.state = ("hurt" if h.hurt_left > HURT_TIME - 0.3 else "dash" if h.dash_left > 0 else
                   "strike" if h.strike_left > 0 else "cling" if h.cling else
                   ("shield" if h.shielding else "run" if want else "stand") if h.ground else
                   "jump" if h.vy < 0 else "fall")
        return h

    def strike_box(self) -> tuple[float, float, float, float]:
        h = self.hero
        x0 = h.x + (HERO_W / 2 if h.face > 0 else -HERO_W / 2 - 1.7)
        return (x0, h.y - HERO_H + 0.1, x0 + 1.7, h.y - 0.2)

    def _strike(self, h: Hero) -> None:
        box = self.strike_box()
        for f in self.foes:
            if f.hp > 0 and _overlap(box, f.box()):
                f.hp -= 1
                f.hurt_left = 0.25
                f.x += h.face * (0.3 if f.boss else 0.8)
                self.events.append(("hit", f))
                if f.hp <= 0:
                    self._kill(f)
        for ty in range(math.floor(box[1]), math.floor(box[3]) + 1):
            for tx in range(math.floor(box[0]), math.floor(box[2]) + 1):
                ch = self.tile(tx, ty)
                need = self.world.gates.get(ch)
                if need is not None:
                    if self.has(need):
                        self.broken.add((self.room.key, tx, ty))
                        self.events.append(("break", tx, ty))
                    else:
                        self.events.append(("clang", tx, ty))

    def _kill(self, f: Foe) -> None:
        self.events.append(("kill", f))
        if f.boss:
            self.beaten.add(f.thing)
            self.events.append(("boss", f.thing))
            final = self.world.final
            if final and f.kind.key == final or not final and not any(
                    t.kind == "boss" and t.id not in self.beaten for r in self.world.rooms.values() for t in r.things):
                self.won = True
                self.events.append(("won",))

    def _touch(self, h: Hero) -> None:
        box = h.box()
        for t in self.room.things:
            if t.kind in ("power", "heart") and t.id not in self.taken and _overlap(box, (t.x, t.y, t.x + 1, t.y + 1)):
                self.taken.add(t.id)
                if t.kind == "power":
                    if t.power not in self.powers:
                        self.powers.append(t.power)
                    self.events.append(("power", t.power))
                else:
                    h.max_hp += 1
                    h.hp = h.max_hp
                    self.events.append(("heart",))
            elif t.kind == "shrine":
                at = _overlap(box, (t.x - 0.5, t.y - 1, t.x + 1.5, t.y + 1))
                if at and t.id not in self.resting:        # arriving at it: rest
                    h.hp = h.max_hp
                    self.shrine = (self.room.key, t.x + 0.5, t.y + 1)
                    self.events.append(("shrine",))
                (self.resting.add if at else self.resting.discard)(t.id)
        if self._spiked(h) and h.hurt_left <= 0:
            self._hurt(1, None)
            h.x, h.y = h.safe
            h.vx = h.vy = 0.0

    def _spiked(self, h: Hero, margin: float = 0.0) -> bool:
        """Are her feet on (or within ``margin`` of) spikes?"""
        x0, _, x1, _ = h.box()
        return any(self.tile(x, h.y - 0.3) == "^" for x in (x0 + 0.1 - margin, h.x, x1 - 0.1 + margin))

    def _hurt(self, n: int, from_x: float | None) -> bool:
        """Lose ``n`` hearts, unless the shield's up towards ``from_x``; True if hurt."""
        h = self.hero
        if h.hurt_left > 0 or n <= 0:
            return False
        if h.shielding and from_x is not None and (from_x - h.x) * h.face > 0:
            self.events.append(("block",))
            h.vx = -h.face * 3
            return False
        h.hp -= n
        h.hurt_left = HURT_TIME
        h.vy = -JUMP * 0.4
        if from_x is not None:
            h.vx = 6.0 if h.x >= from_x else -6.0
        self.events.append(("hurt", n))
        return True

    def _die(self) -> None:
        self.deaths += 1
        self.events.append(("dead",))
        room, x, y = self.shrine
        h = self.hero
        h.hp, h.vx, h.vy, h.hurt_left, h.cling, h.dash_left = h.max_hp, 0.0, 0.0, 0.0, 0, 0.0
        self._enter(self.world.rooms[room], x, y)

    # ------------------------------------------------------------------ the others in the room
    def _foe_solid(self, x: float, y: float) -> bool:
        return self.solid(x, y) or self.tile(x, y) == "^"

    def _foes(self, dt: float, h: Hero) -> None:
        for f in self.foes:
            if f.hp <= 0:
                continue
            f.clock += dt
            f.hurt_left = max(0.0, f.hurt_left - dt)
            move = f.kind.move
            if f.boss:
                move = ("walk", "jump", "turret")[f.phase % 3]
                if f.clock > 3.2:
                    f.clock, f.phase = 0.0, f.phase + 1
            dx = h.x - f.x
            if move == "walk":
                step = f.face * f.kind.speed * dt * (1.6 if f.boss else 1.0)
                if f.boss:
                    f.face = 1 if dx > 0 else -1
                ahead = f.x + f.face * (f.kind.size[0] / 2 + 0.1)
                if self._foe_solid(ahead, f.y - 0.5) or not self.solid(ahead, f.y + 0.5) and not f.boss:
                    f.face = -f.face
                elif not self._foe_solid(f.x + step + f.face * f.kind.size[0] / 2, f.y - 0.5):
                    f.x += step
            elif move == "fly":
                d = math.hypot(dx, (h.y - 1) - (f.y - 0.5)) or 1
                if d < 12:
                    tx, ty = f.x + dx / d * f.kind.speed * dt, f.y + ((h.y - 1) - (f.y - 0.5)) / d * f.kind.speed * dt
                    ty += math.sin(f.clock * 4) * 0.02
                    if not self.solid(tx, ty - 0.5):
                        f.x, f.y = tx, ty
                f.face = 1 if dx > 0 else -1
            elif move == "jump":
                f.vy = min(FALL, f.vy + GRAVITY * dt)
                if f.clock > 1.4 and self.solid(f.x, f.y + 0.1):
                    f.clock, f.vy = 0.0, -JUMP * (0.8 if f.boss else 0.6)
                    f.face = 1 if dx > 0 else -1
                    f.vx = f.face * f.kind.speed * (1.5 if f.boss else 1.0)
                nx = f.x + f.vx * dt
                if not self.solid(nx + f.face * f.kind.size[0] / 2, f.y - 0.5):
                    f.x = nx
                ny = f.y + f.vy * dt
                if self.solid(f.x, ny):
                    f.y, f.vy, f.vx = math.floor(ny), 0.0, 0.0
                else:
                    f.y = ny
            elif move == "turret":
                f.face = 1 if dx > 0 else -1
                every = 0.7 if f.boss else 2.0
                if f.clock % every < dt and abs(dx) < 16:
                    sy = f.y - f.kind.size[1] * 0.6
                    d = math.hypot(dx, (h.y - 1) - sy) or 1
                    spread = (-0.25, 0.0, 0.25) if f.boss else (0.0,)
                    for s in spread:
                        ang = math.atan2((h.y - 1) - sy, dx) + s
                        self.bolts.append(Bolt(f.x, sy, math.cos(ang) * BOLT_SPEED, math.sin(ang) * BOLT_SPEED,
                                               damage=f.kind.damage))
                    self.events.append(("shoot",))
            if f.kind.damage and _overlap(h.box(), f.box()):
                self._hurt(f.kind.damage, f.x)

    def _bolts(self, dt: float, h: Hero) -> None:
        keep = []
        for b in self.bolts:
            b.x += b.vx * dt
            b.y += b.vy * dt
            b.life -= dt
            if b.life <= 0 or self.solid(b.x, b.y):
                continue
            if _overlap(h.box(), (b.x - 0.15, b.y - 0.15, b.x + 0.15, b.y + 0.15)):
                self._hurt(b.damage, b.x - b.vx)
                continue
            keep.append(b)
        self.bolts = keep

    def _traps(self, dt: float) -> None:
        self.trap_clock += dt
        if self.trap_clock < 1.8:
            return
        self.trap_clock = 0.0
        for ty, row in enumerate(self.room.tiles):
            for tx, ch in enumerate(row):
                if ch in "<>":
                    d = 1 if ch == ">" else -1
                    self.bolts.append(Bolt(tx + 0.5 + d * 0.6, ty + 0.5, d * BOLT_SPEED, 0.0))

    # ------------------------------------------------------------------ keeping it
    def save(self) -> dict[str, Any]:
        """The game as plain data: what's been found, beaten, broken and seen, and the last shrine."""
        return {"shrine": list(self.shrine), "powers": list(self.powers), "taken": sorted(self.taken),
                "beaten": sorted(self.beaten), "broken": sorted([list(b) for b in self.broken]),
                "seen": sorted(self.seen), "max_hp": self.hero.max_hp, "time": round(self.time, 2),
                "deaths": self.deaths}

    @classmethod
    def load(cls, world: World, data: Mapping[str, Any]) -> "Vania":
        """A game from :meth:`save`'s data, at its last shrine.

        :raises HearthValueError: if it doesn't fit the world
        """
        try:
            g = cls(world)
            room, x, y = data["shrine"]
            if room not in world.rooms:
                raise KeyError(room)
            g.powers = [str(p) for p in data.get("powers", [])]
            g.taken, g.beaten = set(data.get("taken", [])), set(data.get("beaten", []))
            g.broken = {(str(r), int(x_), int(y_)) for r, x_, y_ in data.get("broken", [])}
            g.seen = set(data.get("seen", [])) & set(world.rooms)
            g.hero.max_hp = g.hero.hp = int(data.get("max_hp", world.hearts))
            g.time, g.deaths = float(data.get("time", 0)), int(data.get("deaths", 0))
            g.shrine = (room, float(x), float(y))
            g._enter(world.rooms[room], float(x), float(y))
        except (KeyError, TypeError, ValueError) as e:
            raise HearthValueError("the saved game doesn't fit this world", hint=str(e)) from e
        return g

    def map_rooms(self) -> list[tuple[Room, bool]]:
        """The rooms to show on the map, each with whether it's been seen: those seen, and with
        the power ``map``, every room of an area she's been in."""
        areas = {self.world.rooms[k].area for k in self.seen}
        out = []
        for r in self.world.rooms.values():
            if r.key in self.seen:
                out.append((r, True))
            elif self.has("map") and r.area in areas:
                out.append((r, False))
        return out


# --------------------------------------------------------------------------------------------- screen
#: A plain hero (16 × 24, facing right) and colours, until a game draws its own.
_HERO = ("......oooo......", ".....oHHHHo.....", "....oHHHHHHo....", "....oHSSSSHo....", "....oHSoSoHo....",
         "....oHSSSSHo....", ".....oSSSSo.....", "....ooBBBBoo....", "...oBBBBBBBBo...", "..oBBoBBBBoBBo..",
         "..oBo.BBBB.oBo..", "..oSo.BBBB.oSo..", "...o.oBBBBo.o...", ".....oBBBBo.....", ".....oVVVVo.....",
         "....oVVoVVVo....", "....oVVooVVo....", "....oVo..oVo....", "....oVo..oVo....", "....oVo..oVo....",
         "....oVo..oVo....", "...ooKo..oKoo...", "...oKKo..oKKo...", "...ooo....ooo...")
_HERO_PAL = {"o": "#120c14", "H": "#e8ecf4", "S": "#f0c8b0", "B": "#6a5a8a", "V": "#3e3458", "K": "#1a1420"}
_FOE = ("..oooooo..", ".oXXXXXXo.", "oXXXXXXXXo", "oXIXXXXIXo", "oXXXXXXXXo", "oXXXXXXXXo", ".oXXXXXXo.",
        ".oXo..oXo.", "..o....o..")
_FOE_PAL = {"o": "#0a0810", "X": "#2c2638", "I": "#ff5ac8"}
#: The games' sounds for what happens (``VaniaScene(sound=lambda e: play(SOUNDS[e]))``).
SOUNDS = {"jump": "whoosh", "strike": "whoosh", "hit": "clash", "hurt": "hurt", "power": "powerup", "heart": "chime",
          "shrine": "chime", "kill": "explosion", "boss": "win", "break": "explosion", "clang": "thud", "dash": "whoosh",
          "block": "bump", "shoot": "laser", "dead": "defeat", "won": "win"}


def _spikes(c, colour: str, x0: int, y0: int, w: int, h: int) -> None:
    """A tile of spikes: pointed teeth with red tips, two to a tile, that still read as teeth when
    the tile is only a few pixels across."""
    if w <= 0 or h <= 0:
        return
    tall = max(2, round(h * 0.75))                             # at least two pixels, so a point shows
    teeth = 2 if w >= 6 else 1                               # a tooth needs three columns to have a point
    span = w / teeth
    tip = "#ff4a6a"
    for i in range(w):
        p = ((i + 0.5) % span) / span                          # where in its tooth this column is, 0..1
        up = max(1, round(tall * (1 - abs(p - 0.5) * 2)))      # a triangle, never less than a pixel
        c.fill(_mix(colour, "#000000", 0.35), x0 + i, y0 + h - 1, 1, 1)
        c.fill(colour, x0 + i, y0 + h - up, 1, up)
        if up >= tall - 1 and up >= 2:
            c.fill(tip, x0 + i, y0 + h - up, 1, 1)               # the points glint red


TILE_COLOURS = {"#": "#2a2436", "=": "#6a5a7a", "^": "#c8c0d8", "B": "#5a1a3a", "<": "#7a3aa8", ">": "#7a3aa8"}


@dataclass
class VaniaArt:
    """How a metroidvania looks: ``hero(state, frame)`` and ``foe(art, frame)`` give pixel rows (or
    ``(rows, palette)``), facing right; ``tiles`` colours each kind of tile (a colour, or a function
    ``(canvas, x, y, w, h, tile, t)`` that paints it); ``backdrop(canvas, t, area)`` paints behind a
    room; ``thing(kind, power, frame)`` gives a power's, heart's or shrine's picture (or None for a
    plain one); ``palette`` colours rows given without one; ``fps`` plays the frames; and
    ``area_tiles`` gives an area its own tiles (``{"vaults": {"#": "#2a3442"}}``)."""
    hero: Any = None
    foe: Any = None
    tiles: dict[str, Any] = field(default_factory=dict)
    backdrop: Any = None
    thing: Any = None
    palette: dict[str, str] = field(default_factory=dict)
    fps: float = 8.0
    gate_colours: dict[str, str] = field(default_factory=dict)
    area_tiles: dict[str, dict[str, Any]] = field(default_factory=dict)   # an area's own tiles, over ``tiles``
    hero_tiles: float = 2.0           # how tall the hero is drawn, in tiles
    zoom: float = 1.0                 # how close the camera starts (1: a whole screen fills the view)


def _pic(value: Any, palette: dict[str, str]) -> tuple[Sequence[str], dict[str, str]]:
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[1], dict):
        return value[0], value[1]
    return value, palette


def _mix(a: str, b: str, t: float) -> str:
    try:
        ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
        rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    except (ValueError, IndexError):
        return a
    t = max(0.0, min(1.0, t))
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


class VaniaScene(Scene):
    """A metroidvania played on screen: the room in pixels following the hero, hearts and powers
    along the top, a map on ``tab``. ``art`` draws it (:class:`VaniaArt`), ``sound(name)`` is
    called for what happens (jump, strike, hit, hurt, power, ...), ``music(name)`` for each
    area's song, ``store`` keeps the game at every shrine under ``name``, and ``keys`` names
    the keys (jump, strike, dash, shield, map).

    Keys: ←→ run, ↓ with jump drops through a ledge, space (or z) jumps, x strikes, c dashes, s
    raises the shield, tab shows the map, + and - bring the camera closer or further, m changes
    the picture's pixels, esc leaves (the game is kept at the last shrine).

    With a kept game it first asks whether to carry on or start over (asking again before
    anything is lost); :meth:`on_new_game` is called whenever a game starts from the beginning."""

    animated = True
    key_releases = True
    key_latch = 0.2

    def __init__(self, world: World, art: VaniaArt | None = None, sound: Any = None, music: Any = None,
                 store: Any = None, name: str = "vania", back: Any = None, mode: str | None = None,
                 titles: Mapping[str, str] | None = None, seed: Any = None):
        self.world, self.art = world, art or VaniaArt()
        self.sound, self.music, self.store, self.name, self.back = sound, music, store, name, back
        self.titles = dict(titles or {})                  # a power's name → what's shown when it's found
        self.mode = mode or pixel_mode()
        self.seed = seed
        kept = self._load()
        self.game = kept or Vania(world, seed)
        # a kept game that's got anywhere asks first: carry on, or start over
        self.asking = "start" if kept is not None and (kept.seen - {kept.room.key} or kept.powers) else ""
        self.choice = 0
        self.t = 0.0
        self.jumped = self.struck = self.dashed = False
        self.going, self.going_at, self.carry = 0, -9.0, 0   # the last arrow pressed, and which way a jump carries
        self.carry_at = -9.0                                 # when that jump was pressed
        self.zoom = self.art.zoom
        self.showing_map = False
        self.flash, self.flash_left = "", 0.0
        self.shake = 0.0
        self.end_left = 0.0
        self.area = ""
        if not self.asking:
            self.on_new_game() if kept is None or not kept.seen - {kept.room.key} else None

    def on_new_game(self) -> None:
        """Called when a game starts from the beginning (a game of your own can say what's going on)."""

    def start_over(self) -> None:
        """Forget the kept game and start again from the beginning."""
        if self.store is not None:
            try:
                self.store.delete(self.name)
            except HearthglyphException:
                pass
        self.game = Vania(self.world, self.seed)
        self.asking, self.choice, self.showing_map, self.end_left = "", 0, False, 0.0
        self.flash, self.flash_left = "", 0.0
        self._song()
        self.on_new_game()

    # ------------------------------------------------------------------ keeping it
    def _load(self) -> Vania | None:
        if self.store is None:
            return None
        try:
            data = self.store.load(self.name, default=None)
            return Vania.load(self.world, data) if data else None
        except HearthglyphException:
            return None

    def _keep(self) -> None:
        if self.store is not None:
            try:
                self.store.save(self.name, self.game.save())
            except HearthglyphException:
                pass

    def on_enter(self) -> None:
        self._song()

    def _song(self) -> None:
        area = self.game.room.area
        if area != self.area:
            self.area = area
            if self.music is not None:
                self.music(area)

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    # ------------------------------------------------------------------ keys
    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None) if hasattr(self, "app") else None
        return bool(held and held.is_held(name))

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if self.asking:
            return self._answer(k)
        if k in ("left", "right"):
            held = getattr(self.app, "held", None)
            other = "right" if k == "left" else "left"
            if held is not None and not held.releases:
                held.release(other)                        # turn round at once without key releases
            self.going = -1 if k == "left" else 1
            self.going_at = self.t
            return True
        if self.game.won and self.end_left <= 0:
            if k in ("enter", "escape", " ", "space"):
                self.leave()
            return True
        if k in ("space", " ", "z", "up"):
            self.jumped = True
            h = self.game.hero
            if self.held("left") or self.held("right") or self.t - self.going_at < 0.6 or abs(h.vx) > 1:
                self.carry = self.going if self.t - self.going_at < 0.6 or not h.vx else (1 if h.vx > 0 else -1)
                self.carry_at = self.t
        elif k == "x":
            self.struck = True
        elif k == "c":
            if self.game.has("dash"):
                self.dashed = True
            else:
                self._not_yet("dash")
        elif k == "s" and not self.game.has("shield"):
            self._not_yet("shield")
        elif k == "tab":
            self.showing_map = not self.showing_map
        elif k in ("+", "=", "-"):
            self.zoom = min(2.5, self.zoom + 0.25) if k != "-" else max(1.0, self.zoom - 0.25)
            self._say(tr("zoom {n}×", n=f"{self.zoom:g}"), 1.2)
        elif k == "m":
            modes = list(pixel_modes())
            self.mode = modes[(modes.index(self.mode) + 1) % len(modes)] if self.mode in modes else modes[0]
            self._say(tr("pixels: {mode}", mode=self.mode))
        elif k == "escape":
            if self.showing_map:
                self.showing_map = False
            else:
                self.leave()
        else:
            return k in ("down", "s")
        return True

    def _answer(self, k: str) -> bool:
        if k in ("up", "down", "tab"):                     # not ←→: a run key held as it opens mustn't choose
            self.choice = 1 - self.choice
        elif k in ("1", "2"):
            self.choice = int(k) - 1
            k = "enter"
        if k in ("enter", " ", "space"):
            if self.asking == "start":
                if self.choice == 0:
                    self.asking = ""                       # carry on from the last shrine
                else:
                    self.asking, self.choice = "sure", 0   # ask again, "no" first
            elif self.choice == 1:
                self.start_over()
            else:
                self.asking, self.choice = "start", 1
        elif k == "escape":
            if self.asking == "sure":
                self.asking, self.choice = "start", 1
            else:
                self.leave()
        return True

    def _say(self, text: str, seconds: float = 2.5) -> None:
        self.flash, self.flash_left = text, seconds

    def _not_yet(self, power: str) -> None:
        self._say(tr("Not yet: {power} is still to be found", power=tr(self.titles.get(power, power))), 2.0)

    # ------------------------------------------------------------------ time passing
    def update(self, dt: float) -> None:
        self.t += dt
        self.flash_left = max(0.0, self.flash_left - dt)
        self.shake = max(0.0, self.shake - dt * 3)
        if self.asking:                                    # nothing moves while it asks
            self.jumped = self.struck = self.dashed = False
            return
        if self.game.won:
            self.end_left = max(0.0, self.end_left - dt)
            return
        if self.showing_map:
            self.jumped = self.struck = self.dashed = False
            return
        left, right = self.held("left"), self.held("right")
        held = getattr(self.app, "held", None) if hasattr(self, "app") else None
        h = self.game.hero
        if h.ground and h.vy >= 0 and self.t - self.carry_at > 0.15:
            self.carry = 0                                     # landed (not the jump just pressed)
        elif self.carry and not (held is not None and held.releases):
            # Where the terminal can't say a key's been let go, pressing space stops the arrow's repeat
            # and it looks let go: in the air she keeps going the way she jumped, until the other arrow.
            if self.carry < 0 and not right:
                left = True
            elif self.carry > 0 and not left:
                right = True
        c = Controls(left=left, right=right, up=self.held("up"), down=self.held("down"),
                     jump=self.held("space") or self.held(" ") or self.held("z") or self.held("up"),
                     jumped=self.jumped, strike=self.struck, dash=self.dashed, shield=self.held("s"))
        self.jumped = self.struck = self.dashed = False
        self.game.step(dt, c)
        for ev in self.game.events:
            self._react(ev)

    def _react(self, ev: tuple) -> None:
        kind = ev[0]
        if self.sound is not None and kind not in ("room", "land"):
            self.sound(kind)
        if kind == "power":
            name = self.titles.get(ev[1], ev[1])
            self._say(tr("Found: {power}", power=tr(name)), 4.0)
        elif kind == "heart":
            self._say(tr("One more heart"))
        elif kind == "shrine":
            self._say(tr("Rested at the shrine: kept"))
            self._keep()
        elif kind == "hurt":
            self.shake = 0.3
        elif kind == "boss":
            self.shake = 0.6
            self._say(tr("The way opens"))
            self._keep()
        elif kind == "dead":
            self._say(tr("Back at the last shrine"))
        elif kind == "clang":
            self._say(tr("It needs a stronger strike"), 1.5)
        elif kind == "room":
            self._song()
            room = self.world.rooms[ev[1]]
            if room.hint and not self.game.has(room.hint[0]):
                self._say(tr(room.hint[1]), 5.0)
            elif room.name:
                self._say(tr(room.name), 2.0)
        elif kind == "won":
            self.end_left = 1.5
            self._keep()

    # ------------------------------------------------------------------ drawing
    def _frame(self) -> int:
        return 0 if reduce_motion() else int(self.t * self.art.fps)

    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        g = self.game
        r = g.room
        view_h = max(1, H - 2)
        c = PixelCanvas.for_cells(W, view_h, self.mode, fill="#06050a")
        sw, sh = self.world.screen
        th_px = max(1.0, c.height / sh) * self.zoom            # a tile's height, in pixels (zoom 1: a screen fills the view)
        tw_px = th_px * c.aspect                               # and its width, so tiles are square on screen
        vw, vh = c.width / tw_px, c.height / th_px             # the view, in tiles
        h = g.hero
        cx = min(max(h.x - vw / 2, 0), max(0, r.width - vw)) if r.width > vw else (r.width - vw) / 2
        cy = min(max(h.y - 1 - vh / 2, 0), max(0, r.height - vh)) if r.height > vh else (r.height - vh) / 2
        if self.shake and not reduce_motion():
            cx += math.sin(self.t * 70) * self.shake * 0.4

        def px(x: float) -> float:
            return (x - cx) * tw_px

        def py(y: float) -> float:
            return (y - cy) * th_px
        if self.art.backdrop is not None:
            self.art.backdrop(c, self.t, r.area)
        for ty in range(max(0, math.floor(cy)), min(r.height, math.ceil(cy + vh) + 1)):
            for tx in range(max(0, math.floor(cx)), min(r.width, math.ceil(cx + vw) + 1)):
                ch = g.tile(tx, ty)
                if ch in (".", " "):
                    continue
                paint = (self.art.area_tiles.get(r.area, {}).get(ch) or self.art.tiles.get(ch)
                         or self.art.gate_colours.get(ch) or TILE_COLOURS.get(ch) or "#8a6aa8")
                x0, y0 = round(px(tx)), round(py(ty))
                w_, h_ = round(px(tx + 1)) - x0, round(py(ty + 1)) - y0
                if callable(paint):
                    paint(c, x0, y0, w_, h_, ch, self.t)
                elif ch == "^":
                    _spikes(c, paint, x0, y0, w_, h_)
                elif ch == "=":
                    c.fill(paint, x0, y0, w_, max(1, h_ // 3))
                else:
                    c.fill(paint, x0, y0, w_, h_)
                    if ch in "#B" and g.tile(tx, ty - 1) in (".", " ", "=", "^"):
                        c.fill(_mix(paint, "#ffffff", 0.25), x0, y0, w_, 1)   # light on a floor's top
        for t in r.things:                                     # what's to be found
            if t.kind in ("power", "heart") and t.id in g.taken or t.kind in ("foe", "boss"):
                continue
            pic = self.art.thing(t.kind, t.power, self._frame()) if self.art.thing else None
            if pic is not None:
                rows, pal = _pic(pic, self.art.palette)
                self._blit(c, rows, pal, px(t.x), py(t.y - 0.6), tw_px * 1.6, th_px * 1.6)
                continue
            glow = 0.5 + 0.5 * math.sin(self.t * 4)
            colour = {"power": _mix("#ff3aa8", "#ffe2f4", glow), "heart": "#ff5a6a",
                      "shrine": _mix("#62d8f8", "#ffffff", glow * 0.5)}[t.kind]
            if t.kind == "shrine":
                c.fill("#8a90a4", round(px(t.x)), round(py(t.y + 0.3)), round(tw_px), round(th_px * 0.7))
                c.circle(px(t.x + 0.5), py(t.y), max(1, th_px * 0.4), colour, fill=True)
            else:
                c.circle(px(t.x + 0.5), py(t.y + 0.5), max(1, th_px * 0.45), colour, fill=True)
        for f in g.foes:                                       # the foes
            if f.hp <= 0:
                continue
            rows, pal = _pic(self.art.foe(f.kind.art, self._frame()) if self.art.foe else (_FOE, _FOE_PAL),
                             self.art.palette)
            if f.hurt_left > 0:
                pal = {k: _mix(v, "#ffffff", 0.7) for k, v in pal.items()}
            w_, h_ = f.kind.size
            self._blit(c, rows, pal, px(f.x - w_ / 2), py(f.y - h_), tw_px * w_, th_px * h_, flip=f.face < 0)
        for b in g.bolts:
            c.circle(px(b.x), py(b.y), max(1, th_px * 0.25), "#ff8ad0", fill=True)
        hero = self.art.hero(h.state, self._frame()) if self.art.hero else (_HERO, _HERO_PAL)
        rows, pal = _pic(hero, self.art.palette)
        if h.hurt_left > 0 and int(self.t * 16) % 2:
            pal = {k: _mix(v, "#ffffff", 0.6) for k, v in pal.items()}
        wide = max((len(r_) for r_ in rows), default=1)
        hh = self.art.hero_tiles
        hw = hh * wide / max(1, len(rows))
        self._blit(c, rows, pal, px(h.x - hw / 2), py(h.y - hh), tw_px * hw, th_px * hh, flip=h.face < 0)
        if h.strike_left > 0:                                  # the blade's sweep
            x0, y0, x1, y1 = g.strike_box()
            for i in range(9):
                a = -1.2 + i * 0.3
                ex = (x0 + x1) / 2 + math.cos(a) * 0.9 * h.face
                ey = (y0 + y1) / 2 + math.sin(a) * 0.8
                c.circle(px(ex), py(ey), max(1, th_px * 0.2), "#ff3aa8" if i % 2 else "#ffe2f4", fill=True)
        if h.shielding:
            sx = h.x + h.face * 0.7
            for i in range(-3, 4):
                c.set(round(px(sx)), round(py(h.y - 1 + i * 0.25)), "#ff8ad0")
        if g.dark():                                           # a dark room: only what's near her shows
            hx, hy = px(h.x), py(h.y - 1)
            reach = th_px * 3.2
            for y in range(c.height):
                for x in range(c.width):
                    d = math.hypot((x - hx) / c.aspect, y - hy)
                    if d > reach:
                        c.set(x, y, "#020103" if d > reach * 1.3 else None if (x + y) % 2 else "#020103")
        c.draw(s, 0, 1)
        self._hud(s, th)
        if self.showing_map:
            self._map(s, th)
        if self.game.won:
            box = Rect(0, 0, W, H).centered(min(46, W), min(7, H))
            inner = panel(s, box, self.world.title, focus=True)
            inner.text(0, 0, tr("The last of them falls."), th.accent)
            inner.text(0, 1, tr("Powers {n} of {total} · deaths {d}", n=len(g.powers), total=len(self.world.powers()),
                                d=g.deaths)[:inner.width], th.text)
            inner.text(0, inner.height - 1, tr("enter: leave"), th.muted)
        if self.asking:
            self._ask(s, th)
            return
        hints = [("←→", "run"), ("space", "jump"), ("x", "strike")]
        hints += [("c", "dash")] if g.has("dash") else []
        hints += [("s", "shield")] if g.has("shield") else []
        key_hints(s, H - 1, hints + [("tab", "map"), ("esc", "leave")], 1)

    def _ask(self, s: Surface, th) -> None:
        g, W, H = self.game, s.width, s.height
        box = Rect(0, 0, W, H).centered(min(52, W), min(9, H - 1))
        inner = panel(s, box, self.world.title, focus=True)
        if self.asking == "start":
            room = self.world.rooms[g.room.key]
            lines = [tr("Kept at {place}", place=tr(room.name or room.key)),
                     tr("Powers {n} of {total} · hearts {h}", n=len(g.powers), total=len(self.world.powers()),
                        h=g.hero.max_hp)]
            options_ = [tr("Carry on"), tr("Start over")]
        else:
            lines = [tr("Start over from the beginning?"), tr("Everything found so far will be lost.")]
            options_ = [tr("No, keep it"), tr("Yes, start over")]
        for i, line in enumerate(lines):
            inner.text(0, i, line[:inner.width], th.text if i else th.accent)
        for i, label in enumerate(options_):
            here = i == self.choice
            inner.text(1, len(lines) + 1 + i, ("▶ " if here else "  ") + label, th.accent if here else th.muted)
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "pick"), ("esc", "back" if self.asking == "sure" else "leave")], 1)

    def _blit(self, c: PixelCanvas, rows, pal, x: float, y: float, w: float, h: float, flip: bool = False) -> None:
        if not rows:
            return
        wide = max(len(r) for r in rows)
        if flip:
            rows = [r[::-1].rjust(wide, ".") for r in rows]
        c.blit_scaled(x, y, rows, pal, w, h)

    def _hud(self, s: Surface, th) -> None:
        g = self.game
        x = s.text(1, 0, "♥" * max(0, g.hero.hp), "bold #ff5a7a")
        x = s.text(x, 0, "♡" * max(0, g.hero.max_hp - g.hero.hp), "#5a3a4a") + 2
        for p in g.powers:
            x = s.text(x, 0, tr(self.titles.get(p, p)), "#ffd27a") + 1
        room = self.world.rooms[g.room.key]
        place = tr(self.world.areas.get(room.area, room.area))
        if place:
            s.text(max(x + 1, s.width - len(place) - 1), 0, place, th.muted)
        if self.flash_left > 0 and self.flash:
            for i, line in enumerate(wrap(self.flash, max(10, s.width - 6))[:3]):
                s.text(max(0, (s.width - len(line)) // 2), 2 + i, line, "bold #ffe2f4")

    def _map(self, s: Surface, th) -> None:
        g = self.game
        shown = g.map_rooms()
        if not shown:
            return
        xs = [c_[0] for r, _ in shown for c_ in r.cells()]
        ys = [c_[1] for r, _ in shown for c_ in r.cells()]
        gx0, gy0 = min(xs), min(ys)
        cols, rows = max(xs) - gx0 + 1, max(ys) - gy0 + 1
        cw, ch = 6, 3
        W, H = s.width, s.height
        box = Rect(0, 0, W, H).centered(min(W, cols * cw + 4), min(H - 1, rows * ch + 4))
        inner = panel(s, box, tr("Map"), focus=True)
        for room, seen in shown:
            x0 = (room.at[0] - gx0) * cw
            y0 = (room.at[1] - gy0) * ch
            w_, h_ = room.size[0] * cw - 1, room.size[1] * ch - 1
            here = room is g.room
            colour = "#ff6ac8" if here else "#6a5a8a" if seen else "#2a2436"
            inner.fill(" ", f"on {colour}", Rect(x0, y0, w_, h_))
            if any(t.kind == "shrine" for t in room.things) and seen:
                inner.text(x0, y0, "✚", f"#62d8f8 on {colour}")
            if any(t.kind == "boss" and t.id not in g.beaten for t in room.things) and seen:
                inner.text(x0 + w_ - 1, y0, "♛", f"#ffd27a on {colour}")
            if here:
                sw, sh = self.world.screen
                hx = x0 + min(w_ - 1, int(g.hero.x / (sw * room.size[0]) * w_))
                hy = y0 + min(h_ - 1, int(g.hero.y / (sh * room.size[1]) * h_))
                inner.text(hx, hy, "●", f"#ffffff on {colour}")


# --------------------------------------------------------------------------------------------- the way through
JUMP_TILES, DOUBLE_TILES = 5, 8           # how high a jump (and a double jump) climbs, in whole tiles
RUN_REACH, DASH_REACH = 6, 10             # how far across a jump carries her (and with a dash)


def _stand_cells(world: World, room: Room, passable) -> set[tuple[int, int]]:
    """Where she can stand in a room: two cells of air with something to stand on beneath."""
    out = set()
    for y in range(1, room.height):
        for x in range(room.width):
            below = room.tiles[y + 1][x] if y + 1 < room.height else "."
            if passable(room, x, y) and passable(room, x, y - 1) and (not passable(room, x, y + 1) or below == "="
                                                                      or below == "^" and False):
                if room.tiles[y][x] != "^":
                    out.add((x, y))
    return out


def route(world: World, start_powers: Sequence[str] = ()) -> dict[str, Any]:
    """Work out, roughly, the way through: from the start, which rooms and things she can reach
    with the powers she has; pick up the powers found there and look again, until nothing more
    opens. Returns ``{"order": [powers in the order they're found], "rooms": set of rooms reached,
    "things": set of thing ids reached, "missing": things never reached}``.

    It's a planner's check, not the game itself: jumps are taken as reaching five tiles up and
    six across (eight up with ``double``, ten across with ``dash``), ``climb`` goes up any wall,
    gates open once their power is held and bosses' walls once the boss is reached."""
    powers: list[str] = list(start_powers)
    beaten: set[str] = set()
    sw, sh = world.screen
    while True:
        have = set(powers)

        def passable(room: Room, x: int, y: int) -> bool:
            if not (0 <= x < room.width and 0 <= y < room.height):
                return world.room_at(room.at[0] + math.floor(x / sw), room.at[1] + math.floor(y / sh)) is not None
            ch = room.tiles[y][x]
            if ch == SOLID:
                return False
            if ch == "B":
                return any(t.id in beaten for t in room.things if t.kind == "boss")
            if ch in world.gates:
                return world.gates[ch] in have
            return True
        cells = {k: _stand_cells(world, r, passable) for k, r in world.rooms.items()}
        up = DOUBLE_TILES if "double" in have else JUMP_TILES
        across = DASH_REACH if "dash" in have else RUN_REACH
        climb = "climb" in have
        r0, x0, y0 = world.start
        start_room = world.rooms[r0]
        sx, sy = math.floor(x0), math.floor(y0) - 1
        while 0 <= sy < start_room.height - 1 and (sx, sy) not in cells[r0]:
            sy += 1
        todo = [(r0, sx, sy)]
        seen = {(r0, sx, sy)}
        while todo:
            rk, x, y = todo.pop()
            room = world.rooms[rk]
            for nx, ny in _moves(room, cells[rk], x, y, up, across, climb, passable):
                if 0 <= nx < room.width and 0 <= ny < room.height:
                    key = (rk, nx, ny)
                else:
                    key = _across(world, room, nx, ny, cells)
                    if key is None:
                        continue
                if key not in seen:
                    seen.add(key)
                    todo.append(key)
        reached_rooms = {k for k, _, _ in seen}
        reached: set[str] = set()
        for rk, x, y in seen:
            for t in world.rooms[rk].things:
                if abs(t.x - x) <= 1.5 and -2.5 <= t.y - y <= 1.5 or t.kind in ("foe", "boss", "shrine") and rk in reached_rooms:
                    reached.add(t.id)
        new = [t for r in world.rooms.values() for t in r.things if t.id in reached and t.kind == "power"
               and t.power not in powers]
        fresh_bosses = {t.id for r in world.rooms.values() for t in r.things if t.id in reached and t.kind == "boss"} - beaten
        if not new and not fresh_bosses:
            break
        powers += [t.power for t in new if t.power not in powers]
        beaten |= fresh_bosses
    every = {t.id: t for r in world.rooms.values() for t in r.things}
    return {"order": [p for p in powers if p not in start_powers], "rooms": reached_rooms, "things": reached,
            "missing": sorted(i for i in every if i not in reached)}


def _moves(room: Room, cells: set, x: int, y: int, up: int, across: int, climb: bool, passable):
    """Where she can get to from standing at (x, y): walking, falling, jumping and climbing."""
    def clear(cx: int, top: int, bottom: int) -> bool:
        return all(passable(room, cx, yy) for yy in range(top, bottom + 1))

    def spikes(cx: int, cy: int) -> bool:
        return 0 <= cy < room.height and 0 <= cx < room.width and room.tiles[cy][cx] == "^"
    if (x, y) not in cells and 0 <= y < room.height:   # in the air (come up into the room): she falls
        fy = y
        while fy + 1 < room.height and passable(room, x, fy + 1) and (x, fy) not in cells:
            fy += 1
        if (x, fy) in cells:
            yield (x, fy)
    for d in (-1, 1) if (x, y) in cells else ():      # walking along, or off the edge (into the next room too)
        nx = x + d
        if clear(nx, y - 1, y) and not spikes(nx, y):
            yield (nx, y)
            if (nx, y) not in cells:                    # off a ledge: fall to wherever she lands
                fy = y
                while 0 <= fy + 1 < room.height + 1 and passable(room, nx, fy + 1) and fy - y < 40:
                    fy += 1
                    if (nx, fy) in cells or not (0 <= fy < room.height):
                        break
                if not spikes(nx, fy):                  # spikes put her back: no way on from there
                    yield (nx, fy)
    for top in range(1, up + 1):                        # straight up through air
        if not clear(x, y - 1 - top, y - 1):
            break
        if y - top < 0:
            yield (x, y - top)
    for (tx, ty) in cells:                              # jumps to other footholds
        dx, dy = tx - x, ty - y
        if (tx, ty) == (x, y) or abs(dx) > across + max(0, dy) // 2 or dy < -up:
            continue
        peak = min(y, ty) - 1                            # room for her head along the way
        lo = x if dx >= 0 else tx
        hi = tx if dx >= 0 else x
        if all(clear(cx, peak, min(y, ty) - 1) for cx in range(lo, hi + 1)) and clear(x, y - 1 - min(up, y - ty if dy < 0 else 1), y):
            yield (tx, ty)
    if climb:                                           # up a wall beside her, then off its top
        for d in (-1, 1):
            if not passable(room, x + d, y - 1):
                cy = y
                while cy - 2 >= -1 and clear(x, cy - 2, cy - 1) and not passable(room, x + d, cy - 1):
                    cy -= 1
                for ty in range(cy - 1, cy + 2):
                    if (x + d, ty) in cells or (x, ty) in cells:
                        yield ((x + d, ty) if (x + d, ty) in cells else (x, ty))
                if cy - 2 < 0:
                    yield (x, cy - 2)


def _across(world: World, room: Room, nx: int, ny: int, cells: dict):
    """The foothold in the next room for a step past this one's edge."""
    sw, sh = world.screen
    wx, wy = room.at[0] * sw + nx, room.at[1] * sh + ny
    nxt = world.room_at(math.floor(wx / sw), math.floor(wy / sh))
    if nxt is None or nxt is room:
        return None
    lx, ly = wx - nxt.at[0] * sw, wy - nxt.at[1] * sh
    if ny < 0 and 0 <= lx < nxt.width and _free(nxt, lx, ly, world):
        return (nxt.key, lx, ly)                       # up into the room above: on from where she comes in
    best = None
    for (cx, cy) in cells[nxt.key]:
        if abs(cx - lx) <= 1 and cy >= ly - 1 and (best is None or cy < best[1]):
            if all(_free(nxt, cx, yy, world) for yy in range(max(0, min(ly, cy)), cy + 1)):
                best = (cx, cy)
    return (nxt.key, *best) if best else None


def _free(room: Room, x: int, y: int, world: World) -> bool:
    ch = room.tiles[y][x] if 0 <= y < room.height and 0 <= x < room.width else "."
    return ch not in (SOLID, "B") and ch not in world.gates
