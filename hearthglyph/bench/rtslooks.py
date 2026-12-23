"""How a strategy game looks up close: pixel sprites for each kind of unit and building, the look of
shots, and the flashes, sparks, smoke and blasts of a fight.

At the strategy lab's closer zooms (``=`` and ``-``) a tile is 4 or 6 cells across, 8×4 or 12×6
quadrant pixels, and each unit is drawn as a sprite. Sprites aren't stored as pictures: each is a
:class:`Look`, a shape (see :data:`SHAPES`, drawn by hand in :data:`ART` at both sizes) with its colours, in the
side's colour, facing east or west the way the unit faces, and in one of four states:

- ``idle``: standing;
- ``move``: legs or treads going (two frames);
- ``attack``: the gun's flash, just as it fires;
- ``die``: crumpling or bursting, over :data:`DIE_SECONDS`.

:func:`sprite` gives the pixels (rows of colours, None for clear), kept once made.
:data:`LOOKS` holds a look for each of hearthglyph's kinds, and :func:`look_for` works one out for
any other kind from its role and how it moves. :data:`SHOT_LOOKS` is how each weapon's shots look
in flight; :class:`Effects` plays what happens when they fire, land and kill.

    look = look_for(kind)
    pixels = sprite(look, "move", frame=1, facing=0.0, size=(8, 4), team_colour="#5aa8ff")
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field as _field
from functools import lru_cache

from ..term.particles import ParticleSystem, preset
from ..term.pixels import _cell
from ..term import Surface

SHAPES = ("soldier", "archer", "runner", "tank", "skimmer", "digger", "boat", "hover", "building", "tower")
STATES = ("idle", "move", "attack", "die")
DIE_SECONDS = 0.6                   # how long a unit's death is shown


@dataclass(frozen=True)
class Look:
    """A kind's sprite, as a shape and its colours.

    :param shape: one of :data:`SHAPES`
    :param body: the main colour ("" for the side's own); ``trim`` and ``dark`` for details
    :param gun: the colour of a weapon or barrel; ``flash`` its muzzle flash
    """
    shape: str
    body: str = ""
    trim: str = "#e8dcc0"
    dark: str = "#2a2a30"
    gun: str = "#9a9aa8"
    flash: str = "#fff2a8"

    def __post_init__(self):
        if self.shape not in SHAPES:
            raise ValueError(f"no such shape {self.shape!r}; one of {', '.join(SHAPES)}")


LOOKS: dict[str, Look] = {
    "soldier": Look("soldier"),
    "ranger": Look("archer", trim="#c8b080", gun="#8a6a3a"),
    "scout": Look("runner", trim="#f0e8d0"),
    "harvester": Look("digger", body="#c8a040", trim="#5a4a2a"),
    "tank": Look("tank"),
    "lancer": Look("skimmer", trim="#d0b0ff", flash="#e8d0ff"),
    "gunboat": Look("boat", trim="#d8d8e0"),
    "hover": Look("hover", trim="#c0f0ff"),
}


def look_for(kind) -> Look:
    """The look for a kind of unit: :data:`LOOKS` by name, else one worked out from what it is."""
    got = LOOKS.get(kind.name)
    if got is not None:
        return got
    if kind.building:
        return Look("tower" if kind.damage > 0 and not kind.charge else "building")
    if kind.moves == "water":
        return Look("boat")
    if kind.moves == "both":
        return Look("hover")
    if kind.carry:
        return Look("digger")
    if kind.role == "vehicle" or kind.armour == "heavy":
        return Look("tank")
    if kind.weapon == "arrow":
        return Look("archer")
    return Look("runner" if kind.speed >= 4.5 else "soldier")


def _mix(a: str, b: str, t: float) -> str:
    ra, ga, ba = int(a[1:3], 16), int(a[3:5], 16), int(a[5:7], 16)
    rb, gb, bb = int(b[1:3], 16), int(b[3:5], 16), int(b[5:7], 16)
    return "#%02x%02x%02x" % (round(ra + (rb - ra) * t), round(ga + (gb - ga) * t), round(ba + (bb - ba) * t))


# Each shape drawn by hand at two sizes, facing east: 8×4 quadrant pixels (2× zoom) and 12×6
# (3×). Letters: T the side's colour (B the look's own body colour, if it has one), t darker, L
# lighter, W trim, D dark, G the gun, F the muzzle flash, w the wake; "." is clear. A state with a
# list holds its frames.
ART: dict[str, dict[tuple[int, int], dict[str, list[list[str]]]]] = {
    "soldier": {
        (8, 4): {"idle": [["...WW...", "..LTGGGG", "...tt...", "..D..D.."]],
                 "move": [["...WW...", "..LTGGGG", "..t..t..", ".D....D."],
                          ["...WW...", "..LTGGGG", "...tt...", "...DD..."]],
                 "attack": [["...WW...", "..LTGGGF", "...tt...", "..D..D.."]]},
        (12, 6): {"idle": [["....WW......", "...LTTGGGG..", "...LTT......", "....tt......", "....tt......",
                            "...DD.DD...."]],
                  "move": [["....WW......", "...LTTGGGG..", "...LTT......", "....tt......", "...t..t.....",
                            "..DD...DD..."],
                           ["....WW......", "...LTTGGGG..", "...LTT......", "....tt......", "....tt......",
                            "....DDD....."]],
                  "attack": [["....WW......", "...LTTGGGGFF", "...LTT....F.", "....tt......", "....tt......",
                              "...DD.DD...."]]},
    },
    "archer": {
        (8, 4): {"idle": [["...WW.G.", "..LTt..G", "...tt.G.", "..D..D.."]],
                 "move": [["...WW.G.", "..LTt..G", "..t..tG.", ".D....D."],
                          ["...WW.G.", "..LTt..G", "...tt.G.", "...DD..."]],
                 "attack": [["...WW.G.", "..LTGGGF", "...tt.G.", "..D..D.."]]},
        (12, 6): {"idle": [["....WW..G...", "...LTT...G..", "...LTT...G..", "....tt..G...", "....tt......",
                            "...DD.DD...."]],
                  "move": [["....WW..G...", "...LTT...G..", "...LTT...G..", "....tt..G...", "...t..t.....",
                            "..DD...DD..."],
                           ["....WW..G...", "...LTT...G..", "...LTT...G..", "....tt..G...", "....tt......",
                            "....DDD....."]],
                  "attack": [["....WW..G...", "...LTTGGGGGF", "...LTT...G..", "....tt..G...", "....tt......",
                              "...DD.DD...."]]},
    },
    "runner": {
        (8, 4): {"idle": [["....WW..", ".WLTTGG.", "..W.tt..", "...D..D."]],
                 "move": [["....WW..", "WWLTTGG.", "...t..t.", "..D....D"],
                          ["....WW..", ".WLTTGG.", "....tt..", "....DD.."]],
                 "attack": [["....WW..", ".WLTTGGF", "..W.tt..", "...D..D."]]},
        (12, 6): {"idle": [[".....WW.....", "...WLTTGG...", "..WWTTT.....", ".....tt.....", ".....tt.....",
                            "....DD.DD..."]],
                  "move": [[".....WW.....", "..WWLTTGG...", ".WW.TTT.....", ".....tt.....", "....t..t....",
                            "...DD...DD.."],
                           [".....WW.....", "...WLTTGG...", "..WWTTT.....", ".....tt.....", ".....tt.....",
                            ".....DDD...."]],
                  "attack": [[".....WW.....", "...WLTTGGGF.", "..WWTTT.....", ".....tt.....", ".....tt.....",
                              "....DD.DD..."]]},
    },
    "tank": {
        (8, 4): {"idle": [["DDDDDDD.", "TTLLGGGG", "tTTTTTt.", "DDDDDDD."]],
                 "move": [["D.D.D.D.", "TTLLGGGG", "tTTTTTt.", ".D.D.D.D"],
                          [".D.D.D.D", "TTLLGGGG", "tTTTTTt.", "D.D.D.D."]],
                 "attack": [["DDDDDDD.", "TTLLGGGF", "tTTTTTt.", "DDDDDDD."]]},
        (12, 6): {"idle": [[".DDDDDDDDD..", ".tTTTTTTTt..", ".TTLLLGGGGGG", ".TTLLLTTTTt.", ".tttttttttt.",
                            ".DDDDDDDDD.."]],
                  "move": [[".D.D.D.D.D..", ".tTTTTTTTt..", ".TTLLLGGGGGG", ".TTLLLTTTTt.", ".tttttttttt.",
                            "..D.D.D.D.D."],
                           ["..D.D.D.D.D.", ".tTTTTTTTt..", ".TTLLLGGGGGG", ".TTLLLTTTTt.", ".tttttttttt.",
                            ".D.D.D.D.D.."]],
                  "attack": [[".DDDDDDDDD..", ".tTTTTTTTt.F", ".TTLLLGGGGFF", ".TTLLLTTTTtF", ".tttttttttt.",
                              ".DDDDDDDDD.."]]},
    },
    "skimmer": {
        (8, 4): {"idle": [["tTL.....", "tTTTTLLW", "tTTTTLLW", "tTL....."]],
                 "move": [["tTL.....", "FtTTTLLW", "FtTTTLLW", "tTL....."],
                          ["tTL.....", "tTTTTLLW", "tTTTTLLW", "tTL....."]],
                 "attack": [["tTL.....", "tTTTTLWF", "tTTTTLWF", "tTL....."]]},
        (12, 6): {"idle": [["............", ".tTTL.......", ".tTTTTTTLLW.", ".tTTTTTTLLW.", ".tTTL.......",
                            "............"]],
                  "move": [["............", ".tTTL.......", "FtTTTTTTLLW.", "FtTTTTTTLLW.", ".tTTL.......",
                            "............"],
                           ["............", ".tTTL.......", "WtTTTTTTLLW.", "WtTTTTTTLLW.", ".tTTL.......",
                            "............"]],
                  "attack": [["............", ".tTTL.......", ".tTTTTTTLLWF", ".tTTTTTTLLWF", ".tTTL.......",
                              "............"]]},
    },
    "digger": {
        (8, 4): {"idle": [["DDDDD...", "BBTTBWW.", "BBBBBWWW", "DDDDD..."]],
                 "move": [["D.D.D...", "BBTTBWW.", "BBBBBWWW", ".D.D.D.."],
                          [".D.D.D..", "BBTTBWW.", "BBBBBWWW", "D.D.D..."]]},
        (12, 6): {"idle": [["..DDDDDDD...", "..BBBBBBBWW.", "..BBTTTBBWWW", "..BBTTTBBWWW", "..BBBBBBBWW.",
                            "..DDDDDDD..."]],
                  "move": [["..D.D.D.D...", "..BBBBBBBWW.", "..BBTTTBBWWW", "..BBTTTBBWWW", "..BBBBBBBWW.",
                            "...D.D.D.D.."],
                           ["...D.D.D.D..", "..BBBBBBBWW.", "..BBTTTBBWWW", "..BBTTTBBWWW", "..BBBBBBBWW.",
                            "..D.D.D.D..."]]},
    },
    "boat": {
        (8, 4): {"idle": [["...WW...", "..TWGGG.", "LLLLLLLL", ".tttttt."]],
                 "move": [["...WW...", "..TWGGG.", "LLLLLLLL", "wtttttt."],
                          ["...WW...", "..TWGGG.", "LLLLLLLL", ".tttttt."]],
                 "attack": [["...WW...", "..TWGGGF", "LLLLLLLL", ".tttttt."]]},
        (12, 6): {"idle": [["............", ".....WW.....", "....TWWGGGG.", ".LLLLLLLLLLL", "..tttttttttt",
                            "...tttttttt."]],
                  "move": [["............", ".....WW.....", "....TWWGGGG.", "wLLLLLLLLLLL", "w.tttttttttt",
                            "...tttttttt."],
                           ["............", ".....WW.....", "....TWWGGGG.", ".LLLLLLLLLLL", "w.tttttttttt",
                            "w..tttttttt."]],
                  "attack": [["............", ".....WW....F", "....TWWGGGGF", ".LLLLLLLLLLL", "..tttttttttt",
                              "...tttttttt."]]},
    },
    "hover": {
        (8, 4): {"idle": [["..LLLL..", ".LTTTTW.", ".TTTTTW.", "DDDDDDDD"]],
                 "move": [["..LLLL..", ".LTTTTW.", ".TTTTTW.", "WDWDWDWD"],
                          ["..LLLL..", ".LTTTTW.", ".TTTTTW.", "DWDWDWDW"]],
                 "attack": [["..LLLL..", ".LTTTTWF", ".TTTTTW.", "DDDDDDDD"]]},
        (12, 6): {"idle": [["............", "...LLLLLL...", "..LTTTTTTW..", "..TTTTTTTW..", ".DDDDDDDDDD.",
                            "............"]],
                  "move": [["............", "...LLLLLL...", "..LTTTTTTW..", "..TTTTTTTW..", ".DWDWDWDWDD.",
                            "..w..w..w..."],
                           ["............", "...LLLLLL...", "..LTTTTTTW..", "..TTTTTTTW..", ".DDWDWDWDWD.",
                            "...w..w..w.."]],
                  "attack": [["............", "...LLLLLL...", "..LTTTTTTWFF", "..TTTTTTTW..", ".DDDDDDDDDD.",
                              "............"]]},
    },
}


def _resize(rows: list[str], size: tuple[int, int]) -> list[str]:
    """Hand-drawn art at another size, nearest pixel."""
    w, h = size
    sh, sw = len(rows), len(rows[0])
    return ["".join(rows[min(sh - 1, int(j * sh / h))][min(sw - 1, int(i * sw / w))] for i in range(w))
            for j in range(h)]


def art(shape: str, state: str, frame: int, size: tuple[int, int]) -> list[str]:
    """The hand-drawn rows for a shape in a state at a size (another size is scaled from the
    nearest drawn; a state it hasn't is shown as idle)."""
    drawn = ART[shape]
    best = size if size in drawn else min(drawn, key=lambda s: abs(s[0] - size[0]) + abs(s[1] - size[1]))
    frames = drawn[best].get(state) or drawn[best]["idle"]
    rows = frames[frame % len(frames)]
    return rows if best == size else _resize(rows, size)


@lru_cache(maxsize=4096)
def sprite(look: Look, state: str, frame: int, facing: float, size: tuple[int, int], team_colour: str,
           dying: float = 0.0) -> tuple[tuple[str | None, ...], ...]:
    """A unit's sprite: ``size[1]`` rows of ``size[0]`` colours (None where it's clear), for a tile
    ``size`` quadrant pixels across, facing east or west (whichever ``facing``, in radians, is
    nearer). ``dying`` (0 to 1) is how far into ``"die"``: it sinks and goes dark."""
    if state not in STATES:
        raise ValueError(f"no such state {state!r}; one of {', '.join(STATES)}")
    body = look.body or team_colour
    palette = {"T": team_colour, "B": body, "t": _mix(team_colour, "#000000", 0.45),
               "L": _mix(team_colour, "#ffffff", 0.35), "W": look.trim, "D": look.dark, "G": look.gun,
               "F": look.flash, "w": "#c8e0ff"}
    rows = art(look.shape, "idle" if state == "die" else state, frame, size)
    west = math.cos(facing) < -0.2
    w, h = size
    sink = int(round(dying * h * 0.6)) if state == "die" else 0
    out = []
    for j in range(h):
        src = j - sink
        row = rows[src] if 0 <= src < h else "." * w
        if west:
            row = row[::-1]
        line = []
        for ch in row:
            c = palette.get(ch) if ch != "." else None
            if c is not None and state == "die":
                c = _mix(c, "#1a1410", min(1.0, 0.3 + dying))
            line.append(c)
        out.append(tuple(line))
    return tuple(out)


@lru_cache(maxsize=1024)
def building_sprite(kind_name: str, size: tuple[int, int], tiles: tuple[int, int], team_colour: str,
                    chosen: bool = False, turret: bool = False) -> tuple[tuple[str | None, ...], ...]:
    """A building's sprite over all its tiles: walls, a roof in the side's colour, windows and a
    door; a turret has its gun on top."""
    tw, th = tiles
    w, h = size[0] * tw, size[1] * th
    wall = "#4a4640" if not chosen else "#7a7468"
    roof = _mix(team_colour, "#0a0c12", 0.25 if chosen else 0.45)
    edge = _mix(roof, "#ffffff", 0.25)
    seed = sum(map(ord, kind_name))
    out = []
    for j in range(h):
        row = []
        for i in range(w):
            u, v = (i + 0.5) / w, (j + 0.5) / h
            c: str | None = wall
            if u < 0.04 or u > 0.96 or v < 0.05 or v > 0.95:
                c = "#1e1c1a"
            elif v < 0.42:
                c = edge if v < 0.12 or (int(u * w) + seed) % 7 == 0 else roof
            elif v > 0.74 and abs(u - 0.5) < 0.08:
                c = "#16120e"                                          # the door
            elif 0.5 < v < 0.64 and int(u * w * 0.5 + seed) % 3 == 0:
                c = "#e8d890"                                          # windows
            if turret and math.hypot(u - 0.5, (v - 0.32) * h / w) < 0.18:
                c = "#8a8a98"
            row.append(c)
        out.append(tuple(row))
    return tuple(out)


class Layer:
    """Sprites gathered for one frame, then put on the screen together in quadrant pixels, so
    sprites sharing a cell share it properly."""

    def __init__(self):
        self.cells: dict[tuple[int, int], list[str | None]] = {}

    def add(self, pixels, px: int, py: int) -> None:
        """Pixels with their top left at quadrant pixel ``(px, py)`` (two to a cell each way)."""
        for j, row in enumerate(pixels):
            y = py + j
            for i, c in enumerate(row):
                if c is None:
                    continue
                x = px + i
                cell = self.cells.get((x >> 1, y >> 1))
                if cell is None:
                    cell = self.cells[x >> 1, y >> 1] = [None, None, None, None]
                cell[(y & 1) * 2 + (x & 1)] = c

    def draw(self, s: Surface, origin: tuple[int, int], clip: tuple[int, int, int, int], bg) -> int:
        """Put the layer on ``s`` with cell (0, 0) at ``origin``; ``bg(cx, cy)`` is the colour
        behind a cell's clear pixels. Only cells within ``clip`` (x0, y0, x1, y1) are drawn."""
        ox, oy = origin
        x0, y0, x1, y1 = clip
        n = 0
        for (cx, cy), pixels in self.cells.items():
            sx, sy = cx + ox, cy + oy
            if not (x0 <= sx < x1 and y0 <= sy < y1):
                continue
            got = _cell("quadrant", tuple(pixels), bg(sx, sy))
            if got is not None:
                s.text(sx, sy, got[0], got[1])
                n += 1
        return n


@dataclass(frozen=True)
class ShotLook:
    """How a weapon's shot looks in flight up close: a head, and a trail behind it fading."""
    head: str
    trail: tuple[str, ...] = ()
    size: int = 1


SHOT_LOOKS = {
    "arrow": ShotLook("#f0e0b0", ("#a08050",), 1),
    "shell": ShotLook("#ffd080", ("#ff9040", "#8a4a20"), 2),
    "bolt": ShotLook("#e8d8ff", ("#b090ff", "#7050c0", "#3a2a70"), 1),
    "blade": ShotLook("#ffffff"),
}


def shot_pixels(weapon: str, dx: float, dy: float) -> list[tuple[int, int, str]]:
    """A shot's pixels relative to its head, going ``(dx, dy)``: ``(x, y, colour)``."""
    look = SHOT_LOOKS.get(weapon, ShotLook("#ffffff"))
    d = math.hypot(dx, dy) or 1.0
    ux, uy = dx / d, dy / d * 0.5                       # a quadrant pixel is twice as tall as wide
    out = [(0, 0, look.head)]
    if look.size > 1:
        out += [(1, 0, look.head), (0, 1, look.head), (1, 1, look.head)]
    for k, c in enumerate(look.trail, start=1):
        out.append((round(-ux * k * 1.5), round(-uy * k * 1.5), c))
    return out


@dataclass
class Effects:
    """The particles of a fight, in the field's own cells (``tile`` cells to a tile): a flash
    where a shot leaves, sparks, dust or a burst where it lands, smoke and debris where something
    dies, and a ring where a superweapon strikes. Clear it when the zoom changes."""
    tile: tuple[int, int] = (2, 1)
    particles: ParticleSystem = _field(default_factory=lambda: ParticleSystem(max_particles=1500, seed=7))

    def at(self, x: float, y: float) -> tuple[float, float]:
        return (x * self.tile[0], y * self.tile[1])

    def fired(self, x: float, y: float, weapon: str) -> None:
        self.particles.add(preset("hit_spark", at=self.at(x, y), burst=3 if weapon != "shell" else 6,
                                  colors=("#ffffff", "#fff2a8", "#ffb040")))

    def landed(self, x: float, y: float, weapon: str, big: bool = False) -> None:
        at = self.at(x, y)
        if weapon == "shell":
            self.particles.add(preset("debris", at=at, burst=8 if big else 5))
            self.particles.add(preset("hit_spark", at=at, burst=8, colors=("#ffffff", "#ffd080", "#ff7030")))
        elif weapon == "bolt":
            self.particles.add(preset("hit_spark", at=at, burst=6, colors=("#ffffff", "#d0b0ff", "#7050c0")))
        else:
            self.particles.add(preset("hit_spark", at=at, burst=4))

    def died(self, x: float, y: float, machine: bool, building: bool = False) -> None:
        at = self.at(x, y)
        if building or machine:
            self.particles.add(preset("debris", at=at, burst=14 if building else 9))
            self.particles.add(preset("hit_spark", at=at, burst=14, colors=("#ffffff", "#ffd080", "#ff5020")))
            smoke = preset("smoke", at=at)
            smoke.duration = 1.6 if building else 0.9
            self.particles.add(smoke)
        else:
            self.particles.add(preset("dust", at=at, burst=6) if "dust" in _names() else preset("hit_spark", at=at))

    def struck(self, x: float, y: float, blast: float) -> None:
        at = self.at(x, y)
        self.particles.add(preset("shockwave", at=at, radius=max(1.0, blast * self.tile[1])))
        self.particles.add(preset("debris", at=at, burst=24))
        self.particles.add(preset("hit_spark", at=at, burst=30, colors=("#ffffff", "#c0e0ff", "#5a7aff")))

    def update(self, dt: float) -> None:
        self.particles.update(dt)

    def draw(self, s: Surface, origin: tuple[float, float]) -> int:
        return self.particles.draw(s, origin=origin)


def _names() -> set[str]:
    from ..term.particles import PRESETS
    return set(PRESETS)


__all__ = ["ART", "DIE_SECONDS", "LOOKS", "SHAPES", "SHOT_LOOKS", "STATES", "Effects", "Layer", "Look",
           "ShotLook", "art", "building_sprite", "look_for", "shot_pixels", "sprite"]
