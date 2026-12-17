"""Pixel art for the realm: the heroes, every monster, and portraits for the people you meet.

Sprites are lists of strings drawn with :func:`hearthglyph.term.draw_pixels` (two pixels per
cell); ``.`` is transparent. Hand-drawn sprites below share :data:`PALETTE` and some have two
frames for an idle animation. The heroes have palettes of their own, with a light, a base and a
shadow tone for each material, and :func:`outline` gives any sprite a dark edge. Sprites imported from a sprite sheet (``art_sheet.py``, made by
``scripts/import_sprites.py``) bring their own palettes and come in a small and a large size;
battles use the large one when the window has room.
"""
from __future__ import annotations

from functools import lru_cache

from ..errors import Registry

PALETTE = {
    # skin, hair, eyes
    "s": "#f2c29a", "S": "#d89a72", "k": "#1a1210",
    "F": "#fff0b0", "f": "#ffcf5a", "O": "#ff8c42", "o": "#ffb36b", "R": "#e04a1a", "r": "#a8281a",
    "E": "#ffe680",                       # ember eyes
    # cloth and metal
    "b": "#6b4a2e", "B": "#3e2a1a",       # leather, boots
    "w": "#e8e0d4", "W": "#b9b2a8",       # white cloth / steel
    "m": "#9aa6b4", "M": "#5e6874",       # metal
    "u": "#4f7ad8", "U": "#2c4790",       # blue robe
    "y": "#ffd24a", "Y": "#b8862a",       # gold
    "t": "#8a5a32",                       # wood
    # monsters
    "g": "#7ee06a", "G": "#3e9a3a", "h": "#b0f090",
    "p": "#c08aff", "P": "#6a3aa8", "q": "#e0c8ff",
    "v": "#d0a0ff", "V": "#8a4ac0",
    "x": "#e8e0d4", "X": "#9a9086", "z": "#4a4440",
    "c": "#c08a4a", "C": "#7a5228",
    "a": "#4a3a78", "A": "#07060c", "n": "#9a88e8", "N": "#ff4a6a",  # shade: void core, violet edge
    "l": "#a8c070", "L": "#6a7a40", "i": "#d88a9a", "I": "#8a3a4a", "j": "#f0e0a0",  # abomination
    "d": "#c03a1a", "D": "#7a1a0a", "e": "#ff7a2a", "Z": "#ffb000", "T": "#3a0a04",  # dragon
    "K": "#ffffff",
}

SPRITES: Registry = Registry("sprite")
LARGE: dict[str, tuple[list[str], ...]] = {}          # optional larger versions, by key
PALETTES: dict[str, dict[str, str]] = {}              # per-sprite palettes (default: PALETTE)


def sprite(key: str, *frames: list[str], palette: dict[str, str] | None = None,
           large: list[str] | None = None, large_palette: dict[str, str] | None = None) -> tuple[list[str], ...]:
    """Register a sprite's frames (all frames the same size), with an optional own palette and large version."""
    SPRITES[key] = tuple(frames)
    if palette is not None:
        PALETTES[key] = palette
    if large is not None:
        LARGE[key] = (large,)
        PALETTES[key + "@large"] = large_palette or palette or PALETTE
    return SPRITES[key]


# --------------------------------------------------------------------- heroes
# Kindle as a person: flame for hair, ember eyes, an ember-red tunic and a sword.
KINDLE_PALETTE = {
    "F": "#fff0b0", "f": "#ffcf5a", "O": "#ff8c42", "o": "#d8501c",
    "E": "#ffe680", "l": "#ffdcb8", "s": "#f2c29a", "S": "#c98a64",
    "H": "#ff7a3a", "R": "#e04a1a", "r": "#9a2414", "b": "#6b4a2e",
    "y": "#ffd24a", "d": "#7a3420", "D": "#4a1e12", "B": "#4a3222",
    "k": "#21160f", "W": "#f4f8ff", "m": "#a8b4c2", "M": "#5e6874",
    "Y": "#d8a43a", "t": "#7a4e2a",
}
sprite("kindle", [
    "...F...F....",
    "..FfF.FfF...",
    ".FfOfFfOfF..",
    ".OfOOfOOfO..",
    ".OOllsssOo.W",
    ".OlossosSo.W",
    "..lsssssS..W",
    "...sssSS..Wm",
    "....sSS...Wm",
    "..HHRRRRr.Wm",
    ".lHRRRRRrYyY",
    ".sHRRRRRrrst",
    ".sbbbybbb..t",
    "..ddd.dDD...",
    "..ddD.dDD...",
    ".kBBB.BBBk..",
], [
    "..F...F..F..",
    ".FfF.FfF....",
    ".fOfFfOfF...",
    "OfOOfOOfOo..",
    ".OOllsssOo.W",
    ".OlossosSo.W",
    "..lsssssS..W",
    "...sssSS..Wm",
    "....sSS...Wm",
    "..HHRRRRr.Wm",
    ".lHRRRRRrYyY",
    ".sHRRRRRrrst",
    ".sbbbybbb..t",
    "..ddd.dDD...",
    "..ddD.dDD...",
    ".kBBB.BBBk..",
], palette=KINDLE_PALETTE)

