"""Light: sources, falloff, flicker, spotlights, beams, shadows and shading a canvas; and light
in the realm (what glows, seeing by light in the dark, lights in map files and the editor)."""
from __future__ import annotations

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.term.light import FALLOFFS, Light, LightMap, shadowcast
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.pixels import PixelCanvas


# ------------------------------------------------------------------------------ the toolkit
def test_light_falls_off_with_distance_and_adds_up():
    lm = LightMap(20, 9, ambient=0.0)
    lm.add(Light(5, 4, radius=6, color="#ffffff"))
    levels = [lm.level(x, 4) for x in range(5, 12)]
    assert levels[0] == pytest.approx(1.0) and all(a > b for a, b in zip(levels, levels[1:5]))
    assert lm.level(11, 4) == 0 and lm.level(15, 4) == 0
    lm.add(Light(7, 4, radius=6, color="#ffffff"))
    assert lm.level(6, 4) > 1                                   # two lights are brighter than one
    assert lm.at(-1, 0) == (0.0, 0.0, 0.0) and lm.level(99, 99) == 0
    for name, f in FALLOFFS.items():
        assert f(0) == pytest.approx(1) and abs(f(1)) < 1e-9, name


def test_colour_and_ambient():
    lm = LightMap(5, 5, ambient="#202838")
    r, g, b = lm.at(0, 0)
    assert b > r
    lm.add(Light(2, 2, 3, "#ff0000"))
    r, g, b = lm.at(2, 2)
    assert r > 1 and g < 0.2
    assert lm.apply("#808080", (1, 1, 1)) == "#808080"
    assert lm.apply("#808080", (0, 0, 0)) == "#000000"
    assert lm.apply("#808080", (2, 2, 2)) > "#c00000"          # over-bright glows
    lm.clear(1.0)
    assert lm.at(2, 2) == (1, 1, 1) and not lm.touched


def test_flicker_and_pulse_change_it_over_time():
    lt = Light(0, 0, 5, flicker=0.8)
    values = {round(lt.strength(t / 20), 3) for t in range(40)}
    assert len(values) > 10 and max(values) <= 1.0 and min(values) >= 0.55
    pulse = Light(0, 0, 5, pulse=1.0, speed=1)
    vs = [pulse.strength(t / 40) for t in range(40)]
    assert min(vs) < 0.05 and max(vs) > 0.95
    set_reduce_motion(True)
    gentle = [lt.strength(t / 20) for t in range(40)]
    jumps = max(abs(a - b) for a, b in zip(gentle, gentle[1:]))
    assert jumps < 0.05                                         # breathes slowly instead of flickering


def test_spotlights_only_light_their_cone():
    lm = LightMap(21, 21)
    lm.add(Light(10, 10, radius=9, cone=(90, 40)))              # pointing down
    assert lm.level(10, 15) > 0.3 and lm.level(10, 5) == 0 and lm.level(15, 10) == 0
    assert lm.level(11, 16) > 0                                 # a little to the side, still in the beam


def test_beams_of_light():
    lm = LightMap(30, 30)
    lm.add_ray(0, 0, angle=45, length=25, width=3, color="#ffffff", intensity=1)
    assert lm.level(8, 8) > 0.4 and lm.level(15, 15) < lm.level(5, 5)       # fades along it
    assert lm.level(15, 0) == 0 and lm.level(0, 20) == 0                     # nothing off to the sides


def test_walls_cast_shadows():
    wall = {(10, y) for y in range(20) if y != 10}
    opaque = lambda x, y: (x, y) in wall                         # noqa: E731
    lm = LightMap(30, 20)
    lm.add(Light(5, 10, radius=9, color="#ffffff"), opaque=opaque, key="walls")
    assert lm.level(10, 4) > 0                                   # the wall itself is lit
    assert lm.level(12, 4) == 0                                  # behind it is dark
    assert lm.level(12, 10) > 0                                  # through the doorway, some light
    seen = shadowcast(5, 10, 9, opaque, 30, 20)
    assert (12, 10) in seen and (12, 4) not in seen
    assert lm._shadows                                           # worked out once, kept
    before = len(lm._shadows)
    lm.add(Light(5, 10, radius=9, color="#ffffff"), opaque=opaque, key="walls")
    assert len(lm._shadows) == before


