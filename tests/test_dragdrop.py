"""UI 2.0 step 6: drag and drop (hearthglyph.term.dragdrop), SortableList, text drags, dropped files."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, DragData, DragDrop, SortableList, TextArea, TextInput, dropped_paths
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Key, Mouse


def lists(*contents, group="g", width=20, height=6):
    """Lists side by side on one screen, drawn once so they know where they are."""
    buf = Buffer(width * len(contents), height)
    out = [SortableList(c, group=group) for c in contents]
    for i, lst in enumerate(out):
        lst.draw(Surface(buf).sub(i * width, 0, width, height))
    return out


def drag(dnd, path, end=True):
    """Press at the first point, drag through the rest, let go at the last."""
    (x, y), *rest = path
    dnd.handle(Mouse(x, y, "left", "press"))
    for x, y in rest:
        dnd.handle(Mouse(x, y, "left", "drag"))
    if end:
        return dnd.handle(Mouse(x, y, "left", "release"))


def test_drag_data_and_options():
    d = DragData("text", "a long line of text that keeps going and going")
    assert d.label.endswith("…") and len(d.label) == 24 and d.effect == "move"
    with pytest.raises(HearthValueError):
        DragData("text", "x", effect="teleport")
    with pytest.raises(HearthValueError):
        DragDrop(threshold=0)


def test_reordering_and_moving_between_lists():
    a, b = lists(["one", "two", "three"], ["four"])
    seen = []
    dnd = DragDrop([a, b], on_drop=lambda data, target: seen.append((data.value, target)))
    drag(dnd, [(3, 0), (3, 2), (3, 3)])                   # "one" to after "three"
    assert a.items == ["two", "three", "one"] and a.index == 2
    drag(dnd, [(3, 1), (25, 0)])                          # "three" into the other list, at the top
    assert a.items == ["two", "one"] and b.items == ["three", "four"]
    assert seen[-1] == ("three", b) and b.index == 0
    drag(dnd, [(25, 1), (5, 5)])                          # past the end of a list: last
    assert a.items == ["two", "one", "four"] and b.items == ["three"]


def test_a_click_is_not_a_drag_and_escape_cancels():
    a, b = lists(["one", "two"], [])
    dnd = DragDrop([a, b])
    assert drag(dnd, [(3, 0), (4, 0)]) is False           # under the threshold: just a click
    assert not dnd.dragging and a.items == ["one", "two"]
    drag(dnd, [(3, 0), (25, 1)], end=False)
    assert dnd.dragging and dnd.over is b and b.drop_hover is not None
    assert dnd.handle(Key.parse("escape")) is True
    assert not dnd.dragging and b.drop_hover is None and b.items == []


def test_groups_keep_lists_apart():
    a, = lists(["one"], group="tools")
    b, = lists(["two"], group="food")
    b.draw(Surface(Buffer(40, 6)).sub(20, 0, 20, 6))
    dnd = DragDrop([a, b])
    drag(dnd, [(3, 0), (25, 0)], end=False)
    assert dnd.over is None                               # a list of food won't take tools
    dnd.handle(Mouse(25, 0, "left", "release"))
    assert a.items == ["one"] and b.items == ["two"]


def test_sortable_list_keys():
    lst = SortableList(["a", "b", "c"])
    lst.focused = True
    for k in ("down", "shift+down"):
        lst.handle(Key.parse(k))
    assert lst.items == ["a", "c", "b"] and lst.current == "b"
    lst.handle(Key.parse("["))
    lst.handle(Key.parse("["))
    assert lst.items == ["b", "a", "c"] and lst.index == 0
    assert lst.remove(0) == "b" and lst.items == ["a", "c"]
    picked = []
    lst.on_pick = picked.append
    lst.handle(Key.parse("enter"))
    assert picked == ["a"]


def test_dragging_text_within_and_between_editors():
    buf = Buffer(60, 4)
    one, two = TextArea("lamp oil wick"), TextArea("glass")
    one.draw(Surface(buf).sub(0, 0, 30, 3))
    two.draw(Surface(buf).sub(30, 0, 30, 4))
    one.select((0, 0), (0, 4))                             # "lamp"
    dnd = DragDrop([one, two])
    drag(dnd, [(1, 0), (9, 0)])                            # moves it, within the same editor
    assert one.text == " oil lampwick" and one.selected_text == "lamp"
    one.focused = True
    one.handle(Key.parse("ctrl+z"))
    assert one.text == "lamp oil wick"                     # one undo step
    one.select((0, 5), (0, 8))                             # "oil"
    drag(dnd, [(6, 0), (33, 0)])                           # another editor: copied
    assert two.text == "glaoilss" and one.text == "lamp oil wick"
    lst = SortableList(["wick"])
    lst.draw(Surface(buf).sub(30, 0, 30, 3))
    dnd.widgets = [one, lst]
    drag(dnd, [(31, 0), (2, 1)])                           # an item dropped in text: copied, kept
    assert "wick" in one.text and lst.items == ["wick"]
    t = TextInput("lit")
    t.draw(Surface(buf).sub(0, 3, 20, 1))
    dnd.widgets = [one, t]
    one.select((0, 9), (0, 13))
    drag(dnd, [(10, 0), (3, 3)])
    assert t.value == "litwick"


def test_a_click_inside_a_selection_lands_there():
    a = TextArea("lamp oil wick")
    a.focused = True
    a._clock = iter(range(0, 100, 10)).__next__           # clicks far apart: no double-clicks
    a.draw(Surface(Buffer(30, 3)))
    a.select((0, 0), (0, 8))
    a.handle(Mouse(2, 0, "left", "press"))
    a.handle(Mouse(2, 0, "left", "release"))
    assert a.selection is None and a.col == 2
    a.select((0, 0), (0, 8))                               # with no DragDrop, a drag selects anew
    a.handle(Mouse(2, 0, "left", "press"))
    a.handle(Mouse(6, 0, "left", "drag"))
    a.handle(Mouse(6, 0, "left", "release"))
    assert a.selection == ((0, 2), (0, 6))


def test_dropped_paths(tmp_path):
    import os
    from pathlib import Path
    # how Apple Terminal and iTerm2 give them (escaped, with a space after), quoted, and as URLs
    assert dropped_paths("/Users/me/My\\ Notes.txt ", windows=False, must_exist=False) == [Path("/Users/me/My Notes.txt")]
    assert dropped_paths("'/tmp/a b.txt' /tmp/b.txt", windows=False, must_exist=False) == [
        Path("/tmp/a b.txt"), Path("/tmp/b.txt")]
    assert dropped_paths("file:///tmp/a%20b.txt", windows=False, must_exist=False) == [Path("/tmp/a b.txt")]
    assert dropped_paths("hello there", windows=False) is None
    assert dropped_paths("notes.txt", windows=False, must_exist=False) is None                  # not absolute
    assert dropped_paths('"C:\\My Files\\a.txt" D:\\b.txt', windows=True, must_exist=False) == [
        Path("C:\\My Files\\a.txt"), Path("D:\\b.txt")]
    assert dropped_paths("file:///C:/a%20b.txt", windows=True, must_exist=False) == [Path("C:/a b.txt")]
    assert dropped_paths("", windows=False) is None and dropped_paths("'unclosed", windows=False) is None
    # real files, the way this system's terminals give them
    f = tmp_path / "My Notes.txt"
    f.write_text("x", encoding="utf-8")
    shown = f'"{f}"' if os.name == "nt" else str(f).replace(" ", "\\ ")
    assert dropped_paths(shown + " ") == [f]
    missing = tmp_path / "missing.txt"
    assert dropped_paths(f'"{missing}"' if os.name == "nt" else str(missing)) is None


def test_the_notepad_board_and_notes():
    from hearthglyph.bench.ui_ui import NotepadScene
    sc = NotepadScene()
    app = App(sc, headless=(100, 30))
    app.step(dt=0)
    sc.open_board()
    app.step(dt=0)
    todo, doing, done = sc.desk.focused.content.lists
    first = todo.items[0]
    r, d = todo._rows, done._rows
    app.feed(Mouse(r.x + 2, r.y, "left", "press"), Mouse(r.x + 2, r.y + 2, "left", "drag"),
             Mouse(d.x + 2, d.y + 5, "left", "drag"), Mouse(d.x + 2, d.y + 5, "left", "release"))
    app.step(dt=0)
    assert done.items[-1] == first and first not in todo.items
    assert sc.status == f"dropped “{first}”" and sc.desk._grab is None
    assert sc.desk.focused.content.group.current is done
    sc.keymap.trigger("window.board")                      # one board is enough
    assert sum(1 for w in sc.desk.windows if w.data.get("board")) == 1


def test_the_notepad_opens_dropped_files(tmp_path):
    from hearthglyph.bench.ui_ui import NotepadScene
    from hearthglyph.term.keys import Paste
    f = tmp_path / "lamps.txt"
    f.write_text("north\nsouth\n", encoding="utf-8")
    (tmp_path / "blob.bin").write_bytes(b"ab\x00cd")
    sc = NotepadScene()
    app = App(sc, headless=(100, 30))
    app.step(dt=0)
    app.feed(Paste(str(f) + " "))
    app.step(dt=0)
    win = sc.desk.focused
    assert win.data["name"] == "lamps.txt" and sc.area.text == "north\nsouth" and sc.status == "opened lamps.txt"
    sc.area.goto(1, 5)
    app.feed("!", "ctrl+s")
    app.step(dt=0)
    assert f.read_text(encoding="utf-8") == "north\nsouth!\n"       # saved back, ending kept
    n = len(sc.desk.windows)
    sc.open_file(f)
    assert len(sc.desk.windows) == n                                 # already open: brought forward
    assert sc.open_file(tmp_path / "blob.bin") is None and len(sc.desk.windows) == n
    app.feed(Paste("just some words"))
    app.step(dt=0)
    assert len(sc.desk.windows) == n and "just some words" in sc.area.text   # an ordinary paste
