"""Tile types. A tile is pure data: glyph, colours and flags. Maps store tile keys.

A tile can also have *variants* (alternative glyph/colour pairs picked per cell, so a meadow
isn't one repeated character) and an *animation* (``"wave"`` for water, ``"flicker"`` for fire,
``"sway"`` for tall grass). :meth:`Tile.look` returns what a given cell shows at a given time.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..errors import Registry
from ..term import Style


@dataclass(frozen=True)
class Tile:
    key: str
    name: str
    glyph: str
    fg: str
    bg: str | None = None
    walkable: bool = True
    transparent: bool = True
    tags: frozenset[str] = field(default_factory=frozenset)
    description: str = ""
    variants: tuple[tuple[str, str], ...] = ()     # (glyph, fg) alternatives, picked per cell
    anim: str | None = None                        # "wave" | "flicker" | "sway"

    @property
    def style(self) -> Style:
        """The tile's Style (cached)."""
        return _style(self.fg, self.bg)

    def look(self, x: int, y: int, t: float = 0.0) -> tuple[str, Style]:
        """The glyph and style cell ``(x, y)`` shows at time ``t`` (variants and animation)."""
        glyph, fg = self.glyph, self.fg
        v = self.variants
        if v:
            h = _hash(x, y)
            if self.anim:
                h += int(t * _SPEED[self.anim] + (x * 0.7 + y * 1.3 if self.anim == "wave" else h % 5))
            if self.anim == "sway":       # most cells hold still; a slow wave passes through
                if (x + int(t * 3)) % 9 not in (0, 1):
                    return self.glyph, self.style
            glyph, fg = v[h % len(v)]
        return glyph, _style(fg, self.bg)

    def has(self, tag: str) -> bool:
        """True if the tile has a tag."""
        return tag in self.tags


_STYLE_CACHE: dict[tuple, Style] = {}


def _style(fg: str, bg: str | None) -> Style:
    k = (fg, bg)
    if k not in _STYLE_CACHE:
        _STYLE_CACHE[k] = Style.parse(fg + (f" on {bg}" if bg else ""))
    return _STYLE_CACHE[k]


TILES: Registry = Registry("tile")

_SPEED = {"wave": 1.6, "flicker": 7.0, "sway": 2.0}


def _hash(x: int, y: int) -> int:
    """A stable pseudo-random number for a cell (same every frame and every run)."""
    h = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return h ^ (h >> 16)


def tile(key: str, name: str, glyph: str, fg: str, bg: str | None = None, walkable: bool = True,
         transparent: bool | None = None, tags: tuple[str, ...] = (), description: str = "",
         variants: tuple[tuple[str, str], ...] = (), anim: str | None = None) -> Tile:
    """Register (or replace) a tile type."""
    t = Tile(key, name, glyph, fg, bg, walkable, walkable if transparent is None else transparent,
             frozenset(tags), description, tuple(variants), anim)
    TILES[key] = t
    return t


# --- dungeon ----------------------------------------------------------------
tile("void", "nothing", " ", "#000000", walkable=False, transparent=False)
tile("floor", "stone floor", "·", "#5c534c", "#141110")
tile("wall", "stone wall", "█", "#5a4c43", "#2a221e", walkable=False)
tile("cracked", "cracked wall", "▓", "#8a6a50", "#2a221e", walkable=False, tags=("bombable",),
     description="The masonry is cracked. A bomb could open it.")
tile("door", "wooden door", "+", "#c08a4a", "#141110", transparent=False, tags=("door",))
tile("door_open", "open door", "'", "#c08a4a", "#141110", tags=("door",))
tile("locked", "locked door", "+", "#ffd24a", "#3a2a10", walkable=False, transparent=False, tags=("locked",),
     description="Locked. A small key would open it.")
tile("sealed", "sealed stairs", "▼", "#ff8c42", "#3a1a10", walkable=False, tags=("locked",),
     description="Stairs sealed by an ember lock. A small key would open it.")
tile("stairs_down", "stairs down", ">", "#ffcf5a", "#141110", tags=("stairs", "down"))
tile("stairs_up", "stairs up", "<", "#ffcf5a", "#141110", tags=("stairs", "up"))
tile("lava", "lava", "≈", "#ffb000", "#a02000", walkable=False, tags=("liquid",), anim="wave",
     variants=(("≈", "#ffb000"), ("~", "#ffd24a"), ("≈", "#ff7a2a"), ("~", "#ffcf5a")))
tile("rubble", "rubble", "∴", "#7a6a5a", "#141110")
tile("brazier", "brazier", "Ψ", "#ff8c42", "#141110", walkable=False, tags=("light",), anim="flicker",
     variants=(("Ψ", "#ff8c42"), ("Ψ", "#ffcf5a"), ("Ψ", "#ff6a2a"), ("Ψ", "#fff0b0")))

# --- overworld --------------------------------------------------------------
G = "#1b2a17"   # meadow ground
tile("grass", "grass", "·", "#5e9a4a", G,
     variants=(("·", "#5e9a4a"), ("·", "#4e8a3e"), ("'", "#6aaa52"), (",", "#548f42"), (" ", "#5e9a4a"),
               ("·", "#6fae56"), ("`", "#4a7f3a"), (" ", "#5e9a4a")))
tile("tall_grass", "tall grass", "\"", "#7cc25e", G, anim="sway",
     variants=(("'", "#8ed06e"), ("\"", "#7cc25e"), ("\"", "#6ab04e")))
tile("flowers", "wildflowers", "✿", "#e88aa8", G,
     variants=(("✿", "#e88aa8"), ("❀", "#ffd24a"), ("✿", "#f0f0ff"), ("❀", "#c08aff"), ("✿", "#ff8c6a")))
