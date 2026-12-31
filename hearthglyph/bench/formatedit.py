"""The log format editor: say how the lines of a log are written, and see what they're read as while you type.

    hearthglyph formatedit [oven.logformat] [oven.log]

On the left is the format (:mod:`hearthglyph.bench.logformat` has what it can say). On the right is how its lines to try come out, and with a log,
how many of its lines fit and which don't. ``ctrl+l`` takes a line of a log and works out a pattern to start from. ``ctrl+n`` adds other things a format
can have. ``f6`` keeps it, so that ``hearthglyph logs`` uses it from then on. The log itself is only read.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException, HearthValueError, StorageError
from ..term import Command, Keymap, Scene, TextArea, ask_text, confirm, key_hints, open_palette, panel
from ..term.buffer import Surface
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.theme import current as _theme
from ..term.width import truncate, wrap
from .logformat import Attempt, FormatError, LogFormat, _Reader, guess_line, keep_format, kept_formats, try_format
from .logs import COLUMNS, Event, LogError, one_line
from .logs import _LONG as _LONGEST

__all__ = ["FormatEditor", "NEW_FORMAT", "FORMAT_STARTS"]

#: What a new file starts as.
NEW_FORMAT = """# How a log's lines are written. A name in braces stands for what differs.
format oven
for oven*.log

line {time:%d.%m.%Y %H:%M:%S} [{level}] oven {oven}: {heat:number} degrees
line {time:%d.%m.%Y %H:%M:%S} [{level}] {message}

message oven {oven} is at {heat} degrees
level HOT is error, OK is info
what oven-hot when heat > 240

