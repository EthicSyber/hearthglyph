"""The ``hearthglyph logs`` screens: events from any logs in the same columns, and one of them in full."""
from __future__ import annotations

import queue
import threading
from typing import Any, Callable, Iterable

from ..errors import HearthglyphException
from ..term import App, Keymap, RecordView, Scene, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .logs import COLUMNS, LEVELS, WHAT, Event, Reading, one_line

__all__ = ["LogsScene", "EventScene", "events_view", "run_logs"]

_FIRST = ("time", "level", "what", "host", "program", "user", "address", "message")
_MOST_COLUMNS = 200
_WORRY = "level >= warn"
_MOST_ROWS = 200_000


def _style(e: Event) -> Any:
    th = _theme()
    n = LEVELS.get(e.level, 1)
    return th.bad if n >= 4 else th.warn if n == 3 else th.text


def _aside(app: App, work: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[BaseException], None]) -> None:
    """Do it in the background. A log can take a long time, so unlike ``app.run_in_thread``'s, this never holds up quitting."""
    def go() -> None:
        try:
            got = work()
        except Exception as e:                                         # noqa: BLE001 - shown on the screen
            app.call_soon(failed, e)
        else:
            app.call_soon(done, got)
    threading.Thread(target=go, daemon=True, name="logs").start()


def _trouble(e: BaseException) -> str:
    """What went wrong, in a line."""
    hint = getattr(e, "hint", "")
    return one_line((getattr(e, "message", "") or str(e)) + (f" ({hint})" if hint else ""), 500)


