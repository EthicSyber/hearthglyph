"""UI 2.0 step 3: toolbars, tooltips and status bars (hearthglyph.term.toolbar)."""
import pytest

from hearthglyph.errors import HearthTypeError, HearthValueError
from hearthglyph.term import App, Keymap, Scene
from hearthglyph.term.buffer import Buffer, Surface
from hearthglyph.term.keys import Mouse
from hearthglyph.term.theme import set_theme
from hearthglyph.term.toolbar import Section, StatusBar, Tool, Toolbar, Tooltip


class Host(Scene):
    def __init__(self):
        self.ran = []
        self.grid = False
        self.size = 1
        self.keymap = k = Keymap()
        k.add("Save", lambda: self.ran.append("save"), "ctrl+s", id="file.save", icon="↓", hint="keep it")
        k.add("Undo", lambda: self.ran.append("undo"), id="edit.undo", icon="↶", when=lambda: False)
        k.add("Grid", lambda: setattr(self, "grid", not self.grid), id="view.grid", icon="#",
              checked=lambda: self.grid)
        k.add("Small", lambda: setattr(self, "size", 1), id="size.1", icon="S", checked=lambda: self.size == 1,
              radio=True)
        k.add("Large", lambda: setattr(self, "size", 2), id="size.2", icon="L", checked=lambda: self.size == 2,
              radio=True)
        self.toolbar = Toolbar(["file.save", "edit.undo", "|", "view.grid", "|", "size.1", "size.2",
                                Tool("!", lambda: self.ran.append("tool"), "Shout", "make a noise"), "nothing"],
                               focus_keys=("f6",))

    def handle(self, ev):
        return self.toolbar.handle(ev, self.app)

    def draw(self, s):
        self.toolbar.draw(s.sub(0, 1, s.width, 1))


def setup():
    h = Host()
    app = App(h, headless=(60, 10))
    h.toolbar.app = app
    app.step(dt=0)
    return h, app


def click(app, h, index, action="press"):
    a, _b, _i = next(span for span in h.toolbar.spans if span[2] == index)
    app.feed(Mouse(a + 1, 1, "left" if action == "press" else "none", action))
    app.step(dt=0)


def test_buttons_come_from_actions():
    h, app = setup()
    b = h.toolbar.buttons()
    assert b[0].icon == "↓" and b[0].tip == "Save  (Ctrl+S) — keep it" and b[0].enabled
    assert not b[1].enabled and b[2] is None and not b[3].pressed and b[5].pressed and not b[6].pressed
    assert b[7].icon == "!" and b[7].tip == "make a noise"
    assert b[8].icon == "?" and not b[8].enabled                      # no such action: greyed
    click(app, h, 0)
    click(app, h, 1)                                                   # Undo is off
    click(app, h, 3)
    click(app, h, 6)
    click(app, h, 7)
    assert h.ran == ["save", "tool"] and h.grid and h.size == 2
    b = h.toolbar.buttons()
    assert b[3].pressed and b[6].pressed and not b[5].pressed
    assert "↓" in app.snapshot() and "#" in app.snapshot()
    with pytest.raises(HearthTypeError):
        Toolbar([3])
    with pytest.raises(HearthValueError):
        Toolbar([])


def test_the_keyboard_on_a_toolbar():
    h, app = setup()
    app.feed("right")
    app.step(dt=0)
    assert not h.toolbar.focused                                       # not until its key
    app.feed("f6")
    app.step(dt=0)
    assert h.toolbar.focused and h.toolbar.index == 0 and h.toolbar.tip()[3] is True   # its tip at once
    app.feed("right", "right", "enter")                                # past the gap to Grid
    app.step(dt=0)
    assert h.toolbar.index == 3 and h.grid
    app.feed("left", "left")
    app.step(dt=0)
    assert h.toolbar.index == 0
    app.feed("escape")
    app.step(dt=0)
    assert not h.toolbar.focused and h.toolbar.tip() is None


