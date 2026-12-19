"""Command palette, file picker, Markdown, code view, date picker and fuzzy matching."""
import datetime as dt
import os

import pytest

from hearthglyph import errors as E
from hearthglyph.term import (App, Command, CodeView, DatePicker, Markdown, Scene, Surface, fuzzy_filter, fuzzy_match,
                              highlight, open_palette, pick_file)
from hearthglyph.term.keys import Mouse, Paste
from hearthglyph.term.widgets.reader import inline, language_for, slug, tokens, wrap_spans
from hearthglyph.term.color import Style


class Blank(Scene):
    def draw(self, s):
        s.fill(".")


def app_with(size=(90, 30)):
    app = App(Blank(), headless=size)
    app.step()
    return app


# ------------------------------------------------------------------- fuzzy
def test_fuzzy_match_and_ranking():
    assert fuzzy_match("sg", "Save game")[1] == [0, 5]
    assert fuzzy_match("xyz", "Save game") is None
    assert fuzzy_match("", "anything") == (0.0, [])
    assert fuzzy_match("SG", "save game") is not None                 # case-insensitive
    names = [r[0] for r in fuzzy_filter("anim", ["games/chase_animation.py", "term/anim.py", "an_im.py"])]
    assert names[0] == "term/anim.py"
    assert [r[0] for r in fuzzy_filter("", ["b", "a"])] == ["b", "a"]
    assert fuzzy_filter("q", ["a", "b"]) == []
    assert len(fuzzy_filter("a", ["a"] * 50, limit=5)) == 5


# ----------------------------------------------------------------- palette
def test_palette_filters_runs_and_remembers():
    app = app_with()
    ran = []
    cmds = [Command("Save game", lambda: ran.append("save"), key="ctrl+s", group="File"),
            Command("Load game", lambda: ran.append("load"), group="File"),
            Command("Theme: frost", lambda: ran.append("frost"), group="View"),
            Command("Disabled thing", lambda: ran.append("no"), enabled=False)]
    open_palette(app, cmds)
    screen = app.step()
    assert "Save game" in screen and "[ctrl+s]" in screen and "4 of 4" in screen
    app.feed(*"frost")
    assert "1 of 4" in app.step()
    app.feed("enter")
    app.step()
    assert ran == ["frost"] and app.scene.__class__ is Blank
    p = open_palette(app, lambda: cmds)                     # a function works too
    app.step()
    assert p.results[0][0].label == "Theme: frost"          # most recent first
    app.feed(*"zzzz")
    assert "No matching" in app.step()
    for _ in range(4):
        app.feed("backspace")
    app.feed(*"disabled", "enter")
    app.step()
    assert ran == ["frost"]                                 # disabled commands don't run
    app.feed("escape")
    app.step()
    assert app.scene.__class__ is Blank


def test_palette_mouse_and_bad_input():
    app = app_with()
    ran = []
    open_palette(app, [Command(f"Item {i}", lambda i=i: ran.append(i)) for i in range(30)])
    app.step()
    p = app.scene
    lst = p._list_surface
    app.feed(Mouse(lst.rect.x + 2, lst.rect.y + 2, "left", "press"))
    app.step()
    assert ran == [2]
    with pytest.raises(E.HearthTypeError):
        open_palette(app, ["not a command"])
    with pytest.raises(E.SceneError):                     # a function is checked when it opens
        open_palette(app, lambda: ["still not"])


