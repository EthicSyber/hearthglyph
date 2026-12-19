"""UI 2.0 step 4: windows inside an app (hearthglyph.term.windows) and the notepad's."""
import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Key, Mouse
from hearthglyph.term.windows import Desktop, Window


class Box:
    """A stand-in for a widget: remembers the keys and clicks it gets."""

    def __init__(self, name):
        self.name, self.got, self.focused = name, [], False

    def handle(self, ev):
        self.got.append(ev)
        return True

    def draw(self, s):
        s.text(0, 0, self.name)


def desk_of(*specs, size=(60, 20)):
    d = Desktop()
    wins = [d.add(Window(n, Box(n), x, y, w, h)) for n, x, y, w, h in specs]
    d.draw(Surface(Buffer(*size)))
    return d, wins


def test_stacking_and_focus():
    d, (a, b) = desk_of(("A", 0, 0, 20, 8), ("B", 10, 4, 20, 8))
    assert d.focused is b and b.content.focused and not a.content.focused
    d.handle(Key.parse("x"))
    assert b.content.got and not a.content.got                      # keys go to the window on top
    assert d.window_at(12, 5) is b and d.window_at(2, 2) is a and d.window_at(50, 18) is None
    d.focus(a)
    assert d.focused is a and d.windows[-1] is a and a.content.focused
    assert d.next() is b and d.next(back=True) is a
    with pytest.raises(HearthValueError):
        d.add(a)
    with pytest.raises(HearthValueError):
        d.focus(Window("stray"))
    small = d.add(Window("S", None, 0, 0, 2, 1, min_w=10, min_h=4))
    assert (small.w, small.h) == (10, 4)


def test_closing_minimising_maximising():
    kept = []
    d, (a, b) = desk_of(("A", 0, 0, 20, 8), ("B", 10, 4, 20, 8))

    def ask(w):                                                      # no the first time, yes after
        kept.append(w)
        return len(kept) > 1
    b.on_close = ask
    assert not d.close() and b in d.windows                        # said no the first time
    assert d.close() and b not in d.windows and d.focused is a
    d.minimise()
    assert a.minimised and d.focused is None and d.handle(Key.parse("x")) is False
    buf = Buffer(60, 20)
    d.draw(Surface(buf))
    assert "A" in "".join(buf.chars[19 * 60:])                       # on the taskbar
    chip = d._chips[0]
    d.handle(Mouse(chip[0] + 1, 19, "left", "press"))
    assert not a.minimised and d.focused is a
    d.maximise()
    assert a.maximised and (a.x, a.y, a.w, a.h) == (0, 0, 60, 20)
    d.maximise()
    assert not a.maximised and (a.x, a.y, a.w, a.h) == (0, 0, 20, 8)
    fixed = d.add(Window("F", None, 1, 1, 20, 6, resizable=False, closable=False))
    d.maximise(fixed)
    assert not fixed.maximised and not d.close(fixed)


def test_tile_cascade_and_staying_on_screen():
    d, wins = desk_of(*[(n, 0, 0, 20, 6) for n in "ABCD"])
    d.tile()
    rects = [(w.x, w.y, w.w, w.h) for w in wins]
    assert rects == [(0, 0, 30, 10), (30, 0, 30, 10), (0, 10, 30, 10), (30, 10, 30, 10)]
    d.cascade()
    assert [(w.x, w.y) for w in wins] == [(0, 0), (3, 2), (6, 4), (9, 6)]
    far = d.add(Window("far", None, 500, 500, 30, 10))
    d.draw(Surface(Buffer(60, 20)))
    assert far.x + far.w <= 60 and far.y + far.h <= 20                # pulled back onto the desktop


def test_the_mouse_moves_resizes_and_presses():
    d, (a, b) = desk_of(("A", 0, 0, 20, 8), ("B", 10, 4, 20, 8))
    d.handle(Mouse(2, 2, "left", "press"))                           # inside A: up it comes, and it hears
    assert d.focused is a and a.content.got
    d.handle(Mouse(5, 0, "left", "press"))                           # A's title: drag it
    d.handle(Mouse(9, 3, "left", "drag"))
    d.handle(Mouse(9, 3, "left", "release"))
    assert (a.x, a.y) == (4, 3)
    d.handle(Mouse(a.x + a.w - 1, a.y + a.h - 1, "left", "press"))   # the corner grip: resize
    d.handle(Mouse(a.x + a.w - 10, a.y + a.h + 3, "left", "drag"))
    d.handle(Mouse(0, 0, "left", "release"))
    assert (a.w, a.h) == (16, 12)                                    # 9 narrower (but no less than 16), 4 taller
    d.handle(Mouse(a.x + 1, a.y + a.h - 1, "left", "press"))         # can't get smaller than its least
    d.handle(Mouse(0, 0, "left", "release"))
    assert a.w >= a.min_w
    close_x = a.x + a.w - 3
    d.handle(Mouse(close_x, a.y, "left", "press"))
    assert a not in d.windows
    mx = b.x + b.w - 9
    d.handle(Mouse(mx, b.y, "left", "press"))
    assert b.minimised
    assert not d.handle(Mouse(55, 5, "left", "press"))                # nothing there


def test_keys_move_and_resize():
    d, (a,) = desk_of(("A", 10, 5, 20, 8))
    d.move_mode()
    for k in ("right", "down", "shift+right", "shift+down", "x"):
        d.handle(Key.parse(k))
    assert (a.x, a.y, a.w, a.h) == (12, 6, 22, 9) and not a.content.got   # keys wait till it's done
    d.handle(Key.parse("enter"))
    assert d.moving is None
    d.handle(Key.parse("x"))
    assert a.content.got


def test_the_notepads_windows():
    from hearthglyph.bench.ui_ui import NotepadScene
    sc = NotepadScene()
    app = App(sc, headless=(90, 26))
    app.step(dt=0)
    assert [w.data["name"] for w in sc.desk.windows] == ["Lamplighter", "To do"]
    app.feed("ctrl+n")
    app.step(dt=0)
    assert sc.desk.focused.data["name"] == "Note 3" and sc.area.text == ""
    app.feed("h", "i")
    app.step(dt=0)
    assert sc.area.text == "hi" and sc.desk.focused.label == "Note 3 •"
    app.feed("ctrl+w")
    app.step(dt=0)
    assert len(sc.desk.windows) == 3                                  # changes: it warns first
    app.feed("ctrl+w")
    app.step(dt=0)
    assert len(sc.desk.windows) == 2
    app.feed("f7")
    app.step(dt=0)
    assert sc.desk.focused.data["name"] == "Lamplighter"
    app.feed("f9")
    app.step(dt=0)
    assert sc.desk.focused.maximised and sc.keymap.state("window.max") == (True, True)
    app.feed("f8")
    app.step(dt=0)
    assert sc.desk.focused.data["name"] == "To do"
    app.feed("ctrl+w", "ctrl+w")
    app.step(dt=0)
    assert sc.desk.focused is None and not sc.keymap.state("window.close")[0]
    assert "minimised" in app.snapshot()                              # Lamplighter waits on the taskbar
    sc.desk.focus(sc.desk.windows[0])
    app.feed("ctrl+w")
    app.step(dt=0)
    assert not sc.desk.windows and "No windows open" in app.snapshot()
