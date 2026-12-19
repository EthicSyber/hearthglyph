"""The UI 2.0 gallery: a small notepad built from the desktop-style pieces as they arrive.

    hearthglyph ui

A menu bar (F10, a click, or Alt and the underlined letter), right-click menus in the text,
and every menu item an action, so the command palette (ctrl+p) and the key help (f1) list
them too.
"""
from __future__ import annotations

from ..term import Key, Keymap, Scene, Surface, key_hints
from ..term.keys import Mouse
from ..term.menubar import Dropdown, MenuBar, open_context_menu
from ..term.theme import THEMES, current, set_theme
from ..term.widgets.textarea import TextArea

NOTE = """Lamplighter's notes

Every lamp on the road, and not one of them lights itself.
Try the menus: F10, a click on File, Edit, View or Help,
or Alt with the underlined letter if your terminal sends it.
Right-click in here for the editing menu.
The palette (ctrl+p) and the key help (f1) list the same actions."""


class NotepadScene(Scene):
    """The gallery."""

    def __init__(self):
        self.area = TextArea(NOTE, line_numbers=True)
        self.area.focused = True
        self.zoom = 1
        self.wrap = False
        self.saved = NOTE
        self.status = "ready"
        self.keymap = k = Keymap(name="Notepad")
        k.add("New", self.new, "ctrl+n", id="file.new", group="File", icon="+")
        k.add("Save", self.save, "ctrl+s", id="file.save", group="File", icon="↓", when=self.dirty)
        k.add("Revert", self.revert, id="file.revert", group="File", when=self.dirty, hint="back to the last save")
        k.add("Quit", lambda: self.app.quit(), "ctrl+q", id="app.quit", group="File")
        k.add("Undo", lambda: self.send("ctrl+z"), id="edit.undo", group="Edit", icon="↶",
              when=lambda: bool(self.area._undo))
        k.add("Cut line", self.cut, id="edit.cut", group="Edit", icon="✂")
        k.add("Copy line", self.copy, id="edit.copy", group="Edit", icon="◫")
        k.add("Paste", self.paste, "ctrl+v", id="edit.paste", group="Edit", icon="▣",
              when=lambda: bool(self.app and self.app.clipboard))
        k.add("Line numbers", self.toggle_numbers, id="view.numbers", group="View",
              checked=lambda: self.area.line_numbers)
        for n in (1, 2, 3):
            k.add(f"Zoom {n}×", lambda n=n: self.set_zoom(n), id=f"view.zoom-{n}", group="View",
                  checked=lambda n=n: self.zoom == n, radio=True)
        for name in THEMES:
            k.add(name.capitalize(), lambda name=name: self.set_theme(name), id=f"view.theme-{name}",
                  group="Theme", checked=lambda name=name: current().name == name, radio=True)
        k.add("About", self.about, id="help.about", group="Help")
        self.menubar = MenuBar([
            Dropdown("&File", ["file.new", "file.save", "file.revert", "-", "app.quit"]),
            Dropdown("&Edit", ["edit.undo", "-", "edit.cut", "edit.copy", "edit.paste"]),
            Dropdown("&View", ["view.numbers", Dropdown("Zoom", ["view.zoom-1", "view.zoom-2", "view.zoom-3"]),
                               Dropdown("Theme", [f"view.theme-{n}" for n in THEMES])]),
            Dropdown("&Help", ["app.keys", "help.about"]),
        ])

    def on_enter(self) -> None:
        if "app.keys" not in self.keymap:                   # the key help (f1) and palette (ctrl+p)
            self.keymap._app_ref = self.app
            self.keymap.standard(help_keys=("f1",))

    # -------------------------------------------------------------- actions
    def did(self, what: str) -> None:
        self.status = what

    def dirty(self) -> bool:
        return self.area.text != self.saved

    def send(self, key: str) -> None:
        self.area.handle(Key.parse(key))
        self.did(key)

    def new(self) -> None:
        self.area.text = ""
        self.saved = ""
        self.did("new note")

    def save(self) -> None:
        self.saved = self.area.text
        self.did("saved")

    def revert(self) -> None:
        self.area.text = self.saved
        self.did("back to the last save")

    def cut(self) -> None:
        a = self.area
        self.app.copy(a.lines[a.row])
        a._snapshot()
        del a.lines[a.row]
        if not a.lines:
            a.lines = [""]
        a.row = min(a.row, len(a.lines) - 1)
        a.col = min(a.col, len(a.lines[a.row]))
        self.did("cut a line")

    def copy(self) -> None:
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

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if self.menubar.handle(ev, self.app):
            return True
        if isinstance(ev, Mouse) and ev.button == "right" and ev.action == "press" and ev.y >= 1:
            open_context_menu(self.app, ["edit.undo", "-", "edit.cut", "edit.copy", "edit.paste", "-",
                                         Dropdown("Zoom", ["view.zoom-1", "view.zoom-2", "view.zoom-3"])],
                              ev.x, ev.y)
            return True
        return self.area.handle(ev)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        th = current()
        s.fill(" ", th.base)
        self.menubar.draw(s.sub(0, 0, s.width, 1))
        body = s.sub(0, 1, s.width, max(1, s.height - 3))
        if self.zoom > 1:                                     # bigger: a margin that grows
            m = (self.zoom - 1) * 4
            body = body.sub(m, (self.zoom - 1), max(1, body.width - 2 * m), max(1, body.height - 2 * (self.zoom - 1)))
        self.area.draw(body)
        state = "edited" if self.dirty() else "saved"
        line = f" {self.status} · {state} · line {self.area.row + 1}, column {self.area.col + 1} "
        s.text(0, s.height - 2, " " * s.width, th.highlight_dim)
        s.text(0, s.height - 2, line[:s.width], th.highlight_dim)
        key_hints(s, s.height - 1, [("f10", "menu"), ("right-click", "edit"), ("ctrl+p", "palette"),
                                    ("f1", "keys"), ("ctrl+q", "quit")], 1)


__all__ = ["NotepadScene"]
