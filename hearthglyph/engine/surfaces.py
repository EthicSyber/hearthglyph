"""Textures with some depth to them, for walls, roofs, trunks and leaves in 3D
(:mod:`hearthglyph.engine.mesh3d`) and first person alike. Each is drawn from scratch, lit from
the top left, and repeats without a seam::

    from hearthglyph.engine.mesh3d import cylinder
    from hearthglyph.engine.surfaces import bark, cobbles

    trunk = cylinder(0.3, 2.0, texture=bark())

``size`` is how many world units one copy covers, and ``seed`` gives another of the same kind.
The plainer ones, and the finer :func:`~hearthglyph.engine.sector.brickwork`, are in
:mod:`hearthglyph.engine.sector`. Every texture here holds few enough colours to be kept in a
model file.
"""
from __future__ import annotations

import math
import string
from typing import Callable, Sequence

from ..term.chroma import mix
from ..term.mode7 import Texture
from .sector import _noise, brickwork

_LETTERS = string.ascii_letters + string.digits
SUN, NIGHT = "#fff0d0", "#0c0a14"


def _paint(width: int, height: int, size: float, fn: Callable[[int, int], "str | None"]) -> Texture:
    """A texture from a function of each square's place."""
    known: dict[str, str] = {}
    rows = []
    for y in range(height):
        row = ""
        for x in range(width):
            c = fn(x, y)
            row += "." if c is None else known.setdefault(c, _LETTERS[len(known) % len(_LETTERS)])
        rows.append(row)
    return Texture(rows, {ch: c for c, ch in known.items()}, scale=size / width)


def _tones(color: str, light: float = 0.3, dark: float = 0.55) -> tuple[str, str, str, str, str]:
    """A colour from bright to dark: lit edge, light, itself, shaded, in shadow."""
    return (mix(color, SUN, light), mix(color, SUN, light * 0.4), color, mix(color, NIGHT, dark * 0.45),
            mix(color, NIGHT, dark))


def _cells(width: int, height: int, across: int, down: int, seed: int) -> list[list[tuple[int, float, float, float]]]:
    """Every square's nearest of ``across`` × ``down`` scattered points, wrapping round: ``(which,
    how close it is to the next one, how far left of it, how far above it)``."""
    w, h = width / across, height / down
    points = [((i + 0.2 + 0.6 * _noise(i, j, seed)) * w, (j + 0.2 + 0.6 * _noise(i, j, seed + 1)) * h, j * across + i)
              for j in range(down) for i in range(across)]
    out = []
    for y in range(height):
        row = []
        for x in range(width):
            near = []
            for px, py, k in points:
                dx, dy = (x + 0.5 - px + width / 2) % width - width / 2, (y + 0.5 - py + height / 2) % height - height / 2
                near.append((math.hypot(dx, dy), k, dx, dy))
            near.sort()
            row.append((near[0][1], near[1][0] - near[0][0], near[0][2], near[0][3]))
        out.append(row)
    return out


def stonework(colors: Sequence[str] = ("#8a8478", "#7a746a", "#989286", "#3a3632"), size: float = 3.2,
              seed: int = 6) -> Texture:
    """Cut stone blocks with lit edges, for castle walls (three stones and the mortar)."""
    return brickwork(colors, size, seed)


def cobbles(color: str = "#7a756c", size: float = 2.4, seed: int = 3) -> Texture:
    """Rounded stones set in earth, for yards and streets."""
    cells = _cells(32, 32, 5, 5, seed)
    shades = [_tones(mix(color, tint, 0.18)) for tint in ("#8a7a60", "#60687a", "#a0a098")]
    joint = mix(color, NIGHT, 0.58)

    def at(x: int, y: int) -> str:
        k, edge, dx, dy = cells[y][x]
        if edge < 1.1:
            return joint
        lit, light, own, dim, _ = shades[k % 3]
        tilt = dx + dy
        return lit if tilt < -2.6 else light if tilt < -0.8 else own if tilt < 2 else dim
    return _paint(32, 32, size, at)


