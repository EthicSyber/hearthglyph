"""How tactics units look up close: a small pixel sprite for each job, seen from the front and
from behind, in its side's colours, for the isometric view of :mod:`.tactics_ui`.

Each sprite is drawn facing down and to the right (``front``) or up and to the right (``back``);
:func:`sprite_for` turns a unit's facing on the turned map into which one to show and whether to
flip it, so a unit always looks the way it faces. :data:`SPRITES` holds them as rows of letters,
:data:`PALETTE` what the letters are, and :func:`palette_for` puts a side's colour in."""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from .tactics_factions import FACTIONS
from ..term.iso import GRASS, SAND, STONE, WATER, IsoMap, IsoTile, IsoTree, IsoView, rippling

W, H = 9, 14                     # every sprite's size in pixels

#: What each letter in a sprite is. ``T`` and ``t`` are the side's colour, light and dark.
PALETTE = {"O": "#16161c", "S": "#e8bc94", "s": "#b8885e", "H": "#4a3020", "A": "#b4bcc8", "a": "#6e7684",
           "W": "#dfe4ec", "w": "#8a5a2a", "G": "#9ad8ff", "g": "#4a90e0", "C": "#ece8dc", "c": "#a8a090",
           "Y": "#e8c050", "R": "#c84030", "B": "#3a2a1e", "F": "#f0f0f0"}


class _Pad:
    def __init__(self) -> None:
        self.g = [["."] * W for _ in range(H)]

    def put(self, x: int, y: int, c: str) -> None:
        if 0 <= x < W and 0 <= y < H:
            self.g[y][x] = c

    def row(self, y: int, x0: int, text: str) -> None:
        for i, c in enumerate(text):
            if c != " ":
                self.put(x0 + i, y, c)

    def col(self, x: int, y0: int, y1: int, c: str) -> None:
        for y in range(y0, y1 + 1):
            self.put(x, y, c)

    def rows(self) -> tuple[str, ...]:
        return tuple("".join(r) for r in self.g)


def _body(p: _Pad, back: bool, torso: str = "T", legs: str = "a", head: str = "hair") -> None:
    """A figure standing in the middle: head on rows 3-5, body 6-10, legs 11-13."""
    if head == "hair":
        p.row(3, 3, "HHH")
        p.row(4, 3, "HHH" if back else "SSS")
        p.put(2, 4, "H")
        p.put(6, 4, "H")
        p.row(5, 3, "HHH" if back else "SsS")
    elif head == "helm":
        p.row(3, 3, "AAA")
        p.row(4, 2, "AAAAA" if back else "AaOaA")
        p.row(5, 3, "aAa" if back else "SSS")
    elif head == "hood":
        p.row(3, 3, "TTT")
        p.row(4, 2, "TTTTT" if back else "TSSST")
        p.row(5, 2, "tTTTt" if back else "tSsSt")
    p.row(6, 2, torso * 5)
    p.row(7, 1, ("S" if torso != "A" else "A") + torso * 5 + ("S" if torso != "A" else "A"))
    p.row(8, 1, ("S" if torso != "A" else "a") + torso * 5 + ("S" if torso != "A" else "a"))
    p.row(9, 2, "t" * 5)
    p.row(10, 3, torso * 3)
    p.row(11, 3, legs + " " + legs)
    p.row(12, 3, legs + " " + legs)
    p.row(13, 2, "BB BB")


def _knight(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "A", "a", "helm")
    p.row(6, 3, "TTT")                                        # a tabard in the side's colour
    p.row(10, 3, "TtT")
    p.put(4, 2, "R")                                          # a plume
    p.put(4, 1, "R")
    p.col(8, 0, 12, "W")                                      # a lance
    p.put(8, 0, "A")
    p.row(7, 0, "Aa" if not back else "aA")                   # a shield
    p.row(8, 0, "TA")
    p.row(9, 0, "AA")
    return p.rows()


def _soldier(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "a", "helm")
    p.col(8, 1, 12, "w")
    p.row(0, 8, "W")
    p.row(1, 8, "W")
    p.row(7, 0, "Ta")
    p.row(8, 0, "TT")
    return p.rows()


def _fighter(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "B")
    p.row(6, 1, "S" + "T" * 5 + "S")                          # bare shoulders
    p.col(7, 3, 9, "w")                                       # an axe over the shoulder
    p.row(2, 6, "WWW")
    p.row(3, 6, "W W")
    p.row(4, 7, "W")
    return p.rows()


