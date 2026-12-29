"""The check editor: write a file of checks for ``hearthglyph scan --checks``, tried on pretend devices as you type.

    hearthglyph checkedit [mine.json]

On the left is the file. On the right is the check the cursor is in, and how each of its ``tries`` goes: what was asked, what the pretend
device answered, and what the check says of it (see :mod:`hearthglyph.bench.checktry`). ``ctrl+n`` adds a check to start from. ``f6`` does
the check on a real port of yours, and offers to keep the answers as a new try.
"""
from __future__ import annotations

import json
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
from . import services
from .checks import Check, CheckError, read_checks
from .checktry import Attempt, Try, record, try_check
from .ports import PortResult
from .scan import outside, parse_targets

__all__ = ["CheckEditor", "STARTS", "start_from"]

#: What ``ctrl+n`` adds, by what kind of check it is
STARTS: dict[str, dict[str, Any]] = {
    "A web page": {
        "name": "status-page", "title": "Server status for everyone", "severity": "low", "service": ["http", "https"],
        "asks": [{"name": "page", "get": "/server-status"}],
        "finds": [{"from": "page", "match": "Apache Server Status for ([\\w.-]+)", "say": "It shows who is visiting $1"}],
        "why": "Visitors' addresses and pages are nobody else's business.", "fix": "Allow it only from the computer itself.",
        "tries": [
            {"about": "anyone can see it", "port": 80, "facts": {"service": "http"},
             "answers": {"/server-status": "<h1>Apache Server Status for nas.local</h1>"}, "sees": "visiting nas.local"},
            {"about": "it isn't there", "port": 80, "facts": {"service": "http"},
             "answers": {"/server-status": "HTTP/1.1 404 Not Found\n\nNot found"}, "sees": ""}]},
    "Lines of text": {
        "name": "answers-anyone", "title": "Answers whoever connects", "severity": "high", "service": ["redis"],
        "asks": [{"name": "ping", "send": "PING"}],
        "finds": [{"from": "ping", "match": "^\\+PONG", "say": "It answered without a password"}],
        "why": "Anyone on the network can read and change what's in it.", "fix": "Set a password for it.",
        "tries": [
            {"about": "no password", "port": 6379, "facts": {"service": "redis"}, "answers": {"PING": "+PONG"}, "sees": "without a password"},
            {"about": "it wants one", "port": 6379, "facts": {"service": "redis"}, "answers": {"PING": "-NOAUTH Authentication required."}, "sees": ""}]},
    "What the scan already knows": {
        "name": "old-router-page", "title": "A router's page without encryption", "severity": "low", "service": ["http"],
        "finds": [{"from": "title", "match": "(?i)router", "say": "Its page is called $title"}],
        "why": "The password for it can be read on the way.", "fix": "Turn on HTTPS in its settings.",
        "tries": [
            {"about": "a router", "port": 80, "facts": {"service": "http", "title": "My Router"}, "sees": "My Router"},
            {"about": "something else", "port": 80, "facts": {"service": "http", "title": "Photos"}, "sees": ""}]},
}


def _lay_out(data: Any, indent: int = 0) -> str:
    """JSON with whatever's short on one line."""
    short = json.dumps(data, ensure_ascii=False)
    if not isinstance(data, (dict, list)) or not data or (len(short) + indent <= 88 and "tries" not in data and "checks" not in data):
        return short
    inside = " " * (indent + 2)
    rows = [f"{json.dumps(k, ensure_ascii=False)}: {_lay_out(v, indent + 2)}" for k, v in data.items()] if isinstance(data, dict) else [
        _lay_out(v, indent + 2) for v in data]
    a, b = "{}" if isinstance(data, dict) else "[]"
    return f"{a}\n" + ",\n".join(inside + row for row in rows) + f"\n{' ' * indent}{b}"


def _dump(data: Any) -> str:
    return _lay_out(data) + "\n"


