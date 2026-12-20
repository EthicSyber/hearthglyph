"""Your adventures: the ones that come with hearthglyph, and the ones you've played or made.

:func:`entries` lists them (built-in first, then the folders you've opened, most recent first),
:func:`remember` and :func:`forget` keep the list, and :class:`AdventuresScene` is the screen on
the title launcher (``hearthglyph adventures``): enter plays, ``e`` edits, ``n`` makes a new one,
``a`` adds a folder and ``x`` takes one off the list.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..errors import HearthErrorGroup, HearthglyphException, StorageError
from ..term import Command, Key, Menu, MenuItem, Rect, Scene, Store, Surface, alert, ask_text, confirm, key_hints, \
    open_palette, panel, pick_file
from ..term.store import data_dir
from ..term.theme import current as theme
from ..term.width import truncate
from .adventure import FILE, find, is_adventure, load_adventure, write_sample

__all__ = ["BUILTIN", "Entry", "entries", "builtin", "recent", "remember", "forget", "AdventuresScene", "run"]

#: Where hearthglyph's own adventures are (each a folder).
BUILTIN = Path(__file__).parent / "adventures"
LIMIT = 30
_KEY = "library"


def _store() -> Store:
    return Store("hearthglyph", kind="hearthglyph-adventures", folder=data_dir("hearthglyph") / "adventures")


def builtin() -> list[Path]:
    """The adventures that come with hearthglyph."""
    if not BUILTIN.is_dir():
        return []
    return sorted(p for p in BUILTIN.iterdir() if is_adventure(p))


def recent() -> list[Path]:
    """Adventure folders you've played or edited, most recent first (ones that are gone are left out)."""
    try:
        got = _store().load(_KEY, default={})
    except StorageError:
        return []
    paths = [Path(p) for p in (got.get("recent") or []) if isinstance(p, str)] if isinstance(got, dict) else []
    return [p for p in paths if is_adventure(p)]


def _write(paths: list[Path]) -> None:
    try:
        _store().save(_KEY, {"recent": [str(p) for p in paths[:LIMIT]]})
    except StorageError:
        pass                                      # a list we can't keep isn't worth stopping play for


def remember(folder: "str | Path") -> None:
    """Put an adventure folder at the top of the list (built-in ones aren't listed twice)."""
    folder = find(folder).parent.resolve()
    if folder.parent == BUILTIN.resolve():
        return
    _write([folder] + [p for p in recent() if p.resolve() != folder])


def forget(folder: "str | Path") -> None:
    """Take a folder off the list (the folder itself is left alone)."""
    folder = find(folder).parent.resolve()
    _write([p for p in recent() if p.resolve() != folder])


@dataclass
class Entry:
    """One adventure in the list."""
    folder: Path
    title: str
    areas: int
    built_in: bool
    problem: str | None = None                 # why it can't be played, if it can't


def _entry(folder: Path, built_in: bool) -> Entry:
    try:
        data = load_adventure(folder)
        return Entry(folder, data["title"], len(data["areas"]), built_in)
    except HearthErrorGroup as e:
        leaves = list(e.leaves())
        first = leaves[0].message if leaves else e.message
        return Entry(folder, folder.name, 0, built_in,
                     f"{len(leaves)} problem{'s' * (len(leaves) != 1)}: {first}")
    except HearthglyphException as e:
        return Entry(folder, folder.name, 0, built_in, e.message)


def entries() -> list[Entry]:
    """Every adventure to show: built-in first, then yours."""
    return [_entry(p, True) for p in builtin()] + [_entry(p, False) for p in recent()]


