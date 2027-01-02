"""The ``hearthglyph detect --notify`` screen: how you're told of new alerts."""
from __future__ import annotations

import sys
from dataclasses import replace
from typing import Any, Callable

from ..errors import HearthglyphException, ValidationError
from ..term import App, Keymap, Scene, ask_text, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .logs import one_line
from .logs_ui import _aside, _trouble
from .notify import NOTIFY_HERE, NOTIFY_KINDS, NotifySettings, load_notify, save_notify, try_notify
from .sigma import RULE_LEVELS

__all__ = ["NotifyScene", "run_notify", "settings_lines"]

#: Each setting: its name, what it's called, and what to know about it.
_ROWS = (
    ("here", "On this computer", "A notification, or a small window that closes by itself after a while. It says which rule found something, and about whom."),
    ("to", "To a web address", "An ntfy topic for your phone, a Slack or Discord webhook, or one of your own. Whoever runs it can read what's sent."),
    ("kind", "What it takes", "auto goes by the address's name. A server of your own needs to be told: ntfy, slack, discord, or json for anything else."),
    ("more", "What's sent there", "Only the rules' names and how many alerts there are, or also the computer, the account, the address and what happened."),
    ("at_least", "From which level on", "Alerts that are less serious are only kept: hearthglyph detect --alerts shows them."),
    ("quiet", "Quiet hours", "Nothing is sent in these hours, however serious. What was found then is in one message after them."),
    ("most", "The most in an hour", "What's over that waits, and comes together in one message later."),
)


def if_unseen(how: str = "notification", system: str = "") -> str:
    """Where to look if a notification doesn't show, or a window."""
    system = system or sys.platform
    if how == "window":
        return "look behind the other windows, and on other desktops. It closes by itself after 45 seconds"
    if system == "darwin":
        return "look in System Settings > Notifications, under Script Editor, and whether a Focus is on. Some versions of macOS show none for programs in a terminal: choose window then"
    if system == "win32":
        return "look in Settings > System > Notifications, under Windows PowerShell, and whether do not disturb is on. Otherwise choose window"
    return "see whether your desktop shows notifications at all, and whether do not disturb is on"


def _shown(s: NotifySettings, name: str) -> str:
    v = getattr(s, name)
    if name == "to":
        return s.place or "no"
    if name == "kind":
        return f"{v}: {s.service}" if v == "auto" and s.to else v
    if name == "more":
        return "names and how many, and who, where and what" if v else "only the rules' names and how many"
    return f"{v}" if v else "no" if name == "here" else "none"


def settings_lines(s: NotifySettings) -> list[str]:
    """How you're told, in words."""
    out = [f"{words:<22}{_shown(s, name)}" for name, words, _ in _ROWS if s.to or name not in ("kind", "more")]
    return out if s.on else ["You aren't told of new alerts: it's off until you say how", *out]


