"""Exploring records and comparing text: :class:`RecordView` (a table of log records or any
rows, with a filter language, summaries, drill-down, copy and export) and :class:`DiffView`
(two texts or two JSON values side by side or one above the other).
"""
from __future__ import annotations

import os
from typing import Any, Iterable, Mapping, Sequence

from ...errors import HearthValueError
from ..buffer import Surface
from ..color import Style
from ..diff import DiffLine, Hunk, diff_lines
from ..keys import Key, Mouse
from ..logs import (QueryError, compile_query, export, numeric_summary, parse_log, per_interval, read_log, row_text,
                    time_column, top_values)
from ..width import display_width, truncate
from .basic import T, TextInput, Widget, key_hints, scrollbar
from .data import Table
from .viewers import _fmt, columns_for

__all__ = ["RecordView", "DiffView"]

_SPARK = "▁▂▃▄▅▆▇█"


def _quote(v: Any) -> str:
    text = _fmt(v) if not hasattr(v, "isoformat") else v.isoformat(sep=" ")
    if text and all(c.isalnum() or c in "._-/:@" for c in text):
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


class RecordView(Widget):
    """A table of records with a filter line, a summary panel and drill-down.

    Keys (besides the table's own: arrows, ``s`` to sort by the current column):

    * ``/`` edit the filter (see :func:`~hearthglyph.term.logs.compile_query`), applied as you
      type; enter keeps it (once it reads correctly), esc puts the old one back
    * ``=`` keep only rows with the current cell's value; ``-`` drop rows with it
    * ``i`` show or hide the summary of the current column: most common values, number
      statistics, and events per minute when the rows have times
    * ``x`` hide the current column, ``X`` show them all again
    * ``y`` copy the current row (tab-separated) to the clipboard
    * ``e`` export the shown rows to CSV, JSON or JSON Lines (asks where)
    * ``backspace`` clear the filter

    :param columns: column names (in order)
    :param rows: dicts (one per record)
    :param app: the :class:`App`, needed for copying and exporting
    :param query: a filter to start with
    :param hide_empty: start with columns that have no values hidden (``X`` shows them)
    :param orders: columns whose words have an order, for filters like ``level >= warn``
        (see :func:`~hearthglyph.term.logs.compile_query`)
    """
    can_focus = True
    SUMMARY_WIDTH = 34

    def __init__(self, columns: Sequence[str], rows: Iterable[dict[str, Any]] = (), *, app: Any = None,
                 query: str = "", title: str | None = None, hide_empty: bool = True,
                 orders: "Mapping[str, Mapping[str, int]] | None" = None):
        super().__init__()
        rows = list(rows)
        self.names = list(columns)
        self.orders = orders
        if not self.names:
            raise HearthValueError("a RecordView needs at least one column")
        self.app = app
        self.title = title
        self.table = Table(columns_for(self.names, rows), rows, empty_text="no rows match")
        self._all_columns = list(self.table.columns)
        self.query = ""
        self.error: str | None = None
        self.show_summary = False
        self.editing = False
        self.input = TextInput(placeholder='e.g. status >= 400 and path ~ "/admin"', on_change=self._typed)
        self._before_edit = ""
        self._summary_cache: tuple[tuple, list[str]] | None = None
        self.time_column = time_column(self.names, rows)
        if hide_empty and rows:
            keep = [c for c in self.table.columns if any(r.get(c.key) is not None for r in rows[:5000])]
            if keep and len(keep) < len(self.table.columns):
                self.table.columns[:] = keep
                self._fix_widths()
        if query:
            self.set_query(query)

    # ------------------------------------------------------------ building
    @classmethod
    def from_log(cls, source: "str | os.PathLike[str] | Iterable[str]", fmt: Any = None, **kw: Any) -> "RecordView":
        """A view of a log file (a path) or of log lines, read with
        :func:`~hearthglyph.term.logs.parse_log` (format worked out unless given)."""
        if isinstance(source, (str, os.PathLike)) and not (isinstance(source, str) and "\n" in source):
            parsed = read_log(source, fmt)
            kw.setdefault("title", os.path.basename(os.fspath(source)))
        else:
            parsed = parse_log(source, fmt)                    # type: ignore[arg-type]
        view = cls(parsed.columns, parsed.rows, **kw)
        view.format = parsed.format
        view.unparsed = parsed.unparsed
        return view

    format = None
    unparsed = 0

    # ------------------------------------------------------------ data
    @property
    def rows(self) -> list[dict[str, Any]]:
        """Every row."""
        return self.table.rows

    @property
    def shown(self) -> list[dict[str, Any]]:
        """The rows that pass the filter, in the order shown."""
        return self.table.view

    @property
    def current(self) -> dict[str, Any] | None:
        """The selected row."""
        return self.table.current

    @property
    def column(self) -> str:
        """The current column's name."""
        return self.table.columns[self.table.col].key

    def add_rows(self, rows: Iterable[dict[str, Any]]) -> None:
        """Add rows (say, new lines of a log being followed). Missing columns are filled with None."""
        new = []
        for r in rows:
            for n in self.names:
                r.setdefault(n, None)
            new.append(r)
        self.table.extend(new)
        if self.time_column is None:
            self.time_column = time_column(self.names, new)

    def set_query(self, text: str) -> None:
        """Filter the rows.

        :raises QueryError: if the filter can't be read (the old one stays)
        """
        fn = compile_query(text, self.names, self.orders)
        self.query = text.strip()
        self.error = None
        self.table.filter(fn=fn if self.query else None)

    def narrow(self, exclude: bool = False) -> None:
        """Add "this column is (or isn't) the current cell's value" to the filter."""
        row = self.current
        if row is None:
            return
        col = self.column
        v = row.get(col)
        name = col if all(c.isalnum() or c in "_.-@" for c in col) else None
        if name is None:
            return
        if v is None:
            term = f"{name} {'!=' if exclude else '='} -"
        else:
            term = f"{name} {'!=' if exclude else '='} {_quote(v)}"
        q = f"({self.query}) and {term}" if " or " in f" {self.query} " else f"{self.query} {term}".strip()
        try:
            self.set_query(q)
        except QueryError as e:
            self.error = e.message

    def hide_column(self) -> None:
        """Hide the current column (the last one can't be hidden)."""
        t = self.table
        if len(t.columns) <= 1:
            return
        sorted_key = t.columns[t.sort_col].key if t.sort_col is not None else None
        del t.columns[t.col]
        t.col = min(t.col, len(t.columns) - 1)
        t.sort_col = next((i for i, c in enumerate(t.columns) if c.key == sorted_key), None)
        self._fix_widths()

    def show_all_columns(self) -> None:
        """Show every column again."""
        t = self.table
        key = t.columns[t.col].key
        sorted_key = t.columns[t.sort_col].key if t.sort_col is not None else None
        t.columns[:] = list(self._all_columns)
        t.col = next((i for i, c in enumerate(t.columns) if c.key == key), 0)
        t.sort_col = next((i for i, c in enumerate(t.columns) if c.key == sorted_key), None)
        self._fix_widths()

    def _fix_widths(self) -> None:
        cols = self.table.columns
        for i, c in enumerate(cols):                 # the last column takes the rest of the room
            orig = next(o for o in self._all_columns if o.key == c.key)
            c.width = None if i == len(cols) - 1 else (orig.width if orig.width is not None else 30)
        self.table._search.clear()
        self.table._narrowed = None

    def copy_row(self) -> str | None:
        """Copy the current row (shown columns, tab-separated) to the clipboard; returns the text."""
        row = self.current
        if row is None:
            return None
        text = row_text(row, [c.key for c in self.table.columns])
        if self.app is not None:
            sent = self.app.copy(text)
            self.app.toast("row copied" if sent else "row kept (this terminal may not take the clipboard)")
        return text

    def export(self, path: "str | os.PathLike[str]") -> None:
        """Write the shown rows and columns to ``path`` (``.csv``, ``.json`` or ``.jsonl``).

        :raises StorageError: if it can't be written
        """
        export(self.shown, [c.key for c in self.table.columns], path)

    def ask_export(self) -> None:
        """Ask where to export to (needs ``app``)."""
        if self.app is None:
            return
        from ..dialogs import pick_file
        base = os.path.splitext(self.title or "records")[0]

        def done(path) -> None:
            try:
                self.export(path)
            except Exception as e:                   # noqa: BLE001 - shown, not raised
                self.app.toast(f"couldn't export: {getattr(e, 'message', e)}", "bad")
                return
            self.app.toast(f"saved {len(self.shown)} rows to {os.path.basename(path)}")
        pick_file(self.app, mode="save", patterns=["*.csv", "*.json", "*.jsonl"], name=f"{base}.csv", on_pick=done)

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: the filter, the columns shown,
        the sort and whether the summary is open."""
        t = self.table
        state: dict[str, Any] = {"query": self.query, "columns": [c.key for c in t.columns],
                                 "summary": self.show_summary}
        if t.sort_col is not None:
            state["sort"], state["reverse"] = t.columns[t.sort_col].key, t.sort_reverse
        return state

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave (unknown columns and bad filters are ignored)."""
        t = self.table
        cols = state.get("columns")
        if isinstance(cols, list):
            by_key = {c.key: c for c in self._all_columns}
            keep = [by_key[k] for k in cols if isinstance(k, str) and k in by_key]
            if keep:
                t.columns[:] = keep
                t.col = 0
                self._fix_widths()
        self.show_summary = bool(state.get("summary", self.show_summary))
        key = state.get("sort")
        found = next((i for i, c in enumerate(t.columns) if c.key == key), None)
        if found is not None:
            t.sort_col, t.sort_reverse = found, bool(state.get("reverse"))
            t._refresh()
        q = state.get("query")
        if isinstance(q, str):
            try:
                self.set_query(q)
            except QueryError:
                pass

    # ------------------------------------------------------------ summary
    def summary(self, width: int = 32) -> list[str]:
        """The summary panel's lines for the current column (markup)."""
        col = self.column
        rows = self.shown
        key = (col, id(rows), len(rows), width, self.time_column)
        if self._summary_cache and self._summary_cache[0] == key:
            return self._summary_cache[1]
        out = [f"[bold]{_fmt(col)}[/]  [dim]{len(rows):,} rows[/]", ""]
        stats = numeric_summary(rows, col)
        if stats:
            for name in ("count", "min", "median", "mean", "p95", "max", "sum"):
                v = stats[name]
                text = f"{int(v):,}" if name == "count" or float(v).is_integer() else f"{v:,.3f}".rstrip("0")
                out.append(f"[dim]{name:<7}[/]{text:>{max(1, width - 7)}}")
            out.append("")
        top = top_values(rows, col, 8)
        if top:
            out.append("[bold]most common[/]")
            biggest = top[0][1]
            room = max(4, width - 16)
            for v, n in top:
                label = truncate(_fmt(v) if not hasattr(v, "isoformat") else v.isoformat(sep=" "), room)
                pct = 100 * n / max(1, len(rows))
                bar = "█" * max(1, round(6 * n / biggest))
                out.append(f"{label}{' ' * (room - display_width(label))} [#ffb36b]{bar:<6}[/] {pct:3.0f}%")
            distinct = len({r.get(col) for r in rows[:100_000]})
            out.append(f"[dim]{distinct:,} different value{'s' if distinct != 1 else ''}[/]")
        else:
            out.append("[dim]no values[/]")
        if self.time_column:
            per = per_interval(rows, self.time_column, 60)
            if per:
                counts = [n for _, n in per][-width:]
                hi = max(counts) or 1
                spark = "".join(_SPARK[min(7, int(7 * n / hi))] if n else " " for n in counts)
                out += ["", "[bold]per minute[/]", f"[#ffb36b]{spark}[/]",
                        f"[dim]peak {max(n for _, n in per):,} · {len(per):,} min[/]"]
        self._summary_cache = (key, out)
        return out

    # ------------------------------------------------------------ input
    def _typed(self, text: str) -> None:
        try:
            self.set_query(text)
        except QueryError as e:
            self.error = e.message

    def edit(self) -> None:
        """Start editing the filter."""
        self.editing = True
        self._before_edit = self.query
        self.input.value = self.query
        self.input.cursor = len(self.query)
        self.input.focused = True

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if self.editing and isinstance(ev, Key):
            if ev == "enter":
                if self.error:                       # stay here until it's fixed (or esc)
                    return True
                self.editing = False
                if self.input.value.strip() and self.input.value.strip() not in self.input.history:
                    self.input.history.append(self.input.value.strip())
                return True
            if ev == "escape":
                self.editing = False
                self.set_query(self._before_edit)
                return True
            self.input.handle(ev)
            return True
        if isinstance(ev, Mouse):
            return self.table.handle(ev)
        if not isinstance(ev, Key) or not self.focused:
            return False
        self.table.focused = True
        if ev == "/":
            self.edit()
        elif ev == "=":
            self.narrow()
        elif ev == "-":
            self.narrow(exclude=True)
        elif ev == "i":
            self.show_summary = not self.show_summary
        elif ev == "x":
            self.hide_column()
        elif ev == "X":
            self.show_all_columns()
        elif ev == "y" and self.app is not None:
            self.copy_row()
        elif ev == "e" and self.app is not None:
            self.ask_export()
        elif ev == "backspace" and self.query:
            self.set_query("")
        else:
            return self.table.handle(ev)
        return True

    # ------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width, s.height
        if H < 3:
            self.table.draw(s)
            return
        total, shown = len(self.rows), len(self.shown)
        head = f"{shown:,} of {total:,} rows" if self.query else f"{total:,} rows"
        if self.title:
            head = f"{self.title} · {head}"
        if self.format is not None:
            head += f" · {self.format.name}"
            if self.unparsed:
                head += f" · {self.unparsed:,} lines didn't fit"
        x = s.text(0, 0, truncate(head, W), th.title)
        if self.query and not self.editing:
            s.text(x, 0, truncate(f"  {self.query}", max(0, W - x)), th.accent)
        body_h = H - 2
        side = self.SUMMARY_WIDTH if self.show_summary and W >= self.SUMMARY_WIDTH + 30 else 0
        self.table.focused = self.focused and not self.editing
        self.table.draw(s.sub(0, 1, W - side, body_h))
        if side:
            panel = s.sub(W - side, 1, side, body_h)
            panel.vline(0, 0, body_h, "│", th.border)
            inner = panel.sub(2, 0, side - 3, body_h)
            for y, line in enumerate(self.summary(side - 3)[:body_h]):
                inner.markup(0, y, line)
        y = H - 1
        if self.editing:
            x = s.text(0, y, "filter ", th.accent)
            self.input.draw(s.sub(x, y, max(1, W - x), 1))
            if self.error:
                msg = f" ⚠ {self.error}"
                ex = max(x + display_width(self.input.value) + 2, W - display_width(msg))
                if ex < W:
                    s.text(ex, y, truncate(msg, W - ex), th.bad)
        elif self.error:
            s.text(0, y, truncate(f"⚠ {self.error}", W), th.bad)
        else:
            hints = [("/", "filter"), ("=", "only this"), ("-", "not this"), ("i", "summary"), ("x", "hide col")]
            if self.app is not None:
                hints += [("y", "copy row"), ("e", "export")]
            key_hints(s, y, hints)


