"""Pixel art for Alien Chase: the hero, aliens, rocks and the UFO.

Sprites are drawn with :func:`hearthglyph.term.draw_pixels` (two pixels per cell). Each board
sprite comes in two sizes: ``small`` is 4×4 pixels (a 4×2-cell tile) and ``large`` is 6×6
pixels (a 6×3-cell tile). The game uses whichever fits the window. Aliens stand a little taller
than their square. The ground, trees and boulders come from the realm's map art
(:mod:`hearthglyph.realm.mapart`).
"""
from __future__ import annotations

PALETTE = {
    # the hero: a little flame (Kindle)
    "F": "#fff0b0",  # flame core
    "f": "#ffcf5a",
    "o": "#ffb36b",
    "O": "#ff8c42",
    "R": "#e04a1a",
    "E": "#fffbe8",  # glowing eyes
    "n": "#8c1e10",  # mouth
    # aliens
    "g": "#b8bcc8",  # grey alien skin
    "h": "#eceef4",  # head highlight
    "G": "#7a7e8c",
    "K": "#0a0c08",  # eyes
    "w": "#f4f6ff",  # eye glint
    # rocks
    "s": "#6b5e54",
    "S": "#8f8276",
    "z": "#463c35",
    # UFO
    "c": "#9fe8ff",  # glass dome
    "C": "#5ab8d8",
    "M": "#b9c2cc",  # hull
    "m": "#7a838c",
    "L": "#ffd24a",  # lights (on)
    "l": "#ff6a2a",  # lights (alternate)
    "d": "#4a5058",
}

# Two frames each: the flame tips flicker.
HERO = {
    "small": [
        [".F..", "ofFo", "OEEO", ".RR."],
        ["..F.", "oFfo", "OEEO", ".RR."],
    ],
    "large": [
        [
            "..F...",
            ".oFf.o",
            "ofFFfO",
            "OEffEO",
            "ROnnOR",
            ".R..R.",
        ],
        [
            "...F..",
            "o.fFo.",
            "OfFFfo",
            "OEffEO",
            "ROnnOR",
            ".R..R.",
        ],
    ],
}

# What's left when an alien catches the flame.
# Grey ash on top, still smouldering red at the base, so it doesn't read as a rock.
ASH = {"F": "#d8d2cc", "f": "#b0a89f", "o": "#8f867d", "O": "#6e4a3a", "R": "#7a2a14", "E": "#5a524b",
       "n": "#2e2a26"}

# Tall grey aliens: a big bulb of a head, large slanted black eyes, a thin neck and long thin
# limbs. They stand well above their square (the board draws back to front, so it overlaps
# properly). Two frames each: the long arms sway.
ALIEN = {
    "small": [
        [".ggg.", "ghhgg", "KKgKK", ".KgK.", ".ggg.", "..g..", ".GGG.", "G.G.G", "G.G.G", ".G.G.", ".G.G."],
        [".ggg.", "ghhgg", "KKgKK", ".KgK.", ".ggg.", "..g..", ".GGG.", "GGGGG", ".G.G.", ".G.G.", "G...G"],
    ],
    "large": [
        ["..ggg..", ".ghhgg.", "ghggggg", "KKKgKKK", "KwKgKwK", ".KKgKK.", "..ggg..", "...g...", "..GGG..",
         ".GGGGG.", "G.GGG.G", "G.GGG.G", "..G.G..", "..G.G..", ".GG.GG."],
        ["..ggg..", ".ghhgg.", "ghggggg", "KKKgKKK", "KwKgKwK", ".KKgKK.", "..ggg..", "...g...", "..GGG..",
         ".GGGGG.", ".GGGGG.", "G.G.G.G", "..G.G..", ".G...G.", "GG...GG"],
    ],
}

ROCK = {
    "small": [".SS.", "sSss", "sszs", ".zz."],
    "large": [
        "..SS..",
        ".SSss.",
        "sSssss",
        "sssszs",
        "ssszzs",
        ".zzzz.",
    ],
}

# 16×6 pixels (16×3 cells). "L"/"l" swap each frame so the lights chase round the hull.
UFO = [
    "......cccc......",
    "....cccCcccc....",
    "..MMMMMMMMMMMM..",
    ".MLMMlMMLMMlMML.",
    "mmmmmmmmmmmmmmmm",
    "...dd......dd...",
]


def ufo_frame(t: float) -> list[str]:
    """The UFO with its lights swapped every 0.15 s."""
    if int(t / 0.15) % 2:
        return [row.replace("L", "#").replace("l", "L").replace("#", "l") for row in UFO]
    return list(UFO)


TILE = {"small": (4, 2), "large": (6, 3)}   # cells per board square

__all__ = ["PALETTE", "ASH", "HERO", "ALIEN", "ROCK", "UFO", "TILE", "ufo_frame"]
