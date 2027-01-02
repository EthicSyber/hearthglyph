"""``hearthglyph new NAME``: a small, working starting point for an app or a tool, with a test.

Templates:

* ``app`` - a task list: a table, keys people can change (``?``), the command palette, saving,
  and a remembered layout
* ``tool`` - a command-line tool with a form when run without arguments (from argparse) that
  scans a folder in the background and shows the files in a filterable table
"""
from __future__ import annotations

import re
from pathlib import Path

from .errors import HearthValueError, StorageError

__all__ = ["TEMPLATES", "new_project"]

TEMPLATES = {
    "app": "a task list: table, changeable keys, palette, saving and a remembered layout",
    "tool": "a command-line tool: a form from argparse, background work and a filterable table",
    "adventure": "an adventure for the realm: two maps joined by a cave, a person, a sprite and a foe to beat",
    "platformer": "a platformer on the game engine: a level you edit as text, a hero to edit in the sprite editor, "
                  "coins, walkers, a lift, settings, achievements, replays and ghosts",
    "dungeon": "a first-person dungeon crawl: dungeons drawn as text and painted in the dungeon editor, "
               "keys and locked doors, creatures (and one of your own), best times and achievements",
    "fighter": "a fighting game made of files: two fighters, a stage and endings, with arcade, versus, "
               "training, combo trials and replays, and the fighter, move and stage editors",
    "roguelike": "a roguelike made of files: monsters, loot and how deep it goes, new floors every game, "
                 "and the monster and loot editors",
    "shooter": "a first-person fight in true 3D: two levels, an enemy and a weapon of its own, and the level, "
               "armoury and model editors, with best times and achievements",
    "strategy": "a real-time strategy game made of files: two maps, a mission, rules with a unit of its own, "
                "skirmishes against the computer, and the map and unit editors",
    "tactics": "a grid tactics game made of files: two battles with the white and black knights, jobs with one "
               "of its own, and the battle-map and job editors",
    "rhythm": "a rhythm game made of files: two songs charted into notes, best scores, and the tracker and step "
              "sequencer to write your own",
    "blocks": "a falling-block puzzle whose pieces are a file: rows that burn, cinders that blast, chains, "
              "and the best score kept",
    "match": "a match-three puzzle whose pieces are a file: lines that burn, brands, firepots and blazes, "
             "levels, and the best score kept",
    "racer": "a road racer whose course is a file: the road piece by piece, the clock, the other cars, "
             "the colours and your car",
    "shmup": "a shoot-'em-up whose waves are a file: the waves in turn, wardens, gunships, lives, and your "
             "ship's and lasers' colours",
    "novel": "a visual novel whose story is a plain text file: two people, a choice that matters, two endings, "
             "portraits to draw in the sprite editor, moving backgrounds, and the story editor",
    "deck": "a deckbuilder whose cards, arms and foes are a file: a climb of fights, rests, shops, shrines "
            "and forges to a boss, and pictures to draw in the sprite editor",
    "vania": "a metroidvania whose world is a file: rooms drawn as rows of tiles, two powers that open the way, "
             "rubble to break, foes, a boss, a check that it can be finished, and pictures to draw",
    "protocol": "a network protocol described in a file, so captures show its messages decoded: a weather station's, "
                "a sample capture to try it on, and tests",
    "check": "checks of your own for hearthglyph scan: one that's only data, a harder one in Python, pretend devices "
             "to try them on, and tests",
    "firewall": "firewall rules in one file for Windows, macOS and Linux, connections to try on them, and tests",
    "logs": "a log format of your own, so hearthglyph logs can read a program's log: the format with lines to try it on, a sample log, and tests",
    "detect": "detection rules of your own for hearthglyph detect: one about a single event and one about several, a log they find something in, one they shouldn't, and tests",
}

#: Templates kept as real folders in hearthglyph/templates (copied, with placeholders filled in).
FOLDER_TEMPLATES = ("platformer", "dungeon", "fighter", "roguelike", "shooter", "strategy", "tactics", "rhythm",
                    "blocks", "match", "racer", "shmup", "novel", "deck", "vania", "protocol", "check", "firewall", "logs",
                    "detect")
_FILLED = (".py", ".md", ".txt", ".toml", ".json", ".story", ".rules", ".logformat", ".yml")

