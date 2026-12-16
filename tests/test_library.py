"""The Adventures list: built-in adventures, remembered folders, and the screen."""
import json

import pytest

from hearthglyph.realm import adventure as A
from hearthglyph.realm import art
from hearthglyph.realm import library as L
from hearthglyph.term import App


@pytest.fixture(autouse=True)
def _forget_map_sprites():
    yield
    for k in [k for k in art.SPRITES if k.startswith("map_")]:
        art.SPRITES.pop(k, None)
        art.PALETTES.pop(k, None)
        art.GLOW.pop(k, None)


def _make(folder, title=None):
    A.write_sample(folder, title or folder.name)
    return folder


def test_the_built_in_adventure_is_the_template(tmp_path):
    (lamp,) = L.builtin()
    assert lamp.name == "lamplighter" and A.check_adventure(A.load_adventure(lamp)) == []
    fresh = _make(tmp_path / "fresh", "The Lamplighter's Cellar")
    for f in ("adventure.json", "village.json", "cellar.json", "art/lamp.json"):
        assert (lamp / f).read_text("utf-8") == (fresh / f).read_text("utf-8"), f"{f} differs from write_sample"


def test_remembering_folders(tmp_path):
    a, b = _make(tmp_path / "a"), _make(tmp_path / "b")
    L.remember(a)
    L.remember(b / "adventure.json")
    L.remember(a)                                                      # again: back to the top, once
    assert L.recent() == [a.resolve(), b.resolve()]
    L.remember(L.builtin()[0])                                         # built-in ones aren't listed twice
    assert len(L.recent()) == 2
    L.forget(a)
    assert L.recent() == [b.resolve()]
    import shutil
    shutil.rmtree(b)
    assert L.recent() == []                                            # gone folders are left out
    for i in range(L.LIMIT + 3):
        L.remember(_make(tmp_path / f"q{i}"))
    assert len(L.recent()) == L.LIMIT and L.recent()[0].name == f"q{L.LIMIT + 2}"


def test_playing_or_editing_puts_an_adventure_on_the_list(tmp_path):
    from hearthglyph.realm.adveditor import AdventureEditor
    from hearthglyph.realm.ui import RealmStartScene
    a, b = _make(tmp_path / "a"), _make(tmp_path / "b")
    RealmStartScene(None, str(a))
    AdventureEditor(b)
    assert L.recent() == [b.resolve(), a.resolve()]


def test_entries_say_what_is_wrong(tmp_path):
    good, bad = _make(tmp_path / "good", "Good One"), _make(tmp_path / "bad", "Bad One")
    data = json.loads((bad / "adventure.json").read_text("utf-8"))
    data["start"] = "attic"
    (bad / "adventure.json").write_text(json.dumps(data), "utf-8")
    L.remember(good)
    L.remember(bad)
    found = {e.folder.name: e for e in L.entries()}
    assert found["lamplighter"].built_in and found["good"].title == "Good One" and found["good"].areas == 2
    assert found["bad"].problem and '"start"' in found["bad"].problem


def _screen(size=(100, 26)):
    sc = L.AdventuresScene()
    app = App(sc, headless=size)
    app.step()
    return sc, app


def test_the_screen_plays_an_adventure():
    from hearthglyph.realm.ui import RealmStartScene
    sc, app = _screen()
    assert "The Lamplighter's Cellar" in app.snapshot() and "built in · 2 areas" in app.snapshot()
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, RealmStartScene) and app.scene.story["title"] == "The Lamplighter's Cellar"


def test_editing_a_built_in_adventure_copies_it_first(tmp_path, monkeypatch):
    from hearthglyph.realm.adveditor import AdventureEditor
    monkeypatch.chdir(tmp_path)
    sc, app = _screen()
    app.feed("e")
    app.step()
    assert "Built-in adventures can't be changed" in app.snapshot()
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, AdventureEditor) and app.scene.folder == (tmp_path / "lamplighter").resolve()
    assert A.is_adventure(tmp_path / "lamplighter") and L.recent() == [(tmp_path / "lamplighter").resolve()]
    app.feed("q")                                                      # back to the list, which now has it
    app.step()
    assert app.scene is sc and len(sc.items) == 2


def test_making_a_new_adventure_and_taking_one_off_the_list(tmp_path, monkeypatch):
    from hearthglyph.realm.adveditor import AdventureEditor
    monkeypatch.chdir(tmp_path)
    sc, app = _screen()
    app.feed("n")
    app.step()
    app.feed(*["backspace"] * len("my-quest"), *"rat-hunt", "enter")
    app.step()
    assert isinstance(app.scene, AdventureEditor) and app.scene.story["title"] == "Rat hunt"
    app.feed("q")
    app.step()
    assert [e.title for e in sc.items] == ["The Lamplighter's Cellar", "Rat hunt"]
    app.feed("down", "x")
    app.step()
    assert "The folder stays where it is" in app.snapshot()
    app.feed("enter")
    app.step()
    assert [e.title for e in sc.items] == ["The Lamplighter's Cellar"] and A.is_adventure(tmp_path / "rat-hunt")
    app.feed("n")
    app.step()
    app.feed(*["backspace"] * len("my-quest"), *"rat-hunt", "enter")      # that folder's taken
    app.step()
    assert "rat-hunt already has things in it" in app.snapshot()


def test_a_broken_adventure_says_why_instead_of_playing(tmp_path):
    bad = _make(tmp_path / "bad")
    (bad / "cellar.json").unlink()
    L.remember(bad)
    sc, app = _screen()
    app.feed("down")
    app.step()
    assert "can't be played" in app.snapshot()
    app.feed("enter")
    app.step()
    assert "Can't play it yet" in app.snapshot() and "e opens it in the editor" in app.snapshot()


def test_the_launcher_and_the_command_line_open_it():
    import argparse
    from hearthglyph.__main__ import _scene
    from hearthglyph.games.title import TitleScene
    scene, _ = _scene("adventures", argparse.Namespace(args=[], seed=None))
    assert isinstance(scene, L.AdventuresScene)
    t = TitleScene()
    app = App(t, headless=(100, 30))
    app.step()
    assert "Adventures" in [it.label for it in t.menu.items]
    t.menu.index = [it.value for it in t.menu.items].index("adventures")
    t.menu.select()
    app.step()
    assert isinstance(app.scene, L.AdventuresScene)
