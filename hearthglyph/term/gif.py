"""Paint screen buffers to images and save animated GIFs. Needs Pillow (``pip install hearthglyph[gif]``);
fontTools is used too if it's installed, to find fallback fonts for symbols the main font lacks.

Backgrounds, block elements (``▀▄█▌``…) and box drawing are drawn as shapes, so pixel art and
borders come out crisp; everything else goes through a monospace font (Menlo on macOS, DejaVu
Sans Mono on Linux, Consolas on Windows).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Sequence

from ..errors import HearthNotImplementedError, HearthOSError
from .buffer import CONT, Buffer
from .color import BOLD
from .export import _BLOCKS, _BOX, _DASHED, _ROUND, _colors, _hex, _mix
from .theme import current as current_theme

FONT_SIZE = 15
CELL_W, CELL_H = 9, 18          # 15px monospace is 9 wide; 18 tall gives square half-block pixels
PAD, TOP = 12, 28

FONT_PATHS = [
    "/System/Library/Fonts/Menlo.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/Library/Fonts/DejaVuSansMono.ttf",
    "C:/Windows/Fonts/consola.ttf",
]
BOLD_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/Library/Fonts/DejaVuSansMono-Bold.ttf",
    "C:/Windows/Fonts/consolab.ttf",
]
FALLBACK_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/usr/share/fonts/opentype/unifont/unifont.otf",
    "C:/Windows/Fonts/seguisym.ttf",
]


def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as e:
        raise HearthNotImplementedError("making GIFs needs Pillow", cause=e,
                                        hint="pip install 'hearthglyph[gif]' (or pip install pillow)") from e
    return Image, ImageDraw, ImageFont


def _first(paths: Sequence[str]) -> str | None:
    return next((p for p in paths if Path(p).exists()), None)


def _cmap(path: str) -> set[int] | None:
    try:
        from fontTools.ttLib import TTCollection, TTFont
    except ImportError:
        return None
    try:
        font = TTCollection(path).fonts[0] if path.endswith(".ttc") else TTFont(path, lazy=True)
        return set(font.getBestCmap() or {})
    except Exception:
        return None


class Fonts:
    """The main monospace font plus fallbacks, choosing whichever has each glyph."""

    def __init__(self, size: int = FONT_SIZE):
        _, _, ImageFont = _pil()
        main = _first(FONT_PATHS)
        if main is None:
            raise HearthOSError("couldn't find a monospace font for the GIF",
                                hint="install DejaVu Sans Mono, or add its path to hearthglyph.term.gif.FONT_PATHS")
        self.chain = [(ImageFont.truetype(main, size), _cmap(main))]
        bold = _first(BOLD_PATHS)
        self.bold = ImageFont.truetype(bold, size) if bold else self.chain[0][0]
        for p in FALLBACK_PATHS:
            if Path(p).exists():
                try:
                    self.chain.append((ImageFont.truetype(p, size), _cmap(p)))
                except OSError:
                    pass
        self._pick = lru_cache(maxsize=None)(self._pick_uncached)

    def pick(self, ch: str, bold: bool):
        """The font to draw ``ch`` with."""
        return self._pick(ch, bold)

    def _pick_uncached(self, ch: str, bold: bool):
        cp = ord(ch[0])
        for i, (font, cmap) in enumerate(self.chain):
            if cmap is None or cp in cmap:
                return self.bold if bold and i == 0 else font
        return self.chain[0][0]


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


class Painter:
    """Paints Buffers of one size to RGB images, optionally in a window frame like the SVG screenshots."""

    def __init__(self, width: int, height: int, title: str | None = None, chrome: bool = True):
        Image, ImageDraw, _ = _pil()
        th = current_theme()
        self.fg0 = _hex(th.text.fg, "#e8e0d4")
        self.bg0 = _hex(th.base.bg, "#15110f")
        self.w, self.h = width, height
        self.top = TOP if chrome else 0
        self.size = (width * CELL_W + 2 * PAD, height * CELL_H + 2 * PAD + self.top)
        self.fonts = Fonts()
        frame = Image.new("RGB", self.size, _rgb(self.bg0))
        d = ImageDraw.Draw(frame)
        if chrome:
            d.rectangle([0, 0, self.size[0], TOP], fill=_rgb(_mix(self.bg0, "#ffffff", 0.06)))
            for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
                cx, cy = 18 + i * 20, TOP // 2
                d.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill=_rgb(col))
            if title:
                f = self.fonts.chain[0][0]
                tw = d.textlength(title, font=f)
                d.text(((self.size[0] - tw) / 2, TOP / 2), title, font=f,
                       fill=_rgb(_mix(self.fg0, self.bg0, 0.4)), anchor="lm")
        self.frame = frame
        self._draw = ImageDraw

    def paint(self, buf: Buffer):
        """``buf`` as a PIL image."""
        img = self.frame.copy()
        d = self._draw.Draw(img)
        ox, oy = PAD, PAD + self.top
        for y in range(min(buf.height, self.h)):
            for x in range(min(buf.width, self.w)):
                ch, st = buf.get(x, y)
                if ch == CONT:
                    continue
                fg, bg = _colors(st, self.fg0, self.bg0)
                x0, y0 = ox + x * CELL_W, oy + y * CELL_H
                wide = x + 1 < buf.width and buf.get(x + 1, y)[0] == CONT
                cw = CELL_W * (2 if wide else 1)
                if bg is not None and bg != self.bg0:
                    d.rectangle([x0, y0, x0 + cw - 1, y0 + CELL_H - 1], fill=_rgb(bg))
                if ch == " " or not ch:
                    continue
                if ch in _BLOCKS:
                    for a, b, c, e in _BLOCKS[ch]:
                        d.rectangle([x0 + round(a * CELL_W), y0 + round(b * CELL_H),
                                     x0 + round(c * CELL_W) - 1, y0 + round(e * CELL_H) - 1], fill=_rgb(fg))
                    continue
                if ch in _BOX or ch in _ROUND or ch in _DASHED:
                    self._box(d, ch, x0, y0, _rgb(fg))
                    continue
                font = self.fonts.pick(ch, bool(st.attrs & BOLD))
                d.text((x0 + cw / 2, y0 + CELL_H / 2), ch, font=font, fill=_rgb(fg), anchor="mm")
        return img

    @staticmethod
    def _box(d, ch: str, x: int, y: int, fg: tuple[int, int, int]) -> None:
        cx, cy = x + CELL_W // 2, y + CELL_H // 2
        ends = {"u": (cx, y), "r": (x + CELL_W - 1, cy), "d": (cx, y + CELL_H - 1), "l": (x, cy)}
        if ch in _ROUND:                       # a quarter circle joining the two arms
            r = 4
            a, b = _ROUND[ch]
            sx = 1 if "r" in (a, b) else -1
            sy = 1 if "d" in (a, b) else -1
            ox, oy = cx + sx * r, cy + sy * r
            d.line([(ox, cy), ends["r" if sx > 0 else "l"]], fill=fg)
            d.line([(cx, oy), ends["d" if sy > 0 else "u"]], fill=fg)
            start = {(1, 1): 180, (-1, 1): 270, (1, -1): 90, (-1, -1): 0}[(sx, sy)]
            d.arc([ox - r, oy - r, ox + r, oy + r], start, start + 90, fill=fg)
            return
        if ch in _DASHED:
            if _DASHED[ch] == "h":
                for i in range(0, CELL_W, 4):
                    d.line([(x + i, cy), (x + i + 1, cy)], fill=fg)
            else:
                for i in range(0, CELL_H, 5):
                    d.line([(cx, y + i), (cx, y + i + 2)], fill=fg)
            return
        for arm, weight in zip("urdl", _BOX[ch]):
            if not weight:
                continue
            ex, ey = ends[arm]
            if weight == 3:
                for k in (-1, 1):
                    if arm in "ud":
                        d.line([(cx + k, cy), (cx + k, ey)], fill=fg)
                    else:
                        d.line([(cx, cy + k), (ex, cy + k)], fill=fg)
            else:
                d.line([(cx, cy), (ex, ey)], fill=fg, width=2 if weight == 2 else 1)


def save_gif(frames: Sequence, path: "str | Path", durations: Sequence[float] | float = 1 / 15) -> Path:
    """Save PIL images as a looping GIF with one shared palette (so colours don't shimmer).

    :param durations: seconds per frame, one for all or one per frame
    """
    Image, _, _ = _pil()
    if not frames:
        raise HearthOSError("no frames to save")
    path = Path(path)
    step = max(1, len(frames) // 12)
    sample = Image.new("RGB", (frames[0].width, frames[0].height * len(frames[::step])))
    for i, f in enumerate(frames[::step]):
        sample.paste(f, (0, i * frames[0].height))
    palette = sample.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    out = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    if isinstance(durations, (int, float)):
        ms = [max(20, round(durations * 1000))] * len(out)
    else:
        ms = [max(20, round(d * 1000)) for d in durations]
    from .store import atomic_write
    import io
    data = io.BytesIO()
    out[0].save(data, format="GIF", save_all=True, append_images=out[1:], duration=ms, loop=0, optimize=False,
                disposal=1)
    return atomic_write(path, data.getvalue())


__all__ = ["Painter", "Fonts", "save_gif", "CELL_W", "CELL_H", "FONT_PATHS", "FALLBACK_PATHS"]