# ======================================================================== diffs
_OLD, _NEW = "#ff8a7a", "#8fd694"


class DiffView(Widget):
    """Two texts compared: side by side when there's room, one above the other otherwise.

    Accepts strings, lists of lines, or JSON-like data (compared as indented JSON with sorted
    keys). Changed characters inside a line are highlighted.

    Keys: ↑↓ pgup pgdn home end scroll, ←→ scroll sideways for long lines, ``n``/``N``
    next/previous change, ``s`` side by side or not, ``a`` show all lines or only those near changes, ``w`` ignore changes in spacing.

    :param mode: ``"auto"`` (side by side when at least 100 columns wide), ``"split"`` or ``"unified"``
    :param context: unchanged lines kept around each change
    """
    can_focus = True

    def __init__(self, old: Any, new: Any, *, old_name: str = "old", new_name: str = "new",
                 mode: str = "auto", context: int = 3):
        super().__init__()
        if mode not in ("auto", "split", "unified"):
            raise HearthValueError(f"mode must be auto, split or unified, got {mode!r}", value=mode)
        self.old, self.new = old, new
        self.old_name, self.new_name = old_name, new_name
        self.mode = mode
        self.context = context
        self.show_all = False
        self.ignore_space = False
        self.top = 0
        self.left = 0
        self._height = 1
        self._split = False
        self.hunks: list[Hunk] = []
        self.recompute()

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: the view options."""
        return {"mode": self.mode, "show_all": self.show_all, "ignore_space": self.ignore_space}

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave."""
        if state.get("mode") in ("auto", "split", "unified"):
            self.mode = state["mode"]
        self.show_all = bool(state.get("show_all", self.show_all))
        self.ignore_space = bool(state.get("ignore_space", self.ignore_space))
        self.recompute()

    def recompute(self) -> None:
        """Work the diff out again (after changing ``old``, ``new`` or the options)."""
        self.hunks = diff_lines(self.old, self.new, -1 if self.show_all else self.context, self.ignore_space)
        self._rows_for: tuple | None = None
        self.top = 0

    def set_texts(self, old: Any, new: Any) -> None:
        """Compare two new texts."""
        self.old, self.new = old, new
        self.recompute()

    @property
    def counts(self) -> tuple[int, int]:
        """``(lines removed, lines added)``."""
        rem = sum(1 for h in self.hunks for ln in h.lines if ln.kind == "-")
        add = sum(1 for h in self.hunks for ln in h.lines if ln.kind == "+")
        return rem, add

    # ------------------------------------------------------------ rows
    def rows(self, split: bool) -> list[tuple]:
        """What's drawn, one entry per screen row: ``("hunk", Hunk)``, ``("line", DiffLine)``
        or ``("pair", left DiffLine | None, right DiffLine | None)``."""
        key = (split, id(self.hunks))
        if self._rows_for and self._rows_for[0] == key:
            return self._rows_for[1]
        out: list[tuple] = []
        for h in self.hunks:
            if not (self.show_all and len(self.hunks) == 1):
                out.append(("hunk", h))
            if not split:
                out += [("line", ln) for ln in h.lines]
                continue
            i = 0
            lines = h.lines
            while i < len(lines):
                ln = lines[i]
                if ln.kind == " ":
                    out.append(("pair", ln, ln))
                    i += 1
                    continue
                olds: list[DiffLine] = []
                news: list[DiffLine] = []
                while i < len(lines) and lines[i].kind == "-":
                    olds.append(lines[i])
                    i += 1
                while i < len(lines) and lines[i].kind == "+":
                    news.append(lines[i])
                    i += 1
                for k in range(max(len(olds), len(news))):
                    out.append(("pair", olds[k] if k < len(olds) else None, news[k] if k < len(news) else None))
        self._rows_for = (key, out)
        return out

    def _change_rows(self, split: bool) -> list[int]:
        rows = self.rows(split)
        starts = []
        prev_changed = False
        for i, r in enumerate(rows):
            changed = (r[0] == "line" and r[1].kind != " ") or (r[0] == "pair" and (r[1] is not r[2]))
            if changed and not prev_changed:
                starts.append(i)
            prev_changed = changed
        return starts

    def next_change(self, backwards: bool = False) -> bool:
        """Scroll so the next (or previous) change is near the top."""
        starts = self._change_rows(self._split)
        margin = 2
        if backwards:
            before = [i for i in starts if i - margin < self.top]
            if not before:
                return False
            self.top = max(0, before[-1] - margin)
        else:
            after = [i for i in starts if i - margin > self.top]
            if not after:
                return False
            self.top = max(0, after[0] - margin)
        return True

    def scroll(self, n: int) -> None:
        """Scroll by ``n`` rows."""
        last = max(0, len(self.rows(self._split)) - self._height)
        self.top = max(0, min(last, self.top + n))

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None:
            if ev.action in ("scroll_up", "scroll_down"):
                self.scroll(-3 if ev.action == "scroll_up" else 3)
                return True
            return False
        if not isinstance(ev, Key) or not self.focused:
            return False
        page = max(1, self._height - 1)
        if ev in ("up", "k"):
            self.scroll(-1)
        elif ev in ("down", "j"):
            self.scroll(1)
        elif ev == "pageup":
            self.scroll(-page)
        elif ev in ("pagedown", "space"):
            self.scroll(page)
        elif ev == "home":
            self.top = 0
        elif ev == "end":
            self.scroll(10**9)
        elif ev in ("left", "h"):
            self.left = max(0, self.left - 8)
        elif ev in ("right", "l"):
            self.left += 8
        elif ev == "n":
            self.next_change()
        elif ev == "N":
            self.next_change(backwards=True)
        elif ev == "s":
            self.mode = "unified" if self._split else "split"
            self.top = 0
        elif ev == "a":
            self.show_all = not self.show_all
            self.recompute()
        elif ev == "w":
            self.ignore_space = not self.ignore_space
            self.recompute()
        else:
            return False
        return True

    # ------------------------------------------------------------ draw
    def _line(self, s: Surface, x: int, y: int, w: int, ln: DiffLine | None, side: str, gutter: int) -> None:
        th = T()
        if ln is None:
            s.text(x, y, " " * w, th.muted)
            return
        no = ln.old if side == "old" else ln.new
        if side == "both":
            no = ln.new if ln.kind != "-" else ln.old
        num = "" if no is None else str(no)
        s.text(x, y, num.rjust(gutter - 1) + " ", th.muted)
        x += gutter
        w -= gutter
        if w <= 1:
            return
        mark = {"-": "-", "+": "+", " ": " "}[ln.kind]
        colour = {"-": Style.parse(_OLD), "+": Style.parse(_NEW), " ": th.text}[ln.kind]
        s.text(x, y, mark, colour)
        text = ln.text.expandtabs(4)
        cut = self.left
        shown = truncate(text[cut:], w - 1)
        s.text(x + 1, y, shown, colour)
        if ln.spans and ln.text == text:
            strong = colour + Style.parse("reverse")
            for a, b in ln.spans:
                a, b = max(0, a - cut), b - cut
                if b <= 0:
                    continue
                if a >= len(shown):
                    break
                piece = shown[a:min(b, len(shown))]
                s.text(x + 1 + display_width(shown[:a]), y, piece, strong)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width, s.height
        split = self.mode == "split" or (self.mode == "auto" and W >= 100)
        self._split = split
        rem, add = self.counts
        head = f"{self.old_name} → {self.new_name}"
        x = s.text(0, 0, truncate(head, W), th.title)
        if not self.hunks:
            s.text(x, 0, truncate("  no differences", max(0, W - x)), th.muted)
            return
        x = s.text(x, 0, f"  -{rem}", Style.parse(_OLD))
        s.text(x, 0, f" +{add}", Style.parse(_NEW))
        body = s.sub(0, 1, W, H - 1)
        bh = body.height
        self._height = bh
        rows = self.rows(split)
        self.top = max(0, min(self.top, max(0, len(rows) - bh)))
        last_line = max([ln.old or 0 for h in self.hunks for ln in h.lines] +
                        [ln.new or 0 for h in self.hunks for ln in h.lines] + [1])
        gutter = len(str(last_line)) + 1
        bw = W - 1
        half = (bw - 1) // 2
        for y in range(bh):
            k = self.top + y
            if k >= len(rows):
                break
            r = rows[k]
            if r[0] == "hunk":
                body.text(0, y, truncate(r[1].header, bw), th.info)
            elif r[0] == "line":
                self._line(body, 0, y, bw, r[1], "both", gutter)
            else:
                self._line(body, 0, y, half, r[1], "old", gutter)
                body.text(half, y, "│", th.border)
                self._line(body, half + 1, y, bw - half - 1, r[2], "new", gutter)
        scrollbar(body, W - 1, 0, bh, self.top, bh, len(rows))
