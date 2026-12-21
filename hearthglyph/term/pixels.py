"""Pixel art in the terminal: two pixels per cell, or up to eight with block characters.

Each cell shows two vertically stacked pixels with the half-block ``▀``: its foreground colour
is the top pixel and its background colour is the bottom one. A 20×18 pixel sprite therefore
takes 20×9 cells, and moving it by one *pixel* row is a half-cell step, which keeps motion smooth.

Sprites are lists of strings. Each character is looked up in a palette that maps it to a
colour; ``.`` and space are transparent::

    HEART = [
        ".RR.RR.",
        "RRRRRRR",
        ".RRRRR.",
        "..RRR..",
        "...R...",
    ]
    draw_pixels(s, 2, 0, HEART, {"R": "#ff5a4a"})

A :class:`PixelCanvas` is a picture you paint into (pixels, lines, rectangles, circles,
polygons, flood fills, sprites and images) and then draw in one of :data:`MODES`:

==============  ===============  ==============================================================
mode            pixels per cell  characters
==============  ===============  ==============================================================
``half``        1 × 2            ``▀ ▄``: exact, two colours per cell, in every terminal
``quadrant``    2 × 2            ``▘ ▚ ▟ …``, in almost every font
``sextant``     2 × 3            Unicode 13's sextants (``🬀 … 🬻``)
``octant``      2 × 4            Unicode 16's octants (``𜴀 … 𜷥``): square pixels, 8 to a cell
``braille``     2 × 4            ``⠁ … ⣿``: dots in one colour on the background
==============  ===============  ==============================================================

A cell can only show two colours, its foreground and background, so where the pixels of one
cell hold more, they're split into the two groups of most different colours and each is shown
as its average. :func:`pixel_mode` picks the finest mode the terminal draws well
(``HEARTHGLYPH_PIXELS`` overrides it), and ``hearthglyph showcase`` shows each one so you can see
what yours can do.
"""
from __future__ import annotations

import math
import os
from collections import Counter
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .color import Color, Style

TRANSPARENT = frozenset(". ")

_cache: dict[tuple[str | None, str | None], Style] = {}


def _style(fg: str | None, bg: str | None) -> Style:
    key = (fg, bg)
    st = _cache.get(key)
    if st is None:
        if len(_cache) > 20_000:                     # animated pictures make new colours every frame
            _cache.clear()
        spec = " ".join(p for p in (fg, f"on {bg}" if bg else None) if p)
        st = _cache[key] = Style.parse(spec) if spec else Style()
    return st


def pixel_size(pixels: Sequence[str]) -> tuple[int, int]:
    """``(width, height)`` of a sprite in cells (height rounds up: two pixel rows per cell)."""
    w = max((len(row) for row in pixels), default=0)
    return w, (len(pixels) + 1) // 2


def draw_pixels(s: Surface, x: int, y: int, pixels: Sequence[str], palette: Mapping[str, str],
                bg: str | None = None) -> None:
    """Draw a pixel sprite with its top-left corner at cell column ``x`` and *pixel* row ``y``.

    :param pixels: rows of palette characters; ``.`` and space are transparent
    :param palette: character → colour (anything :meth:`Color.parse` accepts)
    :param bg: the colour behind transparent pixels that share a cell with an opaque one
        (defaults to the terminal's own background)
    :raises HearthValueError: if a character isn't in the palette
    """
    height = len(pixels)

    def px(col: int, row: int) -> str | None:
        r = row - y
        if 0 <= r < height:
            line = pixels[r]
            if 0 <= col < len(line):
                ch = line[col]
                if ch in TRANSPARENT:
                    return None
                try:
                    return palette[ch]
                except KeyError:
                    raise HearthValueError(f"pixel {ch!r} has no colour in the palette",
                                           hint="add it to the palette, or use '.' for transparent",
                                           value=ch) from None
        return None

    width = max((len(row) for row in pixels), default=0)
    first, last = y // 2, (y + height + 1) // 2
    for cy in range(first, last + 1):
        for col in range(width):
            top, bottom = px(col, cy * 2), px(col, cy * 2 + 1)
            if top is None and bottom is None:
                continue
            if top is not None and bottom is not None:
                s.text(x + col, cy, "▀", _style(top, bottom))
            elif top is not None:
                s.text(x + col, cy, "▀", _style(top, bg))
            else:
                s.text(x + col, cy, "▄", _style(bottom, bg))


