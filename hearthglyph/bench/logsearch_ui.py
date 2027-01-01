"""The ``hearthglyph logs --stored`` screen: type a search, see when it was and what there is, and narrow it with a key."""
from __future__ import annotations

import datetime as _dt
import os
import re
from collections import Counter
from dataclasses import replace
from typing import Any

from ..errors import ValidationError
from ..term import App, Keymap, Menu, RecordView, Scene, TextInput, ask_text, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse, Paste
from ..term.layout import Rect
from ..term.logs import QueryError, compile_query
from ..term.theme import current as _theme
from ..term.width import display_width, truncate
from .logs import LEVELS, Event, LogError, one_line, parse_moment
from .logs_ui import EventScene, _aside, _trouble, chosen_event, events_view, only_worries
from .logsearch import ORDERS, SEARCHES, OverTime, Search, fields_in, forget_search, narrowed, over_time, save_search, saved_searches
from .logstore import LogStore, age_words

__all__ = ["SearchScene", "run_search"]

_MOST_SHOWN = 5000
_MOST_VALUES = 500
_BARS = " ▁▂▃▄▅▆▇█"


class _Late(Exception):
    """Another search has been asked for since."""


class SearchScene(Scene):
    """A search over a whole :class:`~hearthglyph.bench.logstore.LogStore`: the filter, a chart of when it was, and the last events that fit.

    ``/`` changes the filter. On an event, ``=`` keeps only what has the same value in the chosen column and ``-`` leaves that out, ``i`` counts the
    column's values, and enter opens it with what happened around it. ``tab`` goes to the chart, where enter zooms in on the chosen bar, and to the
    counts. ``backspace`` goes back to the search before. ``t`` sets the time, ``w`` keeps the search by name and ``o`` opens one.

    :param path: the store's file (this account's own unless you say)
    :param search: what to start with
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None, search: Search = Search()):
        self.path = path
        self.search = replace(search, chart=False, step="", about="")
        self.before: list[Search] = []                                 # the searches to go back to
        self.turn = 0                                                  # goes up with each search, so that one that's overtaken gives up
        self.names: list[str] | None = None
        self.view: RecordView | None = None
        self.total: int | None = None                                  # how many fit, once they're counted
        self.whole = 0
        self.chart: OverTime | None = None
        self.worse: dict[_dt.datetime, int] = {}                       # how many in each bar are errors or worse
        self.bar = 0
        self.fields: list[str] = fields_in(search.by, None) if search.by else []
        self.counts: list[tuple[tuple[Any, ...], int]] | None = None
        self.values = 0
        self.at = 0
        self.focus = "events"
        self.finding = self.counting = False
        self.error = ""
        self.about = ""
        self.typing = False
        self.typo = ""
        self.input = TextInput(placeholder='what = sign-in-failed and address ~ "^10\\." or just words', on_change=self._typed)
        self.live = self.ticking = False                               # whether it searches again whenever something's been added
        self.newest = -1
        self.wide = 100
        self.chart_at: Surface | None = None
        self.counts_at: tuple[Surface, int] | None = None
        self.keymap = Keymap(name="Search")
        for name, do, *keys in (("Change the filter", self.edit, "/"), ("Go back to the search before", self.back, "backspace"), ("To the chart, the counts or the events", self.turn_to, "tab"),
                                ("Only warnings and worse", self.worries, "p"), ("Count what's in this column", self.count_column, "i"), ("Set the time", self.ask_time, "t"),
                                ("Open a search", self.open, "o"), ("Keep this search by name", self.keep, "w"), ("Search again", self.find, "r"), ("Keep up with what's added", self.keep_up, "f")):
            self.keymap.add(name, do, *keys, group="Search")

    def on_enter(self) -> None:
        self.app.on_close(self._stop)
        if self.view is None and not self.finding:
            self.find()

    def on_exit(self) -> None:
        self._stop()

    def _stop(self) -> None:
        self.turn += 1

    # ---- searching
    def go(self, search: Search) -> None:
        """Search for something else. ``back`` comes back to what there was."""
        if search != self.search:
            self.before.append(self.search)
            del self.before[:-200]
            self.search = search
            self.find()

    def back(self) -> None:
        """Go back to the search before."""
        if self.before:
            self.search = self.before.pop()
            self.fields = fields_in(self.search.by, None) if self.search.by else []
            self.find()
        else:
            self.go(Search(by=self.search.by))

    def keep_up(self) -> None:
        """Search again whenever something has been added to the store, as a collector does. The same again stops that."""
        self.live = not self.live
        if self.live:
            self.newest = -1
            if self.view is not None:
                self.view.table.index = max(0, len(self.view.shown) - 1)
            if not self.ticking:
                self.ticking = True
                self.app.every(2.0, self._look)
            self._look()

    def _look(self) -> None:
        """See whether there's anything new."""
        if not self.live or self.finding or self.typing:
            return
        turn = self.turn

        def ask() -> int:
            with LogStore(self.path, create=False) as store:
                return store.newest

        def done(n: int) -> None:
            if turn == self.turn and self.live and n != self.newest:
                first, self.newest = self.newest < 0, n
                if not first or n != self.seen:
                    self.find(again=True)
        _aside(self.app, ask, done, lambda e: None)

    seen = -1                                                          # the last event there was at the time of the last search

    def find(self, again: bool = False) -> None:
        """Search the store, in the background: first the events, then the chart, then the counts.

        :param again: it's the same search, so what's shown stays until there's something newer
        """
        self.turn += 1
        self.finding, self.error = True, ""
        self.again = again
        if not again:
            self.counts, self.at = None, 0
        turn, search, fields, app = self.turn, self.search, list(self.fields), self.app
        most = max(12, min(96, (self.wide - 10) // 2))

        def work() -> None:
            since = parse_moment(search.since) if search.since else None
            until = parse_moment(search.until, end=True) if search.until else None
            with LogStore(self.path, create=False) as store:
                self.seen = store.newest
                events: list[Event] = []
                for e in store.events(since, until, search.filter, newest=True):
                    if turn != self.turn:
                        raise _Late
                    events.append(e)
                    if len(events) >= _MOST_SHOWN:
                        break
                events.reverse()
                app.call_soon(self._events, turn, events, store.names, store.summary, len(store))
                when: Counter[_dt.datetime | None] = Counter()
                bad: Counter[_dt.datetime | None] = Counter()
                counts: Counter[tuple[Any, ...]] = Counter()
                total = 0
                for (level, *key), t in store.parts(["level", *fields], search.filter, since, until):
                    if turn != self.turn:
                        raise _Late
                    total += 1
                    when[t] += 1
                    if LEVELS.get(level or "", 1) >= 4:
                        bad[t] += 1
                    if fields:
                        counts[tuple(key)] += 1
            chart = over_time(when.elements(), most=most)
            worse = over_time(bad.elements(), chart.step) if chart.step else OverTime()
            app.call_soon(self._counted, turn, total, chart, dict(worse.bars))
            if fields:
                app.call_soon(self._values, turn, counts)

        def failed(e: BaseException) -> None:
            if turn == self.turn and not isinstance(e, _Late):
                self.finding, self.error = False, _trouble(e)
        _aside(app, work, lambda _: None, failed)

    def _events(self, turn: int, events: list[Event], names: list[str], about: str, whole: int) -> None:
        if turn != self.turn:
            return
        old = self.view
        chosen = self.current
        if self.again and old is not None and old.table.index >= len(old.shown) - 1:
            chosen = None                                              # at the end, so it stays there
        self.names, self.about, self.whole = names, about, whole
        self.view = events_view(self.app, names, events, room=self.wide - (self._side(self.wide)))
        self.view.table.on_select = lambda row: self.app.push(EventScene(row["_e"], self.around, self.to_case))
        at = len(events) - 1
        if old is not None:
            if old.table.sort_col is not None or [c.key for c in old.table.columns] != self.columns:       # it's been arranged, so it stays that way
                self.view.restore_layout({k: v for k, v in old.layout_state().items() if k != "query"})
        self.columns = [c.key for c in self.view.table.columns]
        for name in (old.column if old is not None else "", "what", "program"):
            if name in self.columns:
                self.view.table.col = self.columns.index(name)
                break
        if chosen is not None:
            at = next((n for n, r in enumerate(self.view.shown) if r["_e"].number == chosen.number), at)
        self.view.table.index = max(0, at)
        if not self.again or not events:
            self.total = len(events) if len(events) < _MOST_SHOWN else None
            self.chart = None if self.total is None or events else OverTime()

    columns: list[str] = []
    again = False

    def _counted(self, turn: int, total: int, chart: OverTime, worse: dict[_dt.datetime, int]) -> None:
        if turn == self.turn:
            self.finding, self.total, self.chart, self.worse = False, total, chart, worse
            self.bar = max(0, len(chart.bars) - 1) if not self.again or self.focus != "chart" else min(self.bar, max(0, len(chart.bars) - 1))
            if not chart.bars and self.focus == "chart":
                self.focus = "events"

    def _values(self, turn: int, counts: "Counter[tuple[Any, ...]]") -> None:
        if turn == self.turn:
            self.values = len(counts)
            self.counts = sorted(counts.items(), key=lambda x: (-x[1], [str(v) for v in x[0]]))[:_MOST_VALUES]

    def around(self, event: Event, host: bool) -> list[Event]:
        """What happened around an event, whatever the search."""
        with LogStore(self.path, create=False) as store:
            return store.around(event, host=host)

    def to_case(self, event: Event) -> None:
        """Put an event in a case."""
        from .alerts_ui import _Alerts
        of = _Alerts(self.path)
        of.app = self.app
        of._case(events=[event], title=event.message)

    # ---- narrowing
    @property
    def current(self) -> Event | None:
        """The chosen event."""
        row = self.view.current if self.view is not None else None
        return row["_e"] if row else None

    def narrow(self, exclude: bool = False) -> None:
        """Keep only what has the chosen value, or leave that out: the chosen column's, or with the counts in focus, theirs."""
        if self.focus == "counts" and self.counts:
            pairs = list(zip(self.fields, self.counts[self.at][0]))
        elif self.view is not None and self.view.current is not None:
            if self._is_time():
                return
            pairs = [(self.view.column, self.view.current.get(self.view.column))]
        else:
            return
        self.go(replace(self.search, filter=narrowed(self.search.filter, pairs, exclude)))

    def _is_time(self) -> bool:
        if self.view is None or self.view.column != "time":
            return False
        self.app.toast("the chart is for times: tab goes there, and t sets them")
        return True

    def worries(self) -> None:
        """Keep only warnings and worse, or take that off again."""
        self.go(replace(self.search, filter=only_worries(self.search.filter)))

    def zoom(self) -> None:
        """Keep only the time of the chosen bar."""
        if self.chart is None or not self.chart.bars:
            return
        first, last = self._times(self.bar)
        if self.chart.step == 1:
            self.app.toast("a second is as near as it goes")
        else:
            self.focus = "events" if self.chart.step <= 60 else "chart"
            self.go(replace(self.search, since=first.isoformat(sep=" ", timespec="seconds"), until=last.isoformat(sep=" ", timespec="seconds")))

    def _times(self, n: int) -> tuple[_dt.datetime, _dt.datetime]:
        """When a bar begins and ends."""
        assert self.chart is not None
        bars = self.chart.bars
        return bars[n][0], bars[n + 1][0] if n + 1 < len(bars) else (bars[n][0].replace(tzinfo=None) + _dt.timedelta(seconds=self.chart.step)).astimezone()

    def count_column(self) -> None:
        """Count the values of the chosen column, over all that fits. The same again puts the counts away."""
        if self.view is None or self.focus != "counts" and self._is_time():
            return
        fields = [self.view.column]
        self.fields = [] if self.fields and (self.focus == "counts" or self.fields == fields) else fields
        if self.focus == "counts":
            self.focus = "events"
        self.search = replace(self.search, by=",".join(self.fields))
        if self.fields:
            self.find()

    def turn_to(self) -> None:
        """Go to the chart, the counts or the events."""
        there = ["events", *(["chart"] if self.chart is not None and self.chart.bars and self.chart_at is not None else []), *(["counts"] if self.counts and self.counts_at is not None else [])]
        self.focus = there[(there.index(self.focus) + 1) % len(there)] if self.focus in there else "events"

    # ---- asking
    def _typed(self, text: str) -> None:
        self.typo = ""
        try:
            compile_query(text, self.names, ORDERS)
        except QueryError as e:
            self.typo = e.message + (f" ({e.hint})" if e.hint and e.hint.startswith("did") else "")

    def edit(self) -> None:
        """Change the filter. Enter searches."""
        self.typing, self.typo = True, ""
        self.input.value = self.search.filter
        self.input.cursor = len(self.search.filter)
        self.input.focused = True

    def ask_time(self) -> None:
        """Ask for the time to search."""
        def read(text: str) -> tuple[str, str]:
            since, _, until = (x.strip() for x in text.partition(" to "))
            try:
                for x in (since, until):
                    if x:
                        parse_moment(x)
            except LogError as e:
                raise ValidationError(e.message) from None
            return since, until

        def done(text: str) -> None:
            since, until = read(text)
            self.go(replace(self.search, since=since, until=until))
        now = self.search.since + (f" to {self.search.until}" if self.search.until else "")
        ask_text(self.app, "When", "1h, 7d, today, 2026-12-30, or one to another. Nothing is all of it", done, value=now, validate=read, width=72, placeholder="2026-12-01 to 2026-12-24")

    def keep(self) -> None:
        """Keep this search by name."""
        def done(name: str) -> None:
            try:
                save_search(name.strip(), self.search)
            except LogError as e:
                self.app.toast(_trouble(e), "bad")
            else:
                self.app.toast(f"kept: hearthglyph logs --search {name.strip()}")
        ask_text(self.app, "Keep this search", "A name for it, such as web-trouble", done)

    def open(self) -> None:
        """Choose a search that's kept, or one that comes with hearthglyph."""
        self.app.push(_Kept(self))

    def take(self, search: Search) -> None:
        """Search for one that's been kept."""
        try:
            self.fields = fields_in(search.by, None) if search.by else []
        except LogError as e:
            self.app.toast(_trouble(e), "bad")
            return
        self.focus = "events"
        found = replace(search, chart=False, step="", about="")
        if found == self.search:
            self.find()
        else:
            self.go(found)

    # ---- keys and the mouse
    def handle(self, ev) -> bool:
        if self.typing and isinstance(ev, (Key, Paste)):
            if ev == "escape":
                self.typing = False
            elif ev == "enter":
                if not self.typo:
                    self.typing = False
                    text = self.input.value.strip()
                    if text and text not in self.input.history:
                        self.input.history.append(text)
                    self.go(replace(self.search, filter=text))
            else:
                self.input.handle(ev)
            return True
        if isinstance(ev, Mouse):
            return self._mouse(ev)
        if not isinstance(ev, Key):
            return False
        if ev in ("=", "-") and self.focus != "chart":
            self.narrow(ev == "-")
            return True
        if ev in ("/", "backspace", "tab", "i"):                       # the table has a use for some of these too
            return False
        if ev == "escape" and self.focus != "events":
            self.focus = "events"
            return True
        if ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
            return True
        if self.focus == "chart" and self.chart is not None:
            step = {"left": -1, "right": 1, "home": -10**9, "end": 10**9, "pageup": -10, "pagedown": 10}.get(str(ev))
            if step is not None:
                self.bar = max(0, min(len(self.chart.bars) - 1, self.bar + step))
                return True
            if ev == "enter":
                self.zoom()
                return True
            if ev == "down":
                self.focus = "events"
                return True
            return False
        if self.focus == "counts" and self.counts:
            step = {"up": -1, "down": 1, "home": -10**9, "end": 10**9, "pageup": -10, "pagedown": 10}.get(str(ev))
            if step is not None:
                self.at = max(0, min(len(self.counts) - 1, self.at + step))
                return True
            if ev == "enter":
                self.narrow()
                return True
            if ev == "left":
                self.focus = "events"
                return True
            return False
        if self.view is None:
            return False
        if ev == "e" and self.total != len(self.view.rows):
            self.app.toast(f"these are the last {len(self.view.rows):,} only: hearthglyph logs --stored --format csv has them all", ttl=6)
        return self.view.handle(ev)

    def _mouse(self, ev: Mouse) -> bool:
        if self.chart_at is not None and self.chart is not None and self.chart_at.hit(ev.x, ev.y):
            if ev.action == "press" and self.chart.bars:
                n = min(len(self.chart.bars) - 1, max(0, self.chart_at.to_local(ev.x, ev.y)[0] // self._bar_width(self.chart_at.width)))
                again = self.focus == "chart" and n == self.bar
                self.focus, self.bar = "chart", n
                if again:
                    self.zoom()
            return True
        if self.counts_at is not None and self.counts and self.counts_at[0].hit(ev.x, ev.y):
            s, first = self.counts_at
            if ev.action in ("scroll_up", "scroll_down"):
                self.at = max(0, min(len(self.counts) - 1, self.at + (1 if ev.action == "scroll_down" else -1)))
            elif ev.action == "press" and (n := first + s.to_local(ev.x, ev.y)[1]) < len(self.counts):
                again = self.focus == "counts" and n == self.at
                self.focus, self.at = "counts", n
                if again:
                    self.narrow()
            return True
        if self.view is not None and self.view.handle(ev):
            if ev.action == "press":
                self.focus = "events"
            return True
        return False

    # ---- drawing
    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        self.wide = W
        self.chart_at = self.counts_at = None
        n = "…" if self.total is None else f"{self.total:,}"
        head = "searching the store…" if self.view is None else f"{n} event{'s' * (self.total != 1)}" + (f" of {self.whole:,}" if self.total != self.whole else "") + (" · ● keeping up" if self.live else " · searching…" if self.finding else "")
        x = s.text(1, 0, truncate(head, W - 2), th.title)
        if x + 6 < W:
            s.text(x, 0, truncate(f" · {self.about}" if self.about else "", W - x - 1), th.muted)
        since, until = (re.sub(r"(\d:\d\d)(?::00)?[+-]\d\d:\d\d$", r"\1", x) for x in (self.search.since, self.search.until))              # the zone is only for when clocks change
        when = f"{since} to {until}" if since and until else f"since {since}" if since else f"until {until}" if until else "all of it"
        when = truncate(one_line(when), max(10, W // 2))
        s.fill(" ", th.highlight_dim, Rect(0, 1, W, 1))
        x = s.text(1, 1, "/ ", th.accent)
        room = max(4, W - x - display_width(when) - 3)
        if self.typing:
            self.input.draw(s.sub(x, 1, room, 1))
        else:
            s.text(x, 1, truncate(one_line(self.search.filter) or "everything", room), th.text if self.search.filter else th.muted)
        s.text(W - 1 - display_width(when), 1, when, th.muted)
        y = 2
        wrong = self.typo if self.typing and self.typo and self.input.value.strip() else self.error
        if wrong:
            s.text(1, y, truncate("✖ " + one_line(wrong, 500), W - 2), th.bad)
            y += 1
        tall = 6 if H >= 32 else 4 if H >= 22 else 0
        if tall:
            self._draw_chart(s.sub(0, y, W, tall + 1))
            y += tall + 1
        low = 8 if H >= 36 else 5 if H >= 27 else 0
        side = self._side(W)
        if self.view is not None:
            self.view.focused = self.focus == "events" and not self.typing
            self._draw_events(s.sub(0, y, W - side, H - 1 - y - low))
            if low and (e := self.current) is not None:
                chosen_event(s.sub(0, H - 1 - low, W, low), e)
        if side:
            self._draw_counts(s, Rect(W - side, y, side, H - 1 - y - low))
        if self.typing:
            hints = [("enter", "search"), ("esc", "leave it"), ("↑", "ones you've typed")]
        elif self.focus == "chart":
            hints = [("←→", "a bar"), ("enter", "zoom in"), ("backspace", "back"), ("tab", "on"), ("t", "set the time")]
        elif self.focus == "counts":
            hints = [("↑↓", "a value"), ("enter", "only this"), ("-", "not this"), ("backspace", "back"), ("i", "close"), ("tab", "on")]
        else:
            hints = [("/", "filter"), ("=", "only this"), ("-", "not this"), ("i", "count"), ("tab", "chart"), ("t", "time"), ("backspace", "back"), ("?", "keys"), ("q", "quit"), ("f", "stop keeping up" if self.live else "keep up"), ("o", "open"), ("w", "keep")]
        key_hints(s, H - 1, hints)

    def _side(self, W: int) -> int:
        return min(56, W * 2 // 5) if self.fields and W >= 70 else 0

    def _draw_events(self, s: Surface) -> None:
        assert self.view is not None
        n = len(self.view.rows)
        if s.height > 3 and self.total != n:
            s.text(1, 0, truncate(f"the last {n:,} of them. Zoom in on the chart for the rest", s.width - 2), _theme().muted)
            s = s.sub(0, 1, s.width, s.height - 1)
        self.view.table.focused = self.view.focused
        self.view.table.draw(s)

    def _bar_width(self, room: int) -> int:
        return max(1, min(8, room // max(1, len(self.chart.bars)))) if self.chart is not None else 1

    def _draw_chart(self, s: Surface) -> None:
        th = _theme()
        chart = self.chart
        if chart is None or not chart.bars:
            if chart is None and not self.error:
                s.text(1, 0, "counting…", th.muted)
            return
        tall = s.height - 1
        top = max(n for _, n in chart.bars)
        left = max(5, len(f"{top:,}")) + 1
        s.text(0, 0, f"{top:>{left - 1},}", th.muted)
        s.text(0, tall - 1, f"{0:>{left - 1}}", th.muted)
        area = s.sub(left + 1, 0, s.width - left - 2, tall)
        self.chart_at = area
        wide = self._bar_width(area.width)
        for i, (t, n) in enumerate(chart.bars):
            if (i + 1) * wide > area.width:
                break
            here = self.focus == "chart" and i == self.bar
            full = max(1, round(n / top * tall * 8)) if n else 0
            bad = min(full, max(1, round(self.worse.get(t, 0) / top * tall * 8))) if self.worse.get(t) else 0
            gap = wide > 2
            for row in range(tall):
                part, red = min(8, full - row * 8), min(8, bad - row * 8)
                yy = tall - 1 - row
                if here:
                    area.fill(" ", th.highlight_dim, Rect(i * wide, yy, wide - gap, 1))
                if red > 0:
                    area.text(i * wide, yy, _BARS[red if red == part or red == 8 else max(red, 1)] * (wide - gap), th.bad)
                elif part > 0:
                    area.text(i * wide, yy, _BARS[part] * (wide - gap), th.accent if here else th.info)
        how = "%Y-%m-%d" if chart.step % 86_400 == 0 else "%Y-%m-%d %H:%M" if chart.step % 60 == 0 else "%Y-%m-%d %H:%M:%S"
        if self.focus == "chart":
            first, last = self._times(self.bar)
            n = chart.bars[self.bar][1]
            said = f"{first:{how}}" + (f" to {last:%H:%M:%S}" if chart.step < 60 else f" to {last:%H:%M}" if chart.step < 86_400 else f" to {last:%Y-%m-%d}" if chart.step > 86_400 else "")
            said += f": {n:,} event{'s' * (n != 1)}" + (f", {self.worse[first]:,} of them errors or worse" if self.worse.get(first) else "")
            s.text(left + 1, tall, truncate(said, s.width - left - 2), th.accent)
        else:
            said = f"{chart.bars[0][0]:{how}}, a bar is {age_words(chart.step)}" + (" (red: errors or worse)" if self.worse else "") + (f", {chart.without:,} don't say when" if chart.without else "")
            x = s.text(left + 1, tall, truncate(said, s.width - left - 2), th.muted)
            end = f"{chart.bars[-1][0]:{how}}"
            at = min(left + 1 + len(chart.bars) * wide, s.width - 1) - len(end)
            if at > x + 1:
                s.text(at, tall, end, th.muted)

    def _draw_counts(self, s: Surface, r: Rect) -> None:
        th = _theme()
        if r.h < 3:
            return
        focus = self.focus == "counts"
        box = panel(s, r, truncate("by " + ", ".join(one_line(f, 30) for f in self.fields), r.w - 6), focus=focus, footer=f"{self.values:,} different" if self.counts else "")
        if self.counts is None:
            box.text(0, 0, "" if self.error else "counting…", th.muted)
            return
        if not self.counts:
            box.text(0, 0, "no events fit", th.muted)
            return
        first = max(0, min(self.at - box.height // 2, len(self.counts) - box.height))
        self.counts_at = box, first
        top = self.counts[0][1]
        left = len(f"{top:,}")
        bar = 8 if box.width >= 36 else 0
        for y, (key, n) in enumerate(self.counts[first:first + box.height]):
            here = focus and first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            box.text(0, y, f"{n:>{left},}", th.selection if here else th.muted)
            if bar:
                box.text(left + 1, y, "█" * max(1, round(n / top * bar)), th.selection if here else th.info)
            text = " · ".join("it doesn't say" if v is None else one_line(f"{v:%Y-%m-%d %H:%M:%S}" if isinstance(v, _dt.datetime) else str(v), 100) for v in key)
            x = left + 1 + (bar + 1 if bar else 0)
            box.text(x, y, truncate(text, box.width - x), th.selection if here else th.muted if key == (None,) * len(key) else th.text)


class _Kept(Scene):
    """The searches there are by name, to choose one."""
    app_keys = False
    opaque = False

    def __init__(self, of: SearchScene):
        self.of = of
        self.menu = Menu(on_select=self._chosen)
        self.fill()

    def fill(self) -> None:
        self.kept = saved_searches()
        self.menu.set_items([(f"{name:<18} {one_line(s.about) if SEARCHES.get(name) == s else 'yours'}", name) for name, s in self.kept.items()], keep=True)

    def _chosen(self, item: Any) -> None:
        self.app.pop(self)
        self.of.take(self.kept[item.value])

    def handle(self, ev) -> bool:
        item = self.menu.current
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
        elif isinstance(ev, Key) and ev == "d" and item is not None:
            try:
                forget_search(item.value)
            except LogError as e:
                self.app.toast(_trouble(e), "bad")
            else:
                self.app.toast(f"forgot {item.value}")
                self.fill()
        else:
            self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        item = self.menu.current
        r = Rect(0, 0, s.width, s.height).centered(min(84, s.width - 2), min(len(self.kept) + 5, s.height - 2))
        box = panel(s, r, "Searches", focus=True, footer="enter open · d delete one of yours · esc back")
        self.menu.draw(box.sub(0, 0, box.width, max(1, box.height - 2)))
        if item is not None and box.height > 3:
            k = self.kept[item.value]
            when = " ".join(x for x in (k.since and f"since {k.since}", k.until and f"until {k.until}") if x)
            box.text(0, box.height - 1, truncate(one_line(" · ".join(x for x in (k.filter, when) if x), 300), box.width), _theme().muted)


def run_search(path: "str | os.PathLike[str] | None" = None, search: Search = Search(), **app_options: Any) -> None:
    """Open the search screen."""
    app = App(SearchScene(path, search), title="logs", **app_options)
    app.keymap.standard()
    app.run()
