"""Viewers for real data: tables from CSV and JSON, a JSON explorer, a log viewer that can
follow a growing file, and a hex viewer.

Each copes with large inputs: the table only draws what's on screen, the JSON explorer opens
big lists a few hundred items at a time, the log viewer keeps a bounded number of lines, and
the hex viewer reads a file a page at a time instead of loading it.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import threading
import re
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from ...errors import HearthTypeError, HearthValueError, StorageError
from ..buffer import Surface
from ..color import Style
from ..keys import Key, Mouse
from ..markup import escape
from ..width import display_width, truncate
from .basic import T, Widget, scrollbar
from .data import Column, Table, Tree, TreeNode

__all__ = ["read_csv", "read_records", "columns_for", "table_for", "JsonView", "json_tree", "LogViewer", "LogHandler",
           "follow_file", "FileFollower", "HexView", "LEVELS"]


# ======================================================================== tables
def _number(text: str) -> int | float | None:
    t = text.strip().replace("_", "")
    if not t or t.lower() in ("nan", "inf", "-inf", "infinity"):
        return None
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        return None


def read_csv(source: "str | os.PathLike[str] | io.TextIOBase", *, delimiter: str | None = None,
             header: bool | None = None, limit: int | None = None) -> tuple[list[str], list[dict[str, Any]]]:
    """Read CSV (or TSV) into ``(column names, rows as dicts)``.

    :param source: a path, an open text file, or CSV text itself (anything with a newline)
    :param delimiter: worked out from the first lines if not given (comma, tab, ``;`` or ``|``)
    :param header: whether the first line names the columns (worked out if not given)
    :param limit: read at most this many rows
    :raises StorageError: if a path can't be read

    Columns where every value is a number are converted to numbers, so they sort as numbers.
    """
    if isinstance(source, io.TextIOBase) or hasattr(source, "read"):
        text = source.read()                                       # type: ignore[union-attr]
    elif isinstance(source, str) and ("\n" in source or "," in source and not os.path.exists(source)):
        text = source
    else:
        try:
            text = Path(source).read_text("utf-8-sig", errors="replace")
        except OSError as e:
            raise StorageError(f"couldn't read {source}", cause=e, hint=str(e)) from e
    sample = text[:16384]
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error:
            delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
    if header is None:                         # a first row with no numbers in it names the columns
        first = next(csv.reader(io.StringIO(sample), delimiter=delimiter), [])
        header = bool(first) and not any(_number(v) is not None for v in first)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    raw: list[list[str]] = []
    names: list[str] = []
    for i, rec in enumerate(reader):
        if i == 0 and header:
            names = [n.strip() or f"column {j + 1}" for j, n in enumerate(rec)]
            continue
        if not rec:
            continue
        raw.append(rec)
        if limit is not None and len(raw) >= limit:
            break
    width = max([len(names)] + [len(r) for r in raw[:1000]] + [0])
    names = _unique(names + [f"column {j + 1}" for j in range(len(names), width)])
    numeric = [all(_number(r[j]) is not None for r in raw if j < len(r) and r[j].strip()) and
               any(j < len(r) and r[j].strip() for r in raw) for j in range(width)]
    rows = []
    for r in raw:
        row: dict[str, Any] = {}
        for j, name in enumerate(names):
            v = r[j] if j < len(r) else ""
            row[name] = (_number(v) if v.strip() else None) if numeric[j] else v
        rows.append(row)
    return names, rows


def _unique(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for n in names:
        if n in seen:
            seen[n] += 1
            n = f"{n} ({seen[n]})"
        else:
            seen[n] = 1
        out.append(n)
    return out


def read_records(data: Any) -> tuple[list[str], list[dict[str, Any]]]:
    """Turn JSON-like data into ``(column names, rows)``.

    Accepts a list of objects (the usual shape), an object of equal-length lists (columns), an
    object whose values are objects (one row per key, with a ``key`` column), or a list of plain
    values. Nested values are shown as compact JSON.

    :raises HearthTypeError: for data that isn't table-shaped (say, a single number)
    """
    if isinstance(data, dict) and data and all(isinstance(v, list) for v in data.values()):
        n = max(len(v) for v in data.values())
        data = [{k: (v[i] if i < len(v) else None) for k, v in data.items()} for i in range(n)]
    elif isinstance(data, dict) and data and all(isinstance(v, dict) for v in data.values()):
        data = [{"key": k, **v} for k, v in data.items()]
    if not isinstance(data, list):
        raise HearthTypeError("this data isn't a list of rows", hint="a table needs a list of objects")
    if data and not any(isinstance(r, dict) for r in data):
        return ["value"], [{"value": _cell(r)} for r in data]
    names: list[str] = []
    for r in data[:5000]:
        if isinstance(r, dict):
            for k in r:
                if str(k) not in names:
                    names.append(str(k))
    rows = []
    for r in data:
        if isinstance(r, dict):
            rows.append({n: _cell(r.get(n)) for n in names})
        else:
            rows.append({n: (_cell(r) if i == 0 else None) for i, n in enumerate(names)})
    return names, rows


def _cell(v: Any) -> Any:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(", ", ": "))
    return v


def columns_for(names: Sequence[str], rows: Sequence[dict[str, Any]], sample: int = 1000,
                max_width: int = 40) -> list[Column]:
    """Columns sized to their contents (from the first ``sample`` rows); numbers are right-aligned,
    and the last column takes whatever room is left."""
    cols = []
    for i, n in enumerate(names):
        vals = [r.get(n) for r in rows[:sample]]
        numeric = bool(vals) and all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool))
                                     for v in vals) and any(v is not None for v in vals)
        longest = max([display_width(str(n)) + 2] + [display_width(_fmt(v)) for v in vals])   # +2: the sort arrow
        width: Any = min(max_width, max(3, longest)) if i < len(names) - 1 else None
        cols.append(Column(n, str(n), width=width, align="right" if numeric else "left", fmt=_fmt))
    return cols


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if v and abs(v) < 1e-4 and abs(v) >= 1e-9:             # 0.00001, not 1e-05
            return f"{v:.9f}".rstrip("0")
        return f"{v:g}" if abs(v) < 1e15 else repr(v)
    return escape(str(v)).replace("\n", "⏎")


def table_for(source: Any, **kw: Any) -> Table:
    """A ready :class:`Table` for CSV text or a path (``.csv``, ``.tsv``), a JSON path, or data
    already loaded (anything :func:`read_records` takes). Extra keywords go to :class:`Table`."""
    if isinstance(source, (str, os.PathLike)) and not (isinstance(source, str) and "\n" in source):
        p = Path(source)
        if p.suffix.lower() in (".json", ".jsonl", ".ndjson"):
            names, rows = read_records(load_json(p))
        else:
            names, rows = read_csv(p)
    elif isinstance(source, str):
        names, rows = read_csv(source)
    else:
        names, rows = read_records(source)
    return Table(columns_for(names, rows) or [Column("value")], rows, **kw)


def load_json(path: "str | os.PathLike[str]") -> Any:
    """Read a JSON file, or JSON Lines (one value per line, read as a list).

    :raises StorageError: if it can't be read or isn't JSON
    """
    p = Path(path)
    try:
        text = p.read_text("utf-8-sig")
    except OSError as e:
        raise StorageError(f"couldn't read {p}", cause=e, hint=str(e)) from e
    try:
        return json.loads(text)
    except ValueError as first:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        try:
            return [json.loads(ln) for ln in lines]
        except ValueError:
            raise StorageError(f"{p.name} isn't JSON", cause=first, hint=str(first)) from first


# ======================================================================== JSON
CHUNK = 200       # a big list or object opens this many items at a time


def _preview(v: Any, room: int = 40) -> str:
    if isinstance(v, dict):
        return f"[dim]{{{len(v)} key{'' if len(v) == 1 else 's'}}}[/]"
    if isinstance(v, list):
        return f"[dim][{len(v)} item{'' if len(v) == 1 else 's'}][/]"
    if isinstance(v, str):
        s = v if len(v) <= room else v[: room - 1] + "…"
        return f"[#9fd08a]{escape(json.dumps(s, ensure_ascii=False))}[/]"
    if isinstance(v, bool) or v is None:
        return f"[#d08ac0]{json.dumps(v)}[/]"
    return f"[#6fb8ff]{escape(json.dumps(v))}[/]"


def _key_label(key: Any) -> str:
    return f"[#9a8f85]{key}[/]" if isinstance(key, int) else f"[#ffb36b]{escape(str(key))}[/]"


def _path(parent: str, key: Any) -> str:
    if isinstance(key, int):
        return f"{parent}[{key}]"
    k = str(key)
    return f"{parent}.{k}" if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k) else f"{parent}[{json.dumps(k)}]"


def _children(value: Any, path: str, start: int = 0) -> list[TreeNode]:
    items = list(enumerate(value)) if isinstance(value, list) else list(value.items())
    nodes = []
    end = min(len(items), start + CHUNK)
    for key, v in items[start:end]:
        nodes.append(_node(key, v, _path(path, key)))
    if end < len(items):
        rest = len(items) - end
        nodes.append(TreeNode(f"[dim]… {rest} more (enter to show)[/]",
                              data={"more": True, "value": value, "path": path, "start": end}))
    return nodes


def _node(key: Any, value: Any, path: str) -> TreeNode:
    label = f"{_key_label(key)}: {_preview(value)}" if key is not None else _preview(value)
    node = TreeNode(label, data={"value": value, "path": path, "key": key})
    if isinstance(value, (dict, list)) and value:
        node.loader = lambda n, v=value, p=path: _children(v, p)
    return node


def json_tree(data: Any, name: str = "$") -> TreeNode:
    """A :class:`TreeNode` for any JSON-like value; containers open lazily."""
    root = _node(None, data, name)
    root.label = f"[bold]{escape(name)}[/] {_preview(data)}"
    return root


class JsonView(Tree):
    """Explore JSON: objects and lists open as you go (big ones a few hundred items at a time),
    values are coloured by type, and :attr:`path` gives the selected value's path
    (``$.users[3].name``). ``/`` searches keys and values from the selection on."""

    def __init__(self, data: Any, name: str = "$", on_select: Callable[[TreeNode], Any] | None = None):
        root = json_tree(data, name)
        super().__init__(root, on_select=on_select, show_root=True)
        root.expand()
        self.data = data
        self.query = ""

    @property
    def path(self) -> str:
        """The selected value's path (``$`` for the whole document)."""
        node = self.current
        return node.data.get("path", "$") if node is not None and isinstance(node.data, dict) else "$"

    @property
    def value(self) -> Any:
        """The selected value."""
        node = self.current
        return node.data.get("value") if node is not None and isinstance(node.data, dict) else None

    def _activate(self, node: TreeNode) -> None:
        if isinstance(node.data, dict) and node.data.get("more"):
            self._show_more(node)
            return
        super()._activate(node)

    def _show_more(self, node: TreeNode) -> None:
        parent = self._parent_of(node)
        if parent is None:
            return
        d = node.data
        i = parent.children.index(node)
        parent.children[i:i + 1] = _children(d["value"], d["path"], d["start"])

    def _parent_of(self, target: TreeNode) -> TreeNode | None:
        for n, _ in self.root.walk():
            if target in n.children:
                return n
        return None

    def find(self, text: str) -> bool:
        """Select the next value whose key or text contains ``text`` (opening what's needed);
        False if there's none after the selection."""
        self.query = text
        needle = text.lower()
        if not needle:
            return False
        order: list[tuple[str, Any]] = []

        def walk(v: Any, path: str) -> None:
            if isinstance(v, (dict, list)):
                for k, child in (v.items() if isinstance(v, dict) else enumerate(v)):
                    p = _path(path, k)
                    order.append((p, (k, child)))
                    walk(child, p)
        walk(self.data, self.root.data["path"])
        here = self.path
        paths = [p for p, _ in order]
        start = paths.index(here) + 1 if here in paths else 0
        for p, (k, v) in order[start:] + order[:start]:
            shown = v if not isinstance(v, (dict, list)) else ""
            if needle in str(k).lower() or (shown != "" and needle in json.dumps(shown, ensure_ascii=False).lower()):
                return self.reveal(p)
        return False

    def reveal(self, path: str) -> bool:
        """Open the tree down to ``path`` and select it."""
        node = self.root
        node.expand()
        while True:
            if node.data.get("path") == path:
                break
            nxt = None
            for child in list(node.children):
                cp = child.data.get("path") if isinstance(child.data, dict) else None
                if isinstance(child.data, dict) and child.data.get("more"):
                    self._show_more(child)
                    return self.reveal(path)
                if cp is not None and (path == cp or path.startswith(cp + ".") or path.startswith(cp + "[")):
                    nxt = child
                    break
            if nxt is None:
                return False
            node = nxt
            if node.data.get("path") != path:
                node.expand()
        vis = self.visible()
        for i, (n, _, _) in enumerate(vis):
            if n is node:
                self.index = i
                return True
        return False


