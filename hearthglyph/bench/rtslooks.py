"""How a strategy game looks up close: pixel sprites for each kind of unit and building, the look of
shots, and the flashes, sparks, smoke and blasts of a fight.

At the strategy lab's closer zooms (``=`` and ``-``) a tile is 4, 6 or 8 cells across, 8×4, 12×6
or 16×8 quadrant pixels, and each unit is drawn as a sprite, in plated energy armour: grey
plates with the side's colour as trim, glowing visors and energy cells, and a shadow. Sprites aren't stored as pictures: each is a
:class:`Look`, a shape (see :data:`SHAPES`, drawn by hand in :data:`ART` at 16×8 from the east, north and south;
the smaller sizes are worked out from those) with its colours, seen from the side it faces
(:func:`side`: going diagonally it's seen from the side), and in one of four states:

- ``idle``: standing;
- ``move``: legs striding, treads or skirts running, thrusters or a wake (two frames);
- ``attack``: the muzzle's flash, just as it fires;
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

SHAPES = ("soldier", "archer", "runner", "rocket", "hacker", "tank", "skimmer", "digger", "boat", "hover", "apc", "buggy",
          "building", "tower")
STATES = ("idle", "move", "attack", "die")
DIE_SECONDS = 0.6                   # how long a unit's death is shown
SHADOW = "shadow"                   # a sprite pixel that darkens the ground under it


@dataclass(frozen=True)
class Look:
    """A kind's sprite: a shape and the colours of its energy armour.

    :param shape: one of :data:`SHAPES`
    :param armour: the plating (the side's colour is its trim); ``glow`` its visor and energy
        cells; ``flash`` the muzzle flash and ``edge`` the flash's edge; ``trim`` white details
    """
    shape: str
    armour: str = "#8a94a6"
    glow: str = "#62d8f8"
    flash: str = "#e8fdff"
    edge: str = "#62c8ff"
    trim: str = "#e8ecf0"

    def __post_init__(self):
        if self.shape not in SHAPES:
            raise ValueError(f"no such shape {self.shape!r}; one of {', '.join(SHAPES)}")


LOOKS: dict[str, Look] = {
    "soldier": Look("soldier"),
    "ranger": Look("archer"),
    "scout": Look("runner"),
    "harvester": Look("digger", armour="#9a9078"),
    "tank": Look("tank"),
    "lancer": Look("skimmer", glow="#9ae8ff"),
    "gunboat": Look("boat"),
    "hover": Look("hover"),
    "medic": Look("soldier", armour="#c8d0dc", glow="#6af08a", flash="#e0ffe8", edge="#6af08a"),
    "sniper": Look("archer", armour="#6a7282"),
    "rocketeer": Look("rocket", flash="#fff0c0", edge="#ff9040"),
    "hacker": Look("hacker", armour="#5a6474"),
    "apc": Look("apc"),
    "buggy": Look("buggy"),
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


# Each shape drawn by hand at 16×8 quadrant pixels (4× zoom) from three sides: east (west is east
# turned round), north (its back) and south (its front); the smaller sizes are worked out from
# these, keeping the glowing and coloured details. Letters: O outline, A armour, a armour in
# shadow, H armour in light, T the side's colour, t darker, V a glowing visor, G a gun, g a glowing
# energy cell, F the muzzle flash, f its edge, K treads and skirts, k their light side, W white,
# w a wake; "." is clear.
ART: dict[str, dict[str, list[str]]] = {
    "soldier": {
        "e": ["......OOOO......",
              ".....OHHAVO.....",
              "....OHTTAAOGGgg.",
              "...OHAATTAGgggG.",
              "....OAaaaO..GO..",
              "....OATTaO......",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
        "n": ["......OOOO......",
              ".....OHHHHO.....",
              "....OAATTAAO....",
              "...OAaHHHHaAO...",
              "...OAaHggHaAO...",
              "....OAaaaaAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
        "s": ["......OOOO......",
              ".....OVVVVO.....",
              "....OAATTAAO....",
              "...OAAGGGGAAO...",
              "...OAaGggGaAO...",
              "....OAaTTaAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
    },
    "archer": {
        "e": [".....OOOO.......",
              "....OaaaVO......",
              "...OaAATAOGGGGg.",
              "...OaAATTAO.....",
              "....OAaaAO......",
              "....OATTAO......",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
        "n": [".....OOOOO......",
              "....OaaaaaO.....",
              "...OaaaaaaaO....",
              "...OaAAAAAaO....",
              "...OaATTTAaO....",
              "....OaaaaaO.....",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
        "s": [".....OOOOO......",
              "....OaVVVaO.....",
              "...OaATTTAaO....",
              "..OGGGGgGGGGO...",
              "...OaATTTAaO....",
              "....OAaaaAO.....",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
    },
    "runner": {
        "e": ["......OOOO......",
              ".....OHAVVO.....",
              "...gOHTTAAOGGg..",
              "..gOAATTAAGGgO..",
              "...OAaaaaO......",
              "....OATTAO......",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
        "n": ["......OOOO......",
              ".....OHHHHO.....",
              "....OAAHHAAO....",
              "...gOAHggHAOg...",
              "....OAaaaaAO....",
              "....OATTTTAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
        "s": ["......OOOO......",
              ".....OVVVVO.....",
              "....OAATTAAO....",
              "....OAGGgGAO....",
              "...gOAaaaaAOg...",
              "....OATTTTAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
    },
    "tank": {
        "e": ["................",
              "....OOOOOO......",
              "...OHAVAAHOGGgg.",
              ".OOOAATTTTAAOOO.",
              "OAAAAAATTAAAAAAO",
              "OKkKkKkKkKkKkKKO",
              ".OKkKkKkKkKkKkO.",
              "................"],
        "n": ["......OggO......",
              "......OGGO......",
              "...OOOAAAAOOO...",
              "..OKOHAVVAHOKO..",
              "..OkOATTTTAOkO..",
              "..OKOAATTAAOKO..",
              "..OkOAAAAAAOkO..",
              "...OOOOOOOOOO..."],
        "s": ["...OOOOOOOOOO...",
              "..OkOAAAAAAOkO..",
              "..OKOAATTAAOKO..",
              "..OkOATTTTAOkO..",
              "..OKOHAVVAHOKO..",
              "...OOOAGGAOOO...",
              "......OggO......",
              "......OggO......"],
    },
    "skimmer": {
        "e": ["................",
              "......OOOO......",
              "....OOHAAgOGGg..",
              "..OOAATTTAAAAHO.",
              ".OgAATTTTTAAAAO.",
              "..OOaaaaaaaaaO..",
              "...gg......gg...",
              "................"],
        "n": ["................",
              ".....OOggOO.....",
              "....OHAGGAHO....",
              "...OATTTTTTAO...",
              "...OATTTTTTAO...",
              "....OaaaaaaO....",
              "....gg....gg....",
              "................"],
        "s": ["................",
              "....OaaaaaaO....",
              "...OATTTTTTAO...",
              "...OATTVVTTAO...",
              "....OHAGGAHO....",
              ".....OOggOO.....",
              "....gg....gg....",
              "................"],
    },
    "digger": {
        "e": ["................",
              "..OOOOOOOO......",
              ".OAAAAAAAAOO....",
              ".OATTgggTAHAOO..",
              ".OAAAAAAAAAAGGO.",
              ".OKkKkKkKkKkOGO.",
              "..OKkKkKkKkO....",
              "................"],
        "n": ["....OOOOOOOO....",
              "...OAAAAAAAAO...",
              "..OKOAgggAAOKO..",
              "..OkOATTTTAOkO..",
              "..OKOAAAAAAOKO..",
              "..OkOAAHHAAOkO..",
              "...OOGGOOGGOO...",
              "................"],
        "s": ["................",
              "...OOGGOOGGOO...",
              "..OkOAAHHAAOkO..",
              "..OKOAAAAAAOKO..",
              "..OkOATTTTAOkO..",
              "..OKOAgggAAOKO..",
              "...OAAAAAAAAO...",
              "....OOOOOOOO...."],
    },
    "boat": {
        "e": ["................",
              "......OOO.......",
              ".....OHVAOGGgg..",
              "..OOOAATTAAOOO..",
              "OAAAAAAAAAAAAAAO",
              ".OaaaaaaaaaaaaO.",
              "..OaaaaaaaaaaO..",
              "................"],
        "n": [".......OO.......",
              "......OAAO......",
              ".....OAgGAO.....",
              "....OAATTAAO....",
              "....OAHVVHAO....",
              "....OAATTAAO....",
              "....OaaaaaaO....",
              ".....OOOOOO....."],
        "s": [".....OOOOOO.....",
              "....OaaaaaaO....",
              "....OAATTAAO....",
              "....OAHVVHAO....",
              "....OAATTAAO....",
              ".....OAGgAO.....",
              "......OAAO......",
              ".......OO......."],
    },
    "hover": {
        "e": ["................",
              "......OOOO......",
              "....OOHVVAOGg...",
              "..OOAATTTTAAO...",
              ".OAAAATTTTAAAAO.",
              ".OKKKKKKKKKKKKO.",
              "..OKKKKKKKKKKO..",
              "................"],
        "n": ["................",
              ".....OOGGOO.....",
              "...OOAATTAAOO...",
              "..OAATTHHTTAAO..",
              "..OAATTTTTTAAO..",
              "..OKKKKKKKKKKO..",
              "...OKKKKKKKKO...",
              "................"],
        "s": ["................",
              "...OOAATTAAOO...",
              "..OAATTTTTTAAO..",
              "..OAATTVVTTAAO..",
              ".....OOGGOO.....",
              "..OKKKKKKKKKKO..",
              "...OKKKKKKKKO...",
              "................"],
    },
    "rocket": {
        "e": ["....OOOOOOOOOO..",
              "...OGGGGGGGGGGgO",
              "....OOHAVOOOOOO.",
              "....OHTTAAO.....",
              "...OHAATTAO.....",
              "....OATTaO......",
              "....OAO.OAO.....",
              "...OKKO..OKKO..."],
        "n": ["......OO........",
              ".....OGGO.......",
              ".....OGGOOOO....",
              "....OAGGHHAAO...",
              "...OAaGgHHaAO...",
              "....OAaaaaAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
        "s": [".....OgO........",
              "....OGGGOOOO....",
              "....OGGGVVVO....",
              "...OAGGGTTAAO...",
              "...OAaGGTTaAO...",
              "....OAaaaaAO....",
              "....OAO..OAO....",
              "...OKKO..OKKO..."],
    },
    "hacker": {
        "e": ["......OOO.......",
              ".....OTAVO......",
              "....OTTAAO.ggg..",
              "....OAAAAOGgVg..",
              ".....OaaO..ggg..",
              ".....OAAO.......",
              ".....OAOAO......",
              "....OKO.OKO....."],
        "n": ["......OOOO......",
              ".....OTTTTO.....",
              ".....OTAATO.....",
              "....OAAAAAAO....",
              ".....OaaaaO.....",
              ".....OAAAAO.....",
              ".....OAOOAO.....",
              "....OKO..OKO...."],
        "s": ["......OOOO......",
              ".....OVVVVO.....",
              ".....OTAATO.ggg.",
              "....OAAAAAAOgVg.",
              ".....OaaaaO.ggg.",
              ".....OAAAAO.....",
              ".....OAOOAO.....",
              "....OKO..OKO...."],
    },
    "apc": {
        "e": ["................",
              "......OOOO......",
              "...OOOOHVOOGGgg.",
              "..OHHAAAAAAAAHO.",
              ".OAAATTTgTTTAAAO",
              ".OAAAAAAAAAAAAVO",
              ".OOKKOOKKOOKKOO.",
              "...KK..KK..KK..."],
        "n": [".....OOggOO.....",
              "....OAAGGAAO....",
              "..OKOHAAAAHOKO..",
              "..OKOATTTTAOKO..",
              "..OKOAAggAAOKO..",
              "..OKOATTTTAOKO..",
              "..OKOAAAAAAOKO..",
              "...OOOOOOOOOO..."],
        "s": ["...OOOOOOOOOO...",
              "..OKOAAAAAAOKO..",
              "..OKOATTTTAOKO..",
              "..OKOAAggAAOKO..",
              "..OKOATTTTAOKO..",
              "..OKOHVAAVHOKO..",
              "....OAAGGAAO....",
              ".....OOggOO....."],
    },
    "buggy": {
        "e": ["....gO..........",
              "...gOGO..OOg....",
              "....OOOOOGGg....",
              "..OOHAATTTAAOO..",
              ".OAATTTTTTTAAVO.",
              ".OKKOO....OOKKO.",
              ".OKKO......OKKO.",
              "..OO........OO.."],
        "n": [".......gg.......",
              "..OKKOOGGOOKKO..",
              "..OKKOATTAOKKO..",
              "....OAAOOAAO....",
              "....OAgggAAO....",
              "....OATTTTAO....",
              "..OKKOAAAAOKKO..",
              "..OKKOOOOOOKKO.."],
        "s": ["..OKKOOOOOOKKO..",
              "..OKKOAAAAOKKO..",
              "....OATTTTAO....",
              "....OAAgggAO....",
              "....OAAOOAAO....",
              "..OKKOATTAOKKO..",
              "..OKKOVGGVOKKO..",
              ".......gg......."],
    },
}

# Where the muzzle flash goes when it fires, by side: (column, row) at 16×8.
FLASH: dict[str, dict[str, list[tuple[int, int]]]] = {
    "soldier": {"e": [(15, 2), (15, 3)], "n": [(7, 0), (8, 0)], "s": [(2, 3), (13, 3)]},
    "archer": {"e": [(15, 2)], "n": [(7, 0)], "s": [(1, 3), (14, 3)]},
    "runner": {"e": [(14, 2), (14, 3)], "n": [(7, 0), (8, 0)], "s": [(3, 3), (12, 3)]},
    "tank": {"e": [(15, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 7), (8, 7)]},
    "skimmer": {"e": [(14, 2), (15, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 6), (8, 6)]},
    "digger": {},
    "boat": {"e": [(14, 2), (15, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 7), (8, 7)]},
    "hover": {"e": [(13, 2), (14, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 4), (8, 4)]},
    "rocket": {"e": [(15, 1)], "n": [(6, 0)], "s": [(6, 0)]},
    "hacker": {"e": [(12, 3)], "n": [(7, 0), (8, 0)], "s": [(13, 3)]},
    "apc": {"e": [(15, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 7), (8, 7)]},
    "buggy": {"e": [(12, 2)], "n": [(7, 0), (8, 0)], "s": [(7, 7), (8, 7)]},
}
PEOPLE = ("soldier", "archer", "runner", "rocket", "hacker")
# Which letters a smaller size keeps first, when several fall in one of its pixels.
KEEP = "FfVgTtHGWAakKwO"


def side(facing: float) -> str:
    """Which drawing a unit facing ``facing`` (radians; 0 east, y down) shows: ``"e"``, ``"w"``,
    ``"n"`` or ``"s"`` (going diagonally, it's seen from the side)."""
    c, s = math.cos(facing), math.sin(facing)
    if abs(s) > 0.92:
        return "s" if s > 0 else "n"
    return "e" if c >= 0 else "w"


def _stride(row: str) -> str:
    """Feet apart: the left half one pixel left, the right half one right."""
    mid = len(row) // 2
    left, right = row[:mid], row[mid:]
    return (left[1:] + ".") + ("." + right[:-1])


@lru_cache(maxsize=512)
def drawn(shape: str, state: str, frame: int, view: str) -> tuple[str, ...]:
    """A shape's 16×8 drawing in a state, frame and view (``side``), before colours."""
    rows = list(ART[shape]["e" if view == "w" else view])
    flash = FLASH.get(shape, {}).get("e" if view == "w" else view, [])
    if state == "move" and frame % 2:
        if shape in PEOPLE:
            rows[7] = _stride(rows[7])
        elif shape == "hover":
            rows = [r.replace("K", "k") if j == 6 else "".join("k" if c == "K" and i % 2 else c for i, c in
                                                                enumerate(r)) for j, r in enumerate(rows)]
        elif shape == "skimmer":
            rows = [r.replace("g", "f") if j == 6 else r for j, r in enumerate(rows)]
        elif shape == "boat":
            at = {"e": [(0, 5), (1, 6), (0, 6)], "n": [(7, 7), (8, 7)], "s": [(7, 0), (8, 0)]}[
                "e" if view == "w" else view]
            for x, y in at:
                if rows[y][x] == ".":
                    rows[y] = rows[y][:x] + "w" + rows[y][x + 1:]
        else:
            rows = [r.translate(str.maketrans("Kk", "kK")) for r in rows]
    if state == "attack":
        for x, y in flash:
            rows[y] = rows[y][:x] + "F" + rows[y][x + 1:]
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < 16 and 0 <= ny < 8 and rows[ny][nx] == ".":
                    rows[ny] = rows[ny][:nx] + "f" + rows[ny][nx + 1:]
    if shape != "boat":                                       # a shadow under it, on the bottom row
        above = rows[-1] if rows[-1].strip(".") else rows[-2]
        filled = [i for i, c in enumerate(above) if c not in ".S"]
        if filled:
            lo, hi = max(0, filled[0] - 1), min(15, filled[-1] + 1)
            rows[-1] = "".join("S" if c == "." and lo <= i <= hi else c for i, c in enumerate(rows[-1]))
    if view == "w":
        rows = [r[::-1] for r in rows]
    return tuple(rows)


def _shrink(rows: tuple[str, ...], size: tuple[int, int]) -> list[str]:
    """A 16×8 drawing at a smaller size: each pixel takes the most telling letter that falls in
    it (:data:`KEEP`: glows and colours first), or stays clear if most of it is."""
    w, h = size
    sh, sw = len(rows), len(rows[0])
    out = []
    for j in range(h):
        line = []
        for i in range(w):
            seen = []
            for sy in range(3):
                for sx in range(3):
                    x = min(sw - 1, int((i + (sx + 0.5) / 3) * sw / w))
                    y = min(sh - 1, int((j + (sy + 0.5) / 3) * sh / h))
                    seen.append(rows[y][x])
            solid = [c for c in seen if c not in ".S"]
            if len(solid) < 4:
                line.append("S" if seen.count("S") >= 3 else ".")
            else:
                line.append(min(solid, key=lambda c: (KEEP.index(c) if c in KEEP else 99, -solid.count(c))))
        out.append("".join(line))
    return out


def art(shape: str, state: str, frame: int, size: tuple[int, int], view: str = "e") -> list[str]:
    """The letters for a shape in a state, frame and view at a size (16×8 as drawn, smaller ones
    worked out from it). A state it hasn't is shown as idle."""
    rows = drawn(shape, state if state in ("move", "attack") else "idle", frame, view)
    return list(rows) if size == (16, 8) else _shrink(rows, size)


@lru_cache(maxsize=4096)
def sprite(look: Look, state: str, frame: int, facing: float, size: tuple[int, int], team_colour: str,
           dying: float = 0.0) -> tuple[tuple[str | None, ...], ...]:
    """A unit's sprite: ``size[1]`` rows of ``size[0]`` colours (None where it's clear, ``SHADOW``
    for its shadow on the ground), for a tile ``size`` quadrant pixels across, seen from the side
    it's facing (``facing``, radians). ``dying`` (0 to 1) is how far into ``"die"``: it sinks
    and goes dark."""
    if state not in STATES:
        raise ValueError(f"no such state {state!r}; one of {', '.join(STATES)}")
    palette = {"O": "#14181f", "A": look.armour, "a": _mix(look.armour, "#000000", 0.35),
               "H": _mix(look.armour, "#ffffff", 0.4), "T": team_colour, "t": _mix(team_colour, "#000000", 0.4),
               "V": look.glow, "G": "#3e4652", "g": look.glow, "F": look.flash, "f": look.edge, "K": "#2a2e36",
               "k": "#5a606a", "W": look.trim, "w": "#c8e0ff", "S": SHADOW}
    rows = art(look.shape, "idle" if state == "die" else state, frame, size, side(facing))
    w, h = size
    sink = int(round(dying * h * 0.6)) if state == "die" else 0
    out = []
    for j in range(h):
        src = j - sink
        row = rows[src] if 0 <= src < h else "." * w
        line = []
        for ch in row:
            c = palette.get(ch) if ch != "." else None
            if c is not None and c != SHADOW and state == "die":
                c = _mix(c, "#1a1410", min(1.0, 0.3 + dying))
            line.append(None if c == SHADOW and state == "die" else c)
        out.append(tuple(line))
    return tuple(out)


@lru_cache(maxsize=1024)
def building_sprite(kind_name: str, size: tuple[int, int], tiles: tuple[int, int], team_colour: str,
                    chosen: bool = False, turret: bool = False) -> tuple[tuple[str | None, ...], ...]:
    """A building's sprite over all its tiles, in the same plated armour as the units: a roof of
    grey plates with the side's colour in stripes along it, walls with glowing windows, a dark
    door, and a shadow along its foot; a turret has its energy gun on top."""
    tw, th = tiles
    w, h = size[0] * tw, size[1] * th
    wall = "#5a6474" if not chosen else "#7a8696"
    plate = "#8a94a6" if not chosen else "#a8b2c2"
    stripe = team_colour
    edge = "#c4ccd8"
    seed = sum(map(ord, kind_name))
    out = []
    for j in range(h):
        row = []
        for i in range(w):
            u, v = (i + 0.5) / w, (j + 0.5) / h
            c: str | None = wall
            if j == h - 1:
                c = SHADOW if (i + seed) % 2 or u < 0.05 or u > 0.95 else "#14181f"
            elif u < 0.04 or u > 0.96 or v < 0.05:
                c = "#14181f"
            elif v < 0.42:
                c = edge if v < 0.12 else stripe if 0.2 < v < 0.32 else plate
                if (int(u * w) + seed) % 6 == 0:
                    c = "#14181f" if v > 0.12 else edge                   # seams between plates
            elif v > 0.72 and abs(u - 0.5) < 0.08:
                c = "#14181f"                                             # the door
            elif 0.5 < v < 0.64 and int(u * w * 0.5 + seed) % 3 == 0:
                c = "#62d8f8"                                             # glowing windows
            if turret and math.hypot(u - 0.5, (v - 0.32) * h / w) < 0.2:
                c = "#3e4652" if math.hypot(u - 0.5, (v - 0.32) * h / w) > 0.1 else "#62d8f8"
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
                k = (y & 1) * 2 + (x & 1)
                if c != SHADOW or cell[k] is None:          # a shadow never covers what's drawn
                    cell[k] = c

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
            under = bg(sx, sy)
            if SHADOW in pixels:
                dark = _mix(under, "#000000", 0.5)
                pixels = [dark if p == SHADOW else p for p in pixels]
            got = _cell("quadrant", tuple(pixels), under)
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
    "arrow": ShotLook("#e8fdff", ("#62d8f8",), 1),
    "shell": ShotLook("#ffe0a0", ("#ff9040", "#8a8a8a", "#4a4a4a"), 2),
    "bolt": ShotLook("#ffffff", ("#a8f0ff", "#62c8ff", "#2a5a8a"), 1),
    "blade": ShotLook("#e8fdff"),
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
        colours = ("#ffffff", "#ffd080", "#ff7030") if weapon == "shell" else ("#ffffff", "#a8f0ff", "#62c8ff")
        self.particles.add(preset("hit_spark", at=self.at(x, y), burst=3 if weapon != "shell" else 6,
                                  colors=colours))

    def landed(self, x: float, y: float, weapon: str, big: bool = False) -> None:
        at = self.at(x, y)
        if weapon == "shell":
            self.particles.add(preset("debris", at=at, burst=8 if big else 5))
            self.particles.add(preset("hit_spark", at=at, burst=8, colors=("#ffffff", "#ffd080", "#ff7030")))
        elif weapon == "bolt":
            self.particles.add(preset("hit_spark", at=at, burst=6, colors=("#ffffff", "#a8f0ff", "#3a8ac8")))
        else:
            self.particles.add(preset("hit_spark", at=at, burst=4, colors=("#ffffff", "#a8f0ff", "#62c8ff")))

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


__all__ = ["ART", "DIE_SECONDS", "FLASH", "KEEP", "LOOKS", "PEOPLE", "SHADOW", "SHAPES", "SHOT_LOOKS", "STATES", "Effects", "Layer", "Look",
           "ShotLook", "art", "building_sprite", "drawn", "look_for", "side", "shot_pixels", "sprite"]
