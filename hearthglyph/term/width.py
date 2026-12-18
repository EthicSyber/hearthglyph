"""Display-width and grapheme handling, written from scratch on top of ``unicodedata``.

Terminals lay text out in *cells*. Most characters take one cell, East Asian
wide characters and emoji take two, and combining marks / variation selectors /
zero-width joiners take none. Getting this wrong makes text drift out of
alignment (``♥️`` is two code points that render as one wide glyph).

Everything in hearthglyph that measures, pads, clips or wraps text goes through
this module, so alignment is consistent everywhere.
"""
from __future__ import annotations

import unicodedata
from functools import lru_cache
from typing import Iterator

VS15 = "︎"  # text presentation selector
VS16 = "️"  # emoji presentation selector
ZWJ = "‍"

#: Treat ``<char>️`` (emoji presentation) as two cells wide. Modern terminals
#: (iTerm2, kitty, WezTerm, Ghostty, Terminal.app on recent macOS) do this.
EMOJI_VS16_WIDE = True

_ZERO_WIDTH_RANGES = (
    (0x200B, 0x200F),   # zero width space / joiners / marks
    (0x2028, 0x202E),
    (0x2060, 0x2064),
    (0xFE00, 0xFE0F),   # variation selectors
    (0x1F3FB, 0x1F3FF),  # emoji skin tone modifiers
    (0xE0020, 0xE007F),  # tag characters (flag sequences)
    (0xE0100, 0xE01EF),  # variation selectors supplement
)


@lru_cache(maxsize=8192)
def char_width(ch: str) -> int:
    """Cell width of a single code point: 0, 1 or 2."""
    cp = ord(ch)
    if cp < 0x20 or 0x7F <= cp < 0xA0:
        return 0
    if cp < 0x300:
        return 1
    for lo, hi in _ZERO_WIDTH_RANGES:
        if lo <= cp <= hi:
            return 0
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    if 0x1160 <= cp <= 0x11FF:  # Hangul medial vowels / final consonants
        return 0
    if 0x1CC00 <= cp <= 0x1CEBF or 0x1FB00 <= cp <= 0x1FBFF:   # legacy computing (sextants, octants):
        return 1                                               # one cell, whatever Unicode Python knows
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return 2
    return 1


def _is_extender(ch: str) -> bool:
    cp = ord(ch)
    if ch in (VS15, VS16, ZWJ):
        return True
    if 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F or 0xE0100 <= cp <= 0xE01EF:
        return True
    if cp < 0x300:
        return False
    return unicodedata.category(ch) in ("Mn", "Me", "Mc")


def _is_regional(ch: str) -> bool:
    return 0x1F1E6 <= ord(ch) <= 0x1F1FF


def graphemes(text: str) -> Iterator[str]:
    """Split text into user-perceived characters (simplified UAX #29).

    Handles combining marks, variation selectors, skin tones, ZWJ emoji
    sequences and regional-indicator flag pairs - the cases that matter in a
    terminal.
    """
    if text.isascii():
        yield from text
        return
    cluster = ""
    joined = False
    for ch in text:
        if cluster and (joined or _is_extender(ch)
                        or (_is_regional(ch) and len(cluster) == 1 and _is_regional(cluster))):
            cluster += ch
        else:
            if cluster:
                yield cluster
            cluster = ch
        joined = ch == ZWJ
    if cluster:
        yield cluster


@lru_cache(maxsize=8192)
def cluster_width(cluster: str) -> int:
    """Cell width of one grapheme cluster."""
    if len(cluster) == 1:
        return char_width(cluster)
    base = cluster[0]
    if _is_regional(base):
        return 2
    w = char_width(base)
    if w == 1 and EMOJI_VS16_WIDE and VS16 in cluster:
        return 2
    return w


def display_width(text: str) -> int:
    """Cell width of plain text (no escape sequences)."""
    if text.isascii() and text.isprintable():
        return len(text)
    return sum(cluster_width(c) for c in graphemes(text))


def truncate(text: str, width: int, ellipsis: str = "…") -> str:
    """Clip text to ``width`` cells, adding an ellipsis when something was cut."""
    if display_width(text) <= width:
        return text
    if width <= 0:
        return ""
    ew = display_width(ellipsis)
    out, used = [], 0
    for cl in graphemes(text):
        w = cluster_width(cl)
        if used + w > width - ew:
            break
        out.append(cl)
        used += w
    return "".join(out) + ellipsis


def ljust(text: str, width: int, fill: str = " ") -> str:
    return text + fill * max(0, width - display_width(text))


def rjust(text: str, width: int, fill: str = " ") -> str:
    return fill * max(0, width - display_width(text)) + text


def center(text: str, width: int, fill: str = " ") -> str:
    gap = max(0, width - display_width(text))
    left = gap // 2
    return fill * left + text + fill * (gap - left)


def wrap(text: str, width: int) -> list[str]:
    """Word-wrap plain text to ``width`` cells. Keeps blank lines; splits words
    longer than a line at grapheme boundaries."""
    width = max(1, width)
    lines: list[str] = []
    for para in text.split("\n"):
        if not para.strip():
            lines.append("")
            continue
        indent = para[: len(para) - len(para.lstrip(" "))]
        line, line_w = indent, display_width(indent)
        for word in para.split():
            ww = display_width(word)
            if line.strip() and line_w + 1 + ww <= width:
                line += " " + word
                line_w += 1 + ww
                continue
            if line.strip():
                lines.append(line)
                line, line_w = indent if display_width(indent) < width // 2 else "", 0
                line_w = display_width(line)
            while line_w + ww > width:  # hard-split a long word
                take, tw = "", 0
                for cl in graphemes(word):
                    cw = cluster_width(cl)
                    if line_w + tw + cw > width:
                        break
                    take += cl
                    tw += cw
                if not take:
                    break
                lines.append(line + take)
                word = word[len(take):]
                ww = display_width(word)
                line, line_w = "", 0
            line += word
            line_w += ww
        lines.append(line)
    return lines
