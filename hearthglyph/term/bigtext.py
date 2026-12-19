"""Big text from pixel fonts, for title screens, scores and announcers::

    from hearthglyph.term.bigtext import Announcer, draw_big, draw_big_cells

    draw_big(canvas, None, 4, "HEARTHGLYPH", scale=3, colors=("#fff6c8", "#ff8c42", "#a02000"),
             outline="#1a0a04", shadow="#000000", wave=1.5, t=self.t)       # None: centred
    draw_big_cells(s, 2, 1, "SCORE 1200", font="small")                    # straight onto the screen

    calls = Announcer(on_slam=lambda text: self.shake())
    calls.say("ROUND 1")
    calls.say("FIGHT!", colors=("#ffffff", "#ff3a3a"))
    calls.update(dt)
    calls.draw(canvas)

Two fonts come with it: ``block`` (bold, 5×7 pixels a letter) and ``small`` (3×5). Letters keep
their shape in every pixel mode (a font pixel is square on screen). Lower case is drawn as
capitals; anything the font hasn't got is drawn as ``?``.
"""
from __future__ import annotations

import math
from typing import Callable, Mapping, Sequence

from ..errors import HearthValueError
from .pixels import MODES, PixelCanvas


def _font(spec: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in spec.strip().splitlines():
        ch, rows = line.split(" ", 1)
        out[" " if ch == "SP" else ch] = rows.split()
    return out


BLOCK = _font("""
A .###. #...# #...# ##### #...# #...# #...#
B ####. #...# #...# ####. #...# #...# ####.
C .###. #...# #.... #.... #.... #...# .###.
D ####. #...# #...# #...# #...# #...# ####.
E ##### #.... #.... ####. #.... #.... #####
F ##### #.... #.... ####. #.... #.... #....
G .###. #...# #.... #.### #...# #...# .####
H #...# #...# #...# ##### #...# #...# #...#
I ##### ..#.. ..#.. ..#.. ..#.. ..#.. #####
J ..### ...#. ...#. ...#. #..#. #..#. .##..
K #...# #..#. #.#.. ##... #.#.. #..#. #...#
L #.... #.... #.... #.... #.... #.... #####
M #...# ##.## #.#.# #.#.# #...# #...# #...#
N #...# ##..# #.#.# #.#.# #..## #...# #...#
O .###. #...# #...# #...# #...# #...# .###.
P ####. #...# #...# ####. #.... #.... #....
Q .###. #...# #...# #...# #.#.# #..#. .##.#
R ####. #...# #...# ####. #.#.. #..#. #...#
S .#### #.... #.... .###. ....# ....# ####.
T ##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..
U #...# #...# #...# #...# #...# #...# .###.
V #...# #...# #...# #...# #...# .#.#. ..#..
W #...# #...# #...# #.#.# #.#.# ##.## #...#
X #...# #...# .#.#. ..#.. .#.#. #...# #...#
Y #...# #...# .#.#. ..#.. ..#.. ..#.. ..#..
Z ##### ....# ...#. ..#.. .#... #.... #####
0 .###. #...# #..## #.#.# ##..# #...# .###.
1 ..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.
2 .###. #...# ....# ...#. ..#.. .#... #####
3 ####. ....# ....# .###. ....# ....# ####.
4 ...#. ..##. .#.#. #..#. ##### ...#. ...#.
5 ##### #.... ####. ....# ....# #...# .###.
6 .###. #.... #.... ####. #...# #...# .###.
7 ##### ....# ...#. ..#.. .#... .#... .#...
8 .###. #...# #...# .###. #...# #...# .###.
9 .###. #...# #...# .#### ....# ....# .###.
! # # # # # . #
? .###. #...# ....# ...#. ..#.. ..... ..#..
. . . . . . . #
, .. .. .. .. .. .# #.
: . # . . . # .
; .. .# .. .. .. .# #.
- .... .... .... #### .... .... ....
+ ..... ..#.. ..#.. ##### ..#.. ..#.. .....
= ..... ..... ##### ..... ##### ..... .....
' # # . . . . .
" #.# #.# ... ... ... ... ...
/ ....# ...#. ...#. ..#.. .#... .#... #....
( .# #. #. #. #. #. .#
) #. .# .# .# .# .# #.
& .##.. #..#. #.#.. .#... #.#.# #..#. .##.#
# .#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.
* ..... #.#.# .###. ##### .###. #.#.# .....
% ##..# ##.#. ...#. ..#.. .#... .#.## #..##
< ...# ..#. .#.. #... .#.. ..#. ...#
> #... .#.. ..#. ...# ..#. .#.. #...
_ ..... ..... ..... ..... ..... ..... #####
SP ... ... ... ... ... ... ...
""")

SMALL = _font("""
A .#. #.# ### #.# #.#
B ##. #.# ##. #.# ##.
C .## #.. #.. #.. .##
D ##. #.# #.# #.# ##.
E ### #.. ##. #.. ###
F ### #.. ##. #.. #..
G .## #.. #.# #.# .##
H #.# #.# ### #.# #.#
I ### .#. .#. .#. ###
J ..# ..# ..# #.# .#.
K #.# #.# ##. #.# #.#
L #.. #.. #.. #.. ###
M #...# ##.## #.#.# #...# #...#
N #..# ##.# #.## #..# #..#
O .#. #.# #.# #.# .#.
P ##. #.# ##. #.. #..
Q .#. #.# #.# ##. .##
R ##. #.# ##. #.# #.#
S .## #.. .#. ..# ##.
T ### .#. .#. .#. .#.
U #.# #.# #.# #.# ###
V #.# #.# #.# #.# .#.
W #...# #...# #.#.# ##.## #...#
X #.# #.# .#. #.# #.#
Y #.# #.# .#. .#. .#.
Z ### ..# .#. #.. ###
0 ### #.# #.# #.# ###
1 .#. ##. .#. .#. ###
2 ##. ..# .#. #.. ###
3 ##. ..# .#. ..# ##.
4 #.# #.# ### ..# ..#
5 ### #.. ##. ..# ##.
6 .## #.. ### #.# ###
7 ### ..# .#. .#. .#.
8 ### #.# ### #.# ###
9 ### #.# ### ..# ##.
! # # # . #
? ##. ..# .#. ... .#.
. . . . . #
, . . . # #
: . # . # .
; . # . # #
- ... ... ### ... ...
+ ... .#. ### .#. ...
= ... ### ... ### ...
' # # . . .
" #.# #.# ... ... ...
/ ..# ..# .#. #.. #..
( .# #. #. #. .#
) #. .# .# .# #.
& .#. #.# .#. #.# .##
# #.# ### #.# ### #.#
* ... #.# .#. #.# ...
% #.# ..# .#. #.. #.#
< ..# .#. #.. .#. ..#
> #.. .#. ..# .#. #..
_ ... ... ... ... ###
SP .. .. .. .. ..
""")

#: The fonts that come with it.
FONTS: dict[str, dict[str, list[str]]] = {"block": BLOCK, "small": SMALL}

#: A few ready gradients, top to bottom.
FIRE = ("#fff6c8", "#ffcf5a", "#ff8c42", "#e04a1a", "#a02000")
ICE = ("#ffffff", "#c8f0ff", "#7ac8f0", "#3a80c8", "#1a4a8a")
GOLD = ("#fff8d0", "#ffe070", "#e8b030", "#b07818", "#6a4008")
NEON = ("#ffd0ff", "#ff6ad8", "#c83aff", "#6a3aff", "#2a6aff")


def _get_font(font: "str | Mapping[str, Sequence[str]]") -> Mapping[str, Sequence[str]]:
    if isinstance(font, str):
        if font not in FONTS:
            raise HearthValueError(f"there's no font called {font!r}", hint=f"try one of {', '.join(FONTS)}",
                                   value=font)
        return FONTS[font]
    return font


def _glyph(font: Mapping[str, Sequence[str]], ch: str) -> Sequence[str]:
    got = font.get(ch) or font.get(ch.upper()) or font.get("?")
    if got is None:
        raise HearthValueError(f"the font has no {ch!r} and no '?' to stand in for it", value=ch)
    return got


def layout(text: str, font: "str | Mapping[str, Sequence[str]]" = "block", spacing: int = 1,
           line_gap: int = 2) -> list[tuple[Sequence[str], int, int]]:
    """Where each letter goes, in font pixels: ``(rows, x, y)`` for each one (spaces too).
    Lines (``\\n``) are each centred under the widest."""
    f = _get_font(font)
    height = len(_glyph(f, "?"))
    lines = text.split("\n")
    widths = []
    for line in lines:
        w = sum(len(_glyph(f, ch)[0]) + spacing for ch in line) - (spacing if line else 0)
        widths.append(max(0, w))
    widest = max(widths, default=0)
    out = []
    for n, line in enumerate(lines):
        x = (widest - widths[n]) // 2
        for ch in line:
            g = _glyph(f, ch)
            out.append((g, x, n * (height + line_gap)))
            x += len(g[0]) + spacing
    return out


def measure(text: str, font: "str | Mapping[str, Sequence[str]]" = "block", spacing: int = 1,
            line_gap: int = 2) -> tuple[int, int]:
    """How big ``text`` is in font pixels, across and down."""
    f = _get_font(font)
    height = len(_glyph(f, "?"))
    lines = text.split("\n")
    placed = layout(text, f, spacing, line_gap)
    width = max((x + len(g[0]) for g, x, _ in placed), default=0)
    return width, len(lines) * height + (len(lines) - 1) * line_gap


def text_rows(text: str, font: "str | Mapping[str, Sequence[str]]" = "block", spacing: int = 1,
              line_gap: int = 2, ink: str = "#") -> list[str]:
    """``text`` as sprite rows (``ink`` for set pixels, ``.`` for the rest), to blit, turn or
    scale like any sprite."""
    w, h = measure(text, font, spacing, line_gap)
    grid = [["."] * w for _ in range(h)]
    for g, x, y in layout(text, font, spacing, line_gap):
        for j, row in enumerate(g):
            for i, c in enumerate(row):
                if c == "#":
                    grid[y + j][x + i] = ink
    return ["".join(r) for r in grid]


def _ramp(colors: Sequence[str], n: int) -> list[str]:
    from .retro import ramp
    return ramp(colors, max(2, n)) if len(colors) > 1 else [colors[0]] * max(1, n)


def units(canvas: PixelCanvas, scale: float = 1.0, square: bool = True) -> tuple[int, int]:
    """How many canvas pixels across and down one font pixel takes at ``scale``: whole pixels,
    so every letter comes out the same (a scale of 2.7 would make some strokes 2 wide and some
    3), and about square on screen when ``square``."""
    if square:
        down = max(1, round(scale / canvas.aspect))
        return max(1, round(down * canvas.aspect)), down
    return max(1, round(scale)), max(1, round(scale))


def draw_big(canvas: PixelCanvas, x: float | None, y: float | None, text: str,
             font: "str | Mapping[str, Sequence[str]]" = "block", scale: float = 1.0,
             colors: Sequence[str] = ("#ffffff",), outline: str | None = None, shadow: str | None = None,
             wave: float = 0.0, t: float = 0.0, shine: str | None = None, spacing: int = 1,
             line_gap: int = 2, square: bool = True) -> tuple[int, int, int, int]:
    """Draw ``text`` big on a pixel canvas, its top left at ``(x, y)`` (None for either: centred).

    :param scale: canvas pixels across for each font pixel (rounded to whole pixels: :func:`units`)
    :param colors: one colour, or several for a gradient from top to bottom
    :param outline: a colour all round the letters
    :param shadow: a colour for a shadow down and to the right
    :param wave: how far letters bob up and down, in font pixels (with ``t``)
    :param shine: a colour for a band of light sweeping across (with ``t``)
    :param square: keep font pixels square on screen (False: one canvas pixel down each)
    :returns: the box drawn in, ``(x, y, width, height)`` in canvas pixels
    """
    if scale <= 0 or not colors:
        raise HearthValueError("scale must be more than 0, with at least one colour", value=scale)
    from .motion import reduce_motion
    still = reduce_motion()
    f = _get_font(font)
    fw, fh = measure(text, f, spacing, line_gap)
    ux, uy = units(canvas, scale, square)
    pad = (1 if outline else 0) + (1 if shadow else 0)
    W, H = fw * ux, fh * uy
    if x is None:
        x = (canvas.width - W) / 2
    if y is None:
        y = (canvas.height - H) / 2
    glyph_h = len(_glyph(f, "?"))
    grad = _ramp(colors, glyph_h)
    letters = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"[:glyph_h]
    palette = {letters[i]: grad[i] for i in range(glyph_h)}
    if shine:
        palette["S"] = shine
    band = ((t * 30) % (fw + glyph_h + 24)) - 12 if shine and not still else None
    for n, (g, gx, gy) in enumerate(layout(text, f, spacing, line_gap)):
        if not any("#" in r for r in g):
            continue
        dy = 0.0 if still or not wave else math.sin(t * 6 + n * 0.7) * wave
        left, top = x + gx * ux, y + (gy + dy) * uy
        gw, gh = len(g[0]) * ux, len(g) * uy
        mask = [r.replace("#", "m") for r in g]
        if shadow:                                         # past the outline, if there is one
            k = 2 if outline else 1
            canvas.blit_scaled(left + k * ux, top + k * uy, mask, {"m": shadow}, gw, gh)
        if outline:
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
                canvas.blit_scaled(left + ox * ux, top + oy * uy, mask, {"m": outline}, gw, gh)
        rows = []
        for j, r in enumerate(g):
            line = []
            for i, c in enumerate(r):
                if c != "#":
                    line.append(".")
                elif band is not None and 0 <= (gx + i + j) - band < 3:
                    line.append("S")
                else:
                    line.append(letters[min(j, glyph_h - 1)])
            rows.append("".join(line))
        canvas.blit_scaled(left, top, rows, palette, gw, gh)
    return round(x) - pad, round(y) - pad, round(W) + 2 * pad, round(H) + 2 * pad


def cells_size(text: str, font: "str | Mapping[str, Sequence[str]]" = "block", scale: float = 1.0,
               mode: str = "half", spacing: int = 1, line_gap: int = 2) -> tuple[int, int]:
    """How many terminal cells ``text`` takes when drawn with :func:`draw_big_cells`."""
    cols, rows = MODES[mode]
    fw, fh = measure(text, font, spacing, line_gap)
    ux, uy = units(PixelCanvas(1, 1, mode=mode), scale)
    return math.ceil(fw * ux / cols) + 2, math.ceil(fh * uy / rows) + 2


def draw_big_cells(s, x: int, y: int, text: str, font: "str | Mapping[str, Sequence[str]]" = "block",
                   scale: float = 1.0, colors: Sequence[str] = ("#ffffff",), mode: str = "half", **look) -> tuple[int, int]:
    """Draw big text straight onto a surface at cell ``(x, y)``, leaving the cells around the
    letters as they were (``look``: anything :func:`draw_big` takes). Returns its size in cells."""
    if mode not in MODES:
        raise HearthValueError(f"there's no pixel mode {mode!r}", value=mode)
    cw, ch = cells_size(text, font, scale, mode, look.get("spacing", 1), look.get("line_gap", 2))
    c = PixelCanvas.for_cells(cw, ch, mode)
    cols, rows = MODES[mode]
    draw_big(c, cols, rows, text, font, scale, colors, **look)
    c.draw(s, x - 1, y - 1)
    return cw, ch


class Announcer:
    """Calls that slam onto the screen one after another: "ROUND 1", "FIGHT!", "K.O.".

    :param scale: the size of a call once it has landed (canvas pixels a font pixel; None:
        as big as fits across a third of the canvas's width, at most 6)
    :param on_slam: called with the text as each call lands (shake the screen, play a sound)
    """

    STYLES = ("slam", "drop", "slide")

    def __init__(self, font: str = "block", scale: float | None = None, colors: Sequence[str] = GOLD,
                 outline: str | None = "#1a0e04", shadow: str | None = "#000000",
                 on_slam: Callable[[str], None] | None = None):
        self.font, self.scale, self.colors = font, scale, tuple(colors)
        self.outline, self.shadow, self.on_slam = outline, shadow, on_slam
        self.queue: list[dict] = []
        self.current: dict | None = None
        self.t = 0.0

    def say(self, text: str, colors: Sequence[str] | None = None, hold: float = 0.9, style: str = "slam") -> None:
        """Queue a call: it comes in, stays for ``hold`` seconds and goes."""
        if style not in self.STYLES:
            raise HearthValueError(f"there's no style {style!r}", hint=f"try one of {', '.join(self.STYLES)}",
                                   value=style)
        self.queue.append({"text": text, "colors": tuple(colors) if colors else self.colors, "hold": hold,
                           "style": style})

    @property
    def showing(self) -> str | None:
        """The call on screen now, if any."""
        return self.current["text"] if self.current else None

    @property
    def done(self) -> bool:
        """Whether every call has come and gone."""
        return self.current is None and not self.queue

    def clear(self) -> None:
        """Drop every call, the one showing too."""
        self.queue.clear()
        self.current = None

    IN, OUT = 0.28, 0.22

    def update(self, dt: float) -> None:
        """Move the calls on by ``dt`` seconds."""
        if self.current is None:
            if not self.queue:
                return
            self.current = self.queue.pop(0)
            self.current["age"] = 0.0
            self.current["landed"] = False
        cur = self.current
        cur["age"] += dt
        if not cur["landed"] and cur["age"] >= self.IN:
            cur["landed"] = True
            if self.on_slam:
                self.on_slam(cur["text"])
        if cur["age"] >= self.IN + cur["hold"] + self.OUT:
            self.current = None

    def draw(self, canvas: PixelCanvas) -> None:
        """Draw the call that's showing, if any."""
        cur = self.current
        if cur is None:
            return
        from .anim import EASINGS
        from .motion import reduce_motion
        fw, fh = measure(cur["text"], self.font)
        size = self.scale or max(1.0, min(6.0, canvas.width * 2 / 3 / max(1, fw)))
        age, hold = cur["age"], cur["hold"]
        k_in = min(1.0, age / self.IN)
        k_out = max(0.0, (age - self.IN - hold) / self.OUT)
        scale, dx, dy = size, 0.0, 0.0
        if not reduce_motion():
            if cur["style"] == "slam":
                scale = size * (1 + 2.2 * (1 - EASINGS["out_back"](k_in))) * (1 + 0.6 * k_out)
            elif cur["style"] == "drop":
                dy = -(1 - EASINGS["out_bounce"](k_in)) * canvas.height - k_out * canvas.height
            else:
                dx = (1 - EASINGS["out_cubic"](k_in)) * canvas.width - k_out * k_out * canvas.width
        if k_out >= 1 or scale <= 0:
            return
        ux, uy = units(canvas, scale)
        w, h = fw * ux, fh * uy
        draw_big(canvas, (canvas.width - w) / 2 + dx, (canvas.height - h) / 2 + dy, cur["text"], self.font,
                 scale, cur["colors"], outline=self.outline, shadow=self.shadow)


__all__ = ["draw_big", "draw_big_cells", "units", "text_rows", "layout", "measure", "cells_size", "Announcer",
           "FONTS", "BLOCK", "SMALL", "FIRE", "ICE", "GOLD", "NEON"]
