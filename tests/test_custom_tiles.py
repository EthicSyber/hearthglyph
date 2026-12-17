"""A map's own tiles (drawn with sprites, walkable or not, animated, joined at the edges), and
the edges water, lava and bog get where they meet the land."""
from __future__ import annotations

import json

import pytest

from hearthglyph.realm import mapart, maps
from hearthglyph.realm.editor import MapEditor
from hearthglyph.realm.geometry import Vec
from hearthglyph.realm.tiles import TILES
from hearthglyph.realm.tilemap import TileMap
from hearthglyph.realm.world import Area
from hearthglyph.term import App
from hearthglyph.term.pixels import PixelCanvas

MOSS = {"palette": {"g": "#4a7a3a", "G": "#6a9a4a", "k": "#2a3a1a"}, "fps": 4,
        "frames": [["gGgGgGgG", "GgkgGgGg", "gGgGgkgG", "GgGgGgGg", "gkgGgGgG", "GgGgGgkg", "gGgGkGgG", "GgGgGgGg"],
                   ["GgGgGgGg", "gGgkgGgG", "GgGgGgkg", "gGgGgGgG", "GgkgGgGg", "gGgGgGgk", "GgGgkgGg", "gGgGgGgG"]]}
STATUE = {"palette": {"s": "#c8c0b0"}, "frames": [["...ss...", "..ssss..", "...ss...", "..ssss..",
                                                    "..ssss..", "..ssss..", ".ssssss.", ".ssssss."]]}


def _map(**extra):
    data = {"format": maps.FORMAT, "version": maps.VERSION, "key": "grove", "name": "The Grove", "kind": "dungeon",
            "legend": {"#": "wall", ".": "floor", "m": "moss", "S": "statue", "<": "stairs_up"},
            "rows": ["#######", "#<.mmS#", "#..mm.#", "#######"], "start": [1, 1], "things": [],
            "sprites": {"moss": MOSS},
            "tiles": {"moss": {"sprite": "moss", "name": "Mossy stone", "joins": True},
                      "statue": {"sprite": STATUE, "walkable": False, "glyph": "&", "color": "#c8c0b0"}}}
    data.update(extra)
    return data


def test_a_map_with_its_own_tiles_checks_out_and_loads():
    data = _map()
    assert not [p for p in maps.check(data) if p.startswith("error")]
    area, start = maps.map_to_area(maps.parse(data))
    moss, statue = maps.tile_key("grove", "moss"), maps.tile_key("grove", "statue")
    assert area.map.key(3, 1) == moss and area.map.key(5, 1) == statue
    assert TILES[moss].name == "Mossy stone" and TILES[moss].walkable and TILES[moss].glyph == "░"
    assert not TILES[statue].walkable and not TILES[statue].transparent and TILES[statue].glyph == "&"
    assert TILES[moss].fg == "#4a7a3a"                       # the colour it's mostly drawn in
    back = maps.area_to_map(area, start)
    assert back["tiles"] == data["tiles"] and set(back["legend"].values()) >= {"moss", "statue"}
    again, _ = maps.map_to_area(maps.parse({**back, "sprites": data["sprites"]}))
    assert again.map.tiles == area.map.tiles


@pytest.mark.parametrize("tiles, problem", [
    ({"Moss!": {"sprite": "moss"}}, "lower-case"),
    ({"water": {"sprite": "moss"}}, "the game's own tiles"),
    ({"moss": {}}, 'needs a "sprite"'),
    ({"moss": {"sprite": "moss", "colour": "#ffffff"}}, "unknown field 'colour'"),
    ({"moss": {"sprite": "moss", "glyph": "ab"}}, "one character"),
    ({"moss": {"sprite": "moss", "color": "green"}}, '"color"'),
    ({"moss": {"sprite": "moss", "walkable": "yes"}}, "true or false"),
    ({"moss": {"sprite": "moss", "ground": "lava_lake"}}, '"ground"'),
    ({"moss": {"sprite": {"palette": {}, "frames": [["x"]]}}}, "tile 'moss'"),
    ({"moss": {"sprite": "nowhere.json"}}, "nowhere.json"),
])
def test_bad_tiles_are_explained(tiles, problem, tmp_path):
    data = _map(tiles=tiles, legend={"#": "wall", ".": "floor", "<": "stairs_up"},
                rows=["#####", "#<..#", "#####"], _dir=str(tmp_path))
    errors = [p for p in maps.check(data) if p.startswith("error")]
    assert any(problem in e for e in errors), errors


def test_walls_of_your_own_block_the_way():
    data = _map(rows=["#######", "#<.mmS#", "#SSSSS#", "#.....#", "#######"], things=[
        {"type": "chest", "x": 2, "y": 3, "item": "potion"}])
    probs = maps.check(data)
    assert any("can't be reached" in p for p in probs)
    data["things"][0]["x"], data["things"][0]["y"] = 5, 1
    assert any("is inside statue" in p for p in maps.check(data))


