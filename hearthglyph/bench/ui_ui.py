"""The UI 2.0 gallery: a small notepad built from the desktop-style pieces as they arrive.

    hearthglyph ui

A menu bar (F10, a click, or Alt and the underlined letter), a toolbar (f6 to reach it with
the keys), a status bar whose sections can be clicked, tooltips, notes in windows to drag,
resize, stack, minimise, tile and cascade, right-click menus in the text, and every item an
action, so the command palette (ctrl+p) and the key help (f1) list them too. Selected text
drags to another place or another note, cards drag between the task board's columns, and a
file dropped on the terminal from the desktop opens in a note.
"""
from __future__ import annotations

from pathlib import Path

from ..errors import HearthglyphException
from ..term import Key, Keymap, Scene, Surface, key_hints
from ..term.dialogs import pick_file
from ..term.dragdrop import DragDrop, dropped_paths
from ..term.keys import Mouse, Paste
from ..term.store import atomic_write
from ..term.menubar import Dropdown, MenuBar, open_context_menu
from ..term.toolbar import Section, StatusBar, Toolbar, Tooltip
from ..term.theme import THEMES, current, set_theme
from ..term.buffer import Surface as _Surface
from ..term.widgets import FocusGroup, Widget
from ..term.widgets.extras import (Accordion, Breadcrumbs, ComboBox, Fold, MultiSelect, NumberBox, SortableList,
                                   ToggleGroup)
from ..term.widgets.textarea import TextArea
from ..term.windows import Desktop, Window

NOTE = """Lamplighter's notes

Every lamp on the road, and not one of them lights itself.
Try the menus: F10, a click on File, Edit, View or Help,
or Alt with the underlined letter if your terminal sends it.
Right-click in here for the editing menu.
Drag this window by its title, resize it by its corner,
or use the Window menu (f7 next, f8 minimise, f9 maximise).
The palette (ctrl+p) and the key help (f1) list the same actions."""

TODO = """To do

- trim the wicks
- more oil for the bridge lamps
- ask Hollis about the cracked glass"""


TOWNS = ("Hearthstead", "Ash Peak", "Ember Mine", "Lantern Cross", "Mill Ford", "North Bridge", "Old Kiln",
         "Riverside", "Stonegate", "Willow Hollow")


class Sampler(Widget):
    """The smaller widgets in one window: tab moves between them."""
    can_focus = True

    def __init__(self, say: "callable"):
        super().__init__()
        self.say = say
        self.crumbs = Breadcrumbs(["Road", "Hearthstead", "Bridge", "North post"],
                                  on_pick=lambda i, v: say(f"back to {v}"))
        self.flame = ToggleGroup(["Low", "Mid", "High"], value="Mid", on_change=lambda v: say(f"flame {v.lower()}"))
        self.style = ToggleGroup(["Bold", "Italic", "Underline"], multiple=True,
                                 on_change=lambda v: say(f"style {', '.join(v) or 'plain'}"))
        self.wick = NumberBox(2.5, low=0, high=10, step=0.5, decimals=1, unit="cm",
                              on_change=lambda v: say(f"wick {v} cm"))
        self.town = ComboBox(TOWNS, placeholder="type a town…", free=False, on_pick=lambda v: say(f"to {v}"))
        self.jobs = MultiSelect(["trim wicks", "fill oil", "clean glass", "check posts", "log hours"],
                                values=["fill oil"], on_change=lambda v: say(f"{len(v)} jobs ticked"))
        self.folds = Accordion([Fold("What these are", "The smaller widgets of UI 2.0:\ntab moves between them."),
                                Fold("Keys", "←→ toggles · ↑↓ number · type in the town\nspace ticks · a: all"),
                                Fold("Mouse", "click, and the wheel on the number")], single=True)
        self.group = FocusGroup(self.crumbs, self.flame, self.style, self.wick, self.town, self.jobs, self.folds)

    def handle(self, ev) -> bool:
        return self.group.handle(ev)

    def draw(self, s) -> None:
        super().draw(s)
        from ..term.theme import current
        th = current()
        cur = self.group.current
        for w in self.group.widgets:
            w.focused = self.focused and w is cur
        rows = [("path", self.crumbs, 1), ("flame", self.flame, 1), ("style", self.style, 1), ("wick", self.wick, 1),
                ("town", self.town, 1), ("jobs", self.jobs, 5), ("notes", self.folds, 6)]
        y = 0
        for label, w, h in rows:
            if y >= s.height:
                break
            s.text(0, y, f"{label:>6} ", th.muted)
            w.draw(s.sub(7, y, max(1, min(s.width - 7, 34)), min(h, s.height - y)))
            y += h + (1 if h == 1 else 0)
        self.group.draw_overlays(_Surface(s.buffer))          # the town suggestions, over everything


