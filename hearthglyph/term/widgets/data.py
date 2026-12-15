"""Data widgets: Table, Tree, sparkline, BarChart."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ...errors import HearthKeyError, HearthTypeError, HearthValueError, LayoutError
from ..buffer import Surface
from ..color import Style, style as to_style
from ..keys import Key, Mouse
from ..layout import Rect, _solve
from ..markup import length as mlen, strip as mstrip
from ..width import display_width, truncate
from .basic import T, Widget, gauge, scrollbar


# ===================================================================== table
@dataclass
class Column:
    """A table column.

    :param key: dict key or tuple index used to read the cell from a row
    :param title: header text (defaults to the key)
    :param width: int cells, float fraction, or None/'*'/'2*' to share the rest
    :param align: left / right / center
    :param fmt: function turning the raw value into text (markup allowed)
    :param sort_key: function giving the sort value (defaults to the raw value)
    """
    key: Any
    title: str | None = None
    width: Any = None
    align: str = "left"
    fmt: Callable[[Any], str] | None = None
    sort_key: Callable[[Any], Any] | None = None
    style: Any = None

    def __post_init__(self) -> None:
        if self.align not in ("left", "right", "center"):
            raise HearthValueError(f"column align must be left, right or center, got {self.align!r}")
        if self.title is None:
            self.title = str(self.key).replace("_", " ").title()


class Table(Widget):
    """Scrollable, sortable, filterable table.

    Keys: ↑↓ pgup pgdn home end move; ←→ pick a column; ``s`` sorts by it
    (again reverses); enter calls ``on_select(row)``. Click a header to sort,
    click a row to select it, scroll with the wheel.

    It stays quick with hundreds of thousands of rows: only the rows on screen are drawn,
    each row's search text is worked out once, typing more of a filter only narrows the
    last result, and rows added to a sorted table go straight to their place.
    """
    can_focus = True

    def __init__(self, columns: Sequence["Column | str"], rows: Iterable[Any] = (),
                 on_select: Callable[[Any], Any] | None = None, zebra: bool = True,
                 show_header: bool = True, empty_text: str = "no rows"):
        super().__init__()
        self.columns = [c if isinstance(c, Column) else Column(c) for c in columns]
        if not self.columns:
            raise HearthValueError("a Table needs at least one column")
        self._rows: list[Any] = []
        self.view: list[Any] = []
        self.index = 0
        self.offset = 0
        self.col = 0
        self.sort_col: int | None = None
        self.sort_reverse = False
        self.filter_text = ""
        self.filter_fn: Callable[[Any], bool] | None = None
        self.on_select = on_select
        self.zebra = zebra
        self.show_header = show_header
        self.empty_text = empty_text
        self._widths: list[int] = []
        self._height = 1
        self._search: dict[int, str] = {}         # id(row) -> its lower-case text, made when first needed
        self._narrowed: tuple[str, int] | None = None   # (filter text, rows) the view was last filtered from
        self.set_rows(rows)

    # ------------------------------------------------------------- data
    @property
    def rows(self) -> list[Any]:
        """All rows (before filtering and sorting)."""
        return self._rows

    def set_rows(self, rows: Iterable[Any]) -> None:
        """Replace the rows."""
        self._rows = list(rows)
        self._search.clear()
        self._narrowed = None
        self._refresh()

    def append(self, row: Any) -> None:
        """Add one row (it goes straight to its place if the table is sorted)."""
        self.extend((row,))

    def extend(self, rows: Iterable[Any]) -> None:
        """Add several rows at once."""
        new = list(rows)
        if not new:
            return
        self._rows.extend(new)
        self._narrowed = None
        if len(new) > 64:                      # a big batch: sorting it all is quicker
            self._refresh()
            return
        for row in new:
            if not self._keeps(row):
                continue
            try:
                pos = self._place(row)
            except TypeError:                  # mixed types: let a full sort sort it out
                self._refresh()
                return
            self.view.insert(pos, row)
            if len(self.view) > 1 and pos <= self.index:
                self.index += 1

    def _text_of(self, row: Any) -> str:
        key = id(row)
        text = self._search.get(key)
        if text is None:
            parts = []
            for c in self.columns:
                t = self.text(row, c)
                parts.append(mstrip(t) if "[" in t else t)
            text = "\x00".join(parts).lower()
            self._search[key] = text
        return text

    def _keeps(self, row: Any) -> bool:
        if self.filter_text and self.filter_text.lower() not in self._text_of(row):
            return False
        return not (self.filter_fn and not self.filter_fn(row))

    def _sort_key(self) -> Callable[[Any], Any]:
        col = self.columns[self.sort_col]                     # type: ignore[index]
        keyf = col.sort_key or (lambda v: v)

        def k(r):
            v = keyf(self.cell(r, col))
            return (v is None, v if v is not None else 0)
        return k

    def _place(self, row: Any) -> int:
        """Where ``row`` goes in the view (after rows that sort the same, like a stable sort)."""
        if self.sort_col is None:
            return len(self.view)
        k = self._sort_key()
        mine = k(row)
        lo, hi = 0, len(self.view)
        while lo < hi:
            mid = (lo + hi) // 2
            other = k(self.view[mid])
            if (other >= mine) if self.sort_reverse else (other <= mine):
                lo = mid + 1
            else:
                hi = mid
        return lo

    def cell(self, row: Any, col: Column) -> Any:
        """Raw value of a row's column (dict key, index or attribute)."""
        try:
            if isinstance(row, dict):
                return row[col.key]
            if isinstance(col.key, int):
                return row[col.key]
            return getattr(row, col.key)
        except (KeyError, IndexError, AttributeError, TypeError) as e:
            raise HearthKeyError(f"row has no column {col.key!r}", key=col.key, cause=e, row=row) from e

    def text(self, row: Any, col: Column) -> str:
        """Display text of a cell (after the column's ``fmt``)."""
        v = self.cell(row, col)
        return col.fmt(v) if col.fmt else ("" if v is None else str(v))

    @property
    def current(self) -> Any:
        """The selected row (or None)."""
        return self.view[self.index] if self.view else None

    def sort_by(self, key: Any, reverse: bool | None = None) -> None:
        """Sort by a column key (sorting by the same column again reverses it)."""
        for i, c in enumerate(self.columns):
            if c.key == key:
                if reverse is None:
                    reverse = (not self.sort_reverse) if self.sort_col == i else False
                self.sort_col, self.sort_reverse = i, reverse
                self._refresh()
                return
        raise HearthKeyError(f"no column {key!r}", key=key, hint=f"columns: {[c.key for c in self.columns]}")

    def filter(self, text: str = "", fn: Callable[[Any], bool] | None = None) -> None:
        """Keep rows whose cell text contains ``text`` (case-insensitive) and/or pass ``fn``."""
        self.filter_text = text
        self.filter_fn = fn
        self._refresh()

    def _refresh(self) -> None:
        cur = self.current
        rows = self._rows
        needle = self.filter_text.lower()
        if needle:
            last = self._narrowed
            if last and needle.startswith(last[0]) and last[1] == len(self._rows) and not self.filter_fn:
                rows = self.view               # one more letter: only the last result can still match
            text = self._text_of
            rows = [r for r in rows if needle in text(r)]
            self._narrowed = (needle, len(self._rows))
        else:
            self._narrowed = None
        if self.filter_fn:
            rows = [r for r in rows if self.filter_fn(r)]
        if self.sort_col is not None:
            col = self.columns[self.sort_col]
            try:
                rows = sorted(rows, key=self._sort_key(), reverse=self.sort_reverse)
            except TypeError:  # mixed types: fall back to text order
                rows = sorted(rows, key=lambda r: self.text(r, col), reverse=self.sort_reverse)
        elif rows is self._rows:
            rows = list(rows)
        self.view = rows
        if cur is not None:
            found = next((i for i, r in enumerate(rows) if r is cur), None)
            if found is not None:
                self.index = found
        self.index = max(0, min(self.index, len(rows) - 1))

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: the sort and the filter text."""
        state: dict[str, Any] = {"filter": self.filter_text}
        if self.sort_col is not None:
            key = self.columns[self.sort_col].key
            if isinstance(key, (str, int)):
                state["sort"] = key
                state["reverse"] = self.sort_reverse
        return state

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave (a column that no longer exists is ignored)."""
        if isinstance(state.get("filter"), str):
            self.filter_text = state["filter"]
        key = state.get("sort")
        found = next((i for i, c in enumerate(self.columns) if c.key == key), None) if key is not None else None
        if found is not None:
            self.sort_col, self.sort_reverse = found, bool(state.get("reverse"))
        self._refresh()

    # ------------------------------------------------------------ input
    def move(self, n: int) -> None:
        """Move the selection by ``n`` rows."""
        if self.view:
            self.index = max(0, min(len(self.view) - 1, self.index + n))

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse):
            if not self.contains(ev.x, ev.y):
                return False
            lx, ly = self._surface.to_local(ev.x, ev.y)  # type: ignore[union-attr]
            if ev.action == "scroll_up":
                self.move(-3)
            elif ev.action == "scroll_down":
                self.move(3)
            elif ev.action == "press":
                if self.show_header and ly == 0:
                    x = 0
                    for i, w in enumerate(self._widths):
                        if x <= lx < x + w + 1:
                            self.col = i
                            self.sort_by(self.columns[i].key)
                            break
                        x += w + 1
                else:
                    n = self.offset + ly - (1 if self.show_header else 0)
                    if 0 <= n < len(self.view):
                        if n == self.index and self.on_select:
                            self.on_select(self.view[n])
                        self.index = n
            return True
        if not isinstance(ev, Key) or not self.focused:
            return False
        page = max(1, self._height - 1)
        if ev in ("up", "k"):
            self.move(-1)
        elif ev in ("down", "j"):
            self.move(1)
        elif ev == "pageup":
            self.move(-page)
        elif ev == "pagedown":
            self.move(page)
        elif ev == "home":
            self.index = 0
        elif ev == "end":
            self.index = max(0, len(self.view) - 1)
        elif ev in ("left", "h"):
            self.col = max(0, self.col - 1)
        elif ev in ("right", "l"):
            self.col = min(len(self.columns) - 1, self.col + 1)
        elif ev == "s":
            self.sort_by(self.columns[self.col].key)
        elif ev == "enter" and self.on_select and self.current is not None:
            self.on_select(self.current)
        else:
            return False
        return True

    # ------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        sb = 1
        try:
            widths = _solve(s.width - sb - (len(self.columns) - 1), [c.width for c in self.columns], 0)
        except LayoutError as e:
            raise LayoutError("bad column widths", cause=e) from e
        self._widths = widths
        y = 0
        if self.show_header:
            x = 0
            s.fill(" ", th.highlight_dim, Rect(0, 0, s.width, 1))
            for i, (c, w) in enumerate(zip(self.columns, widths)):
                arrow = ""
                if self.sort_col == i:
                    arrow = " ▼" if self.sort_reverse else " ▲"
                title = truncate(c.title + arrow, w)
                st = th.title + Style(bg=th.highlight_dim.bg)
                if self.focused and i == self.col:
                    st = st + Style.parse("underline")
                self._put(s, x, 0, title, w, c.align, st, markup=False)
                x += w + 1
            y = 1
        body = s.height - y
        self._height = body
        if not self.view:
            s.text(1, y, self.empty_text, th.muted)
            return
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + body:
            self.offset = self.index - body + 1
        self.offset = max(0, min(self.offset, max(0, len(self.view) - body)))
        for r in range(body):
            n = self.offset + r
            if n >= len(self.view):
                break
            row = self.view[n]
            sel = n == self.index
            base = th.highlight if sel and self.focused else (th.highlight_dim if sel else
                                                               (Style.parse("on #1f1a17") if self.zebra and n % 2 else th.text))
            s.fill(" ", base, Rect(0, y + r, s.width - sb, 1))
            x = 0
            for c, w in zip(self.columns, widths):
                st = base if sel else base + to_style(c.style)
                self._put(s, x, y + r, self.text(row, c), w, c.align, st, markup=True)
                x += w + 1
        scrollbar(s, s.width - 1, y, body, self.offset, body, len(self.view))

    @staticmethod
    def _put(s: Surface, x: int, y: int, text: str, w: int, align: str, st: Style, markup: bool) -> None:
        tw = mlen(text) if markup else display_width(text)
        if tw > w:
            text, tw, markup = truncate(mstrip(text) if markup else text, w), min(tw, w), False
            tw = display_width(text)
        off = {"left": 0, "right": w - tw, "center": (w - tw) // 2}[align]
        (s.markup if markup else s.text)(x + off, y, text, st)


# ====================================================================== tree
@dataclass(eq=False)
class TreeNode:
    """A tree node. ``loader`` (if given) is called once on first expand to fill children."""
    label: str
    children: list["TreeNode"] = field(default_factory=list)
    data: Any = None
    expanded: bool = False
    loader: Callable[["TreeNode"], Iterable["TreeNode"]] | None = None
    icon: str | None = None

    def add(self, label: str, **kw: Any) -> "TreeNode":
        """Create and append a child node; returns it."""
        node = TreeNode(label, **kw)
        self.children.append(node)
        return node

    @property
    def has_children(self) -> bool:
        """True if the node has (or can load) children."""
        return bool(self.children) or self.loader is not None

    def expand(self) -> None:
        """Expand, loading children first if there's a loader."""
        if self.loader is not None:
            loaded = list(self.loader(self))
            if not all(isinstance(n, TreeNode) for n in loaded):
                raise HearthTypeError("a tree loader must return TreeNode objects")
            self.children.extend(loaded)
            self.loader = None
        self.expanded = True

    def walk(self, depth: int = 0):
        """Yield ``(node, depth)`` for this node and all descendants."""
        yield self, depth
        for c in self.children:
            yield from c.walk(depth + 1)


class Tree(Widget):
    """Collapsible tree: ↑↓ move, → expand / go to child, ← collapse / go to parent,
    enter or space toggles and calls ``on_select(node)``."""
    can_focus = True

    def __init__(self, root: TreeNode, on_select: Callable[[TreeNode], Any] | None = None, show_root: bool = True):
        super().__init__()
        if not isinstance(root, TreeNode):
            raise HearthTypeError("Tree needs a TreeNode root")
        self.root = root
        self.on_select = on_select
        self.show_root = show_root
        self.index = 0
        self.offset = 0
        self._height = 1
        if not show_root:
            root.expand()

    def visible(self) -> list[tuple[TreeNode, int, list[bool]]]:
        """(node, depth, 'is last child' flags for each ancestor level)."""
        out: list[tuple[TreeNode, int, list[bool]]] = []

        def visit(node: TreeNode, depth: int, lasts: list[bool]) -> None:
            out.append((node, depth, lasts))
            if node.expanded:
                for i, c in enumerate(node.children):
                    visit(c, depth + 1, lasts + [i == len(node.children) - 1])
        if self.show_root:
            visit(self.root, 0, [])
        else:
            for i, c in enumerate(self.root.children):
                visit(c, 0, [i == len(self.root.children) - 1])
        return out

    @property
    def current(self) -> TreeNode | None:
        """The highlighted node (or None)."""
        vis = self.visible()
        return vis[self.index][0] if vis else None

    def _parent_index(self, vis, i: int) -> int:
        depth = vis[i][1]
        for j in range(i - 1, -1, -1):
            if vis[j][1] < depth:
                return j
        return i

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        vis = self.visible()
        if isinstance(ev, Mouse):
            if not self.contains(ev.x, ev.y):
                return False
            if ev.action == "scroll_up":
                self.index = max(0, self.index - 3)
            elif ev.action == "scroll_down":
                self.index = min(len(vis) - 1, self.index + 3)
            elif ev.action == "press":
                n = self.offset + self._surface.to_local(ev.x, ev.y)[1]  # type: ignore[union-attr]
                if 0 <= n < len(vis):
                    if n == self.index:
                        self._activate(vis[n][0])
                    self.index = n
            return True
        if not (self.focused and isinstance(ev, Key)) or not vis:
            return False
        node = vis[self.index][0]
        if ev in ("up", "k"):
            self.index = max(0, self.index - 1)
        elif ev in ("down", "j"):
            self.index = min(len(vis) - 1, self.index + 1)
        elif ev in ("right", "l"):
            if node.has_children and not node.expanded:
                node.expand()
            elif node.expanded and node.children:
                self.index += 1
        elif ev in ("left", "h"):
            if node.expanded:
                node.expanded = False
            else:
                self.index = self._parent_index(vis, self.index)
        elif ev in ("enter", "space"):
            self._activate(node)
        elif ev == "home":
            self.index = 0
        elif ev == "end":
            self.index = len(vis) - 1
        else:
            return False
        return True

    def _activate(self, node: TreeNode) -> None:
        if node.has_children:
            if node.expanded:
                node.expanded = False
            else:
                node.expand()
        if self.on_select:
            self.on_select(node)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        vis = self.visible()
        h = s.height
        self._height = h
        self.index = max(0, min(self.index, len(vis) - 1))
        if self.index < self.offset:
            self.offset = self.index
        elif self.index >= self.offset + h:
            self.offset = self.index - h + 1
        for r in range(h):
            n = self.offset + r
            if n >= len(vis):
                break
            node, depth, lasts = vis[n]
            guide = "".join("   " if last else "│  " for last in lasts[:-1])
            if lasts:
                guide += "└─ " if lasts[-1] else "├─ "
            icon = node.icon or ("▾ " if node.expanded else "▸ ") if node.has_children else (node.icon or "  ")
            sel = n == self.index
            st = th.highlight if sel and self.focused else (th.highlight_dim if sel else th.text)
            x = s.text(0, r, guide, th.border)
            x = s.text(x, r, icon, th.accent if not sel else st)
            label = truncate(mstrip(node.label), max(1, s.width - x - 1)) if mlen(node.label) > s.width - x - 1 else node.label
            if sel:
                s.fill(" ", st, Rect(x, r, max(0, s.width - x - 1), 1))
            s.markup(x, r, label, st)
        scrollbar(s, s.width - 1, 0, h, self.offset, h, len(vis))


# ==================================================================== charts
SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values: Sequence[float], width: int | None = None, lo: float | None = None,
              hi: float | None = None) -> str:
    """Values as a one-line chart, e.g. ``▁▂▅▇█▆▃``. Resampled to ``width`` if given."""
    vals = [float(v) for v in values]
    if not vals:
        return ""
    if width is not None:
        if width <= 0:
            raise HearthValueError(f"sparkline width must be positive, got {width}")
        if len(vals) > width:  # average into buckets
            step = len(vals) / width
            vals = [sum(vals[int(i * step):max(int(i * step) + 1, int((i + 1) * step))])
                    / max(1, len(vals[int(i * step):max(int(i * step) + 1, int((i + 1) * step))]))
                    for i in range(width)]
    lo = min(vals) if lo is None else lo
    hi = max(vals) if hi is None else hi
    span = hi - lo or 1.0
    return "".join(SPARK[max(0, min(7, int((v - lo) / span * 7.999)))] for v in vals)


