"""An editable grid: the core of tile-map, level and pixel editors.

The grid holds any values (tile keys, colours, numbers). You say how a value looks with
``render(value, x, y) -> (char, style)``, give it a ``brush``, and it handles the rest: a cursor,
scrolling for grids bigger than the view, drawing with the keyboard or mouse, rectangles, flood
fill, picking a value up, and undo/redo through a :class:`~hearthglyph.term.History`.

    tiles = GridEditor(48, 17, "grass", render=lambda v, x, y: (TILES[v].glyph, TILES[v].style))
    tiles.brush = "wall"
    tiles.draw(panel(s, None, "Map"))

Keys (when focused): arrows move (hold shift to move 5), space paints, ``x`` erases (paints the
fill value), ``f`` flood-fills, ``i`` picks up the value under the cursor, ``ctrl+z``/``ctrl+y``
undo/redo. Shapes start at the cursor and finish where you press space or enter (escape, or
the same key, cancels): ``r`` a rectangle, ``R`` a hollow one, ``l`` a line, ``c`` an ellipse,
``C`` a hollow one. ``s`` sprays a puff of dots, ``a`` replaces every cell like the one under the
cursor with the brush, and ``m`` turns mirror painting on (left-right, top-bottom, both, off):
everything you paint is copied to the other side.

With the mouse, click or drag to paint, right-click to pick up, and use the wheel to scroll
(shift+wheel goes sideways). Set :attr:`GridEditor.tool` to ``"line"``, ``"rect"``, ``"box"``,
``"ellipse"``, ``"ring"``, ``"fill"`` or ``"spray"`` to drag those out instead (``"pencil"`` is
the default).
"""
from __future__ import annotations

import random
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


#: What each shape key starts: rectangle, hollow rectangle, line, ellipse, hollow ellipse.
SHAPE_KEYS = {"r": "rect", "R": "box", "l": "line", "c": "ellipse", "C": "ring"}
#: Mouse tools (``pencil`` paints cells; the shapes are dragged out; ``fill`` floods; ``spray`` sprays).
TOOLS = ("pencil", "line", "rect", "box", "ellipse", "ring", "fill", "spray")
#: Mirror modes, in the order ``m`` steps through them.
MIRRORS = (None, "x", "y", "xy")
TOOL_NAMES = {"pencil": "pencil", "line": "line", "rect": "rectangle", "box": "hollow rectangle",
              "ellipse": "ellipse", "ring": "hollow ellipse", "fill": "fill", "spray": "spray"}
MIRROR_NAMES = {None: "off", "x": "left-right", "y": "top-bottom", "xy": "both ways"}
MIRROR_ARROWS = {None: "", "x": "↔", "y": "↕", "xy": "✥"}
#: Keys that paint or change cells (editors with other modes can keep them away from the grid).
PAINT_KEYS = frozenset({"space", "enter", "x", "f", "i", "s", "a", "m"} | set(SHAPE_KEYS))


def line_cells(x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    """The cells on a straight line between two cells (Bresenham), ends included."""
    out = []
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x1 >= x0 else -1), (1 if y1 >= y0 else -1)
    err = dx + dy
    while True:
        out.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return out
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def ellipse_cells(x0: int, y0: int, x1: int, y1: int, filled: bool = True) -> list[tuple[int, int]]:
    """The cells of an ellipse fitting the box between two corners (inclusive), filled or just its
    rim. Symmetric both ways, so mirrored and rotated shapes look the same."""
    xa, xb = sorted((x0, x1))
    ya, yb = sorted((y0, y1))
    rx, ry = (xb - xa + 1) / 2, (yb - ya + 1) / 2
    cx, cy = xa + rx, ya + ry

    def inside(x, y):
        return ((x + 0.5 - cx) / rx) ** 2 + ((y + 0.5 - cy) / ry) ** 2 <= 1.0 + 1e-9
    cells = [(x, y) for y in range(ya, yb + 1) for x in range(xa, xb + 1) if inside(x, y)]
    if filled:
        return cells
    return [(x, y) for x, y in cells
            if any(not inside(nx, ny) or not (xa <= nx <= xb and ya <= ny <= yb)
                   for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))]


