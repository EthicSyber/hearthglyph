"""UI 2.0 step 2: menu bars, dropdowns, submenus and right-click menus (hearthglyph.term.menubar)."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthTypeError, HearthValueError
from hearthglyph.term import App, Keymap, Scene
from hearthglyph.term.keys import Mouse
from hearthglyph.term.menubar import Dropdown, Entry, MenuBar, MenuScene, open_context_menu
from hearthglyph.term.theme import current, set_theme


class Host(Scene):
    def __init__(self):
        self.ran = []
        self.grid = False
        self.keymap = k = Keymap()
        k.add("New", lambda: self.ran.append("new"), "ctrl+n", id="file.new")
        k.add("Save", lambda: self.ran.append("save"), id="file.save", when=lambda: False)
        k.add("Quit", lambda: self.ran.append("quit"), id="file.quit")
        k.add("Grid", lambda: setattr(self, "grid", not self.grid), id="view.grid", checked=lambda: self.grid)
        k.add("Big", lambda: self.ran.append("big"), id="zoom.big")
        k.add("Small", lambda: self.ran.append("small"), id="zoom.small")
        self.menubar = MenuBar([
            Dropdown("&File", ["file.new", "file.save", "-", "file.quit"]),
            Dropdown("&View", ["view.grid", Dropdown("Zoom", ["zoom.big", "zoom.small"]),
                               Entry("Hello", lambda: self.ran.append("hello"), key="H"), "missing.action"]),
        ])

    def handle(self, ev):
        return self.menubar.handle(ev, self.app)

    def draw(self, s):
        self.menubar.draw(s.sub(0, 0, s.width, 1))


def setup():
    h = Host()
    app = App(h, headless=(60, 16))
    app.step(dt=0)
    return h, app


def press(app, *keys):
    app.feed(*keys)
    app.step(dt=0)


def test_building_menus():
    m = Dropdown("&File", ["a"])
    assert m.label == "File" and m.letter == "f" and Dropdown("Help").letter == "h"
    with pytest.raises(HearthValueError):
        MenuBar([])
    with pytest.raises(HearthTypeError):
        MenuBar(["File"])
    with pytest.raises(HearthTypeError):
        MenuBar([Dropdown("X", [42])])
    with pytest.raises(HearthTypeError):
        MenuBar([Dropdown("X", [Dropdown("Y", [None])])])
    with pytest.raises(HearthValueError):
        MenuBar([Dropdown("X", ["a"])]).open(0)                    # no app to open it in


def test_the_keyboard():
    h, app = setup()
    press(app, "f10")
    menu = app.scene
    assert isinstance(menu, MenuScene) and h.menubar.open_index == 0 and menu.levels[0]["sel"] == 0
    rows = menu.levels[0]["rows"]
    assert [r.label for r in rows if r.kind != "line"] == ["New", "Save", "Quit"]
    assert rows[0].key == "Ctrl+N" and not rows[1].enabled
    press(app, "down", "enter")                                    # Save is off: nothing happens
    assert h.ran == [] and app.scene is menu
    press(app, "down", "enter")                                    # past the line, to Quit
    assert h.ran == ["quit"] and app.scene is h and h.menubar.open_index is None
    press(app, "f10", "right")                                     # the next menu along
    assert app.scene.bar_index == 1
    press(app, "down", "right")                                    # into the Zoom submenu
    menu = app.scene
    assert len(menu.levels) == 2 and menu.levels[1]["sel"] == 0
    press(app, "left")
    assert len(menu.levels) == 1
    press(app, "right", "down", "enter")
    assert h.ran == ["quit", "small"] and app.scene is h
    press(app, "f10", "escape")
    assert app.scene is h
    press(app, "alt+v", "h")                                       # Alt and the letter; a letter runs
    assert h.ran[-1] == "hello" and app.scene is h
    press(app, "alt+f", "alt+v")
    assert app.scene.bar_index == 1
    press(app, "enter")
    assert h.grid and app.scene is h
    press(app, "alt+v")
    assert app.scene.levels[0]["rows"][0].mark == "✓"
    missing = app.scene.levels[0]["rows"][-1]
    assert missing.label == "missing.action" and not missing.enabled


def test_the_mouse():
    h, app = setup()
    view = h.menubar.spans[1][0] + 1
    press(app, Mouse(view, 0, "left", "press"))
    menu = app.scene
    assert isinstance(menu, MenuScene) and menu.bar_index == 1
    r = menu.levels[0]["rect"]
    press(app, Mouse(r.x + 3, r.y + 2, "none", "move"))            # over Zoom: its submenu opens
    assert len(menu.levels) == 2 and menu.levels[0]["sel"] == 1
    sub = menu.levels[1]["rect"]
    assert sub.x >= r.x + r.w - 1
    press(app, Mouse(sub.x + 3, sub.y + 1, "left", "press"))       # Big
    assert h.ran == ["big"] and app.scene is h
    press(app, Mouse(view, 0, "left", "press"), Mouse(view, 0, "left", "press"))
    assert app.scene is h                                          # its own title again: shut
    press(app, Mouse(view, 0, "left", "press"), Mouse(h.menubar.spans[0][0] + 1, 0, "none", "move"))
    assert app.scene.bar_index == 0                                # sliding along the bar
    press(app, Mouse(50, 12, "left", "press"))
    assert app.scene is h                                          # a click outside shuts it


def test_right_click_menus():
    h, app = setup()
    menu = open_context_menu(app, ["file.new", "-", Entry("Off", lambda: h.ran.append("off"), enabled=lambda: False),
                                   Entry("Pick", lambda: h.ran.append("pick"), checked=True, radio=True)], 57, 14)
    app.step(dt=0)
    r = menu.levels[0]["rect"]
    assert r.x + r.w <= 60 and r.y + r.h <= 16                     # kept on the screen
    rows = menu.levels[0]["rows"]
    assert rows[3].mark == "●" and not rows[2].enabled
    press(app, "up", "enter")
    assert h.ran == ["pick"] and app.scene is h


def test_the_gallery():
    scene, _ = _scene("ui", build_parser().parse_args(["ui"]))
    from hearthglyph.bench.ui_ui import NotepadScene
    assert isinstance(scene, NotepadScene)
    before = current().name
    sc = NotepadScene()
    app = App(sc, headless=(80, 20))
    app.step(dt=0)
    try:
        press(app, "f10", "right", "right", "down", "right", "down", "enter")
        assert sc.zoom == 2 and sc.status == "zoom 2×"
        press(app, "alt+v", "down", "down", "right", "down", "enter")
        assert current().name == "frost"
        press(app, Mouse(20, 5, "right", "press"))
        assert isinstance(app.scene, MenuScene)
        press(app, "escape", "f1")
        assert type(app.scene).__name__ == "KeyHelp"
        press(app, "escape", "ctrl+p")
        assert type(app.scene).__name__ == "CommandPalette"
        press(app, "escape", "x")
        assert sc.area.text.startswith("x") and sc.keymap.state("file.save")[0]   # Save is on now
        press(app, "alt+f", "s")                                    # Save, now there's a change
        assert sc.status.startswith("saved") and not sc.dirty()
    finally:
        set_theme(before)
