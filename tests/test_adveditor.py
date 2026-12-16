"""The adventure editor: areas, exits, the adventure's details, saving and playtesting."""
import json

import pytest

from hearthglyph.realm import adventure as A
from hearthglyph.realm import art
from hearthglyph.realm.adveditor import AdventureEditor
from hearthglyph.term import App


@pytest.fixture(autouse=True)
def _forget_map_sprites():
    yield
    for k in [k for k in art.SPRITES if k.startswith("map_")]:
        art.SPRITES.pop(k, None)
        art.PALETTES.pop(k, None)
        art.GLOW.pop(k, None)


@pytest.fixture
def quest(tmp_path):
    folder = tmp_path / "lamp-quest"
    A.write_sample(folder)
    return folder


def _open(quest, size=(120, 34)):
    ed = AdventureEditor(quest)
    app = App(ed, headless=size)
    app.step()
    return ed, app


def _story(quest):
    return json.loads((quest / "adventure.json").read_text("utf-8"))


def test_it_opens_on_the_start_area_and_lists_the_areas(quest):
    ed, app = _open(quest)
    assert ed.area == "village" and ed.areas() == ["village", "cellar"] and not ed.dirty
    assert ed.adventure_problems == [] and ed.problems == []
    snap = app.snapshot()
    assert "The Lamplighter's Cellar" in snap and "[village]" in snap and "cellar" in snap
    ed.grid.move_to(22, 1)
    app.step()
    assert "exit → cellar 1,1" in app.snapshot()
    assert ed._overlay(22, 1)[0] == "»"


def test_switching_areas_offers_to_save_first(quest):
    ed, app = _open(quest)
    app.feed("]")
    app.step()
    assert ed.area == "cellar" and ed.path == quest / "cellar.json"
    ed.grid.move_to(5, 5)
    ed.grid.brush = "wall"
    app.feed("space", "[")
    app.step()
    assert ed.area == "cellar" and "Save your changes before going to village?" in app.snapshot()
    app.feed("enter")                                                     # Save and go
    app.step()
    assert ed.area == "village"
    assert json.loads((quest / "cellar.json").read_text("utf-8"))["rows"][5][5] == "#"


def test_making_an_exit_turns_the_square_into_stairs_and_joins_it(quest):
    ed, app = _open(quest)
    ed.grid.move_to(3, 6)
    app.feed("tab", "o")                                                  # among things: an exit here
    app.step()
    assert "Put stairs down here" in app.snapshot()
    app.feed("enter")                                                     # stairs it is
    app.step()
    assert ed.grid.get(3, 6) == "stairs_down"
    app.feed(*"cellar", "enter")                                          # leads to the cellar
    app.step()
    app.feed("enter")                                                     # arriving on its stairs up
    app.step()
    exits = ed.story["exits"]
    assert exits[-1] == {"from": ["village", 3, 6], "to": ["cellar", 1, 1]} and ed.dirty
    assert ed._overlay(3, 6)[0] == "»"
    app.feed("ctrl+s")
    app.step()
    assert _story(quest)["exits"][-1] == {"from": ["village", 3, 6], "to": ["cellar", 1, 1]}
    assert A.check_adventure(A.load_adventure(quest)) == [] and not ed.dirty


def test_exits_can_be_one_way_removed_and_undone(quest):
    ed, app = _open(quest)
    ed.grid.move_to(22, 1)
    ed.mode = "things"
    ed.toggle_one_way()
    assert ed.story["exits"][0]["one_way"] is True and ed._overlay(22, 1)[0] == "›"
    ed.toggle_one_way()
    assert "one_way" not in ed.story["exits"][0]
    app.feed("x")
    app.step()
    assert ed.story["exits"] == [] and ed._overlay(22, 1) is None
    ed.grid.history.undo()
    assert len(ed.story["exits"]) == 1


def test_a_one_way_exit_to_any_square(quest):
    ed, app = _open(quest)
    ed.grid.move_to(22, 1)
    ed.mode = "things"
    ed.remove_exit()
    ed._choose_target(22, 1)
    app.step()
    app.feed(*"cellar", "enter")
    app.step()
    app.feed(*"somewhere", "enter")
    app.step()
    app.feed(*"5,4", "enter")
    app.step()
    assert ed.story["exits"][-1] == {"from": ["village", 22, 1], "to": ["cellar", 5, 4], "one_way": True}


def test_new_areas_are_map_files_added_to_the_adventure(quest):
    ed, app = _open(quest)
    app.feed("ctrl+n")
    app.step()
    app.feed(*"attic", "enter")
    app.step()
    app.feed("enter")                                                     # 48x17
    app.step()
    assert ed.area == "attic" and (quest / "attic.json").exists()
    assert _story(quest)["areas"]["attic"] == "attic.json"
    assert any("no exits lead to area 'attic'" in p for p in ed.adventure_problems)
    app.feed("ctrl+n")
    app.step()
    app.feed(*"attic", "enter")
    app.step()
    assert "already an area called attic" in app.snapshot()


def test_the_adventures_details(quest):
    ed, app = _open(quest)
    ed.ask_title()
    app.step()
    app.feed(*["backspace"] * 30, *"Rats!", "enter")
    app.step()
    ed.ask_money()
    app.step()
    app.feed("backspace", "backspace", *"75", "enter")
    app.step()
    ed.ask_currency()
    app.step()
    app.feed(*["backspace"] * 30, *"buttons, button, ◉", "enter")
    app.step()
    app.feed("]")                                                         # to the cellar, saving first
    app.step()
    assert "Save your changes before going to cellar?" in app.snapshot()
    app.feed("enter")
    app.step()
    assert ed.area == "cellar" and _story(quest)["title"] == "Rats!"
    ed.start_here()
    ed.choose_goal()
    app.step()
    app.feed(*"no goal", "enter")
    app.step()
    app.feed("ctrl+s")
    app.step()
    story = _story(quest)
    assert story["title"] == "Rats!" and story["money"] == 75 and story["start"] == "cellar"
    assert story["currency"] == {"name": "buttons", "one": "button", "symbol": "◉"} and "goal" not in story
    assert A.check_adventure(A.load_adventure(quest)) == []


def test_playtesting_plays_the_whole_adventure_with_unsaved_changes(quest):
    from hearthglyph.realm.geometry import Vec
    from hearthglyph.realm.ui import ExploreScene
    ed, app = _open(quest)
    ed.grid.move_to(10, 7)
    ed.grid.set(11, 7, "wall")                                            # unsaved
    app.feed("f5")
    app.step(dt=0.1, frames=6)
    ex = app.scene
    assert isinstance(ex, ExploreScene) and ex.adv.area_key == "village" and ex.adv.pos == Vec(10, 7)
    assert ex.adv.area.map.key(11, 7) == "wall" and ex.adv.party.currency.name == "pennies"
    assert ("village", Vec(22, 1)) in ex.adv.world.links                   # the other areas are there too


def test_a_folder_that_isnt_an_adventure(tmp_path):
    (tmp_path / "adventure.json").write_text("{nope", "utf-8")
    ed = AdventureEditor(tmp_path)
    app = App(ed, headless=(100, 30))
    app.step()
    app.step()
    assert "Couldn't open" in app.snapshot()


def test_mapedit_opens_a_folder_as_an_adventure(quest):
    import argparse
    from hearthglyph.__main__ import _scene
    scene, title = _scene("mapedit", argparse.Namespace(args=[str(quest)], seed=None))
    assert isinstance(scene, AdventureEditor) and title == "adventure editor"