tile("tree", "tree", "♣", "#3f8f3a", "#13200f", walkable=False, transparent=False,
     variants=(("♣", "#3f8f3a"), ("♣", "#4f9f42"), ("♣", "#357a30"), ("♠", "#3a8a3a")))
tile("pine", "pine", "♠", "#2f7a46", "#13200f", walkable=False, transparent=False,
     variants=(("♠", "#2f7a46"), ("♠", "#3a8a50"), ("▲", "#2a6a3e"), ("♠", "#25683a")))
tile("water", "water", "≈", "#6fb8ff", "#123a5a", walkable=False, tags=("liquid",), anim="wave",
     variants=(("≈", "#6fb8ff"), ("~", "#8fc8ff"), ("≈", "#5aa0e8"), ("~", "#a8d8ff"), (" ", "#6fb8ff")))
tile("shallows", "shallows", "~", "#a8d8ff", "#1e4a6a", tags=("liquid",), anim="wave",
     variants=(("~", "#a8d8ff"), ("~", "#c8e8ff"), ("·", "#8fc8ff"), ("~", "#90c0ee")))
tile("sand", "sand", "·", "#d8c08a", "#3a3220", variants=(("·", "#d8c08a"), (".", "#c8b07a"), (" ", "#d8c08a")))
tile("path", "dirt path", "·", "#b08a5a", "#2a2018", variants=(("·", "#b08a5a"), (".", "#9a7a4e"), (" ", "#b08a5a")))
tile("bridge", "bridge", "═", "#c08a4a", "#123a5a")
tile("rock", "boulder", "●", "#9a8f80", G, walkable=False, variants=(("●", "#9a8f80"), ("●", "#8a8070")))
tile("mountain", "mountain", "▲", "#a89a8a", "#2a2420", walkable=False, transparent=False,
     variants=(("▲", "#a89a8a"), ("▲", "#c8bcae"), ("^", "#8a7e70")))
tile("cave", "cave mouth", "∩", "#ffcf5a", "#000000", tags=("stairs", "down", "entrance"),
     description="A dark cave mouth. Warm air rises from below.")
tile("campfire", "campfire", "♨", "#ff8c42", G, tags=("rest",), anim="flicker",
     variants=(("♨", "#ff8c42"), ("♨", "#ffcf5a"), ("♨", "#ff6a2a"), ("♨", "#fff0b0")),
     description="A crackling campfire. Resting here restores the party.")
tile("sign", "signpost", "¶", "#e8d0a0", G, walkable=False, tags=("sign",))
tile("house", "cottage wall", "▒", "#b07a50", "#3a2418", walkable=False, transparent=False)
tile("roof", "roof", "▲", "#c04a2a", "#3a1810", walkable=False, transparent=False,
     variants=(("▲", "#c04a2a"), ("▲", "#a83a20")))
tile("window", "window", "▣", "#ffd27a", "#3a2418", walkable=False, transparent=False,
     description="Warm light through the glass.")
tile("fence", "fence", "╪", "#a07a4a", G, walkable=False)
tile("crops", "wheat", "\"", "#e8c860", "#3a3018", anim="sway",
     variants=(("\"", "#e8c860"), ("'", "#d8b850"), ("\"", "#f0d878")))
tile("anvil", "anvil", "π", "#9aa6b4", "#221a16", walkable=False, description="Orla's anvil, still warm.")
tile("well", "well", "◍", "#9ab0c8", G, walkable=False, description="A stone well. The water is cold and clean.")
tile("grave", "gravestone", "∩", "#9a9590", "#1a1c1a", walkable=False,
     variants=(("∩", "#9a9590"), ("†", "#8a8580"), ("∩", "#7a7570")))
tile("graveyard", "graveyard soil", "·", "#4a4f48", "#1a1c1a",
     variants=(("·", "#4a4f48"), (",", "#3f4a3a"), (" ", "#4a4f48"), ("·", "#55584f")))
tile("ruin", "ruined wall", "▙", "#8a8580", "#262422", walkable=False, transparent=False,
     variants=(("▙", "#8a8580"), ("▟", "#7a7570"), ("▛", "#9a9590"), ("█", "#6a6560")))
tile("chapel_floor", "chapel floor", "░", "#5a5550", "#1e1c1a")
tile("bog", "bog", "~", "#7a8a4a", "#1e2614", anim="wave",
     variants=(("~", "#7a8a4a"), ("≈", "#6a7a3e"), ("°", "#9aaa5a"), ("~", "#5a6a34")),
     description="Sucking mud. It stinks of rot.")
tile("dead_tree", "dead tree", "ψ", "#7a6a5a", "#1e2614", walkable=False,
     variants=(("ψ", "#7a6a5a"), ("Ψ", "#6a5a4a"), ("ψ", "#8a7a68")))
tile("reeds", "reeds", "|", "#8a9a5a", "#1e2614", anim="sway",
     variants=(("|", "#8a9a5a"), ("¦", "#9aaa6a"), ("!", "#7a8a4a")))
tile("ash", "ash", "·", "#6a5e56", "#221a16",
     variants=(("·", "#6a5e56"), (".", "#7a6a60"), (" ", "#6a5e56"), ("'", "#8a6a50")))
tile("ember_vent", "ember vent", "∴", "#ff6a2a", "#2a1810", anim="flicker", tags=("hazard",),
     variants=(("∴", "#ff6a2a"), ("∵", "#ffb000"), ("∴", "#c03a1a")),
     description="The ground glows. Better step around it.")
