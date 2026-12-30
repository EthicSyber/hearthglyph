"""The ``hearthglyph firewall`` screens: the rules of this computer's firewall, or of one saved in a file."""
from __future__ import annotations

import queue
from collections import deque
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthglyphException
from ..term import App, Keymap, RecordView, Scene, TextInput, key_hints, panel
from ..term.buffer import Surface
from ..term.keys import Key
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .allowed import YES_NO, Answer, Here, decide_all, parse_connection, this_computer
from .audit import WHO, Audit, AuditFinding, audit, audit_this_computer
from .firewall import ACTIONS, ORDERS, WINDOWS_WORDS, Firewall, Rule, read_firewalls
from .fwlog import LogEntry, Together, follow_log, read_this_log, suggest, together, which_rule
from .scan import local_networks

__all__ = ["FirewallScene", "RuleScene", "AllowedScene", "AuditScene", "LogScene", "run_firewall", "run_log"]

COLUMNS = ["does", "way", "protocol", "from", "to", "program", "networks", "only if", "name", "where"]


def _row(r: Rule) -> dict[str, Any]:
    """A rule as a row. What there's nothing to say about is None, so that an unused column hides itself."""
    only = [r._some("state")] if r.state else []
    only += [f"came by {r._some('came')}"] if r.came else []
    only += [f"leaves by {r._some('leaves')}"] if r.leaves else []
    only += [f"type {r._some('icmp')}"] if r.icmp else []
    only += [{"ip4": "IPv4", "ip6": "IPv6"}[r.family]] if r.family and not (r.source or r.destination) else []
    does = r.action + (f" {r.target}" if r.target else "")
    return {"does": does if r.enabled else f"({does})", "way": "both" if r.direction == "any" else r.direction or None, "protocol": r._some("proto") or None,
            "from": r._end("source", "sport") or None, "to": r._end("destination", "dport") or None,
            "program": " ".join(x for x in (r.program, f"[{r.service}]" if r.service else "") if x) or None,
            "networks": r._some("profiles") or None, "only if": "; ".join((*only, *r.also)) or None, "name": r.name or None,
            "where": r.chain or None, "_r": r}


def _networks_only() -> Here:
    """What a rule file needs to know about this computer: which networks are local."""
    return Here(tuple(n.network for n in local_networks()))