class Sparkline(Widget):
    """A live one-line chart; ``push()`` new values."""
    def __init__(self, values: Sequence[float] = (), style: Any = None, maxlen: int = 500):
        super().__init__()
        self.values: list[float] = list(values)[-maxlen:]
        self.maxlen = maxlen
        self.style = style

    def push(self, value: float) -> None:
        """Append a value (old values beyond ``maxlen`` are dropped)."""
        self.values.append(float(value))
        del self.values[:-self.maxlen]

    def draw(self, s: Surface) -> None:
        super().draw(s)
        vals = self.values[-s.width:]
        s.text(s.width - len(vals), 0, sparkline(vals), to_style(self.style) if self.style else T().accent)


class BarChart(Widget):
    """Horizontal bars: ``BarChart({"cpu": 73, "mem": 41})`` or a list of pairs."""

    def __init__(self, data: "dict[str, float] | Sequence[tuple[str, float]]" = (), maximum: float | None = None,
                 colors: Sequence[str] = ("#ff8c42", "#ffcf5a", "#7ccf6b", "#6fb8ff", "#b98cff", "#ff6fa8"),
                 fmt: str = "{:g}"):
        super().__init__()
        self.data = list(data.items()) if isinstance(data, dict) else list(data)
        self.maximum = maximum
        self.colors = list(colors)
        self.fmt = fmt

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        if not self.data:
            return
        lw = min(max(display_width(str(k)) for k, _ in self.data), s.width // 3)
        top = self.maximum if self.maximum is not None else max(v for _, v in self.data) or 1
        vw = max(len(self.fmt.format(v)) for _, v in self.data)
        bar_w = max(1, s.width - lw - vw - 2)
        for i, (k, v) in enumerate(self.data[: s.height]):
            s.text(0, i, truncate(str(k), lw).rjust(lw), th.muted)
            gauge(s, lw + 1, i, bar_w, v, top, fill=self.colors[i % len(self.colors)], empty=Style.parse("#2a2420"))
            s.text(lw + 2 + bar_w, i, self.fmt.format(v).rjust(vw), th.text)
