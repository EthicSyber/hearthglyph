"""The detection rule editor: write a rule that says what to look for in logs, and see what it finds in yours while you type.

    hearthglyph detectedit [mine.yml] [LOG ...]

On the left is the rule, in Sigma's form (:mod:`hearthglyph.bench.sigma` has what it can say). On the right is what it finds in the logs you name, or else in the store, or in this computer's own
log: how often it would go off, a warning if that's all the time, and the latest event with why it was found. ``f2`` shows everything it found. ``ctrl+t`` adds an exception for what's usual.
``ctrl+n`` adds other things a rule can have. ``f6`` keeps it, so that ``hearthglyph detect`` and a collector that's running use it from then on. Logs are only read.
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import HearthglyphException, HearthValueError, StorageError
from ..term import Command, Keymap, Scene, TextArea, ask_text, confirm, key_hints, open_palette, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .correlate import Burst
from .logs import Event, Reading, one_line
from .rulesets import keep_rules, kept_rules
from .sigma import SigmaError, SigmaRule, _span, parse_rules
from .tryrule import RuleTrial, TriedRule, _documents, _header, _says, exceptions, leave_out, log_sample

__all__ = ["DetectEditor", "new_rule", "DETECT_STARTS"]


def new_rule() -> str:
    """What a new file starts as."""
    return _header("Somebody failed to sign in", "What it means, and what to do about it.") + """logsource:
  product: hearthglyph      # any log, by the fields that hearthglyph logs shows
detection:
  failed:
    what: sign-in-failed
  condition: failed
falsepositives:
  - You mistyped your own password
