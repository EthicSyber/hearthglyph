"""The ``hearthglyph detect --alerts`` screens: what the rules found while logs were gathered, one alert with the events behind it, what's normal here, and which computer, account or
address stands out."""
from __future__ import annotations

import os
from typing import Any, Callable

from ..errors import ValidationError
from ..term import App, Keymap, Menu, RecordView, Scene, ask_text, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.logs import QueryError
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .alerts import normal_choices
from .detect_ui import _event_line, _style
from .logs import Event, _fits, one_line
from .logs_ui import EventScene, _aside, _short_time, _trouble
from .logstore import Alert, LogStore, Normal
from .risk import Risk, risk_scores
from .sigma import RULE_LEVELS
from .tryrule import log_sample

__all__ = ["AlertsScene", "AlertScene", "NormalScene", "RisksScene", "run_alerts", "run_risks"]

_COLUMNS = ("level", "events", "rule", "last", "about", "computer", "user", "address", "state")
_WHICH = {"new": "To look at", "all": "All, those you've looked at too", "normal": "Put away as normal here"}


def _state(a: Alert) -> str:
    return "normal" if a.normal else "done" if a.done else "new"


def _who(a: Alert) -> str:
    return ", ".join(x for x in (a.user, a.address, a.host) if x)


def _when(a: Alert) -> str:
    return _short_time(a.first.astimezone()) + (f" to {_short_time(a.last.astimezone())}" if a.last != a.first else "")


class _Alerts(Scene):
    """What the screens about alerts can do with one."""

    def __init__(self, path: "str | os.PathLike[str] | None") -> None:
        self.path = path

    def _do(self, work: Callable[[LogStore], Any], done: Callable[[Any], None]) -> None:
        """Do something with the store in the background."""
        def go() -> Any:
            with LogStore(self.path, create=False) as store:
                return work(store)
        _aside(self.app, go, done, lambda e: self.app.toast(_trouble(e), "bad"))

    def around(self, event: Event, host: bool) -> list[Event]:
        """What happened around an event."""
        with LogStore(self.path, create=False) as store:
            return store.around(event, host=host)

    def _mark(self, a: Alert, after: Callable[[], None]) -> None:
        self._do(lambda store: store.set_done([a], not a.done), lambda _: after())

    def _normal(self, a: Alert, after: Callable[[], None]) -> None:
        """Ask what about an alert is normal here, and why, and write it down."""
        if a.normal:
            self.app.toast("it's put away as normal here already: N shows what is, and takes it back")
            return

        def write(where: str, because: str) -> None:
            def done(got: tuple[Normal, int]) -> None:
                n = got[1]
                self.app.toast(f"{n:,} alert{'s' * (n != 1)} put away. N shows what's normal here, and takes it back" if n else "from now on. This alert has events that don't fit, so it stays")
                after()
            self._do(lambda store: store.add_normal(a, where, because), done)

        def chosen(where: str) -> None:
            ask_text(self.app, "Why is that normal here?", "For when you read it later. It may be empty", lambda text: write(where, text), width=72, placeholder="the backup signs in every night")

        def show(events: list[Event]) -> None:
            self.app.push(_Choose(a, normal_choices(a, events), chosen))
        self._do(lambda store: store.alert_events(a.number), show)

    def _respond(self, a: Alert) -> None:
        from .respond_ui import RespondScene
        self.app.push(RespondScene(self.path, a))

    def _case(self, alerts: "list[Alert]" = [], events: "list[Event]" = [], title: str = "", after: Callable[[], None] = lambda: None) -> None:      # noqa: B006 - they're only read
        from .cases_ui import put_in_case
        put_in_case(self, alerts, events, title, after)


