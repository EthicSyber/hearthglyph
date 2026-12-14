"""Inline tools for ordinary command-line scripts - no full-screen app needed.

Output helpers (work anywhere; plain text when output isn't a terminal)::

    print_table(rows, columns=["name", "size"], title="Files")
    print_tree(root)
    print_panel("Deployed!", title="Status")
    rule("Section")

Live, in-place rendering below the current output::

    for item in track(items, label="Processing"):
        ...
    with spinner("Connecting…") as sp:
        ...
        sp.label = "Downloading…"

Interactive questions (fall back to plain ``input()`` without a terminal)::

    name  = prompt("Name", validate=required)
    ok    = confirm("Continue?")
    color = choose("Colour", ["ember", "frost", "mono"])
    picks = choose("Toppings", ["cheese", "olives", "basil"], multi=True)
"""
from __future__ import annotations

import sys
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, Sequence, TypeVar

from ..errors import (CancelledError, HearthTypeError, HearthValueError, NotATerminalError, ValidationError,
                      translate)
from . import ansi
from .theme import current as _current_theme
from .buffer import CONT, Buffer, Surface
from .color import Style
from .keys import Key
from .layout import Rect
from .markup import length as mlen
from .terminal import Terminal
from .widgets import Column, Menu, MenuItem, ProgressBar, Spinner, Table, TextInput, Tree, TreeNode
from .width import display_width

T = TypeVar("T")


# ------------------------------------------------------------- rendering
def to_ansi(buffer: Buffer, depth: int | None = None, styled: bool = True) -> list[str]:
    """Rows of a Buffer as strings with SGR sequences (or plain text when not styled)."""
    lines = []
    for y in range(buffer.height):
        row = []
        cur: Style | None = None
        last_meaningful = 0
        cells = []
        for x in range(buffer.width):
            ch, st = buffer.get(x, y)
            if ch == CONT:
                continue
            cells.append((ch, st))
            if ch != " " or st.bg is not None or st.attrs:
                last_meaningful = len(cells)
        for ch, st in cells[:last_meaningful]:
            if styled and st != cur:
                row.append(st.sgr(depth if depth is not None else 1 << 24))
                cur = st
            row.append(ch)
        if styled and cur is not None:
            row.append(ansi.RESET)
        lines.append("".join(row))
    return lines


def render(painter: Callable[[Surface], Any], width: int, height: int, term: Terminal | None = None) -> str:
    """Paint into an off-screen buffer and return it as text."""
    if width < 1 or height < 1:
        raise HearthValueError(f"render size must be at least 1×1, got {width}×{height}")
    term = term or _default_term()
    buf = Buffer(width, height)
    painter(Surface(buf))
    return "\n".join(to_ansi(buf, term.depth, term._styling))


_TERM: Terminal | None = None


def _default_term() -> Terminal:
    global _TERM
    if _TERM is None:
        _TERM = Terminal()
    return _TERM


def _out(text: str, file=None, end: str = "\n") -> None:
    f = file or sys.stdout
    f.write(text + end)
    f.flush()


# ------------------------------------------------------------ printers
def print_table(rows: Iterable[Any], columns: Sequence["Column | str"] | None = None, *, title: str | None = None,
                width: int | None = None, border: bool = True, file=None, term: Terminal | None = None) -> None:
    """Print rows (dicts, tuples or objects) as a table sized to fit the terminal."""
    rows = list(rows)
    if columns is None:
        if not rows:
            raise HearthValueError("print_table needs columns when there are no rows")
        first = rows[0]
        if isinstance(first, dict):
            columns = list(first.keys())
        elif isinstance(first, (tuple, list)):
            columns = [Column(i, f"#{i + 1}") for i in range(len(first))]
        else:
            raise HearthTypeError("give columns= for rows that aren't dicts or tuples")
    cols = [c if isinstance(c, Column) else Column(c) for c in columns]
    term = term or _default_term()
    table = Table(cols, rows, zebra=True)
    natural = []
    for c in cols:
        w = display_width(c.title or "") + 2
        for r in rows:
            w = max(w, mlen(table.text(r, c)))
        natural.append(w)
    limit = (width or term.width) - (2 if border else 0) - 1
    total = sum(natural) + len(cols) - 1 + 1
    if total > limit:  # shrink the widest columns first
        while total > limit and max(natural) > 4:
            i = natural.index(max(natural))
            natural[i] -= 1
            total -= 1
    for c, w in zip(cols, natural):
        c.width = w
    inner_w = sum(natural) + len(cols) - 1 + 1
    h = len(rows) + 1
    W, H = inner_w + (2 if border else 0), h + (2 if border else 0)

    def paint(s: Surface) -> None:
        th = _current_theme()
        target = s
        if border:
            inner = s.box(Rect(0, 0, W, H), "rounded", th.border, title=title, title_style=th.title)
            target = s.sub(inner)
        table.draw(target)
    _out(render(paint, W, H, term), file)