MAX_FILE = 1_000_000
"""The biggest file a note opens (bytes)."""

BOARD = {"To do": ["trim the wicks", "more oil for the bridge lamps", "ask Hollis about the glass",
                   "sweep the bell tower"],
         "Doing": ["mend the north post lamp"],
         "Done": ["light the square"]}


class Board(Widget):
    """A task board: cards drag between the columns (or shift+↑↓ / [ ] within one; tab moves
    between columns)."""
    can_focus = True

    def __init__(self, say: "callable"):
        super().__init__()
        self.say = say
        self.titles = list(BOARD)
        self.lists = [SortableList(BOARD[t], group="board", empty="drop cards here",
                                   on_change=lambda items, t=t: say(f"{t}: {len(items)} card"
                                                                    f"{'' if len(items) == 1 else 's'}"))
                      for t in self.titles]
        self.group = FocusGroup(*self.lists)

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action == "press":
            for lst in self.lists:                              # a click chooses the column too
                if lst.contains(ev.x, ev.y):
                    self.group.focus(lst)
        return self.group.handle(ev)

    def draw(self, s) -> None:
        super().draw(s)
        th = current()
        n = len(self.lists)
        w = max(6, (s.width - (n - 1)) // n)
        cur = self.group.current
        for i, (title, lst) in enumerate(zip(self.titles, self.lists)):
            x = i * (w + 1)
            lst.focused = self.focused and lst is cur
            s.text(x, 0, f" {title} ({len(lst.items)}) "[:w], th.accent if lst.focused else th.title)
            lst.draw(s.sub(x, 1, w, max(1, s.height - 1)))
            if i:
                for y in range(s.height):
                    s.text(x - 1, y, "│", th.border)


def _count(text: str) -> str:
    """'12 characters' or '3 lines' for the status line."""
    lines = text.count("\n")
    if lines:
        return f"{lines + (0 if text.endswith(chr(10)) else 1)} lines"
    return f"{len(text)} character{'' if len(text) == 1 else 's'}"


class NotepadScene(Scene):
    """The gallery."""
    mouse_moves = True                         # tooltips and hover follow the mouse

    def __init__(self):
        self.desk = Desktop()
        self.blank = TextArea("", read_only=True)             # what the edit actions see with no window
        self.count = 0
        self.zoom = 1
        self.status = "ready"
        self.dnd = DragDrop(at=self._under, on_drop=self._dropped)
        self.open_note("Lamplighter", NOTE, 1, 0, 64, 14)
        self.open_note("To do", TODO, 40, 7, 36, 9)
        self.keymap = k = Keymap(name="Notepad")
        k.add("Clear", self.new, id="file.new", group="File", icon="+", when=self.has_note,
              hint="empty the note")
        k.add("Save", self.save, "ctrl+s", id="file.save", group="File", icon="↓", when=self.dirty)
        k.add("Revert", self.revert, id="file.revert", group="File", when=self.dirty, hint="back to the last save")
        k.add("Quit", lambda: self.app.quit(), "ctrl+q", id="app.quit", group="File")
        has = self.has_window
        k.add("New window", lambda: self.open_note(), "ctrl+n", id="window.new", group="Window", icon="❐")
        k.add("Next window", lambda: self.window("next"), "f7", id="window.next", group="Window", icon="⇄",
              when=lambda: len(self.desk.windows) > 1)
        k.add("Minimise", lambda: self.window("minimise"), "f8", id="window.min", group="Window", when=has)
        k.add("Maximise or restore", lambda: self.window("maximise"), "f9", id="window.max", group="Window",
              when=has, checked=lambda: bool(self.desk.focused and self.desk.focused.maximised))
        k.add("Move or resize with keys", lambda: self.window("move_mode"), "f4", id="window.move", group="Window",
              when=has, hint="arrows move, shift+arrows resize, enter when done")
        k.add("Close window", lambda: self.window("close"), "ctrl+w", id="window.close", group="Window", when=has)
        k.add("Tile", lambda: self.window("tile"), id="window.tile", group="Window", icon="▦", when=has)
        k.add("Widget sampler", self.open_sampler, id="window.sampler", group="Window", icon="◈",
              hint="the smaller widgets")
        k.add("Task board", self.open_board, id="window.board", group="Window", icon="▤",
              hint="drag cards between the columns")
        k.add("Open file…", self.choose_file, "ctrl+o", id="file.open", group="File", icon="⌂",
              hint="or drop a file on the terminal")
        k.add("Cascade", lambda: self.window("cascade"), id="window.cascade", group="Window", icon="◩", when=has)
        k.add("Undo", lambda: self.send("ctrl+z"), id="edit.undo", group="Edit", icon="↶",
              when=lambda: bool(self.area._undo))
        k.add("Cut", self.cut, "ctrl+x", id="edit.cut", group="Edit", icon="✂",
              hint="the selection, or the line when nothing is selected")
        k.add("Copy", self.copy, "ctrl+g", "ctrl+insert", id="edit.copy", group="Edit", icon="◫",
              hint="the selection, or the line when nothing is selected")
        k.add("Paste", self.paste, "ctrl+v", id="edit.paste", group="Edit", icon="▣",
              when=lambda: bool(self.app and self.app.clipboard))
        k.add("Select all", lambda: self.area.select_all(), "ctrl+l", id="edit.all", group="Edit", when=self.has_note)
        k.add("Line numbers", self.toggle_numbers, id="view.numbers", group="View", icon="#",
              checked=lambda: self.area.line_numbers)
        for n in (1, 2, 3):
            k.add(f"Zoom {n}×", lambda n=n: self.set_zoom(n), id=f"view.zoom-{n}", group="View", icon=f"{n}×",
                  checked=lambda n=n: self.zoom == n, radio=True)
        for name in THEMES:
            k.add(name.capitalize(), lambda name=name: self.set_theme(name), id=f"view.theme-{name}",
                  group="Theme", checked=lambda name=name: current().name == name, radio=True)
        k.add("About", self.about, id="help.about", group="Help")
        self.menubar = MenuBar([
            Dropdown("&File", ["window.new", "file.open", "file.save", "file.revert", "file.new", "-", "app.quit"]),
            Dropdown("&Edit", ["edit.undo", "-", "edit.cut", "edit.copy", "edit.paste", "-", "edit.all"]),
            Dropdown("&View", ["view.numbers", Dropdown("Zoom", ["view.zoom-1", "view.zoom-2", "view.zoom-3"]),
                               Dropdown("Theme", [f"view.theme-{n}" for n in THEMES])]),
            Dropdown("&Window", ["window.new", "window.sampler", "window.board", "window.next", "-", "window.min", "window.max",
                                 "window.move", "window.close", "-", "window.tile", "window.cascade"]),
            Dropdown("&Help", ["app.keys", "help.about"]),
        ])
        self.toolbar = Toolbar(["window.new", "file.save", "|", "edit.undo", "edit.cut", "edit.copy", "edit.paste",
                                "|", "view.numbers", "|", "window.next", "window.tile", "window.cascade", "|",
                                "view.zoom-1", "view.zoom-2", "view.zoom-3"], focus_keys=("f6",))
        themes = list(THEMES)
        self.statusbar = StatusBar([
            Section(lambda: self.status, tip="what just happened"),
            Section(lambda: ("edited" if self.dirty() else "saved") if self.has_window() else "", width=8,
                    align="center",
                    tip="click to save", on_click=lambda: self.keymap.trigger("file.save")),
            Section(self.where,
                    width=20, align="right", tip="where the cursor is, or how much is selected"),
            Section(lambda: f"{len(self.desk.windows)} window{'' if len(self.desk.windows) == 1 else 's'}",
                    width=11, align="center", tip="click for the next one", on_click=lambda: self.window("next")),
            Section(lambda: f"{self.zoom}×", width=5, align="center", tip="click to zoom",
                    on_click=lambda: self.set_zoom(self.zoom % 3 + 1)),
            Section(lambda: current().name, width=8, align="center", tip="click for the next theme",
                    on_click=lambda: self.set_theme(themes[(themes.index(current().name) + 1) % len(themes)])),
        ])
        self.tips = Tooltip()

    def on_enter(self) -> None:
        if "app.keys" not in self.keymap:                   # the key help (f1) and palette (ctrl+p)
            self.keymap._app_ref = self.app
            self.keymap.standard(help_keys=("f1",))

    # -------------------------------------------------------------- windows
    @property
    def area(self) -> TextArea:
        """The focused note's text (an empty, read-only one with no note in front)."""
        win = self.desk.focused
        return win.content if win is not None and isinstance(win.content, TextArea) else self.blank

    def where(self) -> str:
        if not self.has_window():
            return ""
        text = self.area.selected_text
        if text:
            return f"{_count(text).replace('character', 'char')} selected"
        return f"Ln {self.area.row + 1}, Col {self.area.col + 1}"

    def has_window(self) -> bool:
        return self.desk.focused is not None

    def has_note(self) -> bool:
        return self.desk.focused is not None and isinstance(self.desk.focused.content, TextArea)

    def open_note(self, title: str | None = None, text: str = "", x: int | None = None, y: int | None = None,
                  w: int = 44, h: int = 12) -> Window:
        self.count += 1
        name = title or f"Note {self.count}"
        area = TextArea(text, line_numbers=True)
        win = Window(lambda: f"{name}{' •' if self.dirty(win) else ''}", area, 4 + self.count * 3 if x is None else x,
                     1 + self.count if y is None else y, w, h, min_w=20, min_h=5, on_close=self.closing,
                     data={"saved": text, "name": name})
        self.desk.add(win)
        self.did(f"opened {name}")
        return win

    def open_sampler(self) -> Window:
        for win in self.desk.windows:                          # one is enough
            if win.data.get("sampler"):
                self.desk.focus(win)
                return win
        win = Window("Widget sampler", Sampler(self.did), 6, 2, 46, 24, min_w=30, min_h=10,
                     data={"sampler": True, "name": "Widget sampler"})
        self.desk.add(win)
        self.did("the widget sampler")
        return win

    def open_board(self) -> Window:
        for win in self.desk.windows:
            if win.data.get("board"):
                self.desk.focus(win)
                return win
        win = Window("Task board", Board(self.did), 10, 3, 60, 14, min_w=36, min_h=6,
                     data={"board": True, "name": "Task board"})
        self.desk.add(win)
        self.did("the task board: drag the cards")
        return win

    def choose_file(self) -> None:
        pick_file(self.app, Path.cwd(), on_pick=self.open_file)

    def open_file(self, path: "Path | str") -> Window | None:
        """Open a text file in a note (or bring its note to the front)."""
        path = Path(path)
        for win in self.desk.windows:
            if win.data.get("path") == path:
                self.desk.focus(win)
                return win
        try:
            if path.stat().st_size > MAX_FILE:
                self.app.toast(f"{path.name} is too big for a note", "warn")
                return None
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            self.app.toast(f"can't open {path.name}: {e.strerror or e}", "bad")
            return None
        if "\x00" in text:
            self.app.toast(f"{path.name} isn't a text file", "warn")
            return None
        text = text.replace("\r\n", "\n")
        win = self.open_note(path.name, text.removesuffix("\n"))
        win.data["path"] = path
        win.data["newline"] = text.endswith("\n")
        return win

    def closing(self, win: Window) -> bool:
        if win.data.get("sampler") or win.data.get("board"):
            return True
        if self.dirty(win) and not win.data.get("warned"):
            win.data["warned"] = True
            self.app.toast(f"{win.data['name']} has changes: close again to lose them", "warn", 2.5)
            return False
        self.did(f"closed {win.data['name']}")
        return True

    def window(self, what: str) -> None:
        getattr(self.desk, what)()
        win = self.desk.focused
        self.did({"next": f"on to {win.data['name'] if win else 'nothing'}", "minimise": "minimised",
                  "maximise": "maximised" if win and win.maximised else "restored", "close": self.status,
                  "tile": "tiled", "cascade": "cascaded", "move_mode": "arrows move, shift+arrows resize, enter"}[what])

    # -------------------------------------------------------------- actions
    def did(self, what: str) -> None:
        self.status = what

    def dirty(self, win: Window | None = None) -> bool:
        win = win or self.desk.focused
        return win is not None and "saved" in win.data and win.content.text != win.data["saved"]

    def send(self, key: str) -> None:
        self.area.handle(Key.parse(key))
        self.did(key)

    def new(self) -> None:
        self.area._snapshot()
        self.area.text = ""
        self.did("cleared")

    def save(self) -> None:
        win = self.desk.focused
        path = win.data.get("path")
        if path is not None:                                  # a note from a file goes back to it
            try:
                atomic_write(path, win.content.text + ("\n" if win.data.get("newline") else ""))
            except (OSError, HearthglyphException) as e:
                self.app.toast(f"not saved: {e}", "bad")
                return
        win.data["saved"] = win.content.text
        win.data.pop("warned", None)
        self.did(f"saved {win.data['name']}" + (f" to {path}" if path is not None else ""))

    def revert(self) -> None:
        win = self.desk.focused
        win.content.text = win.data["saved"]
        self.did("back to the last save")

    def cut(self) -> None:
        a = self.area
        if a.selection is not None:
            text = a.cut()
            self.app.copy(text)
            self.did(f"cut {_count(text)}")
            return
        self.app.copy(a.lines[a.row])
        a._snapshot()
        del a.lines[a.row]
        if not a.lines:
            a.lines = [""]
        a.row = min(a.row, len(a.lines) - 1)
        a.col = min(a.col, len(a.lines[a.row]))
        self.did("cut a line")

    def copy(self) -> None:
        if self.area.selection is not None:
            text = self.area.copy()
            self.app.copy(text)
            self.did(f"copied {_count(text)}")
            return
        self.app.copy(self.area.lines[self.area.row])
        self.did("copied a line")

    def paste(self) -> None:
        self.area.insert(self.app.clipboard)
        self.did("pasted")

    def toggle_numbers(self) -> None:
        self.area.line_numbers = not self.area.line_numbers
        self.did(f"line numbers {'on' if self.area.line_numbers else 'off'}")

    def set_zoom(self, n: int) -> None:
        self.zoom = n
        self.did(f"zoom {n}×")

    def set_theme(self, name: str) -> None:
        set_theme(name)
        self.did(f"{name} theme")

    def about(self) -> None:
        self.app.toast("hearthglyph · UI 2.0 notepad", "info", 2.0)
        self.did("about")

    # -------------------------------------------------------- drag and drop
    def _under(self, x: int, y: int) -> list:
        """The widgets under a point that take part in drags: those of the window there."""
        win = self.desk.window_at(x, y)
        if win is None or win.minimised:
            return []
        return list(getattr(win.content, "lists", [win.content]))

    def _dropped(self, data, target) -> None:
        for win in self.desk.windows:
            if target is win.content or target in getattr(win.content, "lists", ()):
                self.desk.focus(win)
                if isinstance(win.content, Board):
                    win.content.group.focus(target)
                break
        self.did(f"dropped “{data.label}”")

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Key) or (isinstance(ev, Mouse) and ev.action == "press"):
            self.tips.hide()
        if self.dnd.handle(ev):
            if isinstance(ev, Mouse) and ev.action == "release":
                self.desk.let_go()
            return True
        if isinstance(ev, Paste):
            paths = dropped_paths(ev.text)
            if paths:                                         # files dropped on the terminal
                opened = [p for p in paths if p.is_file() and self.open_file(p)]
                if opened:
                    self.did(f"opened {', '.join(p.name for p in opened)}")
                return True
        if self.menubar.handle(ev, self.app):
            return True
        if self.toolbar.handle(ev, self.app) or self.statusbar.handle(ev):
            return True
        if isinstance(ev, Mouse) and ev.button == "right" and ev.action == "press":
            win = self.desk.window_at(ev.x, ev.y)
            if win is not None:
                self.desk.focus(win)
                open_context_menu(self.app, ["edit.undo", "-", "edit.cut", "edit.copy", "edit.paste",
                                             "edit.all", "-", "window.max", "window.close"], ev.x, ev.y)
                return True
        return self.desk.handle(ev)

    def update(self, dt: float) -> None:
        if self.tips.update(dt, self.toolbar.tip() or self.statusbar.tip()):
            self.app.dirty = True                             # a tooltip came or went: redraw

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = current()
        s.fill(" ", th.base)
        self.menubar.draw(s.sub(0, 0, s.width, 1))
        self.toolbar.app = self.app
        self.toolbar.draw(s.sub(0, 1, s.width, 1))
        body = s.sub(0, 2, s.width, max(1, s.height - 4))
        if self.zoom > 1:                                     # bigger: a margin that grows
            m = (self.zoom - 1) * 4
            body = body.sub(m, (self.zoom - 1), max(1, body.width - 2 * m), max(1, body.height - 2 * (self.zoom - 1)))
        self.desk.draw(body)
        if not self.desk.windows:
            body.text(2, 1, "No windows open: ctrl+n (or File ▸ New window) opens one.", th.muted)
        elif self.desk.focused is None:
            body.text(2, 1, "Every window is minimised: click one on the taskbar.", th.muted)
        self.statusbar.draw(s.sub(0, s.height - 2, s.width, 1))
        key_hints(s, s.height - 1, [("f10", "menu"), ("f6", "toolbar"), ("f7", "next window"), ("f4", "move"),
                                    ("ctrl+p", "palette"), ("f1", "keys"), ("ctrl+q", "quit")], 1)
        self.dnd.draw(s)
        self.tips.draw(s)


__all__ = ["NotepadScene"]