class FirewallScene(Scene):
    """A firewall's rules in one form. ``tab`` shows the next firewall (a Mac has two), enter a rule in full, ``a`` the
    rules that are turned off too, ``t`` tries a connection against them, ``w`` looks for weak spots, ``b`` shows what was blocked, ``r`` reads them again, and ``/`` filters (``does = allow``, ``to ~ 22``). Nothing is changed.

    :param walls: firewalls read already, such as from a file (this computer's unless you give some)
    :param reader: what reads this computer's (tests pass their own)
    :param source: what to call where they came from
    :param about: what finds out about this computer, for trying a connection (tests pass their own)
    :param auditor: what looks for weak spots in this computer's firewalls (tests pass their own)
    """

    def __init__(self, walls: Sequence[Firewall] | None = None, reader: Callable[[], list[Firewall]] = read_firewalls, source: str = "",
                 about: Callable[[], Here] = this_computer, auditor: Callable[[Sequence[Firewall]], Audit] = audit_this_computer):
        self.auditor = audit if walls is not None else auditor
        self.about = about if walls is None else _networks_only if walls and walls[0].kind == "rules" else None
        self.walls = list(walls or ())
        self.reader = None if walls is not None else reader
        self.source = source
        self.at = 0
        self.all = False
        self.busy = False
        self.error = ""
        self.view: RecordView | None = None
        self.keymap = Keymap(name="Firewall")
        self.keymap.add("Read the rules again", self.refresh, "r", group="Firewall")
        self.keymap.add("Next firewall", self.next, "tab", group="Firewall")
        self.keymap.add("Show rules that are turned off too", self.toggle, "a", group="Firewall")
        self.keymap.add("Would this be allowed?", self.ask, "t", group="Firewall")
        self.keymap.add("Look for weak spots", self.weak_spots, "w", group="Firewall")
        self.keymap.add("What was blocked", self.blocked, "b", group="Firewall")

    @property
    def wall(self) -> Firewall | None:
        """The one on screen."""
        return self.walls[self.at] if self.walls else None

    def on_enter(self) -> None:
        if self.view is None:
            if self.walls:
                self._fill()
            else:
                self.refresh()

    def refresh(self) -> None:
        """Read this computer's rules again."""
        if self.busy or self.reader is None:
            return
        self.busy, self.error = True, ""

        def done(walls: list[Firewall]) -> None:
            self.busy, self.walls = False, walls
            self.at = min(self.at, max(0, len(walls) - 1))
            self._fill()

        def failed(e: BaseException) -> None:
            self.busy = False
            hint = getattr(e, "hint", "")
            self.error = (getattr(e, "message", "") or str(e)) + (f" ({hint})" if hint else "")
        self.app.run_in_thread(self.reader, on_done=done, on_error=failed, name="firewall")

    def _fill(self) -> None:
        wall = self.wall
        if wall is None:
            return
        query = self.view.query if self.view is not None else ""
        self.view = RecordView(COLUMNS, [_row(r) for r in wall.rules if r.enabled or self.all], app=self.app, title="Rules", query=query)
        self.view.table.empty_text = "no rules"
        self.view.table.on_select = lambda row: self.app.push(RuleScene(wall, row["_r"]))
        self.view.focused = True

    def next(self) -> None:
        """Show the next firewall."""
        if len(self.walls) > 1:
            self.at = (self.at + 1) % len(self.walls)
            self.view = None                                           # a filter for one needn't suit the next
            self._fill()

    def toggle(self) -> None:
        """Show the rules that are turned off, or hide them again."""
        self.all = not self.all
        self._fill()

    def ask(self) -> None:
        """Try a connection against the rules."""
        if self.walls:
            self.app.push(AllowedScene(self.walls, self.about))

    def weak_spots(self) -> None:
        """Audit the rules."""
        if self.walls:
            walls = list(self.walls)
            self.app.push(AuditScene(lambda: self.auditor(walls)))

    def blocked(self) -> None:
        """Show what this computer's log says was stopped."""
        if self.reader is not None:
            self.app.push(LogScene(walls=self.walls))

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
        wall = self.wall
        y = 0
        if wall is not None:
            more = f"  ({self.at + 1} of {len(self.walls)}: tab for the next)" if len(self.walls) > 1 else ""
            s.text(1, 0, truncate(wall.name + (f" in {self.source}" if self.source else "") + more, W - 2), th.title)
            y = 1
            style = th.warn if wall.problem or wall.on is None else th.bad if not wall.on else th.good
            lines = [(x, style) for x in wrap(wall.summary, W - 2)]
            if wall.settings:
                lines += [(x, th.text) for x in wrap(" · ".join(f"{k}: {v}" for k, v in wall.settings.items()), W - 2)]
            if wall.rules:
                lines.append((ORDERS[wall.order], th.muted))
            off = sum(1 for r in wall.rules if not r.enabled)
            if off and not self.all:
                lines.append((f"· turned off, and not shown: {off:,} (a shows them)", th.muted))
            lines += [(x, th.muted) for n in wall.notes for x in wrap("· " + n, W - 2)]
            for text, style in lines[:max(1, H // 2 - 1)]:
                s.text(1, y, truncate(text, W - 2), style)
                y += 1
        if self.error:
            s.text(1, y, truncate("✖ " + self.error, W - 2), th.bad)
        elif self.busy and wall is None:
            s.text(1, y, "reading the rules…", th.muted)
        elif self.view is not None and wall is not None and not wall.problem:
            self.view.draw(s.sub(0, y, W, H - 1 - y))
        hints = [("t", "would this be allowed?"), ("w", "weak spots"), ("enter", "in full"), ("/", "filter")]
        hints += [("b", "what was blocked")] if self.reader is not None else []
        hints += [("tab", "next firewall")] if len(self.walls) > 1 else []
        hints += [("a", "only those on" if self.all else "turned off too")] if wall is not None and any(not r.enabled for r in wall.rules) else []
        hints += [("r", "read again")] if self.reader is not None else []
        key_hints(s, H - 1, hints + [("?", "keys"), ("q", "quit")])


class RuleScene(Scene):
    """One rule in full: what it does in plain words, what's in the sets it names, and how the firewall wrote it.
    ``ctrl+y`` copies the firewall's own words."""

    def __init__(self, wall: Firewall, rule: Rule):
        self.wall, self.rule = wall, rule
        self.top = 0
        self.keymap = Keymap(name="Rule")
        self.keymap.add("Copy it as the firewall wrote it", self.copy, "ctrl+y", group="Rule")

    def copy(self) -> None:
        """Copy the rule as the firewall wrote it."""
        self.app.copy(self.rule.raw)
        self.app.toast("copied")

    def lines(self, width: int) -> list[tuple[str, Any]]:
        """What's shown, with a style for each line."""
        th, r = _theme(), self.rule
        out: list[tuple[str, Any]] = [(x, th.title) for x in wrap(r.text, width)]
        out += [("", th.text), (f"{r.action}: {ACTIONS[r.action]}", th.text)]
        if not r.enabled:
            out.append(("It's turned off, so it does nothing.", th.warn))
        if r.quick:
            out.append(("It's marked quick: if it fits, nothing after it is looked at.", th.text))
        if r.log and r.action != "note":
            out.append(("What fits it is written in the firewall's log.", th.text))
        if r.group:
            out.append((f"It belongs to {r.group}.", th.text))
        if r.also:
            out += [(x, th.warn) for x in wrap("It only applies if these are so too:", width)]
            out += [(x, th.text) for a in r.also for x in wrap("  " + a, width)]
        out += [(x, th.text) for m in r.more for x in wrap(m[:1].upper() + m[1:] + ".", width)]
        if r.about:
            out += [("", th.text), ("What the firewall says about it", th.muted), *((x, th.text) for x in wrap(r.about, width))]
        if self.wall.kind == "windows":
            for word in dict.fromkeys(x for f in (r.source, r.destination, r.sport, r.dport) for v in f for x in v.split(",")):
                if word.lower() in WINDOWS_WORDS:
                    out += [(x, th.text) for x in wrap(f"{word}: {WINDOWS_WORDS[word.lower()]}", width)]
        table = next((c.table for c in self.wall.chains if any(x is r for x in c.rules)), "")
        for name in dict.fromkeys(x for f in (r.source, r.destination, r.sport, r.dport, r.came, r.leaves) for x in f if x.startswith("@")):
            got = self.wall.members(name, table)
            text = "not known" if got is None else ", ".join(got[:200]) + (f" and {len(got) - 200:,} more" if len(got) > 200 else "") or "empty"
            out += [(x, th.text) for x in wrap(f"{name}: {text}", width)]
        out += [("", th.text), ("As the firewall wrote it", th.muted)]
        out += [(x, th.text) for x in wrap(r.raw, width)]
        return out

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down", "pageup", "pagedown"):
            self.top = max(0, self.top + {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}[ev])
        elif ev in ("escape", "q", "enter"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        box = panel(s, Rect(0, 0, W, H - 1), self.rule.name or "Rule", focus=True)
        lines = self.lines(max(10, box.width))
        self.top = min(self.top, max(0, len(lines) - box.height))
        for i, (text, style) in enumerate(lines[self.top:self.top + box.height]):
            box.text(0, i, truncate(text, box.width), style)
        key_hints(s, H - 1, [("↑↓", "scroll"), ("ctrl+y", "copy its own words"), ("?", "keys"), ("esc", "back")])


class AllowedScene(Scene):
    """Would this be allowed? Type a connection (``in tcp 22 from 192.168.1.50``) and the answer appears as you type, with the
    rule that decides. Nothing is sent. ``ctrl+y`` copies the answer.

    :param about: what finds out about the computer the rules are from, if it's this one
    """

    def __init__(self, walls: Sequence[Firewall], about: Callable[[], Here] | None = None, text: str = ""):
        self.walls = list(walls)
        self.about = about
        self.here: Here | None = None if about is not None else Here()
        self.input = TextInput(text, placeholder="in tcp 22 from 192.168.1.50", on_change=lambda _text: self.work_out())
        self.input.focused = True
        self.error = ""
        self.verdict: str | None = None
        self.answers: list[Answer] = []
        self.notes: list[str] = []
        self.asked = ""
        self.top = 0
        self.keymap = Keymap(name="Would this be allowed?")
        self.keymap.add("Copy the answer", self.copy, "ctrl+y", group="Would this be allowed?")

    def on_enter(self) -> None:
        if self.here is None and self.about is not None:
            def done(here: Here) -> None:
                self.here = here
                self.work_out()

            def failed(_e: BaseException) -> None:                     # it can do without
                self.here = Here()
                self.work_out()
            self.app.run_in_thread(self.about, on_done=done, on_error=failed, name="about this computer")
        self.work_out()

    def work_out(self) -> None:
        """Answer what's typed."""
        self.error, self.verdict, self.answers, self.notes, self.top = "", None, [], [], 0
        if not self.input.value.strip() or self.here is None:
            return
        try:
            asked = parse_connection(self.input.value)
        except HearthglyphException as e:
            self.error = e.message + (f" ({e.hint})" if e.hint else "")
            return
        self.asked = asked.text
        self.verdict, self.answers, self.notes = decide_all(self.walls, asked, self.here)

    def lines(self, width: int) -> list[tuple[str, Any]]:
        """The answer, with a style for each line."""
        th = _theme()
        styles = {"allow": th.good, "block": th.bad, "refuse": th.bad}
        out: list[tuple[str, Any]] = []
        out += [(x, th.muted) for n in self.notes for x in wrap("· " + n, width)]
        for a in self.answers:
            out += [("", th.text)] if out else []
            out += [(x, styles.get(a.verdict, th.warn)) for x in wrap(f"{a.wall}: {a.text}", width)]
            for verdict, text in a.outline(40):
                parts = wrap("• " + text, width - 2)
                out += [("  " * (1 + (i > 0)) + x, styles.get(verdict, th.warn) if i == 0 else th.text) for i, x in enumerate(parts)]
            out += [(x, th.muted) for n in a.notes for x in wrap("· " + n, width)]
        return out

    def copy(self) -> None:
        """Copy the answer."""
        if self.verdict is not None:
            self.app.copy("\n".join([self.asked, YES_NO[self.verdict], *(text for text, _style in self.lines(200))]))
            self.app.toast("copied")

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev == "escape":
                self.app.pop(self)
                return True
            if ev in ("up", "down", "pageup", "pagedown"):
                self.top = max(0, self.top + {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}[ev])
                return True
        return self.input.handle(ev)

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        self.input.draw(panel(s, Rect(0, 0, W, 3), "Would this be allowed?", focus=True))
        if self.here is None:
            s.text(1, 3, "finding out what's listening here…", th.muted)
        elif self.error:
            for i, x in enumerate(wrap(self.error, W - 2)[:2]):
                s.text(1, 3 + i, x, th.warn)
        elif self.verdict is None:
            tips = ["in tcp 22 from 192.168.1.50      someone connecting to this computer", "out udp 53 to 1.1.1.1            this computer asking someone else",
                    "in ping                          a ping", "in tcp 8000 for python.exe       to one program", "in tcp 445 on public             Windows, on a public network", "",
                    "Nothing is sent: it only reads the rules. It's about the start of a new connection."]
            for i, x in enumerate(tips[:max(0, H - 5)]):
                s.text(1, 4 + i, truncate(x, W - 2), th.muted)
        else:
            s.text(1, 3, truncate(self.asked, W - 2), th.muted)
            s.text(1, 4, YES_NO[self.verdict], {"allow": th.good, "block": th.bad, "refuse": th.bad}.get(self.verdict, th.warn))
            lines = self.lines(max(10, W - 2))
            room = max(0, H - 7)
            self.top = min(self.top, max(0, len(lines) - room))
            for i, (text, style) in enumerate(lines[self.top:self.top + room]):
                s.text(1, 6 + i, truncate(text, W - 2), style)
        key_hints(s, H - 1, [("↑↓", "scroll"), ("ctrl+y", "copy"), ("ctrl+u", "clear"), ("esc", "back")])


class AuditScene(Scene):
    """The firewall audit: weak spots from the worst, with the one that's chosen explained below. ``tab`` shows what's listening here
    and who the firewall lets reach it. ``pageup`` and ``pagedown`` scroll the explanation, and ``ctrl+y`` copies it. Nothing is changed.

    :param auditor: what does the looking, on a thread of its own
    """

    def __init__(self, auditor: Callable[[], Audit]):
        self.auditor = auditor
        self.report: Audit | None = None
        self.error = ""
        self.at = self.top = 0
        self.ports = False
        self.keymap = Keymap(name="Weak spots")
        self.keymap.add("What's listening, or the weak spots", self.other, "tab", group="Weak spots")
        self.keymap.add("Copy the explanation", self.copy, "ctrl+y", group="Weak spots")

    def on_enter(self) -> None:
        if self.report is None:
            def done(report: Audit) -> None:
                self.report = report

            def failed(e: BaseException) -> None:
                self.error = getattr(e, "message", "") or str(e) or type(e).__name__
            self.app.run_in_thread(self.auditor, on_done=done, on_error=failed, name="firewall audit")

    @property
    def finding(self) -> AuditFinding | None:
        """The one that's chosen."""
        got = self.report.findings if self.report is not None else []
        return got[min(self.at, len(got) - 1)] if got else None

    def other(self) -> None:
        """Go between the weak spots and what's listening."""
        self.ports = not self.ports
        self.at = self.top = 0

    def lines(self, width: int) -> list[tuple[str, Any]]:
        """The chosen one explained, with a style for each line."""
        th, f = _theme(), self.finding
        if f is None:
            return []
        out = [(x, th.title) for x in wrap(f.title + (f" ({f.wall})" if f.wall else ""), width)]
        for text, style in ((f.text, th.text), (f.why, th.muted), (f.fix and "To fix it: " + f.fix, th.good)):
            out += [(x, style) for x in wrap(text, width)] if text else []
        if f.rules:
            out += [("", th.text), ("The rule" if len(f.rules) == 1 else f"The rules ({len(f.rules):,})", th.muted)]
            out += [("  " * (i > 0) + x, th.text) for r in f.rules[:200] for i, x in enumerate(wrap(r.text + (f"  # {r.name}" if r.name else ""), width - 2))]
            out += [(f"and {len(f.rules) - 200:,} more", th.muted)] if len(f.rules) > 200 else []
        return out

    def copy(self) -> None:
        """Copy the explanation of the chosen one."""
        if self.finding is not None and not self.ports:
            self.app.copy("\n".join(x for x, _style in self.lines(200)))
            self.app.toast("copied")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down"):
            many = 0 if self.report is None else len(self.report.let_in if self.ports else self.report.findings)
            self.at = max(0, min(many - 1, self.at + (1 if ev == "down" else -1)))
            self.top = 0
        elif ev in ("pageup", "pagedown"):
            self.top = max(0, self.top + (8 if ev == "pagedown" else -8))
        elif ev in ("escape", "q"):
            self.app.pop(self)
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        key_hints(s, H - 1, [("↑↓", "choose"), ("tab", "weak spots" if self.ports else "what's listening"), ("pgdn", "scroll"), ("ctrl+y", "copy"), ("esc", "back")])
        report = self.report
        if report is None:
            s.text(1, 0, truncate("✖ " + self.error, W - 2) if self.error else "looking for weak spots…", th.bad if self.error else th.muted)
            return
        s.text(1, 0, truncate("Listening here, and who can reach it" if self.ports else "Weak spots: " + report.summary, W - 2), th.title)
        notes = [x for n in report.notes for x in wrap("· " + n, W - 2)][:max(0, H // 4)]
        for i, text in enumerate(notes):
            s.text(1, H - 1 - len(notes) + i, text, th.muted)
        room = H - 2 - len(notes)
        colours = {"high": th.bad, "medium": th.warn, "anyone": th.warn, "network": th.warn, "nobody": th.good}
        if self.ports:
            rows = [(WHO[x.who], colours.get(x.who, th.text), x.name + (f" ({x.reach})" if x.on else "")) for x in report.let_in]
            tall = room
        else:
            rows = [(f.severity, colours.get(f.severity, th.text), f.title + (f" ({f.wall})" if f.wall else "")) for f in report.findings]
            tall = min(len(rows), max(1, room // 3))
        if not rows:
            s.text(1, 2, "nothing is known to be listening" if self.ports else "Nothing stood out. That's no promise that there's nothing.", th.muted)
            return
        wide = max(len(r[0]) for r in rows) + 2
        first = max(0, min(self.at - tall // 2, len(rows) - tall))
        for y, (word, style, text) in enumerate(rows[first:first + tall], 1):
            chosen = first + y - 1 == self.at
            s.text(1, y, "▸" if chosen else " ", th.accent)
            s.text(3, y, truncate(word, W - 4), style)
            s.text(3 + wide, y, truncate(text, max(0, W - 4 - wide)), th.title if chosen else th.text)
        if not self.ports:
            lines = self.lines(max(10, W - 2))
            left = max(0, room - tall - 1)
            self.top = min(self.top, max(0, len(lines) - left))
            for i, (text, style) in enumerate(lines[self.top:self.top + left]):
                s.text(1, tall + 2 + i, truncate(text, W - 2), style)


class LogScene(Scene):
    """What the firewall stopped, from its log: the same thing again and again is one row, and new ones appear as they happen. The one that's
    chosen is explained below, with the line for a rule file that would let it in. ``ctrl+y`` copies that line, ``n`` widens it to everyone on
    your own network, and ``a`` shows what was let through too, if it's logged.

    :param entries: read already, from a file (this computer's log unless you give some)
    :param walls: this computer's firewalls, to work out which rule it was when the log doesn't say
    :param read: what reads the log so far (tests pass their own)
    :param follow: what gives new ones, until it's told to stop (tests pass their own)
    """

    def __init__(self, entries: Sequence[LogEntry] | None = None, walls: Sequence[Firewall] = (), source: str = "",
                 read: Callable[[], list[LogEntry]] = read_this_log, follow: Callable[[Callable[[], bool]], Iterable[LogEntry]] = follow_log):
        self.entries: deque[LogEntry] = deque(entries or (), maxlen=100_000)
        self.walls, self.source = list(walls), source
        self.read = None if entries is not None else read
        self.follow = None if entries is not None else follow
        self.new: queue.SimpleQueue[LogEntry] = queue.SimpleQueue()
        self.error = self.live = ""
        self.busy = self.stopped = self.near = self.all = False
        self.started = False
        self.rows: list[Together] = []
        self.at = 0
        self.keymap = Keymap(name="What was blocked")
        self.keymap.add("Copy the line that lets it in", self.copy, "ctrl+y", group="What was blocked")
        self.keymap.add("Only that address, or your whole network", self.wider, "n", group="What was blocked")
        self.keymap.add("Show what was let through too", self.toggle, "a", group="What was blocked")

    def on_enter(self) -> None:
        if self.started:
            return
        self.started = True
        self._group()
        if self.read is None or self.follow is None:
            return
        self.busy = True
        self.app.on_close(self.on_exit)                                # quitting stops it too
        follow = self.follow

        def done(got: list[LogEntry]) -> None:
            self.busy = False
            self.entries.extendleft(reversed(got))
            self._group()

        def failed(e: BaseException) -> None:
            self.busy = False
            self.error = _said(e)

        def listen() -> None:
            for x in follow(lambda: self.stopped):
                self.new.put(x)

        def broken(e: BaseException) -> None:
            self.live = _said(e)
        self.app.run_in_thread(self.read, on_done=done, on_error=failed, name="firewall log")
        self.app.run_in_thread(listen, on_error=broken, name="firewall log, live")
        self.app.every(0.5, self.take)

    def on_exit(self) -> None:
        self.stopped = True

    def take(self) -> None:
        """Bring in what's new."""
        got = False
        while not self.new.empty():
            self.entries.append(self.new.get())
            got = True
        if got:
            self._group()

    def _group(self) -> None:
        chosen = self.chosen
        self.rows = together(x for x in self.entries if self.all or x.verdict != "allow")
        if chosen is not None:                                         # stay on the same one, wherever it has moved to
            self.at = next((i for i, t in enumerate(self.rows) if t.first is chosen.first), min(self.at, max(0, len(self.rows) - 1)))

    @property
    def chosen(self) -> Together | None:
        """The one that's chosen."""
        return self.rows[min(self.at, len(self.rows) - 1)] if self.rows else None

    @property
    def line(self) -> str:
        """The line for a rule file that would let in the one that's chosen, or stop it if it was let through."""
        t = self.chosen
        return "" if t is None else suggest(t.last, "block" if t.last.verdict == "allow" else "allow", self.near)

    def copy(self) -> None:
        """Copy that line."""
        if self.line:
            self.app.copy(self.line)
            self.app.toast("copied: put it in a rule file")

    def wider(self) -> None:
        """Make the line about one address, or about your whole network."""
        self.near = not self.near

    def toggle(self) -> None:
        """Show what was let through too, or hide it."""
        self.all = not self.all
        self._group()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("up", "down", "pageup", "pagedown"):
            self.at = max(0, min(len(self.rows) - 1, self.at + {"up": -1, "down": 1, "pageup": -10, "pagedown": 10}[ev]))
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
        many = sum(t.count for t in self.rows)
        title = "What was blocked" + (f" in {self.source}" if self.source else "") + (f": {many:,} times, {len(self.rows):,} different" if self.rows else "")
        s.text(1, 0, truncate(title, W - 2), th.title)
        y = 1
        for text in (self.error, self.live if self.live != self.error else ""):
            for x in wrap("· " + text, W - 2)[:3] if text else []:
                s.text(1, y, x, th.warn)
                y += 1
        t = self.chosen
        if t is None:
            s.text(1, y, "reading the log…" if self.busy else "nothing yet" if self.follow is not None else "nothing was blocked", th.muted)
        else:
            below: list[tuple[str, Any]] = [(x, th.title) for x in wrap(t.last.text, W - 2)]
            times = f"{t.count:,} times, from {t.first.when} to {t.last.when}" if t.count > 1 else f"once, {t.last.when}"
            below.append((times + (f", by {t.last.interface}" if t.last.interface else ""), th.text))
            rule = which_rule(t.last, self.walls)
            below += [(x, th.text) for x in wrap(f"The rule: {rule}" if rule else "The log doesn't say which rule it was.", W - 2)]
            if self.line:
                below += [(("To stop it" if t.last.verdict == "allow" else "To let it in" if t.last.direction == "in" else "To let it out") + ", in a rule file:", th.muted), ("  " + self.line, th.good)]
            elif t.last.part_way:
                below += [(x, th.muted) for x in wrap("Most often that's one that was open before the rules went in. The program opens a new one by itself, so there's nothing to let in.", W - 2)]
            below = below[:max(0, H - y - 4)]
            tall = max(1, H - y - 2 - len(below))
            first = max(0, min(self.at - tall // 2, len(self.rows) - tall))
            for i, row in enumerate(self.rows[first:first + tall]):
                on = first + i == self.at
                s.text(1, y + i, "▸" if on else " ", th.accent)
                s.text(3, y + i, f"{row.count:>7,}×", th.good if row.last.verdict == "allow" else th.warn)
                s.text(13, y + i, truncate(f"{row.last.when[5:16]}  {row.last.text}", max(0, W - 14)), th.title if on else th.text)
            for i, (text, style) in enumerate(below):
                s.text(1, H - 1 - len(below) + i, truncate(text, W - 2), style)
        key_hints(s, H - 1, [("↑↓", "choose"), ("ctrl+y", "copy the line"), ("n", "one address" if self.near else "whole network"),
                             ("a", "only blocked" if self.all else "let through too"), ("esc", "back")])


def _said(e: BaseException) -> str:
    hint = getattr(e, "hint", "")
    return (getattr(e, "message", "") or str(e) or type(e).__name__) + (f" ({hint})" if hint else "")


def run_log(entries: Sequence[LogEntry] | None = None, source: str = "", walls: Sequence[Firewall] = (), **app_options: Any) -> None:
    """Open the screen of what was blocked, from this computer's log or one read already."""
    app = App(LogScene(entries, walls, source), title="firewall log", **app_options)
    app.keymap.standard()
    app.run()


def run_firewall(walls: Sequence[Firewall] | None = None, source: str = "", **app_options: Any) -> None:
    """Open the firewall screen on this computer's rules, or on some read already."""
    app = App(FirewallScene(walls, source=source), title="firewall", **app_options)
    app.keymap.standard()
    app.run()