# ------------------------------------------------------------------------------- modes
#: Each mode's pixels per cell, ``(columns, rows)``.
MODES: dict[str, tuple[int, int]] = {"half": (1, 2), "quadrant": (2, 2), "sextant": (2, 3), "octant": (2, 4),
                                     "braille": (2, 4)}

#: How tall a pixel is for its width in each mode, for a cell twice as tall as it is wide.
ASPECT: dict[str, float] = {"half": 1.0, "quadrant": 2.0, "sextant": 4 / 3, "octant": 1.0, "braille": 1.0}

# A cell's pixels, left to right and top to bottom, are the bits of a mask: bit 0 the top left.
_QUADRANTS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"


def _bits(*cells: int) -> int:
    """The mask with these pixels set, numbered from 1 as Unicode numbers sextants and octants."""
    return sum(1 << (c - 1) for c in cells)


def _sextants() -> list[str]:
    table = [""] * 64
    table[0], table[63], table[_bits(1, 3, 5)], table[_bits(2, 4, 6)] = " ", "█", "▌", "▐"
    cp = 0x1FB00                                   # Unicode 13 numbers the rest in order, skipping those
    for m in range(1, 63):
        if not table[m]:
            table[m] = chr(cp)
            cp += 1
    return table


def _octants() -> list[str]:
    table = [""] * 256
    known = {(): " ", (1, 2, 3, 4, 5, 6, 7, 8): "█", (1, 2, 3, 4): "▀", (5, 6, 7, 8): "▄", (1, 3, 5, 7): "▌",
             (2, 4, 6, 8): "▐", (7, 8): "▂", (3, 4, 5, 6, 7, 8): "▆", (1, 2): "\U0001FB82",
             (1, 2, 3, 4, 5, 6): "\U0001FB85", (3, 5): "\U0001FBE6", (4, 6): "\U0001FBE7", (1,): "\U0001CEA8",
             (2,): "\U0001CEAB", (7,): "\U0001CEA3", (8,): "\U0001CEA0"}
    quarter = {1: (1, 3), 2: (2, 4), 4: (5, 7), 8: (6, 8)}         # a quadrant is two octants
    for m, ch in enumerate(_QUADRANTS):
        known.setdefault(tuple(sorted(o for q, cells in quarter.items() if m & q for o in cells)), ch)
    for cells, ch in known.items():
        table[_bits(*cells)] = ch
    cp = 0x1CD00                                   # Unicode 16 numbers the rest in order, skipping those
    for m in range(1, 255):
        if not table[m]:
            table[m] = chr(cp)
            cp += 1
    return table


_SEXTANTS = _sextants()
_OCTANTS = _octants()
_BRAILLE_BITS = (0x01, 0x08, 0x02, 0x10, 0x04, 0x20, 0x40, 0x80)   # our bit order → braille's dots
_BRAILLE = [chr(0x2800 + sum(b for i, b in enumerate(_BRAILLE_BITS) if m >> i & 1)) for m in range(256)]
_CHARS = {"quadrant": _QUADRANTS, "sextant": _SEXTANTS, "octant": _OCTANTS, "braille": _BRAILLE}


def block_char(mode: str, mask: int) -> str:
    """The character showing the pixels of ``mask`` (bit 0 the top-left pixel, then along each row)."""
    if mode == "half":
        return " ▀▄█"[mask & 3]
    try:
        return _CHARS[mode][mask]
    except KeyError:
        raise HearthValueError(f"no pixel mode {mode!r}", hint=", ".join(MODES)) from None