def _swordsman(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "a")
    p.row(6, 2, "TCTCT")
    p.col(8, 3, 8, "W")                                       # a sword held up
    p.put(8, 9, "Y")
    p.put(7, 9, "Y")
    return p.rows()


def _archer(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "B", "hood")
    for y, x in ((3, 7), (4, 8), (5, 8), (6, 8), (7, 8), (8, 8), (9, 8), (10, 7)):
        p.put(x, y, "w")                                      # a bow
    p.col(7, 4, 9, "c")                                       # its string
    if back:
        p.col(1, 2, 7, "w")                                   # a quiver
        p.put(1, 1, "F")
    return p.rows()


def _mage(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "T", "hood")
    p.row(1, 4, "T")                                          # a pointed hood
    p.row(2, 3, "TTT")
    p.row(11, 2, "TTTTT")                                     # a robe to the ground
    p.row(12, 2, "tTTTt")
    p.row(13, 2, "tttt ")
    if not back:
        p.row(7, 7, "GG")                                     # fire in the hand
        p.row(6, 7, "gG")
    else:
        p.col(1, 4, 9, "c")                                   # a tome on the back
    return p.rows()


def _cleric(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "C", "C", "hood")
    p.row(3, 3, "CCC")
    p.row(4, 2, "C" + ("CCC" if back else "SSS") + "C")
    p.row(5, 2, "c" + ("CCC" if back else "SsS") + "c")
    p.row(7, 3, "TYT")                                        # a sash with a sign
    p.row(11, 2, "CCCCC")
    p.row(12, 2, "cCCCc")
    p.row(13, 2, "cccc ")
    p.col(8, 2, 12, "w")                                      # a staff
    p.row(1, 7, "YYY")
    p.row(2, 7, "Y Y")
    return p.rows()


def _thief(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "B", "B", "hood")
    p.row(3, 3, "BBB")
    p.row(4, 2, "B" + ("BBB" if back else "SOS") + "B")       # a mask
    p.row(5, 2, "B" + ("BBB" if back else "TTT") + "B")       # a scarf
    p.row(9, 2, "TTTTT")
    p.row(8, 7, "W")                                          # a dagger
    p.row(9, 8, "W")
    return p.rows()


def _cavalier(back: bool) -> tuple[str, ...]:
    p = _Pad()
    for y, text in ((0, "  HHH"), (1, "  SSS" if not back else "  HHH"), (2, " TTTTW"), (3, "STTTTW"),
                    (4, " tttt"), (5, "BwwwwwwB"), (6, "wwwwwwwwB"), (7, "wTTTTTww"), (8, "wwwwwww"),
                    (9, "w ww ww"), (10, "w w  w w"), (11, "B B  B B")):
        p.row(y + 2, 0, text)
    p.col(6, 0, 5, "W")                                       # a sword held high
    p.put(6, 6, "Y")
    return p.rows()


def _flier(back: bool) -> tuple[str, ...]:
    p = _Pad()
    _body(p, back, "T", "a")
    p.row(5, 0, "FF" if not back else "FFF")                  # wings
    p.row(6, 0, "FFF" if not back else "FFFF")
    p.row(7, 0, "cF")
    p.row(5, 7, "FF")
    p.row(6, 6, "FFF")
    p.row(7, 7, "Fc")
    p.col(8, 0, 9, "w")                                       # a lance
    p.put(8, 0, "W")
    return p.rows()


#: (front, back) sprites for each job in :data:`hearthglyph.engine.tactics.JOBS`.
SPRITES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    name: (fn(False), fn(True)) for name, fn in (
        ("knight", _knight), ("soldier", _soldier), ("fighter", _fighter), ("swordsman", _swordsman),
        ("archer", _archer), ("mage", _mage), ("cleric", _cleric), ("thief", _thief), ("cavalier", _cavalier),
        ("flier", _flier))}


def _shade(c: str, k: float) -> str:
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    if k >= 0:
        r, g, b = (round(v + (255 - v) * k) for v in (r, g, b))
    else:
        r, g, b = (round(v * (1 + k)) for v in (r, g, b))
    return f"#{r:02x}{g:02x}{b:02x}"


@lru_cache(maxsize=64)
def palette_for(team_colour: str, spent: bool = False, chosen: bool = False) -> tuple[tuple[str, str], ...]:
    """The palette for a side's colour (as pairs, so it can be cached): greyed when ``spent`` (it
    has acted this phase), brighter when ``chosen``."""
    pal = dict(PALETTE)
    pal["T"], pal["t"] = team_colour, _shade(team_colour, -0.35)
    if spent:
        pal = {k: _shade(_mix_grey(v), -0.15) for k, v in pal.items()}
    elif chosen:
        pal = {k: _shade(v, 0.18) for k, v in pal.items()}
    return tuple(pal.items())


