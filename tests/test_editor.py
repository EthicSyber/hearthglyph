"""GridEditor, the map file format, the built-in vault, and the map editor."""
import json

import pytest

from hearthglyph import errors as E
from hearthglyph.realm import maps
from hearthglyph.realm.editor import MapEditor, blank_map
from hearthglyph.term import GridEditor, Mouse, Scene, Surface, ask_text
from hearthglyph.term.buffer import Buffer
from hearthglyph.term.keys import Key


# ------------------------------------------------------------------ GridEditor
def grid(w=6, h=4):
    g = GridEditor(w, h, ".")
    g.focused = True
    return g


def test_grid_paint_rect_fill_pick_and_undo():
    g = grid()
    g.brush = "#"
    g.handle(Key("space"))
    g.handle(Key("right"))
    g.handle(Key("x"))
    assert g.get(0, 0) == "#" and g.get(1, 0) == "."
    for k in ("r", "right", "right", "down", "space"):
        g.handle(Key(k))
    assert [g.get(x, y) for y in (0, 1) for x in (1, 2, 3)] == ["#"] * 6
    g.brush = "~"
    g.move_to(5, 3)
    g.handle(Key("f"))                          # fills the connected "." area
    assert g.get(0, 3) == "~" and g.get(0, 0) == "#"
    g.handle(Key("ctrl+z"))
    assert g.get(0, 3) == "." and g.history.redo_label == "fill"
    g.handle(Key("ctrl+y"))
    g.move_to(0, 0)
    g.handle(Key("i"))
    assert g.brush == "#"
    with pytest.raises(E.HearthIndexError):
        g.get(9, 9)
    for bad in ((0, 4), (4, 0)):
        with pytest.raises(E.HearthValueError):
            GridEditor(*bad)


def test_grid_mouse_drag_is_one_undo_and_resize():
    g = grid(10, 5)
    s = Surface(Buffer(10, 5))
    g.draw(s)
    g.brush = "#"
    g.handle(Mouse(0, 0, "left", "press"))
    for x in range(1, 5):
        g.handle(Mouse(x, 0, "left", "drag"))
    g.handle(Mouse(4, 0, "left", "release"))
    assert "".join(g.cells[0][:5]) == "#####"
    g.history.undo()
    assert "".join(g.cells[0][:5]) == "....."
    g.handle(Mouse(3, 2, "right", "press"))
    assert g.brush == "."
    g.resize(3, 2)
    assert (g.width, g.height) == (3, 2)
    g.history.undo()
    assert (g.width, g.height) == (10, 5)


def test_grid_scrolls_and_draws_big_maps():
    g = grid(200, 100)
    s = Surface(Buffer(20, 8))
    g.move_to(150, 70)
    g.draw(s)
    assert g.ox <= 150 < g.ox + 20 and g.oy <= 70 < g.oy + 8
    g.handle(Mouse(5, 5, "none", "scroll_down"))
    g.handle(Mouse(5, 5, "none", "scroll_right"))
    g.draw(s)


def test_text_prompt():
    from hearthglyph.term import App

    class Blank(Scene):
        def draw(self, s):
            s.fill(" ")
    app = App(Blank(), headless=(60, 12))
    app.step()
    got = []

    def check(v):
        if not v.isdigit():
            raise E.HearthValueError("numbers only")
    ask_text(app, "Age", "How old?", got.append, validate=check)
    app.feed(*"x1", "enter")
    assert "numbers only" in app.step()
    app.feed("home", "delete", "enter")
    app.step()
    assert got == ["1"] and isinstance(app.scene, Blank)


# ------------------------------------------------------------------ map format
def test_vault_loads_checks_and_round_trips(tmp_path):
    data = maps.builtin("vault")
    assert maps.check(data) == []                  # no errors, no warnings
    area, start = maps.map_to_area(data)
    assert area.dark and area.map.key(*start) == "stairs_up"
    assert any(e.kind == "elite" and e.data["sprite"] == "wraith" for e in area.entities)
    assert area.signs and len([e for e in area.entities if e.kind == "chest"]) == 5
    again = maps.area_to_map(area, start)
    assert again["rows"] == data["rows"] and len(again["things"]) == len(data["things"])
    path = maps.save_map(tmp_path / "v.json", again)
    assert maps.load_map(path)["rows"] == data["rows"]
    assert path.read_text(encoding="utf-8").count("\n") > 20         # one row per line: readable diffs