_ADVENTURE_README = """# {title}

An adventure for [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s realm.

```sh
hearthglyph play .                      # play it
hearthglyph mapedit .                   # edit it: areas, exits, the title and goal (F5 plays it)
hearthglyph spriteedit art/lamp.json    # change the lamp
```

- `adventure.json` ties it together: the title and intro, which maps are areas, where you start,
  the exits between areas (on stairs or caves), the money, and the foe whose defeat wins.
- `village.json` and `cellar.json` are map files.
- `art/lamp.json` is a sprite, shared by every area through `adventure.json`'s `"sprites"`.

In the editor, `ctrl+n` adds an area and `o` (among things) makes an exit to it. If something's
wrong, `F6` in the editor (or `hearthglyph play .`) says what and where.
"""

_APP = '''"""{title}: a task list made with hearthglyph.

    python app.py

Keys: a add, space done/not done, d delete, / filter, ? every key, ctrl+p any command, q quit.
"""
from hearthglyph.term import (App, Column, Keymap, Layouts, Scene, Store, Table, TextInput, ask_text,
                              key_hints, panel)

APP_NAME = "{slug}"


class Tasks(Scene):
    def __init__(self, store: Store | None = None):
        self.store = store or Store(APP_NAME)
        self.tasks: list[dict] = self.store.load("tasks", default=[])
        self.table = Table([Column("done", "", width=3, fmt=lambda d: "✓" if d else "·"),
                            Column("text", "Task"), Column("added", "Added", width=12)],
                           self.tasks, empty_text="no tasks yet - press a to add one")
        self.table.focused = True
        self.filter = TextInput(placeholder="filter", on_change=self.table.filter)
        self.filtering = False
        self.keymap = Keymap.for_app(APP_NAME, name="Tasks")
        self.keymap.add("Add a task", self.add, "a", group="Tasks")
        self.keymap.add("Done / not done", self.toggle, "space", "enter", group="Tasks")
        self.keymap.add("Delete the task", self.delete, "d", "delete", group="Tasks")
        self.keymap.add("Filter", self.start_filter, "/", group="View")
        self.keymap.add("Quit", lambda: self.app.quit(), "q", group="App")

    def on_enter(self) -> None:
        self.layouts = Layouts.for_app(APP_NAME).attach(self.app)
        self.layouts.remember("tasks table", self.table)

    # ------------------------------------------------------------ actions
    def add(self) -> None:
        ask_text(self.app, "New task", "What needs doing?", on_submit=self._added)

    def _added(self, text: str) -> None:
        if text.strip():
            import datetime
            self.tasks.append({{"done": False, "text": text.strip(), "added": datetime.date.today().isoformat()}})
            self.table.set_rows(self.tasks)
            self.save()

    def toggle(self) -> None:
        task = self.table.current
        if task is not None:
            task["done"] = not task["done"]
            self.save()

    def delete(self) -> None:
        task = self.table.current
        if task is not None:
            self.tasks.remove(task)
            self.table.set_rows(self.tasks)
            self.save()

    def start_filter(self) -> None:
        self.filtering = True
        self.filter.focused = True

    def save(self) -> None:
        self.store.save("tasks", self.tasks)

    # ------------------------------------------------------------ input and drawing
    def handle(self, ev) -> bool:
        if self.filtering:
            if ev in ("enter", "escape"):
                self.filtering = False
                if ev == "escape":
                    self.filter.value = ""
                    self.table.filter("")
                return True
            return self.filter.handle(ev)
        return self.table.handle(ev)

    def draw(self, s) -> None:
        left = sum(1 for t in self.tasks if not t["done"])
        box = panel(s, None, f"{title} · {{left}} to do", focus=True)
        self.table.draw(box.sub(0, 0, box.width, box.height - 1))
        if self.filtering:
            box.text(0, box.height - 1, "/ ")
            self.filter.draw(box.sub(2, box.height - 1, box.width - 2, 1))
        else:
            key_hints(box, box.height - 1, [("a", "add"), ("space", "done"), ("d", "delete"), ("/", "filter"),
                                            ("?", "keys"), ("q", "quit")])


def make_scene() -> Tasks:
    """Used by ``hearthglyph app.py --record demo.gif --headless 90x24 --keys ...``."""
    return Tasks()


def main() -> None:
    app = App(make_scene(), title="{title}")
    app.keymap.standard()                  # ? shows every key (and changes them), ctrl+p runs any command
    app.run()


if __name__ == "__main__":
    main()
'''