#: Terminals that draw sextants and octants themselves, whatever the font.
_OCTANT_TERMINALS = ("ghostty", "kitty", "wezterm", "foot", "contour")


def pixel_mode(env: Mapping[str, str] | None = None) -> str:
    """The finest mode this terminal draws well: ``HEARTHGLYPH_PIXELS`` if set; ``octant`` in
    terminals that draw block characters themselves (Ghostty, kitty, WezTerm, foot, Contour);
    ``sextant`` in Windows Terminal; otherwise ``quadrant``, which almost every font has."""
    env = os.environ if env is None else env
    forced = (env.get("HEARTHGLYPH_PIXELS") or "").strip().lower()
    if forced in MODES:
        return forced
    term = env.get("TERM", "").lower()
    program = env.get("TERM_PROGRAM", "").lower()
    if env.get("KITTY_WINDOW_ID") or any(n in term or n in program for n in _OCTANT_TERMINALS):
        return "octant"
    if env.get("WT_SESSION"):
        return "sextant"
    return "quadrant"


def pixel_modes(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """The modes worth offering in this terminal, coarsest first (for a key that switches
    between them): all of half, quadrant, sextant and octant where octants are drawn (or
    ``HEARTHGLYPH_PIXELS`` is set); without octant elsewhere, as most fonts don't have the
    octant characters yet (Unicode 16) and show a box with a question mark for each."""
    env = os.environ if env is None else env
    if (env.get("HEARTHGLYPH_PIXELS") or "").strip().lower() in MODES or pixel_mode(env) == "octant":
        return ("half", "quadrant", "sextant", "octant")
    return ("half", "quadrant", "sextant")


# ------------------------------------------------------------------------------- colours
_rgb_cache: dict[str, tuple[int, int, int]] = {}


def _rgb(c: str) -> tuple[int, int, int]:
    v = _rgb_cache.get(c)
    if v is None:
        v = _rgb_cache[c] = Color.parse(c).rgb()
    return v


def _hex(r: float, g: float, b: float) -> str:
    return f"#{round(r):02x}{round(g):02x}{round(b):02x}"


def _mean(colours: list[str]) -> str:
    if len(set(colours)) == 1:
        return colours[0]
    rs = [_rgb(c) for c in colours]
    n = len(rs)
    return _hex(sum(r for r, _, _ in rs) / n, sum(g for _, g, _ in rs) / n, sum(b for _, _, b in rs) / n)


def _avg(rgbs: list[tuple[int, int, int]]) -> str:
    """The average colour, rounded a little so that neighbouring cells share styles."""
    n = len(rgbs)
    r = sum(c[0] for c in rgbs) / n
    g = sum(c[1] for c in rgbs) / n
    b = sum(c[2] for c in rgbs) / n
    return "#%02x%02x%02x" % (min(255, round(r / 4) * 4), min(255, round(g / 4) * 4), min(255, round(b / 4) * 4))


#: Two colours closer than this (weighted squared RGB, as :func:`_dist`) share a cell as one: a
#: block character that splits a cell between them shows nothing but, in some terminals, a
#: hairline where the character falls short of the cell's edge.
ALIKE = 300


def _dist(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
    return (a[0] - b[0]) ** 2 * 3 + (a[1] - b[1]) ** 2 * 4 + (a[2] - b[2]) ** 2 * 2


def two_colours(pixels: Sequence[str | None], bg: str | None = None) -> tuple[int, str | None, str | None]:
    """Split one cell's pixels into a foreground and a background: ``(mask, fg, bg)``, the mask
    holding the pixels shown in ``fg``. Transparent pixels (None) take ``bg``; with no ``bg``
    they stay the terminal's own background, and the rest share one colour (the commonest)."""
    if bg is None and None in pixels:
        shown = [c for c in pixels if c is not None]
        if not shown:
            return 0, None, None
        mask = sum(1 << i for i, c in enumerate(pixels) if c is not None)
        return mask, Counter(shown).most_common(1)[0][0], None
    cols = [bg if c is None else c for c in pixels]
    counts = Counter(cols)
    if len(counts) == 1:
        return (1 << len(cols)) - 1, cols[0], bg
    if len(counts) == 2:
        a = cols[0] if cols[0] != bg else next(c for c in counts if c != bg)    # the background stays behind
        b = next(c for c in counts if c != a)
        if _dist(_rgb(a), _rgb(b)) < ALIKE:                     # no one could tell them apart: one colour
            rgbs = [_rgb(c) for c in cols]
            return (1 << len(cols)) - 1, _avg(rgbs), None if bg is None else _avg(rgbs)
        return sum(1 << i for i, c in enumerate(cols) if c == a), a, b
    rgbs = [_rgb(c) for c in cols]                            # brighter ones in front, darker behind
    lums = [r * 3 + g * 6 + b for r, g, b in rgbs]
    lo, hi = min(lums), max(lums)
    if hi - lo < 30:                                          # all much alike: one colour
        return (1 << len(cols)) - 1, _avg(rgbs), None if bg is None else _avg(rgbs)
    mid = (lo + hi) / 2
    mask, bit, n, m = 0, 1, 0, 0
    fr = fg = fb = br = bg_ = bb = 0                          # (:func:`_avg` of each lot, in one go)
    for (r, g, b_), lum in zip(rgbs, lums):
        if lum >= mid:
            mask |= bit
            n += 1
            fr += r
            fg += g
            fb += b_
        else:
            m += 1
            br += r
            bg_ += g
            bb += b_
        bit <<= 1
    return (mask, "#%02x%02x%02x" % (min(255, round(fr / n / 4) * 4), min(255, round(fg / n / 4) * 4),
                                     min(255, round(fb / n / 4) * 4)),
            "#%02x%02x%02x" % (min(255, round(br / m / 4) * 4), min(255, round(bg_ / m / 4) * 4),
                               min(255, round(bb / m / 4) * 4)))


_cell_cache: dict[tuple, tuple[str, Style]] = {}


def _cell(mode: str, pixels: tuple, bg: str | None) -> tuple[str, Style] | None:
    key = (mode, pixels, bg)
    got = _cell_cache.get(key)
    if got is None:
        if len(_cell_cache) > 50_000:
            _cell_cache.clear()
        mask, fg, back = two_colours(pixels, bg)
        full = (1 << len(pixels)) - 1
        if fg is None:
            return None
        if back is not None and 0 < mask < full and bin(mask).count("1") > len(pixels) // 2:
            # the glyph draws the fewer pixels on the rest: terminals that leave a sliver at the
            # cell's edge then show the colour around it there, not a thin line of the other one
            mask, fg, back = full ^ mask, back, fg
        if mask == full:
            got = (" ", _style(None, fg))                     # a cell of one colour: shown as space
        else:
            got = (_CHARS[mode][mask], _style(fg, back))
        _cell_cache[key] = got
    return got


# ------------------------------------------------------------------------------- canvas
class PixelCanvas:
    """A grid of pixels you paint into, then draw onto a surface in a :data:`MODES` mode.

    Pixels hold a colour string (``"#ff8c42"``) or ``None`` (transparent: the cell's background
    shows through). Useful when many things overlap, like a tile map with characters on it,
    because the whole frame is composed first and turned into cells once::

        c = PixelCanvas.for_cells(40, 10, mode="octant")     # 80 × 40 pixels in 40 × 10 cells
        c.fill("#1b2a17")
        c.circle(40, 20, 12, "#ffcf5a", fill=True)
        c.line(0, 39, 79, 0, "#ff8c42")
        c.blit(10, 4, SPRITE, PALETTE)
        c.draw(surface)

    :param mode: how it's drawn (``"half"`` by default; change it any time)
    """

    def __init__(self, width: int, height: int, fill: str | None = None, mode: str = "half"):
        width, height = max(0, width), max(0, height)          # a window too small draws nothing
        self.width, self.height = width, height
        self.px: list[str | None] = [fill] * (width * height)
        self.mode = mode

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, mode: str) -> None:
        if mode not in MODES:
            raise HearthValueError(f"no pixel mode {mode!r}", hint=", ".join(MODES))
        self._mode = mode

    @classmethod
    def for_cells(cls, columns: int, rows: int, mode: str = "half", fill: str | None = None) -> "PixelCanvas":
        """A canvas filling ``columns`` × ``rows`` cells in ``mode``."""
        if mode not in MODES:
            raise HearthValueError(f"no pixel mode {mode!r}", hint=", ".join(MODES))
        cw, ch = MODES[mode]
        return cls(columns * cw, rows * ch, fill, mode)

    @property
    def cells(self) -> tuple[int, int]:
        """How many cells it takes in its mode, ``(columns, rows)``."""
        cw, ch = MODES[self._mode]
        return -(-self.width // cw), -(-self.height // ch)

    @property
    def aspect(self) -> float:
        """How tall each pixel looks for its width in this mode (circles allow for it)."""
        return ASPECT[self._mode]

    # ---------------------------------------------------------------- pixels
    def get(self, x: int, y: int) -> str | None:
        """The colour at ``(x, y)`` (None outside the canvas or where transparent)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.px[y * self.width + x]
        return None

    def set(self, x: int, y: int, colour: str | None) -> None:
        """Paint one pixel (ignored outside the canvas)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            self.px[y * self.width + x] = colour

    def clear(self, colour: str | None = None) -> None:
        """Every pixel ``colour`` (transparent by default)."""
        self.px[:] = [colour] * (self.width * self.height)

    def fill(self, colour: str | None, x: int = 0, y: int = 0, w: int | None = None, h: int | None = None) -> None:
        """Fill a rectangle (the whole canvas by default)."""
        w = self.width - x if w is None else w
        h = self.height - y if h is None else h
        x0, x1 = max(0, x), min(self.width, x + w)
        if x1 <= x0:
            return
        for yy in range(max(0, y), min(self.height, y + h)):
            row = yy * self.width
            self.px[row + x0:row + x1] = [colour] * (x1 - x0)

    def _span(self, y: int, x0: int, x1: int, colour: str | None) -> None:
        """Pixels ``x0`` to ``x1`` inclusive on row ``y``."""
        if 0 <= y < self.height:
            a, b = max(0, min(x0, x1)), min(self.width - 1, max(x0, x1))
            if a <= b:
                row = y * self.width
                self.px[row + a:row + b + 1] = [colour] * (b - a + 1)

    # ---------------------------------------------------------------- shapes
    def line(self, x0: float, y0: float, x1: float, y1: float, colour: str | None, width: int = 1) -> None:
        """A straight line from ``(x0, y0)`` to ``(x1, y1)``, both ends included; ``width`` > 1
        draws a square brush that many pixels across."""
        x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        lo = -(width // 2)
        while True:
            if width <= 1:
                self.set(x0, y0, colour)
            else:
                self.fill(colour, x0 + lo, y0 + lo, width, width)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def lines(self, points: Iterable[tuple[float, float]], colour: str | None, closed: bool = False,
              width: int = 1) -> None:
        """Lines joining ``points`` in turn (and back to the first when ``closed``)."""
        pts = list(points)
        for a, b in zip(pts, pts[1:] + (pts[:1] if closed else [])):
            self.line(a[0], a[1], b[0], b[1], colour, width)

    def rect(self, x: int, y: int, w: int, h: int, colour: str | None, fill: bool = False) -> None:
        """A rectangle's outline (or the whole of it, with ``fill``)."""
        if w <= 0 or h <= 0:
            return
        if fill:
            self.fill(colour, x, y, w, h)
            return
        self._span(y, x, x + w - 1, colour)
        self._span(y + h - 1, x, x + w - 1, colour)
        for yy in range(y + 1, y + h - 1):
            self.set(x, yy, colour)
            self.set(x + w - 1, yy, colour)

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, colour: str | None, fill: bool = False) -> None:
        """An ellipse centred on ``(cx, cy)`` with radii ``rx`` across and ``ry`` down."""
        if rx < 0 or ry < 0:
            return
        rows: dict[int, tuple[int, int]] = {}
        ex, ey = rx + 0.5, ry + 0.5                 # pixels whose centres fall inside
        for y in range(math.ceil(cy - ey), math.floor(cy + ey) + 1):
            k = min(1.0, abs(y - cy) / ey)
            half = ex * math.sqrt(1 - k * k)
            a, b = math.ceil(cx - half - 1e-9), math.floor(cx + half + 1e-9)
            if a <= b:
                rows[y] = (a, b)
        if fill:
            for y, (a, b) in rows.items():
                self._span(y, a, b, colour)
            return

        def inside(x: int, y: int) -> bool:
            r = rows.get(y)
            return r is not None and r[0] <= x <= r[1]
        for y, (a, b) in rows.items():           # the edge: pixels inside with a neighbour outside
            for x in range(a, b + 1):
                if not (inside(x - 1, y) and inside(x + 1, y) and inside(x, y - 1) and inside(x, y + 1)):
                    self.set(x, y, colour)

    def circle(self, cx: float, cy: float, r: float, colour: str | None, fill: bool = False) -> None:
        """A circle that looks round in this mode: ``r`` pixels across, as many as look as tall."""
        self.ellipse(cx, cy, r, r / self.aspect, colour, fill)

    def polygon(self, points: Sequence[tuple[float, float]], colour: str | None, fill: bool = True,
                outline: bool = True) -> None:
        """A polygon (filled by the even-odd rule, or just its outline). ``outline=False`` fills
        only the pixels whose middles are inside, so polygons sharing edges (tiles) fit together
        exactly, without an outline's staircase poking into the next one."""
        pts = [(float(x), float(y)) for x, y in points]
        if len(pts) < 3 or not fill:
            self.lines(pts, colour, closed=len(pts) >= 3)
            return
        top = max(0, math.floor(min(y for _, y in pts)))
        bottom = min(self.height - 1, math.ceil(max(y for _, y in pts)))
        edges = list(zip(pts, pts[1:] + pts[:1]))
        for y in range(top, bottom + 1):
            yc = y + 0.5
            xs = sorted(x0 + (yc - y0) * (x1 - x0) / (y1 - y0)
                        for (x0, y0), (x1, y1) in edges if (y0 <= yc < y1) or (y1 <= yc < y0))
            for a, b in zip(xs[::2], xs[1::2]):
                if math.ceil(a - 0.5) <= math.floor(b - 0.5):
                    self._span(y, math.ceil(a - 0.5), math.floor(b - 0.5), colour)
        if outline:
            self.lines(pts, colour, closed=True)

    def flood(self, x: int, y: int, colour: str | None) -> int:
        """Fill the area of one colour around ``(x, y)`` (four ways); returns how many pixels changed."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            return 0
        W, H, px = self.width, self.height, self.px
        old = px[y * W + x]
        if old == colour:
            return 0
        todo, n = [(x, y)], 0
        while todo:
            x, y = todo.pop()
            row = y * W
            a = x
            while a > 0 and px[row + a - 1] == old:
                a -= 1
            b = x
            while b < W - 1 and px[row + b + 1] == old:
                b += 1
            if px[row + x] != old:
                continue
            px[row + a:row + b + 1] = [colour] * (b - a + 1)
            n += b - a + 1
            for ny in (y - 1, y + 1):
                if 0 <= ny < H:
                    nrow, i = ny * W, a
                    while i <= b:
                        if px[nrow + i] == old:
                            todo.append((i, ny))
                            while i <= b and px[nrow + i] == old:
                                i += 1
                        i += 1
        return n

    # ---------------------------------------------------------------- pictures
    def blit(self, x: int, y: int, pixels: Sequence[str], palette: Mapping[str, str],
             tint: Callable[[str], str] | None = None, scale: int = 1, flip: bool = False) -> None:
        """Paint a sprite with its top-left at ``(x, y)``: ``tint`` maps each colour (to dim it,
        say), ``scale`` makes each pixel a square that many across, ``flip`` mirrors it."""
        W, H, px = self.width, self.height, self.px
        scale = max(1, int(scale))
        for r, line in enumerate(pixels):
            if flip:
                line = line[::-1].rjust(max(len(row) for row in pixels), ".")
            for c, ch in enumerate(line):
                if ch in TRANSPARENT:
                    continue
                try:
                    col = palette[ch]
                except KeyError:
                    raise HearthValueError(f"pixel {ch!r} has no colour in the palette",
                                           hint="add it to the palette, or use '.' for transparent",
                                           value=ch) from None
                col = tint(col) if tint else col
                if scale == 1:
                    xx, yy = x + c, y + r
                    if 0 <= xx < W and 0 <= yy < H:
                        px[yy * W + xx] = col
                else:
                    self.fill(col, x + c * scale, y + r * scale, scale, scale)

    def blit_transformed(self, x: float, y: float, pixels: Sequence[str], palette: Mapping[str, str],
                         angle: float = 0.0, scale: "float | tuple[float, float]" = 1.0, smooth: bool = False,
                         flip: bool = False, pivot: tuple[float, float] | None = None,
                         tint: Callable[[str], str] | None = None, square: bool = False) -> None:
        """Paint a sprite turned ``angle`` degrees clockwise and scaled (any size, one number or
        across and down), with its ``pivot`` (its middle by default) at ``(x, y)``. The
        canvas's pixel aspect is allowed for, so the sprite keeps its shape on screen.
        ``smooth`` gives cleaner edges when turned (see :func:`hearthglyph.term.sprites.transform`).
        ``square`` is for art drawn with square pixels: it keeps its proportions on a canvas
        whose pixels are taller than they are wide (quadrants, sextants)."""
        from .sprites import transform
        if square:
            sx, sy = (scale, scale) if isinstance(scale, (int, float)) else scale
            scale = (sx, sy / self.aspect)
        rows, (px, py) = transform(pixels, angle, scale, self.aspect, smooth, flip, pivot)
        if rows:
            self.blit(round(x - px), round(y - py), rows, palette, tint=tint)

    def blit_scaled(self, x: float, y: float, pixels: Sequence[str], palette: Mapping[str, str], width: float,
                    height: float, bottom: float | None = None) -> None:
        """Paint a sprite stretched to ``width`` × ``height`` canvas pixels (any size, nearest
        pixel), its top left at ``(x, y)``, cut off at row ``bottom`` if given (behind a hill).
        Only the pixels that show are visited, so a huge sprite mostly off the canvas is cheap.
        For turning as well, see :meth:`blit_transformed`."""
        w = max((len(r) for r in pixels), default=0)
        h = len(pixels)
        tw, th = round(width), round(height)
        if not w or not h or tw <= 0 or th <= 0:
            return
        left, top = round(x), round(y)
        W, H = self.width, self.height
        x0, x1 = max(0, left), min(W, left + tw)
        y1 = min(H, top + th) if bottom is None else min(H, top + th, math.floor(bottom))
        y0 = max(0, top)
        if x0 >= x1 or y0 >= y1:
            return
        cols = [(i - left) * w // tw for i in range(x0, x1)]
        px = self.px
        for yy in range(y0, y1):
            row = pixels[(yy - top) * h // th]
            base = yy * W
            n = len(row)
            for i, sx in zip(range(x0, x1), cols):
                if sx < n:
                    ch = row[sx]
                    if ch not in TRANSPARENT:
                        c = palette.get(ch)
                        if c is not None:
                            px[base + i] = c

    def recolor(self, mapping: Mapping[str, str | None]) -> int:
        """Change every pixel of each colour in ``mapping`` to the colour it maps to, all at once
        (so colours can swap round); returns how many changed. For palette swaps and
        :func:`~hearthglyph.term.sprites.cycle_colours`."""
        if not mapping:
            return 0
        n = 0
        px = self.px
        for i, c in enumerate(px):
            if c in mapping:
                px[i] = mapping[c]
                n += 1
        return n

    def image(self, img: Any, x: int = 0, y: int = 0, min_alpha: int = 128) -> None:
        """Paint an :class:`~hearthglyph.term.image.Image` with its top-left at ``(x, y)``
        (pixels less opaque than ``min_alpha`` are left alone)."""
        data, iw = img.data, img.width
        for r in range(max(0, -y), min(img.height, self.height - y)):
            row = (y + r) * self.width
            for c in range(max(0, -x), min(iw, self.width - x)):
                i = (r * iw + c) * 4
                if data[i + 3] >= min_alpha:
                    self.px[row + x + c] = f"#{data[i]:02x}{data[i + 1]:02x}{data[i + 2]:02x}"

    def canvas(self, other: "PixelCanvas", x: int = 0, y: int = 0) -> None:
        """Paint another canvas's opaque pixels with its top-left at ``(x, y)``."""
        for r in range(max(0, -y), min(other.height, self.height - y)):
            src = r * other.width
            row = (y + r) * self.width
            for c in range(max(0, -x), min(other.width, self.width - x)):
                v = other.px[src + c]
                if v is not None:
                    self.px[row + x + c] = v

    # ---------------------------------------------------------------- drawing
    def draw(self, s: Surface, x: int = 0, y: int = 0, bg: str | None = None, mode: str | None = None) -> None:
        """Draw onto ``s`` with the canvas's top-left at cell ``(x, y)``, in its own mode or
        ``mode``. ``bg`` is the colour behind transparent pixels sharing a cell with others."""
        mode = mode or self._mode
        if mode == "half":
            self._draw_half(s, x, y, bg)
            return
        if mode not in MODES:
            raise HearthValueError(f"no pixel mode {mode!r}", hint=", ".join(MODES))
        cw, ch = MODES[mode]
        W, H, px = self.width, self.height, self.px
        columns, rows = -(-W // cw), -(-H // ch)
        # every character here is one cell wide, so they go straight into the buffer
        buf, clip = s.buffer, s.clip
        left, top = s.to_abs(x, y)
        first, last = max(0, -left, clip.x - left), min(columns, buf.width - left, clip.right - left)
        if first >= last:
            return
        put, known, empty = buf._set, _cell_cache, (None,) * (cw * ch)
        blank: list[str | None] = [None] * (columns * cw)
        short = blank[W:]                                         # to fill out a part cell at the right
        for cy in range(max(0, -top, clip.y - top), min(rows, buf.height - top, clip.bottom - top)):
            lines = [px[yy * W:yy * W + W] + short if yy < H else blank for yy in range(cy * ch, cy * ch + ch)]
            at = (top + cy) * buf.width + left
            cells = zip(*[line[first * cw + dx:last * cw:cw] for line in lines for dx in range(cw)])
            for cx, key in enumerate(cells, first):
                if key == empty:
                    continue
                got = known.get((mode, key, bg)) or _cell(mode, key, bg)
                if got is not None:
                    put(at + cx, left + cx, got[0], got[1])

    def _draw_half(self, s: Surface, x: int, y: int, bg: str | None) -> None:
        W, px = self.width, self.px
        for cy in range(self.height // 2 + self.height % 2):
            top_row = cy * 2 * W
            bot_row = top_row + W if cy * 2 + 1 < self.height else None
            for cx in range(W):
                top = px[top_row + cx]
                bottom = px[bot_row + cx] if bot_row is not None else None
                if top is None and bottom is None:
                    continue
                if top is not None and bottom is not None:
                    s.text(x + cx, y + cy, "▀", _style(top, bottom))
                elif top is not None:
                    s.text(x + cx, y + cy, "▀", _style(top, bg))
                else:
                    s.text(x + cx, y + cy, "▄", _style(bottom, bg))


__all__ = ["draw_pixels", "pixel_size", "PixelCanvas", "TRANSPARENT", "MODES", "ASPECT", "pixel_mode", "pixel_modes",
           "block_char", "two_colours"]