# ======================================================================== logs
#: Log levels, the words that mark them, and their colours.
LEVELS: list[tuple[str, re.Pattern[str], str]] = [
    ("error", re.compile(r"\b(ERROR|ERR|FATAL|CRITICAL|CRIT|PANIC|EMERG|ALERT)\b|\bTraceback\b", re.I), "#ff5a4a"),
    ("warn", re.compile(r"\b(WARN|WARNING)\b", re.I), "#ffb36b"),
    ("info", re.compile(r"\b(INFO|NOTICE)\b", re.I), "#e8e0d4"),
    ("debug", re.compile(r"\b(DEBUG|TRACE|VERBOSE)\b", re.I), "#8a8178"),
]
_RANK = {"debug": 0, "info": 1, "warn": 2, "error": 3}
STDERR_COLOUR = "#ff9a8a"


def level_of(line: str) -> str | None:
    """``"error"``, ``"warn"``, ``"info"``, ``"debug"`` or ``None`` for a log line."""
    for name, pat, _ in LEVELS:
        if pat.search(line[:200]):
            return name
    return None


class LogViewer(Widget):
    """A log: lines coloured by level, a filter, a minimum level, search, and follow mode.

    While following, new lines keep the view at the bottom; scrolling up stops following, and
    ``end`` (or ``f``) starts again. Keys: ↑↓ pgup pgdn home end scroll, ``f`` follow, ``w`` wrap,
    ``n``/``N`` next/previous search match. Use :meth:`follow` to tail a file.

    :param max_lines: how many lines to keep (the oldest go first)
    """
    can_focus = True

    def __init__(self, max_lines: int = 100_000):
        super().__init__()
        if max_lines < 1:
            raise HearthValueError("max_lines must be at least 1", value=max_lines)
        self.lines: deque[tuple[str, str | None, str | None]] = deque(maxlen=max_lines)   # text, level, stream
        self.following = True
        self.wrap = False
        self.filter_text = ""
        self.min_level: str | None = None
        self.search = ""
        self.top = 0                   # first shown line, as an index into the filtered lines
        self._shown: list[int] | None = None
        self._shown_for: tuple = ()
        self._dropped = 0              # lines dropped off the front so far
        self._height = 1
        self.follower: FileFollower | None = None

    # ---------------------------------------------------------------- data
    def add(self, text: str, stream: str | None = None) -> None:
        """Add one or more lines (split on newlines). ``stream="err"`` marks a program's error
        output, which is shown in red unless the line has a level of its own."""
        for line in str(text).split("\n"):
            line = line.rstrip("\r")
            if len(self.lines) == self.lines.maxlen:
                self._dropped += 1
            self.lines.append((line, level_of(line), stream))
        self._shown = None

    def add_lines(self, lines: Iterable[str], stream: str | None = None) -> None:
        """Add many lines."""
        for line in lines:
            self.add(line, stream)

    def clear(self) -> None:
        """Remove every line."""
        self.lines.clear()
        self.top = 0
        self._shown = None

    def set_filter(self, text: str = "", min_level: str | None = None) -> None:
        """Show only lines containing ``text`` (case-insensitive) at ``min_level`` or above."""
        if min_level is not None and min_level not in _RANK:
            raise HearthValueError(f"min_level must be one of {list(_RANK)}, got {min_level!r}", value=min_level)
        self.filter_text, self.min_level = text, min_level
        self._shown = None
        self.top = 0

    def shown(self) -> list[int]:
        """Indexes (into :attr:`lines`) of the lines that pass the filter."""
        key = (self.filter_text, self.min_level, len(self.lines), self._dropped)
        if self._shown is not None and self._shown_for == key:
            return self._shown
        needle = self.filter_text.lower()
        rank = _RANK.get(self.min_level or "", -1)
        out = []
        for i, (line, lvl, _) in enumerate(self.lines):
            if needle and needle not in line.lower():
                continue
            if rank >= 0 and (lvl is None or _RANK[lvl] < rank):
                continue
            out.append(i)
        self._shown, self._shown_for = out, key
        return out

    def counts(self) -> dict[str, int]:
        """How many lines of each level there are."""
        c = {"error": 0, "warn": 0, "info": 0, "debug": 0}
        for _, lvl, _ in self.lines:
            if lvl:
                c[lvl] += 1
        return c

    # ---------------------------------------------------------------- moving
    def scroll(self, n: int) -> None:
        """Scroll by ``n`` lines (up is negative). Scrolling up stops following; scrolling down
        to the newest line starts it again."""
        last = max(0, len(self.shown()) - max(1, self._height))
        if self.following:
            self.top = last
        self.top = max(0, min(last, self.top + n))
        self.following = n >= 0 and self.top >= last

    def to_end(self) -> None:
        """Jump to the newest line and follow."""
        self.following = True
        self.top = max(0, len(self.shown()) - max(1, self._height))

    def find(self, text: str, backwards: bool = False) -> bool:
        """Scroll to the next (or previous) shown line containing ``text``, wrapping round."""
        self.search = text
        needle = text.lower()
        if not needle:
            return False
        idx = self.shown()
        n = len(idx)
        if not n:
            return False
        here = min(self.top, n - 1)
        order = ([(here - d) % n for d in range(1, n + 1)] if backwards else
                 [(here + d) % n for d in range(1, n + 1)])
        for k in order:
            if needle in self.lines[idx[k]][0].lower():
                self.top = k
                self.following = False
                return True
        return False

    def follow(self, app, path: "str | os.PathLike[str]", interval: float = 0.25,
               from_end: bool = True) -> "FileFollower":
        """Tail ``path`` into this viewer (stops any earlier one). See :func:`follow_file`."""
        if self.follower is not None:
            self.follower.stop()
        self.follower = follow_file(app, path, self.add_lines, interval=interval, from_end=from_end,
                                    on_reset=lambda why: self.add(f"--- {why} ---"))
        return self.follower

    def layout_state(self) -> dict[str, Any]:
        """What :class:`~hearthglyph.term.layouts.Layouts` remembers: wrapping, filter and level."""
        return {"wrap": self.wrap, "filter": self.filter_text, "min_level": self.min_level}

    def restore_layout(self, state: dict[str, Any]) -> None:
        """Put back what :meth:`layout_state` gave (bad values are ignored)."""
        self.wrap = bool(state.get("wrap", self.wrap))
        level = state.get("min_level")
        text = state.get("filter")
        self.set_filter(text if isinstance(text, str) else self.filter_text,
                        level if level in _RANK else None)

    def capture_logging(self, app=None, logger: "logging.Logger | str | None" = None,
                        level: "int | str" = logging.INFO, fmt: str | None = None) -> "LogHandler":
        """Show Python ``logging`` records here: from ``logger`` (a name or a Logger; the root
        logger by default) at ``level`` and above. With ``app``, records from any thread arrive
        on the app's thread, and the handler is removed when the app closes. Returns the handler
        (``logger.removeHandler(it)`` to stop)."""
        log = logger if isinstance(logger, logging.Logger) else logging.getLogger(logger)
        handler = LogHandler(self, app, fmt=fmt)
        handler.setLevel(level)
        log.addHandler(handler)
        if isinstance(level, str):
            level = logging.getLevelName(level.upper())
        if isinstance(level, int) and (log.level == logging.NOTSET or log.level > level):
            log.setLevel(level)
        if app is not None:
            app.on_close(lambda: log.removeHandler(handler))
        return handler

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None:
            if ev.action == "scroll_up":
                self.scroll(-3)
                return True
            if ev.action == "scroll_down":
                self.scroll(3)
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
        elif ev == "pagedown":
            self.scroll(page)
        elif ev == "home":
            self.following = False
            self.top = 0
        elif ev in ("end", "f"):
            self.to_end()
        elif ev == "w":
            self.wrap = not self.wrap
        elif ev == "n":
            self.find(self.search)
        elif ev == "N":
            self.find(self.search, backwards=True)
        else:
            return False
        return True

    # ---------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        idx = self.shown()
        H = s.height
        self._height = H
        if self.following:
            self.top = max(0, len(idx) - H)
        self.top = max(0, min(self.top, max(0, len(idx) - 1)))
        if not idx:
            s.text(1, 0, "no lines" if not self.lines else "no lines match", th.muted)
            return
        colours = {name: c for name, _, c in LEVELS}
        needle = self.search.lower()
        y, k = 0, self.top
        W = s.width - 1
        while y < H and k < len(idx):
            line, lvl, stream = self.lines[idx[k]]
            st = Style.parse(colours[lvl]) if lvl else (Style.parse(STDERR_COLOUR) if stream == "err" else th.text)
            pieces = [line[i:i + W] for i in range(0, max(1, len(line)), W)] if self.wrap else [line]
            for piece in pieces:
                if y >= H:
                    break
                shown = truncate(piece.expandtabs(4), W)
                s.text(0, y, shown, st)
                if needle:
                    low = shown.lower()
                    at = low.find(needle)
                    while at >= 0:
                        s.text(display_width(shown[:at]), y, shown[at:at + len(needle)], th.highlight)
                        at = low.find(needle, at + len(needle))
                y += 1
            k += 1
        scrollbar(s, s.width - 1, 0, H, self.top, H, len(idx))


