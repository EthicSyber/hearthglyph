"""The screen that says what to check about an alert, and what could be done: ``w`` on the alerts screens."""
from __future__ import annotations

import os
from typing import Any

from ..term import Keymap, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .alerts_ui import _Alerts
from .logs import one_line
from .logstore import Alert, LogStore
from .respond import _SYSTEMS, Responding, Step, look_command, respond

__all__ = ["RespondScene"]


class RespondScene(_Alerts):
    """What to check about an alert, and what could be done, with the chosen step's commands below. Enter on a step that looks for something opens that search in the store, and otherwise copies the
    step's command, as ``y`` always does. Nothing is ever run from here.

    :param path: the store's file (this account's own unless you say)
    """

    def __init__(self, path: "str | os.PathLike[str] | None", alert: Alert) -> None:
        super().__init__(path)
        self.alert = alert
        self.got: Responding | None = None
        self.steps: list[tuple[str, Step]] = []                        # each with what it's under
        self.at = 0
        self.keymap = Keymap(name="What to do")
        for name, do, key in (("Look for it in the store, or copy the command", self.open, "enter"), ("Copy the command", self.copy, "y"), ("Put the alert in a case", self.case, "c")):
            self.keymap.add(name, do, key, group="What to do")

    def on_enter(self) -> None:
        if self.got is None:
            def work(store: LogStore) -> Responding:
                return respond(self.alert, store.alert_events(self.alert.number))

            def done(got: Responding) -> None:
                self.got = got
                self.steps = [("What to check", s) for s in got.check] + [("What could be done", s) for s in got.do]
                if got.problems:
                    self.app.toast(got.problems[0], "warn")
            self._do(work, done)

    @property
    def step(self) -> Step | None:
        """The chosen step."""
        return self.steps[self.at][1] if self.steps else None

    def open(self) -> None:
        """Look for what the chosen step says in the store, or copy its command."""
        if self.step is None:
            return
        if self.step.look:
            from .logsearch import Search
            from .logsearch_ui import SearchScene
            self.app.push(SearchScene(self.path, Search(self.step.look, self.step.since, self.step.until)))
        else:
            self.copy()

    def copy(self) -> None:
        """Copy the chosen step's command."""
        if self.step is None:
            return
        some = list(self.step.commands.values()) or [x for x in (look_command(self.step) if self.step.look else "",) if x]
        if not some:
            self.app.toast("this step has no command")
        else:
            self.app.copy("\n".join(some))
            self.app.toast(f"copied. Run it {self._where()}" if "here" not in self.step.commands and self.step.commands else "copied")

    def case(self) -> None:
        """Put the alert in a case."""
        self._case([self.alert], title=self.alert.rule)

    def _where(self) -> str:
        assert self.got is not None
        on = "on this computer" if self.got.here else f"on {one_line(self.got.host, 60)}"
        return on + (", in PowerShell as administrator" if self.got.system == "windows" else ", in a terminal" if self.got.system else "")

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action in ("scroll_up", "scroll_down"):
            by = 1 if ev.action == "scroll_down" else -1
        elif not isinstance(ev, Key):
            return False
        elif ev in ("escape", "q", "left"):
            self.app.pop(self)
            return True
        else:
            by = {"up": -1, "down": 1, "pageup": -5, "pagedown": 5, "home": -10**9, "end": 10**9}.get(str(ev), 0)
            if not by:
                return False
        self.at = max(0, min(len(self.steps) - 1, self.at + by))
        return True

    def _below(self, width: int) -> list[tuple[str, Any]]:
        """What the chosen step comes to, in lines."""
        th, step = _theme(), self.step
        if step is None or self.got is None:
            return []
        out: list[tuple[str, Any]] = []
        if step.look:
            out += [(x, th.accent) for x in wrap(f"enter looks for it in the store: {one_line(step.look, 600)}" + (f", from {step.since} to {step.until}" if step.since else ""), width)]
        for system, command in step.commands.items():
            out.append(("Here:" if system == "here" else f"On {_SYSTEMS[system]}:" if not self.got.system else f"{self._where()[0].upper()}{self._where()[1:]}:", th.muted))
            out += [(command[n:n + width], th.accent) for n in range(0, len(command), width)]
        if step.why_not:
            out += [(x, th.warn) for x in wrap(step.why_not[0].upper() + step.why_not[1:] + ".", width)]
        if step.block:
            out += [(x, th.muted) for x in wrap("It shows the rules and asks first, and they go back by themselves unless you keep them. firewall --unblock takes it away again.", width)]
        return out or [("Nothing to run: this one is for you.", th.muted)]

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        low = min(9, max(4, H // 3))
        box = panel(s, Rect(0, 0, W, H - 1 - low), one_line(self.alert.rule, max(10, W - 6)))
        lines: list[tuple[str, Any, int]] = []
        if self.got is None:
            lines.append(("working it out…", th.muted, -1))
        else:
            for about in self.got.about:
                lines += [(x, th.muted, -1) for x in wrap(about, box.width)]
            under = ""
            for n, (head, step) in enumerate(self.steps):
                if head != under:
                    lines += [*([("", th.text, -1)] if lines else []), (head, th.title, -1)]
                    under = head
                mark = "⌕" if step.look else "$" if step.commands else "!" if step.why_not else "·"
                for i, x in enumerate(wrap(one_line(step.text, 600), max(10, box.width - 3))):
                    lines.append(((f"{mark} " if i == 0 else "  ") + x, th.selection if n == self.at else th.text, n))
            if not self.steps:
                lines.append(("nothing is known about this kind of alert", th.muted, -1))
        mine = [i for i, x in enumerate(lines) if x[2] == self.at] or [0]
        top = max(0, min(mine[0] - box.height // 2 if self.at else 0, len(lines) - box.height))
        for y, (text, style, n) in enumerate(lines[top:top + box.height]):
            if n == self.at:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            box.text(0, y, truncate(text, box.width), style)
        box = panel(s, Rect(0, H - 1 - low, W, low), "The chosen one")
        for y, (text, style) in enumerate(self._below(box.width)[:box.height]):
            box.text(0, y, text, style)
        looks = self.step is not None and self.step.look
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "look for it" if looks else "copy the command"), ("y", "copy"), ("c", "to a case"), ("?", "keys"), ("esc", "back")])
