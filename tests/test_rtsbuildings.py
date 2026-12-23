import math

from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.bench.rtslooks import ART, BUILDING_ART, SHADOW, building_sprite, look_for, sprite
from hearthglyph.engine.mission import TOWERS
from hearthglyph.engine.rts import KINDS
from hearthglyph.term import App, Key

BLUE = "#5aa8ff"
PLATE = "#8a94a6"


def test_every_building_has_its_own_drawing():
    kinds = {**KINDS, **TOWERS}
    assert {name for name, k in kinds.items() if k.building} <= set(BUILDING_ART)
    for name, rows in BUILDING_ART.items():
        k = kinds[name]
        assert len(rows) == 8 * k.size[1] and all(len(r) == 16 * k.size[0] for r in rows), name
        assert set("".join(rows)) <= set(".OAaHTtVGgKkWwYRUuS"), name
        assert "T" in "".join(rows), name                                          # the side's colour on it
    assert "Y" in "".join(BUILDING_ART["shipyard"]) and "U" in "".join(BUILDING_ART["shipyard"])  # crane, water
    assert len({rows for rows in BUILDING_ART.values()}) == len(BUILDING_ART)       # no two the same


def test_building_sprites_at_every_zoom():
    for z in (1, 2, 3, 4):
        plant = building_sprite("plant", (4 * z, 2 * z), (2, 2), BLUE)
        assert len(plant) == 4 * z and len(plant[0]) == 8 * z
    big = building_sprite("plant", (16, 8), (2, 2), BLUE)
    assert "#62d8f8" in sum(big, ()) and BLUE in sum(big, ()) and SHADOW in big[-1]
    chosen = building_sprite("plant", (16, 8), (2, 2), BLUE, chosen=True)
    assert chosen != big and PLATE not in sum(chosen, ())                          # lit plates
    odd = building_sprite("plant", (16, 8), (3, 2), BLUE)                           # drawn 2×2, stood on 3×2
    assert len(odd[0]) == 48 and len(odd) == 16
    plain = building_sprite("silo", (16, 8), (2, 2), BLUE)                          # one with no drawing
    assert len(plain) == 16 and BLUE in sum(plain, ()) and "#62d8f8" in sum(plain, ())


def test_turrets_turn_and_buildings_burn():
    east = building_sprite("turret", (16, 8), (1, 1), BLUE, turret=True)
    west = building_sprite("turret", (16, 8), (1, 1), BLUE, turret=True, facing=math.pi)
    assert west == tuple(tuple(r[::-1]) for r in east)
    assert building_sprite("laser", (16, 8), (1, 1), BLUE, turret=True) == east     # a new gun looks a turret
    whole = building_sprite("factory", (16, 8), (3, 2), BLUE)
    scorched = building_sprite("factory", (16, 8), (3, 2), BLUE, hurt=0.6)
    burning = building_sprite("factory", (16, 8), (3, 2), BLUE, hurt=0.9)
    flicker = building_sprite("factory", (16, 8), (3, 2), BLUE, hurt=0.9, frame=1)
    assert PLATE in sum(whole, ()) and PLATE not in sum(scorched, ())             # grimed over
    assert "#2a2420" in sum(scorched, ()) and "#ff7030" not in sum(scorched, ())
    assert "#ff7030" in sum(burning, ()) and burning != flicker
    assert BLUE in sum(burning, ()) and "#62d8f8" in sum(burning, ())              # its lights still on


def test_siege_tank_and_glass_harvester():
    rows = "".join(ART["tank"]["e"])
    assert "GGGGg" in rows                                                         # the long barrel
    harvester = "".join(ART["digger"]["e"])
    assert "Y" in harvester and "W" in harvester                                    # ore in the glass, the drill's tip
    full = sprite(look_for(KINDS["harvester"]), "idle", 0, 0.0, (16, 8), BLUE)
    assert "#e8b830" in sum(full, ())


def test_the_lab_shows_a_burning_base():
    scene = RtsScene(level=0)
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    for _ in range(3):
        app.feed(Key.parse("="))
    app.step(dt=0)
    f = scene.field
    yard = next(u for u in f.units if u.kind.name == "yard" and u.team == 1)
    yard.hp = yard.kind.hp // 10
    scene.look_at(yard.at)
    app.step(dt=1 / 30)
    one = app.screen.front.text()
    for _ in range(6):
        app.step(dt=1 / 30)
    assert scene.zoom == 4 and yard.alive
    assert any(ch in one for ch in "▘▝▖▗▚▞▙▛▜▟▌▐")
