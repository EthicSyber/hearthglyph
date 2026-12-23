import math

import pytest

from hearthglyph.bench.rts_ui import ZOOMS, RtsScene
from hearthglyph.bench.rtslooks import (ART, DIE_SECONDS, LOOKS, SHAPES, SHOT_LOOKS, STATES, Effects, Layer, Look, art,
                                        building_sprite, look_for, shot_pixels, sprite)
from hearthglyph.engine.mission import TOWERS
from hearthglyph.engine.rts import KINDS, UnitKind
from hearthglyph.term import App, Key, Mouse, Surface
from hearthglyph.term.buffer import Buffer

BLUE = "#5aa8ff"


def test_every_shape_is_drawn_at_both_sizes():
    for shape in SHAPES:
        if shape in ("building", "tower"):
            continue
        for size in ((8, 4), (12, 6)):
            drawn = ART[shape][size]
            assert "idle" in drawn
            for frames in drawn.values():
                for rows in frames:
                    assert len(rows) == size[1] and all(len(r) == size[0] for r in rows), (shape, size)
                    assert set("".join(rows)) <= set(".TBtLWDGFw"), shape
    assert art("tank", "move", 1, (16, 8)) and len(art("tank", "move", 1, (16, 8))) == 8   # scaled
    assert art("digger", "attack", 0, (8, 4)) == ART["digger"][8, 4]["idle"][0]          # none: idle


def test_sprites():
    tank = look_for(KINDS["tank"])
    east = sprite(tank, "idle", 0, 0.0, (12, 6), BLUE)
    west = sprite(tank, "idle", 0, math.pi, (12, 6), BLUE)
    assert len(east) == 6 and len(east[0]) == 12 and west[2] == east[2][::-1]
    assert BLUE in east[2] and east[0][0] is None
    fire = sprite(tank, "attack", 0, 0.0, (12, 6), BLUE)
    assert tank.flash in fire[2] and tank.flash not in east[2]
    moving = {sprite(tank, "move", f, 0.0, (12, 6), BLUE) for f in (0, 1)}
    assert len(moving) == 2
    gone = sprite(tank, "die", 0, 0.0, (12, 6), BLUE, 0.9)
    assert all(c is None for c in gone[0]) and BLUE not in sum(gone, ())
    with pytest.raises(ValueError):
        sprite(tank, "dance", 0, 0.0, (8, 4), BLUE)
    with pytest.raises(ValueError):
        Look("dragon")
    harvester = sprite(look_for(KINDS["harvester"]), "idle", 0, 0.0, (8, 4), "#ff5a4a")
    assert "#c8a040" in sum(harvester, ()) and "#ff5a4a" in sum(harvester, ())        # its body, the side's mark


def test_looks_for_every_kind():
    assert set(LOOKS) <= set(KINDS)
    for k in KINDS.values():
        assert look_for(k).shape in SHAPES
    assert look_for(KINDS["turret"]).shape == "tower" and look_for(KINDS["yard"]).shape == "building"
    assert look_for(KINDS["spire"]).shape == "building"
    assert look_for(UnitKind("raft", "r", moves="water")).shape == "boat"
    assert look_for(UnitKind("quick", "q", speed=5.0)).shape == "runner"
    assert look_for(UnitKind("bowman", "b", weapon="arrow")).shape == "archer"
    assert look_for(TOWERS["cannon"]).shape == "tower"
    yard = building_sprite("yard", (8, 4), (3, 2), BLUE)
    assert len(yard) == 8 and len(yard[0]) == 24


def test_layer_and_shots():
    layer = Layer()
    layer.add(((BLUE, None), (None, "#ffffff")), 0, 0)
    layer.add((("#ff0000",),), 1, 0)
    assert layer.cells == {(0, 0): [BLUE, "#ff0000", None, "#ffffff"]}
    s = Surface(Buffer(4, 2))
    assert layer.draw(s, (1, 0), (0, 0, 4, 2), lambda x, y: "#000000") == 1
    assert s.buffer.get(1, 0)[0] not in (" ", "")
    for weapon in SHOT_LOOKS:
        got = shot_pixels(weapon, 1.0, 0.0)
        assert got[0] == (0, 0, SHOT_LOOKS[weapon].head)
        assert all(dx <= 1 for dx, _, _ in got)                                       # the trail's behind
    assert len(shot_pixels("bolt", 0, 1)) == 4 and len(shot_pixels("shell", 1, 0)) == 6


def test_effects():
    fx = Effects(tile=(4, 2))
    assert fx.at(3, 2) == (12, 4)
    fx.fired(3, 2, "arrow")
    fx.landed(3, 2, "shell", big=True)
    fx.died(3, 2, machine=True)
    fx.died(5, 2, machine=False)
    fx.struck(10, 5, 3.5)
    fx.update(0.05)
    s = Surface(Buffer(80, 20))
    assert fx.draw(s, (0, 0)) > 0
    for _ in range(100):
        fx.update(0.1)
    assert fx.draw(Surface(Buffer(80, 20)), (0, 0)) == 0                                       # all gone


def test_the_lab_zooms_in():
    scene = RtsScene(level=0)
    app = App(scene, headless=(110, 32))
    app.step(dt=0)
    assert ZOOMS == (1, 2, 3) and scene.zoom == 1 and scene.tile() == (2, 1)
    wide = scene.view_tiles()
    app.feed(Key.parse("="))
    app.step(dt=0)
    assert scene.zoom == 2 and scene.tile() == (4, 2) and scene.message.startswith("Zoom 2×")
    assert scene.view_tiles() == (wide[0] // 2, wide[1] // 2)
    app.feed(Key.parse("="))
    app.feed(Key.parse("="))
    app.step(dt=0)
    assert scene.zoom == 3
    f = scene.field
    soldier = next(u for u in f.units if u.kind.name == "soldier" and u.team == 1)
    scene.look_at(soldier.at)
    app.step(dt=0)
    text = app.screen.front.text()
    assert any(ch in text for ch in "▘▝▖▗▚▞▙▛▜▟▌▐")                              # sprites in quadrant pixels
    x, y = (int((soldier.x - scene.cam[0]) * 6), int((soldier.y - scene.cam[1]) * 3) + 1)
    assert scene.to_world(x, y) == (int(soldier.x) + 0.5, int(soldier.y) + 0.5)
    app.feed(Mouse(x, y, "left", "press"))
    app.feed(Mouse(x, y, "left", "release"))
    app.step(dt=0)
    assert soldier in scene.sel
    app.step(dt=0)
    assert "▛" in app.screen.front.text()                                              # shown chosen
    enemy = f.add("soldier", 2, int(soldier.x) + 2, int(soldier.y))
    enemy.hp = 1
    for _ in range(90):
        app.step(dt=1 / 30)
        if not enemy.alive:
            break
    assert not enemy.alive and scene.dying and scene.dying[-1][3].name == "soldier"
    app.step(dt=1 / 30)
    assert scene.fx.particles.count > 0
    for k in "---":
        app.feed(Key.parse(k))
    app.step(dt=0)
    assert scene.zoom == 1 and scene.tile() == (2, 1)
    assert DIE_SECONDS > 0 and set(STATES) == {"idle", "move", "attack", "die"}
