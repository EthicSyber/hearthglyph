"""Pixel art in the terminal, two pixels per cell.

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
"""
from __future__ import annotations

from typing import Mapping, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .color import Style

TRANSPARENT = frozenset(". ")

_cache: dict[tuple[str | None, str | None], Style] = {}


def _style(fg: str | None, bg: str | None) -> Style:
    key = (fg, bg)
    st = _cache.get(key)
    if st is None:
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


class PixelCanvas:
    """A grid of pixels you paint into, then draw onto a surface two pixels per cell.

    Pixels hold a colour string (``"#ff8c42"``) or ``None`` (transparent: the cell's background
    shows through). Useful when many things overlap, like a tile map with characters on it,
    because the whole frame is composed first and turned into cells once::

        c = PixelCanvas(40, 20)
        c.fill("#1b2a17")
        c.blit(10, 4, SPRITE, PALETTE)
        c.draw(surface)
    """

    def __init__(self, width: int, height: int, fill: str | None = None):
        self.width, self.height = width, height
        self.px: list[str | None] = [fill] * (width * height)

    def get(self, x: int, y: int) -> str | None:
        """The colour at ``(x, y)`` (None outside the canvas or where transparent)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.px[y * self.width + x]
        return None

    def set(self, x: int, y: int, colour: str | None) -> None:
        """Paint one pixel (ignored outside the canvas)."""
        if 0 <= x < self.width and 0 <= y < self.height:
            self.px[y * self.width + x] = colour

    def fill(self, colour: str | None, x: int = 0, y: int = 0, w: int | None = None, h: int | None = None) -> None:
        """Fill a rectangle (the whole canvas by default)."""
        w = self.width - x if w is None else w
        h = self.height - y if h is None else h
        for yy in range(max(0, y), min(self.height, y + h)):
            row = yy * self.width
            for xx in range(max(0, x), min(self.width, x + w)):
                self.px[row + xx] = colour

    def blit(self, x: int, y: int, pixels: Sequence[str], palette: Mapping[str, str],
             tint=None) -> None:
        """Paint a sprite with its top-left at ``(x, y)``. ``tint`` maps each colour (e.g. to dim it)."""
        W, H, px = self.width, self.height, self.px
        for r, line in enumerate(pixels):
            yy = y + r
            if not 0 <= yy < H:
                continue
            row = yy * W
            for c, ch in enumerate(line):
                if ch in TRANSPARENT:
                    continue
                xx = x + c
                if 0 <= xx < W:
                    col = palette[ch]
                    px[row + xx] = tint(col) if tint else col

    def draw(self, s: Surface, x: int = 0, y: int = 0, bg: str | None = None) -> None:
        """Draw onto ``s`` with the canvas's top-left at cell ``(x, y)``."""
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


__all__ = ["draw_pixels", "pixel_size", "PixelCanvas", "TRANSPARENT"]