# Wren the mage: a pointed hat, blue robes and a staff with fire at its tip.
WREN_PALETTE = {
    "u": "#6a8ae8", "U": "#3a5ab8", "V": "#22336e", "y": "#ffe27a",
    "Y": "#c8962a", "l": "#ffdcb8", "s": "#f2c29a", "S": "#c98a64",
    "k": "#2a1c14", "h": "#8a5a3a", "t": "#9a6a3a", "T": "#5e3e20",
    "F": "#fff0b0", "f": "#ffcf5a", "O": "#ff8c42", "o": "#d8501c",
    "B": "#3e2a1a",
}
sprite("wren", [
    "......uU....",
    ".....uUV....",
    "....uUUV..f.",
    "....uUUV.fFo",
    "...uUUUUV.fO",
    "..YyyYYYYY.t",
    "..hllsssSh.T",
    "...lksksS..T",
    "...lsssSS..T",
    "..uUUUUUUVsT",
    ".uuUUyUUUV.T",
    ".suUUyUUUV.T",
    "..uUUyUUUV.T",
    ".uuUUyUUUVV.",
    ".uUUUYUUUVV.",
    "..BB...BB...",
], [
    "......uU....",
    ".....uUV....",
    "....uUUV..F.",
    "....uUUV.fOf",
    "...uUUUUV.oO",
    "..YyyYYYYY.t",
    "..hllsssSh.T",
    "...lksksS..T",
    "...lsssSS..T",
    "..uUUUUUUVsT",
    ".uuUUyUUUV.T",
    ".suUUyUUUV.T",
    "..uUUyUUUV.T",
    ".uuUUyUUUVV.",
    ".uUUUYUUUVV.",
    "..BB...BB...",
], palette=WREN_PALETTE)

# Sera the cleric: a white hooded robe trimmed with gold, and a staff with a bright gem.
SERA_PALETTE = {
    "w": "#fffaf0", "W": "#e2d8c8", "X": "#a89a88", "l": "#ffdcb8",
    "s": "#f2c29a", "S": "#c98a64", "k": "#2a1c14", "h": "#c8c0b4",
    "y": "#ffe27a", "Y": "#d8a43a", "G": "#8a6420", "t": "#9a6a3a",
    "T": "#5e3e20", "q": "#c8f0ff", "Q": "#6ac8f0", "B": "#6a4a2e",
}
sprite("sera", [
    "...wwWW.....",
    "..wwWWWX..q.",
    ".wwhhhhWX.qQ",
    ".wWlsssWX.yY",
    ".wWsksksX.tT",
    ".wWlsssSX.tT",
    "..WWssSX..tT",
    ".wWWyyWWX.tT",
    "wwWWyYWWXstT",
    "wsWWyYWWWXtT",
    ".wWWyYWWWXtT",
    ".wWWyYWWWX.T",
    "wwWWyYWWWXX.",
    "wWWWWWWWWXX.",
    "wWWWWWWWXXX.",
    "..BB...BB...",
], [
    "...wwWW.....",
    "..wwWWWX..Q.",
    ".wwhhhhWX.qq",
    ".wWlsssWX.yY",
    ".wWsksksX.tT",
    ".wWlsssSX.tT",
    "..WWssSX..tT",
    ".wWWyyWWX.tT",
    "wwWWyYWWXstT",
    "wsWWyYWWWXtT",
    ".wWWyYWWWXtT",
    ".wWWyYWWWX.T",
    "wwWWyYWWWXX.",
    "wWWWWWWWWXX.",
    "wWWWWWWWXXX.",
    "..BB...BB...",
], palette=SERA_PALETTE)

