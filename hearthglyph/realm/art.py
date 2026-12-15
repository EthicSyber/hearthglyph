"""Pixel art for the realm: the heroes, every monster, and portraits for the people you meet.

Sprites are lists of strings drawn with :func:`hearthglyph.term.draw_pixels` (two pixels per
cell); ``.`` is transparent. Hand-drawn sprites below share :data:`PALETTE` and some have two
frames for an idle animation. Sprites imported from a sprite sheet (``art_sheet.py``, made by
``scripts/import_sprites.py``) bring their own palettes and come in a small and a large size;
battles use the large one when the window has room.
"""
from __future__ import annotations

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
sprite("kindle", [
    "...F..F.F.",
    "..FfFfFfF.",
    ".OfOfOOfO.",
    ".OOsssssO.",
    ".OsEssEs..",
    "..sssSss..",
    "...ssss..W",
    "..RRRRRR.W",
    ".sRRrrRRsW",
    ".sRRrrRR.t",
    "..bbYbbb..",
    "..rr..rr..",
    "..rr..rr..",
    ".BBB..BBB.",
], [
    "..F..F.F..",
    ".FfFfFfF..",
    ".OfOOfOfO.",
    ".OOsssssO.",
    ".OsEssEs..",
    "..sssSss..",
    "...ssss..W",
    "..RRRRRR.W",
    ".sRRrrRRsW",
    ".sRRrrRR.t",
    "..bbYbbb..",
    "..rr..rr..",
    "..rr..rr..",
    ".BBB..BBB.",
])

sprite("sera", [
    "...wwww...",
    "..wWwwWw..",
    ".wWsssWw..",
    ".wsksksw..",
    ".wsssssw..",
    "..wsSsw...",
    ".wwwyyww.y",
    "wwwwyywwyy",
    ".swwyyws.t",
    ".wwwwwww.t",
    ".wwwwwww.t",
    "wwwwwwwww.",
    "wwwwwwwww.",
    ".YY...YY..",
])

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

HERO_SPRITE = {"warrior": "kindle", "mage": "wren", "cleric": "sera", "rogue": "wren"}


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


__all__ = ["PALETTE", "SPRITES", "LARGE", "PALETTES", "HERO_SPRITE", "sprite", "frame", "size", "palette", "flat"]