def events_view(app: App, names: Iterable[str], events: Iterable[Event], always: Iterable[str] = (), room: int = 0) -> RecordView:
    """A table of events, with the columns that say something. A row's ``_e`` is its event.

    :param always: columns to show even if nothing is in them
    :param room: how wide the screen is. Columns that say the least are hidden until there's a fair part of it for the message
    """
    names = list(dict.fromkeys((*_FIRST[:-1], *(x for x in names if x not in _FIRST), "message")))
    if len(names) > _MOST_COLUMNS:
        names = names[:_MOST_COLUMNS - 1] + ["message"]
    rows = [{**e.row(), "_e": e} for e in events]
    used = [c for c in _FIRST if c in ("time", "message", *always) or any(r[c] is not None for r in rows)]
    view = RecordView(names, rows, app=app, title="Events", orders={"level": LEVELS})
    for column in view.table.columns:
        if column.key == "time":                                       # in full in the event itself, and when it's exported
            column.fmt, column.width = _short_time, 19
        elif isinstance(column.width, int):
            column.width = min(column.width, 22)                       # a name can be anything somebody types
    if room and rows:
        some = rows[-1000:]
        says = {c: (len({r[c] for r in some}) > 1, sum(r[c] is not None for r in some)) for c in used if c not in ("time", "what", "message", *always)}
        wide = {c.key: c.width if isinstance(c.width, int) else 0 for c in view.table.columns}
        for c in sorted(says, key=lambda c: says[c]):
            if room - sum(wide[u] + 1 for u in used if u != "message") >= min(48, room // 2):
                break
            used.remove(c)
    view.restore_layout({"columns": used})
    view.table.empty_text = "no events fit"
    view.focused = True
    return view


def only_worries(query: str) -> str:
    """The filter with "warnings and worse" added, or without it if that's there already."""
    if query == _WORRY:
        return ""
    if query.startswith(_WORRY + " and (") and query.endswith(")"):
        return query[len(_WORRY) + 6:-1]
    return f"{_WORRY} and ({query})" if query else _WORRY


def chosen_event(s: Surface, e: Event) -> None:
    """Draw an event in short, in a box."""
    box = panel(s, Rect(0, 0, s.width, s.height), WHAT.get(e.what, "").capitalize() or "The chosen event")
    lines = wrap(one_line(e.message, 4 * s.width), box.width)[:max(1, box.height // 2)]
    for n, line in enumerate(lines):
        box.text(0, n, line, _style(e))
    rest = " · ".join(f"{k}: {one_line(v, 60)}" for k, v in _about(e) if k not in ("what", "raw"))
    for n, line in enumerate(wrap(rest, box.width)[:box.height - len(lines)], len(lines)):
        box.text(0, n, line, _theme().muted)


def _short_time(v: Any) -> str:
    return f"{v:%Y-%m-%d %H:%M:%S}" if v is not None else ""


def _about(e: Event) -> list[tuple[str, str]]:
    """An event's fields, those that say something."""
    rows = [("time", f"{e.when:%A %Y-%m-%d %H:%M:%S %z}" if e.when else "it doesn't say")]
    rows += [(k, str(v)) for k in COLUMNS[1:] if k != "message" and (v := getattr(e, k))]
    if e.what:
        rows = [(k, f"{v}: {WHAT[v]}" if k == "what" and v in WHAT else v) for k, v in rows]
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
            self.error = _trouble(e)
        _aside(self.app, self.reader, done, failed)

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
                self.live = _trouble(e)
        _aside(self.app, listen, lambda _: None, broken)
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
        self.view = events_view(self.app, self.reading.names, self.reading.events, ("level", "what", "program") if self.follow is not None else ())
        try:
            self.view.set_query(query)
        except HearthglyphException as e:
            self.app.toast(f"the filter isn't used: {e.message}", "bad")
        self.view.table.on_select = lambda row: self.app.push(EventScene(row["_e"], self.around))

    def around(self, event: Event, host: bool = True) -> list[Event]:
        """The events just before one and just after it, whatever the filter."""
        rows = list(self.view.rows) if self.view is not None else []
        some = [r["_e"] for r in rows if r["_e"] is event or not host or r["_e"].host == event.host]
        at = next((n for n, e in enumerate(some) if e is event), None)
        return some[max(0, at - 100):at + 101] if at is not None else [event]

    @property
    def current(self) -> Event | None:
        """The chosen event."""
        row = self.view.current if self.view is not None else None
        return row["_e"] if row else None

    def worries(self) -> None:
        """Keep only warnings and worse, or show everything the filter lets through again."""
        if self.view is None:
            return
        self.view.set_query(only_worries(self.view.query))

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
                chosen_event(s.sub(0, H - 1 - low, W, low), e)
        key_hints(s, H - 1, [("enter", "in full"), ("p", "warnings and worse")] + ([("f", "stop following" if self.following else "as it happens")] if self.follow is not None else [])
                  + ([("r", "read again")] if self.reader is not None else []) + [("?", "keys"), ("q", "quit")])


class EventScene(Scene):
    """One event in full: what it says, every field, and the log's own words, which ``ctrl+y`` copies. Below it is what happened around it: up and
    down go from one event to the next, enter counts the time from the chosen one, and ``h`` shows those of every computer, not only the same one.

    :param around: what gives the events just before one and just after it, itself among them, of the same computer or of all of them. It's run
        in the background
    :param keep: what puts an event in a case, for ``c``

    ``w`` writes a detection rule that finds events like it.
    """

    def __init__(self, event: Event, around: "Callable[[Event, bool], list[Event]] | None" = None, keep: "Callable[[Event], None] | None" = None):
        self.event, self.keep = event, keep
        self.origin = event                                            # what the times are counted from
        self.around = around
        self.near: list[Event] | None = None
        self.at = 0
        self.one_host = bool(event.host)
        self.asked = 0
        self.error = ""
        self.top = 0
        self.keymap = Keymap(name="Event")
        self.keymap.add("Copy the log's own words", self.copy, "ctrl+y", group="Event")
        self.keymap.add("Write a detection rule that finds it", self.write, "w", group="Event")
        if keep is not None:
            self.keymap.add("Put it in a case", lambda: keep(self.event), "c", group="Event")
        if around is not None:
            self.keymap.add("What happened on every computer, or only on this one", self.hosts, "h", group="Event")
            self.keymap.add("Count the time from this event", self.from_here, "enter", group="Event")

    def on_enter(self) -> None:
        if self.around is not None:
            self.look()

    def look(self) -> None:
        """Find what happened around the event."""
        self.asked += 1
        around, event, host, asked = self.around, self.origin, self.one_host, self.asked
        assert around is not None

        def done(got: list[Event]) -> None:
            if asked == self.asked:
                self.near, self.error = got, ""
                self.at = next((n for n, e in enumerate(got) if e is event), 0)

        def failed(e: BaseException) -> None:
            if asked == self.asked:
                self.near, self.error = [event], _trouble(e)
        _aside(self.app, lambda: around(event, host), done, failed)

    def hosts(self) -> None:
        """Show what happened on every computer, or only on the one the event is from."""
        self.one_host = not self.one_host and bool(self.event.host)
        self.from_here()

    def from_here(self) -> None:
        """Show what happened around the chosen event, with times counted from it."""
        self.origin = self.event
        self.look()

    def write(self) -> None:
        """Write a detection rule that finds the event, in the editor."""
        from .detectedit import DetectEditor
        from .tryrule import rule_from_event
        self.app.push(DetectEditor(text=rule_from_event(self.event), wanted=self.event))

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
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            self.top = max(0, self.top + (3 if ev.action == "scroll_down" else -3))
            return True
        if not isinstance(ev, Key):
            return False
        way = {"up": -1, "down": 1}.get(str(ev))
        step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(str(ev))
        if way and self.near and len(self.near) > 1:
            at = max(0, min(len(self.near) - 1, self.at + way))
            if at != self.at:
                self.at, self.event, self.top = at, self.near[at], 0
        elif step is not None:
            self.top = max(0, self.top + step)
        elif ev in ("escape", "q", "left") or ev == "enter" and self.around is None:
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        low = max(5, (H - 1) // 3) if self.around is not None and H >= 16 else 0
        box = panel(s, Rect(0, 0, W, H - 1 - low), "Event")
        lines = self.lines(box.width)
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, text, style)
        if low:
            self._draw_near(s, Rect(0, H - 1 - low, W, low))
        hints = [("↑↓", "the one before, or after"), ("pgup/pgdn", "scroll"), ("enter", "count from here")] if self.around is not None else [("↑↓", "scroll")]
        if self.around is not None and self.event.host:
            hints.append(("h", "every computer" if self.one_host else "only this computer"))
        if self.keep is not None:
            hints.append(("c", "to a case"))
        hints.append(("w", "write a rule"))
        key_hints(s, H - 1, [*hints, ("ctrl+y", "copy the log's own words"), ("esc", "back")])

    def _draw_near(self, s: Surface, r: Rect) -> None:
        th = _theme()
        box = panel(s, r, "What happened around it" + (f" on {one_line(self.origin.host, 40)}" if self.one_host else ""))
        if self.near is None:
            box.text(0, 0, "looking…", th.muted)
            return
        room = box.height - (1 if self.error else 0)
        first = max(0, min(self.at - room // 2, len(self.near) - room))
        for y, e in enumerate(self.near[first:first + room]):
            here = first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            who = " ".join(x for x in ("" if self.one_host else one_line(e.host, 20), one_line(e.program, 24)) if x)
            style = th.selection if here else _style(e)
            box.text(0, y, f"{apart(self.origin, e):>10}", th.selection if here else th.muted)
            box.text(12, y, truncate(f"{who}: {one_line(e.message, 2 * r.w)}" if who else one_line(e.message, 2 * r.w), box.width - 12), style)
        if self.error:
            box.text(0, room, truncate("✖ " + self.error, box.width), th.bad)


def apart(origin: Event, e: Event) -> str:
    """How long before or after an event another was: ``-3.2 s``, ``+5 min``."""
    if e is origin:
        return "this"
    if origin.when is None or e.when is None:
        return ""
    gap = (e.when - origin.when).total_seconds()
    n, sign = abs(gap), "-" if gap < 0 else "+"
    if n < 0.0005:
        return "+0 s"
    for size, unit in ((86_400, "days"), (3600, "h"), (60, "min")):
        if n >= 2 * size:
            return f"{sign}{n / size:,.0f} {unit}"
    return f"{sign}{n:.0f} s" if n >= 10 else f"{sign}{n:.1f} s" if n >= 1 else f"{sign}{n * 1000:.0f} ms"


def run_logs(reading: "Reading | Callable[[], Reading]", query: str = "", follow: "Callable[[Callable[[], bool]], Iterable[Event]] | None" = None,
             **app_options: Any) -> None:
    """Open the logs screen."""
    app = App(LogsScene(reading, query, follow), title="logs", **app_options)
    app.keymap.standard()
    app.run()
