"""UI 2.0 step 7: menu bars, toolbars and right-click menus made from command lists (term.chrome),
and the map and level editors wearing them."""
from hearthglyph.term import App, Command, Scene
from hearthglyph.term.chrome import Chrome, _letters, entry
from hearthglyph.term.keys import Mouse
from hearthglyph.term.menubar import MenuScene


class Pad(Scene):
    def __init__(self):
        self.ran = []
        self.n = 0
        self.chrome = Chrome(self.commands, order=["File", "Edit"], hide=["Secret"],
                             tools=[("Save", "↓"), "|", "|", ("Undo", "↶"), ("Missing", "?"), "|"],
                             context=lambda x, y: self.chrome.entries("Edit") if y > 5 else None)

    def commands(self):
        return [Command("Undo " + ("count" if self.n else ""), lambda: self.ran.append("undo"), key="ctrl+z",
                        group="Edit", enabled=self.n > 0),
                Command("Save", lambda: self.ran.append("save"), key="ctrl+s", group="File", hint="to disk"),
                Command("Count", lambda: setattr(self, "n", self.n + 1), group="Tools"),
                Command("Hidden", lambda: None, group="Secret"),
                Command("Loose", lambda: self.ran.append("loose"))]

    def handle(self, ev):
        return self.chrome.handle(ev, self.app)

    def draw(self, s):
        self.body = self.chrome.draw(s)


def test_menus_come_from_the_groups():
    pad = Pad()
    assert list(pad.chrome.groups()) == ["File", "Edit", "Tools", "More"]      # ordered, hidden left off
    pad.chrome.refresh()
    assert [m.title for m in pad.chrome.menubar.menus] == ["&File", "&Edit", "&Tools", "&More"]
    assert _letters(["File", "Find", "Fix"]) == ["&File", "F&ind", "Fi&x"]
    e = entry(Command("Save", lambda: None, key="ctrl+s", icon="↓"))
    assert (e.label, e.key, e.icon) == ("Save", "Ctrl+S", "↓")
    assert [x.label for x in pad.chrome.entries("Edit", "Tools")] == ["Undo ", "Count"]
    assert pad.chrome.find("Undo").label == "Undo " and pad.chrome.find("Nope") is None


def test_the_bars_draw_on_top_and_the_toolbar_follows_the_commands():
    pad = Pad()
    app = App(pad, headless=(60, 12))
    app.step(dt=0)
    assert pad.chrome.rows == 2 and (pad.body.rect.y, pad.body.height) == (2, 10)
    tb = pad.chrome.toolbar
    assert [getattr(t, "icon", t) for t in tb.items] == ["↓", "|", "↶"]            # gaps tidied, unknown skipped
    assert "Save  (Ctrl+S) — to disk" == tb.items[0].tip
    assert tb.items[2].enabled is False
    pad.n = 1
    app.dirty = True
    app.step(dt=0)
    assert pad.chrome.toolbar.items[2].enabled is True and pad.chrome.toolbar.items[2].label == "Undo count"


def test_f10_a_click_and_a_right_click_open_menus():
    pad = Pad()
    app = App(pad, headless=(60, 12))
    app.step(dt=0)
    app.feed("f10")
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    app.feed("enter")                                                            # File ▸ Save
    app.step(dt=0)
    assert pad.ran == ["save"] and app.scene is pad
    x = pad.chrome.menubar.spans[2][0] + 1
    app.feed(Mouse(x, 0, "left", "press"))                                       # Tools
    app.step(dt=0)
    app.feed("enter")
    app.step(dt=0)
    assert pad.n == 1
    app.feed(Mouse(10, 3, "right", "press"))                                     # context says no up here
    app.step(dt=0)
    assert app.scene is pad
    app.feed(Mouse(10, 8, "right", "press"))
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    app.feed("enter")
    app.step(dt=0)
    assert pad.ran == ["save", "undo"]
    tb = pad.chrome.toolbar
    app.feed(Mouse(tb.where_is(0)[0], 1, "left", "press"))                       # the toolbar's Save
    app.step(dt=0)
    assert pad.ran[-1] == "save"


def test_the_map_editor_wears_them():
    from hearthglyph.realm.editor import MapEditor
    ed = MapEditor()
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    titles = [m.label for m in ed.chrome.menubar.menus]
    assert titles[:7] == ["File", "Edit", "Tiles", "Things", "People", "Map", "Test"]
    g = ed.grid._surface.rect
    assert g.y >= 2                                                               # below the bars
    ed.grid.brush = "wall"
    cell = (g.x + 1, g.y + 1)
    app.feed(Mouse(*cell, "right", "press"))                                     # among tiles: picks the tile up
    app.step(dt=0)
    assert app.scene is ed and ed.grid.brush != "wall"
    ed.toggle_mode()
    app.feed(Mouse(*cell, "right", "press"))                                     # among things: what to put there
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    labels = [r.label for r in app.scene.levels[0]["rows"]] or [i.label for i in app.scene.levels[0]["items"]]
    assert "Place a chest" in labels
    app.feed("escape")
    app.step(dt=0)
    app.feed("f10", "right", "enter")                                             # Edit ▸ Undo (nothing to undo)
    app.step(dt=0)
    assert app.scene is ed or isinstance(app.scene, MenuScene)


