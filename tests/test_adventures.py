"""Adventure folders: the format, its checks, playing one, winning, and saving."""
import json
from types import SimpleNamespace

import pytest

from hearthglyph import errors as E
from hearthglyph.__main__ import main
from hearthglyph.realm import adventure as A
from hearthglyph.realm import art
from hearthglyph.realm.geometry import Vec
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


def _edit(folder, change):
    path = folder / "adventure.json"
    data = json.loads(path.read_text("utf-8"))
    change(data)
    path.write_text(json.dumps(data), "utf-8")


def _problems(folder):
    data = json.loads((folder / "adventure.json").read_text("utf-8"))
    data["_dir"] = str(folder)
    return A.check_adventure(data)


# ------------------------------------------------------------------ the format
def test_the_sample_adventure_loads_and_builds_a_world(quest):
    assert A.is_adventure(quest) and A.is_adventure(quest / "adventure.json") and not A.is_adventure(quest.parent)
    data = A.load_adventure(quest)
    assert A.check_adventure(data) == []
    world = A.build_world(data)
    assert list(world.areas) == ["village", "cellar"] and world.start_area == "village"
    assert world.start_pos == Vec(2, 6)
    assert world.links[("village", Vec(22, 1))] == ("cellar", Vec(1, 1))
    assert world.links[("cellar", Vec(1, 1))] == ("village", Vec(22, 1))          # both ways
    assert world.areas["cellar"].map.key(1, 1) in A.EXIT_TILES
    lamp = next(e for e in world.areas["village"].entities if e.kind == "prop")
    assert lamp.data["sprite"] in art.SPRITES and art.GLOW[lamp.data["sprite"]] == "yF"


def test_one_way_exits_and_shared_sprites(quest):
    def change(d):
        d["exits"].append({"from": ["cellar", 9, 3], "to": ["village", 3, 6], "one_way": True})
    cellar = json.loads((quest / "cellar.json").read_text("utf-8"))
    cellar["rows"][3] = cellar["rows"][3].replace("+", ">")                       # the door becomes stairs
    cellar["legend"][">"] = "stairs_down"
    (quest / "cellar.json").write_text(json.dumps(cellar), "utf-8")
    _edit(quest, change)
    data = A.load_adventure(quest)
    world = A.build_world(data)
    assert world.links[("cellar", Vec(9, 3))] == ("village", Vec(3, 6))
    assert ("village", Vec(3, 6)) not in world.links
    # an area with no sprites of its own uses the adventure's
    village = json.loads((quest / "village.json").read_text("utf-8"))
    del village["sprites"]
    (quest / "village.json").write_text(json.dumps(village), "utf-8")
    assert A.check_adventure(A.load_adventure(quest)) == []


@pytest.mark.parametrize("change,expect", [
    (lambda d: d.pop("title"), 'it needs a "title"'),
    (lambda d: d.update(start="attic"), '"start" should be one of the areas'),
    (lambda d: d.update(areas={}), '"areas" should name at least one'),
    (lambda d: d["areas"].update(attic="attic.json"), "area 'attic': couldn't read attic.json"),
    (lambda d: d["areas"].update({"Bad Name": "village.json"}), "lower-case letters"),
    (lambda d: d["exits"].append({"from": ["village", 2, 6], "to": ["cellar", 1, 1]}),
     "exit 2 from village 2,6 is on 'grass'; exits go on stairs or a cave"),
    (lambda d: d["exits"].append({"from": ["village", 99, 1], "to": ["cellar", 1, 1]}), "is off the map (24×9)"),
    (lambda d: d["exits"].append({"from": ["attic", 1, 1], "to": ["cellar", 1, 1]}), "which isn't one of the areas"),
    (lambda d: d["exits"].append({"from": ["village", 22, 1]}), 'should be {"from": [area, x, y]'),
    (lambda d: d["exits"].append({"from": ["village", 22, 1], "to": ["cellar", 0, 0], "one_way": True}),
     "arrives in cellar at 0,0, which is 'wall'"),
    (lambda d: d.update(goal={"defeat": "The Cat King"}), "no named foe (\"elite\") in the maps is called that"),
    (lambda d: d.update(goal="win"), '"goal" should look like'),
    (lambda d: d.update(currency="pennies"), '"currency" should look like'),
    (lambda d: d.update(money=-5), '"money" should be a whole number'),
])
def test_problems_are_explained(quest, change, expect):
    _edit(quest, change)
    problems = "\n".join(_problems(quest))
    assert expect in problems, problems
    with pytest.raises(E.HearthErrorGroup):
        A.load_adventure(quest)