def _mix_grey(c: str) -> str:
    r, g, b = (int(c[i:i + 2], 16) for i in (1, 3, 5))
    m = (r + g + b) // 3
    return "#" + "".join(f"{round(v * 0.35 + m * 0.65):02x}" for v in (r, g, b))


@lru_cache(maxsize=64)
def faction_palette(name: str, spent: bool = False, chosen: bool = False) -> tuple[tuple[str, str], ...]:
    """A faction's palette (as pairs), greyed when ``spent``, brighter when ``chosen``."""
    pal = dict(FACTIONS[name].palette)
    if spent:
        pal = {k: _shade(_mix_grey(v), -0.15) for k, v in pal.items()}
    elif chosen:
        pal = {k: _shade(v, 0.15) for k, v in pal.items()}
    return tuple(pal.items())


def sprite_for(job: str, facing: tuple[float, float], faction: str | None = None,
               look: str = "") -> tuple[tuple[str, ...], bool]:
    """The sprite to show and whether to flip it, for a unit of ``job`` facing ``facing`` as seen
    on screen: (right, down), so (1, 1) is towards the viewer and to the right. With a
    ``faction`` (a key of :data:`~.tactics_factions.FACTIONS`) it's that faction's sprite, and
    its special ``look`` (``"hero"``) when the faction has one. A job with no sprite of its own
    looks a soldier."""
    sprites = FACTIONS[faction].sprites if faction in FACTIONS else SPRITES
    front, back = sprites.get(look) or sprites.get(job, sprites["soldier"])
    right, down = facing
    return (front if down >= 0 else back), right < 0


def _shades(c: str) -> tuple[str, str, str]:
    return c, _shade(c, -0.05), _shade(c, 0.05)


#: Ready-made tops for the grounds that have them; any other ground is drawn in its own colours.
TOPS = {"grass": (GRASS, "#5a4030"), "sand": (SAND, "#a8915a"), "water": (rippling(WATER), "#1e4a7a"),
        "fort": (STONE, "#6a6a72"), "road": (("#b8a47c", "#b09c74", "#c0ac84"), "#6a5a40"),
        "bridge": (("#a07a4a", "#987244", "#a88252"), "#5a3a1e"), "forest": (("#4a7a3a", "#447436", "#508040"), "#5a4030"),
        "hill": (("#9a8a5e", "#928258", "#a29264"), "#6a5a3e"), "marsh": (("#5a7a5e", "#547458", "#608064"), "#3a4e3c")}


def iso_tiles(grounds) -> dict[str, IsoTile]:
    """An :class:`IsoTile` for each of a board's grounds (``{character: Ground}``): rock stands a
    level higher than the map says, so it reads as a block."""
    legend = {}
    for ch, g in grounds.items():
        top, side = TOPS.get(g.name) or (_shades(g.look[0]), g.look[1])
        legend[ch] = IsoTile(top, side, height=1 if g.wall else 0, walkable=g.walk and not g.wall, name=g.name)
    return legend


def iso_map(board, tile: float = 10) -> IsoMap:
    """The board as an :class:`IsoMap`, with the heights it was given."""
    return IsoMap(board.rows, iso_tiles(board.grounds), heights=[list(r) for r in board.heights],
                  view=IsoView(tile=tile, level=0.6, base=1.5))


def trees(board, m: IsoMap) -> list[IsoTree]:
    """A tree at the back corner of each forest tile (back as seen after the turn, so a unit on
    the tile stands in front of it)."""
    out = []
    for y, row in enumerate(board.rows):
        for x, ch in enumerate(row):
            if board.grounds[ch].name == "forest":
                u, v = m.turn(x + 0.5, y + 0.5)
                tx, ty = m.unturn(u - 0.28, v - 0.28)
                out.append(IsoTree(tx, ty, "#2e6a2e" if (x + y) % 2 else "#357a32", tall=0.75))
    return out


def _shadow(canvas, cx: float, cy: float, rx: float, ry: float) -> None:
    for y in range(math.floor(cy - ry), math.ceil(cy + ry) + 1):
        for x in range(math.floor(cx - rx), math.ceil(cx + rx) + 1):
            if ((x + 0.5 - cx) / rx) ** 2 + ((y + 0.5 - cy) / ry) ** 2 <= 1:
                c = canvas.get(x, y)
                if c is not None:
                    canvas.set(x, y, _shade(c, -0.4))


