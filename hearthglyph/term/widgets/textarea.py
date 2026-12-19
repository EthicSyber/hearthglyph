"""TextArea: a multi-line text editor widget."""
from __future__ import annotations

import time
from typing import Any, Callable

from ...errors import HearthIndexError, HearthValueError
from ..buffer import Surface
from ..color import Style
from ..keys import SHIFT, Key, Mouse, Paste
from ..layout import Rect
from ..width import display_width, graphemes
from .basic import T, Widget, scrollbar


Spot = tuple[int, int]
"""A place in the text: ``(row, col)``."""

MOVE_KEYS = frozenset({"left", "right", "up", "down", "pageup", "pagedown", "home", "end",
                       "ctrl+left", "ctrl+right", "ctrl+home", "ctrl+end"})


def word_span(line: str, col: int) -> tuple[int, int]:
    """The word (letters, digits and ``_``), run of spaces, or single other character at
    ``col`` in ``line``, as ``(start, end)``. A double-click selects this."""
    if not line:
        return 0, 0
    col = max(0, min(col, len(line) - 1))

    def kind(ch: str) -> int:
        return 0 if ch.isalnum() or ch == "_" else 1 if ch.isspace() else 2

    k = kind(line[col])
    if k == 2:
        return col, col + 1
    a = b = col
    while a > 0 and kind(line[a - 1]) == k:
        a -= 1
    while b < len(line) and kind(line[b]) == k:
        b += 1
    return a, b