def test_a_broken_map_is_reported_with_its_area(quest):
    village = json.loads((quest / "village.json").read_text("utf-8"))
    village["start"] = [0, 0]                                                     # in a tree
    (quest / "village.json").write_text(json.dumps(village), "utf-8")
    assert any(p.startswith("error: area 'village':") for p in _problems(quest))


def test_unreachable_areas_are_a_warning_not_an_error(quest):
    (quest / "attic.json").write_text((quest / "cellar.json").read_text("utf-8"), "utf-8")
    _edit(quest, lambda d: d["areas"].update(attic="attic.json"))
    problems = _problems(quest)
    assert "warning: no exits lead to area 'attic', so nobody can get there" in problems
    assert not [p for p in problems if p.startswith("error")]
    A.load_adventure(quest)


def test_not_an_adventure(tmp_path):
    (tmp_path / "adventure.json").write_text('{"format": "hearthglyph-map"}', "utf-8")
    with pytest.raises(E.CorruptSaveError):
        A.load_adventure(tmp_path)
    (tmp_path / "adventure.json").write_text('{"format": "hearthglyph-adventure", "version": 9}', "utf-8")
    with pytest.raises(E.SaveVersionError):
        A.load_adventure(tmp_path)
    with pytest.raises(E.StorageError):
        A.load_adventure(tmp_path / "nowhere")


# ------------------------------------------------------------------ playing
def _start(quest, size=(100, 30)):
    from hearthglyph.realm.ui import RealmStartScene
    app = App(RealmStartScene(3, str(quest)), headless=size)
    app.step()
    return app


def test_a_new_game_starts_in_the_adventure_with_its_intro_and_money(quest):
    from hearthglyph.realm.ui import ExploreScene
    app = _start(quest)
    assert "The Lamplighter's Cellar" in app.snapshot() and "lamp-quest" in app.snapshot()
    app.feed("enter")                                                           # New game
    app.step(dt=0.1, frames=8)
    assert app.running and "a Rat King who stole the good" in app.snapshot()          # the intro
    app.feed("enter")                                                           # close the intro
    app.step()
    ex = app.scene
    assert isinstance(ex, ExploreScene) and ex.adv.area_key == "village" and ex.adv.title == "The Lamplighter's Cellar"
    assert ex.adv.party.money == 30 and ex.adv.party.currency.amount(2) == "2 pennies"
    assert "¢ 30" in app.snapshot()


def test_walking_into_the_cave_goes_down_to_the_cellar(quest):
    from hearthglyph.realm.ui import Adventure, ExploreScene
    adv = Adventure(3, source=str(quest))
    adv.pos = Vec(21, 1)
    app = App(ExploreScene(adv, prefs={"pixel_map": True, "autosave": False}), headless=(100, 30))
    app.step()
    app.scene.try_move(Vec(1, 0))
    app.step(dt=0.1, frames=3)
    assert adv.area_key == "cellar" and adv.pos == Vec(1, 1) and "The Cellar" in app.snapshot()


def _read_events(app) -> None:
    from hearthglyph.realm.ui import SayScene
    while isinstance(app.scene, SayScene):
        app.feed("enter")
        app.step()