def _paint(area, N, t=0.0, cam=Vec(0, 0)):
    c = PixelCanvas(area.map.width * N, area.map.height * N, "#000000")
    mapart.render(c, area, cam, N, t)
    return c


def test_own_tiles_are_drawn_at_every_size_animated_and_see_through():
    area, _ = maps.map_to_area(maps.parse(_map()))
    for N in mapart.ZOOMS:
        c = _paint(area, N)
        x0, y0 = 4 * N, 2 * N                                  # a moss tile with moss all round it but below
        assert all(c.get(x0 + i, y0) is not None for i in range(N))
        assert c.get(x0 + N // 2, y0 + N // 2) in {"#4a7a3a", "#6a9a4a", "#2a3a1a"} or N < 8
    a, b = _paint(area, 8, 0.0), _paint(area, 8, 0.3)
    assert a.px != b.px                                        # two frames at 4 fps
    floor = maps.TILES and mapart.ground("floor", 8, 5, 1, 0.0)
    c = _paint(area, 8)
    assert c.get(5 * 8, 1 * 8) == floor[0]                     # the statue's clear corner shows the floor


def test_joining_tiles_and_water_get_edges():
    area, _ = maps.map_to_area(maps.parse(_map()))
    c = _paint(area, 8)
    edge = c.get(3 * 8 + 3, 1 * 8)                             # moss's top edge, against the wall
    inside = mapart.ground(maps.tile_key("grove", "moss"), 8, 3, 1, 0.0)[0 * 8 + 3]
    assert edge != inside and edge < "#40"                     # darker than the moss itself
    m = TileMap(6, 5, "grass")
    for x in range(1, 5):
        for y in range(1, 4):
            m.tiles[y * 6 + x] = "water"
    lake = Area("lake", "Lake", m, kind="overworld")
    c = _paint(lake, 8)
    shore = {c.get(1 * 8 + 4, 1 * 8), c.get(1 * 8, 2 * 8 + 4)}
    assert shore <= set(mapart.JOINS["water"][1])              # foam along the shore
    mid = c.get(2 * 8 + 4, 2 * 8 + 4)
    assert mid not in mapart.JOINS["water"][1]
    m.tiles[1 * 6 + 1] = "lava"
    c = _paint(Area("lake", "Lake", m, kind="overworld"), 8)
    assert c.get(1 * 8 + 4, 1 * 8) == mapart.JOINS["lava"][1][0]   # a crust where lava meets grass


def test_lava_drifts_and_bubbles():
    frames = {tuple(mapart.ground("lava", 8, 3, 3, t / 4)) for t in range(40)}
    assert len(frames) > 30
    colours = {c for f in frames for c in f}
    assert {"#3a1206", "#ffd860"} & colours


def test_the_editor_makes_tiles_and_saves_them(tmp_path):
    ed = MapEditor()
    app = App(ed, headless=(100, 30))
    app.step()
    ed.sprites = {"moss": MOSS}
    key = ed.add_tile("Mossy stone", "moss")
    assert key == maps.tile_key("untitled", "mossy_stone") and ed.grid.brush == key
    ed.grid.set(3, 3, key)
    out = ed.data()
    assert out["tiles"] == {"mossy_stone": {"sprite": "moss", "walkable": True}}
    assert "mossy_stone" in out["legend"].values()
    assert not [p for p in maps.check(out) if p.startswith("error")]
    ed.tile_joins()
    assert ed.data()["tiles"]["mossy_stone"]["joins"] is True
    path = tmp_path / "grove.json"
    path.write_text(maps.dumps(out), "utf-8")
    again = MapEditor(path)
    assert again.grid.cells[3][3] == maps.tile_key("untitled", "mossy_stone")
    assert json.loads(path.read_text("utf-8"))["tiles"]
    ed.grid.history.undo()                                     # the edges
    ed.grid.history.undo()                                     # the painting
    ed.grid.history.undo()                                     # the tile itself
    assert ed.tiles == {}


def test_the_brush_list_starts_with_the_maps_own_tiles(monkeypatch):
    from hearthglyph.realm import editor
    got = []
    monkeypatch.setattr(editor, "open_palette", lambda app, cmds, **kw: got.extend(cmds))
    ed = MapEditor(data=_map())
    App(ed, headless=(100, 30)).step()
    ed.choose_brush()
    names = [c.label for c in got]
    assert names[0] == "░ Mossy stone" and names[1].endswith("Statue")
    assert names[-1] == "A new tile from a sprite…"
    assert sum("Mossy stone" in n for n in names) == 1
