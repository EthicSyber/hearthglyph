"""TextArea: a multi-line text editor widget."""
from __future__ import annotations

from typing import Any, Callable

from ...errors import HearthIndexError, HearthValueError
from ..buffer import Surface
from ..color import Style
from ..keys import Key, Mouse, Paste
from ..layout import Rect
from ..width import display_width, graphemes
from .basic import T, Widget, scrollbar


class TextArea(Widget):
    """Multi-line editor: arrows, home/end, pgup/pgdn, word motions (ctrl+←/→),
    enter splits, backspace joins, tab inserts spaces, paste keeps newlines,
    ctrl+k deletes to end of line, undo with ctrl+z. Optional line numbers."""
    can_focus = True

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

    def _snapshot(self) -> None:
        self._undo.append((list(self.lines), self.row, self.col))
        del self._undo[:-200]

    def insert(self, text: str) -> None:
        """Insert text at the cursor (newlines split lines; undoable)."""
        if self.read_only:
            return
        self._snapshot()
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
            if not self.contains(ev.x, ev.y):
                return False
            if ev.action == "scroll_up":
                self.top = max(0, self.top - 3)
            elif ev.action == "scroll_down":
                self.top = min(max(0, len(self.lines) - 1), self.top + 3)
            elif ev.action == "press":
                lx, ly = self._surface.to_local(ev.x, ev.y)  # type: ignore[union-attr]
                gutter = self._gutter()
                r = min(len(self.lines) - 1, self.top + ly)
                self.row = max(0, r)
                self.col = max(0, min(len(self.lines[self.row]), lx - gutter + self.left))
            return True
        if not (self.focused and isinstance(ev, Key)):
            return False
        line = self.lines[self.row]
        h = self._view[1]
        if ev == "left":
            if self.col > 0:
                self.col -= 1
            elif self.row > 0:
                self.row -= 1
                self.col = len(self.lines[self.row])
        elif ev == "right":
            if self.col < len(line):
                self.col += 1
            elif self.row < len(self.lines) - 1:
                self.row += 1
                self.col = 0
        elif ev == "up":
            self.row = max(0, self.row - 1)
        elif ev == "down":
            self.row = min(len(self.lines) - 1, self.row + 1)
        elif ev == "pageup":
            self.row = max(0, self.row - (h - 1))
        elif ev == "pagedown":
            self.row = min(len(self.lines) - 1, self.row + (h - 1))
        elif ev in ("home", "ctrl+a"):
            indent = len(line) - len(line.lstrip(" "))
            self.col = indent if self.col != indent else 0
        elif ev in ("end", "ctrl+e"):
            self.col = len(line)
        elif ev in ("ctrl+left", "alt+b"):
            self._word_left()
        elif ev in ("ctrl+right", "alt+f"):
            self._word_right()
        elif ev in ("ctrl+home",):
            self.row = self.col = 0
        elif ev in ("ctrl+end",):
            self.row = len(self.lines) - 1
            self.col = len(self.lines[-1])
        elif self.read_only:
            return False
        elif ev == "enter":
            indent = line[: len(line) - len(line.lstrip(" "))]
            self.insert("\n" + indent)
        elif ev == "tab":
            self.insert(" " * (self.tab_size - self.col % self.tab_size))
        elif ev == "backspace":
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
        elif ev in ("delete", "ctrl+d"):
            self._snapshot()
            if self.col < len(line):
                self.lines[self.row] = line[: self.col] + line[self.col + 1:]
            elif self.row < len(self.lines) - 1:
                self.lines[self.row] = line + self.lines[self.row + 1]
                del self.lines[self.row + 1]
            self._changed()
        elif ev == "ctrl+k":
            self._snapshot()
            self.lines[self.row] = line[: self.col]
            self._changed()
        elif ev == "ctrl+z":
            if self._undo:
                self.lines, self.row, self.col = self._undo.pop()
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
            for ch in graphemes(self.lines[n]):
                cw = display_width(ch)
                if 0 <= x < w:
                    s.text(gutter + x, r, ch, th.text + (Style.parse("on #221c18") if n == self.row and self.focused else Style()))
                x += cw
                if x >= w:
                    break
        scrollbar(s, s.width - 1, 0, h, self.top, h, len(self.lines))
        if self.focused:
            s.set_cursor(gutter + cur_x - self.left, self.row - self.top)
