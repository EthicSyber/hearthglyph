"""The ``hearthglyph detect`` screens: what the rules found, one rule with its events, the rules that can't be used, and which can work on each
computer."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from ..term import App, Keymap, RecordView, Scene, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .coverage import coverage_lines
from .correlate import Burst, Hit
from .detect import Detections, Found
from .logs import Event, Reading, one_line
from .logs_ui import EventScene, _aside, _short_time, _trouble
from .rulesets import RuleSet
from .sigma import RULE_LEVELS, SigmaRule

__all__ = ["DetectScene", "FoundScene", "BurstScene", "UnusedScene", "CoverageScene", "edit_rule", "run_detect"]

_COLUMNS = ("level", "times", "rule", "last", "computers", "for")


def _style(level: str) -> Any:
    th = _theme()
    return th.bad if level in ("critical", "high") else th.warn if level == "medium" else th.text


class DetectScene(Scene):
    """The rules that found something, the most serious first, with the chosen one below. Enter shows its events, ``n`` lists the rules that can't be used or had
    nothing to look at, ``c`` says which can work on each computer and what to turn on for the rest, ``L`` shows the lists of known bad things, ``w`` writes a rule of your own, and ``r`` does it all again.

    :param work: what's been found, or what finds it (it's run in the background)
    :param around: what gives the events around one, for :class:`~hearthglyph.bench.logs_ui.EventScene`
    :param fetch: what fetches the published rules, for ``u``: :func:`~hearthglyph.bench.rulesets.fetch_rules`
    :param store: the store whose alerts ``a`` shows (this account's own unless you say)
    :param sample: what gives the events that a rule is tried on in the editor, for ``w``
    """

    def __init__(self, work: "Detections | Callable[[], Detections]", around: "Callable[[Event, bool], list[Event]] | None" = None,
                 fetch: "Callable[[], RuleSet] | None" = None, store: "str | os.PathLike[str] | None" = None, sample: "Callable[[], Reading] | None" = None) -> None:
        self.sample = sample
        self.fetch, self.store = fetch, store
        self.said = ""                                                 # what came of fetching them
        self.work = work if callable(work) else None
        self.got: Detections | None = None if callable(work) else work
        self.around = around
        self.busy = False
        self.error = ""
        self.view: RecordView | None = None
        self.keymap = Keymap(name="Detect")
        self.keymap.add("Rules that aren't used, and why", self.unused, "n", group="Detect")
        self.keymap.add("Which can work, and what to turn on", self.coverage, "c", group="Detect")
        self.keymap.add("The alerts that were kept while logs were gathered", self.alerts, "a", group="Detect")
        self.keymap.add("The lists of known bad addresses, names and files", self.lists, "L", group="Detect")
        self.keymap.add("Write a rule of your own", self.write, "w", group="Detect")
        self.keymap.add("Do it again", self.refresh, "r", group="Detect")
        if fetch is not None:
            self.keymap.add("Fetch Sigma's published rules", self.update_rules, "u", group="Detect")

    def on_enter(self) -> None:
        if self.view is None:
            if self.got is not None:
                self._fill()
            else:
                self.refresh()

    def refresh(self) -> None:
        """Try the rules again."""
        if self.busy or self.work is None:
            return
        self.busy, self.error = True, ""

        def done(got: Detections) -> None:
            self.busy, self.got = False, got
            self._fill()

        def failed(e: BaseException) -> None:
            self.busy, self.error = False, _trouble(e)
        _aside(self.app, self.work, done, failed)

    def update_rules(self) -> None:
        """Fetch the published rules, and try them."""
        if self.busy or self.fetch is None:
            return
        self.busy, self.error, self.said = True, "", "fetching Sigma's published rules from github.com/SigmaHQ/sigma…"

        def done(got: RuleSet) -> None:
            self.busy, self.said = False, got.text + ("" if got.new else " (you had the latest)")
            self.refresh()

        def failed(e: BaseException) -> None:
            self.busy, self.said, self.error = False, "", _trouble(e)
        _aside(self.app, self.fetch, done, failed)

    def _fill(self) -> None:
        assert self.got is not None
        query = self.view.query if self.view is not None else ""
        rows = [{"level": f.rule.level, "times": f.count, "rule": one_line(f.rule.title), "last": f.last, "computers": one_line(", ".join(list(f.hosts)[:20])) or None,
                 "for": f.rule.for_log, "_f": f} for f in self.got.found]
        self.view = RecordView(_COLUMNS, rows, app=self.app, title="Found", query=query, orders={"level": {x: n for n, x in enumerate(RULE_LEVELS)}})
        for column in self.view.table.columns:
            if column.key == "last":
                column.fmt, column.width = _short_time, 19
            elif column.key == "rule":
                column.width = "*"
            elif column.key == "for":
                column.width = 22
        self.view.restore_layout({"columns": ["level", "times", "rule", "last", "computers"]})
        for column in self.view.table.columns:
            if column.key == "computers":                              # the rules' names are what has to be read whole, so they have the rest of the room
                column.width = max(9, min(22, max((len(r["computers"] or "") for r in rows), default=0)))
        self.view.table.empty_text = nothing_found(self.got)
        self.view.table.on_select = lambda row: self.app.push(FoundScene(row["_f"], self.around, sample=self.sample))
        self.view.focused = True

    @property
    def current(self) -> Found | None:
        """What the chosen rule found."""
        row = self.view.current if self.view is not None else None
        return row["_f"] if row else None

    def unused(self) -> None:
        """Show the rules that aren't used, and why."""
        if self.got is not None:
            self.app.push(UnusedScene(self.got))

    def coverage(self) -> None:
        """Show which rules can work on each computer."""
        if self.got is not None:
            self.app.push(CoverageScene(self.got))

    def write(self) -> None:
        """Write a rule of your own, tried on the same events."""
        from .detectedit import DetectEditor
        self.app.push(DetectEditor(sample=self.sample))

    def alerts(self) -> None:
        """Show the alerts that were kept while logs were gathered."""
        from .alerts_ui import AlertsScene
        self.app.push(AlertsScene(self.store))

    def lists(self) -> None:
        """Show the lists of known bad things."""
        from .knownbad_ui import BadListsScene
        self.app.push(BadListsScene())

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
        got = self.got
        if got is not None:
            s.text(1, 0, truncate(one_line(got.summary), W - 2), th.title)
            y = 1
            for note in notes_on(got):
                s.text(1, y, truncate("· " + one_line(note), W - 2), th.muted)
                y += 1
        if self.said:
            s.text(1, y, truncate("· " + one_line(self.said), W - 2), th.accent)
            y += 1
        if self.error:
            s.text(1, y, truncate("✖ " + one_line(self.error), W - 2), th.bad)
            y += 1
        if self.view is None:
            if not self.error:
                s.text(1, y, "trying the rules…", th.muted)
        else:
            low = 8 if H >= 22 else 0
            self.view.draw(s.sub(0, y, W, H - 1 - y - low))
            f = self.current
            if low and f is not None:
                box = panel(s, Rect(0, H - 1 - low, W, low), one_line(f.rule.title, W - 6))
                lines = [(f"{f.rule.level}, by {one_line(f.rule.author) or 'nobody named'}", _style(f.rule.level))]
                lines += [(x, th.text) for x in wrap(one_line(f.rule.description), box.width)]
                for n, (text, style) in enumerate(lines[:box.height]):
                    box.text(0, n, truncate(text, box.width), style)
        key_hints(s, H - 1, [("enter", "its events"), ("n", "not used"), ("c", "what can work"), ("a", "alerts"), ("L", "lists"), ("w", "write one")] + ([("r", "again")] if self.work is not None else []) + ([("u", "fetch rules")] if self.fetch is not None else []) + [("/", "filter"), ("?", "keys"), ("q", "quit")])


def nothing_found(got: Detections) -> str:
    """What it means that nothing was found."""
    if not got.read:
        return "there were no events to try them on"
    looked = got.tried - len(got.without)
    return f"nothing found, by {looked:,} rule{'s' * (looked != 1)} that had something to look at" if looked else "nothing found: no rule had anything to look at"


def notes_on(got: Detections) -> list[str]:
    """What's worth knowing beside what was found, a line for each."""
    def many(n: int) -> str:
        return f"{n:,} rule{'s' * (n != 1)}"
    out = []
    if got.without:
        out.append(f"{many(len(got.without))} had nothing to look at: no event was of the kind {'it is' if len(got.without) == 1 else 'they are'} for")
    if got.not_used:
        out.append(f"{many(len(got.not_used))} can't be used")
    out += [f"not read, or not all: {got.problems[0]}" + (f" (and {len(got.problems) - 1:,} more)" if len(got.problems) > 1 else "")] if got.problems else []
    return out + got.notes


def rule_lines(rule: SigmaRule) -> list[tuple[str, str]]:
    """A rule in words, as lines with what each is: ``title``, ``head``, ``text`` or ``muted``."""
    out = [("title", rule.title), ("level", f"{rule.level}" + (f", by {rule.author}" if rule.author else "") + (f" ({rule.status})" if rule.status else ""))]
    if rule.description:
        out += [("text", ""), ("text", rule.description)]
    out += [("text", ""), ("head", f"It looks at {rule.for_log}, and goes off when: {rule.condition}")]
    out += [("text", f"{name}: {words}") for name, words in rule.parts()]
    if rule.needs:
        out += [("text", ""), ("head", "What has to be turned on for it"), ("text", rule.needs)]
    if rule.false_positives:
        out += [("text", ""), ("head", "What else can set it off")] + [("text", x) for x in rule.false_positives]
    rest = [*rule.references, *([", ".join(rule.tags)] if rule.tags else []), *([f"id {rule.id}"] if rule.id else []), *([rule.path] if rule.path else [])]
    return out + ([("text", ""), ("head", "More about it")] + [("muted", x) for x in rest] if rest else [])


def _event_line(e: Event, wide: int) -> str:
    who = " ".join(x for x in (e.host, e.program) if x)
    return f"{_short_time(e.when):19}  " + one_line((who + ": " if who else "") + e.message, 2 * wide)


def _why(hit: Hit, width: int) -> list[str]:
    """Why a rule found something, as lines."""
    if isinstance(hit, Burst):
        return wrap("✓ " + one_line(hit.text, 1000), width)
    return [x for r in hit.why for x in wrap("✓ " + one_line(r.shown(4 * width)), width)] or ["✓ nothing in it is one of the exceptions"]


def edit_rule(app: App, rule: SigmaRule, sample: "Callable[[], Reading] | None" = None) -> None:
    """Open a rule in the editor: its file if it's one of yours that's kept, or else a copy, which takes its place once it's kept."""
    from ..errors import HearthglyphException
    from .detectedit import DetectEditor
    from .rulesets import kept_folder, rule_text
    try:
        mine = kept_folder() in Path(rule.path).parents
        text = rule_text(rule)
        app.push(DetectEditor(rule.path if mine else None, text=text, sample=sample))
    except HearthglyphException as e:
        app.toast(_trouble(e), "warn")


class FoundScene(Scene):
    """One rule: what it looks for, in words, and below it the events it found. Up and down go from one event to the next, with why it was found, and enter shows the
    event in full, or the events behind it if the rule is about several together. ``e`` opens a copy of the rule in the editor.

    :param sample: what gives the events that it's tried on there
    :param edit: False if it's the editor that shows this
    """

    def __init__(self, found: Found, around: "Callable[[Event, bool], list[Event]] | None" = None, sample: "Callable[[], Reading] | None" = None, edit: bool = True) -> None:
        self.sample = sample
        self.found, self.around = found, around
        self.at = len(found.hits) - 1
        self.top = 0
        self.keymap = Keymap(name="Rule")
        self.keymap.add("The event in full", self.open, "enter", group="Rule")
        self.can_edit = edit and bool(found.rule.path)
        if self.can_edit:
            self.keymap.add("Change the rule, in the editor", self.edit, "e", group="Rule")

    def edit(self) -> None:
        """Open the rule in the editor."""
        edit_rule(self.app, self.found.rule, self.sample)

    def open(self) -> None:
        """Show the chosen event in full, or the events behind it."""
        hit = self.found.hits[self.at]
        self.app.push(BurstScene(hit, self.around) if isinstance(hit, Burst) else EventScene(hit.event, self.around))

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            self.top = max(0, self.top + (3 if ev.action == "scroll_down" else -3))
            return True
        if not isinstance(ev, Key):
            return False
        last = len(self.found.hits) - 1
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
        f = self.found
        low = max(7, (H - 1) // 2)
        box = panel(s, Rect(0, 0, W, H - 1 - low), "The rule")
        looks = {"title": th.title, "level": _style(f.rule.level), "head": th.title, "text": th.text, "muted": th.muted}
        lines = [(x, looks[kind]) for kind, text in rule_lines(f.rule) for part in text.split("\n") for x in wrap(one_line(part), box.width) or [""]]
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, text, style)
        kept = len(f.hits)
        together = isinstance(f.hits[0], Burst)
        box = panel(s, Rect(0, H - 1 - low, W, low), f"{f.count:,} {'time' if together else 'event'}{'s' * (f.count != 1)}" + (f", the last {kept:,} of them here" if kept < f.count else ""))
        hit = f.hits[self.at]
        why = _why(hit, box.width)
        why = why[:max(1, box.height // 2)]
        room = max(1, box.height - len(why) - 1)
        first = max(0, min(self.at - room // 2, kept - room))
        for y in range(min(room, kept)):
            here = first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            one = f.hits[first + y]
            box.text(0, y, truncate(f"{_short_time(one.event.when):19}  " + one_line(one.text, 2 * W) if isinstance(one, Burst) else _event_line(one.event, W), box.width), th.selection if here else th.text)
        for y, text in enumerate(why, box.height - len(why)):
            box.text(0, y, text, th.good)
        key_hints(s, H - 1, [("↑↓", "each time" if together else "the events"), ("enter", "the events" if together else "in full"), ("pgup/pgdn", "scroll the rule")] + ([("e", "change the rule")] if self.can_edit else []) + [("esc", "back")])


class BurstScene(Scene):
    """The events that a rule over several found together, in order of time, with what was counted above them and why the chosen one counts below. Enter shows it in
    full."""

    def __init__(self, burst: Burst, around: "Callable[[Event, bool], list[Event]] | None" = None) -> None:
        self.burst, self.around = burst, around
        self.events = burst.events
        self.at = len(self.events) - 1
        self.keymap = Keymap(name="Events")
        self.keymap.add("The event in full", self.open, "enter", group="Events")

    def open(self) -> None:
        """Show the chosen event in full."""
        self.app.push(EventScene(self.events[self.at], self.around))

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            step = 3 if ev.action == "scroll_down" else -3
        elif not isinstance(ev, Key):
            return False
        elif ev in ("escape", "q", "left"):
            self.app.pop(self)
            return True
        else:
            step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(str(ev), 0)
            if not step:
                return False
        self.at = max(0, min(len(self.events) - 1, self.at + step))
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        b, kept = self.burst, len(self.events)
        said = wrap(one_line(b.text, 1000), W - 2)[:4]
        s.text(1, 0, truncate(one_line(b.rule.title), W - 2), _style(b.rule.level))
        for y, text in enumerate(said, 1):
            s.text(1, y, text, th.text)
        top = len(said) + 1
        box = panel(s, Rect(0, top, W, H - 1 - top), f"{b.count:,} event{'s' * (b.count != 1)}" + (f", the last {kept:,} of them here" if kept < b.count else ""))
        why = [x for r in b.why_of(self.events[self.at]) for x in wrap("✓ " + one_line(r.shown(2 * W)), box.width)][:max(1, box.height // 3)]
        room = max(1, box.height - len(why) - 1)
        first = max(0, min(self.at - room // 2, kept - room))
        for y in range(min(room, kept)):
            here = first + y == self.at
            if here:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            box.text(0, y, truncate(_event_line(self.events[first + y], W), box.width), th.selection if here else th.text)
        for y, text in enumerate(why, box.height - len(why)):
            box.text(0, y, text, th.good)
        key_hints(s, H - 1, [("↑↓", "the events"), ("enter", "in full"), ("esc", "back")])


class UnusedScene(Scene):
    """The rules that can't be used, by the reason, those that had no event of their kind to look at, and those that only count for others."""

    def __init__(self, got: Detections) -> None:
        self.got = got
        self.top = 0

    def lines(self) -> list[tuple[str, bool]]:
        """What's shown, and which lines are headings."""
        out: list[tuple[str, bool]] = []
        if self.got.without:
            kinds: dict[str, list[str]] = {}
            for r in self.got.without:
                kinds.setdefault(r.for_log, []).append(r.title)
            out.append((f"Nothing to look at: these {len(self.got.without):,} are for kinds of event that weren't there", True))
            for kind, titles in sorted(kinds.items(), key=lambda x: (-len(x[1]), x[0])):
                out.append((f"{len(titles):>6,}  {kind}" + (f": {titles[0]}" if len(titles) == 1 else ""), False))
            out.append(("", False))
        if self.got.only_for_others:
            out.append((f"Only counted by rules over several events: {len(self.got.only_for_others):,}", True))
            out += [(f"{'':8}{r.title}", False) for r in self.got.only_for_others]
            out.append(("", False))
        if self.got.not_used:
            out.append((f"Can't be used: {len(self.got.not_used):,}", True))
            names: dict[str, list[str]] = {}
            for name, why, _ in self.got.not_used:
                names.setdefault(why, []).append(name)
            out += [(f"{n:>6,}  {why}" + (f": {names[why][0]}" if n == 1 else ""), False) for why, n in self.got.reasons]
        return out or [("Every rule was used", True)]

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            self.top = max(0, self.top + (3 if ev.action == "scroll_down" else -3))
            return True
        if not isinstance(ev, Key):
            return False
        step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(str(ev))
        if step is not None:
            self.top = max(0, self.top + step)
        elif ev in ("escape", "q", "left", "n"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        box = panel(s, Rect(0, 0, s.width, s.height - 1), "Rules that weren't used")
        lines = [(x if n == 0 else " " * 8 + x, head) for text, head in self.lines() for n, x in enumerate(wrap(one_line(text), box.width - 8) or [""])]
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, head) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, text, th.title if head else th.text)
        key_hints(s, s.height - 1, [("↑↓", "scroll"), ("esc", "back")])


class CoverageScene(Scene):
    """Which rules can work on a computer, and what to turn on for the rest. Left and right go from one computer to the next."""

    def __init__(self, got: Detections, at: int = 0) -> None:
        self.computers = got.coverage.computers
        self.at = at
        self.top = 0

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            self.top = max(0, self.top + (3 if ev.action == "scroll_down" else -3))
            return True
        if not isinstance(ev, Key):
            return False
        step = {"up": -1, "down": 1, "pageup": -10, "pagedown": 10, "home": -10**9, "end": 10**9}.get(str(ev))
        if step is not None:
            self.top = max(0, self.top + step)
        elif ev in ("left", "right") and self.computers:
            self.at, self.top = (self.at + (1 if ev == "right" else -1)) % len(self.computers), 0
        elif ev in ("escape", "q", "c"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        many = len(self.computers)
        box = panel(s, Rect(0, 0, s.width, s.height - 1), "What can work" + (f": computer {self.at + 1} of {many}" if many > 1 else ""))
        looks = {"title": th.title, "head": th.title, "good": th.good, "text": th.text, "muted": th.muted, "link": th.muted, "command": th.accent}
        lines = [(x, looks[kind]) for kind, text in (coverage_lines(self.computers[self.at]) if many else [("text", "there were no events to go by")])
                 for x in ([one_line(text)] if text[:1] == " " else ["  " + y for y in wrap(one_line(text), box.width - 2)] if kind == "command" else wrap(one_line(text), box.width) or [""])]
        self.top = min(self.top, max(0, len(lines) - box.height))
        for y, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, y, truncate(text, box.width), style)
        key_hints(s, s.height - 1, [("↑↓", "scroll")] + ([("←→", "computers")] if many > 1 else []) + [("esc", "back")])


def run_detect(work: "Detections | Callable[[], Detections]", around: "Callable[[Event, bool], list[Event]] | None" = None,
               fetch: "Callable[[], RuleSet] | None" = None, store: "str | os.PathLike[str] | None" = None, sample: "Callable[[], Reading] | None" = None,
               **app_options: Any) -> None:
    """Open the detection screen."""
    app = App(DetectScene(work, around, fetch, store, sample), title="detect", **app_options)
    app.keymap.standard()
    app.run()
