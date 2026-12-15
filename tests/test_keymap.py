"""Keymaps: actions and keys, the order they run in, changing and remembering keys, the help
overlay, the palette, and the logging handler."""
from __future__ import annotations

import json
import logging
import threading

import pytest

from hearthglyph.errors import HearthKeyError, HearthTypeError, HearthValueError, KeySpecError
from hearthglyph.term import App, Command, Key, KeyHelp, Keymap, LogViewer, Scene, TextInput, all_commands, show_keys
from hearthglyph.term.dialogs import CommandPalette
from hearthglyph.term.keymap import is_early, key_label


class Editor(Scene):
    """A scene with a text box (focused while ``typing``) and a keymap."""

    def __init__(self):
        self.keymap = Keymap(name="Editor")
        self.count = 0
        self.saved = 0
        self.box = TextInput()
        self.typing = False
        self.keymap.add("Bump", self.bump, "b", group="Edit", hint="add one")
        self.keymap.add("Save", self.save, "ctrl+s", group="File")
        self.keymap.add("Only when typing", lambda: None, "f6", group="Edit", when=lambda: self.typing)

    def bump(self):
        self.count += 1

    def save(self):
        self.saved += 1

    def handle(self, ev):
        if self.typing:
            return self.box.handle(ev)
        return False

    def draw(self, s):
        s.text(0, 0, f"count {self.count}")


def make():
    app = App(Editor(), headless=(90, 26))
    app.keymap.standard()
    return app, app.scene


# ------------------------------------------------------------------ actions and keys
def test_adding_actions_and_ids():
    km = Keymap()
    a = km.add("Save as…", lambda: None, "ctrl+shift+s", group="File")
    assert a.id == "file.save-as" and a.keys == ("ctrl+shift+s",) and km["file.save-as"] is a

    @km.action("Quit", "q", "ctrl+q", id="quit")
    def quit_():
        return "bye"
    assert km.find("ctrl+q").run() == "bye" and "quit" in km and len(km) == 2
    assert km.add("Esc", lambda: None, "esc", "Return").keys == ("escape", "enter")   # names tidied
    with pytest.raises(KeySpecError):
        km.add("Bad", lambda: None, "hyper+x")
    with pytest.raises(HearthTypeError):
        km.add("Not callable", "nope")                                               # type: ignore[arg-type]
    with pytest.raises(HearthKeyError):
        km["missing"]


def test_which_keys_go_first():
    assert is_early("ctrl+s") and is_early("alt+x") and is_early("f5") and is_early("shift+f12")
    assert not is_early("q") and not is_early("enter") and not is_early("shift+tab") and not is_early("?")
    assert key_label("ctrl+shift+s") == "Ctrl+Shift+S" and key_label("pagedown") == "PgDn"
    assert key_label("ctrl++") == "Ctrl++" and key_label("f5") == "F5" and key_label("?") == "?"


def test_plain_keys_go_to_the_scene_first_and_control_keys_go_first():
    app, ed = make()
    app.feed("b", "ctrl+s")
    app.step()
    assert ed.count == 1 and ed.saved == 1
    ed.typing = True                                  # now the text box takes letters...
    app.feed("b", "ctrl+s")
    app.step()
    assert ed.box.value == "b" and ed.count == 1      # ...so "b" types instead of bumping
    assert ed.saved == 2                              # but ctrl+s still saves


def test_when_decides_if_an_action_runs():
    km = Keymap()
    on = {"v": False}
    hits = []
    km.add("Paste", lambda: hits.append(1), "ctrl+v", when=lambda: on["v"])
    assert not km.handle(Key.parse("ctrl+v"))
    on["v"] = True
    assert km.handle(Key.parse("ctrl+v")) and hits == [1]
    km.add("Broken", lambda: None, "x", when=lambda: 1 / 0)
    assert km["broken"].enabled is False              # a failing check means "not now"


def test_scene_keys_win_over_app_keys():
    app, ed = make()
    hits = []
    app.keymap.add("App bump", lambda: hits.append("app"), "b")
    app.feed("b")
    app.step()
    assert ed.count == 1 and hits == []
    ed.keymap.unbind("edit.bump")
    app.feed("b")
    app.step()
    assert hits == ["app"]


def test_an_action_that_raises_follows_the_error_policy():
    app = App(Editor(), headless=(40, 10), on_error="log")
    app.scene.keymap.add("Boom", lambda: 1 / 0, "ctrl+x")
    app.feed("ctrl+x")
    app.step()
    assert app.errors and "ZeroDivisionError" in str(app.errors[-1])


# ------------------------------------------------------------------ changing keys
def test_binding_takes_keys_from_others_and_reset_puts_them_back():
    km = Keymap()
    km.add("Save", lambda: None, "ctrl+s", id="save")
    km.add("Search", lambda: None, "/", "ctrl+f", id="search")
    assert km.bind("save", "ctrl+f") == [("ctrl+f", "search")]
    assert km.keys_for("save") == ("ctrl+f",) and km.keys_for("search") == ("/",)
    assert km.add_key("save", "f2") == [] and km.keys_for("save") == ("ctrl+f", "f2")
    km.unbind("save", "f2")
    assert km.keys_for("save") == ("ctrl+f",)
    km.reset("save")
    assert km.keys_for("save") == ("ctrl+s",)
    km.reset()
    assert km.keys_for("search") == ("/", "ctrl+f") and km.overrides() == {}
    km.actions["save"].keys = ("/",)
    assert km.conflicts() == {"/": ["save", "search"]}