def test_shading_a_canvas_smoothly_and_leaving_some_pixels_alone():
    lm = LightMap(10, 4, ambient=0.0)
    lm.add(Light(1, 1, radius=6, color="#ffffff"))
    c = PixelCanvas(40, 16, "#808080")
    c.set(0, 0, "#ff6a2a")
    c.set(39, 15, None)
    lm.shade(c, cell=4, emissive={"#ff6a2a"})
    assert c.get(0, 0) == "#ff6a2a" and c.get(39, 15) is None            # glowing and empty pixels kept
    row = [c.get(x, 6) for x in range(4, 36, 4)]
    assert row[0] > row[-1]                                     # darker further away…
    neighbours = [c.get(x, 6) for x in range(8, 14)]
    assert len(set(neighbours)) > 2                              # …and smoothly, not tile by tile
    day = LightMap(10, 4, ambient=1.0)
    c2 = PixelCanvas(40, 16, "#808080")
    day.shade(c2, cell=4)
    assert set(c2.px) == {"#808080"}                             # daylight with no lights changes nothing
    only = PixelCanvas(40, 16, "#808080")
    lm.shade(only, cell=4, only=lambda x, y: x < 2)
    assert only.get(30, 6) == "#808080" and only.get(2, 6) != "#808080"


def test_bad_lights_are_refused():
    with pytest.raises(HearthValueError):
        Light(0, 0, radius=0)
    with pytest.raises(HearthValueError):
        Light(0, 0, falloff="sharp")
    with pytest.raises(HearthValueError):
        Light(0, 0, color="orange")


# ------------------------------------------------------------------------------ the realm
def test_what_glows_in_the_realm():
    from hearthglyph.realm.lighting import EMISSIVE, TILE_LIGHTS, ambient, tile_lights
    from hearthglyph.realm.world import ashen_deep
    w = ashen_deep(7)
    mine, town = w.areas["mine"], w.areas["ow:1,1"]
    assert ambient(mine) == 0 and ambient(town) == 1
    lights = tile_lights(mine)
    kinds = {mine.map.key(int(lt.x), int(lt.y)) for lt in lights}
    assert {"brazier", "lava", "ember_vent"} <= kinds <= set(TILE_LIGHTS)
    assert tile_lights(mine) is lights                            # worked out once per area
    assert "#fff0b0" in EMISSIVE


def test_lit_rooms_can_be_seen_from_the_dark():
    from hearthglyph.realm.geometry import Vec
    from hearthglyph.realm.ui import Adventure, ExploreScene
    from hearthglyph.term import App
    adv = Adventure(7)
    adv.area_key = "mine"
    adv.pos = Vec(8, 3)
    ex = ExploreScene(adv)
    app = App(ex, headless=(100, 30))
    app.step()
    own = adv.area.map.fov(8, 3, adv.light)
    assert own <= ex.visible
    assert Vec(6, 1) in ex.visible and Vec(11, 1) in ex.visible    # the braziers, lit, across the room
    al = ex.light_for()
    assert al.map.level(6, 1) > al.map.level(1, 3)                 # the brazier's corner is brighter
    # the waystation's warm light reaches the pixels too
    ex.zoom = 8
    app.step()
    assert al.map.touched


