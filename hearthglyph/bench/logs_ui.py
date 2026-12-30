"""The ``hearthglyph logs`` screens: events from any logs in the same columns, and one of them in full."""
from __future__ import annotations

import queue
import threading
from typing import Any, Callable, Iterable

from ..errors import HearthglyphException
from ..term import App, Keymap, RecordView, Scene, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .logs import COLUMNS, LEVELS, WHAT, Event, Reading, one_line

__all__ = ["LogsScene", "EventScene", "run_logs"]

_FIRST = ("time", "level", "what", "host", "program", "user", "address", "message")
_MOST_COLUMNS = 200
_WORRY = "level >= warn"
_MOST_ROWS = 200_000


def _style(e: Event) -> Any:
    th = _theme()
    n = LEVELS.get(e.level, 1)
    return th.bad if n >= 4 else th.warn if n == 3 else th.text


def _short_time(v: Any) -> str:
    return f"{v:%Y-%m-%d %H:%M:%S}" if v is not None else ""


def _about(e: Event) -> list[tuple[str, str]]:
    """An event's fields, those that say something."""
    rows = [("time", f"{e.when:%A %Y-%m-%d %H:%M:%S %z}" if e.when else "it doesn't say")]
    rows += [(k, str(v)) for k in COLUMNS[1:] if k != "message" and (v := getattr(e, k))]
    if e.what:
        rows = [(k, f"{v}: {WHAT[v]}" if k == "what" else v) for k, v in rows]
    return rows + [(k, str(v)) for k, v in e.more.items()]