class AdventuresScene(Scene):
    """The list of adventures: play, edit, make and add them."""
    theme = "ember"                 # the realm's look (see realm.ui.REALM_THEME)

    def __init__(self):
        self.items: list[Entry] = []
        self.menu = Menu([], on_select=self._play, marker="▸ ")
        self.refresh()

    def refresh(self) -> None:
        self.items = entries()
        keep = self.menu.current.value if self.menu.items else None
        self.menu.set_items([MenuItem(e.title, e, hint=("built in · " if e.built_in else "") + (
            f"can't be played: {e.problem}" if e.problem else f"{e.areas} area{'s' * (e.areas != 1)}"))
            for e in self.items] + [MenuItem("New adventure…", "new"), MenuItem("Add a folder…", "add")])
        for i, it in enumerate(self.menu.items):
            if isinstance(it.value, Entry) and keep is not None and isinstance(keep, Entry) and \
                    it.value.folder == keep.folder:
                self.menu.index = i

    def on_resume(self) -> None:
        self.refresh()

    def chosen(self) -> Entry | None:
        v = self.menu.current.value if self.menu.items else None
        return v if isinstance(v, Entry) else None

    # ------------------------------------------------------------ actions
    def _play(self, it: MenuItem) -> None:
        v = it.value
        if v == "new":
            self.new()
            return
        if v == "add":
            self.add()
            return
        if v.problem:
            alert(self.app, "Can't play it yet", f"{v.folder}\n\n{v.problem}\n\ne opens it in the editor.")
            return
        from .ui import RealmStartScene
        try:
            self.app.push(RealmStartScene(None, str(v.folder)))
        except HearthglyphException as e:
            alert(self.app, "Couldn't open", e.describe())

    def edit(self) -> None:
        e = self.chosen()
        if e is None:
            return
        if e.built_in:
            ask_text(self.app, "Copy it to edit", "Built-in adventures can't be changed; copy it to (a new folder):",
                     lambda t: self._copy_and_edit(e.folder, Path(t).expanduser()),
                     value=str(Path.cwd() / e.folder.name), validate=_new_folder)
            return
        self._edit(e.folder)

    def _edit(self, folder: Path) -> None:
        from .adveditor import AdventureEditor
        remember(folder)
        self.app.push(AdventureEditor(folder))

    def _copy_and_edit(self, src: Path, dst: Path) -> None:
        try:
            shutil.copytree(src, dst)
        except OSError as e:
            alert(self.app, "Couldn't copy it", str(e))
            return
        self._edit(dst)

    def new(self) -> None:
        def make(text):
            folder = Path(text).expanduser()
            try:
                write_sample(folder, folder.name.replace("-", " ").replace("_", " ").capitalize())
            except HearthglyphException as e:
                alert(self.app, "Couldn't make it", e.describe())
                return
            self.app.toast(f"Made {folder.name}: a village and a cellar to change", "good", 3)
            self._edit(folder)
        ask_text(self.app, "New adventure", "A new folder for it (it starts as a small working adventure):",
                 make, value=str(Path.cwd() / "my-quest"), validate=_new_folder)

    def add(self) -> None:
        def picked(p):
            if not is_adventure(p):
                alert(self.app, "Not an adventure", f"{p} isn't an {FILE}.")
                return
            remember(p)
            self.refresh()
        pick_file(self.app, Path.cwd(), patterns=[FILE], on_pick=picked)

    def drop(self) -> None:
        e = self.chosen()
        if e is None or e.built_in:
            return
        confirm(self.app, "Take it off the list", f"{e.title}\n{e.folder}\n\nThe folder stays where it is.",
                lambda: (forget(e.folder), self.refresh()), yes="Take it off", no="Keep it")

    def commands(self) -> list[Command]:
        return [Command("Play", lambda: self.menu.select(), key="enter", group="Adventure"),
                Command("Edit", self.edit, key="e", group="Adventure"),
                Command("New adventure…", self.new, key="n", group="Adventures"),
                Command("Add a folder…", self.add, key="a", group="Adventures"),
                Command("Take it off the list", self.drop, key="x", group="Adventure")]

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            if k in ("escape", "q"):
                self.app.pop(self)
                return True
            acts = {"e": self.edit, "n": self.new, "a": self.add, "x": self.drop, "delete": self.drop,
                    "ctrl+p": lambda: open_palette(self.app, self.commands)}
            if k in acts:
                acts[k]()
                return True
        return self.menu.handle(ev)

    # ------------------------------------------------------------ drawing
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        box = panel(s, Rect(0, 0, W, H - 1), "Adventures", focus=True)
        box.text(0, 0, truncate("Play hearthglyph's adventures and your own, or make one.", box.width), th.muted)
        self.menu.draw(box.sub(0, 2, box.width, max(1, box.height - 6)))
        e = self.chosen()
        if e is not None and box.height > 6:
            box.text(0, box.height - 3, truncate(str(e.folder), box.width), th.muted)
            if e.problem:
                box.text(0, box.height - 2, truncate("✖ " + e.problem, box.width), th.bad)
        key_hints(s, H - 1, [("enter", "play"), ("e", "edit"), ("n", "new"), ("a", "add a folder"),
                             ("x", "off the list"), ("esc", "back")], 1)


def _new_folder(text: str) -> None:
    from ..errors import HearthValueError
    p = Path(text.strip()).expanduser()
    if not text.strip():
        raise HearthValueError("type a folder")
    taken = any(p.iterdir()) if p.is_dir() else p.exists()       # an empty folder is fine
    if taken:
        raise HearthValueError(f"{p.name} already has things in it")


def run(**kw: Any) -> None:
    from ..term import App
    App(AdventuresScene(), title="hearthglyph · adventures", **kw).run()