level: low
"""


#: What ``ctrl+n`` adds, by what it does. What begins at the left edge goes at the end of the rule, and the rest under the cursor.
DETECT_STARTS = {
    "Something else to look for": "  other:\n    program: sshd\n    message|contains:\n      - 'one thing'\n      - 'or another'",
    "An exception, for what's usual": "  usual:\n    user: backup\n    # and add to the condition: and not usual",
    "Any of several values": "    user:\n      - root\n      - admin",
    "The beginning, the end, or a part of a value": "    message|contains: 'words'\n    user|startswith: 'svc-'\n    host|endswith: '.example.com'",
    "An address in a network": "    address|cidr: '203.0.113.0/24'",
    "A pattern": "    message|re: 'port \\d{5}'",
    "Words anywhere in an event": "  words:\n    - 'one thing'\n    - 'or another'",
    "What else could set it off": "falsepositives:\n  - A backup that runs at night",
    "How serious it is": "level: high",
    "What kind of attack it's about": "tags:\n  - attack.t1110",
    "Only if there are many of them": ("---\ntitle: Many in a short time\nstatus: experimental\ncorrelation:\n  type: event_count\n  rules: NAME\n  group-by: [host]\n  timespan: 10m\n"
                                       "  condition:\n    gte: 10\nlevel: high"),
}
_WAIT = 0.25                                                           # seconds without a key before it's tried
_TIME = 0.012                                                          # seconds of trying between two frames


class DetectEditor(Scene):
    """The editor (see the module's notes).

    :param path: the file to edit; one that isn't there yet is made when you save
    :param logs: logs to try it on
    :param text: a rule to start from, instead of a file
    :param sample: what gives the events to try it on, instead of ``logs`` (it's run in the background): :func:`~hearthglyph.bench.tryrule.log_sample`
    :param wanted: an event that the rule should find. Whether it does is shown first
    """

    def __init__(self, path: "str | Path | None" = None, logs: "Sequence[str | os.PathLike[str]]" = (), text: str = "", sample: "Callable[[], Reading] | None" = None,
                 wanted: "Event | None" = None) -> None:
        self.path = None if path is None else Path(path).expanduser()
        there = self.path is not None and self.path.exists()
        if there:
            assert self.path is not None
            try:
                text = self.path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
            except (OSError, UnicodeDecodeError) as e:
                raise StorageError(f"couldn't read {self.path.name}", cause=e, path=str(self.path)) from e
        self.saved = text if there else ""
        self.given = bool(text) and not there and wanted is None # a copy of a rule, which isn't saved
        self.sample = sample or (lambda: log_sample(logs))
        self.wanted = wanted
        self.events: list[Event] | None = None
        self.where = self.span = self.error = ""
        self.area = TextArea(text or new_rule(), line_numbers=True, tab_size=2, on_change=lambda _t: self._read())
        self.area.focused = True
        self.rules: list[SigmaRule] = []
        self.problems: list[str] = []
        self.problem_line = -1
        self.trial: RuleTrial | None = None                            # the one that's done
        self._next: RuleTrial | None = None                            # the one that's going on
        self._due = 0.0
        self.keymap = Keymap(name="Detection rule")
        for what, do, key in (("Save", self.save, "ctrl+s"), ("Everything it finds", self.show, "f2"), ("Leave out something that's usual", self.leave_out, "ctrl+t"),
                              ("Add something", self.add, "ctrl+n"), ("Go to the mistake", self.to_problem, "ctrl+g"), ("Read the logs again", self.load, "f5"),
                              ("Keep it, for every detection from now on", self.keep, "f6")):
            self.keymap.add(what, do, key, group="Detection rule")
        self._read()

    # ---------------------------------------------------------------- reading
    def on_enter(self) -> None:
        if self.events is None and not self.error:
            self.load()

    def load(self) -> None:
        """Read the logs it's tried on, in the background."""
        from .logs_ui import _aside, _trouble
        self.events, self.error, self.trial, self._next = None, "", None, None

        def done(got: Reading) -> None:
            self.events = got.events
            self.where = got.notes[0] if got.notes else "the events"
            times = [e.when for e in got.events if e.when is not None]
            seconds = (max(times) - min(times)).total_seconds() if times else 0
            self.span = _span(seconds) if seconds >= 1 else ""
            self._try()

        def failed(e: BaseException) -> None:
            self.events, self.error = [], _trouble(e)
        _aside(self.app, self.sample, done, failed)

    @property
    def changed(self) -> bool:
        """Whether there's something to save."""
        return self.area.text != self.saved

    def _read(self) -> None:
        self.problems, self.problem_line = [], -1
        try:
            rules, bad = parse_rules(self.area.text)
        except SigmaError as e:
            self.problems = [e.message]
            m = re.match(r"line (\d+)", e.message)
            self.problem_line = int(m[1]) - 1 if m else -1
            return
        if bad:
            self.problems = [(f"{title}: " if len(rules) + len(bad) > 1 else "") + why for title, why in bad]
            self.problem_line = self._line_of(*bad[0])
            return
        self.rules = rules
        self._due = time.monotonic() + _WAIT

    def _line_of(self, title: str, why: str) -> int:
        """Where the mistake is likely to be, going by what was said of it."""
        lines = self.area.lines
        where = next((w for w in _documents(lines) if str((doc := _says(lines, w)).get("title") or doc.get("name") or "").strip() == title), (0, len(lines)))
        names = re.findall(r"\(([^()\s]+)\)", why) + [x for x in ("condition", "level", "logsource", "correlation", "detection") if x in why] + re.findall(r"^([\w|]+) (?:is|has|can't)\b", why)
        if "kind of log" in why:
            names.insert(0, "logsource")
        for name in (*names, "title"):
            for n in range(*where):
                if re.match(r"[\s-]*['\"]?" + re.escape(name) + r"['\"]?[ \t]*:", lines[n]):
                    return n
        return where[0]

    def _try(self) -> None:
        self._due = 0.0
        if self.events is not None and not self.problems:
            self._next = RuleTrial(self.rules, self.events)

    def update(self, dt: float) -> None:
        """Go on trying the rule, a little at a time."""
        if self._due and time.monotonic() >= self._due:
            self._try()
        going = self._next
        if going is not None:
            end = time.monotonic() + _TIME
            while not going.done and time.monotonic() < end:
                going.go(50)
            if going.done:
                self.trial, self._next = going, None
        self.animated = bool(self._due or self._next)
        if going is not None:
            self.app.dirty = True

    @property
    def tried(self) -> "TriedRule | None":
        """What came of the rule the cursor is in, or else of the first that found something."""
        if self.trial is None or not self.trial.tried:
            return None
        row, lines = self.area.row, self.area.lines
        where = next((w for w in _documents(lines) if w[0] - 1 <= row < w[1]), (0, len(lines)))
        title = next((m[1].strip().strip("'\"") for n in range(*where) if (m := re.match(r"title:\s*(.*)", lines[n]))), "")
        some = self.trial.tried
        return next((x for x in some if x.rule.title == title), None) or next((x for x in some if x.found.count), some[0])

    # ---------------------------------------------------------------- doing
    def save(self) -> None:
        """Save the file, asking for a name if it has none."""
        if self.path is not None:
            self._write(self.path)
            return

        def named(text: str) -> None:
            path = Path(text.strip()).expanduser()
            if path.exists():
                confirm(self.app, "Replace it?", f"{path.name} is there already.", lambda: self._write(path), yes="Replace it", no="Cancel")
            else:
                self._write(path)

        def fine(text: str) -> None:
            if not text.strip():
                raise HearthValueError("a name for the file")
        from .rulesets import _file_name
        ask_text(self.app, "Save this rule", "A name for the file", on_submit=named, value=f"{_file_name(self.rules[0].title) if self.rules else 'mine'}.yml", validate=fine)

    def _write(self, path: Path) -> None:
        from ..term.store import atomic_write
        try:
            atomic_write(path, self.area.text)
        except HearthglyphException as e:
            self.app.toast(e.message, "bad")
            return
        self.path, self.saved, self.given = path, self.area.text, False
        self.app.toast(f"saved {path.name}" + (", with a mistake in it" if self.problems else ""), "warn" if self.problems else "info")

    def keep(self) -> None:
        """Keep it, so that it's used from now on."""
        if self.problems:
            self.app.toast("put the mistake right first", "warn")
            return
        text, title = self.area.text, self.rules[0].title

        def go() -> None:
            try:
                path = keep_rules(text)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad")
                return
            if self.path is None or self.path == path:
                self.path, self.saved, self.given = path, text, False
            self.app.toast(f"{title} is kept")
        ids = {r.id for r in self.rules if r.id}
        there = any(r.title.lower() == title.lower() for r in kept_rules()[0])
        warn = next((w for x in (self.trial.tried if self.trial else ()) for w in x.warnings), "")
        confirm(self.app, f"Keep {one_line(title, 60)}?", "From now on, hearthglyph detect uses it, and a collector that watches with the usual rules takes it up within a minute."
                + (" It replaces the one that's kept with that name." if there else " It takes the place of the rule it's from." if self.given and ids else "") + (f" But: {warn[0].lower()}{warn[1:]}." if warn else ""),
                go, yes="Keep it", no="Cancel")

    def leave(self) -> None:
        """Close it, asking first if something isn't saved."""
        def go() -> None:
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        if self.changed and (self.saved or self.area._undo):
            confirm(self.app, "Leave without saving?", "Your changes won't be kept.", go, yes="Leave", no="Keep writing")
        else:
            go()

    def to_problem(self) -> None:
        """Go to the line with the mistake."""
        if self.problem_line >= 0:
            self.area.goto(min(self.problem_line, len(self.area.lines) - 1))
        else:
            self.app.toast(self.problems[0] if self.problems else "nothing is wrong")

    def show(self) -> None:
        """Show everything it found."""
        from .detect_ui import FoundScene
        got = self.tried
        if got is None or not got.found.count:
            self.app.toast("it found nothing" if got is not None else "it hasn't been tried yet")
        else:
            self.app.push(FoundScene(got.found, edit=False))

    def add(self) -> None:
        """Choose something a rule can have, and add it."""
        def put(text: str) -> None:
            lines = self.area.lines
            row = self.area.row
            if text.startswith("---"):                                 # another rule, about those that the one here finds
                name = next((m[1].strip() for x in lines if (m := re.match(r"name:\s*(\S.*)", x))), "")
                if not name:
                    name = re.sub(r"\W+", "_", (self.rules[0].title if self.rules else "this").lower()).strip("_")[:40] or "this"
                    at = next((n for n, x in enumerate(lines) if x.startswith("title:")), 0)
                    self._put(f"name: {name}", at)
                text, row = text.replace("NAME", name), len(self.area.lines) - 1
            elif text[0] != " ":
                _, end = next((w for w in _documents(lines) if w[0] - 1 <= row < w[1]), (0, len(lines)))
                row = end - 1
                while row > 0 and not lines[row].strip():
                    row -= 1
            self._put(text, row)
        open_palette(self.app, [Command(name, lambda text=text: put(text)) for name, text in DETECT_STARTS.items()])

    def _put(self, text: str, row: int) -> None:
        """Add lines under one, as a change that ctrl+z takes back."""
        self.area.clear_selection()
        self.area.goto(row, len(self.area.lines[row]))
        self.area.insert(("\n" if self.area.lines[row].strip() else "") + text)

    def leave_out(self) -> None:
        """Choose something that what it found has in common, and add it as an exception."""
        got = self.tried
        if self.problems or got is None or self._due or self._next:
            self.app.toast("put the mistake right first" if self.problems else "wait until it's been tried", "warn")
            return
        some = exceptions(got.found)[:40]
        if not some:
            self.app.toast("it finds nothing to leave out")
            return
        last = got.found.hits[-1]
        rule = last.rule if not isinstance(last, Burst) else next((r for e, r in reversed(last._behind) if e is last.event), last.rule)

        def go(one: Any) -> None:
            try:
                text = leave_out(self.area.text, rule, one)
            except SigmaError as e:
                self.app.toast(f"{e.message}: {e.hint}", "warn")
                return
            row = self.area.row
            self.area.select_all()
            self.area.insert(text)
            self.area.goto(min(row, len(self.area.lines) - 1))
        open_palette(self.app, [Command(x.text, lambda x=x: go(x)) for x in some])

    # ---------------------------------------------------------------- input and drawing
    def handle(self, ev: Any) -> bool:
        if isinstance(ev, Key) and ev == "escape":
            if self.area.selection is not None:
                self.area.clear_selection()
            else:
                self.leave()
            return True
        if isinstance(ev, (Key, Mouse)) or hasattr(ev, "text"):
            return self.area.handle(ev)
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        side = min(84, W // 2) if W >= 70 else 0
        below = 0 if side else min(10, H // 2)
        title = (self.path.name if self.path is not None else "new rule") + (" •" if self.changed else "")
        self.area.draw(panel(s, Rect(0, 0, W - side, H - 1 - below), title, focus=True))
        box = Rect(W - side, 0, side, H - 1) if side else Rect(0, H - 1 - below, W, below)
        got = self.tried
        if box.h > 2:
            self._side(panel(s, box, "A mistake" if self.problems else "Too often" if got is not None and got.warnings else "What it finds"), th)
        found = not self.problems and got is not None and got.found.count
        key_hints(s, H - 1, ([("ctrl+g", "to the mistake")] if self.problem_line >= 0 else []) + [("ctrl+s", "save")] + ([("f2", "all it finds"), ("ctrl+t", "leave some out")] if found else [])
                  + [("ctrl+n", "add"), ("f6", "keep"), ("esc", "leave")])

    def _side(self, s: Surface, th: Any) -> None:
        from .detect_ui import _event_line, _why
        lines: list[tuple[str, Any]] = []

        def say(text: str, style: Any, lead: str = "", most: int = 6) -> None:
            parts = wrap(one_line(text, most * max(4, s.width)), max(4, s.width - len(lead))) or [""]
            for i, part in enumerate(parts[:most]):
                lines.append(((lead if not i else " " * len(lead)) + part, style))
        for x in self.problems[:6]:
            say(x, th.bad, "✖ ")
        if self.error:
            say(self.error, th.bad, "✖ ")
        elif self.events is None:
            say("reading your logs…", th.muted)
        elif not self.problems:
            n = len(self.events)
            busy = self._next
            say(f"Tried on {self.where}: " + (f"the latest {n:,} event{'s' * (n != 1)}" if n else "there are no events in it") + (f", {self.span}" if self.span else "")
                + (f" ({100 * busy.at // max(1, n)}%)" if busy is not None and n > 2000 else ""), th.muted)
        if self.problems:
            self._draw(s, lines)
            return
        if self.wanted is not None:
            good = any(r.fits(self.wanted) for r in self.rules)
            say("It finds the event it's for" if good else "It doesn't find the event it's for", th.good if good else th.bad, "✔ " if good else "✖ ")
        got = self.tried
        if got is None:
            self._draw(s, lines)
            return
        lines.append(("", th.text))
        if self.trial is not None and len(self.trial.tried) > 1:
            say(got.rule.title, th.title, "", 2)
        say(got.said, th.bad if got.gave_up else th.text if got.found.count else th.muted)
        for x in got.warnings:
            say(x, th.warn, "▲ ")
        if not got.looked and got.rule.needs:
            say("What has to be turned on for it: " + got.rule.needs, th.muted)
        if got.found.count:
            hit = got.found.hits[-1]
            common = [x for x in exceptions(got.found) if x.count < x.of and 4 * x.count >= x.of and x.count > 2][:2]
            for x in common:
                say(x.text, th.muted, "· ", 2)
            lines.append(("", th.text))
            say("The latest", th.title)
            say(hit.text if isinstance(hit, Burst) else _event_line(hit.event, s.width), th.text, "", 4)
            lines.extend((x, th.good) for x in _why(hit, s.width)[:8] if not isinstance(hit, Burst))
        lines.append(("", th.text))
        say(f"It looks at {got.rule.for_log}, and goes off when: {got.rule.condition}", th.title)
        for name, words in got.rule.parts():
            say(f"{name}: {words}", th.text, "", 3)
        self._draw(s, lines)

    @staticmethod
    def _draw(s: Surface, lines: "list[tuple[str, Any]]") -> None:
        for y, (text, style) in enumerate(lines[:s.height]):
            s.text(0, y, truncate(text, s.width), style)