def test_people_in_map_files_can_borrow_a_townsfolk_look():
    from hearthglyph.realm.mapart import PEOPLE, entity_sprite
    data = blank_map(10, 6)
    data["things"] = [{"type": "npc", "x": 3, "y": 3, "name": "Hermit", "look": "bram"},
                      {"type": "npc", "x": 5, "y": 3, "name": "Stranger", "color": "#ff00ff"}]
    assert maps.check(data) == []
    area, start = maps.map_to_area(data)
    hermit, stranger = [e for e in area.entities if e.kind == "npc"]
    assert entity_sprite(hermit, 8, 0.0)[0] == PEOPLE["bram"][1][8]
    assert entity_sprite(stranger, 8, 0.0)[1]["C"] == "#ff00ff"           # no look: a tinted person
    assert maps.area_to_map(area, start)["things"][0]["look"] == "bram"
    data["things"][0]["look"] = "bramble"
    assert any("unknown look 'bramble'" in p for p in maps.check(data))


def test_map_problems_are_reported():
    good = blank_map(10, 6)
    assert maps.check(good) == []
    bad = json.loads(json.dumps(good))
    bad["rows"][2] = bad["rows"][2][:-1]
    assert any("same" in p for p in maps.check(bad))
    bad = json.loads(json.dumps(good))
    bad["things"] = [{"type": "chest", "x": 0, "y": 0, "item": "potion"},
                     {"type": "chest", "x": 3, "y": 3, "item": "nothing"},
                     {"type": "elite", "x": 4, "y": 3, "name": "", "encounter": ["dragonfly"]},
                     {"type": "ufo", "x": 1, "y": 1}]
    problems = maps.check(bad)
    assert any("inside wall" in p for p in problems) and any("unknown item" in p for p in problems)
    assert any("encounter" in p for p in problems) and any("needs a type" in p for p in problems)
    walled = json.loads(json.dumps(good))
    walled["rows"][3] = "#.#######"[:1] + "#" * 8 + "#"
    walled["rows"][4] = "#" + "." * 8 + "#"
    walled["things"] = [{"type": "chest", "x": 4, "y": 4, "item": "potion"}]
    assert any("can't be reached" in p for p in maps.check(walled))
    with pytest.raises(E.HearthErrorGroup) as info:
        maps.parse({**good, "start": [0, 0]})
    assert "can't be walked on" in str(list(info.value.leaves())[0])
    with pytest.raises(E.CorruptSaveError):
        maps.parse({"rows": []})
    with pytest.raises(E.SaveVersionError):
        maps.parse({**good, "version": 99})


def test_load_map_errors(tmp_path):
    with pytest.raises(E.StorageError):
        maps.load_map(tmp_path / "missing.json")
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    with pytest.raises(E.CorruptSaveError):
        maps.load_map(tmp_path / "broken.json")


def test_vault_is_in_the_world_and_saves():
    from hearthglyph.realm.save import restore, snapshot
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(7)
    (src, pos), (dst, start) = next(((a, b) for a, b in adv.world.links.items() if a[0] == "ow:0,0"))
    assert dst == "vault" and adv.world.areas["ow:0,0"].map.key(*pos) == "cave"
    knight = next(e for e in adv.world.areas["vault"].entities if e.kind == "elite")
    adv.world.areas["vault"].remove(knight)
    back = restore(snapshot(adv))
    assert not any(e.kind == "elite" for e in back.world.areas["vault"].entities)


def test_walking_into_the_vault(pilot):
    from hearthglyph.realm.ui import Adventure, ExploreScene
    adv = Adventure(7)
    (src, pos), _ = next(((a, b) for a, b in adv.world.links.items() if a[0] == "ow:0,0"))
    adv.party.add("lantern")
    adv.area_key = "ow:0,0"
    for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nxt = (pos.x + d[0], pos.y + d[1])
        if adv.area.map.walkable(*nxt) and adv.area.entity_at(type(pos)(*nxt)) is None:
            adv.pos = type(pos)(*nxt)
            back = {(1, 0): "left", (-1, 0): "right", (0, 1): "up", (0, -1): "down"}[d]
            break
    p = pilot(ExploreScene(adv), size=(100, 30))
    p.press(back).wait(0.5)
    assert adv.area_key == "vault" and "Drowned Vault" in p.screen