# Lines to try, and what should be seen in them.
try 30.12.2026 10:15:02 [HOT] oven 2: 251 degrees
sees level = error and oven = 2 and heat = 251
try 30.12.2026 10:15:09 [OK] door opened
sees message = "door opened"
try Oven log, page 1
sees nothing
"""
#: What ``ctrl+n`` adds, by what it does.
FORMAT_STARTS = {
    "A line to try": "try 2026-12-30 10:15:02 hello\nsees message = hello",
    "Another way a line is written": "line {time} {level} {message}",
    "Which files it's for": "for oven*.log",
    "A message put together from the fields": "message oven {oven} is at {heat} degrees",
    "What the log's words for a level mean": "level HOT is error, WARM is warn, OK is info",
    "A level by what's in the event": "level warn when heat > 200",
    "What happened": 'what sign-in-failed when "wrong code"',
    "The program, if the lines don't say": "program oven",
    "The time zone its times are in": "zone utc",
    "Lines that don't fit go on from the one before": "others join",
}
_MOST_LINES = 5000
_MOST_MISFITS = 20                                                     # misfits that are kept to show


class FormatEditor(Scene):
    """The editor (see the module's notes).

    :param path: the file to edit; one that isn't there yet is made when you save
    :param log: a log to try it on: its first 5,000 lines are read
    """

    def __init__(self, path: "str | Path | None" = None, log: "str | Path | None" = None) -> None:
        self.path = None if path is None else Path(path).expanduser()
        there = self.path is not None and self.path.exists()
        self.log = None if log is None else Path(log).expanduser()
        self.sample: list[str] = []
        self.newest: _dt.date | None = None
        if self.log is not None:
            self._open_log(self.log)
        if there:
            assert self.path is not None
            try:
                text = self.path.read_text(encoding="utf-8").replace("\r\n", "\n")
            except (OSError, UnicodeDecodeError) as e:
                raise StorageError(f"couldn't read {self.path.name}", cause=e, path=str(self.path)) from e
        else:
            text = self._from_the_log() if self.sample else NEW_FORMAT
        self.saved = text if there else ""
        self.area = TextArea(text, line_numbers=True, tab_size=4, on_change=lambda _t: self._read())
        self.area.focused = True
        self.format: LogFormat | None = None
        self.tried: list[Attempt] = []
        self.problems: list[str] = []
        self.problem_line = -1
        self.fitting = 0
        self.misfits: list[str] = []
        self.joined = 0
        self.keymap = Keymap(name="Log format")
        for what, do, key in (("Save", self.save, "ctrl+s"), ("Work out a pattern from a line", self.ask_line, "ctrl+l"), ("Try the log's next line that doesn't fit", self.next_misfit, "ctrl+t"),
                              ("Add something", self.add, "ctrl+n"), ("Go to the mistake, or a try that's wrong", self.to_problem, "ctrl+g"), ("Keep it, for every log it's for", self.keep, "f6")):
            self.keymap.add(what, do, key, group="Log format")
        self._read()

    # ---------------------------------------------------------------- reading
    def _open_log(self, path: Path) -> None:
        try:
            with path.open("rb") as f:
                head = f.read(4096)
                if head[:2] == b"\x1f\x8b" or head[:3] == b"BZh" or b"\0" in head:
                    raise LogError(f"{path.name} isn't a log in plain text", hint="unpack it first, if it's packed")
                self.newest = _dt.date.fromtimestamp(path.stat().st_mtime)
            with path.open(encoding="utf-8-sig", errors="replace") as text:
                room = 4 * _LONGEST
                while len(self.sample) < _MOST_LINES and room > 0:
                    line = text.readline(_LONGEST)
                    if not line:
                        break
                    room -= len(line)
                    if line.strip():
                        self.sample.append(line.rstrip("\r\n").replace("\0", ""))
        except (OSError, ValueError, OverflowError) as e:
            raise LogError(f"can't read {path}: {getattr(e, 'strerror', '') or e}") from None

    def _from_the_log(self) -> str:
        """A format to start from, by the log's own lines."""
        assert self.log is not None
        name = "".join(c if c.isalnum() else " " for c in self.log.name.split(".")[0]).strip()[:40] or "mine"
        name += " log" if name.lower() in ("pf", "json", "iis") else ""
        stem = self.log.name.split(".")[0]
        ways = [guess_line(x) for x in self.sample[:200] if x[0] not in " \t"]
        often = sorted(dict.fromkeys(ways), key=lambda w: (not w.startswith(("{time", "[{time")), -ways.count(w)))
        line = next(iter(often), "{message}")
        first = next((x for x in self.sample if guess_line(x) == line), self.sample[0])
        return (f"# How {self.log.name} is written. A name in braces stands for what differs.\nformat {name}\nfor {stem}*{self.log.suffix}\n\nline {line}\n\n"
                f"# Lines to try, and what should be seen in them.\ntry {first[:1000]}\n")

    @property
    def changed(self) -> bool:
        """Whether there's something to save."""
        return self.area.text != self.saved

    def _read(self) -> None:
        reader = _Reader()
        self.problems, self.problem_line = [], -1
        try:
            f = reader.read(self.area.text)
        except FormatError:                                            # what was there before stays on the right
            self.problems = [x.message for x in reader.faults]
            self.problem_line = min((x.line for x in reader.faults if x.line), default=0) - 1
            return
        self.format = f
        self.tried = try_format(f, newest=self.newest)
        self.fitting = self.joined = 0
        self.misfits = []
        before = False
        for line in self.sample:
            if f.read(line, newest=self.newest) is not None:
                self.fitting += 1
                before = True
            elif before and (f.joins or line[0] in " \t"):
                self.joined += 1
            else:
                before = False
                if len(self.misfits) < _MOST_MISFITS:
                    self.misfits.append(line)

    @property
    def attempt(self) -> "Attempt | None":
        """The try the cursor is on, or the first that's wrong, or else the first."""
        row = self.area.row + 1
        here = next((x for x in self.tried if x.line in (row, row - 1) and (x.line == row or self.area.lines[row - 1].lstrip().lower().startswith("sees"))), None)
        return here or next((x for x in self.tried if x.right is False), None) or next(iter(self.tried), None)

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
        name = self.format.name if self.format is not None else "mine"
        ask_text(self.app, "Save this format", "A name for the file", on_submit=named, value=f"{name.replace(' ', '-')}.logformat", validate=fine)

    @property
    def _wrong(self) -> str:
        return "a mistake" if self.problems else "a try that comes out wrong" if any(x.right is False for x in self.tried) else ""

    def _write(self, path: Path) -> None:
        from ..term.store import atomic_write
        try:
            atomic_write(path, self.area.text)
        except HearthglyphException as e:
            self.app.toast(e.message, "bad")
            return
        self.path, self.saved = path, self.area.text
        self.app.toast(f"saved {path.name}" + (f", with {self._wrong} in it" if self._wrong else ""), "warn" if self._wrong else "info")

    def keep(self) -> None:
        """Keep it, so that ``hearthglyph logs`` uses it for the logs it's for."""
        if self.problems or self.format is None:
            self.app.toast("put the mistake right first", "warn")
            return
        f = self.format

        def go() -> None:
            try:
                keep_format(self.area.text)
            except HearthglyphException as e:
                self.app.toast(e.message, "bad")
                return
            self.app.toast(f"{f.name} is kept")
        whose = f"hearthglyph logs will read {', '.join(f.files)} with it" if f.files else "hearthglyph logs will use it for every log that it fits at least half the lines of"
        there = any(x.name.lower() == f.name.lower() for x in kept_formats()[0])
        confirm(self.app, f"Keep {f.name}?", f"From now on, {whose}." + (" It replaces the one that's kept with that name." if there else "")
                + (f" It has {self._wrong} in it." if self._wrong else ""), go, yes="Keep it", no="Cancel")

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
        wrong = next((x.line - 1 for x in self.tried if x.right is False), -1) if not self.problems else self.problem_line
        if wrong >= 0:
            self.area.goto(min(wrong, len(self.area.lines) - 1))
        else:
            self.app.toast(self.problems[0] if self.problems else "nothing is wrong")

    def _put(self, text: str, row: "int | None" = None) -> None:
        """Add lines under one, as one change that ctrl+z takes back."""
        row = self.area.row if row is None else row
        self.area.clear_selection()
        self.area.goto(row, len(self.area.lines[row]))
        self.area.insert(("\n" if self.area.lines[row].strip() else "") + text)

    def add(self) -> None:
        """Choose something a format can have, and add it under the cursor."""
        open_palette(self.app, [Command(name, lambda text=text: self._put(text)) for name, text in FORMAT_STARTS.items()])

    def ask_line(self) -> None:
        """Ask for a line of a log, and add a pattern for it, and the line to try it on."""
        def one(text: str) -> None:
            if text.strip():
                self.take(text)
        ask_text(self.app, "Work out a pattern", "Paste a line of the log", on_submit=one, value=self.misfits[0][:1000] if self.misfits else "", width=76)

    def take(self, text: str) -> None:
        """Add a pattern for a line under the others, and the line at the end to try it on."""
        text = text.replace("\n", " ").rstrip()[:1000]
        lines = self.area.lines
        last = max((n for n, x in enumerate(lines) if x.lstrip().lower().startswith("line ")), default=None)
        pattern = "line " + guess_line(text)
        there = any(x.strip() == pattern for x in lines)
        if text.strip() not in {x.strip()[4:].strip() for x in lines if x.strip().lower().startswith("try ")}:
            self._put(f"try {text}", len(lines) - 1)
        if not there:
            self._put(pattern, len(lines) - 2 if last is None else last)
        self.app.toast("there's a pattern like that already: the line is added to try" if there else "a pattern to start from: give its fields names of your own")

    def next_misfit(self) -> None:
        """Add the first line of the log that doesn't fit, to try."""
        if self.problems:
            self.app.toast("put the mistake right first", "warn")
            return
        trying = {x.text.strip() for x in self.tried}
        line = next((x for x in self.misfits if x.strip()[:1000].strip() not in trying), None)
        if line is None:
            self.app.toast("every line that doesn't fit is being tried" if self.misfits else "every line fits" if self.sample else "name a log to try it on: hearthglyph formatedit FILE LOG")
            return
        self._put(f"try {line.strip()[:1000]}", len(self.area.lines) - 1)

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
        title = (self.path.name if self.path is not None else "new format") + (" •" if self.changed else "")
        self.area.draw(panel(s, Rect(0, 0, W - side, H - 1 - below), title, focus=True))
        box = Rect(W - side, 0, side, H - 1) if side else Rect(0, H - 1 - below, W, below)
        wrong = sum(x.right is False for x in self.tried)
        if box.h > 2:
            self._side(panel(s, box, "A mistake" if self.problems else f"{wrong} not as expected" if wrong else "What it reads"), th)
        key_hints(s, H - 1, ([("ctrl+g", "to the mistake")] if self.problem_line >= 0 or wrong else []) + [("ctrl+s", "save"), ("ctrl+l", "from a line")]
                  + ([("ctrl+t", "a line that doesn't fit")] if self.misfits else []) + [("ctrl+n", "add"), ("f6", "keep"), ("esc", "leave")])

    @staticmethod
    def _seen(e: Event) -> list[tuple[str, str]]:
        rows = [("time", f"{e.when:%a %Y-%m-%d %H:%M:%S %z}" if e.when else "it doesn't say")]
        rows += [(k, str(v)) for k in COLUMNS[1:] if k not in ("log", "message") and (v := getattr(e, k))]
        return [*rows, *((k, str(v)) for k, v in e.more.items()), ("message", e.message)]

    def _side(self, s: Surface, th: Any) -> None:
        lines: list[tuple[str, Any]] = []

        def say(text: str, style: Any, lead: str = "", most: int = 6) -> None:
            parts = wrap(one_line(text, most * max(4, s.width)), max(4, s.width - len(lead))) or [""]
            for i, part in enumerate(parts[:most]):
                lines.append(((lead if not i else " " * len(lead)) + part, style))
        for x in self.problems[:6]:
            say(x, th.bad, "✖ ")
        if self.problems:
            lines.append(("", th.text))
        here = self.attempt if not self.problems else None
        for x in self.tried if not self.problems else ():
            say(("left out: " if x.right and x.event is None else "") + x.text, {True: th.good, False: th.bad, None: th.text}[x.right], ("▸" if x is here else " ") + {True: "✔ ", False: "✖ ", None: "· "}[x.right], 2 if x is here else 1)
            if x is not here:
                continue
            if x.event is None:
                say("it doesn't fit" + (", and isn't meant to" if x.right else ""), th.muted, "     ")
            else:
                rows = self._seen(x.event)
                wide = min(12, max(len(k) for k, _ in rows))
                for k, v in rows:
                    say(v, th.text, f"     {k[:wide]:<{wide}}  ", 3)
            if x.right is False:
                say(f"it should see {x.wants}", th.warn, "     ")
        if not self.tried and not self.problems:
            say("No lines to try yet: ctrl+l takes one from a log, and works out a pattern for it.", th.muted)
        if self.log is not None and not self.problems:
            lines.append(("", th.text))
            n = len(self.sample)
            out = n - self.fitting - self.joined
            most = f" (its first {n:,} lines)" if n >= _MOST_LINES else ""
            say(f"{self.log.name}{most}: {self.fitting:,} of {n:,} line{'s' * (n != 1)} fit" + (f", {self.joined:,} {'goes' if self.joined == 1 else 'go'} on from the one before" if self.joined else ""),
                th.good if not out else th.warn)
            if out:
                say("1 doesn't:" if out == 1 else f"{out:,} don't, such as:", th.muted)
            for x in self.misfits[:5]:
                say(x, th.text, "  ", 1)
        for y, (text, style) in enumerate(lines[:s.height]):
            s.text(0, y, truncate(text, s.width), style)
