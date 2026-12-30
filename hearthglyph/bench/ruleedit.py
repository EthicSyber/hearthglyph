"""The firewall rule editor: write a rule file for Windows, macOS and Linux, and see what it does as you type.

    hearthglyph ruleedit [home.rules]

On the left is the file. On the right is how the connections it's tried on come out, and what the rule the cursor is on becomes on each
system. ``ctrl+t`` tries a connection and keeps it in the file as a comment (see :mod:`hearthglyph.bench.ruletry`), and ``ctrl+n`` adds a rule
to start from. No firewall is changed: ``hearthglyph firewall home.rules --apply`` does that.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException, HearthValueError, StorageError
from ..term import Command, Keymap, Scene, TextArea, ask_text, confirm, key_hints, open_palette, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .allowed import Here, decide, parse_connection
from .audit import audit
from .blocklist import own_networks
from .firewall import FirewallError, Rule, file_text
from .rulefile import RuleFile, _Reader, _uncomment
from .ruletry import _NAMES, ANSWERS, Tried, _lines_for, _really, in_few, read_tries, try_rules

__all__ = ["RuleEditor", "NEW_RULES", "RULE_STARTS"]

#: What a new file starts as.
NEW_RULES = """# What no rule names. A rule that blocks beats one that allows, whatever their order.
default in block
default out allow

allow in ping from local
allow in tcp 22 from local as "sign in"

