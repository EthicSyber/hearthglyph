"""UI 2.0 step 1: one Action for every place a command shows (keymap.Action grown: icons,
ticks, turning off; Keymap.trigger/enable/state; find_action and run_action)."""
from hearthglyph.term import App, Scene
from hearthglyph.term.dialogs import Command, CommandPalette
from hearthglyph.term.keymap import Keymap, find_action, run_action, show_keys


def test_actions_tick_turn_off_and_run_in_one_place():
    km = Keymap()
    ran = []
    grid = {"on": False}
    save = km.add("Save", lambda: ran.append("save"), "ctrl+s", group="File", icon="💾")
    toggle = km.add("Show grid", lambda: grid.update(on=not grid["on"]), "g", group="View",
                    checked=lambda: grid["on"])
    zoom = km.add("Zoom 100%", lambda: None, id="view.zoom100", group="View", checked=True, radio=True)
    plain = km.add("Quit", lambda: None, "q")
    assert save.icon == "💾" and save.is_checked is None and save.mark == ""
    assert toggle.is_checked is False and toggle.mark == " " and zoom.mark == "●"
    assert km.trigger("file.save") and ran == ["save"]
    km.trigger("view.show-grid")
    assert toggle.is_checked and toggle.mark == "✓"
    km.enable("file.save", False)
    assert km.state("file.save") == (False, None) and not km.trigger("file.save") and ran == ["save"]
    assert km.find("ctrl+s") is None                                   # its keys stop working too
    km.enable("file.save")
    assert km.state("file.save") == (True, None) and km.find("ctrl+s") is save
    assert km.state("view.show-grid") == (True, True)
    broken = km.add("Broken", lambda: None, checked=lambda: 1 / 0)
    assert broken.is_checked is False and plain.mark == ""
    zoom.checked = False
    assert zoom.mark == "○"


def test_the_palette_and_key_help_show_icons_and_ticks():
    km = Keymap()
    km.add("Save", lambda: None, "ctrl+s", group="File", icon="💾")
    km.add("Show grid", lambda: None, "g", group="View", checked=True)
    km.add("Small", lambda: None, id="size.small", group="Size", checked=False, radio=True)
    by_label = {c.label: c for c in km.commands()}
    assert by_label["Save"].prefix == "💾 " and by_label["Show grid"].prefix == "✓ "
    assert by_label["Small"].prefix == "○ " and Command("Plain", lambda: None).prefix == ""

    class Host(Scene):
        keymap = km

        def draw(self, s):
            s.text(0, 0, "host")
    app = App(Host(), headless=(70, 20))
    app.push(CommandPalette(km.commands()))
    app.step(dt=0)
    shown = app.snapshot()
    assert "💾 File: Save" in shown and "✓ View: Show grid" in shown and "○ Size: Small" in shown
    app.pop()
    show_keys(app, [km])
    app.step(dt=0)
    assert "✓ Show grid" in app.snapshot() and "💾 Save" in app.snapshot()


def test_menus_and_toolbars_find_actions_on_the_scene_then_the_app():
    ran = []

    class Editor(Scene):
        def __init__(self):
            self.keymap = Keymap()
            self.keymap.add("Undo", lambda: ran.append("scene undo"), "ctrl+z", id="edit.undo")

        def draw(self, s):
            pass
    app = App(Editor(), headless=(40, 10))
    app.keymap.add("Undo", lambda: ran.append("app undo"), id="edit.undo")
    app.keymap.add("About", lambda: ran.append("about"), id="help.about")
    assert find_action(app, "edit.undo") is app.scene.keymap["edit.undo"]
    assert run_action(app, "edit.undo") and run_action(app, "help.about")
    assert ran == ["scene undo", "about"]
    assert find_action(app, "nothing") is None and not run_action(app, "nothing")
    app.scene.keymap.enable("edit.undo", False)
    assert not run_action(app, "edit.undo") and ran == ["scene undo", "about"]