class AlertsScene(_Alerts):
    """The alerts that are kept in a store, the most serious first, with the chosen one below. Enter shows it with the events behind it. ``d`` says that you've looked at it, so that it's
    put out of sight until something's added to it. ``n`` says that it's normal here: you choose what about it is, and it raises no alert any more. ``N`` shows all that is normal here, and
    takes it back. ``a`` goes from those to look at, to all of them, to those put away. ``r`` shows which computer, account or address stands out, ``c`` puts the alert in a case and ``C`` shows
    the cases. ``L`` shows the lists of known bad addresses, names and files, and ``o`` sets up how you're told of new alerts. ``w`` says what to check about the alert, and what could be done. New alerts appear by themselves while a collector runs.

    :param path: the store's file (this account's own unless you say)
    :param read: gives the alerts to show, from the store: all of them unless you say
    :param about: what they're about, if they aren't all of them
    :param which: those to begin with: ``new``, ``all`` or ``normal``
    """

    def __init__(self, path: "str | os.PathLike[str] | None" = None, read: Callable[[LogStore], list[Alert]] = lambda store: store.alerts(normal=True), about: str = "",
                 which: str = "new") -> None:
        super().__init__(path)
        self.read, self.about = read, about
        self.which = which
        self.alerts: list[Alert] | None = None
        self.watched = True                                            # whether rules have ever watched the store
        self.error = ""
        self.view: RecordView | None = None
        self.stamp: object = None
        self.busy = self.ticking = False
        self.keymap = Keymap(name="Alerts")
        for name, do, key in (("You've looked at it, or you haven't", self.done, "d"), ("It's normal here", self.normal, "n"), ("What's normal here", self.normals, "N"),
                              ("Those to look at, all, or those put away", self.turn, "a"), ("Which computer, account or address stands out", self.risks, "r"),
                              ("Put it in a case", self.case, "c"), ("The cases", self.cases, "C"), ("The lists of known bad addresses, names and files", self.lists, "L"),
                              ("How to be told of new ones", self.notify, "o"), ("What to check, and what could be done", self.respond, "w")):
            self.keymap.add(name, do, key, group="Alerts")

    def on_enter(self) -> None:
        if not self.ticking:
            self.ticking = True
            self.app.every(2.0, self._look)
        if self.view is None:
            self.refresh()

    def refresh(self) -> None:
        """Read the alerts again."""
        self.stamp = None
        self._look()

    def _look(self) -> None:
        """Read the alerts, if there's anything new."""
        if self.busy or self not in self.app.stack:
            return
        self.busy = True
        stamp, path, read = self.stamp, self.path, self.read

        def work() -> Any:
            with LogStore(path, create=False) as store:
                now = store.alerts_stamp
                return (now, None, True) if now == stamp else (now, read(store), store.noted("rules have seen") is not None)

        def done(got: Any) -> None:
            self.busy, self.error = False, ""
            self.stamp = got[0]
            if got[1] is not None:
                self.alerts, self.watched = got[1], got[2]
                self._fill()

        def failed(e: BaseException) -> None:
            self.busy, self.error = False, _trouble(e)
        _aside(self.app, work, done, failed)

    def _fill(self) -> None:
        assert self.alerts is not None
        old, chosen = self.view, self.current
        fits = {"new": lambda a: not a.normal and not a.done, "all": lambda a: not a.normal, "normal": lambda a: a.normal}[self.which]
        mine = sorted((a for a in self.alerts if fits(a)), key=lambda a: (-RULE_LEVELS.index(a.level), -a.last.timestamp()))
        rows = [{"level": a.level, "events": a.count, "rule": one_line(a.rule), "last": a.last.astimezone(), "about": one_line(_who(a)) or None, "computer": one_line(a.host) or None,
                 "user": one_line(a.user) or None, "address": one_line(a.address) or None, "state": _state(a), "_a": a} for a in mine]
        self.view = view = RecordView(_COLUMNS, rows, app=self.app, title=(f"{one_line(self.about, 80)} · " if self.about else "") + _WHICH[self.which], orders={"level": {x: n for n, x in enumerate(RULE_LEVELS)}})
        for column in view.table.columns:
            if column.key == "last":
                column.fmt, column.width = _short_time, 19
            elif column.key == "rule":
                column.width = "*"
            elif column.key == "state":
                column.width = 6
            elif column.key == "about":
                column.width = max(5, min(30, max((len(r["about"] or "") for r in rows), default=0)))
        state: dict[str, Any] = {"columns": ["level", "events", "rule", "last", "about", *(["state"] if self.which == "all" else [])]}
        if old is not None:
            before = old.layout_state()
            state.update({k: before[k] for k in ("sort", "reverse", "query", "summary") if k in before})
        view.restore_layout(state)
        view.table.empty_text = self._nothing()
        view.table.on_select = lambda row: self.app.push(AlertScene(self.path, row["_a"], self.refresh))
        view.focused = True
        if old is not None:
            at = next((n for n, r in enumerate(view.shown) if chosen is not None and r["_a"].number == chosen.number), None)
            view.table.index = max(0, min(len(view.shown) - 1, at if at is not None else old.table.index))

    def _nothing(self) -> str:
        if not self.watched:
            return "no rules have watched this store yet: hearthglyph logs --collect gathers events, with rules watching"
        if self.which == "normal":
            return "no alert was put away as normal here"
        return "nothing to look at" + (": a shows those you've looked at" if self.which == "new" and any(a.done and not a.normal for a in self.alerts or ()) else "")

    @property
    def current(self) -> Alert | None:
        """The chosen alert."""
        row = self.view.current if self.view is not None else None
        return row["_a"] if row else None

    def done(self) -> None:
        """Say that you've looked at the chosen alert, or that you haven't."""
        if self.current is not None and not self.current.normal:
            self._mark(self.current, self.refresh)

    def normal(self) -> None:
        """Say that what the chosen alert found is normal here."""
        if self.current is not None:
            self._normal(self.current, self.refresh)

    def normals(self) -> None:
        """Show what's normal here."""
        self.app.push(NormalScene(self.path, self.refresh))

    def respond(self) -> None:
        """Show what to check about the chosen alert, and what could be done."""
        if self.current is not None:
            self._respond(self.current)

    def risks(self) -> None:
        """Show which computer, account or address stands out."""
        self.app.push(RisksScene(self.path))

    def case(self) -> None:
        """Put the chosen alert in a case."""
        if self.current is not None:
            self._case([self.current], title=self.current.rule)

    def cases(self) -> None:
        """Show the cases."""
        from .cases_ui import CasesScene
        self.app.push(CasesScene(self.path))

    def lists(self) -> None:
        """Show the lists of known bad things."""
        from .knownbad_ui import BadListsScene
        self.app.push(BadListsScene())

    def notify(self) -> None:
        """Show how you're told of new alerts."""
        from .notify_ui import NotifyScene
        self.app.push(NotifyScene())

    def turn(self) -> None:
        """Show those to look at, all of them, or those put away."""
        names = list(_WHICH)
        self.which = names[(names.index(self.which) + 1) % len(names)]
        if self.alerts is not None:
            self._fill()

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
        if self.alerts is not None:
            new = [a for a in self.alerts if not a.normal and not a.done]
            bad = sum(a.level in ("critical", "high") for a in new)
            s.text(1, 0, truncate(f"{len(new):,} alert{'s' * (len(new) != 1)} to look at" + (f", {bad:,} of them high or critical" if bad else ""), W - 2), th.title)
            y = 1
        if self.error:
            s.text(1, y, truncate("✖ " + one_line(self.error), W - 2), th.bad)
            y += 1
        if self.view is None:
            if not self.error:
                s.text(1, y, "reading the alerts…", th.muted)
        else:
            low = 9 if H >= 22 else 0
            self.view.draw(s.sub(0, y, W, H - 1 - y - low))
            a = self.current
            if low and a is not None:
                box = panel(s, Rect(0, H - 1 - low, W, low), one_line(a.rule, W - 6))
                lines = [(x, looks) for text, looks in ((f"{a.level}, {a.count:,} event{'s' * (a.count != 1)}, {_when(a)}" + (f", {_state(a)}" if _state(a) != "new" else ""), _style(a.level)),
                                                        (a.text, th.text), (a.message, th.text), (a.about.get("description", ""), th.muted)) if text for x in wrap(one_line(text, 600), box.width)]
                for n, (text, style) in enumerate(lines[:box.height]):
                    box.text(0, n, text, style)
        key_hints(s, H - 1, [("enter", "its events"), ("w", "what to do"), ("d", "looked at"), ("n", "normal here"), ("c", "to a case"), ("r", "who stands out"), ("C", "cases"), ("L", "lists"), ("o", "notifications"), ("a", "which"), ("?", "keys"), ("q", "back" if len(self.app.stack) > 1 else "quit")])