#: Letters that glow, per sprite: the outline next to them is a deep ember rather than near-black.
GLOW: dict[str, str] = {"kindle": "FfOo", "wren": "FfOo", "golem": "Ffo"}

#: The outline colours: ``@`` is the dark edge, ``%`` the warm edge beside glowing pixels.
OUTLINE_PALETTE = {"@": "#140e0c", "%": "#7a2a0e"}


def outline(rows: "list[str] | tuple[str, ...]", glow: str = "") -> tuple[str, ...]:
    """A sprite with a one-pixel edge around it (it grows by one pixel on every side), so it
    stands out from busy ground. The edge is ``@``, or ``%`` where every pixel it touches is one
    of the ``glow`` letters (fire should still look like it glows). Draw it with a palette that
    includes :data:`OUTLINE_PALETTE`."""
    return _outline(tuple(rows), glow)


@lru_cache(maxsize=512)
def _outline(rows: tuple[str, ...], glow: str) -> tuple[str, ...]:
    h, w = len(rows), max((len(r) for r in rows), default=0)
    grid = [[r[x] if x < len(r) else "." for x in range(w)] for r in rows]
    out = [["."] * (w + 2) for _ in range(h + 2)]
    for y in range(h):
        for x in range(w):
            out[y + 1][x + 1] = grid[y][x]
    for y in range(h + 2):
        for x in range(w + 2):
            if out[y][x] != ".":
                continue
            near = [grid[y + dy - 1][x + dx - 1] for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if 0 <= y + dy - 1 < h and 0 <= x + dx - 1 < w and grid[y + dy - 1][x + dx - 1] != "."]
            if near:
                out[y][x] = "%" if glow and all(c in glow for c in near) else "@"
    return tuple("".join(r) for r in out)


# -------------------------------------------------------------------- monsters
sprite("goblin", [
    "g........g",
    "gg.gggg.gg",
    ".ggggggggg",
    "..gykgykg.",
    "..gggggg..",
    "...gxxg...",
    "..bbbbbb.t",
    ".gbbbbbbgt",
    ".g.bbbb.gt",
    "...GG.GG..",
    "...GG.GG..",
    "..BBB.BBB.",
])

# The Shade: a hole in the light, with eyes. Its outline flickers.
sprite("shade", [
    "....aaaa....",
    "...aAAAAa...",
    "..aAAAAAAa..",
    "..aANAANAa..",
    "..aAAAAAAa..",
    ".naAAAAAAan.",
    "naAAAAAAAAan",
    ".aAAAAAAAAa.",
    "..aAAAAAAa..",
    "..aAAaaAAa..",
    "..naAa.aAn..",
    "...na...n...",
], [
    "....aaaa....",
    "...aAAAAa...",
    "..aAAAAAAa..",
    "..aANAANAa..",
    "..aAAAAAAa..",
    "..aAAAAAAa..",
    ".naAAAAAAAn.",
    "naAAAAAAAAan",
    ".aAAAAAAAAa.",
    "..aAAaaAAa..",
    "...aAn.aAa..",
    "...n...na...",
])

# The Abomination: too many eyes, stitched together from the marsh.
sprite("abomination", [
    "....lllllll.....",
    "..llLlkllkLll...",
    ".lllljllljllll..",
    ".llkllIIIIllkll.",
    "lllljIjjjjIjllll",
    "lLlllIIIIIIlllLl",
    "llllllxlxlllllll",
    ".lllLlllllLllll.",
    "iillllllllllllii",
    "iiillllLLlllliii",
    ".iI.llllllllIii.",
    "....lllLLlll....",
    "...LLLl..lLLL...",
    "..LLLL....LLLL..",
], [
    "....lllllll.....",
    "..llLlllkkLll...",
    ".lllljllljllll..",
    ".llkllIIIIllkll.",
    "lllljIjjjjIjllll",
    "lLlllIIIIIIlllLl",
    "llllllxlxlllllll",
    ".lllLlllllLllll.",
    "iillllllllllllii",
    "iiillllLLlllliii",
    "iI..llllllll.Iii",
    "....lllLLlll....",
    "...LLLl..lLLL...",
    "..LLLL....LLLL..",
])

