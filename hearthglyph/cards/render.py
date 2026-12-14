"""Drawing cards onto a Surface, in three sizes.

Card edges are drawn with 1/8-block hairlines (``▁ ▔ ▏ ▕``) that sit exactly on
cell boundaries, so the face colour stops precisely at the outline - nothing
spills past the edge the way a box-drawing border does (those lines run through
the *middle* of a cell while the cell's background fills all of it). The top
and bottom hairline rows take their background from whatever is underneath, so
overlapping cards read as real stacked cards.

Sizes (cells)::

    small 7×5      medium 9×7        large 11×9
    ▁▁▁▁▁▁▁        ▁▁▁▁▁▁▁▁▁         ▁▁▁▁▁▁▁▁▁▁▁
    ▏A    ▕        ▏A♠     ▕         ▏10♠      ▕
    ▏  ♠  ▕        ▏       ▕         ▏  ♠   ♠  ▕
    ▏    A▕        ▏   ♠   ▕         ▏  ♠ ♠ ♠  ▕   (real pip layouts)
    ▔▔▔▔▔▔▔        ▏       ▕         ▏  ...    ▕
                   ▏     A♠▕
                   ▔▔▔▔▔▔▔▔▔
"""
from __future__ import annotations

from dataclasses import dataclass

from ..term import Rect, Style, Surface
from .card import Card, Rank


@dataclass(frozen=True)
class CardSize:
    name: str
    w: int
    h: int
    fan_step: int   # natural overlap step in a hand

    @property
    def inner_w(self) -> int:
        return self.w - 2

    @property
    def inner_h(self) -> int:
        return self.h - 2


SMALL = CardSize("small", 7, 5, 4)
MEDIUM = CardSize("medium", 9, 7, 5)
LARGE = CardSize("large", 11, 9, 6)
SIZES = (SMALL, MEDIUM, LARGE)

# rows of an overlapped card that stay visible in a cascade
CASCADE_UP, CASCADE_DOWN = 2, 1

FACE_BG = "#f4ecd8"
BACK_BG = "#5a1e0e"
EDGE = "#8c7f6c"
EDGE_SEL = "#ff6a00"
BACK_EDGE = "#c9733f"
RED, BLACK = "#c0392b", "#1b1b1b"

_FACE = Style.parse(f"{BLACK} on {FACE_BG}")
_BACK_FILL = Style.parse(f"#9c4a26 on {BACK_BG}")
_BACK_MARK = Style.parse(f"bold #ffb36b on {BACK_BG}")
SLOT = Style.parse("#5a4a3e")
SLOT_SEL = Style.parse("bold #ff8c42")
DIM = Style.parse("dim")

FACE_GLYPH = {Rank.KING: "♚", Rank.QUEEN: "♛", Rank.JACK: "♞"}

# pip positions for the large card: (column, row) in a 3-column x 5-row grid
_L, _M, _R = 0, 1, 2
PIPS = {
    1: [(_M, 2)],
    2: [(_M, 0), (_M, 4)],
    3: [(_M, 0), (_M, 2), (_M, 4)],
    4: [(_L, 0), (_R, 0), (_L, 4), (_R, 4)],
    5: [(_L, 0), (_R, 0), (_M, 2), (_L, 4), (_R, 4)],
    6: [(_L, 0), (_R, 0), (_L, 2), (_R, 2), (_L, 4), (_R, 4)],
    7: [(_L, 0), (_R, 0), (_M, 1), (_L, 2), (_R, 2), (_L, 4), (_R, 4)],
    8: [(_L, 0), (_R, 0), (_M, 1), (_L, 2), (_R, 2), (_M, 3), (_L, 4), (_R, 4)],
    9: [(_L, 0), (_R, 0), (_L, 1), (_R, 1), (_M, 2), (_L, 3), (_R, 3), (_L, 4), (_R, 4)],
    10: [(_L, 0), (_R, 0), (_M, 0), (_L, 1), (_R, 1), (_L, 3), (_R, 3), (_M, 4), (_L, 4), (_R, 4)],
}


def _ink(card: Card) -> Style:
    return Style.parse(f"bold {RED if card.is_red else BLACK} on {FACE_BG}")


def _under_bg(s: Surface, x: int, y: int):
    """Background colour already in the buffer at a local cell (or None)."""
    ax, ay = s.to_abs(x, y)
    if not s.clip.contains(ax, ay):
        return None
    return s.buffer.get(ax, ay)[1].bg


def _hairline(s: Surface, x: int, y: int, n: int, ch: str, color: str) -> None:
    fg = Style.parse(color).fg
    for i in range(n):
        s.text(x + i, y, ch, Style(fg=fg, bg=_under_bg(s, x + i, y)))


