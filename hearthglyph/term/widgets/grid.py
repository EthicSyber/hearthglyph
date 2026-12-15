"""An editable grid: the core of tile-map, level and pixel editors.

The grid holds any values (tile keys, colours, numbers). You say how a value looks with
``render(value, x, y) -> (char, style)``, give it a ``brush``, and it handles the rest: a cursor,
scrolling for grids bigger than the view, drawing with the keyboard or mouse, rectangles, flood
fill, picking a value up, and undo/redo through a :class:`~hearthglyph.term.History`.

    tiles = GridEditor(48, 17, "grass", render=lambda v, x, y: (TILES[v].glyph, TILES[v].style))
    tiles.brush = "wall"
    tiles.draw(panel(s, None, "Map"))

Keys (when focused): arrows move (hold shift to move 5), space paints, ``x`` erases (paints the
fill value), ``r`` starts a rectangle and space or enter finishes it, ``f`` flood-fills, ``i``
picks up the value under the cursor, ``ctrl+z``/``ctrl+y`` undo/redo. With the mouse, click or
drag to paint, right-click to pick up, and use the wheel to scroll (shift+wheel goes sideways).
"""
from __future__ import annotations

from collections import deque
from typing import Any, Callable, Iterable

from ...errors import HearthIndexError, HearthValueError
from ..buffer import Surface
from ..color import Style
from ..history import History
from ..keys import SHIFT, Key, Mouse
from .basic import T, Widget

Render = Callable[[Any, int, int], "tuple[str, Style | str | None]"]


def _default_render(value: Any, x: int, y: int) -> tuple[str, Style | None]:
    text = str(value)
    return (text[:1] or " "), None


