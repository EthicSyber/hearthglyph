"""The screens for cases: the list, and one case with its alerts, events and notes."""
from __future__ import annotations

import os
from typing import Any, Callable, Iterable

from ..errors import HearthglyphException, ValidationError
from ..term import App, Keymap, Menu, RecordView, Scene, ask_text, key_hints, panel
from ..term.app import confirm
from ..term.buffer import Surface
from ..term.dialogs import pick_file
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .alerts_ui import AlertScene, _Alerts, _who
from .cases import Case, Cases, CaseThing, _facts, save_case
from .detect_ui import _style
from .logs import Event, one_line
from .logs_ui import EventScene, _short_time, _trouble
from .logstore import Alert, LogStore

__all__ = ["CasesScene", "CaseScene", "run_cases"]


def _needed(text: str) -> None:
    if not text.strip():
        raise ValidationError("it can't be empty")


class _Pick(Scene):
    """Which case to put something in: a new one, or one that's open."""
    app_keys = False
    opaque = False

    def __init__(self, cases: list[Case], chosen: Callable[[int], None]) -> None:
        self.chosen = chosen
        self.menu = Menu([("a new case…", 0)] + [(f"{c.number}  {one_line(c.title, 100)}", c.number) for c in cases if c.closed is None], on_select=self._select)

    def _select(self, item: Any) -> None:
        self.app.pop(self)
        self.chosen(item.value)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
        else:
            self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        r = Rect(0, 0, s.width, s.height).centered(min(76, s.width - 2), min(len(self.menu.items) + 2, s.height - 2))
        self.menu.draw(panel(s, r, "Put it in a case", focus=True, footer="enter choose · esc back"))


def put_in_case(of: _Alerts, alerts: Iterable[Alert] = (), events: Iterable[Event] = (), title: str = "", after: Callable[[], None] = lambda: None) -> None:
    """Ask which case to put alerts or events in, or for the title of a new one, and do it."""
    alerts, events = list(alerts), list(events)

    def put(number: int) -> None:
        def done(n: int) -> None:
            of.app.toast(f"put in case {number}" if n else f"it's in case {number} already")
            after()

        def made(case: Case) -> None:
            of.app.toast(f"case {case.number} begun")
            after()
        if number:
            of._do(lambda store: Cases(store).add(number, alerts, events), done)
        else:
            ask_text(of.app, "A new case", "What is it about?", lambda text: of._do(lambda store: Cases(store).new(text, alerts, events), made), value=one_line(title, 100), validate=_needed, width=76)
    of._do(lambda store: Cases(store).all(), lambda cases: of.app.push(_Pick(cases, put)))


class CasesScene(_Alerts):
    """The cases there are, those that are open first. Enter opens one, ``m`` makes a new one and ``D`` deletes one.

    :param path: the store's file (this account's own unless you say)
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None) -> None:
        super().__init__(path)
        self.view: RecordView | None = None
        self.keymap = Keymap(name="Cases")
        for name, do, key in (("Begin a new case", self.make, "m"), ("Delete it", self.delete, "D"), ("Read them again", self.refresh, "r")):
            self.keymap.add(name, do, key, group="Cases")

    def on_enter(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        """Read the cases again."""
        self._do(lambda store: Cases(store).all(), self._fill)

    def _fill(self, cases: list[Case]) -> None:
        old = self.view
        rows = [{"case": c.number, "title": one_line(c.title), "state": "closed" if c.closed else "open", "alerts": c.counts.get("alert", 0), "events": c.counts.get("event", 0),
                 "notes": c.counts.get("note", 0), "changed": c.changed.astimezone(), "_c": c} for c in cases]
        self.view = view = RecordView(("case", "title", "state", "alerts", "events", "notes", "changed"), rows, app=self.app, title="Cases", hide_empty=False)
        for column in view.table.columns:
            if column.key == "changed":
                column.fmt, column.width = _short_time, 19
            elif column.key == "title":
                column.width = "*"
        view.table.empty_text = "no cases yet: m makes one, and so does c on an alert or an event"
        view.table.on_select = lambda row: self.app.push(CaseScene(self.path, row["_c"].number, self.refresh))
        view.focused = True
        if old is not None:
            view.restore_layout(old.layout_state())
            view.table.index = max(0, min(old.table.index, len(view.shown) - 1))

    @property
    def current(self) -> Case | None:
        """The chosen case."""
        row = self.view.current if self.view is not None else None
        return row["_c"] if row else None

    def make(self) -> None:
        """Begin a new case."""
        ask_text(self.app, "A new case", "What is it about?", lambda text: self._do(lambda store: Cases(store).new(text), lambda case: self.app.push(CaseScene(self.path, case.number, self.refresh))),
                 validate=_needed, width=76)

    def delete(self) -> None:
        """Delete the chosen case, if you're sure."""
        c = self.current
        if c is not None:
            confirm(self.app, "Delete this case?", f"{one_line(c.title, 200)}\n\nIts notes and the copies in it are gone for good. The alerts and events in the store stay.",
                    lambda: self._do(lambda store: Cases(store).delete(c.number), lambda _: self.refresh()), yes="Delete", no="Keep")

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
        if self.view is None:
            s.text(1, 0, "reading the cases…", _theme().muted)
        else:
            self.view.draw(s.sub(0, 0, s.width, s.height - 1))
        key_hints(s, s.height - 1, [("enter", "open it"), ("m", "make a new one"), ("D", "delete"), ("/", "filter"), ("?", "keys"), ("q", "back" if len(self.app.stack) > 1 else "quit")])