class LogHandler(logging.Handler):
    """A ``logging`` handler that adds records to a :class:`LogViewer` (see
    :meth:`LogViewer.capture_logging`). Tracebacks are included, a line each.

    :param app: if given, records are handed over on the app's thread, so logging from worker
        threads is safe
    :param fmt: a ``logging`` format string (time, level, logger name and message by default)
    """
    FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"

    def __init__(self, viewer: LogViewer, app=None, fmt: str | None = None):
        super().__init__()
        self.viewer = viewer
        self.app = app
        self.setFormatter(logging.Formatter(fmt or self.FORMAT, "%H:%M:%S"))
        self._thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
        except Exception:                          # noqa: BLE001 - logging's own convention
            self.handleError(record)
            return
        stream = "err" if record.levelno >= logging.ERROR else None
        if self.app is not None and threading.get_ident() != self._thread:
            self.app.call_soon(self.viewer.add, text, stream)
        else:
            self.viewer.add(text, stream)


class FileFollower:
    """Watches a file and hands new lines to a callback (made by :func:`follow_file`)."""

    def __init__(self, app, path: Path, on_lines: Callable[[list[str]], Any], interval: float, from_end: bool,
                 on_reset: Callable[[str], Any] | None):
        self.path = path
        self.on_lines = on_lines
        self.on_reset = on_reset
        self.pos = 0
        self.ident: tuple[int, int] | None = None
        self.partial = ""
        self.error: str | None = None
        self.stopped = False
        try:
            st = path.stat()
            self.ident = (st.st_dev, st.st_ino)
            if from_end:
                self.pos = st.st_size
        except OSError as e:
            self.error = str(e)
        self.timer = app.every(interval, self.poll, delay=0.0)

    def poll(self) -> int:
        """Read whatever was added since last time; returns how many lines arrived."""
        if self.stopped:
            return 0
        try:
            st = self.path.stat()
        except OSError as e:
            if self.error is None and self.on_reset:
                self.on_reset(f"{self.path.name} is gone ({e.strerror or e})")
            self.error = str(e)
            return 0
        ident = (st.st_dev, st.st_ino)
        if self.error is not None:                     # it came back
            self.error = None
            self.pos, self.partial, self.ident = 0, "", ident
            if self.on_reset:
                self.on_reset(f"{self.path.name} is back")
        elif self.ident is not None and ident != self.ident:
            self.pos, self.partial, self.ident = 0, "", ident     # rotated: a new file took its name
            if self.on_reset:
                self.on_reset(f"{self.path.name} was replaced")
        elif st.st_size < self.pos:
            self.pos, self.partial = 0, ""                        # truncated
            if self.on_reset:
                self.on_reset(f"{self.path.name} was truncated")
        self.ident = ident
        if st.st_size == self.pos:
            return 0
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                chunk = f.read(4 << 20)                           # at most 4 MiB per poll
                self.pos = f.tell()
        except OSError as e:
            self.error = str(e)
            return 0
        text = self.partial + chunk.decode("utf-8", errors="replace")
        lines = text.split("\n")
        self.partial = lines.pop()                                # the unfinished last line waits
        lines = [ln.rstrip("\r") for ln in lines]
        if lines:
            self.on_lines(lines)
        return len(lines)

    def stop(self) -> None:
        """Stop watching."""
        self.stopped = True
        try:
            self.timer.cancel()
        except Exception:
            pass