def print_tree(root: TreeNode, *, expand: bool = True, file=None, term: Terminal | None = None) -> None:
    """Print a TreeNode hierarchy with guide lines (expanding everything by default)."""
    if not isinstance(root, TreeNode):
        raise HearthTypeError("print_tree needs a TreeNode")
    if expand:
        for node, _ in root.walk():
            if node.has_children:
                node.expand()
    tree = Tree(root)
    vis = tree.visible()
    term = term or _default_term()
    width = min(term.width - 1, max(display_width(n.label) + 3 * d + 6 for n, d, _ in vis))
    _out(render(tree.draw, width, len(vis), term), file)


def print_panel(text: str, title: str | None = None, *, width: int | None = None, style: str | None = None,
                file=None, term: Terminal | None = None) -> None:
    """A bordered box around (markup) text."""
    from .width import wrap
    term = term or _default_term()
    max_w = (width or term.width) - 5
    lines = []
    for para in str(text).split("\n"):
        lines.extend([para] if mlen(para) <= max_w else wrap(para, max_w))
    w = max([mlen(l) for l in lines] + [mlen(title or "") + 2]) + 4
    h = len(lines) + 2

    def paint(s: Surface) -> None:
        th = _current_theme()
        inner = s.box(Rect(0, 0, w, h), "rounded", style or th.border, title=title, title_style=th.title)
        for i, line in enumerate(lines):
            s.markup(inner.x + 1, inner.y + i, line, th.text)
    _out(render(paint, w, h, term), file)


def rule(title: str = "", *, width: int | None = None, file=None, term: Terminal | None = None) -> None:
    """A horizontal line with an optional centred title."""
    term = term or _default_term()
    w = (width or term.width) - 1

    def paint(s: Surface) -> None:
        th = _current_theme()
        s.hline(0, 0, w, "─", th.border)
        if title:
            s.aligned(0, f" {title} ", th.title)
    _out(render(paint, w, 1, term), file)


# ----------------------------------------------------------------- live
class Live:
    """Redraws a small region in place, below whatever was printed before.

    ``update(painter, height)`` repaints; on exit the last frame stays (or is
    erased with ``transient=True``). Without a terminal nothing is drawn."""

    def __init__(self, term: Terminal | None = None, transient: bool = False):
        self.term = term or _default_term()
        self.transient = transient
        self.height = 0
        self.enabled = self.term.is_tty
        self._lock = threading.Lock()

    def __enter__(self) -> "Live":
        if self.enabled:
            self.term.write(ansi.CURSOR_HIDE)
            self.term.flush()
        return self

    def update(self, painter: Callable[[Surface], Any], height: int = 1) -> None:
        """Repaint the region with ``painter(surface)`` at ``height`` rows."""
        if not self.enabled:
            return
        if height < 1:
            raise HearthValueError("live region height must be at least 1")
        with self._lock:
            width = max(1, self.term.width - 1)
            buf = Buffer(width, height)
            painter(Surface(buf))
            lines = to_ansi(buf, self.term.depth, self.term._styling)
            out = [self._home()]
            for i, line in enumerate(lines):
                out.append(ansi.CLEAR_EOL + line + ("\n" if i < len(lines) - 1 else ""))
            extra = self.height - height
            if extra > 0:  # region shrank: wipe the leftover rows, then come back up
                out.append("".join("\n" + ansi.CLEAR_EOL for _ in range(extra)) + ansi.up(extra))
            self.height = height
            self.term.write("".join(out))
            self.term.flush()

    def _home(self) -> str:
        if not self.height:
            return "\r"
        return "\r" + (ansi.up(self.height - 1) if self.height > 1 else "")

    def clear(self) -> None:
        """Erase the region."""
        if not self.enabled or not self.height:
            return
        with self._lock:
            out = [self._home()]
            for i in range(self.height):
                out.append(ansi.CLEAR_EOL + ("\n" if i < self.height - 1 else ""))
            out.append(self._home_after_clear())
            self.term.write("".join(out))
            self.term.flush()
            self.height = 0

    def _home_after_clear(self) -> str:
        return "\r" + (ansi.up(self.height - 1) if self.height > 1 else "")

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self.enabled:
            return
        if self.transient:
            self.clear()
        elif self.height:
            self.term.write("\n")
        self.term.write(ansi.RESET + ansi.CURSOR_SHOW)
        self.term.flush()