class CaseScene(_Alerts):
    """A case: what's known about it, and below that the alerts, events and notes in it, in the order they happened, with the chosen one in full. Enter shows an alert with its events, or an
    event with what happened around it. ``w`` writes a note, ``x`` takes the chosen thing out, ``o`` closes the case or opens it again, ``t`` gives it another title and ``p`` saves it as a
    report."""

    def __init__(self, path: "str | os.PathLike[str] | None", number: int, changed: Callable[[], None] = lambda: None) -> None:
        super().__init__(path)
        self.number, self.changed = number, changed
        self.case: Case | None = None
        self.at = 0
        self.keymap = Keymap(name="Case")
        for name, do, key in (("The alert or the event", self.open, "enter"), ("Write a note", self.write, "w"), ("Take it out of the case", self.take_out, "x"),
                              ("Close the case, or open it again", self.close, "o"), ("Another title", self.rename, "t"), ("Save a report", self.save, "p")):
            self.keymap.add(name, do, key, group="Case")

    def on_enter(self) -> None:
        self._read()

    def _read(self, _: Any = None, last: bool = False) -> None:
        number = self.number

        def done(case: Case) -> None:
            here = self.current
            self.case = case
            numbers = [t.number for t in case.things]
            self.at = (numbers.index(max(numbers)) if last and numbers else numbers.index(here.number) if here is not None and here.number in numbers else max(0, min(self.at, len(numbers) - 1)))
        self._do(lambda store: Cases(store).get(number), done)

    def _change(self, work: Callable[[Cases], Any], last: bool = False) -> None:
        def done(_: Any) -> None:
            self._read(last=last)
            self.changed()
        self._do(lambda store: work(Cases(store)), done)

    @property
    def current(self) -> CaseThing | None:
        """The chosen thing."""
        return self.case.things[self.at] if self.case is not None and self.case.things else None

    def open(self) -> None:
        """Show the chosen alert or event."""
        t = self.current
        if t is None or t.kind == "note":
            return
        if t.alert is not None:
            self.app.push(AlertScene(self.path, t.alert, self._read, t.events))
        else:
            e = t.events[0]
            self.app.push(EventScene(e, self._near))

    def _near(self, event: Event, host: bool) -> list[Event]:
        """What happened around an event, which the store may not have any more."""
        with LogStore(self.path, create=False) as store:
            got = store.around(event, host=host)
        return [event if e.number == event.number else e for e in got] if any(e.number == event.number for e in got) else [event]

    def write(self) -> None:
        """Write a note."""
        ask_text(self.app, "A note", "What did you find out, or do?", lambda text: self._change(lambda cases: cases.note(self.number, text), last=True), validate=_needed, width=76)

    def take_out(self) -> None:
        """Take the chosen thing out of the case."""
        t = self.current
        if t is None:
            return

        def go() -> None:
            self._change(lambda cases: cases.take_out(self.number, t.number))
        if t.kind == "note":
            confirm(self.app, "Delete this note?", one_line(t.text, 300), go, yes="Delete", no="Keep")
        else:
            go()

    def close(self) -> None:
        """Close the case, with what came of it, or open it again."""
        if self.case is None:
            return
        if self.case.closed:
            self._change(lambda cases: cases.reopen(self.number))
        else:
            ask_text(self.app, "Close the case", "What came of it? Its alerts are then marked as looked at", lambda text: self._change(lambda cases: cases.close(self.number, text)),
                     width=76, placeholder="it was the backup's old password")

    def rename(self) -> None:
        """Give the case another title."""
        if self.case is not None:
            ask_text(self.app, "Another title", "What is it about?", lambda text: self._change(lambda cases: cases.rename(self.number, text)), value=self.case.title, validate=_needed, width=76)

    def save(self) -> None:
        """Save the case as a report."""
        case = self.case
        if case is None:
            return

        def done(path: Any) -> None:
            try:
                saved = save_case(case, path)
            except HearthglyphException as e:
                self.app.toast(_trouble(e), "bad")
            else:
                self.app.toast(f"saved as {saved.name}")
        pick_file(self.app, mode="save", patterns=["*.html", "*.md", "*.json"], name=f"case-{case.number}.html", on_pick=done)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            step = 1 if ev.action == "scroll_down" else -1
        elif not isinstance(ev, Key):
            return False
        elif ev in ("escape", "q", "left"):
            self.app.pop(self)
            return True
        else:
            step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(str(ev), 0)
            if not step:
                return False
        self.at = max(0, min(len(self.case.things) - 1 if self.case is not None else 0, self.at + step))
        return True

    @staticmethod
    def _line(t: CaseThing) -> str:
        if t.alert is not None:
            return f"alert  {t.alert.level}: {one_line(t.alert.rule)}" + (f" · {one_line(_who(t.alert))}" if _who(t.alert) else "")
        return f"note   {one_line(t.text)}" if t.kind == "note" else f"event  {one_line(t.events[0].host)}: {one_line(t.events[0].message)}"

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        case = self.case
        if case is None:
            s.text(1, 0, "reading the case…", th.muted)
            return
        facts = [x for k, v in _facts(case) for x in wrap(f"{k}: {one_line(v, 1000)}", W - 4)][:max(1, H // 4)]
        box = panel(s, Rect(0, 0, W, len(facts) + 2), one_line(f"Case {case.number}: {case.title}", W - 6))
        for y, text in enumerate(facts):
            box.text(0, y, text, th.text)
        top = len(facts) + 2
        low = max(5, (H - 1 - top) // 3)
        n = len(case.things)
        box = panel(s, Rect(0, top, W, H - 1 - top - low), f"What's in it: {n:,}")
        if not n:
            box.text(0, 0, truncate("nothing yet: w writes a note, and c on an alert or an event puts it here", box.width), th.muted)
        first = max(0, min(self.at - box.height // 2, n - box.height))
        for y, t in enumerate(case.things[first:first + box.height]):
            here = first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            style = th.selection if here else th.accent if t.kind == "note" else _style(t.alert.level) if t.alert is not None else th.text
            box.text(0, y, truncate(f"{_short_time(t.when.astimezone())}  {self._line(t)}", box.width), style)
        now = self.current
        box = panel(s, Rect(0, H - 1 - low, W, low), {"alert": "The alert", "event": "The event", "note": "The note"}[now.kind] if now is not None else "")
        if now is not None:
            words = [now.text] if now.kind == "note" else [now.events[0].message] if now.alert is None else [now.alert.rule, now.alert.text or now.alert.message, now.alert.about.get("description", "")]
            lines = [x for text in words if text for part in text.split("\n") for x in wrap(one_line(part, 2000), box.width) or [""]]
            for y, text in enumerate(lines[:box.height]):
                box.text(0, y, text, th.text)
        key_hints(s, H - 1, [("enter", "all of it"), ("w", "write a note"), ("x", "take out"), ("o", "open again" if case.closed else "close it"), ("p", "save a report"), ("t", "title"), ("esc", "back")])


def run_cases(path: "str | os.PathLike[str] | None" = None, **app_options: Any) -> None:
    """Open the cases screen."""
    app = App(CasesScene(path), title="cases", **app_options)
    app.keymap.standard()
    app.run()