def test_changed_keys_are_remembered(tmp_path):
    path = tmp_path / "keys.json"
    km = Keymap(path)
    km.add("Save", lambda: None, "ctrl+s", id="save")
    km.add("Quit", lambda: None, "q", id="quit")
    km.bind("save", "ctrl+w")
    data = json.loads(path.read_text("utf-8"))
    assert data == {"version": 1, "keys": {"save": ["ctrl+w"]}}      # only what changed
    again = Keymap(path)
    again.add("Save", lambda: None, "ctrl+s", id="save")
    assert again.keys_for("save") == ("ctrl+w",) and again["save"].changed
    again.reset("save")
    assert json.loads(path.read_text("utf-8"))["keys"] == {}
    path.write_text('{"keys": {"save": ["ctrl+e", "hyper+q", 5]}}', "utf-8")
    odd = Keymap(path)
    odd.add("Save", lambda: None, "ctrl+s", id="save")
    assert odd.keys_for("save") == ("ctrl+e",) and len(odd.problems) == 2
    path.write_text("not json", "utf-8")
    assert Keymap(path).problems
    with pytest.raises(HearthValueError):
        Keymap().save()


def test_keymap_for_app_uses_the_config_folder():
    import os
    km = Keymap.for_app("hg-keytest")                 # the test's own data folder (see conftest)
    assert km.path.name == "keys.json" and km.path.parent.name == "hg-keytest"
    assert str(km.path).startswith(os.environ["HEARTHGLYPH_DATA_DIR"])


# ------------------------------------------------------------------ help and palette
def test_help_lists_everything_and_changes_keys():
    app, ed = make()
    app.feed("?")
    app.step()
    assert isinstance(app.scene, KeyHelp)
    shot = app.snapshot()
    for text in ("Keys", "Edit", "Bump", "add one", "Ctrl+S", "Save", "Keys and commands", "Command palette"):
        assert text in shot
    assert app.scene.current[1].label == "Bump"
    app.feed("enter", "ctrl+b")                      # a ctrl key goes to the help, not to an action
    app.step()
    assert ed.keymap.keys_for("edit.bump") == ("ctrl+b",) and "Ctrl+B → Bump" in app.snapshot()
    app.feed("ctrl+a", "x")
    app.step()
    assert ed.keymap.keys_for("edit.bump") == ("ctrl+b", "x")
    app.feed("down", "down", "enter", "x")           # give Save the x: it's taken from Bump
    app.step()
    assert ed.keymap.keys_for("file.save") == ("x",) and ed.keymap.keys_for("edit.bump") == ("ctrl+b",)
    assert "taken from Bump" in app.scene.message
    app.feed("enter", "escape")                      # esc while waiting keeps the keys
    app.step()
    assert ed.keymap.keys_for("file.save") == ("x",)
    app.feed("ctrl+r")
    app.step()
    assert ed.keymap.keys_for("file.save") == ("ctrl+s",)
    app.feed("ctrl+d")
    app.step()
    assert ed.keymap.keys_for("file.save") == ()
    app.feed(*"palette")                             # typing searches
    app.step()
    assert app.scene.current[1].label == "Command palette"
    app.feed("escape")
    app.step()
    assert app.scene is ed
    app.feed("ctrl+b")
    app.step()
    assert ed.count == 1


def test_palette_lists_scene_and_app_actions_and_scene_commands():
    app, ed = make()
    ed.commands = lambda: [Command("Export", lambda: None, group="File"),
                           Command("Bump", lambda: None, group="Edit")]   # same title as an action: once
    titles = [c.title for c in all_commands(app)]
    assert titles.count("Edit: Bump") == 1 and "File: Export" in titles and "App: Keys and commands" in titles
    assert "App: Command palette" not in titles
    app.feed("ctrl+p")
    app.step()
    assert isinstance(app.scene, CommandPalette)
    app.feed(*"bump", "enter")
    app.step()
    assert ed.count == 1 and app.scene is ed
    disabled = [c for c in all_commands(app) if c.label == "Only when typing"]
    assert disabled and not disabled[0].enabled


def test_dialogs_keep_app_keys_out():
    app, ed = make()
    hits = []
    app.keymap.add("Shout", lambda: hits.append(1), "ctrl+y")
    app.feed("ctrl+p", "ctrl+y")                     # palette open: ctrl+y isn't the app's
    app.step()
    assert hits == [] and isinstance(app.scene, CommandPalette)
    app.feed("escape", "ctrl+y")
    app.step()
    assert hits == [1]
    help_scene = show_keys(app)
    assert show_keys(app) is help_scene              # opening it twice doesn't stack


def test_standard_needs_an_app():
    km = Keymap().standard()
    with pytest.raises(HearthValueError):
        km["app.keys"].run()


# ------------------------------------------------------------------ logging
def test_logging_goes_into_a_log_viewer_from_any_thread():
    app, _ = make()
    lv = LogViewer()
    handler = lv.capture_logging(app, "hg.test", "DEBUG")
    log = logging.getLogger("hg.test")
    log.debug("details")
    log.warning("careful")
    try:
        1 / 0
    except ZeroDivisionError:
        log.exception("broke")
    t = threading.Thread(target=lambda: log.error("from a thread"))
    t.start()
    t.join()
    app.step()
    texts = [x for x, *_ in lv.lines]
    assert any("DEBUG" in x and "hg.test: details" in x for x in texts)
    assert [lvl for x, lvl, _ in lv.lines if "careful" in x] == ["warn"]
    assert any("ZeroDivisionError" in x for x in texts)                # the traceback, a line each
    assert any("from a thread" in x for x in texts)
    assert [s for x, _, s in lv.lines if "broke" in x] == ["err"]
    app.close()
    assert handler not in log.handlers                                  # removed when the app closes