class NotifyScene(Scene):
    """How you're told of new alerts. Enter changes the chosen setting, and it's saved at once. ``t`` sends a test.

    :param test: what sends one: :func:`~hearthglyph.bench.notify.try_notify`
    """

    def __init__(self, test: "Callable[[NotifySettings], list[tuple[str, str]]]" = try_notify) -> None:
        self._test = test
        self.settings = NotifySettings()
        self.at = 0
        self.busy = False
        self.said: list[tuple[bool, str]] = []                         # whether it went well, and what came of it
        self.keymap = Keymap(name="Notifications")
        self.keymap.add("Send a test", self.test, "t", group="Notifications")

    def on_enter(self) -> None:
        try:
            self.settings = load_notify()
        except HearthglyphException as e:
            self.said = [(False, _trouble(e))]

    def _save(self, **changes: Any) -> None:
        new = replace(self.settings, **changes)
        try:
            save_notify(new)
        except HearthglyphException as e:
            self.said = [(False, _trouble(e))]
            return
        self.settings, self.said = new, []

    def test(self) -> None:
        """Send a test to everywhere that's set up."""
        if self.busy:
            return
        if not self.settings.on:
            self.said = [(False, "there's nowhere to send a test to yet: choose how you want to be told first")]
            return
        self.busy, self.said = True, []
        settings = self.settings

        def done(got: list[tuple[str, str]]) -> None:
            self.busy = False
            self.said = [(not wrong, wrong or f"a test was sent to {place}" + (f". If you don't see it, {if_unseen(settings.here)}" if place == "this computer" else "")) for place, wrong in got]

        def failed(e: BaseException) -> None:
            self.busy, self.said = False, [(False, _trouble(e))]
        _aside(self.app, lambda: self._test(settings), done, failed)

    def change(self) -> None:
        """Change the chosen setting: to the next, or to what you write."""
        name, words, about = _ROWS[self.at]
        v = getattr(self.settings, name)
        choices: dict[str, tuple[Any, ...]] = {"here": ("", *NOTIFY_HERE), "kind": NOTIFY_KINDS, "more": (False, True), "at_least": RULE_LEVELS}
        if name in choices:
            some = choices[name]
            if name == "here" and sys.platform not in ("darwin", "win32"):
                some = some[:2]
            self._save(**{name: some[(some.index(v) + 1) % len(some)] if v in some else some[0]})
            return

        def read(text: str) -> Any:
            text = text.strip()
            return int(text) if name == "most" and text.isdigit() else text

        def right(text: str) -> None:
            try:
                replace(self.settings, **{name: read(text)}).check()
            except HearthglyphException as e:
                raise ValidationError(e.message + (f": {e.hint}" if e.hint else "")) from None
        prompt = {"to": "It begins with https://. Empty for none", "quiet": "From when until when: 22:00-07:00. Empty for none", "most": "A number from 1 to 60"}[name]
        ask_text(self.app, words, prompt, lambda text: self._save(**{name: read(text)}), value=str(v), validate=right, width=90)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            self.at = max(0, min(len(_ROWS) - 1, self.at + (1 if ev == "down" else -1)))
        elif ev in ("home", "end"):
            self.at = 0 if ev == "home" else len(_ROWS) - 1
        elif ev in ("enter", "space"):
            self.change()
        elif ev in ("escape", "q"):
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        box = panel(s, Rect(0, 0, W, min(H - 1, len(_ROWS) + 2)), "Being told of new alerts" + ("" if self.settings.on else ": off"))
        for y, (name, words, _) in enumerate(_ROWS[:box.height]):
            idle = name in ("kind", "more") and not self.settings.to
            if y == self.at:
                box.fill(" ", th.selection, Rect(0, y, box.width, 1))
            box.text(0, y, truncate(f"{words:<22}{_shown(self.settings, name)}", box.width), th.selection if y == self.at else th.muted if idle else th.text)
        lines = [(x, th.text) for x in wrap(_ROWS[self.at][2], W - 2)] + [("", th.text)]
        lines += [(x, th.accent if good else th.bad) for good, text in self.said for x in wrap(("· " if good else "✖ ") + one_line(text, 600), W - 2)]
        if self.busy:
            lines.append(("· sending a test…", th.accent))
        if not self.said and not self.busy:
            lines += [(x, th.muted) for x in wrap("A collector tells you, within a few seconds of finding something: hearthglyph logs --collect, or with --at-start, without a window.", W - 2)]
        for y, (text, style) in enumerate(lines[:max(0, H - len(_ROWS) - 4)], len(_ROWS) + 3):
            s.text(1, y, text, style)
        key_hints(s, H - 1, [("↑↓", "choose"), ("enter", "change it"), ("t", "send a test"), ("?", "keys"), ("q", "back" if len(self.app.stack) > 1 else "quit")])


def run_notify(**app_options: Any) -> None:
    """Open the screen that says how you're told of new alerts."""
    app = App(NotifyScene(), title="notifications", **app_options)
    app.keymap.standard()
    app.run()