# ------------------------------------------------------------------ the editor
def test_editor_paints_places_and_saves(pilot, tmp_path, monkeypatch):
    ed = MapEditor(data=blank_map(12, 6))
    p = pilot(ed, size=(90, 24))
    assert "Untitled" in p.screen
    p.press("b").type("lava").press("enter")
    assert ed.grid.brush == "lava"
    p.press("right", "right", "down", "space")
    assert ed.grid.cells[2][3] == "lava" and "new map *" in p.screen
    p.press("tab", "right", "c").type("potion").press("enter").type("3").press("enter")
    assert any(t["type"] == "chest" and t["item"] == "potion" and t.get("n") == 3 for t in ed.things)
    p.press("right", "m").type("skel").press("enter")
    assert any(t.get("look") == "skeleton" for t in ed.things)
    p.press("right", "t").type("hello|world").press("enter")
    sign = ed.thing_at(ed.grid.x, ed.grid.y, ("sign",))
    assert sign["text"] == "hello\nworld" and ed.grid.cells[ed.grid.y][ed.grid.x] == "sign"
    p.press("ctrl+z")                                  # the sign (tile and text) goes in one undo
    assert ed.thing_at(ed.grid.x, ed.grid.y, ("sign",)) is None and ed.grid.cells[ed.grid.y][ed.grid.x] == "floor"
    p.press("left", "x")
    assert not any(t.get("look") == "skeleton" for t in ed.things)
    monkeypatch.chdir(tmp_path)
    p.press("ctrl+s")
    assert "Save as" in p.screen
    p.press("tab")
    for _ in range(20):
        p.press("backspace")
    p.type("mine.json").press("enter")
    saved = maps.load_map(ed.path)
    assert ed.path.name == "mine.json" and saved["rows"][2][3] == "="
    assert "mine.json *" not in p.screen


def test_editor_refuses_to_save_broken_maps_and_playtests(pilot, tmp_path):
    ed = MapEditor(data=blank_map(10, 6))
    ed.path = tmp_path / "x.json"
    p = pilot(ed, size=(90, 24))
    p.press("tab")
    ed.grid.move_to(0, 0)
    p.press("s")                                       # start inside the wall
    p.wait(0.1)
    assert any("can't be walked on" in x for x in ed.problems) and "✖ the start" in p.screen
    p.press("ctrl+s")
    assert "Not saved" in p.screen and not (tmp_path / "x.json").exists()
    p.press("enter", "ctrl+z")
    p.press("f5").wait(0.5)
    from hearthglyph.realm.ui import ExploreScene
    assert isinstance(p.scene, ExploreScene) and p.scene.adv.area_key == "untitled"
    p.press("escape")
    for _ in range(7):
        p.press("down")
    p.press("enter").wait(0.3)
    assert p.scene is ed


def test_editor_import_and_open_errors(pilot, tmp_path):
    ed = MapEditor(data=blank_map(10, 6))
    p = pilot(ed, size=(100, 30))
    p.press("ctrl+p").type("import ashen deep b1").press("enter")
    assert ed.grid.width == 64 and ed.meta["key"] == "deep1" and any(t["type"] == "chest" for t in ed.things)
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    ed2 = MapEditor(tmp_path / "bad.json")
    p2 = pilot(ed2, size=(90, 24))
    p2.wait(0.1)
    assert "Couldn't open" in p2.screen and ed2.grid.width == 48


def test_cli_opens_the_editor():
    from hearthglyph.__main__ import TARGETS, _scene, build_parser
    args = build_parser().parse_args(["mapedit", str(maps.builtin_path("vault"))])
    scene, title = _scene("mapedit", args)
    assert isinstance(scene, MapEditor) and scene.meta["key"] == "vault" and "mapedit" in TARGETS


def test_editor_places_a_named_foe_and_a_person(pilot):
    ed = MapEditor(data=blank_map(12, 6))
    p = pilot(ed, size=(90, 24))
    p.press("tab", "right", "e").type("Old Bones").press("enter").type("skeleton").press("enter", "enter")
    foe = next(t for t in ed.things if t["type"] == "elite")
    assert foe["name"] == "Old Bones" and foe["encounter"] == ["skeleton", "skeleton"]
    p.press("right", "e").type("Bad").press("enter").type("wisp").press("enter").type("dragonfly").press("enter")
    assert "unknown: dragonfly" in p.screen
    p.press("escape", "right", "n").type("Mira").press("enter").type("Hello.|Mind the water.").press("enter")
    person = next(t for t in ed.things if t["type"] == "npc")
    assert person["lines"] == ["Hello.", "Mind the water."]
    assert maps.check(ed.data()) == []