class AlertScene(_Alerts):
    """One alert: what it's about and what its rule says, and below it the events behind it. Enter shows the chosen event in full, with what happened around it. ``w``, ``d``, ``n`` and ``c`` do what
    they do in the list, and ``e`` opens its rule in the editor.

    :param events: the events behind it, if the store may not have them any more
    """

    def __init__(self, path: "str | os.PathLike[str] | None", alert: Alert, changed: Callable[[], None] = lambda: None, events: "list[Event] | None" = None) -> None:
        super().__init__(path)
        self.alert, self.changed = alert, changed
        self.events = events
        self.cases: list[int] = []
        self.at = max(0, len(events or ()) - 1)
        self.top = 0
        self.keymap = Keymap(name="Alert")
        for name, do, key in (("The event in full, and what happened around it", self.open, "enter"), ("You've looked at it, or you haven't", self.done, "d"),
                              ("It's normal here", self.normal, "n"), ("What's normal here", self.normals, "N"), ("Put it in a case", self.case, "c"), ("What to check, and what could be done", self.respond, "w"),
                              ("Change its rule, in the editor", self.edit, "e")):
            self.keymap.add(name, do, key, group="Alert")

    def on_enter(self) -> None:
        if self.events is None:
            self._read()
        elif not self.cases:
            from .cases import Cases
            self._do(lambda store: Cases(store).of(self.alert), lambda got: setattr(self, "cases", got))

    def _read(self) -> None:
        from .cases import Cases
        number = self.alert.number

        def done(got: tuple[Alert, list[Event], list[int]]) -> None:
            first = self.events is None
            self.alert, self.events, self.cases = got
            self.at = max(0, len(self.events) - 1) if first else min(self.at, max(0, len(self.events) - 1))
        self._do(lambda store: (store.alert(number), store.alert_events(number), Cases(store).of(self.alert)), done)

    def _after(self) -> None:
        self._read()
        self.changed()

    def open(self) -> None:
        """Show the chosen event in full."""
        if self.events:
            self.app.push(EventScene(self.events[self.at], self.around, lambda e: self._case(events=[e], title=e.message)))

    def done(self) -> None:
        """Say that you've looked at it, which goes back to the list, or that you haven't."""
        if self.alert.normal:
            return
        was = self.alert.done

        def after() -> None:
            self._after()
            if not was and self.app.scene is self:
                self.app.pop(self)
        self._mark(self.alert, after)

    def normal(self) -> None:
        """Say that it's normal here."""
        self._normal(self.alert, self._after)

    def normals(self) -> None:
        """Show what's normal here."""
        self.app.push(NormalScene(self.path, self._after))

    def respond(self) -> None:
        """Show what to check about it, and what could be done."""
        self._respond(self.alert)

    def edit(self) -> None:
        """Open its rule in the editor."""
        from .detect_ui import edit_rule
        from .sigma import SigmaRule
        edit_rule(self.app, SigmaRule(self.alert.rule, id=self.alert.about.get("id", ""), path=self.alert.about.get("path", "")), lambda: log_sample(store=self.path))

    def case(self) -> None:
        """Put it in a case."""
        self._case([self.alert], title=self.alert.rule, after=self._read)

    def lines(self) -> list[tuple[str, str]]:
        """What's shown above the events, and what each line is: ``title``, ``level``, ``head``, ``text`` or ``muted``."""
        a, about = self.alert, self.alert.about
        out = [("title", a.rule), ("level", a.level + (f", by {about['author']}" if about.get("author") else "") + (f" ({about['status']})" if about.get("status") else "")
                                   + {"new": "", "done": ", and you've looked at it", "normal": ", and it's put away as normal here"}[_state(a)])]
        out += [("text", _when(a) + "".join(f" · {x}" for x in (a.host, a.user, a.address) if x))]
        out += [("text", f"in case {' and '.join(map(str, self.cases))}")] if self.cases else []
        out += [("text", a.text)] if a.text else []
        out += [("text", ""), ("text", about["description"])] if about.get("description") else []
        out += [("text", ""), ("head", "What else can set it off")] + [("text", x) for x in about["false_positives"]] if about.get("false_positives") else []
        out += [("text", ""), ("head", "What its rule looks for")] + [("text", f"{about.get('for', '')}, when: {about['condition']}")] if about.get("condition") else []
        rest = [*about.get("references", ()), ", ".join(about.get("tags", ())), f"id {about['id']}" if about.get("id") else "", about.get("path", "")]
        return out + [("text", ""), *(("muted", x) for x in rest if x)] if any(rest) else out

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            self.top = max(0, self.top + (3 if ev.action == "scroll_down" else -3))
            return True
        if not isinstance(ev, Key):
            return False
        last = max(0, len(self.events or ()) - 1)
        if ev in ("up", "down"):
            self.at = max(0, min(last, self.at + (1 if ev == "down" else -1)))
        elif ev in ("home", "end"):
            self.at = 0 if ev == "home" else last
        elif ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (8 if ev == "pagedown" else -8))
        elif ev in ("escape", "q", "left"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        a = self.alert
        low = max(6, (H - 1) // 2)
        box = panel(s, Rect(0, 0, W, H - 1 - low), "The alert")
        looks = {"title": th.title, "level": _style(a.level), "head": th.title, "text": th.text, "muted": th.muted}
        lines = [(x, looks[kind]) for kind, text in self.lines() for part in str(text).split("\n") for x in wrap(one_line(part, 2000), box.width) or [""]]
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, text, style)
        events = self.events or []
        kept = len(events)
        box = panel(s, Rect(0, H - 1 - low, W, low), f"{a.count:,} event{'s' * (a.count != 1)}" + (f", the last {kept:,} of them here" if 0 < kept < a.count else ""))
        if not events:
            box.text(0, 0, truncate("reading them…" if self.events is None else "the store doesn't have them any more", box.width), th.muted)
        first = max(0, min(self.at - box.height // 2, kept - box.height))
        for y in range(min(box.height, kept)):
            here = first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            box.text(0, y, truncate(_event_line(events[first + y], W), box.width), th.selection if here else th.text)
        key_hints(s, H - 1, [("↑↓", "the events"), ("enter", "in full, and around it"), ("w", "what to do"), ("d", "looked at" if not a.done else "not looked at"), ("n", "normal here"), ("c", "to a case"), ("e", "change the rule"), ("pgup/pgdn", "scroll"), ("esc", "back")])


class _Choose(Scene):
    """What about an alert is normal here: it's chosen from the most exact to everything, or written."""
    app_keys = False
    opaque = False

    def __init__(self, alert: Alert, choices: list[tuple[str, str]], chosen: Callable[[str], None]) -> None:
        self.alert, self.chosen = alert, chosen
        self.choices = choices
        self.menu = Menu([(one_line(words, 200), n) for n, (words, _) in enumerate(choices)] + [("a filter of your own…", -1)], on_select=self._select)

    def _select(self, item: Any) -> None:
        self.app.pop(self)
        if item.value >= 0:
            self.chosen(self.choices[item.value][1])
            return

        def read(text: str) -> None:
            try:
                _fits(text)
            except QueryError as e:
                raise ValidationError(e.message) from None
            if not text.strip():
                raise ValidationError("say what has to fit")
        ask_text(self.app, "What's normal here", "A filter that every event has to fit, as for the logs", self.chosen, value=self.choices[0][1], validate=read, width=90)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.app.pop(self)
        else:
            self.menu.handle(ev)
        return True

    def draw(self, s: Surface) -> None:
        s.recolor("dim")
        th, item = _theme(), self.menu.current
        r = Rect(0, 0, s.width, s.height).centered(min(90, s.width - 2), min(len(self.choices) + 8, s.height - 2))
        box = panel(s, r, "Normal here", focus=True, footer="enter choose · esc back")
        box.text(0, 0, truncate(f"No more alerts from “{one_line(self.alert.rule)}”:", box.width), th.text)
        self.menu.draw(box.sub(0, 1, box.width, max(1, box.height - 4)))
        if item is not None and item.value >= 0 and box.height > 5:
            where = self.choices[item.value][1]
            for y, text in enumerate(wrap(f"when every event in it fits: {where}" if where else "whatever it finds. Fewer is safer: somebody else's trouble would be missed too", box.width)[:2]):
                box.text(0, box.height - 2 + y, truncate(text, box.width), th.muted if where else th.warn)


class NormalScene(_Alerts):
    """What's normal here, and so raises no alert: each with why, since when and how often that kept an alert back. ``t`` takes the chosen one back."""

    def __init__(self, path: "str | os.PathLike[str] | None", changed: Callable[[], None] = lambda: None) -> None:
        super().__init__(path)
        self.changed = changed
        self.got: list[Normal] | None = None
        self.at = 0
        self.keymap = Keymap(name="Normal here")
        self.keymap.add("Take it back", self.take_back, "t", group="Normal here")

    def on_enter(self) -> None:
        self._read()

    def _read(self) -> None:
        def done(got: list[Normal]) -> None:
            self.got, self.at = got, max(0, min(self.at, len(got) - 1))
        self._do(lambda store: store.normals(), done)

    def take_back(self) -> None:
        """Say that the chosen one isn't normal after all."""
        if not self.got:
            return
        number = self.got[self.at].number

        def done(n: int) -> None:
            self.app.toast("taken back" + (f", and {n:,} alert{'s are' if n != 1 else ' is'} there again" if n else "") + ". What was kept back stays so")
            self._read()
            self.changed()
        self._do(lambda store: store.remove_normal(number), done)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            step = 1 if ev.action == "scroll_down" else -1
        elif not isinstance(ev, Key):
            return False
        elif ev in ("escape", "q", "left", "N"):
            self.app.pop(self)
            return True
        else:
            step = {"up": -1, "down": 1, "pageup": -5, "pagedown": 5, "home": -10**9, "end": 10**9}.get(str(ev), 0)
            if not step:
                return False
        self.at = max(0, min(len(self.got or ()) - 1, self.at + step))
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        got = self.got or []
        box = panel(s, Rect(0, 0, s.width, s.height - 1), f"What's normal here: {len(got):,}")
        if not got:
            for y, text in enumerate(wrap("reading it…" if self.got is None else "Nothing yet. On an alert, n says that what it found is normal here: then it raises no alert any more, and it's "
                                          "written down here, where you can take it back.", box.width)):
                box.text(0, y, text, th.muted)
        lines: list[tuple[str, Any, int]] = []
        for n, x in enumerate(got):
            lines += [(part, th.selection if n == self.at else th.title, n) for part in wrap(one_line(x.rule, 400), box.width)]
            lines += [("  " + part, th.text, n) for part in wrap(one_line(x.filter or "always, whatever it finds", 2000), box.width - 2)]
            kept = f"kept back {x.times:,} time{'s' * (x.times != 1)}, the last {_short_time(x.last.astimezone())}" if x.times and x.last else "has kept nothing back yet"
            lines += [("  " + part, th.muted, n) for part in wrap(one_line((f"{x.because} · " if x.because else "") + f"since {x.made.astimezone():%Y-%m-%d} · {kept}", 600), box.width - 2)] + [("", th.text, n)]
        first = next((i for i, x in enumerate(lines) if x[2] == self.at), 0)
        last = max((i for i, x in enumerate(lines) if x[2] == self.at), default=0)
        top = max(0, min(first, max(last - box.height + 1, first - box.height // 2)), min(first, last - box.height + 1))
        for y, (text, style, _) in enumerate(lines[top:top + box.height]):
            box.text(0, y, text, style)
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("t", "take it back"), ("esc", "back")])


class RisksScene(_Alerts):
    """Which computer, account or address stands out, the highest score first, with what each rule adds to the chosen one's below. Enter shows the alerts about it, and ``c`` puts them all in a
    case."""

    def __init__(self, path: "str | os.PathLike[str] | None" = None) -> None:
        super().__init__(path)
        self.risks: list[Risk] | None = None
        self.view: RecordView | None = None
        self.keymap = Keymap(name="Who stands out")
        self.keymap.add("Put its alerts in a case", self.case, "c", group="Who stands out")
        self.keymap.add("Work it out again", self.refresh, "r", group="Who stands out")

    def on_enter(self) -> None:
        if self.risks is None:
            self.refresh()

    def refresh(self) -> None:
        """Work the scores out again."""
        self._do(lambda store: risk_scores(store.alerts()), self._fill)

    def _fill(self, risks: list[Risk]) -> None:
        self.risks = risks
        rows = [{"score": round(r.score), "level": r.level, "what": r.kind, "name": one_line(r.name), "rules": len(r.parts), "alerts": len(r.alerts), "last": r.last.astimezone(), "_r": r} for r in risks]
        self.view = view = RecordView(("score", "level", "what", "name", "rules", "alerts", "last"), rows, app=self.app, title="Who stands out", orders={"level": {x: n for n, x in enumerate(RULE_LEVELS)}})
        for column in view.table.columns:
            if column.key == "last":
                column.fmt, column.width = _short_time, 19
            elif column.key == "name":
                column.width = "*"
        view.table.empty_text = "nothing stands out: there are no alerts from the last days"
        view.table.on_select = self._open
        view.focused = True

    def _open(self, row: dict[str, Any]) -> None:
        r = row["_r"]
        where = {"computer": "host", "account": "user", "address": "address"}[r.kind]
        self.app.push(AlertsScene(self.path, lambda store: [a for a in store.alerts(normal=True) if getattr(a, where).lower() == r.name.lower()], f"{r.kind} {r.name}", "all"))

    @property
    def current(self) -> Risk | None:
        """The chosen one."""
        row = self.view.current if self.view is not None else None
        return row["_r"] if row else None

    def case(self) -> None:
        """Put the alerts about the chosen one in a case."""
        if self.current is not None:
            self._case(self.current.alerts, title=f"What's going on with {self.current.name}?")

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
        if self.view is None:
            s.text(1, 0, "adding it up…", th.muted)
        else:
            r = self.current
            low = 0 if r is None or H < 18 else min(12, H // 2, len(r.parts) + 4)
            self.view.draw(s.sub(0, 0, W, H - 1 - low))
            if r is not None and low:
                box = panel(s, Rect(0, H - 1 - low, W, low), one_line(f"{r.kind} {r.name}: {r.score:.0f}", W - 6))
                room = max(1, box.height - 1)
                for y, p in enumerate(r.parts[:room]):
                    box.text(0, y, truncate(f"{p.points:>5.0f}  {p.level:<13}  {one_line(p.rule)}" + (f", {p.times:,} times" if p.times > 1 else "") + f", last {_short_time(p.last.astimezone())}", box.width), _style(p.level))
                more = len(r.parts) - room
                box.text(0, box.height - 1, truncate((f"and {more:,} more. " if more > 0 else "") + "Half of an alert's points are gone after a day. 20 is as one medium alert, 50 high, 100 critical", box.width), th.muted)
        key_hints(s, H - 1, [("enter", "its alerts"), ("c", "put them in a case"), ("r", "again"), ("/", "filter"), ("?", "keys"), ("q", "back" if len(self.app.stack) > 1 else "quit")])


def run_risks(path: "str | os.PathLike[str] | None" = None, **app_options: Any) -> None:
    """Open the screen of who stands out."""
    app = App(RisksScene(path), title="who stands out", **app_options)
    app.keymap.standard()
    app.run()


def run_alerts(path: "str | os.PathLike[str] | None" = None, read: Callable[[LogStore], list[Alert]] = lambda store: store.alerts(normal=True), **app_options: Any) -> None:
    """Open the alerts screen."""
    app = App(AlertsScene(path, read), title="alerts", **app_options)
    app.keymap.standard()
    app.run()