def test_tooltips_wait_then_show_and_go():
    h, app = setup()
    a, _b, _i = h.toolbar.spans[0]
    app.feed(Mouse(a + 1, 1, "none", "move"))
    app.step(dt=0)
    tip = Tooltip(delay=0.5)
    assert tip.update(0.2, h.toolbar.tip()) is False and not tip.showing
    assert tip.update(0.4, h.toolbar.tip()) is True and tip.showing and tip.text.startswith("Save")
    buf = Buffer(60, 10)
    tip.draw(Surface(buf))
    assert "Save  (Ctrl+S)" in "".join(buf.chars[2 * 60:3 * 60])     # just under the button
    tip.hide()
    assert not tip.showing
    assert tip.update(0.1, None) is False and tip.text == ""
    tip.update(0.0, ("now", 58, 10, True))                             # at once; no room below: above
    buf = Buffer(60, 10)
    tip.draw(Surface(buf))
    row = "".join(buf.chars[8 * 60:9 * 60])
    assert "now" in row and row.rstrip().endswith("now")               # kept inside the right edge


def test_status_bars():
    clicked = []
    bar = StatusBar([Section("ready"), Section(lambda: "Ln 3", width=8, align="right", tip="where"),
                     Section("ember", width=7, align="center", on_click=lambda: clicked.append(1))])
    buf = Buffer(40, 3)
    s = Surface(buf)
    bar.draw(s.sub(0, 2, 40, 1))
    row = "".join(buf.chars[80:120])
    assert row.startswith(" ready") and "  Ln 3 " in row and " ember " in row and row.count("│") == 2
    assert bar.spans[0] == (0, 23) and bar.spans[1] == (24, 32) and bar.spans[2] == (33, 40)
    assert bar.handle(Mouse(35, 2, "left", "press")) and clicked == [1]
    assert not bar.handle(Mouse(2, 2, "left", "press"))               # nothing to do there
    bar.handle(Mouse(26, 2, "none", "move"))
    assert bar.tip() == ("where", 24, 1, False)
    bar.handle(Mouse(2, 2, "none", "move"))
    assert bar.tip() is None
    with pytest.raises(HearthTypeError):
        StatusBar(["x"])
    with pytest.raises(HearthValueError):
        StatusBar([Section("x", align="middle")])
    with pytest.raises(HearthValueError):
        StatusBar([])


def test_the_notepad_has_them():
    from hearthglyph.bench.ui_ui import NotepadScene
    sc = NotepadScene()
    app = App(sc, headless=(80, 20))
    app.step(dt=0)
    try:
        last = sc.toolbar.spans[-1]
        app.feed(Mouse(last[0] + 1, 1, "left", "press"))
        app.step(dt=0)
        assert sc.zoom == 3
        x0, _x1 = sc.statusbar.spans[5]                                   # the theme section
        app.feed(Mouse(x0 + 2, 18, "none", "move"))
        app.step(dt=0.3, frames=3)
        assert sc.tips.showing and "next theme" in app.snapshot()
        app.feed(Mouse(x0 + 2, 18, "left", "press"))
        app.step(dt=0)
        assert sc.status.endswith("theme") and not sc.tips.showing
        app.feed("f6", "right", "enter")
        app.step(dt=0)
        assert sc.toolbar.index == 1 and sc.status != "saved"             # on Save, which is off: no change
    finally:
        set_theme("ember")


def test_the_toolbar_keeps_its_buttons_while_a_menu_is_open():
    from hearthglyph.bench.ui_ui import NotepadScene
    from hearthglyph.term import App
    sc = NotepadScene()
    app = App(sc, headless=(100, 28))
    app.step(dt=0)
    app.feed("f10")
    app.step(dt=0)
    assert type(app.scene).__name__ == "MenuScene"
    assert "?" not in [b.icon for b in sc.toolbar.buttons() if b is not None]