def shape_cells(kind: str, x0: int, y0: int, x1: int, y1: int) -> list[tuple[int, int]]:
    """The cells of a shape (``rect``, ``box``, ``line``, ``ellipse`` or ``ring``) between two corners."""
    if kind == "line":
        return line_cells(x0, y0, x1, y1)
    if kind in ("ellipse", "ring"):
        return ellipse_cells(x0, y0, x1, y1, kind == "ellipse")
    if kind in ("rect", "box"):
        xa, xb = sorted((x0, x1))
        ya, yb = sorted((y0, y1))
        return [(x, y) for y in range(ya, yb + 1) for x in range(xa, xb + 1)
                if kind == "rect" or x in (xa, xb) or y in (ya, yb)]
    raise HearthValueError(f"unknown shape {kind!r}", hint=", ".join(SHAPE_KEYS.values()))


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
        self.anchor: tuple[int, int] | None = None   # first corner of a shape in progress
        self.shape = "rect"                            # the shape the anchor starts
        self.tool = "pencil"                           # what the left mouse button does
        self.mirror: str | None = None                 # None, "x" (left-right), "y" (top-bottom) or "xy"
        self.spray_radius, self.spray_density = 2, 0.35
        self.rng = random.Random()                     # for spraying (seed it for repeatable results)
        #: A brush that depends on what's there: ``fn(old value) -> new value`` (a shading brush,
        #: say). While it's set, painting, strokes, shapes and spray use it instead of :attr:`brush`.
        self.brush_fn: Callable[[Any], Any] | None = None
        self.brush_fn_label = ""                       # what status() calls it ("shading lighter")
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

    def mirrored(self, cells: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
        """``cells`` plus their reflections under the current :attr:`mirror` (no repeats)."""
        out = dict.fromkeys(cells)
        if self.mirror:
            w, h = self.width - 1, self.height - 1
            for x, y in list(out):
                if "x" in self.mirror:
                    out.setdefault((w - x, y))
                if "y" in self.mirror:
                    out.setdefault((x, h - y))
                if self.mirror == "xy":
                    out.setdefault((w - x, h - y))
        return list(out)

    def set(self, x: int, y: int, value: Any) -> bool:
        """Set one cell (undoable); False if it already had that value or is off the grid. With
        :attr:`mirror` on, its reflections are set too."""
        if not self.in_bounds(x, y):
            return False
        if self.mirror:
            return self.paint_many([(x, y)], value, "paint") > 0
        old = self.cells[y][x]
        if old == value:
            return False

        def put(v):
            self.cells[y][x] = v
            self._changed([(x, y)])
        self.history.do("paint", lambda: put(value), lambda: put(old))
        return True

    def paint_many(self, cells: Iterable[tuple[int, int]], value: Any, label: str = "paint",
                   mirror: bool = True, fn: Callable[[Any], Any] | None = None) -> int:
        """Set many cells as one undoable change (and their reflections, when :attr:`mirror` is
        on, unless ``mirror=False``); returns how many changed. With ``fn``, each cell becomes
        ``fn(its old value)`` instead of ``value``."""
        cells = self.mirrored(cells) if mirror else dict.fromkeys(cells)
        changes = []
        for x, y in cells:
            if self.in_bounds(x, y):
                old = self.cells[y][x]
                new = fn(old) if fn else value
                if new != old:
                    changes.append((x, y, old, new))
        if not changes:
            return 0

        def apply(use_new: bool):
            for x, y, old, new in changes:
                self.cells[y][x] = new if use_new else old
            self._changed([(x, y) for x, y, _, _ in changes])
        self.history.do(label, lambda: apply(True), lambda: apply(False))
        return len(changes)

    def _region(self, x: int, y: int) -> set[tuple[int, int]]:
        target = self.cells[y][x]
        seen = {(x, y)}
        q = deque([(x, y)])
        while q:
            cx, cy = q.popleft()
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if (nx, ny) not in seen and self.in_bounds(nx, ny) and self.cells[ny][nx] == target:
                    seen.add((nx, ny))
                    q.append((nx, ny))
        return seen

    def flood(self, x: int, y: int, value: Any) -> int:
        """Fill the connected area of equal cells around ``(x, y)`` with ``value`` (with
        :attr:`mirror` on, the areas at its reflections too)."""
        if not self.in_bounds(x, y):
            return 0
        cells: set = set()
        for sx, sy in self.mirrored([(x, y)]):
            if (sx, sy) not in cells and self.cells[sy][sx] != value:
                cells |= self._region(sx, sy)
        return self.paint_many(cells, value, "fill", mirror=False)

    def paint_shape(self, kind: str, x0: int, y0: int, x1: int, y1: int, value: Any,
                    fn: Callable[[Any], Any] | None = None) -> int:
        """Paint a shape (``rect``, ``box``, ``line``, ``ellipse`` or ``ring``) between two corners."""
        names = {"rect": "rectangle", "box": "rectangle", "line": "line", "ellipse": "ellipse", "ring": "ellipse"}
        return self.paint_many(shape_cells(kind, x0, y0, x1, y1), value, names[kind], fn=fn)

    def paint_at(self, x: int, y: int) -> int:
        """Paint the cell at ``(x, y)`` with the brush (or :attr:`brush_fn`), as space does."""
        if self.brush_fn:
            return self.paint_many([(x, y)], None, self.brush_fn_label or "paint", fn=self.brush_fn)
        return int(self.set(x, y, self.brush))

    def line(self, x0: int, y0: int, x1: int, y1: int, value: Any) -> int:
        """Paint a straight line between two cells."""
        return self.paint_shape("line", x0, y0, x1, y1, value)

    def ellipse(self, x0: int, y0: int, x1: int, y1: int, value: Any, filled: bool = True) -> int:
        """Paint an ellipse fitting the box between two corners, filled or just its rim."""
        return self.paint_shape("ellipse" if filled else "ring", x0, y0, x1, y1, value)

    def replace(self, old: Any, new: Any) -> int:
        """Change every cell holding ``old`` to ``new`` (one undoable step)."""
        return self.paint_many([(x, y) for y, row in enumerate(self.cells) for x, v in enumerate(row) if v == old],
                               new, "replace", mirror=False)

    def spray_cells(self, x: int, y: int) -> list[tuple[int, int]]:
        """Random cells round ``(x, y)`` within :attr:`spray_radius` (about :attr:`spray_density` of them)."""
        r = self.spray_radius
        return [(x + dx, y + dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)
                if dx * dx + dy * dy <= r * r + r and self.rng.random() < self.spray_density]

    def spray(self, x: int, y: int, value: Any) -> int:
        """Spray a puff of ``value`` round ``(x, y)``."""
        return self.paint_many(self.spray_cells(x, y), value, "spray", fn=self.brush_fn)

    def rect(self, x0: int, y0: int, x1: int, y1: int, value: Any, filled: bool = True) -> int:
        """Paint a rectangle (corners inclusive), filled or just its outline."""
        return self.paint_shape("rect" if filled else "box", x0, y0, x1, y1, value)

    # ------------------------------------------------------------ shapes in progress
    def start_shape(self, kind: str) -> None:
        """Start a shape at the cursor (or cancel it, if that shape is already started)."""
        if kind not in SHAPE_KEYS.values():
            raise HearthValueError(f"unknown shape {kind!r}", hint=", ".join(SHAPE_KEYS.values()))
        if self.anchor is not None and self.shape == kind:
            self.anchor = None
        else:
            self.anchor, self.shape = (self.x, self.y), kind

    def finish_shape(self) -> int:
        """Paint the shape in progress from its anchor to the cursor with the brush."""
        if self.anchor is None:
            return 0
        (ax, ay), self.anchor = self.anchor, None
        return self.paint_shape(self.shape, ax, ay, self.x, self.y, self.brush, fn=self.brush_fn)

    def pending(self) -> set[tuple[int, int]]:
        """The cells the shape in progress would paint (with reflections)."""
        if self.anchor is None:
            return set()
        return set(self.mirrored(shape_cells(self.shape, *self.anchor, self.x, self.y)))

    def status(self) -> str:
        """A short line for a footer: the mouse tool, a shape in progress and mirroring."""
        parts = [f"drawing a {TOOL_NAMES[self.shape]}" if self.anchor is not None else TOOL_NAMES[self.tool]]
        if self.brush_fn and self.brush_fn_label:
            parts.append(self.brush_fn_label)
        if self.mirror:
            parts.append("mirror " + MIRROR_ARROWS[self.mirror])
        return " · ".join(parts)

    def paint_commands(self, group: str = "Paint") -> list:
        """Commands for every painting tool, for an editor's command palette."""
        from ..dialogs import Command
        nxt = MIRRORS[(MIRRORS.index(self.mirror) + 1) % len(MIRRORS)]
        cmds = [Command(f"Draw a {TOOL_NAMES[kind]} from here", (lambda kind=kind: self.start_shape(kind)), key=k,
                        group=group) for k, kind in SHAPE_KEYS.items()]
        cmds += [
            Command(f"Mirror painting: {MIRROR_NAMES[self.mirror]} → {MIRROR_NAMES[nxt]}", self.next_mirror, key="m",
                    group=group),
            Command("Spray here", lambda: self.spray(self.x, self.y, self.brush), key="s", group=group),
            Command("Replace all like this one", lambda: self.replace(self.cells[self.y][self.x], self.brush), key="a",
                    group=group, hint="with the brush"),
        ]
        cmds += [Command(f"Mouse draws: {TOOL_NAMES[t]}", (lambda t=t: setattr(self, "tool", t)), group=group,
                         hint="now" if t == self.tool else "") for t in TOOLS]
        return cmds

    def next_mirror(self) -> str | None:
        """Step the mirror mode: off, left-right, top-bottom, both, off."""
        self.mirror = MIRRORS[(MIRRORS.index(self.mirror) + 1) % len(MIRRORS)]
        return self.mirror

    @property
    def busy(self) -> bool:
        """True while a shape is being drawn or the mouse is painting a stroke."""
        return self.anchor is not None or bool(getattr(self, "_dragging", False))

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
            self.finish_shape()
        elif ev == "space":
            self.paint_at(self.x, self.y)
        elif ev == "x":
            self.set(self.x, self.y, self.fill)
        elif name in SHAPE_KEYS:
            self.start_shape(SHAPE_KEYS[name])
        elif ev == "escape" and self.anchor is not None:
            self.anchor = None
        elif ev == "s":
            self.spray(self.x, self.y, self.brush)
        elif ev == "a":
            self.replace(self.cells[self.y][self.x], self.brush)
        elif ev == "m":
            self.next_mirror()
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
            if self.tool == "fill":
                self.flood(*cell, self.brush)
                return True
            self._dragging = True
            if self.tool in SHAPE_KEYS.values():
                self.anchor, self.shape = cell, self.tool       # drag it out; release paints it
                return True
            self._stroke = [cell]
            self._stroke_old = {}
            self._stroke_paint(cell)
            return True
        if ev.action in ("drag", "move") and self._dragging:
            self.move_to(*cell)
            if self.anchor is not None:
                return True
            if cell not in self._stroke or self.tool == "spray":
                self._stroke.append(cell)
                self._stroke_paint(cell)
            return True
        return False

    def _stroke_paint(self, cell: tuple[int, int]) -> None:
        # paint immediately for feedback, without history; the whole stroke is recorded at the end
        cells = self.spray_cells(*cell) if self.tool == "spray" else [cell]
        for x, y in self.mirrored(cells):
            if not self.in_bounds(x, y):
                continue
            if (x, y) not in self._stroke_old:
                self._stroke_old[(x, y)] = self.cells[y][x]
            # a brush_fn works from what was there before the stroke, so going over a cell twice
            # in one stroke doesn't shade it twice
            self.cells[y][x] = self.brush_fn(self._stroke_old[(x, y)]) if self.brush_fn else self.brush
        self._changed(cells)

    def _end_stroke(self) -> None:
        self._dragging = False
        if self.anchor is not None:
            self.finish_shape()
            return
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
        pending = self.pending()
        for vy in range(min(vh, self.height - self.oy)):
            gy = self.oy + vy
            for vx in range(min(vw, self.width - self.ox)):
                gx = self.ox + vx
                shown = self.overlay(gx, gy) if self.overlay else None
                ch, st = shown if shown is not None else self.render(self.cells[gy][gx], gx, gy)
                style = Style.parse(st) if isinstance(st, str) else (st or th.text)
                if (gx, gy) in pending:
                    style = style + Style.parse("reverse")
                if gx == self.x and gy == self.y and self.focused:
                    style = th.highlight if self.anchor is None else th.accent + Style.parse("reverse")
                s.text(vx * cw, vy, (ch or " ") + (" " * (cw - 1)), style)


__all__ = ["GridEditor", "SHAPE_KEYS", "TOOLS", "TOOL_NAMES", "MIRRORS", "MIRROR_NAMES", "PAINT_KEYS", "line_cells", "ellipse_cells",
           "shape_cells"]