class GridEditor(Widget):
    """A grid of values you can draw on.

    :param width: columns
    :param height: rows
    :param fill: the starting value of every cell, and what ``x`` erases to
    :param render: ``(value, x, y) -> (char, style)`` for drawing a cell
    :param history: undo/redo stack (one is made if not given)
    :param on_change: called with ``[(x, y), ...]`` after cells change (including undo/redo)
    :param on_cursor: called with ``(x, y)`` when the cursor moves
    :param cell_width: columns per cell on screen (2 makes square-ish cells)
    """
    can_focus = True

    def __init__(self, width: int, height: int, fill: Any = None, render: Render | None = None,
                 history: History | None = None, on_change: Callable[[list], Any] | None = None,
                 on_cursor: Callable[[int, int], Any] | None = None, cell_width: int = 1):
        super().__init__()
        if not isinstance(width, int) or not isinstance(height, int) or width < 1 or height < 1:
            raise HearthValueError(f"a grid needs a positive size, not {width!r}×{height!r}")
        if cell_width not in (1, 2):
            raise HearthValueError("cell_width is 1 or 2", value=cell_width)
        self.width, self.height = width, height
        self.fill = fill
        self.cells: list[list[Any]] = [[fill] * width for _ in range(height)]
        self.render = render or _default_render
        self.history = history if history is not None else History(limit=500)
        self.on_change, self.on_cursor = on_change, on_cursor
        self.cell_width = cell_width
        self.brush: Any = fill
        self.x = self.y = 0
        self.ox = self.oy = 0            # scroll offset (top-left cell in view)
        self.anchor: tuple[int, int] | None = None   # first corner of a rectangle in progress
        self.overlay: Callable[[int, int], "tuple[str, Style | str | None] | None"] | None = None
        self._view = (1, 1)
        self._dragging = False
        self._stroke: list = []
        self._stroke_old: dict = {}

    # ------------------------------------------------------------- data
    def get(self, x: int, y: int) -> Any:
        """The value at ``(x, y)``."""
        if not self.in_bounds(x, y):
            raise HearthIndexError(f"({x}, {y}) is outside the {self.width}×{self.height} grid")
        return self.cells[y][x]

    def in_bounds(self, x: int, y: int) -> bool:
        """True if ``(x, y)`` is on the grid."""
        return 0 <= x < self.width and 0 <= y < self.height

    def load(self, rows: Iterable[Iterable[Any]], keep_history: bool = False) -> None:
        """Replace every cell (rows of values); the grid takes the size of ``rows``."""
        cells = [list(r) for r in rows]
        if not cells or not cells[0] or any(len(r) != len(cells[0]) for r in cells):
            raise HearthValueError("rows must be non-empty and all the same length")
        self.cells = cells
        self.height, self.width = len(cells), len(cells[0])
        self.x, self.y = min(self.x, self.width - 1), min(self.y, self.height - 1)
        self.anchor = None
        if not keep_history:
            self.history.clear()
        self._changed([(x, y) for y in range(self.height) for x in range(self.width)])

    def resize(self, width: int, height: int) -> None:
        """Change the size, keeping what fits (an undoable change)."""
        if width < 1 or height < 1:
            raise HearthValueError(f"a grid needs a positive size, not {width}×{height}")
        old = [r[:] for r in self.cells]
        new = [[old[y][x] if y < len(old) and x < len(old[0]) else self.fill for x in range(width)]
               for y in range(height)]
        self.history.do(f"resize to {width}×{height}", lambda: self.load(new, True), lambda: self.load(old, True))

    def set(self, x: int, y: int, value: Any) -> bool:
        """Set one cell (undoable); False if it already had that value or is off the grid."""
        if not self.in_bounds(x, y):
            return False
        old = self.cells[y][x]
        if old == value:
            return False

        def put(v):
            self.cells[y][x] = v
            self._changed([(x, y)])
        self.history.do("paint", lambda: put(value), lambda: put(old))
        return True

    def paint_many(self, cells: Iterable[tuple[int, int]], value: Any, label: str = "paint") -> int:
        """Set many cells as one undoable change; returns how many changed."""
        changes = [(x, y, self.cells[y][x]) for x, y in dict.fromkeys(cells)
                   if self.in_bounds(x, y) and self.cells[y][x] != value]
        if not changes:
            return 0

        def apply(use_new: bool):
            for x, y, old in changes:
                self.cells[y][x] = value if use_new else old
            self._changed([(x, y) for x, y, _ in changes])
        self.history.do(label, lambda: apply(True), lambda: apply(False))
        return len(changes)

    def flood(self, x: int, y: int, value: Any) -> int:
        """Fill the connected area of equal cells around ``(x, y)`` with ``value``."""
        if not self.in_bounds(x, y):
            return 0
        target = self.cells[y][x]
        if target == value:
            return 0
        seen = {(x, y)}
        q = deque([(x, y)])
        while q:
            cx, cy = q.popleft()
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if (nx, ny) not in seen and self.in_bounds(nx, ny) and self.cells[ny][nx] == target:
                    seen.add((nx, ny))
                    q.append((nx, ny))
        return self.paint_many(seen, value, "fill")

    def rect(self, x0: int, y0: int, x1: int, y1: int, value: Any, filled: bool = True) -> int:
        """Paint a rectangle (corners inclusive), filled or just its outline."""
        xa, xb = sorted((x0, x1))
        ya, yb = sorted((y0, y1))
        cells = [(x, y) for y in range(ya, yb + 1) for x in range(xa, xb + 1)
                 if filled or x in (xa, xb) or y in (ya, yb)]
        return self.paint_many(cells, value, "rectangle")

    def rows(self) -> list[list[Any]]:
        """A copy of every cell."""
        return [r[:] for r in self.cells]

    def _changed(self, cells: list) -> None:
        if self.on_change:
            self.on_change(cells)

    # ------------------------------------------------------------ cursor
    def move_to(self, x: int, y: int) -> None:
        """Put the cursor at ``(x, y)`` (clamped), scrolling it into view."""
        x = max(0, min(self.width - 1, x))
        y = max(0, min(self.height - 1, y))
        moved = (x, y) != (self.x, self.y)
        self.x, self.y = x, y
        vw, vh = self._view
        if self.x < self.ox:
            self.ox = self.x
        elif self.x >= self.ox + vw:
            self.ox = self.x - vw + 1
        if self.y < self.oy:
            self.oy = self.y
        elif self.y >= self.oy + vh:
            self.oy = self.y - vh + 1
        if moved and self.on_cursor:
            self.on_cursor(self.x, self.y)

    def _cell_at(self, ev: Mouse) -> tuple[int, int] | None:
        pos = self._local_mouse(ev)
        if pos is None:
            return None
        cx, cy = self.ox + pos[0] // self.cell_width, self.oy + pos[1]
        return (cx, cy) if self.in_bounds(cx, cy) else None

    # ------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if not isinstance(ev, Key) or (getattr(self, "_group", None) is not None and not self.focused):
            return False
        moves = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        name, big = str(ev), 1
        if name.startswith("shift+") and name[6:] in moves:
            name, big = name[6:], 5
        if name in moves:
            dx, dy = moves[name]
            self.move_to(self.x + dx * big, self.y + dy * big)
        elif ev in ("space", "enter") and self.anchor is not None:
            ax, ay = self.anchor
            self.anchor = None
            self.rect(ax, ay, self.x, self.y, self.brush)
        elif ev == "space":
            self.set(self.x, self.y, self.brush)
        elif ev == "x":
            self.set(self.x, self.y, self.fill)
        elif ev == "r":
            self.anchor = None if self.anchor else (self.x, self.y)
        elif ev == "escape" and self.anchor is not None:
            self.anchor = None
        elif ev == "f":
            self.flood(self.x, self.y, self.brush)
        elif ev == "i":
            self.brush = self.cells[self.y][self.x]
        elif ev == "ctrl+z":
            self.history.undo()
        elif ev in ("ctrl+y", "ctrl+shift+z"):
            self.history.redo()
        elif ev == "home":
            self.move_to(0, self.y)
        elif ev == "end":
            self.move_to(self.width - 1, self.y)
        else:
            return False
        return True

    def _mouse(self, ev: Mouse) -> bool:
        if ev.action.startswith("scroll_"):
            if self._local_mouse(ev) is None:
                return False
            step = -3 if ev.action in ("scroll_up", "scroll_left") else 3
            if ev.action in ("scroll_left", "scroll_right") or ev.mods & SHIFT:
                self.ox = max(0, min(max(0, self.width - self._view[0]), self.ox + step))
            else:
                self.oy = max(0, min(max(0, self.height - self._view[1]), self.oy + step))
            return True
        cell = self._cell_at(ev)
        if ev.action == "release":
            if self._dragging:
                self._end_stroke()
            return cell is not None
        if cell is None:
            return False
        if ev.button == "right" and ev.action == "press":
            self.brush = self.cells[cell[1]][cell[0]]
            return True
        if ev.action == "press" and ev.button == "left":
            self.move_to(*cell)
            self._dragging = True
            self._stroke = [cell]
            self._stroke_old = {}
            self._stroke_paint(cell)
            return True
        if ev.action in ("drag", "move") and self._dragging:
            self.move_to(*cell)
            if cell not in self._stroke:
                self._stroke.append(cell)
                self._stroke_paint(cell)
            return True
        return False

    def _stroke_paint(self, cell: tuple[int, int]) -> None:
        # paint immediately for feedback, without history; the whole stroke is recorded at the end
        x, y = cell
        if (x, y) not in self._stroke_old:
            self._stroke_old[(x, y)] = self.cells[y][x]
        self.cells[y][x] = self.brush
        self._changed([(x, y)])

    def _end_stroke(self) -> None:
        self._dragging = False
        old, self._stroke_old = self._stroke_old, {}
        changed = {c: v for c, v in old.items() if self.cells[c[1]][c[0]] != v}
        if not changed:
            return
        new = {c: self.cells[c[1]][c[0]] for c in changed}

        def apply(which):
            for (x, y), v in which.items():
                self.cells[y][x] = v
            self._changed(list(which))
        self.history.record("paint", lambda: apply(new), lambda: apply(changed))

    # -------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        cw = self.cell_width
        vw, vh = max(1, s.width // cw), max(1, s.height)
        self._view = (vw, vh)
        self.ox = max(0, min(self.ox, max(0, self.width - vw)))
        self.oy = max(0, min(self.oy, max(0, self.height - vh)))
        rect = None
        if self.anchor is not None:
            ax, ay = self.anchor
            rect = (min(ax, self.x), min(ay, self.y), max(ax, self.x), max(ay, self.y))
        for vy in range(min(vh, self.height - self.oy)):
            gy = self.oy + vy
            for vx in range(min(vw, self.width - self.ox)):
                gx = self.ox + vx
                shown = self.overlay(gx, gy) if self.overlay else None
                ch, st = shown if shown is not None else self.render(self.cells[gy][gx], gx, gy)
                style = Style.parse(st) if isinstance(st, str) else (st or th.text)
                if rect and rect[0] <= gx <= rect[2] and rect[1] <= gy <= rect[3]:
                    style = style + Style.parse("reverse")
                if gx == self.x and gy == self.y and self.focused:
                    style = th.highlight if self.anchor is None else th.accent + Style.parse("reverse")
                s.text(vx * cw, vy, (ch or " ") + (" " * (cw - 1)), style)


__all__ = ["GridEditor"]