# ------------------------------------------------------------- file picker
@pytest.fixture
def tree(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# hi", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("x" * 3000, encoding="utf-8")
    (tmp_path / ".secret").write_text("s", encoding="utf-8")
    return tmp_path


def test_file_picker_open(tree):
    app = app_with()
    picked = []
    pick_file(app, tree, on_pick=picked.append)
    screen = app.step()
    assert "docs/" in screen and "notes.txt" in screen and ".secret" not in screen and "2.9K" in screen
    app.feed("ctrl+h")
    assert ".secret" in app.step()
    app.feed(*"guid")                                        # filtering doesn't find files in subfolders
    assert "No matches" in app.step()
    for _ in range(4):
        app.feed("backspace")
    app.feed(*"docs", "enter")                               # into docs/
    screen = app.step()
    assert "guide.md" in screen and "docs" in screen
    app.feed("down", "enter")                                # .. is first; guide.md second
    app.step()
    assert picked == [tree / "docs" / "guide.md"]


def test_file_picker_patterns_up_and_cancel(tree):
    app = app_with()
    cancelled = []
    pick_file(app, tree / "src", patterns=["*.md"], on_cancel=lambda: cancelled.append(1))
    screen = app.step()
    assert "main.py" not in screen and "*.md" in screen
    app.feed("backspace")                                    # empty filter: up a level, src highlighted
    app.step()
    fp = app.scene
    assert fp.cwd == tree.resolve() and fp.view[fp.index][0].name == "src"
    app.feed("escape")
    app.step()
    assert cancelled == [1] and app.scene.__class__ is Blank


def test_file_picker_save_and_overwrite(tree):
    app = app_with()
    picked = []
    pick_file(app, tree, mode="save", name="new.txt", on_pick=picked.append)
    app.step()
    app.feed("tab", "enter")
    app.step()
    assert picked == [tree.resolve() / "new.txt"]
    pick_file(app, tree, mode="save", on_pick=picked.append)
    app.step()
    app.feed(*"notes", "enter")                              # picking a file fills the name box
    app.step()
    assert app.scene.name.value == "notes.txt" and app.scene.focus == "name"
    app.feed("enter")
    assert "already exists" in app.step()
    app.feed("enter")
    app.step()
    assert picked[-1] == tree.resolve() / "notes.txt"
    pick_file(app, tree, mode="save", on_pick=picked.append)
    app.step()
    app.feed("tab", *"a/b", "enter")
    assert "no slashes" in app.step()


def test_short_path_keeps_the_end():
    from pathlib import Path
    from hearthglyph.term.dialogs import short_path
    deep = Path("/private/var/folders/2w/0jm18zz50j96vh0g72jsw0bm0000gn/T/pytest-of-someone/pytest-11/case0/docs")
    shown = short_path(deep, 30)
    assert shown.startswith("…") and shown.endswith(os.sep + "case0" + os.sep + "docs") and len(shown) <= 30
    assert short_path(Path.home() / "notes", 80) == "~" + os.sep + "notes"
    assert short_path(deep, 1) == "…" and short_path(deep, 0) == ""


def test_file_picker_with_a_very_long_path(tmp_path):
    deep = tmp_path.joinpath(*["a-rather-long-folder-name"] * 6, "target")
    deep.mkdir(parents=True)
    (deep / "found.md").write_text("x", encoding="utf-8")
    (deep / "other.py").write_text("x", encoding="utf-8")
    app = app_with((80, 24))
    pick_file(app, deep, patterns=["*.md"])
    screen = app.step()
    assert os.sep + "target" in screen and "*.md" in screen and "found.md" in screen and "other.py" not in screen


def test_file_picker_folder_mode_and_errors(tree, monkeypatch):
    app = app_with()
    picked = []
    pick_file(app, tree, mode="folder", on_pick=picked.append)
    screen = app.step()
    assert "choose this folder" in screen and "notes.txt" not in screen
    app.feed("down", "down", "enter")                        # into docs/
    app.step()
    app.feed("enter")                                        # choose this folder
    app.step()
    assert picked == [tree.resolve() / "docs"]
    fp = pick_file(app, tree)
    app.step()
    real = os.scandir

    def denied(path):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(os, "scandir", denied)
    fp.go(tree / "src")
    monkeypatch.setattr(os, "scandir", real)
    app.dirty = True
    assert "Permission denied" in app.step() and fp.cwd == tree.resolve()
    app.feed(Paste(str(tree / "docs")))
    app.step()
    assert fp.cwd == (tree / "docs").resolve()
    with pytest.raises(E.HearthValueError):
        pick_file(app, tree, mode="delete")


# ---------------------------------------------------------------- Markdown
DOC = """# Title

Some **bold**, *italic*, `code` and a [link](https://example.com). A long sentence that keeps going so it has to wrap.

## Lists

- one
- two with **bold**
  continued
1. first
2. second

> quoted words

---

| Name | Value |
|------|------:|
| a    | 1     |

```python
def f(x):
    return x + 1  # add
```

![diagram](d.png)
"""


def test_markdown_renders_blocks():
    app = App(Blank(), headless=(50, 40))
    m = Markdown(DOC)
    app.step()
    s = Surface(app.screen.back)
    s.fill(" ")
    m.draw(s.sub(0, 0, 50, 40))
    text = app.screen.back.text()
    for want in ("Title", "━━", "bold", "• one", "• two with bold continued", "1. first", "▌ quoted words",
                 "Name │ Value", "def f(x):", "# add", "[image: diagram]"):
        assert want in text, want
    assert "**" not in text and "`" not in text
    assert [h[1] for h in m.headings] == ["Title", "Lists"]
    assert m.scroll_to("#lists") and not m.scroll_to("nope")


def test_markdown_links_scroll_and_wrap():
    clicked = []
    m = Markdown(DOC + "\n" * 3 + "\n".join(f"line {i}" for i in range(80)), on_link=clicked.append)
    app = App(Blank(), headless=(40, 10))
    app.step()
    s = Surface(app.screen.back)
    m.draw(s)
    row = next(y for y in range(10) if "link" in app.screen.back.text().splitlines()[y])
    col = app.screen.back.text().splitlines()[row].index("link")
    assert m.handle(Mouse(col, row, "left", "press")) and clicked == ["https://example.com"]
    from hearthglyph.term.keys import Key
    m.focused = True
    m.handle(Key("end"))
    m.draw(s)
    assert m.offset > 0
    m.handle(Key("home"))
    m.handle(Key("]"))
    m.draw(s)
    assert m.offset == m.headings[1][2]


def test_inline_and_wrap_helpers():
    assert [t for t, _ in inline(r"a \*b* *c*", Style())] == ["a ", "*", "b* ", "c"]
    lines = wrap_spans([("aaaa bbbb cccc", Style())], 9)
    assert ["".join(t for t, _ in ln) for ln in lines] == ["aaaa bbbb", "cccc"]
    lines = wrap_spans([("x" * 25, Style())], 10)
    assert [len("".join(t for t, _ in ln)) for ln in lines] == [10, 10, 5]
    assert slug("Saving data!") == "saving-data"


# ---------------------------------------------------------------- CodeView
def test_highlight_kinds():
    kinds = {t: k for t, k in tokens('@dec\ndef go(x=1):\n    return "s"  # c\nclass A: pass', "python")}
    assert kinds["@dec"] == "decorator" and kinds["go"] == "function" and kinds["return"] == "keyword"
    assert kinds['"s"'] == "string" and kinds["# c"] == "comment" and kinds["A"] == "class" and kinds["1"] == "number"
    j = dict(tokens('{"a": [1, true, "x"]}', "json"))
    assert j['"a"'] == "key" and j['"x"'] == "string" and j["true"] == "keyword"
    t = dict(tokens('[tool]\nname = "x" # c', "toml"))
    assert t["[tool]"] == "heading" and t["name"] == "key"
    assert len(highlight('s = """a\nb"""\n', "python")) == 3          # multi-line strings span lines
    assert highlight("plain", "klingon") == highlight("plain", None)
    assert language_for("x.PY") == "python" and language_for("x.unknown") is None


def test_code_view_navigation():
    code = "\n".join(f"x{i} = {i}" for i in range(100))
    seen = []
    cv = CodeView(code, path="a.py", on_line=seen.append)
    app = App(Blank(), headless=(40, 10))
    app.step()
    s = Surface(app.screen.back)
    cv.focused = True
    cv.draw(s)
    assert " 1 x0 = 0" in app.screen.back.text()
    from hearthglyph.term.keys import Key
    for k in ("down", "down", "pagedown", "end"):
        cv.handle(Key(k))
    cv.draw(s)
    assert cv.line == 99 and "100 x99" in app.screen.back.text() and seen[-1] == 99
    cv.handle(Key("right"))
    cv.draw(s)
    assert cv.xoffset == 4
    cv.goto(-5)
    assert cv.line == 0
    cv.set_text("", "json")
    cv.draw(s)


# -------------------------------------------------------------- DatePicker
def test_date_picker_moves_and_picks():
    picked = []
    d = DatePicker(dt.date(2026, 1, 31), on_select=picked.append, marked=[dt.date(2026, 2, 14)])
    from hearthglyph.term.keys import Key
    d.focused = True
    d.handle(Key("pagedown"))
    assert d.value == dt.date(2026, 2, 28)                     # day clamped to February
    d.handle(Key("right"))
    assert d.value == dt.date(2026, 3, 1)
    d.handle(Key("up"))
    assert d.value == dt.date(2026, 2, 22)
    d.handle(Key("home"))
    d.handle(Key("enter"))
    assert picked == [dt.date(2026, 2, 1)]
    app = App(Blank(), headless=(30, 10))
    app.step()
    s = Surface(app.screen.back)
    d.draw(s)
    text = app.screen.back.text()
    assert "February 2026" in text and "Mo Tu We" in text
    x, y = next((cx * 3 + 1, cy) for (cx, cy), day in d._cells.items() if day == dt.date(2026, 2, 14))
    d.handle(Mouse(x, y, "left", "press"))
    assert picked[-1] == dt.date(2026, 2, 14)


def test_date_picker_limits_and_validation():
    lo, hi = dt.date(2026, 5, 10), dt.date(2026, 5, 20)
    d = DatePicker(dt.date(2026, 1, 1), min_date=lo, max_date=hi, first_weekday=6)
    assert d.value == lo
    from hearthglyph.term.keys import Key
    d.handle(Key("pageup"))
    assert d.value == lo
    d.handle(Key("end"))
    assert d.value == hi
    d.pick(dt.date(2026, 6, 1))
    assert d.selected is None
    for bad in (dict(value="2026-01-01"), dict(min_date=hi, max_date=lo), dict(first_weekday=7)):
        with pytest.raises((E.HearthTypeError, E.HearthValueError)):
            DatePicker(**bad)
    far = DatePicker(dt.date(9999, 12, 31))
    far.handle(Key("pagedown"))                                # past the last date: stays put
    assert far.value == dt.date(9999, 12, 31)


def test_showcase_palette_reader_and_calendar():
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.term.dialogs import FilePicker
    app = App(ShowcaseScene(), headless=(120, 34))
    app.step()
    app.feed("ctrl+p", *"reader", "enter")
    assert "The Reader tab" in app.step() and "anim.py" in app.snapshot()
    app.feed("ctrl+p", *"open a file", "enter")
    app.step()
    fp = app.scene
    assert isinstance(fp, FilePicker)
    app.feed(*"games", "enter", *"chase.py")
    app.step()
    app.feed("enter")
    app.step()
    sc = app.scene
    assert isinstance(sc, ShowcaseScene) and sc.code_name.endswith("chase.py") and "class ChaseScene" in sc.code.text
    app.feed("alt+3")
    app.step()
    sc.layout_focus.focus(sc.calendar)
    app.feed("pagedown", "enter")
    assert "picked" in app.step()


def test_file_picker_rejects_impossible_names(tmp_path):
    app = app_with()
    picked = []
    pick_file(app, tmp_path, mode="save", on_pick=picked.append)
    app.step()
    app.feed("tab", *("x" * 300), "enter")
    assert "too long" in app.step()
    fp = app.scene
    fp.name.value = "two\nlines"
    app.feed("enter")
    assert "line breaks" in app.step() and picked == []


def test_the_showcase_layout_dividers_drag():
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.term.keys import Mouse
    sc = ShowcaseScene()
    app = App(sc, headless=(100, 30))
    app.step()
    app.feed("alt+3")
    app.step()
    d = sc.outer._divider
    for ev in (Mouse(d.x, d.y + 5, "left", "press"), Mouse(d.x + 10, d.y + 5, "left", "drag"),
               Mouse(d.x + 10, d.y + 5, "left", "release")):
        app.feed(ev)
        app.step()
    assert abs(sc.outer.ratio - 0.4) < 1e-9
    d = sc.inner._divider
    for ev in (Mouse(d.x + 5, d.y, "left", "press"), Mouse(d.x + 5, d.y + 4, "left", "drag"),
               Mouse(d.x + 5, d.y + 4, "left", "release")):
        app.feed(ev)
        app.step()
    assert sc.inner.ratio > 0.55


def test_the_showcase_ui_tab():
    from hearthglyph.games.showcase import ShowcaseScene
    from hearthglyph.term.menubar import MenuScene
    sc = ShowcaseScene()
    app = App(sc, headless=(100, 30))
    app.step(dt=0)
    app.feed("alt+9")
    app.step(dt=0)
    assert sc.tabs.index == 8 and "UI 2.0" in app.snapshot()
    ui = sc.ui
    todo, done = ui.board.todo._rows, ui.board.done._rows
    app.feed(Mouse(todo.x + 2, todo.y, "left", "press"), Mouse(todo.x + 2, todo.y + 2, "left", "drag"),
             Mouse(done.x + 2, done.y, "left", "drag"), Mouse(done.x + 2, done.y, "left", "release"))
    app.step(dt=0)
    assert ui.board.done.items == ["trim the wicks"] and app.scene is sc
    ui.note.select_word(0, 0)
    app.feed("escape")                                      # drops the selection, not the showcase
    app.step(dt=0)
    assert app.scene is sc and ui.note.selection is None
    app.feed("f10")
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