# Connections to try. Nothing is sent.
# try on 192.168.1.0/24
# try in tcp 22 from 192.168.1.50: allow
# try in tcp 22 from 203.0.113.9: block
"""
#: What ``ctrl+n`` adds, by what it does.
RULE_STARTS = {
    "Let your own network in on a port": 'allow in tcp 8000 from local as "my server"',
    "Let everyone in on some ports": 'allow in tcp 80, 443 as "web server"',
    "Let one address in": 'allow in tcp 22 from 192.168.1.50 as "sign in"',
    "Answer pings": "allow in ping",
    "Stop something going out": 'refuse out tcp 25 as "no mail from here"',
    "Block an address, both ways": "block in from 203.0.113.9\nblock out to 203.0.113.9",
    "Block a list of addresses": 'bad = list "drop.txt"                 # hearthglyph firewall --fetch drop\nblock in from bad\nblock out to bad',
    "A name for some addresses": "office = 192.168.1.0/24, 10.0.0.5\nallow in tcp 22 from office",
    "A rule for a program on Windows": '[windows]\nallow in tcp 8000 for "C:\\Tools\\kiln.exe"\n[all]',
    "Write what's blocked in the log": 'block in tcp 23 log as "no telnet"',
}


class RuleEditor(Scene):
    """The editor (see the module's notes).

    :param path: the file to edit; one that isn't there yet is made when you save
    :param networks: what ``local`` stands for, if the file doesn't say (this computer's networks, unless you give some)
    """

    def __init__(self, path: "str | Path | None" = None, networks: "list[Any] | None" = None) -> None:
        self.path = None if path is None else Path(path).expanduser()
        there = self.path is not None and self.path.exists()
        if there:
            try:
                text = file_text(str(self.path)).replace("\r\n", "\n")
            except FirewallError as e:
                raise StorageError(e.message, path=str(self.path)) from e
        else:
            text = NEW_RULES
        self.saved = text if there else ""
        self.networks = own_networks() if networks is None else networks
        self.area = TextArea(text, line_numbers=True, tab_size=4, on_change=lambda _t: self._read())
        self.area.focused = True
        self.rules: RuleFile | None = None
        self.near = self.networks
        self.lines: dict[int, Rule] = {}                                  # the rule on each line
        self.tried: list[Tried] = []
        self.weak: list[tuple[str, str]] = []
        self.problems: list[str] = []
        self.problem_line = -1
        self._shown: tuple[int, list[tuple[str, str]]] | None = None      # what the rule the cursor is on becomes
        self.keymap = Keymap(name="Rules")
        for what, do, key in (("Save", self.save, "ctrl+s"), ("Try a connection", self.ask_try, "ctrl+t"), ("Add a rule", self.add, "ctrl+n"),
                              ("Go to the mistake, or a try that's wrong", self.to_problem, "ctrl+g")):
            self.keymap.add(what, do, key, group="Rules")
        self._read()

    # ---------------------------------------------------------------- reading
    @property
    def changed(self) -> bool:
        """Whether there's something to save."""
        return self.area.text != self.saved

    @property
    def folder(self) -> Path:
        """Where its lists of addresses are looked for."""
        return self.path.parent if self.path is not None else Path(".")

    def _read(self) -> None:
        self.problems, self.problem_line, self._shown = [], -1, None
        reader = _Reader(self.folder, self.networks)
        text = self.area.text
        try:
            rules = reader.read(text)
            self.tried = try_rules(text, self.folder, self.networks, rules=rules)
        except HearthglyphException as e:
            self.problems = reader.faults or [e.message]
            found = [int(m[1]) for x in self.problems if (m := re.match(r"line (\d+): ", x))]
            self.problem_line = min(found) - 1 if found else -1
            rest = "\n".join("" if i + 1 in found else line for i, line in enumerate(text.split("\n")))
            try:                                                           # the tries, as they'd be without what's wrong
                self.tried = try_rules(rest, self.folder, self.networks) if found else []
            except HearthglyphException:
                self.tried = []
            return
        said = read_tries(text)[1]
        self.rules, self.near = rules, self.networks if said is None else said
        self.lines, at = {}, 0
        for r in rules.rules:                                              # they're in the file's order, as they were written
            at = next((i for i in range(at, len(self.area.lines)) if _uncomment(self.area.lines[i]).strip() == r.raw), at)
            self.lines[at] = r
            at += 1
        self.weak = []
        for system in _NAMES:
            for f in audit([_really(rules, system, self.near)[0]], Here(tuple(self.near))).findings:
                if f.severity in ("high", "medium") and (f.severity, f.title) not in self.weak:
                    self.weak.append((f.severity, f.title))

    @property
    def rule(self) -> Rule | None:
        """The rule on the line the cursor is on."""
        return self.lines.get(self.area.row) if not self.problems else None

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
        ask_text(self.app, "Save these rules", "A name for the file", on_submit=named, value="home.rules", validate=fine)

    def _write(self, path: Path) -> None:
        from ..term.store import atomic_write
        try:
            atomic_write(path, self.area.text)
        except HearthglyphException as e:
            self.app.toast(e.message, "bad")
            return
        self.path, self.saved = path, self.area.text
        self._read()
        wrong = "a mistake" if self.problems else "a try that comes out wrong" if any(x.right is False for x in self.tried) else ""
        self.app.toast(f"saved {path.name}" + (f", with {wrong} in it" if wrong else ""), "warn" if wrong else "info")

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
        """Go to the line with the mistake, or to a try that comes out wrong."""
        wrong = next((x.trying.line - 1 for x in self.tried if x.right is False), -1) if not self.problems else self.problem_line
        if wrong >= 0:
            self.area.goto(min(wrong, len(self.area.lines) - 1))
        else:
            self.app.toast(self.problems[0] if self.problems else "nothing is wrong")

    def _put(self, text: str) -> None:
        """Add lines under the one the cursor is on, as one change that ctrl+z takes back."""
        row = self.area.row
        self.area.clear_selection()
        self.area.goto(row, len(self.area.lines[row]))
        self.area.insert(("\n" if self.area.lines[row].strip() else "") + text)

    def add(self) -> None:
        """Choose a rule to start from, and add it under the cursor."""
        open_palette(self.app, [Command(name, lambda text=text: self._put(text)) for name, text in RULE_STARTS.items()])

    def ask_try(self) -> None:
        """Ask for a connection, say what the rules would do with it, and keep it in the file as a try."""
        if self.problems or self.rules is None:
            self.app.toast("put the mistake right first", "warn")
            return

        def one(text: str) -> None:
            words = " ".join(text.split())
            c = parse_connection(words)
            words = words if re.match(r"(in|out)\b", words, re.I) else f"{c.direction} {words}"
            assert self.rules is not None
            got = {decide(_really(self.rules, s, self.near)[0], c, Here(tuple(self.near))).verdict or "depends" for s in _NAMES}
            row = self.area.row
            last = max((x.trying.line - 1 for x in self.tried), default=len(self.area.lines) - 1)
            self.area.goto(last, 0)
            self._put(f"# try {words}" + (f": {next(iter(got))}" if len(got) == 1 else ""))
            self.area.goto(row + (last < row), 0)
            self.app.toast(f"{ANSWERS[next(iter(got))]}: kept as a try" if len(got) == 1 else "it differs between systems: kept as a try")

        def fine(text: str) -> None:
            if parse_connection(text).direction == "forward":
                raise HearthValueError("a rule file is only about what comes in and goes out")
        ask_text(self.app, "Try a connection", "Nothing is sent. Like: in tcp 22 from 192.168.1.50", on_submit=one, value="in tcp ", validate=fine, width=66)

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
        side = min(76, W // 2) if W >= 70 else 0
        below = 0 if side else min(9, H // 2)
        title = (self.path.name if self.path is not None else "new rules") + (" •" if self.changed else "")
        self.area.draw(panel(s, Rect(0, 0, W - side, H - 1 - below), title, focus=True))
        box = Rect(W - side, 0, side, H - 1) if side else Rect(0, H - 1 - below, W, below)
        wrong = len({x.trying.line for x in self.tried if x.right is False})
        if box.h > 2:
            self._side(panel(s, box, "A mistake" if self.problems else f"{wrong} not as expected" if wrong else "What it does"), th)
        key_hints(s, H - 1, ([("ctrl+g", "to the mistake")] if self.problem_line >= 0 or wrong else []) + [("ctrl+s", "save"), ("ctrl+t", "try a connection"), ("ctrl+n", "add a rule"), ("esc", "leave")])

    def _becomes(self) -> list[tuple[str, str]]:
        """What the rule the cursor is on becomes, as (system, text), worked out once for each line."""
        r = self.rule
        if r is None or self.rules is None:
            return []
        if self._shown is None or self._shown[0] != self.area.row:
            out = []
            for system, (lines, why) in _lines_for(self.rules, r, self.near).items():
                out += [(system, f"left out: {why}")] if why else [(system, x) for x in lines[:4]] + ([(system, f"and {len(lines) - 4} more lines")] if len(lines) > 4 else [])
            self._shown = (self.area.row, out)
        return self._shown[1]

    def _side(self, s: Surface, th: Any) -> None:
        lines: list[tuple[str, Any]] = []

        def say(text: str, style: Any, lead: str = "") -> None:
            for i, part in enumerate(wrap(text, max(4, s.width - len(lead))) or [""]):
                lines.append(((lead if not i else " " * len(lead)) + part, style))
        for x in self.problems[:6]:
            say(x, th.bad, "✖ ")
        if self.problems:
            lines.append(("", th.text))
        r = self.rule
        if r is not None:
            say(r.raw, th.title)
            for system, text in self._becomes():
                gone = text.startswith("left out: ")
                say(text, th.warn if gone else th.muted, f"{_NAMES[system]:<8}")
            lines.append(("", th.text))
        if self.problems and self.tried:
            say("Without what's wrong:", th.muted)
        for mark, text in in_few(self.tried):
            say(text, {True: th.good, False: th.bad, None: th.text}[mark], {True: "✔ ", False: "✖ ", None: "· "}[mark])
        if not self.tried and not self.problems:
            say("Nothing to try yet: ctrl+t tries a connection, and keeps it here.", th.muted)
        if self.weak and not self.problems:
            lines.append(("", th.text))
            for severity, text in self.weak:
                say(text, th.bad if severity == "high" else th.warn, "! ")
        for y, (text, style) in enumerate(lines[:s.height]):
            s.text(0, y, truncate(text, s.width), style)