# The Slag Golem: cooled slag from the Ember Mine that got up and walked. Its seams still glow.
GOLEM_PALETTE = {"r": "#8a7e74", "R": "#5e544c", "D": "#3a332e", "k": "#1e1a18", "F": "#fff0b0", "f": "#ffb84a", "o": "#ff6a1a", "O": "#b8380c"}
sprite("golem", [
    "....RRRRRR....",
    "...RrrrrrrR...",
    "...RrFkkFrR...",
    "...RRrooRRD...",
    ".RRRDRRRRDRRR.",
    "RrrRrrofRrrRrR",
    "RrRRrofoorRRrR",
    "RrRDRRoORRRDrR",
    "RRR.RRRRRDR.RR",
    "Rf...RRRRD..fO",
    "OO..RrrDRrR.OO",
    "....RrR.DrR...",
    "...RRrD..rRR..",
    "..RRRRD..RRRR.",
    "..DDDD....DDDD",
], [
    "....RRRRRR....",
    "...RrrrrrrR...",
    "...RrFkkFrR...",
    "...RRrooRRD...",
    ".RRRDRRRRDRRR.",
    "RrrRrrffRrrRrR",
    "RrRRrffffrRRrR",
    "RrRDRRfoRRRDrR",
    "RRR.RRRRRDR.RR",
    "Rf...RRRRD..fO",
    "OO..RrrDRrR.OO",
    "....RrR.DrR...",
    "...RRrD..rRR..",
    "..RRRRD..RRRR.",
    "..DDDD....DDDD",
], palette=GOLEM_PALETTE)

# ------------------------------------------------------------------ portraits
# Small head-and-shoulders portraits (10×10) for the people you meet.
sprite("bram", [
    "..........",
    "...WWWW...",
    "..WWWWWW..",
    "..WsssSW..",
    "..skssks..",
    "..ssSSss..",
    "..WWWWWW..",
    "...WWWW...",
    ".bbbbbbbb.",
    "bbbbbbbbbb",
])
sprite("mara", [
    "...GGGG...",
    "..GGGGGG..",
    ".GGsssGGG.",
    ".Gskssks..",
    "..ssssss..",
    "..ssRRss..",
    "...ssss...",
    "..gggggg..",
    ".gggyyggg.",
    "gggggggggg",
])
sprite("elwen", [
    "...wwww...",
    "..wwwwww..",
    ".wwsssswW.",
    ".wskssksW.",
    ".wssssssW.",
    ".wwsSSsww.",
    "..wwwwww..",
    "..wwyyww..",
    ".wwwyywww.",
    "wwwwwwwwww",
])
sprite("wynn", [
    "..tttttt..",
    ".tttttttt.",
    "..ssssss..",
    "..skssks..",
    "..ssssss..",
    "..SSSSSS..",
    "...SSSS...",
    "..UUUUUU..",
    ".UUuUUuUU.",
    "UUUUUUUUUU",
])
sprite("hask", [
    "...GGGG...",
    "..GGGGGGG.",
    "..GsssssG.",
    "..skssks..",
    "..ssssss..",
    "..bSSSSb..",
    "...bbbb...",
    "..GGbbGG..",
    ".GGGbbGGG.",
    "GGGGGGGGGG",
])
sprite("orla", [
    "..RRRRRR..",
    ".RRRRRRRR.",
    ".RRsssssR.",
    ".RskssksR.",
    "..ssssss..",
    "..ssRRss..",
    "...ssss...",
    "..MMMMMM..",
    ".MMbMMbMM.",
    "MMMMMMMMMM",
])

# Hollis keeps the waystation at the top of the Ember Mine; Pip sells from his pack beside her.
sprite("hollis", [
    "..........",
    "...hhhh...",
    "..hhhhhh..",
    "..hssssh..",
    "..skssks..",
    "..hsSSsh..",
    "...hhhh...",
    "..aaccaa..",
    ".caaaaaac.",
    "ccaaaaaacc",
], palette={"s": "#f0c49c", "S": "#c48a62", "k": "#2a1c14", "h": "#d8d0c4", "H": "#a89c8c", "a": "#f0e8d8", "A": "#c8c0b0", "c": "#8a3a2a", "C": "#5e2418", "B": "#3a2a1e", "m": "#c8a060", "M": "#8a6a3a", "w": "#a8d8ff"})
sprite("pip", [
    "...ggg....",
    "..ggggg...",
    ".ggggggg..",
    "..ssssss..",
    "..skssks..",
    "..ssSSss..",
    "..rrrrrr..",
    ".GGGGGGGG.",
    "GGGyGGGGGG",
    "GGGGGGGGGG",
], palette={"s": "#e8b48a", "S": "#b8805a", "k": "#2a1c14", "r": "#c86a2a", "g": "#5a8a3a", "G": "#3a6020", "p": "#b89060", "P": "#7a5a34", "B": "#3a2a1e", "y": "#ffd24a", "t": "#a8783a", "T": "#6a4a2a"})