def track(iterable: Iterable[T], total: int | None = None, label: str = "", *, transient: bool = False,
          term: Terminal | None = None, refresh: float = 0.08) -> Iterator[T]:
    """Iterate with a live progress bar (rate and ETA). Silent without a terminal."""
    if total is None:
        try:
            total = len(iterable)  # type: ignore[arg-type]
        except TypeError:
            total = None
    bar = ProgressBar(total, label)
    last = 0.0
    with Live(term, transient) as live:
        live.update(bar.draw)
        for item in iterable:
            yield item
            bar.advance()
            now = time.monotonic()
            if now - last >= refresh:
                live.update(bar.draw)
                last = now
        bar.finished_at = bar.finished_at or time.monotonic()
        live.update(bar.draw)


class _SpinnerHandle:
    def __init__(self, label: str, kind: str):
        self.widget = Spinner(label, kind)

    @property
    def label(self) -> str:
        return self.widget.label

    @label.setter
    def label(self, value: str) -> None:
        self.widget.label = value


@contextmanager
def spinner(label: str = "", kind: str = "dots", *, done: str | None = "✔", term: Terminal | None = None,
            transient: bool = False) -> Iterator[_SpinnerHandle]:
    """Show an animated spinner while the block runs (a background thread redraws it)."""
    handle = _SpinnerHandle(label, kind)
    stop = threading.Event()
    with Live(term, transient) as live:
        def loop() -> None:
            while not stop.is_set():
                live.update(handle.widget.draw)
                stop.wait(handle.widget.interval)
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        failed = False
        try:
            yield handle
        except BaseException:
            failed = True
            raise
        finally:
            stop.set()
            t.join(1)
            if done is not None and not transient:
                th = _current_theme()
                mark, st = ("✖", th.bad) if failed else (done, th.good)
                live.update(lambda s: (s.text(0, 0, mark, st), s.markup(2, 0, handle.label, th.text)))


# ---------------------------------------------------------- interaction
def _interactive(term: Terminal) -> bool:
    return term.is_tty and term.input_is_tty


def _read_line(term: Terminal, text: str) -> str:
    return term.read_line(text)


def _question(message: str) -> Callable[[Surface], int]:
    def paint(s: Surface) -> int:
        th = _current_theme()
        x = s.text(0, 0, "?", th.accent)
        return s.markup(x + 1, 0, f"[bold]{message}[/]", th.text) + 1
    return paint


def prompt(message: str, default: str | None = None, *, validate: Callable[[str], Any] | None = None,
           password: bool = False, term: Terminal | None = None) -> str:
    """Ask for a line of text. ``validate`` may raise ValidationError (or anything) to
    reject the answer - the message is shown and the user tries again.
    Escape raises :class:`CancelledError`."""
    term = term or _default_term()

    def check(value: str) -> str | None:
        if validate is None:
            return None
        try:
            validate(value)
        except ValidationError as e:
            return e.message
        except Exception as e:  # noqa: BLE001
            return translate(e).message
        return None

    if not _interactive(term):
        while True:
            suffix = f" [{default}]" if default else ""
            value = _read_line(term, f"? {message}{suffix}: ") or (default or "")
            err = check(value)
            if err is None:
                return value
            _out(f"  ✖ {err}", sys.stderr)
    field = TextInput(placeholder=default or "", mask="•" if password else None)
    error: str | None = None
    with term.raw(), Live(term) as live:
        def paint(s: Surface) -> None:
            th = _current_theme()
            x = _question(message)(s)
            field.draw(s.sub(x, 0, max(1, s.width - x), 1))
            if error:
                s.text(2, 1, f"✖ {error}", th.bad)
        while True:
            live.update(paint, 2 if error else 1)
            ev = term.inkey()
            if isinstance(ev, Key) and ev == "escape":
                raise CancelledError(f"prompt {message!r} was cancelled")
            if isinstance(ev, Key) and ev == "enter":
                value = field.value or (default or "")
                error = check(value)
                if error is None:
                    field.value = value if not password else "•" * len(value)
                    field.cursor = len(field.value)
                    live.update(lambda s: (_question(message)(s), s.text(display_width(message) + 3, 0,
                                           field.value, _current_theme().accent)), 1)
                    return value
                continue
            if ev is not None:
                field.handle(ev)
                error = None


