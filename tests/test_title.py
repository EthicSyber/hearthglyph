"""The menu hearthglyph opens with: its groups, finding by name, and opening what isn't a game."""
import pytest

import hearthglyph.__main__ as command
from hearthglyph.__main__ import GAMES, TARGETS, main
from hearthglyph.cards.game import REGISTRY
from hearthglyph.errors import HearthglyphException
from hearthglyph.games.title import ASKS, MENU, TitleScene, find, group_of, path_to
from hearthglyph.term import App, FilePicker, Paste, TextPrompt, display_width

#: What needs a file, so it's only opened by name.
BY_NAME = {"title", "detect", "play", "view", "new", "novel", "vania", "translate", "pack", "replay", "versus"}


def opened(size=(90, 32)):
    t = TitleScene()
    app = App(t, headless=size)
    app.step(dt=0)
    return t, app


def feed(app, *keys):
    for k in keys:
        app.feed(k)
        app.step(dt=0)


def test_everything_has_one_place():
    values = [i.value for items in MENU.values() for i in items]
    things = {v for v in values if v[0] != "/"}
    assert len(values) == len(set(values)) and things - {"options", "quit"} == set(TARGETS) - BY_NAME
    assert {v for v in values if v[0] == "/"} == set(MENU) - {""}                      # each group can be opened, and none is empty
    for items in MENU.values():
        assert 0 < len(items) < 15
        labels = [i.label for i in items]
        assert len(set(labels)) == len(labels) and all(i.hint or i.value == "quit" for i in items)
        assert all(display_width(i.label + i.hint) <= 60 for i in items)
    assert set(ASKS) < things and path_to("/ember") == ["Games", "Ember games"] and group_of("deep") == "/talos"
    in_games = {i.value for g in ("/cards", "/talos", "/ember", "/rpg") for i in MENU[g]}
    assert in_games < GAMES
    with pytest.raises(KeyError):
        group_of("nothing")


def test_into_a_group_and_back_to_where_it_was():
    t, app = opened()
    assert [i.label for i in t.menu.items] == ["Games", "Editors", "Net tools", "Demos", "Options", "Quit"]
    feed(app, "enter", "down", "down", "enter", "down", "down")
    assert t.group == "/ember" and t.menu.current.value == "arena" and "Games › Ember games" in app.snapshot()
    feed(app, "escape")
    assert t.group == "/games" and t.menu.current.value == "/ember"
    feed(app, "enter")
    assert t.menu.current.value == "arena"                              # and it remembers
    feed(app, "backspace", "left")
    assert t.group == "" and t.menu.current.value == "/games" and app.running is not False
    feed(app, "3", "2")                                                # numbers open too
    assert t.group == "/security" and "Net tools › Security" in app.snapshot()


def test_finding_by_name():
    t, app = opened()
    feed(app, "2", *"duel")
    assert t.menu.current.value == "duel" and "Find: duel" in app.snapshot() and "Games › Ember games" in app.snapshot()
    feed(app, *["backspace"] * 4)
    assert t.group == "/editors" and not t.query and len(t.menu.items) == 6
    feed(app, *"zzz")
    assert "nothing has that name" in app.snapshot()
    feed(app, "enter", "escape")
    assert t.group == "/editors" and not t.query and app.running is not False
    app.feed(Paste("log format\n"))
    app.step(dt=0)
    assert t.menu.current.value == "formatedit"
    feed(app, "escape", *"klondike", " ", "s")                          # q and spaces are letters once something's typed
    assert t.query == "klondike s"
    assert find("klon")[0].value == "klondike" and find("scan")[0].value == "scan" and find("SPRITE")[0].value == "spriteedit"
    assert {i.value for i in find("ember games")} >= {"chase", "wing"} and find("firewall rule")[0].value == "ruleedit"
    assert len({i.value for i in find("e")}) == len(find("e")) == 40


def test_leaving():
    for keys in (["q"], ["escape"], ["1", "escape", "escape"], ["1", "q"], ["6"]):
        t, app = opened()
        app.running = True
        feed(app, *keys)
        assert not app.running and not t.wanted, keys


def test_what_is_asked_first(tmp_path, monkeypatch):
    t, app = opened()
    t.choose("join")
    feed(app, "enter")
    assert isinstance(app.scene, TextPrompt)
    feed(app, "enter")
    assert app.scene is t and not t.wanted                             # nothing was said
    feed(app, "enter", *"10.0.0.9", "enter")
    assert t.wanted == ["join", "10.0.0.9"]
    monkeypatch.chdir(tmp_path)
    t.choose("pcap")
    feed(app, "enter")
    assert isinstance(app.scene, FilePicker)


@pytest.mark.parametrize("size", [(20, 6), (40, 12), (60, 20), (200, 60)])
def test_on_any_screen(size):
    t, app = opened(size)
    for name in MENU:
        t.open_group(name)
        app.step(dt=0)
    t.search("e")
    app.step(dt=0)


def test_the_command_opens_it_and_comes_back(monkeypatch, capsys):
    """An editor or a net tool is opened as if its name had been typed, and then the menu is where it was. What can't be opened says why."""
    was, seen, launch = [], [], command._launch
    steps = [lambda t: (t.choose("dns"), t.menu.select()), lambda t: (t.choose("join"), t._want("join", "")), lambda t: (t.choose("ports"), t.menu.select()), lambda t: None]

    class Pretend(App):
        def run(self):
            menu = self.stack[0]
            seen.append((menu.group, menu.menu.current.value, menu.sorry))
            menu.sorry = ""
            steps.pop(0)(menu)

    def launching(args, ap):
        if args.what == "title":
            return launch(args, ap)
        was.append((args.what, args.args, args.fps))
        if args.what == "join":
            ap.error("join needs [an address]")
        if args.what == "ports":
            raise KeyboardInterrupt
        return 0
    monkeypatch.setattr("hearthglyph.term.App", Pretend)
    monkeypatch.setattr(command, "_launch", launching)
    assert main(["--fps", "12"]) == 0
    assert was == [("dns", [], 12), ("join", [""], 12), ("ports", [], 12)]
    assert seen == [("", "/games", ""), ("/network", "dns", ""), ("/cards", "join", "join needs [an address]"), ("/network", "ports", "")]
    with pytest.raises(SystemExit):
        main(["join"])                                                 # by name it's as it was
    assert "hearthglyph: error: join needs" in capsys.readouterr().err


def test_it_says_why():
    t = TitleScene()
    t.sorry = str(HearthglyphException("no [such] thing"))
    app = App(t, headless=(90, 32))
    app.step(dt=0.05)
    assert "It couldn't be opened" in app.snapshot() and "no [such] thing" in app.snapshot()
    feed(app, "enter")
    assert app.scene is t and not t.sorry


def test_card_games_are_found_too():
    assert all(key in {i.value for i in find(g.name)} for key, g in REGISTRY.items())
