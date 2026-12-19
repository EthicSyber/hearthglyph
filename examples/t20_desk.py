"""Tutorial 20: a desktop-style app, the Lamp Office.

Two windows on a desktop: the night's rounds (lamps to light, dragged across to Lit) and a log
to write in. A menu bar, toolbar and right-click menu made from one list of commands, tooltips,
a status bar, text selection and the clipboard, drag and drop, and files dropped on the
terminal opened in windows of their own.

    python examples/t20_desk.py         # F10 or a click for the menus; ctrl+q quits
"""
from __future__ import annotations

from pathlib import Path

from hearthglyph.term import (App, Command, DragDrop, Key, Paste, Scene, SortableList, TextArea, Widget,
                              atomic_write, dropped_paths, key_hints, current_theme)
from hearthglyph.term.chrome import Chrome
from hearthglyph.term.toolbar import Section, StatusBar
from hearthglyph.term.windows import Desktop, Window

LAMPS = ["North Bridge", "Mill Ford", "Old Kiln", "Stonegate", "Willow Hollow", "Lantern Cross"]


class Rounds(Widget):
    """Two lists side by side: lamps still to light, and lamps lit. They share a group, so lamps
    drag between them."""
    can_focus = True

    def __init__(self, on_change):
        super().__init__()
        self.dark = SortableList(LAMPS, group="lamps", on_change=on_change)
        self.lit = SortableList([], group="lamps", empty="drag lamps here", on_change=on_change)
        self.lists = [self.dark, self.lit]                # what the drag and drop looks for

    def handle(self, ev) -> bool:
        return self.dark.handle(ev)                       # keys: ↑↓, shift+↑↓ to reorder

    def draw(self, s) -> None:
        super().draw(s)
        th = current_theme()
        half = (s.width - 1) // 2
        s.text(0, 0, f" To light ({len(self.dark.items)})", th.title)
        s.text(half + 1, 0, f" Lit ({len(self.lit.items)})", th.title)
        self.dark.focused = self.focused
        self.dark.draw(s.sub(0, 1, half, s.height - 1))
        self.lit.draw(s.sub(half + 1, 1, s.width - half - 1, s.height - 1))
        for y in range(s.height):
            s.text(half, y, "│", th.border)