def confirm(message: str, default: bool = True, *, term: Terminal | None = None) -> bool:
    """Yes/no question; enter takes the default."""
    term = term or _default_term()
    hint = "Y/n" if default else "y/N"
    if not _interactive(term):
        while True:
            ans = _read_line(term, f"? {message} ({hint}) ").strip().lower()
            if not ans:
                return default
            if ans in ("y", "yes", "n", "no"):
                return ans.startswith("y")
    with term.raw(), Live(term) as live:
        live.update(lambda s: s.markup(_question(message)(s), 0, f"[dim]({hint})[/]"))
        while True:
            ev = term.inkey()
            if not isinstance(ev, Key):
                continue
            if ev == "escape":
                raise CancelledError(f"confirm {message!r} was cancelled")
            if ev in ("y", "Y", "n", "N", "enter"):
                answer = default if ev == "enter" else str(ev).lower() == "y"
                live.update(lambda s: s.text(_question(message)(s), 0, "Yes" if answer else "No",
                                             _current_theme().accent))
                return answer


def choose(message: str, options: Sequence["str | tuple[str, Any]"], *, multi: bool = False,
           default: Any = None, max_visible: int = 10, term: Terminal | None = None) -> Any:
    """Pick one option (arrows + enter, or type its number) - or several with
    ``multi=True`` (space toggles, enter confirms). Returns the value(s)."""
    if not options:
        raise HearthValueError("choose() needs at least one option")
    opts = [(o, o) if isinstance(o, str) else (str(o[0]), o[1]) for o in options]
    term = term or _default_term()
    if not _interactive(term):
        for i, (label, _) in enumerate(opts, 1):
            _out(f"  {i}. {label}")
        while True:
            raw = _read_line(term, f"? {message} ({'numbers, comma-separated' if multi else 'number'}): ").strip()
            try:
                picks = [int(p) - 1 for p in raw.replace(" ", "").split(",") if p] if raw else []
            except ValueError:
                continue
            if not picks and default is not None:
                return default
            if picks and all(0 <= p < len(opts) for p in picks) and (multi or len(picks) == 1):
                return [opts[p][1] for p in picks] if multi else opts[picks[0]][1]
    chosen: set[int] = set()
    if multi and default:
        chosen = {i for i, (_, v) in enumerate(opts) if v in default}
    result: dict[str, Any] = {}

    def label(i: int) -> str:
        if not multi:
            return opts[i][0]
        return ("[#7ccf6b]■[/] " if i in chosen else "[dim]□[/] ") + opts[i][0]

    def done(item: MenuItem) -> None:
        if multi:
            chosen.symmetric_difference_update({item.value})
            menu.set_items([MenuItem(label(i), i) for i in range(len(opts))], keep=True)
        else:
            result["v"] = item.value

    menu = Menu([MenuItem(label(i), i) for i in range(len(opts))], on_select=done, numbered=not multi)
    if not multi and default is not None:
        for i, (_, v) in enumerate(opts):
            if v == default:
                menu.index = i
    h = min(len(opts), max_visible)
    with term.raw(), Live(term) as live:
        def paint(s: Surface) -> None:
            _question(message + (" [dim](space to toggle, enter to confirm)[/]" if multi else ""))(s)
            menu.draw(s.sub(2, 1, s.width - 2, h))
        while True:
            live.update(paint, h + 1)
            ev = term.inkey()
            if isinstance(ev, Key) and ev == "escape":
                raise CancelledError(f"choice {message!r} was cancelled")
            if multi and isinstance(ev, Key) and ev == "enter":
                values = [opts[i][1] for i in sorted(chosen)]
                text = ", ".join(opts[i][0] for i in sorted(chosen)) or "(none)"
                live.update(lambda s: s.text(_question(message)(s), 0, text, _current_theme().accent), 1)
                return values
            if multi and isinstance(ev, Key) and ev == "space":
                done(menu.current)  # type: ignore[arg-type]
                continue
            if ev is not None:
                menu.handle(ev)
            if "v" in result:
                i = result["v"]
                live.update(lambda s: s.text(_question(message)(s), 0, opts[i][0], _current_theme().accent), 1)
                return opts[i][1]


__all__ = ["to_ansi", "render", "print_table", "print_tree", "print_panel", "rule", "Live", "track", "spinner",
           "prompt", "confirm", "choose", "NotATerminalError"]