def test_defeating_the_goal_wins(quest):
    from hearthglyph.realm.ui import Adventure, ExploreScene, VictoryScene
    adv = Adventure(3, source=str(quest))
    adv.area_key = "cellar"
    app = App(ExploreScene(adv, prefs={"pixel_map": True, "autosave": False}), headless=(100, 30))
    app.step()
    _read_events(app)                                    # the cellar has something to say on arrival
    ex = app.scene
    king = next(e for e in adv.area.entities if e.name == "The Rat King")
    goblin = next(e for e in adv.area.entities if e.name == "Goblin")
    ex.pending, ex._last_battle = goblin, SimpleNamespace(outcome="victory", enemies=[])
    ex.on_resume()
    assert not adv.won
    ex.pending, ex._last_battle = king, SimpleNamespace(outcome="victory", enemies=[])
    ex.on_resume()
    app.step()
    assert adv.won and isinstance(app.scene, VictoryScene)
    assert "THE LAMPLIGHTER'S CELLAR" in app.snapshot() and "The Rat King is defeated" in app.snapshot()


# ------------------------------------------------------------------ saving
def test_adventure_saves_are_their_own(quest):
    from hearthglyph.realm.save import latest, load_game, save_game, saves, snapshot
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(3, source=str(quest))
    adv.area_key, adv.pos = "cellar", Vec(3, 3)
    adv.party.money = 12
    adv.area.remove(next(e for e in adv.area.entities if e.name == "Cellar Rat"))
    assert snapshot(adv)["adventure"] == str(quest.resolve())
    save_game(adv, "slot1")
    assert latest() is None and saves().list() == []                          # Ashen Deep's saves are untouched
    assert latest(source=quest) == "slot1"
    back = load_game("slot1", source=quest)
    assert back.source == adv.source and back.area_key == "cellar" and back.pos == Vec(3, 3)
    assert back.party.money == 12 and back.party.currency.name == "pennies"
    assert "Bat" not in [e.name for e in back.world.areas["cellar"].entities]
    other = quest.parent / "other-quest"
    A.write_sample(other)
    assert latest(source=other) is None                                       # another folder, other saves


def test_continue_and_load_on_the_adventure_start_screen(quest):
    from hearthglyph.realm.save import save_game
    from hearthglyph.realm.ui import Adventure, ExploreScene
    adv = Adventure(3, source=str(quest))
    adv.area_key, adv.pos = "cellar", Vec(2, 2)
    save_game(adv)
    app = _start(quest)
    assert app.scene.menu.items[0].label == "Continue"
    app.feed("enter")
    app.step(dt=0.1, frames=8)
    _read_events(app)
    assert app.running and isinstance(app.scene, ExploreScene) and app.scene.adv.area_key == "cellar"
    app2 = _start(quest)
    app2.feed("down", "down", "enter")                                         # Load game
    app2.step()
    assert "Autosave" in app2.snapshot()


# ------------------------------------------------------------------ the command line
def test_new_writes_an_adventure_that_plays(tmp_path, capsys):
    assert main(["new", str(tmp_path / "my-quest"), "--template", "adventure"]) == 0
    out = capsys.readouterr().out
    assert "art/lamp.json" in out and "hearthglyph play" in out
    assert A.check_adventure(A.load_adventure(tmp_path / "my-quest")) == []
    assert "My quest" in (tmp_path / "my-quest" / "README.md").read_text("utf-8")
    assert A.load_adventure(tmp_path / "my-quest")["title"] == "My quest"


def test_playing_a_broken_adventure_says_why(quest, capsys):
    _edit(quest, lambda d: d.update(start="attic"))
    assert main(["play", str(quest)]) == 1
    err = capsys.readouterr().err
    assert '"start" should be one of the areas' in err


def test_the_map_screen_and_saving_from_the_pause_menu_work_in_an_adventure(quest):
    from hearthglyph.realm.save import latest, saves
    from hearthglyph.realm.ui import Adventure, ExploreScene
    adv = Adventure(3, source=str(quest))
    app = App(ExploreScene(adv, prefs={"pixel_map": True, "autosave": False}), headless=(100, 30))
    app.step()
    app.feed("m")
    app.step()
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, ExploreScene)
    app.feed("escape")                                                          # the pause menu
    app.step()
    app.feed("down", "enter")                                                   # Save game
    app.step()
    app.feed("down", "enter")                                                   # Slot 2
    app.step()
    assert latest(source=quest) in ("slot1", "slot2") and saves().list() == []