class TextArea(Widget):
    """Multi-line editor: arrows, home/end, pgup/pgdn, word motions (ctrl+←/→),
    enter splits, backspace joins, tab inserts spaces, paste keeps newlines,
    ctrl+k deletes to end of line, undo with ctrl+z. Optional line numbers.

    Selecting: drag with the mouse, double-click a word, triple-click a line, shift+click to
    stretch, or hold shift with the moving keys. Typing, pasting, backspace and delete act on
    the selection; :meth:`cut` and :meth:`copy` give its text (put it on the clipboard with
    ``app.copy``). Ctrl+L selects everything; escape drops the selection."""
    can_focus = True
    DOUBLE_CLICK = 0.4
    """Seconds between clicks on the same cell that make a double (or triple) click."""
    _clock = staticmethod(time.monotonic)   # swapped in tests

    def __init__(self, text: str = "", line_numbers: bool = False, tab_size: int = 4,
                 on_change: Callable[[str], Any] | None = None, max_lines: int | None = None,
                 read_only: bool = False):
        super().__init__()
        if tab_size < 1:
            raise HearthValueError("tab_size must be at least 1")
        self.lines: list[str] = str(text).split("\n")
        self.row = self.col = 0
        self.top = self.left = 0
        self.line_numbers = line_numbers
        self.tab_size = tab_size
        self.on_change = on_change
        self.max_lines = max_lines
        self.read_only = read_only
        self._undo: list[tuple[list[str], int, int]] = []
        self._view = (1, 1)
        self.anchor: Spot | None = None
        """Where the selection started (the cursor is its other end), or None."""
        self._dragging = False
        self._press_in: Spot | None = None
        self._clicks = (-1.0, -1, -1, 0)

    # ---------------------------------------------------------------- text
    @property
    def text(self) -> str:
        """The whole text (lines joined with newlines)."""
        return "\n".join(self.lines)

    @text.setter
    def text(self, value: str) -> None:
        """The whole text (lines joined with newlines)."""
        self.lines = str(value).split("\n")
        self.row = min(self.row, len(self.lines) - 1)
        self.col = min(self.col, len(self.lines[self.row]))
        self.anchor = None

    @property
    def value(self) -> str:
        """Same as :attr:`text` (for forms)."""
        return self.text

    def goto(self, row: int, col: int = 0) -> None:
        """Move the cursor to ``row``, ``col``."""
        if not 0 <= row < len(self.lines):
            raise HearthIndexError(f"line {row} out of range (0-{len(self.lines) - 1})")
        self.row = row
        self.col = max(0, min(col, len(self.lines[row])))
        self.anchor = None

    # ----------------------------------------------------------- selection
    def _clamp(self, spot: Spot) -> Spot:
        r = max(0, min(int(spot[0]), len(self.lines) - 1))
        return r, max(0, min(int(spot[1]), len(self.lines[r])))

    @property
    def selection(self) -> tuple[Spot, Spot] | None:
        """The selected stretch as ``(start, end)`` in reading order, or None when nothing is
        selected."""
        if self.anchor is None:
            return None
        a, b = self._clamp(self.anchor), (self.row, self.col)
        if a == b:
            return None
        return (a, b) if a < b else (b, a)

    @property
    def selected_text(self) -> str:
        """The selected text ("" when nothing is selected)."""
        sel = self.selection
        if sel is None:
            return ""
        (r1, c1), (r2, c2) = sel
        if r1 == r2:
            return self.lines[r1][c1:c2]
        return "\n".join([self.lines[r1][c1:], *self.lines[r1 + 1:r2], self.lines[r2][:c2]])

    def select(self, start: Spot, end: Spot) -> None:
        """Select from ``start`` to ``end`` (each ``(row, col)``, kept inside the text); the
        cursor goes to ``end``."""
        self.anchor = self._clamp(start)
        self.row, self.col = self._clamp(end)

    def select_all(self) -> None:
        """Select the whole text."""
        self.select((0, 0), (len(self.lines) - 1, len(self.lines[-1])))

    def select_word(self, row: int | None = None, col: int | None = None) -> None:
        """Select the word at ``row``, ``col`` (the cursor's when left out)."""
        row = self.row if row is None else row
        col = self.col if col is None else col
        row, col = self._clamp((row, col))
        a, b = word_span(self.lines[row], col)
        self.select((row, a), (row, b))

    def select_line(self, row: int | None = None) -> None:
        """Select a whole line and the line break after it (the cursor's line when left out)."""
        row = self._clamp((self.row if row is None else row, 0))[0]
        if row < len(self.lines) - 1:
            self.select((row, 0), (row + 1, 0))
        else:
            self.select((row, 0), (row, len(self.lines[row])))

    def clear_selection(self) -> None:
        """Select nothing (the text stays)."""
        self.anchor = None

    def _remove_selection(self) -> str:
        sel, text = self.selection, self.selected_text
        self.anchor = None
        if sel is None:
            return ""
        (r1, c1), (r2, c2) = sel
        self.lines[r1:r2 + 1] = [self.lines[r1][:c1] + self.lines[r2][c2:]]
        self.row, self.col = r1, c1
        return text

    def delete_selection(self) -> str:
        """Delete the selected text (undoable) and give it back; "" when nothing is selected
        or the text is read-only."""
        if self.read_only or self.selection is None:
            return ""
        self._snapshot()
        text = self._remove_selection()
        self._changed()
        return text

    def cut(self) -> str:
        """Delete the selection and give its text (for ``app.copy``); "" when there is none."""
        return self.delete_selection()

    def copy(self) -> str:
        """The selection's text (for ``app.copy``); "" when there is none."""
        return self.selected_text

    def _snapshot(self) -> None:
        self._undo.append((list(self.lines), self.row, self.col))
        del self._undo[:-200]

    def insert(self, text: str) -> None:
        """Insert text at the cursor (newlines split lines; undoable)."""
        if self.read_only:
            return
        self._snapshot()
        self._remove_selection()
        self._put(text)

    def _put(self, text: str) -> None:
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " " * self.tab_size)
        line = self.lines[self.row]
        before, after = line[:self.col], line[self.col:]
        parts = text.split("\n")
        if self.max_lines is not None and len(self.lines) + len(parts) - 1 > self.max_lines:
            parts = parts[: max(1, self.max_lines - len(self.lines) + 1)]
        if len(parts) == 1:
            self.lines[self.row] = before + parts[0] + after
            self.col += len(parts[0])
        else:
            new = [before + parts[0]] + parts[1:-1] + [parts[-1] + after]
            self.lines[self.row:self.row + 1] = new
            self.row += len(parts) - 1
            self.col = len(parts[-1])
        self._changed()

    def _changed(self) -> None:
        if self.on_change:
            self.on_change(self.text)

    # -------------------------------------------------------- drag and drop
    def _offset(self, spot: Spot) -> int:
        r, c = self._clamp(spot)
        return sum(len(line) + 1 for line in self.lines[:r]) + c

    def _spot_of(self, offset: int) -> Spot:
        for r, line in enumerate(self.lines):
            if offset <= len(line):
                return r, max(0, offset)
            offset -= len(line) + 1
        return len(self.lines) - 1, len(self.lines[-1])

    def drag_from(self, x: int, y: int):
        """A press inside the selection can drag its text (see ``hearthglyph.term.dragdrop``)."""
        sel = self.selection
        if sel is None or self._surface is None or not self.contains(x, y):
            return None
        spot = self._spot_at(x, y)
        if not sel[0] <= spot < sel[1]:
            return None
        from ..dragdrop import DragData
        return DragData("text", self.selected_text, source=self, effect="copy")

    def drag_started(self, data) -> None:
        self._press_in = None
        self._dragging = False

    def drop_accepts(self, data) -> bool:
        return not self.read_only and isinstance(data.value, str) and data.kind in ("text", "item")

    def drop(self, data, x: int, y: int) -> bool:
        """Put dragged text where it was let go and select it. Text dragged within this editor
        moves (one undo step); from elsewhere it's copied."""
        if not self.drop_accepts(data) or self._surface is None:
            return False
        spot = self._spot_at(x, y, drag=True)
        text = str(data.value)
        self._snapshot()
        if data.source is self and self.selection is not None:
            (a, b) = self.selection
            if a <= spot <= b:                                   # onto itself: nothing to do
                self._undo.pop()
                return True
            at = self._offset(spot)
            cut = self._offset(b) - self._offset(a)
            self._remove_selection()
            if at > self._offset(a):
                at -= cut
            spot = self._spot_of(at)
        self.anchor = None
        self.row, self.col = spot
        start = spot
        self._put(text)
        self.anchor = start
        self._dragging = False
        return True

    def _col_at(self, row: int, x: int) -> int:
        """The character index under display column ``x`` of a line."""
        acc = i = 0
        for ch in graphemes(self.lines[row]):
            cw = display_width(ch)
            if acc + cw > x:
                return i
            acc += cw
            i += len(ch)
        return i

    def _spot_at(self, x: int, y: int, drag: bool = False) -> Spot:
        """The text position under a screen cell. While dragging, a cell above or below the
        view means one line past its edge, so the view scrolls a line at a time."""
        lx, ly = self._surface.to_local(x, y)  # type: ignore[union-attr]
        if drag:
            ly = -1 if ly < 0 else min(ly, self._view[1])
        want = self.top + ly
        if want < 0:
            return 0, 0
        if want >= len(self.lines):
            return len(self.lines) - 1, len(self.lines[-1])
        return want, self._col_at(want, max(0, lx - self._gutter() + self.left))

    def _count_click(self, ev: Mouse) -> int:
        now = self._clock()
        t, x, y, n = self._clicks
        n = n + 1 if now - t <= self.DOUBLE_CLICK and (x, y) == (ev.x, ev.y) else 1
        self._clicks = (now, ev.x, ev.y, n)
        return n

    def _mouse(self, ev: Mouse) -> bool:
        if self._press_in is not None and ev.action in ("drag", "release"):
            spot, self._press_in = self._press_in, None
            if ev.action == "release":                   # a click inside the selection
                self.anchor = None
                self.row, self.col = spot
                return True
            self.anchor, self._dragging = spot, True     # nobody dragged it off: select instead
        if self._dragging and ev.action in ("drag", "move", "release"):
            if ev.action == "release":
                self._dragging = False
                if self.selection is None:
                    self.anchor = None
            else:
                self.row, self.col = self._spot_at(ev.x, ev.y, drag=True)
            return True
        if self._surface is None or not self.contains(ev.x, ev.y):
            return False
        if ev.action == "scroll_up":
            self.top = max(0, self.top - 3)
        elif ev.action == "scroll_down":
            self.top = min(max(0, len(self.lines) - 1), self.top + 3)
        elif ev.action == "press":
            spot = self._spot_at(ev.x, ev.y)
            if ev.button != "left":
                sel = self.selection
                if sel is None or not sel[0] <= spot <= sel[1]:   # a right-click inside keeps it
                    self.anchor = None
                    self.row, self.col = spot
                return True
            n = self._count_click(ev)
            sel = self.selection
            if n == 1 and not ev.mods and sel is not None and sel[0] <= spot < sel[1]:
                self._press_in = spot                    # a drag may carry it off; a click lands here
                return True
            self._press_in = None
            if n == 1 and ev.mods & SHIFT:
                if self.anchor is None:
                    self.anchor = (self.row, self.col)
                self.row, self.col = spot
                self._dragging = True
            elif n == 2:
                self.select_word(*spot)
            elif n >= 3:
                self.select_line(spot[0])
            else:
                self.row, self.col = spot
                self.anchor = spot
                self._dragging = True
        return True

    def _move(self, k: str) -> bool:
        """Move the cursor for a moving key; False for other keys."""
        line = self.lines[self.row]
        h = self._view[1]
        if k == "left":
            if self.col > 0:
                self.col -= 1
            elif self.row > 0:
                self.row -= 1
                self.col = len(self.lines[self.row])
        elif k == "right":
            if self.col < len(line):
                self.col += 1
            elif self.row < len(self.lines) - 1:
                self.row += 1
                self.col = 0
        elif k == "up":
            self.row = max(0, self.row - 1)
        elif k == "down":
            self.row = min(len(self.lines) - 1, self.row + 1)
        elif k == "pageup":
            self.row = max(0, self.row - (h - 1))
        elif k == "pagedown":
            self.row = min(len(self.lines) - 1, self.row + (h - 1))
        elif k in ("home", "ctrl+a"):
            indent = len(line) - len(line.lstrip(" "))
            self.col = indent if self.col != indent else 0
        elif k in ("end", "ctrl+e"):
            self.col = len(line)
        elif k in ("ctrl+left", "alt+b"):
            self._word_left()
        elif k in ("ctrl+right", "alt+f"):
            self._word_right()
        elif k == "ctrl+home":
            self.row = self.col = 0
        elif k == "ctrl+end":
            self.row = len(self.lines) - 1
            self.col = len(self.lines[-1])
        else:
            return False
        self.col = min(self.col, len(self.lines[self.row]))
        return True

    def _word_left(self) -> None:
        line, c = self.lines[self.row], self.col
        if c == 0 and self.row > 0:
            self.row -= 1
            self.col = len(self.lines[self.row])
            return
        while c > 0 and not line[c - 1].isalnum():
            c -= 1
        while c > 0 and line[c - 1].isalnum():
            c -= 1
        self.col = c

    def _word_right(self) -> None:
        line, c = self.lines[self.row], self.col
        if c >= len(line) and self.row < len(self.lines) - 1:
            self.row += 1
            self.col = 0
            return
        while c < len(line) and not line[c].isalnum():
            c += 1
        while c < len(line) and line[c].isalnum():
            c += 1
        self.col = c

    # --------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Paste):
            if self.focused:
                self.insert(ev.text)
                return True
            return False
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if not (self.focused and isinstance(ev, Key)):
            return False
        k = str(ev)
        if "shift+" in k and k.replace("shift+", "") in MOVE_KEYS:      # stretch the selection
            if self.anchor is None:
                self.anchor = (self.row, self.col)
            self._move(k.replace("shift+", ""))
            return True
        sel = self.selection
        if k in ("left", "right") and sel is not None:                 # land at its edge
            self.row, self.col = sel[0] if k == "left" else sel[1]
            self.anchor = None
            return True
        if self._move(k):
            self.anchor = None
            return True
        if k == "ctrl+l":
            self.select_all()
            return True
        if k == "escape":
            if sel is None:
                return False
            self.anchor = None
            return True
        line = self.lines[self.row]
        if self.read_only:
            return False
        if k == "enter":
            indent = line[: len(line) - len(line.lstrip(" "))]
            self.insert("\n" + indent)
        elif k == "tab":
            self.insert(" " * (self.tab_size - (sel[0][1] if sel else self.col) % self.tab_size))
        elif k in ("backspace", "delete", "ctrl+d") and sel is not None:
            self.delete_selection()
        elif k == "backspace":
            self._snapshot()
            if self.col > 0:
                self.lines[self.row] = line[: self.col - 1] + line[self.col:]
                self.col -= 1
            elif self.row > 0:
                prev = self.lines[self.row - 1]
                self.lines[self.row - 1] = prev + line
                del self.lines[self.row]
                self.row -= 1
                self.col = len(prev)
            self._changed()
        elif k in ("delete", "ctrl+d"):
            self._snapshot()
            if self.col < len(line):
                self.lines[self.row] = line[: self.col] + line[self.col + 1:]
            elif self.row < len(self.lines) - 1:
                self.lines[self.row] = line + self.lines[self.row + 1]
                del self.lines[self.row + 1]
            self._changed()
        elif k == "ctrl+k":
            self.anchor = None
            self._snapshot()
            self.lines[self.row] = line[: self.col]
            self._changed()
        elif k == "ctrl+z":
            if self._undo:
                self.lines, self.row, self.col = self._undo.pop()
                self.anchor = None
                self._changed()
        elif ev.text and ev.text not in "\n\t":
            self.insert(ev.text)
        else:
            return False
        self.col = min(self.col, len(self.lines[self.row]))
        return True

    # ---------------------------------------------------------------- draw
    def _gutter(self) -> int:
        return len(str(len(self.lines))) + 2 if self.line_numbers else 0

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        gutter = self._gutter()
        w, h = max(1, s.width - gutter - 1), s.height
        self._view = (w, h)
        if self.row < self.top:
            self.top = self.row
        elif self.row >= self.top + h:
            self.top = self.row - h + 1
        cur_x = display_width(self.lines[self.row][: self.col])
        if cur_x < self.left:
            self.left = cur_x
        elif cur_x >= self.left + w:
            self.left = cur_x - w + 1
        sel = self.selection
        picked = th.selection
        hover = None
        if self.drop_hover is not None and self._surface is not None:
            hover = self._spot_at(self.drop_hover[1], self.drop_hover[2], drag=True)
        for r in range(h):
            n = self.top + r
            if n >= len(self.lines):
                break
            if gutter:
                st = th.accent if n == self.row else th.muted
                s.text(0, r, f"{n + 1:>{gutter - 2}} ", st)
                s.text(gutter - 1, r, "│", th.border)
            if n == self.row and self.focused:
                s.fill(" ", Style.parse("on #221c18"), Rect(gutter, r, w, 1))
            x = -self.left
            plain = th.text + (Style.parse("on #221c18") if n == self.row and self.focused else Style())
            i = 0
            for ch in graphemes(self.lines[n]):
                cw = display_width(ch)
                if 0 <= x < w:
                    inside = sel is not None and sel[0] <= (n, i) < sel[1]
                    s.text(gutter + x, r, ch, th.highlight if hover == (n, i) else picked if inside else plain)
                x += cw
                i += len(ch)
                if x >= w:
                    break
            if sel is not None and sel[0] <= (n, len(self.lines[n])) < sel[1] and 0 <= x < w:
                s.text(gutter + x, r, " ", picked)              # the line break is selected too
            if hover == (n, len(self.lines[n])) and 0 <= x < w:
                s.text(gutter + x, r, " ", th.highlight)        # where a drop would land
        scrollbar(s, s.width - 1, 0, h, self.top, h, len(self.lines))
        if self.focused:
            s.set_cursor(gutter + cur_x - self.left, self.row - self.top)