def rock(color: str = "#7a7068", size: float = 2.0, seed: int = 5) -> Texture:
    """Rough stone with cracks running through it."""
    cells = _cells(32, 32, 3, 3, seed)
    lit, light, own, dim, dark = _tones(color, 0.25, 0.5)

    def at(x: int, y: int) -> str:
        _, edge, dx, dy = cells[y][x]
        n = _noise(x // 2, y // 2, seed) * 0.6 + _noise(x, y, seed + 2) * 0.4
        if edge < 0.7:
            return dark
        if edge < 1.8 and dx + dy < 0:                            # the lip of a crack catches the light
            return lit
        return light if n > 0.68 else dim if n < 0.3 else own
    return _paint(32, 32, size, at)


def plaster(color: str = "#d8ccb0", size: float = 3.0, seed: int = 2) -> Texture:
    """A plastered wall, a little stained."""
    _, light, own, dim, _ = _tones(color, 0.3, 0.22)

    def at(x: int, y: int) -> str:
        n = _noise(x // 4, y // 3, seed) * 0.55 + _noise(x, y, seed + 1) * 0.45
        return light if n > 0.72 else dim if n < 0.26 else own
    return _paint(24, 24, size, at)


def timbered(wall: str = "#d8ccb0", beam: str = "#5a3e28", size: float = 3.0, seed: int = 2) -> Texture:
    """Plaster between dark beams, crossed by a brace, for the upper floors of old houses."""
    under = plaster(wall, size, seed).grid
    lit, _, own, _, dark = _tones(beam, 0.22, 0.4)

    def at(x: int, y: int) -> str:
        if y < 3 or x < 3:
            return lit if (y == 0 and y < 3) or (x == 0 and y >= 3) else dark if y == 2 or (x == 2 and y >= 3) else own
        brace = (x - 3) - (y - 3)
        if abs(brace) <= 1:
            return lit if brace == 1 else dark if brace == -1 else own
        return under[y][x] or wall
    return _paint(24, 24, size, at)


def roof_tiles(color: str = "#a0482e", size: float = 1.6, seed: int = 4) -> Texture:
    """Rows of round-ended tiles, each casting a shadow on the row below."""
    shades = [_tones(mix(color, tint, 0.15), 0.25, 0.6) for tint in ("#d07040", "#603038", "#a06a50")]

    def at(x: int, y: int) -> str:
        course, k = divmod(y, 6)
        which, j = divmod((x + (4 if course % 2 else 0)) % 24, 8)
        lit, light, own, dim, dark = shades[(which + course * 2 + seed) % 3]
        cut = abs(j - 3.5)                                        # the round end
        if k == 5 and cut > 1.6 or k == 4 and cut > 3:
            return dark
        if j == 7:
            return dim
        return dark if k == 0 else lit if j == 0 or k == 4 else light if j < 3 else own
    return _paint(24, 24, size, at)


def bark(color: str = "#6a4e36", size: float = 1.0, seed: int = 8) -> Texture:
    """Ridges running up a trunk."""
    lit, light, own, dim, dark = _tones(color, 0.22, 0.6)

    def at(x: int, y: int) -> str:
        shift = int(_noise(0, y // 5, seed) * 3)
        k = (x + shift) % 4
        broken = _noise((x + shift) // 4, y // 4, seed + 1) < 0.22
        if k == 3 or broken and k == 0:
            return dark
        return lit if k == 0 else dim if k == 2 else light if _noise(x, y, seed + 2) > 0.75 else own
    return _paint(16, 20, size, at)


def leaves(color: str = "#4a7a30", size: float = 1.6, seed: int = 9) -> Texture:
    """Clumps of leaves, bright on top and dark between."""
    cells = _cells(24, 24, 6, 6, seed)
    shades = [_tones(mix(color, tint, 0.2), 0.28, 0.62) for tint in ("#a0a030", "#206030", "#507030")]

    def at(x: int, y: int) -> str:
        k, edge, dx, dy = cells[y][x]
        lit, light, own, dim, dark = shades[k % 3]
        if edge < 0.55:
            return dark
        return lit if dy < -1.1 and dx < 0.8 else light if dy < -0.2 else own if dy < 1 else dim
    return _paint(24, 24, size, at)


def needles(color: str = "#2e5a38", size: float = 1.2, seed: int = 10) -> Texture:
    """Fir branches hanging in layers."""
    lit, light, own, dim, dark = _tones(color, 0.22, 0.6)

    def at(x: int, y: int) -> str:
        k = (y + (x % 4 in (1, 2)) * 2 + int(_noise(x // 4, 0, seed) * 3)) % 8
        if k == 7:
            return dark
        return lit if k < 2 and x % 4 == 1 else light if k < 3 else own if k < 5 else dim
    return _paint(16, 16, size, at)


def staves(color: str = "#8a5e36", hoop: str = "#5a5a62", size: float = 2.0, hoops: Sequence[int] = (3, 9, 18, 24)) -> Texture:
    """A barrel's side, top to bottom once: upright staves held by iron hoops (at those rows of 28)."""
    lit, light, own, dim, dark = _tones(color, 0.22, 0.6)
    bright, _, metal, _, shadow = _tones(hoop, 0.4, 0.6)

    def at(x: int, y: int) -> str:
        for h in hoops:
            if h <= y <= h + 1:
                return bright if y == h else metal
            if y == h + 2:
                return shadow
        k = x % 6
        if k == 5:
            return dark
        return lit if k == 0 else dim if k == 4 else light if _noise(x // 6, y // 3, 3) > 0.7 else own
    return _paint(24, 28, size, at)


def iron(color: str = "#5a5e68", size: float = 1.0, seed: int = 11) -> Texture:
    """Riveted plate."""
    lit, light, own, dim, dark = _tones(color, 0.4, 0.55)

    def at(x: int, y: int) -> str:
        if x == 15 or y == 15:
            return dark
        if x == 0 or y == 0:
            return light
        if x in (3, 4, 11, 12) and y in (3, 4, 11, 12):
            return lit if x in (3, 11) and y in (3, 11) else dim
        return light if _noise(x // 3, y, seed) > 0.82 else own
    return _paint(16, 16, size, at)


def window(frame: str = "#5a3e28", glass: str = "#8ab0c8", size: float = 1.0) -> Texture:
    """Four panes in a frame, once: put it on a thin box. Give a warm ``glass`` and
    ``glow`` for a lamp behind it."""
    lit, _, own, _, dark = _tones(frame, 0.25, 0.5)
    shine, _, pane, deep, _ = _tones(glass, 0.6, 0.35)

    def at(x: int, y: int) -> str:
        if x in (0, 15) or y in (0, 15):
            return lit if y == 0 or x == 0 else dark
        if x in (1, 14) or y in (1, 14) or x in (7, 8) or y in (7, 8):
            return own
        i, j = (x - 2) % 7 if x < 7 else x - 9, y - 2 if y < 7 else y - 9
        return dark if j == 0 or i == 0 else shine if i + j in (4, 5) else pane if i + j < 8 else deep
    return _paint(16, 16, size, at)


def panelled(color: str = "#6a4a2e", size: float = 1.0) -> Texture:
    """A door: upright boards, two iron bands and a ring to pull, once."""
    lit, _, own, dim, dark = _tones(color, 0.25, 0.55)
    bright, _, metal, _, shadow = _tones("#55555e", 0.4, 0.5)

    def at(x: int, y: int) -> str:
        if x in (0, 15) or y == 0:
            return dark
        if y in (5, 6, 22, 23):
            return bright if y in (5, 22) else metal
        if y in (7, 24):
            return shadow
        if x in (12, 13) and 14 <= y <= 17:
            return bright if y == 14 or x == 12 else shadow
        return dark if x % 5 == 0 else lit if x % 5 == 1 else dim if x % 5 == 4 else own
    return _paint(16, 32, size, at)


def flame(colors: Sequence[str] = ("#fff4c0", "#ffd860", "#ffa030", "#f06a18", "#c03a10"), size: float = 0.4,
          seed: int = 13) -> Texture:
    """Fire, brightest at the bottom, top to bottom once."""
    def at(x: int, y: int) -> str:
        tongue = _noise(x // 2, 0, seed) * 4 + _noise(x, y // 2, seed + 1) * 2.4
        return colors[max(0, min(len(colors) - 1, int((15 - y) / 16 * 5.6 + tongue * 0.5 - 1)))]
    return _paint(12, 16, size, at)


def blades(color: str = "#5a9a3a", flowers: Sequence[str] = (), size: float = 1.0, seed: int = 12) -> Texture:
    """A tuft of grass, see-through between the blades, with ``flowers`` of those colours."""
    lit, light, own, dim, _ = _tones(color, 0.3, 0.45)
    grid: list[list[str | None]] = [[None] * 24 for _ in range(20)]
    for i in range(15):
        x = 1.5 + i * 1.5
        tall = 8 + int(_noise(i, 1, seed) * 10)
        lean = (_noise(i, 2, seed) - 0.5) * 6
        for y in range(tall):
            k = y / tall
            col = int(x + lean * k * k)
            if 0 <= col < 24:
                grid[19 - y][col] = dim if k < 0.25 else own if k < 0.55 else light if k < 0.85 else lit
        if flowers and i % 3 == 1:
            c, col, top = flowers[(i // 3) % len(flowers)], int(x + lean), 19 - tall
            for dx, dy in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)):
                if 0 <= col + dx < 24 and 0 <= top + dy < 20:
                    grid[top + dy][col + dx] = mix(c, SUN, 0.6) if (dx, dy) == (0, 0) else c
    return _paint(24, 20, size, lambda x, y: grid[y][x])


__all__ = ["stonework", "cobbles", "rock", "plaster", "timbered", "roof_tiles", "bark", "leaves", "needles", "staves",
           "iron", "window", "panelled", "flame", "blades"]