def _interior(card: Card, size: CardSize) -> list[list[tuple[int, str, Style]]]:
    """Content rows of the face: lists of (x, text, style) relative to the interior."""
    iw, ih = size.inner_w, size.inner_h
    rows: list[list[tuple[int, str, Style]]] = [[] for _ in range(ih)]
    ink = _ink(card)
    if card.is_joker:
        rows[0].append((0, "JK", ink))
        rows[ih // 2].append(((iw - 1) // 2, "★", ink))
        rows[-1].append((iw - 2, "JK", ink))
        return rows
    r, sym = card.rank.label, card.suit.symbol  # type: ignore[union-attr]
    if size is SMALL:
        rows[0].append((0, r, ink))
        rows[1].append(((iw - 1) // 2, sym, ink))
        rows[2].append((iw - len(r), r, ink))
        return rows
    corner = r + sym
    rows[0].append((0, corner, ink))
    rows[-1].append((iw - len(corner), sym + r, ink))
    if size is MEDIUM:
        mid = ih // 2
        if card.rank.is_face:  # type: ignore[union-attr]
            rows[mid - 1].append(((iw - 1) // 2, FACE_GLYPH[card.rank], ink))
            rows[mid].append(((iw - 1) // 2, sym, ink))
        else:
            rows[mid].append(((iw - 1) // 2, sym, ink))
        return rows
    # large
    if card.rank.is_face:  # type: ignore[union-attr]
        fx = (iw - 5) // 2
        frame = Style.parse(f"{RED if card.is_red else '#6a5a48'} on {FACE_BG}")
        rows[1].append((fx, "┌───┐", frame))
        rows[2].append((fx, "│", frame)); rows[2].append((fx + 2, FACE_GLYPH[card.rank], ink)); rows[2].append((fx + 4, "│", frame))
        rows[3].append((fx, "│", frame)); rows[3].append((fx + 2, r, ink)); rows[3].append((fx + 4, "│", frame))
        rows[4].append((fx, "│", frame)); rows[4].append((fx + 2, sym, ink)); rows[4].append((fx + 4, "│", frame))
        rows[5].append((fx, "└───┘", frame))
        return rows
    cols = ((iw - 1) // 2 - 2, (iw - 1) // 2, (iw - 1) // 2 + 2)
    for c, row in PIPS[int(card.rank)]:  # type: ignore[arg-type]
        rows[1 + row].append((cols[c], sym, ink))
    if card.rank == Rank.ACE:
        rows[3] = [(cols[_M], sym, ink)]
        rows[2] = [(cols[_M] - 1, "╱ ╲", Style.parse(f"{EDGE} on {FACE_BG}"))]
        rows[4] = [(cols[_M] - 1, "╲ ╱", Style.parse(f"{EDGE} on {FACE_BG}"))]
    return rows


def draw_card(s: Surface, x: int, y: int, card: Card | None, face_up: bool = True, *,
              size: CardSize = SMALL, selected: bool = False, rows: int | None = None,
              width: int | None = None, dim: bool = False) -> Rect:
    """Draw a card, or just its first ``rows`` rows / ``width`` columns (overlaps)."""
    w, h = size.w, size.h
    rows = h if rows is None else min(rows, h)
    width = w if width is None else min(width, w)
    sub = s.sub(x, y, width, rows)
    edge = EDGE_SEL if selected else (BACK_EDGE if not face_up else EDGE)
    edge_fg = Style.parse(edge).fg
    body = _FACE if face_up else _BACK_FILL
    if dim:
        body = body + DIM
    # body
    for yy in range(1, min(rows, h - 1)):
        sub.fill(" ", body, Rect(0, yy, w, 1))
        sub.text(0, yy, "▏", Style(fg=edge_fg, bg=body.bg))
        sub.text(w - 1, yy, "▕", Style(fg=edge_fg, bg=body.bg))
    if face_up and card is not None:
        for i, segs in enumerate(_interior(card, size)):
            if 1 + i >= rows:
                break
            for cx, text, st in segs:
                sub.text(1 + cx, 1 + i, text, st + DIM if dim else st)
    elif not face_up:
        pattern = "╱╲" if size is not SMALL else "▚"
        for yy in range(1, min(rows, h - 1)):
            line = (pattern * w)[yy % len(pattern):][: w - 2]
            sub.text(1, yy, line, _BACK_FILL)
        if size is not SMALL and rows > h // 2:
            sub.text((w - 1) // 2, h // 2, "✦", _BACK_MARK)
    # hairline top/bottom (background borrowed from what's underneath)
    _hairline(sub, 0, 0, w, "▁", edge)
    if rows >= h:
        _hairline(sub, 0, h - 1, w, "▔", edge)
    return Rect(x, y, width, rows)


def draw_slot(s: Surface, x: int, y: int, label: str = "", selected: bool = False,
              size: CardSize = SMALL) -> Rect:
    """An empty pile position (dotted outline, no fill)."""
    st = SLOT_SEL if selected else SLOT
    w, h = size.w, size.h
    s.text(x, y, "╭" + "┄" * (w - 2) + "╮", st)
    for i in range(1, h - 1):
        s.text(x, y + i, "┆", st)
        s.text(x + w - 1, y + i, "┆", st)
    s.text(x, y + h - 1, "╰" + "┄" * (w - 2) + "╯", st)
    if label:
        s.text(x + (w - 1) // 2, y + h // 2, label[:1], st)
    return Rect(x, y, w, h)


def badge(s: Surface, x: int, y: int, text: str, size: CardSize, face_up: bool) -> None:
    """A count badge in the bottom-right corner of a card's face."""
    st = Style.parse("bold #ffd27a on #3a1206") if not face_up else Style.parse(f"bold #5a4a3e on {FACE_BG}")
    s.text(x + size.w - 1 - len(text), y + size.h - 2, text, st)


def mini(card: Card, face_up: bool = True) -> str:
    """Markup for a one-line card label, e.g. ``[bold red]Q♥[/]``."""
    if not face_up:
        return "[#b5532a]▚▚[/]"
    return f"[bold {'#ff6b5a' if card.is_red else '#e8e0d4'}]{card.label}[/]"
