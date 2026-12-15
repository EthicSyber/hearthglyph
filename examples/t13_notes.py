"""Tutorial 13 - a notes app: Markdown preview, an editor, a file picker and a command palette.

    python examples/t13_notes.py [folder]

Keys: ctrl+p commands, ctrl+o open, ctrl+n new, ctrl+e edit/preview, ctrl+s save, q quits.
"""
import sys
from pathlib import Path

from hearthglyph.errors import HearthglyphException
from hearthglyph.term import (App, Command, Key, Markdown, Rect, Scene, Settings, Store, Surface, TextArea, atomic_write,
                              confirm, key_hints, open_palette, panel, pick_file)

WELCOME = """# Notes

Press **ctrl+o** to open a Markdown file, **ctrl+n** to start a new one, or **ctrl+p** to
see every command.

- **ctrl+e** switches between the preview and the editor
- **ctrl+s** saves (safely: the old file stays intact until the new one is written)
- recent files are remembered between runs
"""


class Notes(Scene):
    def __init__(self, folder: Path | None = None, data: Path | None = None) -> None:
        self.folder = Path(folder or Path.cwd())
        self.prefs = Settings(Store("hearthglyph-notes", folder=data), {"recent": []})
        self.path: Path | None = None
        self.saved_text = WELCOME
        self.preview = Markdown(WELCOME, on_link=lambda url: self.app.toast(url, "info", 3))
        self.editor = TextArea(WELCOME, line_numbers=True)
        self.preview.focused = self.editor.focused = True    # only the one being shown gets keys
        self.editing = False

    # ------------------------------------------------------------ files
    @property
    def dirty(self) -> bool:
        return self.editor.text != self.saved_text

    def open(self, path: Path) -> None:
        try:
            text = path.read_text("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            self.app.toast(f"Couldn't open {path.name}: {e}", "bad", 4)
            return
        self.path, self.saved_text = path, text
        self.editor.text = text
        self.preview.set_text(text)
        self.editing = False
        recent = [str(path)] + [p for p in self.prefs["recent"] if p != str(path)]
        self.prefs["recent"] = recent[:8]

    def save(self, then=None) -> None:
        if self.path is None:
            pick_file(self.app, self.folder, mode="save", name="untitled.md",
                      on_pick=lambda p: (setattr(self, "path", p), self.save(then)))
            return
        try:
            atomic_write(self.path, self.editor.text)
        except HearthglyphException as e:
            self.app.toast(f"Couldn't save: {e.message}", "bad", 4)
            return
        self.saved_text = self.editor.text
        self.app.toast(f"Saved {self.path.name}", "good", 1.5)
        if then:
            then()

    def unless_dirty(self, action) -> None:
        """Run ``action``, asking first if there are unsaved changes."""
        if self.dirty:
            confirm(self.app, "Unsaved changes", "Discard your changes?", action, yes="Discard", no="Keep editing")
        else:
            action()

    def new(self) -> None:
        def go():
            self.path, self.saved_text = None, ""
            self.editor.text = ""
            self.editing = True
        self.unless_dirty(go)

    def toggle(self) -> None:
        self.editing = not self.editing
        if not self.editing:
            self.preview.set_text(self.editor.text)

    # --------------------------------------------------------- commands
    def commands(self) -> list[Command]:
        cmds = [
            Command("Open file…", lambda: self.unless_dirty(self.choose), key="ctrl+o", group="File"),
            Command("New note", self.new, key="ctrl+n", group="File"),
            Command("Save", self.save, key="ctrl+s", group="File", enabled=self.dirty or self.path is None),
            Command("Edit" if not self.editing else "Preview", self.toggle, key="ctrl+e", group="View"),
            Command("Quit", self.quit, key="q"),
        ]
        for p in self.prefs["recent"]:
            cmds.append(Command(Path(p).name, (lambda p=p: self.unless_dirty(lambda: self.open(Path(p)))),
                                hint=str(Path(p).parent), group="Recent"))
        return cmds

    def choose(self) -> None:
        pick_file(self.app, self.folder, patterns=["*.md", "*.markdown", "*.txt"], on_pick=self.open)

    def quit(self) -> None:
        self.unless_dirty(self.app.quit)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            actions = {"ctrl+p": lambda: open_palette(self.app, self.commands),
                       "ctrl+o": lambda: self.unless_dirty(self.choose), "ctrl+n": self.new,
                       "ctrl+s": self.save, "ctrl+e": self.toggle}
            if str(ev) in actions:
                actions[str(ev)]()
                return True
            if not self.editing and ev in ("q", "escape"):
                self.quit()
                return True
        return (self.editor if self.editing else self.preview).handle(ev)

    def draw(self, s: Surface) -> None:
        name = self.path.name if self.path else "untitled"
        title = f"{name}{' *' if self.dirty else ''} · {'editing' if self.editing else 'preview'}"
        box = panel(s, Rect(0, 0, s.width, s.height - 1), title, focus=True)
        (self.editor if self.editing else self.preview).draw(box)
        key_hints(s, s.height - 1, [("ctrl+p", "commands"), ("ctrl+o", "open"), ("ctrl+e", "edit"),
                                    ("ctrl+s", "save"), ("q", "quit")], 1)


def make_scene(folder=None, data=None) -> Scene:
    return Notes(folder, data)


if __name__ == "__main__":
    App(make_scene(Path(sys.argv[1]) if len(sys.argv) > 1 else None), title="Notes").run()
