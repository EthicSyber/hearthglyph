"""Map files with their own sprites: monsters, people and props drawn with art from the sprite editor."""
import json

import pytest

from hearthglyph import errors as E
from hearthglyph.realm import art, maps
from hearthglyph.realm import spriteedit as se
from hearthglyph.realm.editor import MapEditor, blank_map
from hearthglyph.realm.mapart import entity_sprite
from hearthglyph.term import App


@pytest.fixture(autouse=True)
def _forget_map_sprites():
    yield
    for k in [k for k in art.SPRITES if k.startswith("map_")]:
        art.SPRITES.pop(k, None)
        art.PALETTES.pop(k, None)
        art.GLOW.pop(k, None)


def _lamp(tmp_path):
    lamp = se.blank_sprite(3, 4, key="lamp")
    lamp["palette"] = {"k": "#2a1c14", "y": "#ffd24a"}
    lamp["frames"] = [[".k.", "kyk", "kyk", ".k."]]
    lamp["glow"] = "y"
    (tmp_path / "art").mkdir()
    se.save_sprite(tmp_path / "art" / "lamp.json", lamp)
    return lamp


def _map(tmp_path):
    data = blank_map(12, 7)
    data["key"] = "testmap"
    data["sprites"] = {"lamp": "art/lamp.json",
                       "imp": {"palette": {"r": "#e04a1a"}, "frames": [["r.r", "rrr", ".r."]]}}
    data["things"] = [
        {"type": "monster", "x": 4, "y": 2, "look": "goblin", "sprite": "imp"},
        {"type": "npc", "x": 6, "y": 2, "name": "Lamplighter", "sprite": "lamp"},
        {"type": "prop", "x": 3, "y": 1, "sprite": "lamp", "text": "The lamp is warm."},
        {"type": "prop", "x": 8, "y": 3, "sprite": "lamp", "solid": False},
    ]
    path = tmp_path / "test.json"
    path.write_text(maps.dumps(data), encoding="utf-8")
    return path


def test_a_map_loads_its_sprite_files_and_written_in_sprites(tmp_path):
    _lamp(tmp_path)
    data = maps.load_map(_map(tmp_path))
    area, start = maps.map_to_area(data)
    imp, keeper, lamp, rug = area.entities
    assert imp.data["sprite"] == "map_testmap_imp" and art.SPRITES["map_testmap_imp"][0][0] == "r.r"
    assert imp.data["battle_sprite"] == "map_testmap_imp" and imp.name == "Goblin"       # still fights as one
    assert keeper.data["sprite"] == lamp.data["sprite"] == "map_testmap_lamp" and art.GLOW["map_testmap_lamp"] == "y"
    assert lamp.kind == "prop" and lamp.blocks and lamp.data["text"] == "The lamp is warm." and not rug.blocks
    for e in area.entities:
        for n in (4, 6, 8):
            rows, pal = entity_sprite(e, n, 0.0)
            assert rows and set("".join(rows)) - {"."} <= set(pal)
    assert art.SPRITES["goblin"] != art.SPRITES["map_testmap_imp"]            # the game's goblin is untouched


def test_maps_with_sprites_save_back_as_they_were(tmp_path):
    _lamp(tmp_path)
    path = _map(tmp_path)
    data = maps.load_map(path)
    area, start = maps.map_to_area(data)
    again = maps.area_to_map(area, start)
    assert again["sprites"] == data["sprites"]
    assert [t.get("sprite") for t in again["things"]] == ["imp", "lamp", "lamp", "lamp"]
    prop = next(t for t in again["things"] if t["type"] == "prop" and t["x"] == 8)
    assert prop.get("solid") is False
    text = maps.dumps(data)
    assert "_dir" not in text and json.loads(text)["sprites"]["lamp"] == "art/lamp.json"


