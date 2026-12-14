"""Tile types. A tile is pure data: glyph, colours and flags. Maps store tile keys."""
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

    @property
    def style(self) -> Style:
        """The tile's Style (cached)."""
        return _style(self.fg, self.bg)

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


def tile(key: str, name: str, glyph: str, fg: str, bg: str | None = None, walkable: bool = True,
         transparent: bool | None = None, tags: tuple[str, ...] = (), description: str = "") -> Tile:
    """Register (or replace) a tile type."""
    t = Tile(key, name, glyph, fg, bg, walkable, walkable if transparent is None else transparent,
             frozenset(tags), description)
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
tile("lava", "lava", "≈", "#ffb000", "#a02000", walkable=False, tags=("liquid",))
tile("rubble", "rubble", "∴", "#7a6a5a", "#141110")
tile("brazier", "brazier", "Ψ", "#ff8c42", "#141110", walkable=False, tags=("light",))

# --- overworld --------------------------------------------------------------
tile("grass", "grass", "·", "#5e9a4a", "#1b2a17")
tile("tall_grass", "tall grass", "\"", "#7cc25e", "#1b2a17")
tile("flowers", "wildflowers", "✿", "#e88aa8", "#1b2a17")
tile("tree", "tree", "♣", "#3f8f3a", "#13200f", walkable=False, transparent=False)
tile("pine", "pine", "♠", "#2f7a46", "#13200f", walkable=False, transparent=False)
tile("water", "water", "≈", "#6fb8ff", "#123a5a", walkable=False, tags=("liquid",))
tile("shallows", "shallows", "~", "#a8d8ff", "#1e4a6a", tags=("liquid",))
tile("sand", "sand", "·", "#d8c08a", "#3a3220")
tile("path", "dirt path", "·", "#b08a5a", "#2a2018")
tile("bridge", "bridge", "═", "#c08a4a", "#123a5a")
tile("rock", "boulder", "●", "#9a8f80", "#1b2a17", walkable=False)
tile("mountain", "mountain", "▲", "#a89a8a", "#2a2420", walkable=False, transparent=False)
tile("cave", "cave mouth", "∩", "#ffcf5a", "#000000", tags=("stairs", "down", "entrance"),
     description="A dark cave mouth. Warm air rises from below.")
tile("campfire", "campfire", "♨", "#ff8c42", "#1b2a17", tags=("rest",),
     description="A crackling campfire. Resting here restores the party.")
tile("sign", "signpost", "¶", "#e8d0a0", "#1b2a17", walkable=False, tags=("sign",))
tile("house", "cottage wall", "▒", "#b07a50", "#3a2418", walkable=False, transparent=False)
tile("roof", "roof", "▲", "#c04a2a", "#3a1810", walkable=False, transparent=False)