_APP_TEST = '''"""Tests for the task list. Run them with: pytest"""
from hearthglyph.term import Store

from app import Tasks


def test_adding_finishing_and_deleting_a_task(pilot):
    p = pilot(Tasks(Store("tasks-test")), size=(70, 16))
    assert "no tasks yet" in p.screen
    p.press("a").type("Buy milk").press("enter")
    assert "Buy milk" in p.screen and "1 to do" in p.screen
    p.press("space")
    assert "✓" in p.screen and "0 to do" in p.screen
    p.press("d")
    assert "Buy milk" not in p.screen


def test_tasks_are_saved():
    store = Store("tasks-test")
    first = Tasks(store)
    first._added("Water the plants")
    assert [t["text"] for t in Tasks(store).tasks] == ["Water the plants"]
'''

_TOOL = '''"""{title}: list the files in a folder, biggest first, in a table you can filter.

    python tool.py ~/Downloads --pattern "*.pdf"
    python tool.py                      # no arguments: a form to fill in

In the table: / filter (like ``size > 1000000 and name ~ report``), i summary, e export, q quit.
"""
import argparse
import datetime
import fnmatch
from pathlib import Path

from hearthglyph.term import App, RecordView, Scene, ask_args


def make_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="{slug}", description="List the files in a folder, biggest first.")
    p.add_argument("folder", help="the folder to look in")
    p.add_argument("--pattern", default="*", help="only names like this (default %(default)s)")
    p.add_argument("--hidden", action="store_true", help="include hidden files")
    p.add_argument("--limit", type=int, default=100_000, help="stop after this many files")
    return p


def scan(folder: Path, pattern: str = "*", hidden: bool = False, limit: int = 100_000) -> list[dict]:
    """Every file under ``folder`` whose name matches ``pattern``: name, folder, size and when it changed."""
    rows = []
    for path in folder.rglob("*"):
        if len(rows) >= limit:
            break
        if not hidden and any(part.startswith(".") for part in path.relative_to(folder).parts):
            continue
        if not fnmatch.fnmatch(path.name, pattern):
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        if path.is_file():
            rows.append({{"name": path.name, "folder": str(path.parent.relative_to(folder)) or ".",
                         "size": st.st_size,
                         "changed": datetime.datetime.fromtimestamp(st.st_mtime).replace(microsecond=0)}})
    rows.sort(key=lambda r: r["size"], reverse=True)
    return rows


class Files(Scene):
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.view: RecordView | None = None

    def on_enter(self) -> None:                 # scan on a worker thread, so the screen stays responsive
        a = self.args
        self.app.run_in_thread(scan, Path(a.folder).expanduser(), a.pattern, a.hidden, a.limit,
                               on_done=self.show, on_error=lambda e: self.app.toast(str(e), "bad"))

    def show(self, rows: list[dict]) -> None:
        self.view = RecordView(["name", "folder", "size", "changed"], rows, app=self.app, title=self.args.folder)
        self.view.focused = True

    def handle(self, ev) -> bool:
        if self.view is not None and self.view.handle(ev):
            return True
        if ev in ("q", "escape"):
            self.app.quit()
            return True
        return False

    def draw(self, s) -> None:
        if self.view is None:
            s.text(1, 1, f"looking in {{self.args.folder}}…")
        else:
            self.view.draw(s)


def main() -> None:
    args = ask_args(make_parser())
    if args is None:
        return                                   # the form was cancelled
    app = App(Files(args), title="{title}")
    app.keymap.standard()
    app.run()


if __name__ == "__main__":
    main()
'''

_TOOL_TEST = '''"""Tests for the tool. Run them with: pytest"""
from hearthglyph.term import form_for

from tool import Files, make_parser, scan


def test_scan_finds_files_biggest_first(tmp_path):
    (tmp_path / "small.txt").write_text("hi", "utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "big.txt").write_text("x" * 1000, "utf-8")
    (tmp_path / ".hidden").write_text("secret", "utf-8")
    rows = scan(tmp_path)
    assert [r["name"] for r in rows] == ["big.txt", "small.txt"]
    assert rows[0]["folder"] == "sub" and rows[0]["size"] == 1000
    assert [r["name"] for r in scan(tmp_path, "*.txt", hidden=True)] == ["big.txt", "small.txt"]
    assert len(scan(tmp_path, hidden=True)) == 3


def test_the_form_asks_for_the_folder():
    form = form_for(make_parser())
    assert not form.submit()                    # the folder is needed
    form["folder"].widget.value = "."
    assert form.submit() and form.namespace.pattern == "*"


def test_the_table_shows_the_files(pilot, tmp_path):
    (tmp_path / "notes.txt").write_text("hello", "utf-8")
    p = pilot(Files(make_parser().parse_args([str(tmp_path)])), size=(90, 12))
    p.wait_for("notes.txt")                     # the scan runs on another thread
'''