def test_daylight_is_left_alone_but_fires_warm_their_tiles():
    from hearthglyph.realm.ui import Adventure, ExploreScene
    from hearthglyph.term import App
    adv = Adventure(7)
    adv.area_key = "ow:1,1"
    ex = ExploreScene(adv)
    app = App(ex, headless=(100, 30))
    app.step()
    al = ex.light_for()
    m = adv.area.map
    fire = next((x, y) for y in range(m.height) for x in range(m.width) if m.key(x, y) == "campfire")
    assert al.map.level(*fire) > 1.0 and al.map.level(1, 1) == pytest.approx(1.0)
    assert ex.visible is None


def test_things_in_map_files_can_give_off_light(tmp_path):
    from hearthglyph.realm import maps
    data = {"format": maps.FORMAT, "version": maps.VERSION, "key": "lit", "name": "Lit", "kind": "dungeon",
            "dark": True, "tier": "deep1", "legend": {"#": "wall", ".": "floor"},
            "rows": ["#######", "#.....#", "#.....#", "#######"], "start": [1, 1],
            "things": [{"type": "chest", "x": 4, "y": 2, "item": "potion", "light": {"radius": 3, "color": "#66ccff"}},
                       {"type": "npc", "x": 2, "y": 2, "name": "Glow", "light": True}]}
    assert not [p for p in maps.check(data) if p.startswith("error:")]
    area, _ = maps.map_to_area(data)
    chest = next(e for e in area.entities if e.kind == "chest")
    assert chest.data["light"] == {"radius": 3, "color": "#66ccff", "intensity": 1.0, "flicker": 0.3}
    things = maps.area_to_map(area)["things"]
    assert all("light" in t for t in things)
    from hearthglyph.realm.lighting import AreaLight
    al = AreaLight(area)
    al.update(0, None, 3)
    r, g, b = al.map.at(4, 2)
    assert b > r and al.map.level(2, 2) > 0.5


@pytest.mark.parametrize("light, words", [
    ({"radius": 99}, "radius"), ({"color": "blue"}, "colour"), ({"glow": 1}, "unknown 'glow'"),
    ("bright", "isn't true"), ({"flicker": True}, "flicker"),
])
def test_bad_lights_in_map_files(light, words):
    from hearthglyph.realm import maps
    data = {"format": maps.FORMAT, "version": maps.VERSION, "key": "x", "name": "X", "kind": "dungeon",
            "tier": "deep1", "legend": {"#": "wall", ".": "floor"}, "rows": ["###", "#.#", "###"], "start": [1, 1],
            "things": [{"type": "npc", "x": 1, "y": 1, "name": "A", "light": light}]}
    assert any(p.startswith("error:") and words in p for p in maps.check(data))


def test_the_editor_lights_things(tmp_path):
    from hearthglyph.realm.editor import MapEditor, _describe
    from hearthglyph.term import App
    from tests.test_mine import _small_map
    ed = MapEditor(tmp_path / "m.json")
    app = App(ed, headless=(110, 32))
    app.step()
    ed._use(_small_map())
    ed.mode = "things"
    ed.grid.x, ed.grid.y = 3, 2
    ed.thing_light()
    app.feed(*"5 ffcc66", "enter")
    app.step()
    t = ed.thing_at(3, 2)
    assert t["light"] == {"radius": 5, "color": "#ffcc66"} and _describe(t).endswith("· lit")
    ed.thing_light()
    for _ in range(12):
        app.feed("backspace")
    app.feed("enter")
    app.step()
    assert "light" not in ed.thing_at(3, 2)
    ed.grid.x = 1
    ed.thing_light()
    assert "Put the cursor on a thing" in app.step()


def test_the_sample_cellar_is_dark_and_lamp_lit(tmp_path):
    import json
    from hearthglyph.realm.adventure import write_sample
    write_sample(tmp_path / "adv")
    cellar = json.loads((tmp_path / "adv" / "cellar.json").read_text("utf-8"))   # it needs its adventure's rats
    lamp = next(t for t in cellar["things"] if t["type"] == "prop")
    assert cellar["dark"] and lamp["light"]["radius"] == 5