def test_sprite_problems_are_reported(tmp_path):
    data = blank_map(8, 5)
    data["_dir"] = str(tmp_path)
    data["sprites"] = {"gone": "nowhere.json", "Bad Name": {"palette": {}, "frames": []},
                       "broken": {"palette": {"r": "red"}, "frames": [["rq"]]}}
    data["things"] = [{"type": "prop", "x": 2, "y": 2}, {"type": "monster", "x": 3, "y": 2, "sprite": "ghost"}]
    problems = "\n".join(maps.check(data))
    assert "sprite 'gone'" in problems and "couldn't read" in problems
    assert "lower-case" in problems
    assert "#ff8c42" in problems and "'q'" in problems                     # the written-in sprite's own problems
    assert "prop at 2,2 needs a sprite" in problems
    assert "'ghost' the map doesn't list" in problems
    with pytest.raises(E.HearthErrorGroup):
        maps.parse(data)


def test_props_speak_when_bumped_and_custom_monsters_lead_their_battle(tmp_path):
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene
    from hearthglyph.realm.geometry import Vec
    _lamp(tmp_path)
    area, start = maps.map_to_area(maps.load_map(_map(tmp_path)))
    adv = Adventure(7)
    adv.world.areas[area.key] = area
    adv.original_entities[area.key] = list(area.entities)
    adv.area_key, adv.pos = area.key, Vec(3, 2)
    ex = ExploreScene(adv, prefs={"pixel_map": True, "autosave": False})
    app = App(ex, headless=(100, 30))
    app.step()
    ex.try_move(Vec(0, -1))                                                 # into the lamp
    app.step()
    assert adv.pos == Vec(3, 2) and "The lamp is warm." in app.snapshot()
    app.feed("enter")
    app.step()
    imp = area.entities[0]
    ex.pending = imp
    ex._launch_battle()
    app.step()
    battle = app.scene
    assert isinstance(battle, BattleScene) and battle.battle.enemies[0].sprite == "map_testmap_imp"


def test_the_map_editor_adds_sprite_files_places_props_and_gives_sprites(tmp_path):
    lamp = _lamp(tmp_path)
    ed = MapEditor()
    app = App(ed, headless=(110, 32))
    app.step()
    ed.path = tmp_path / "made.json"                                        # as if saved there once
    assert ed.add_sprite_file(tmp_path / "art" / "lamp.json") == "lamp"
    assert ed.sprites == {"lamp": "art/lamp.json"}                         # relative to the map
    ed.grid.move_to(3, 2)
    app.feed("tab", "p")
    app.step()
    app.feed("enter")                                                       # the only sprite: lamp
    app.step()
    app.feed(*"Mind the flame.", "enter")
    app.step()
    prop = ed.thing_at(3, 2)
    assert prop == {"type": "prop", "sprite": "lamp", "name": "Lamp", "text": "Mind the flame.", "x": 3, "y": 2}
    ed.grid.move_to(5, 2)
    ed.add_thing({"type": "monster", "look": "slime"})
    app.feed("g")
    app.step()
    app.feed("enter")
    app.step()
    assert ed.thing_at(5, 2)["sprite"] == "lamp" and "sprite lamp" in app.snapshot()
    ed.save()
    app.step()
    saved = maps.load_map(tmp_path / "made.json")
    assert saved["sprites"] == {"lamp": "art/lamp.json"} and len(saved["things"]) == 2
    ed.grid.history.undo()                                                  # the sprite given
    assert "sprite" not in ed.thing_at(5, 2)
    assert lamp["key"] == "lamp"


def test_playtesting_a_map_with_sprites(tmp_path):
    _lamp(tmp_path)
    ed = MapEditor(_map(tmp_path))
    app = App(ed, headless=(110, 32))
    app.step()
    assert not [p for p in ed.problems if p.startswith("error")]
    app.feed("f5")
    for _ in range(5):
        app.step(dt=0.1)
    from hearthglyph.realm.ui import ExploreScene
    assert isinstance(app.scene, ExploreScene) and "map_testmap_lamp" in art.SPRITES