def start_from(result: PortResult) -> dict[str, Any]:
    """A check to start from, for what a scan found on a port."""
    from .checks import Visit
    facts = Visit("192.0.2.1", result).facts
    speaks = str(facts.get("service", ""))
    web = speaks in ("http", "https")
    asks = [{"name": "page", "get": "/"}] if web else []
    source, text = ("page", "") if web else next(((k, str(facts[k])) for k in ("said", "title", "product", "service") if facts.get(k)), ("service", speaks))
    return {"name": f"my-{speaks or result.port}-check", "title": "What's wrong, in a few words", "severity": "low",
            **({"service": [speaks]} if speaks else {"ports": [result.port]}), **({"asks": asks} if asks else {}),
            "finds": [{"from": source, "match": re.escape(text[:40]) or ".", "say": "What it saw"}], "why": "Why it matters.", "fix": "What to do about it.",
            "tries": [{"about": "from a scan", "port": result.port, "facts": facts}]}


class CheckEditor(Scene):
    """The editor (see the module's notes).

    :param path: the file to edit; one that isn't there yet is made when you save
    :param on: start a new check from this ``(address, port result)`` of a scan
    """

    def __init__(self, path: "str | Path | None" = None, on: "tuple[str, PortResult] | None" = None):
        self.path = None if path is None else Path(path).expanduser()
        if self.path is not None and self.path.suffix != ".json":
            raise CheckError("the check editor is for .json files of checks", hint="edit a Python one in your own editor")
        if self.path is not None and self.path.exists():
            try:
                text = self.path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                raise StorageError(f"couldn't read {self.path.name}", cause=e, path=str(self.path)) from e
        else:
            text = _dump({"checks": [start_from(on[1]) if on is not None else STARTS["A web page"]]})
        self.saved = text if self.path is not None and self.path.exists() else ""
        self.real = f"{on[0]}:{on[1].port}" if on is not None else ""
        self.area = TextArea(text, line_numbers=True, tab_size=2, on_change=lambda _t: self._read())
        self.area.focused = True
        self.checks: list[Check] = []
        self.starts: list[int] = []                                      # the line each check starts on
        self.attempts: dict[str, list[Attempt]] = {}
        self.problem, self.problem_line = "", -1
        self.trying = 0
        self.busy = False
        self.keymap = Keymap(name="Checks")
        for what, do, key in (("Save", self.save, "ctrl+s"), ("Add a check", self.add, "ctrl+n"), ("Show the next try", self.next_try, "ctrl+t"),
                              ("Go to the mistake", self.to_problem, "ctrl+g"), ("Try it on a real port", self.ask_real, "f6")):
            self.keymap.add(what, do, key, group="Checks")
        self._read()

    # ---------------------------------------------------------------- reading
    @property
    def changed(self) -> bool:
        """Whether there's something to save."""
        return self.area.text != self.saved

    @property
    def check(self) -> "Check | None":
        """The one the cursor is in."""
        if not self.checks:
            return None
        return self.checks[max((i for i, line in enumerate(self.starts) if line <= self.area.row), default=0)]

    def _read(self) -> None:
        name = self.path.name if self.path is not None else "this"
        self.problem, self.problem_line = "", -1
        try:
            checks = read_checks(self.area.text, name)
            twice = next((c.name for i, c in enumerate(checks) if c.name in [o.name for o in checks[:i]]), None)
            if twice is not None:
                raise CheckError(f"{name}, check {twice}: there are two checks called {twice}")
        except CheckError as e:                                          # what was there before stays on the right
            self.problem = e.message.removeprefix(name).lstrip(":, ")
            if self.problem.startswith("isn't"):
                self.problem = "it " + self.problem
            m = re.search(r"\(line (\d+)\)$", e.message)
            who = re.match(r"check ([\w-]+): ", self.problem)
            if m:
                self.problem_line = int(m.group(1)) - 1
            elif who:
                self.problem_line = next((i for i, line in enumerate(self.area.lines) if re.search(rf'"name"\s*:\s*"{re.escape(who.group(1))}"', line)), -1)
            return
        self.checks = checks
        self.starts, at = [], 0
        for c in checks:
            at = next((i for i in range(at, len(self.area.lines)) if re.search(rf'"name"\s*:\s*"{re.escape(c.name)}"', self.area.lines[i])), at)
            brace = next((i for i in range(at, max(-1, at - 40), -1) if self.area.lines[i].lstrip().startswith("{")), at)
            self.starts.append(brace)
            at += 1
        self.attempts = {c.name: [try_check(c, t) for t in c.tries] for c in checks}

    # ---------------------------------------------------------------- doing
    def save(self) -> None:
        """Save the file, asking for a name if it has none."""
        if self.path is None:
            def named(text: str) -> None:
                path = Path(text.strip()).expanduser()
                if path.exists():
                    confirm(self.app, "Replace it?", f"{path.name} is there already.", lambda: self._write(path), yes="Replace it", no="Cancel")
                else:
                    self._write(path)

            def fine(text: str) -> None:
                if not text.strip().endswith(".json"):
                    raise HearthValueError("a name that ends in .json")
            ask_text(self.app, "Save these checks", "A name ending in .json", on_submit=named, value="mine.json", validate=fine)
            return
        self._write(self.path)

    def _write(self, path: Path) -> None:
        from ..term.store import atomic_write
        try:
            atomic_write(path, self.area.text)
        except HearthglyphException as e:
            self.app.toast(e.message, "bad")
            return
        self.path, self.saved = path, self.area.text
        self._read()
        self.app.toast(f"saved {path.name}" + (", with a mistake in it" if self.problem else ""), "warn" if self.problem else "info")

    def leave(self) -> None:
        """Close it, asking first if something isn't saved."""
        def go() -> None:
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()
        if self.changed and self.saved or self.changed and self.area._undo:
            confirm(self.app, "Leave without saving?", "Your changes won't be kept.", go, yes="Leave", no="Keep writing")
        else:
            go()

    def next_try(self) -> None:
        """Show the next pretend device."""
        c = self.check
        n = len(self.attempts.get(c.name, ())) if c is not None else 0
        self.trying = (self.trying + 1) % n if n else 0

    def to_problem(self) -> None:
        """Go to the line with the mistake."""
        if self.problem_line >= 0:
            self.area.goto(min(self.problem_line, len(self.area.lines) - 1))
        else:
            self.app.toast("nothing wrong that has a line" if not self.problem else self.problem)

    def _edit(self, change: Any) -> bool:
        """Change the file as data, which lays it out afresh; ctrl+z takes it back."""
        if self.problem:
            self.app.toast("put the mistake right first", "warn")
            return False
        data = json.loads(self.area.text)
        change(data)
        self.area.select_all()
        self.area.insert(_dump(data))
        return True

    def add(self) -> None:
        """Choose a kind of check, and add one to start from."""
        def one(kind: str) -> None:
            fresh = json.loads(json.dumps(STARTS[kind]))
            names, n = {c.name for c in self.checks}, 2
            base = fresh["name"]
            while fresh["name"] in names:
                fresh["name"], n = f"{base}-{n}", n + 1
            if self._edit(lambda data: data["checks"].append(fresh)):
                self.area.goto(min(self.starts[-1] + 1, len(self.area.lines) - 1))
                self.area.top = self.starts[-1]
        open_palette(self.app, [Command(kind, lambda kind=kind: one(kind)) for kind in STARTS])

    # ---------------------------------------------------------------- a real one
    def ask_real(self) -> None:
        """Ask for the address of a real port, and do the check there."""
        if self.problem or self.check is None or self.busy:
            self.app.toast("it's still busy" if self.busy else "put the mistake right first", "warn")
            return

        def read(text: str) -> tuple[str, int]:
            m = re.fullmatch(r"\s*([\w.-]+):(\d{1,5})\s*", text)
            if m is None or not 0 < int(m.group(2)) < 65536:
                raise HearthValueError("an address and a port, like 192.168.1.1:80")
            return m.group(1), int(m.group(2))
        ask_text(self.app, "Try it on a real port", "Only on what's yours. An address and a port, like 192.168.1.1:80", on_submit=lambda t: self._find(*read(t)),
                 value=self.real, validate=read, width=66)

    def _find(self, host: str, port: int) -> None:
        def found(addresses: list[str]) -> None:
            address = addresses[0]
            if outside([address]):
                confirm(self.app, "Is it yours?", f"{address} isn't on a private network. Check only what's yours, or what you have permission to test.",
                        lambda: self._visit(address, port), yes="It's mine: try it", no="Cancel")
            else:
                self._visit(address, port)
        self.real = f"{host}:{port}"
        self.app.run_in_thread(lambda: parse_targets([host]), on_done=found, on_error=self._failed, name="address")

    def _failed(self, e: BaseException) -> None:
        self.busy = False
        self.app.toast(getattr(e, "message", "") or str(e), "bad")

    def _visit(self, address: str, port: int) -> None:
        c = self.check
        if c is None or self.busy:
            return
        self.busy = True

        def go() -> tuple[Attempt, Try]:
            return record(c, address, PortResult(port, "open", found=services.identify(address, port)))

        def done(got: tuple[Attempt, Try]) -> None:
            self.busy = False
            attempt, made = got
            if attempt.problem:
                self.app.toast(attempt.problem, "bad")
                return
            confirm(self.app, "Keep it as a try?", f"{c.title}: {attempt.text}. Keep what it answered as a new try? The file will then have what your device said in it.",
                    lambda: self._keep(c.name, made), yes="Keep it", no="No")
        self.app.toast(f"trying {c.name} on {address} port {port}")
        self.app.run_in_thread(go, on_done=done, on_error=self._failed, name="check")

    def _keep(self, name: str, made: Try) -> None:
        def change(data: Any) -> None:
            next(d for d in data["checks"] if d["name"] == name).setdefault("tries", []).append(made.to_dict())
        row = self.area.row
        if self._edit(change):
            self.area.goto(min(row, len(self.area.lines) - 1))
            self.trying = len(self.attempts[name]) - 1

    # ---------------------------------------------------------------- input and drawing
    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev == "escape":
            if self.area.selection is not None:
                self.area.clear_selection()
            else:
                self.leave()
            return True
        if isinstance(ev, (Key, Mouse)) or hasattr(ev, "text"):
            before = self.check
            used = self.area.handle(ev)
            if self.check is not before and (before is None or self.check is None or self.check.name != before.name):
                self.trying = 0
            return used
        return False

    def draw(self, s: Surface) -> None:
        th = _theme()
        W, H = s.width, s.height
        side = min(64, W * 2 // 5) if W >= 70 else 0
        below = 0 if side else min(9, H // 2)
        title = (self.path.name if self.path is not None else "new checks") + (" •" if self.changed else "")
        self.area.draw(panel(s, Rect(0, 0, W - side, H - 1 - below), title, focus=True))
        box = Rect(W - side, 0, side, H - 1) if side else Rect(0, H - 1 - below, W, below)
        c = self.check
        if box.h > 2:
            self._side(panel(s, box, "A mistake" if self.problem else c.name if c is not None else "No checks"), c, th)
        key_hints(s, H - 1, ([("ctrl+g", "to the mistake")] if self.problem_line >= 0 else []) + [("ctrl+s", "save"), ("ctrl+t", "next try"), ("ctrl+n", "add a check"),
                                                                ("f6", "a real port"), ("esc", "leave")])

    def _side(self, s: Surface, c: "Check | None", th: Any) -> None:
        lines: list[tuple[str, Any]] = []

        def say(text: str, style: Any, lead: str = "") -> None:
            for i, part in enumerate(wrap(text, max(4, s.width - len(lead))) or [""]):
                lines.append(((lead if not i else " " * len(lead)) + part, style))
        if self.problem:
            say(self.problem, th.bad, "✖ ")
            lines.append(("", th.text))
        attempts = self.attempts.get(c.name, []) if c is not None else []
        if c is None:
            say("There are none yet: ctrl+n adds one to start from.", th.muted)
        else:
            for_ = ", ".join(c.service) or ", ".join(map(str, c.ports)) or "everything that's recognised"
            say(f"{c.title} ({c.severity}), for {for_}", th.title)
            if not attempts:
                say("It has no tries. Add \"tries\" to see how it does: ctrl+n adds a check that has some.", th.muted)
        for i, a in enumerate(attempts):
            mark, style = {True: ("✔", th.good), False: ("✖", th.bad), None: ("·", th.text)}[a.right]
            on = i == self.trying % len(attempts)
            say(a.trying.about or f"try {i + 1}", style, f"{'▸' if on else ' '}{mark} ")
            if not on:
                continue
            say(a.text, th.text, "    ")
            facts = ", ".join(f"{k} {v}" for k, v in a.trying.facts.items())
            say(f"port {a.trying.port}" + (f": {facts}" if facts else ""), th.muted, "    ")
            for question, answer in a.asked:
                say(question, th.muted, "    → ")
                say("(no answer)" if answer is None else " ".join(answer[:300].split()) or "(empty)", th.muted, "    ← ")
            if not a.asked and not a.problem:
                say("nothing was asked", th.muted, "    ")
        for y, (text, style) in enumerate(lines[:s.height]):
            s.text(0, y, truncate(text, s.width), style)
