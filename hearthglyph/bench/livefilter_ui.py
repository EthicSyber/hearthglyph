"""The ``hearthglyph firewall --live`` screen: new connections, held until you say."""
from __future__ import annotations

import os
import time
from typing import Any

from ..errors import HearthglyphException
from ..term import App, Keymap, Scene, key_hints
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .firewall import FirewallError
from .livefilter import LiveFilter, Question, add_rule

__all__ = ["LiveScene", "run_live"]

_PAUSE = 0.4                                                           # seconds before a question that has just appeared takes an answer


class LiveScene(Scene):
    """Each new connection as a question, with the program behind it. ``y`` lets it through and ``n`` turns it away, for now. ``a`` always
    allows and ``b`` always blocks, with the rule that's shown: ``tab`` makes that rule wider, up to anything the program sends. Below is what was
    done lately, and why.

    A question that has just appeared takes no answer for a moment, so that a key meant for the one before doesn't settle it.

    :param live: the filter, started already
    :param file: a rule file to add rules to. Without one, they last until this is closed
    """

    def __init__(self, live: LiveFilter, file: str = "") -> None:
        self.live, self.file = live, file
        self.name = os.path.basename(file)                             # the whole path can be long enough to cover the rest
        self.at = self.wide = 0
        self.top = 0
        self.asking: Question | None = None
        self.since = 0.0
        self.keymap = Keymap(name="Live filter")
        for text, call, key in (("Let it through, for now", self.allow, "y"), ("Turn it away, for now", self.block, "n"), ("Always allow, by the rule shown", self.always_allow, "a"),
                                ("Always block, by the rule shown", self.always_block, "b"), ("A wider rule", self.wider, "tab")):
            self.keymap.add(text, call, key, group="Live filter")

    def on_enter(self) -> None:
        self.app.every(0.1, self.look)
        self.look()

    def look(self) -> None:
        """Bring in what's new, and stay on the same question while it's there."""
        some = self.live.waiting
        if self.asking in some:
            self.at = some.index(self.asking)
            return
        self.at = min(self.at, max(0, len(some) - 1))
        self._choose(some[self.at] if some else None)

    def _choose(self, q: Question | None) -> None:
        if q is not self.asking:
            self.asking, self.since = q, time.monotonic()
            self.wide = min(1, len(q.lines("allow")) - 1) if q is not None and q.lines("allow") else 0

    def line(self, action: str) -> str:
        """The rule that would settle the question from now on."""
        some = self.asking.lines(action) if self.asking is not None else []
        return some[min(self.wide, len(some) - 1)] if some else ""

    def _answer(self, action: str, always: bool = False) -> None:
        q = self.asking
        if q is None or time.monotonic() - self.since < _PAUSE:
            return
        if action == "block" and q.connection.direction == "out":
            action = "refuse"                                          # so that the program hears about it at once
        line = self.line(action) if always else ""
        if always and not line:
            self.app.toast("a rule file can't say this one: y or n settle it for now")
            return
        try:
            in_time = self.live.answer(q, action, line)
            if line and self.file:
                add_rule(self.file, line)
                self.app.toast(f"added to {self.name}")
            elif not in_time:
                self.app.toast("too late: it had been settled already")
        except HearthglyphException as e:
            self.app.toast(e.message)
        self.look()

    def allow(self) -> None:
        """Let it through, for now."""
        self._answer("allow")

    def block(self) -> None:
        """Turn it away, for now."""
        self._answer("block")

    def always_allow(self) -> None:
        """Add the rule that's shown."""
        self._answer("allow", True)

    def always_block(self) -> None:
        """Add the rule that's shown, as one that blocks."""
        self._answer("block", True)

    def wider(self) -> None:
        """Make the rule wider, and after the widest, narrow again."""
        some = self.asking.lines("allow") if self.asking is not None else []
        self.wide = (self.wide + 1) % len(some) if some else 0

    def handle(self, ev: Any) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            some = self.live.waiting
            if some:
                self.at = max(0, min(len(some) - 1, self.at + (1 if ev == "down" else -1)))
                self._choose(some[self.at])
        elif ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (10 if ev == "pagedown" else -10))
        elif ev in ("escape", "q"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        some = self.live.waiting
        title = f"{len(some)} waiting for an answer" if some else "Watching for new connections"
        s.text(1, 0, truncate(title + (f", with {self.name}" if self.file else ""), W - 2), th.title)
        y = 1
        if self.live.error or not self.live.running:
            for text in wrap("✖ " + (self.live.error or "It has stopped: nothing is held any more."), W - 2)[:2]:
                s.text(1, y, text, th.bad)
                y += 1
        q = self.asking
        if q is not None and q in some:
            y += 1
            for text in wrap(q.text + "?", W - 2)[:3]:
                s.text(1, y, text, th.warn)
                y += 1
            about = " · ".join(x for x in (f"started as: {q.program.command}" if q.program.command else "", f"by {q.program.user}" if q.program.user else "", f"process {q.program.pid}" if q.program.pid else "") if x)
            for text in wrap(about, W - 2)[:2] if about else []:
                s.text(1, y, text, th.muted)
                y += 1
            line = self.line("allow")
            if line:
                s.text(1, y, truncate("The rule for a and b:  " + line.split(" ", 1)[1], W - 2), th.text)
                y += 1
            left = max(0, round(q.until - time.monotonic()))
            word = {"allow": "let through", "block": "blocked", "refuse": "turned away"}[self.live.rules.defaults[q.connection.direction]]
            s.text(1, y, truncate(f"In {left} s it's {word}, unless you answer." + (f" ↓ for the other {len(some) - 1}." if len(some) > 1 else ""), W - 2), th.muted)
            y += 1
        y += 1
        done = self.live.decisions[::-1]
        room = max(0, H - 1 - y)
        self.top = min(self.top, max(0, len(done) - room))
        words = {"allow": ("allowed", th.good), "block": ("blocked", th.bad), "refuse": ("refused", th.bad)}
        for d in done[self.top:self.top + room]:
            word, style = words[d.verdict]
            s.text(1, y, time.strftime("%H:%M:%S", time.localtime(d.when)), th.muted)
            s.text(10, y, word, style)
            s.text(18, y, truncate(d.text + (f"  {d.again + 1:,}×" if d.again else "") + f"  ({d.why})", max(0, W - 19)), th.text)
            y += 1
        if not done and room:
            s.text(1, y, "Nothing yet. What was open before this began isn't asked about.", th.muted)
        keys = [("y", "allow"), ("n", "refuse"), ("a", "always allow"), ("b", "always block"), ("tab", "wider rule")] if q is not None and some else []
        key_hints(s, H - 1, [*keys, ("esc", "stop")])


def run_live(live: LiveFilter, file: str = "", **app_options: Any) -> None:
    """Open the screen on a filter that has been started. The filter goes on until it's stopped."""
    if not live.running:
        raise FirewallError("start the filter first")
    app = App(LiveScene(live, file), title="live filter", **app_options)
    app.keymap.standard()
    app.run()