HERO_SPRITE = {"warrior": "kindle", "mage": "wren", "cleric": "sera", "rogue": "wren"}


CLEAR = ".  "


def _legs(rows: tuple[str, ...]) -> tuple[int, int, int] | None:
    """Where a standing figure's legs are: ``(split column, first leg row, last row)``, or None
    when its feet don't stand apart (a slime, a ghost)."""
    rows = tuple(r for r in rows)
    h = len(rows)
    while h and all(ch in CLEAR for ch in rows[h - 1]):
        h -= 1
    if h < 3:
        return None
    feet = rows[h - 1]
    cols = [i for r in rows[:h] for i, ch in enumerate(r) if ch not in CLEAR]
    mid = (min(cols) + max(cols)) / 2
    solid = [i for i, ch in enumerate(feet) if ch not in CLEAR]
    gaps = [i for i in range(min(solid), max(solid)) if feet[i] in CLEAR and
            any(j < i for j in solid) and any(j > i for j in solid)]
    if not gaps:
        return None
    split = min(gaps, key=lambda i: abs(i - mid))
    top = h - 1
    while top - 1 >= 0 and h - top < max(1, h // 3) and split < len(rows[top - 1]) and rows[top - 1][split] in CLEAR:
        top -= 1
    return split, top, h - 1


@lru_cache(maxsize=512)
def walk_cycle(rows: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """Four frames of a figure walking, made from its standing ``rows``: left foot lifted,
    standing, right foot lifted, standing. Each lifted leg is drawn one pixel higher (its
    foot leaves the ground). A figure whose feet don't stand apart just bobs."""
    rows = tuple(rows)
    stand = rows
    legs = _legs(rows)
    if legs is None:                                   # no legs to lift: a little hop instead
        hop = rows[1:] + ("." * len(rows[-1]),) if rows and all(ch in CLEAR for ch in rows[0]) else rows
        return rows, stand, hop if hop != rows else rows, stand
    split, top, bottom = legs

    def lift(left: bool) -> tuple[str, ...]:
        out = [list(r) for r in rows]
        for r in range(top, bottom + 1):
            below = rows[r + 1] if r < bottom else ""
            for c in range(len(out[r])):
                if (c < split) == left:
                    out[r][c] = below[c] if c < len(below) else "."
        return tuple("".join(r) for r in out)
    return lift(True), stand, lift(False), stand


def _frames(key: str, large: bool) -> tuple[list[str], ...]:
    return LARGE[key] if large and key in LARGE else SPRITES[key]


def frame(key: str, t: float, fps: float = 2.5, large: bool = False) -> list[str]:
    """The frame of sprite ``key`` to show at time ``t``."""
    frames = _frames(key, large)
    return frames[int(t * fps) % len(frames)]


def size(key: str, large: bool = False) -> tuple[int, int]:
    """``(width, height)`` of a sprite in cells."""
    rows = _frames(key, large)[0]
    return max(len(r) for r in rows), (len(rows) + 1) // 2


def palette(key: str, large: bool = False) -> dict[str, str]:
    """The palette a sprite is drawn with."""
    if large and key in LARGE:
        return PALETTES[key + "@large"]
    return PALETTES.get(key, PALETTE)


def flat(key: str, colour: str, large: bool = False) -> dict[str, str]:
    """A palette that paints every pixel of a sprite one colour (for hit flashes)."""
    return {ch: colour for ch in palette(key, large)}


def _load_sheet() -> None:
    """Register the sprites imported from the sprite sheet (they replace any hand-drawn ones)."""
    from .art_sheet import SHEET_SPRITES
    for key, sizes in SHEET_SPRITES.items():
        small_pal, small_rows = sizes["small"]
        large_pal, large_rows = sizes.get("large", sizes["small"])
        sprite(key, small_rows, palette=small_pal, large=large_rows, large_palette=large_pal)


_load_sheet()


__all__ = ["PALETTE", "SPRITES", "LARGE", "PALETTES", "HERO_SPRITE", "GLOW", "OUTLINE_PALETTE", "sprite", "frame",
           "walk_cycle",
           "size", "palette", "flat", "outline"]