class Office(Scene):
    mouse_moves = True                                    # so tooltips follow the mouse

    def __init__(self, log_file: str = "lamp-log.txt"):
        self.log_file = Path(log_file)
        self.message = "drag a lamp to Lit, or into the log"
        self.rounds = Rounds(on_change=lambda items: None)
        self.log = TextArea("Lamp log\n\n", line_numbers=True)
        self.desk = Desktop()
        self.desk.add(Window("Rounds", self.rounds, 1, 0, 46, 11, closable=False))
        self.desk.add(Window("Log", self.log, 24, 7, 50, 12, closable=False))
        self.dnd = DragDrop(at=self.under, on_drop=self.dropped)
        self.chrome = Chrome(self.commands, order=["File", "Edit", "Rounds", "Window"],
                             tools=[("Save the log", "↓"), "|", ("Cut", "✂"), ("Copy", "◫"), ("Paste", "▣"), "|",
                                    ("Light the next lamp", "✦"), ("Start again", "↺"), "|", ("Tile", "▦")],
                             context=self.right_click)
        self.status = StatusBar([Section(lambda: self.message),
                                 Section(lambda: f"{len(self.rounds.lit.items)} of {len(LAMPS)} lit", width=12,
                                         align="right", tip="the night's rounds")])

    # ----------------------------------------------------------- commands
    def commands(self) -> list[Command]:
        sel = self.log.selection is not None
        return [
            Command("Save the log", self.save, key="ctrl+s", group="File", hint=str(self.log_file)),
            Command("Quit", lambda: self.app.quit(), key="ctrl+q", group="File"),
            Command("Undo", lambda: self.log.handle(Key.parse("ctrl+z")), key="ctrl+z", group="Edit"),
            Command("Cut", self.cut, key="ctrl+x", group="Edit", enabled=sel),
            Command("Copy", lambda: self.app.copy(self.log.copy()), key="ctrl+g", group="Edit", enabled=sel),
            Command("Paste", lambda: self.log.insert(self.app.clipboard), key="ctrl+v", group="Edit",
                    enabled=bool(self.app and self.app.clipboard)),
            Command("Select all", self.log.select_all, key="ctrl+l", group="Edit"),
            Command("Light the next lamp", self.light_next, key="f5", group="Rounds"),
            Command("Start again", self.start_again, group="Rounds"),
            Command("Next window", lambda: self.desk.next(), key="f7", group="Window"),
            Command("Tile", self.desk.tile, group="Window"),
            Command("Cascade", self.desk.cascade, group="Window"),
        ]

    def cut(self) -> None:
        self.app.copy(self.log.cut())

    def write(self, line: str) -> None:
        self.log.goto(len(self.log.lines) - 1, len(self.log.lines[-1]))
        self.log.insert(("" if not self.log.lines[-1] else "\n") + line)

    def light_next(self) -> None:
        if self.rounds.dark.items:
            lamp = self.rounds.dark.remove(0)
            self.rounds.lit.insert(lamp)
            self.write(f"lit {lamp}")
            self.message = f"lit {lamp}"

    def start_again(self) -> None:
        self.rounds.dark.items[:] = LAMPS
        self.rounds.lit.items.clear()
        self.message = "all dark again"

    def save(self) -> None:
        atomic_write(self.log_file, self.log.text + "\n")
        self.message = f"saved {self.log_file}"

    def right_click(self, x: int, y: int):
        """A right-click in the log offers the editing commands; elsewhere, the rounds."""
        if self.log.contains(x, y):
            return self.chrome.entries("Edit")
        return self.chrome.entries("Rounds")

    # ------------------------------------------------------ drag and drop
    def under(self, x: int, y: int) -> list:
        win = self.desk.window_at(x, y)
        return [] if win is None else list(getattr(win.content, "lists", [win.content]))

    def dropped(self, data, target) -> None:
        if target is self.rounds.lit:
            self.write(f"lit {data.value}")
        self.message = f"dropped {data.label}"

    def open_file(self, path: Path) -> None:
        text = path.read_text(encoding="utf-8", errors="replace")
        self.desk.add(Window(path.name, TextArea(text, read_only=True), 6, 3, 50, 14))
        self.message = f"opened {path.name}"

    # --------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if self.dnd.handle(ev):
            self.desk.let_go()                            # the drop took the release
            return True
        if self.chrome.handle(ev, self.app) or self.status.handle(ev):
            return True
        if isinstance(ev, Paste) and (paths := dropped_paths(ev.text)):
            for path in paths:
                if path.is_file():
                    self.open_file(path)
            return True
        if isinstance(ev, Key):
            for c in self.commands():
                if c.key == str(ev) and c.enabled:
                    c.action()
                    return True
        return self.desk.handle(ev)

    def update(self, dt: float) -> None:
        if self.chrome.update(dt):
            self.app.dirty = True

    def draw(self, s) -> None:
        full = s
        s.fill(" ", current_theme().base)
        s = self.chrome.draw(s)
        self.desk.draw(s.sub(0, 0, s.width, s.height - 2))
        self.status.draw(s.sub(0, s.height - 2, s.width, 1))
        key_hints(s, s.height - 1, [("f10", "menus"), ("f5", "light"), ("f7", "next window"),
                                    ("ctrl+s", "save"), ("ctrl+q", "quit")], 1)
        self.dnd.draw(full)
        self.chrome.draw_tips(full)


def main() -> None:
    App(Office(), title="Lamp Office").run()


if __name__ == "__main__":
    main()