_CONFTEST = '''"""Every test gets its own data folder, so tests never touch your real saves or settings."""
import pytest

pytest_plugins = ["hearthglyph.testing"]      # the pilot and snapshot fixtures


@pytest.fixture(autouse=True)
def _private_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
'''

_README = '''# {title}

A {kind} made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python {main}{example}
pytest                                   # the tests
```

Record a GIF of it (needs Pillow: `pip install "hearthglyph[gif]"`):

```sh
hearthglyph {main} --record demo.gif --headless 90x24 --keys "{keys}"
```

While it runs, `?` lists every key (and lets you change them) and `ctrl+p` runs any command by
name.
'''


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "my-app"


def new_project(where: "str | Path", template: str = "app") -> list[Path]:
    """Write a starter project into the folder ``where`` (made if needed). Returns the files.

    :raises HearthValueError: for an unknown template
    :raises StorageError: if the folder already has files in it, or can't be written
    """
    if template not in TEMPLATES:
        raise HearthValueError(f"there's no {template!r} template", hint=f"choose from: {', '.join(TEMPLATES)}")
    folder = Path(where).expanduser()
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise StorageError(f"{folder} already exists and isn't empty", hint="pick a new name, or an empty folder")
    title = folder.name.replace("-", " ").replace("_", " ").strip() or "My app"
    title = title[:1].upper() + title[1:]
    slug = _slug(folder.name)
    from . import __version__
    if template == "adventure":
        from .realm.adventure import write_sample
        written = write_sample(folder, title)
        try:
            (folder / "README.md").write_text(_ADVENTURE_README.format(title=title), "utf-8")
        except OSError as e:
            raise StorageError(f"couldn't write the adventure in {folder}", cause=e, hint=str(e)) from e
        return written + [folder / "README.md"]
    if template in FOLDER_TEMPLATES:
        return _copy_template(template, folder, {"__TITLE__": title, "__SLUG__": slug, "__VERSION__": __version__})
    if template == "app":
        files = {"app.py": _APP, "test_app.py": _APP_TEST}
        main, example, kind = "app.py", "", "small app"
        keys = "wait:1 a type:'Buy milk' enter wait:1 space wait:1 ? wait:2 escape"
    else:
        files = {"tool.py": _TOOL, "test_tool.py": _TOOL_TEST}
        main, example, kind = "tool.py", " ~/Downloads --pattern '*.pdf'", "command-line tool"
        keys = "wait:2 / type:'size > 1000' enter wait:2"
    files["conftest.py"] = _CONFTEST
    files["README.md"] = _README
    files["requirements.txt"] = f"hearthglyph>={__version__}\n"
    files["pyproject.toml"] = '[tool.pytest.ini_options]\npythonpath = ["."]\n'
    values = {"title": title, "slug": slug, "main": main, "example": example, "kind": kind, "keys": keys}
    written = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            body = text.format(**values) if name.endswith((".py", ".md")) and name != "conftest.py" else text
            path = folder / name
            path.write_text(body, "utf-8")
            written.append(path)
    except OSError as e:
        raise StorageError(f"couldn't write the project in {folder}", cause=e, hint=str(e)) from e
    return written


def _copy_template(template: str, folder: Path, values: dict[str, str]) -> list[Path]:
    """Copy a folder template, filling in ``__TITLE__``, ``__SLUG__`` and ``__VERSION__``."""
    source = Path(__file__).resolve().parent / "templates" / template
    written = []
    try:
        for src in sorted(source.rglob("*"), key=lambda p: p.relative_to(source).as_posix()):  # the same everywhere
            rel = src.relative_to(source)
            if src.is_dir() or "__pycache__" in rel.parts or src.suffix in (".pyc", ".pyo"):
                continue
            dest = folder / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if src.suffix in _FILLED:
                text = src.read_text("utf-8")
                for key, value in values.items():
                    text = text.replace(key, value)
                dest.write_text(text, "utf-8")
            else:
                dest.write_bytes(src.read_bytes())
            written.append(dest)
    except OSError as e:
        raise StorageError(f"couldn't write the project in {folder}", cause=e, hint=str(e)) from e
    return written