class LogsScene(Scene):
    """Events in one table, in order of time, with the chosen one below. Enter shows it in full, ``/`` filters (``what = sign-in-failed``), ``p`` keeps
    only warnings and worse, and ``i`` sums a column up. ``f`` adds new events as they happen, and ``r`` reads the logs again.

    :param reading: what's been read, or what reads it (it's run in the background)
    :param query: a filter to start with
    :param follow: what gives new events, until it's told to stop
    """

    def __init__(self, reading: "Reading | Callable[[], Reading]", query: str = "", follow: "Callable[[Callable[[], bool]], Iterable[Event]] | None" = None):
        self.follow = follow
        self.new: queue.SimpleQueue[Event] = queue.SimpleQueue()
        self.live = ""                                                 # why it isn't following any more, if something went wrong
        self.added = 0
        self.turn = 0                                                  # goes up whenever following stops, so that what's left of the last time gives up
        self.following = False
        self.ticking = False
        self.reader = reading if callable(reading) else None
        self.reading: Reading | None = None if callable(reading) else reading
        self.query = query
        self.busy = False
        self.error = ""
        self.view: RecordView | None = None
        self.keymap = Keymap(name="Logs")
        self.keymap.add("Only warnings and worse", self.worries, "p", group="Logs")
        if follow is not None:
            self.keymap.add("New events as they happen", self.toggle, "f", group="Logs")
        self.keymap.add("Read the logs again", self.refresh, "r", group="Logs")

    def on_enter(self) -> None:
        self.app.on_close(self._stop)                                  # quitting stops it too
        if self.view is None:
            if self.reading is not None:
                self._fill()
            else:
                self.refresh()

    def refresh(self) -> None:
        """Read the logs again."""
        if self.busy or self.reader is None:
            return
        self.busy, self.error = True, ""

        def done(got: Reading) -> None:
            self.busy, self.reading = False, got
            self._fill()

        def failed(e: BaseException) -> None:
            self.busy = False
            hint = getattr(e, "hint", "")
            self.error = (getattr(e, "message", "") or str(e)) + (f" ({hint})" if hint else "")
        self._aside(self.reader, done, failed)

    def _aside(self, work: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]) -> None:
        """Do it in the background. A log can take a long time, so unlike ``app.run_in_thread``'s, this never holds up quitting."""
        app = self.app

        def go() -> None:
            try:
                got = work()
            except Exception as e:                                     # noqa: BLE001 - shown on the screen
                app.call_soon(failed, e)
            else:
                app.call_soon(done, got)
        threading.Thread(target=go, daemon=True, name="logs").start()

    def on_exit(self) -> None:
        self._stop()

    def _stop(self) -> None:
        self.turn += 1
        self.following = False

    def toggle(self) -> None:
        """Add new events as they happen, or stop."""
        if self.follow is None or self.view is None:
            return
        if self.following:
            self._stop()
            return
        self._stop()
        self.following, self.live, self.added = True, "", 0
        follow, turn, new = self.follow, self.turn, queue.SimpleQueue()
        self.new = new

        def listen() -> None:
            for e in follow(lambda: self.turn != turn):
                new.put(e)

        def broken(e: BaseException) -> None:
            if self.turn == turn:
                self._stop()
                hint = getattr(e, "hint", "")
                self.live = (getattr(e, "message", "") or str(e)) + (f" ({hint})" if hint else "")
        self._aside(listen, lambda _: None, broken)
        if not self.ticking:
            self.ticking = True
            self.app.every(0.3, self.take)
        self.view.table.index = max(0, len(self.view.shown) - 1)

    def take(self) -> None:
        """Bring in what's new. If the last event is the chosen one, the new last one is chosen."""
        rows = []
        while len(rows) < 5000 and not self.new.empty():
            e = self.new.get()
            rows.append({**e.row(), "_e": e})
        if not rows or self.view is None:
            return
        view = self.view
        for row in rows:                                               # a filter may name what only a new one has
            view.names.extend(k for k in row if k != "_e" and k not in view.names)
        self.added += len(rows)
        last = view.table.index >= len(view.shown) - 1
        view.add_rows(rows)
        if len(view.rows) > _MOST_ROWS * 5 // 4:
            view.table.set_rows(view.rows[-_MOST_ROWS:])
        if last:
            view.table.index = max(0, len(view.shown) - 1)

    def _fill(self) -> None:
        assert self.reading is not None
        old = self.view
        query = old.query if old is not None else self.query
        names = list(dict.fromkeys((*_FIRST[:-1], *(x for x in self.reading.names if x not in _FIRST), "message")))
        if len(names) > _MOST_COLUMNS:
            names = names[:_MOST_COLUMNS - 1] + ["message"]
        rows = [{**e.row(), "_e": e} for e in self.reading.events]
        used = [c for c in _FIRST if c in ("time", "message") or self.follow is not None and c in ("level", "what", "program") or any(r[c] is not None for r in rows)]
        self.view = RecordView(names, rows, app=self.app, title="Events", orders={"level": LEVELS})
        for column in self.view.table.columns:
            if column.key == "time":                                   # in full in the event itself, and when it's exported
                column.fmt, column.width = _short_time, 19
            elif isinstance(column.width, int):
                column.width = min(column.width, 22)                   # a name can be anything somebody types
        self.view.restore_layout({"columns": used})
        try:
            self.view.set_query(query)
        except HearthglyphException as e:
            self.app.toast(f"the filter isn't used: {e.message}", "bad")
        self.view.table.empty_text = "no events fit"
        self.view.table.on_select = lambda row: self.app.push(EventScene(row["_e"]))
        self.view.focused = True

    @property
    def current(self) -> Event | None:
        """The chosen event."""
        row = self.view.current if self.view is not None else None
        return row["_e"] if row else None

    def worries(self) -> None:
        """Keep only warnings and worse, or show everything the filter lets through again."""
        if self.view is None:
            return
        q = self.view.query
        if q == _WORRY:
            q = ""
        elif q.startswith(_WORRY + " and (") and q.endswith(")"):
            q = q[len(_WORRY) + 6:-1]
        else:
            q = f"{_WORRY} and ({q})" if q else _WORRY
        self.view.set_query(q)

    def handle(self, ev) -> bool:
        if self.view is not None and self.view.handle(ev):
            return True
        if isinstance(ev, Key) and ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
            return True
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        y = 0
        got = self.reading
        if got is not None:
            s.text(1, 0, truncate(one_line(got.summary), W - 2), th.title)
            y = 1
            notes = [f"· lines that fit no kind of log it knows, kept as they were written: {got.unread:,}"] if got.unread else []
            notes += [f"· too many to keep: the earliest {got.left_out:,} are left out"] if got.left_out else []
            notes += [f"· not read: {one_line(got.problems[0])}" + (f" (and {len(got.problems) - 1:,} more)" if len(got.problems) > 1 else "")] if got.problems else []
            notes += ["· " + x for x in got.notes]
            if self.following:
                notes.append(f"● as it happens: {self.added:,} new")
            elif self.live:
                notes.append("✖ " + one_line(self.live))
            for note in notes:
                s.text(1, y, truncate(note, W - 2), th.muted)
                y += 1
        if self.error:
            s.text(1, y, truncate("✖ " + one_line(self.error), W - 2), th.bad)
        elif self.view is None:
            s.text(1, y, "reading the logs…", th.muted)
        else:
            low = 8 if H >= 24 else 0
            self.view.draw(s.sub(0, y, W, H - 1 - y - low))
            e = self.current
            if low and e is not None:
                box = panel(s, Rect(0, H - 1 - low, W, low), WHAT.get(e.what, "").capitalize() or "The chosen event")
                lines = wrap(one_line(e.message, 4 * W), box.width)[:3]
                for n, line in enumerate(lines):
                    box.text(0, n, line, _style(e))
                rest = " · ".join(f"{k}: {one_line(v, 60)}" for k, v in _about(e) if k not in ("what", "raw"))
                for n, line in enumerate(wrap(rest, box.width)[:box.height - len(lines)], len(lines)):
                    box.text(0, n, line, th.muted)
        key_hints(s, H - 1, [("enter", "in full"), ("p", "warnings and worse")] + ([("f", "stop following" if self.following else "as it happens")] if self.follow is not None else [])
                  + ([("r", "read again")] if self.reader is not None else []) + [("?", "keys"), ("q", "quit")])