def test_the_level_editor_wears_them():
    from hearthglyph.engine.leveledit import LevelEditor
    ed = LevelEditor()
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    assert [m.label for m in ed.chrome.menubar.menus][:3] == ["File", "Edit", "Brushes"]
    icons = [getattr(t, "icon", t) for t in ed.chrome.toolbar.items]
    assert icons[:2] == ["⌂", "↓"] and "▶" in icons
    r = ed.grid._surface.rect
    app.feed(Mouse(r.x + r.w + 2, r.y + 2, "right", "press"))                   # the sidebar: the usual few
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    names = [i.label.split(" ")[0] for i in app.scene.levels[0]["items"]]
    assert set(names) <= {"Undo", "Redo", "Save", "Play"} and "Save" in names


def test_tab_moves_along_the_menus():
    pad = Pad()
    app = App(pad, headless=(60, 12))
    app.step(dt=0)
    app.feed("f10", "tab")
    app.step(dt=0)
    assert app.scene.bar_index == 1                                               # File → Edit
    app.feed("shift+tab", "shift+tab")
    app.step(dt=0)
    assert app.scene.bar_index == 3                                               # back past File: More
    app.feed("escape")
    app.step(dt=0)
    from hearthglyph.term.menubar import Entry, open_context_menu
    menu = open_context_menu(app, [Entry("a", lambda: None), Entry("b", lambda: pad.ran.append("b"))], 5, 5)
    app.step(dt=0)
    app.feed("tab", "enter")                                                      # down a right-click menu
    app.step(dt=0)
    assert pad.ran == ["b"] and app.scene is pad and menu is not app.scene


def test_scenes_can_ask_for_every_mouse_move():
    import io
    from hearthglyph.term.terminal import Terminal
    out = io.StringIO()
    term = Terminal(stream=out)
    term._session_cfg = {"mouse": "drag"}
    term._in_session = True
    term.enable_mouse_moves()
    assert term.mouse_moves and "\x1b[?1002l" in out.getvalue() and "\x1b[?1003h" in out.getvalue()
    out.truncate(0)
    term.enable_mouse_moves()                                                     # already: nothing more
    assert out.getvalue() == ""
    term._session_cfg = {"mouse": "click"}
    term.enable_mouse_moves()
    assert not term.mouse_moves                                                   # clicks only stay so
    from hearthglyph.realm.editor import MapEditor
    from hearthglyph.engine.leveledit import LevelEditor
    from hearthglyph.bench.ui_ui import NotepadScene
    assert MapEditor.mouse_moves and LevelEditor.mouse_moves and NotepadScene.mouse_moves


def test_the_sprite_editor_wears_them():
    from hearthglyph.realm.spriteedit import SpriteEditor
    ed = SpriteEditor()
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    assert [m.label for m in ed.chrome.menubar.menus] == ["File", "Edit", "Paint", "Colours", "Shading",
                                                           "Frames", "Change", "Preview"]
    play = next(t for t in ed.chrome.toolbar.items if getattr(t, "icon", "") == "▶")
    assert play.checked is True                                       # the preview plays: pressed
    ed.toggle_play()
    app.dirty = True
    app.step(dt=0)
    assert next(t for t in ed.chrome.toolbar.items if getattr(t, "icon", "") == "▶").checked is False
    g = ed.grid._surface.rect
    assert g.y >= 2
    app.feed(Mouse(0, 20, "right", "press"))                         # off the canvas: frames and the usual
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    labels = [i.label for i in app.scene.levels[0]["items"]]
    assert "Copy this frame" in labels and "Save" in labels


def test_the_fx_editor_wears_them():
    from hearthglyph.bench.fxeditor import FXEditor
    from hearthglyph.term.sound import Player
    ed = FXEditor(player=Player(enabled=False))
    app = App(ed, headless=(110, 32))
    app.step(dt=0)
    labels = [m.label for m in ed.chrome.menubar.menus]
    assert labels[:4] == ["File", "Ability", "Timeline", "Add a cue"] and "Start from" not in labels
    ed.chrome.find("Start from an element").action()                 # the 45 starts, in the palette
    app.step(dt=0)
    assert type(app.scene).__name__ == "CommandPalette"
    app.feed("escape")
    app.step(dt=0)
    loop = next(t for t in ed.chrome.toolbar.items if getattr(t, "icon", "") == "↻")
    assert loop.checked is False
    app.feed(Mouse(loop and ed.chrome.toolbar.where_is(ed.chrome.toolbar.items.index(loop))[0], 1, "left", "press"))
    app.step(dt=0)
    assert ed.loop is True
    app.feed(Mouse(5, 10, "right", "press"))
    app.step(dt=0)
    assert isinstance(app.scene, MenuScene)
    assert "Add a phase…" in [i.label for i in app.scene.levels[0]["items"]]