def follow_file(app, path: "str | os.PathLike[str]", on_lines: Callable[[list[str]], Any], *,
                interval: float = 0.25, from_end: bool = True,
                on_reset: Callable[[str], Any] | None = None) -> FileFollower:
    """Like ``tail -f``: call ``on_lines(lines)`` on the app's thread as lines are added to
    ``path``. Copes with the file being truncated, replaced (log rotation), deleted and
    recreated, and with a last line that hasn't been finished yet. ``on_reset(why)`` hears
    about those changes. ``from_end=False`` reads the whole file first."""
    return FileFollower(app, Path(path), on_lines, interval, from_end, on_reset)


# ======================================================================== hex
class HexView(Widget):
    """Bytes as offset, hex and text columns. Takes ``bytes`` or a file path; a file is read a
    page at a time, so any size works.

    Keys: ↑↓ pgup pgdn home end scroll, ←→ move the cursor a byte; :meth:`goto` jumps to an
    offset and :meth:`find` searches for bytes or text.
    """
    can_focus = True
    PAGE = 64 * 1024

    def __init__(self, source: "bytes | bytearray | str | os.PathLike[str]", width: int | None = None):
        super().__init__()
        if isinstance(source, (bytes, bytearray)):
            self._data: bytes | None = bytes(source)
            self.path: Path | None = None
            self.size = len(self._data)
        else:
            self._data = None
            self.path = Path(source)
            try:
                self.size = self.path.stat().st_size
            except OSError as e:
                raise StorageError(f"couldn't open {self.path}", cause=e, hint=str(e)) from e
        if width is not None and width not in (4, 8, 16, 32):
            raise HearthValueError("width must be 4, 8, 16 or 32 bytes", value=width)
        self.fixed_width = width
        self.per_row = width or 16
        self.cursor = 0
        self.top_row = 0
        self._page: tuple[int, bytes] = (-1, b"")
        self._rows = 1

    def read(self, offset: int, n: int) -> bytes:
        """``n`` bytes from ``offset`` (fewer at the end)."""
        if self._data is not None:
            return self._data[offset:offset + n]
        out = b""
        while n > 0 and offset < self.size:
            start = offset - offset % self.PAGE
            if self._page[0] != start:
                try:
                    with self.path.open("rb") as f:          # type: ignore[union-attr]
                        f.seek(start)
                        self._page = (start, f.read(self.PAGE))
                except OSError as e:
                    raise StorageError(f"couldn't read {self.path}", cause=e) from e
            page = self._page[1]
            got = page[offset - start: offset - start + n]
            if not got:
                break
            out += got
            offset += len(got)
            n -= len(got)
        return out

    def goto(self, offset: int) -> None:
        """Put the cursor on ``offset`` (clamped to the data)."""
        self.cursor = max(0, min(max(0, self.size - 1), int(offset)))
        row = self.cursor // self.per_row
        if not self.top_row <= row < self.top_row + self._rows:
            self.top_row = max(0, row - self._rows // 3)

    def find(self, needle: "bytes | str", start: int | None = None) -> int | None:
        """The offset of the next ``needle`` after the cursor (wrapping round), or ``None``.
        Text is searched as UTF-8; ``"de ad be ef"``-style hex works too."""
        if isinstance(needle, str):
            compact = needle.replace(" ", "")
            if compact and len(compact) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", compact) and " " in needle:
                needle = bytes.fromhex(compact)
            else:
                needle = needle.encode("utf-8")
        if not needle:
            return None
        begin = self.cursor + 1 if start is None else start
        for lo, hi in ((begin, self.size), (0, min(begin + len(needle), self.size))):
            pos = lo
            while pos < hi:
                chunk = self.read(pos, self.PAGE + len(needle))
                at = chunk.find(needle)
                if at >= 0 and pos + at < hi:
                    self.goto(pos + at)
                    return pos + at
                pos += self.PAGE
        return None

    def handle(self, ev) -> bool:
        if self.disabled:
            return False
        if isinstance(ev, Mouse) and self._local_mouse(ev) is not None:
            if ev.action in ("scroll_up", "scroll_down"):
                self.top_row = max(0, min(self._last_row(), self.top_row + (-3 if ev.action == "scroll_up" else 3)))
                return True
            return False
        if not isinstance(ev, Key) or not self.focused:
            return False
        moves = {"up": -self.per_row, "k": -self.per_row, "down": self.per_row, "j": self.per_row,
                 "left": -1, "h": -1, "right": 1, "l": 1,
                 "pageup": -self.per_row * max(1, self._rows - 1), "pagedown": self.per_row * max(1, self._rows - 1)}
        if ev in moves:
            self.goto(self.cursor + moves[str(ev)])
        elif ev == "home":
            self.goto(0)
        elif ev == "end":
            self.goto(self.size - 1)
        else:
            return False
        return True

    def _last_row(self) -> int:
        return max(0, (self.size - 1) // self.per_row - self._rows + 1)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width - 1, s.height
        if self.fixed_width is None:                  # as many bytes per row as fit (8 x 2^n)
            per = 16
            for n in (32, 16, 8, 4):
                if 10 + n * 3 + n // 8 + 2 + n <= W:
                    per = n
                    break
            else:
                per = 4
            if per != self.per_row:
                self.per_row = per
                self.top_row = self.cursor // per
        self._rows = H
        row = self.cursor // self.per_row
        if row < self.top_row:
            self.top_row = row
        elif row >= self.top_row + H:
            self.top_row = row - H + 1
        if not self.size:
            s.text(1, 0, "empty", th.muted)
            return
        per = self.per_row
        addr_style, dim_style = th.muted, Style.parse("#5a524a")
        for y in range(H):
            off = (self.top_row + y) * per
            if off >= self.size:
                break
            chunk = self.read(off, per)
            s.text(0, y, f"{off:08x}", addr_style)
            x = 10
            for i, b in enumerate(chunk):
                if i and i % 8 == 0:
                    x += 1
                at = off + i
                st = th.highlight if at == self.cursor and self.focused else (dim_style if b == 0 else th.text)
                s.text(x, y, f"{b:02x}", st)
                x += 3
            x = 10 + per * 3 + per // 8 + 1
            text = "".join(chr(b) if 32 <= b < 127 else "·" for b in chunk)
            for i, ch in enumerate(text):
                at = off + i
                st = th.highlight if at == self.cursor else (th.accent if ch != "·" else dim_style)
                s.text(x + i, y, ch, st)
        scrollbar(s, s.width - 1, 0, H, self.top_row, H, max(1, (self.size + per - 1) // per))

    def describe(self) -> str:
        """The byte under the cursor, in a few ways: ``0x1f0  41 'A'  65  0b01000001``."""
        if not self.size:
            return ""
        b = self.read(self.cursor, 1)[0]
        ch = repr(chr(b)) if 32 <= b < 127 else "·"
        return f"0x{self.cursor:x}  {b:02x} {ch}  {b}  0b{b:08b}"