class EventScene(Scene):
    """One event in full: what it says, every field, and the log's own words. ``ctrl+y`` copies those."""

    def __init__(self, event: Event):
        self.event = event
        self.top = 0
        self.keymap = Keymap(name="Event")
        self.keymap.add("Copy the log's own words", self.copy, "ctrl+y", group="Event")

    def copy(self) -> None:
        """Copy the event as the log had it."""
        self.app.copy(self.event.raw)
        self.app.toast("copied")

    def lines(self, width: int) -> list[tuple[str, Any]]:
        """What's shown, with a style for each line."""
        th, e = _theme(), self.event
        out: list[tuple[str, Any]] = []

        def words(text: str, style: Any, before: str = "") -> None:
            for part in text.split("\n"):
                out.extend((before + x, style) for x in wrap(one_line(part), max(10, width - len(before))) or [""])
        words(e.message, _style(e))
        out.append(("", th.text))
        rows = _about(e)
        wide = min(24, max(len(k) for k, _ in rows))
        for k, v in rows:
            first, *others = [x for part in v.split("\n") for x in wrap(one_line(part), max(10, width - wide - 2))] or [""]
            out.append((f"{one_line(k, wide):<{wide}}  {first}", th.text))
            out.extend((" " * (wide + 2) + x, th.text) for x in others)
        out += [("", th.text), ("As the log had it", th.title)]
        words(e.raw, th.muted)
        return out

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(ev if isinstance(ev, str) else str(ev))
        if step is not None:
            self.top = max(0, self.top + step)
        elif ev in ("escape", "q", "enter", "left"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        box = panel(s, Rect(0, 0, W, H - 1), "Event")
        lines = self.lines(box.width)
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, text, style)
        key_hints(s, H - 1, [("↑↓", "scroll"), ("ctrl+y", "copy the log's own words"), ("esc", "back")])


def run_logs(reading: "Reading | Callable[[], Reading]", query: str = "", follow: "Callable[[Callable[[], bool]], Iterable[Event]] | None" = None,
             **app_options: Any) -> None:
    """Open the logs screen."""
    app = App(LogsScene(reading, query, follow), title="logs", **app_options)
    app.keymap.standard()
    app.run()