@lru_cache(maxsize=512)
def shrink(rows: tuple[str, ...], width: int, height: int) -> tuple[str, ...]:
    """Pixel art made smaller to ``width`` × ``height`` by keeping the commonest letter in each
    block (and leaving it clear when most of the block is), so thin lines and outlines last
    better than they would picking one pixel in each."""
    sh, sw = len(rows), max((len(r) for r in rows), default=0)
    width, height = max(1, min(width, sw)), max(1, min(height, sh))
    out = []
    for ty in range(height):
        y0, y1 = ty * sh // height, max(ty * sh // height + 1, (ty + 1) * sh // height)
        line = []
        for tx in range(width):
            x0, x1 = tx * sw // width, max(tx * sw // width + 1, (tx + 1) * sw // width)
            seen: dict[str, int] = {}
            for y in range(y0, y1):
                r = rows[y]
                for x in range(x0, x1):
                    c = r[x] if x < len(r) else "."
                    seen[c] = seen.get(c, 0) + 1
            clear = seen.pop(".", 0)
            line.append("." if not seen or clear * 2 > (y1 - y0) * (x1 - x0) else max(seen, key=seen.get))
        out.append("".join(line))
    return tuple(out)


@dataclass(eq=False)
class Figure:
    """A unit on the isometric map: its job's sprite, the way it faces, a health bar over it, a
    star over a leader, and a ring round its feet when it is chosen. ``x`` and ``y`` are the
    middle of its tile; ``face`` is its facing as seen on screen, (right, down). With a
    ``faction`` it wears that faction's look, with a thin ring of its side's ``colour`` round
    its feet so two sides in the same faction can still be told apart."""
    x: float
    y: float
    job: str
    colour: str
    face: tuple[float, float] = (1.0, 1.0)
    health: float = 1.0
    leader: bool = False
    spent: bool = False
    chosen: bool = False
    ring: str | None = None
    z: float | None = None
    faction: str | None = None
    look: str = ""

    def draw(self, canvas, sx: float, sy: float, look) -> None:
        faction = self.faction if self.faction in FACTIONS else None
        rows, flip = sprite_for(self.job, self.face, faction, self.look)
        if flip:
            width = max(len(r) for r in rows)
            rows = tuple(r.ljust(width, ".")[::-1] for r in rows)
        sw, sh = max(len(r) for r in rows), len(rows)
        tall = 0.8 * sh / H if faction is None else 1.0          # factions stand a tile tall
        px = max(0.5, look.width * tall / (sh * look.aspect))     # one sprite pixel, in canvas rows
        w, h = sw * px * look.aspect, sh * px
        if self.ring:
            canvas.ellipse(sx, sy, look.width * 0.36, max(1.0, look.width * 0.18 / look.aspect), self.ring)
        elif faction:                                             # its side's colour, small, at its feet
            canvas.ellipse(sx, sy, look.width * 0.24, max(1.0, look.width * 0.12 / look.aspect), self.colour)
        foot = min(w, look.width * 0.5)
        _shadow(canvas, sx, sy, max(1.0, foot * 0.4), max(0.5, foot * 0.2 / look.aspect))
        top = sy - h + px * 0.5
        palette = dict(faction_palette(faction, self.spent, self.chosen) if faction
                       else palette_for(self.colour, self.spent, self.chosen))
        tw, th = round(w), round(h)
        if tw < sw or th < sh:                   # smaller than drawn: keep the commonest colour of each block
            small = shrink(rows, tw, th)
            canvas.blit(round(sx - len(small[0]) / 2), round(top), small, palette)
        else:
            canvas.blit_scaled(sx - w / 2, top, rows, palette, w, h)
        bar = max(3, round(foot))
        bx, by = round(sx - bar / 2), math.floor(top) - 2
        canvas.fill("#202020", bx, by, bar, 1)
        good = "#60d060" if self.health > 0.5 else "#e0c040" if self.health > 0.25 else "#e05040"
        canvas.fill(good, bx, by, max(1, round(bar * self.health)), 1)
        if self.leader:
            canvas.fill("#ffd060", round(sx) - 1, by - 2, 2, 1)


__all__ = ["SPRITES", "PALETTE", "TOPS", "W", "H", "Figure", "iso_map", "iso_tiles", "palette_for", "sprite_for",
           "faction_palette", "shrink",
           "trees"]
