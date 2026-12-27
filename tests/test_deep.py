"""Lady Talos: The Northern Deep, the metroidvania."""
import copy
import json

from hearthglyph.engine.vania import Controls, Vania, check_world, load_world, route
from hearthglyph.games import deep_art
from hearthglyph.games.deep import HOW, TITLES, WORLD, DeepScene, world
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas


def test_the_deep_is_sound_and_can_be_finished():
    w = world()
    assert len(w.rooms) == 26 and sum(r.size[0] * r.size[1] for r in w.rooms.values()) == 31
    assert {r.area for r in w.rooms.values()} == {"halls", "vaults", "throne"}
    assert check_world(w) == []
    way = route(w)
    assert way["missing"] == [] and set(way["rooms"]) == set(w.rooms)
    assert way["order"] == ["map", "dash", "climb", "light", "edge", "double", "shield", "core"]
    assert set(TITLES) == set(HOW) == set(way["order"])
    assert w.final == "crown" and sum(t.kind == "boss" for r in w.rooms.values() for t in r.things) == 4


def test_each_power_opens_the_way_somewhere():
    data = json.loads(WORLD.read_text("utf-8"))
    for power, place in (("dash", "cistern"), ("climb", "sluice"), ("edge", "approach"), ("double", "gauntlet"),
                         ("core", "throne")):
        d = copy.deepcopy(data)
        for r in d["rooms"].values():
            r["things"] = [t for t in r["things"] if t.get("power") != power]
        assert place not in route(load_world(d))["rooms"], power


def test_every_picture_is_drawn_in_its_colours():
    pal = deep_art.palette()
    for state in ("stand", "run", "jump", "fall", "cling", "dash", "strike", "shield", "hurt"):
        for frame in (0, 1):
            rows, colours = deep_art.hero(state, frame)
            assert len(rows) == 30 and all(k == "." or k in colours for row in rows for k in row)
    assert deep_art.hero("run", 0) != deep_art.hero("run", 1)                 # her legs move
    for f in world().foes.values():
        rows, _ = deep_art.foe(f.art)
        assert rows and all(k == "." or k in pal for row in rows for k in row), f.key
    for power in TITLES:
        assert deep_art.thing("power", power)
    assert deep_art.thing("heart") and deep_art.thing("shrine") and deep_art.thing("foe") is None
    for area in ("halls", "vaults", "throne"):
        for w, h in ((0, 0), (3, 2), (120, 60)):
            deep_art.backdrop(PixelCanvas(w, h), 2.0, area)


def test_every_room_draws(tmp_path):
    scene = DeepScene(folder=tmp_path, music=False, mode="quadrant")
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    g = scene.game
    for room in g.world.rooms.values():
        g._enter(room, room.width / 2, room.height - 2.0)
        app.step(dt=0.05)
    g.powers.append("light")
    g._enter(g.world.rooms["reliquary"], 10.0, 16.0)
    app.step(dt=0.05)
    app.feed(Key("tab"))
    app.step(dt=0.05)
    assert scene.showing_map
    App(scene, headless=(50, 16)).step(dt=0.05)


def test_the_first_steps_and_the_first_great_foe(tmp_path):
    g = Vania(world())
    events = []
    for _ in range(200):                                   # run right from the start, into the gallery
        g.step(0.02, Controls(right=True))
        events += g.events
    assert ("shrine",) in events and g.room.key == "gallery"
    g._enter(g.world.rooms["warden"], 6.0, 16.0)
    warden = g.foes[0]
    assert warden.boss and g.solid(24.5, 7.5)               # the dash waits behind its walls
    for _ in range(warden.hp):
        warden.hp -= 1
    g._kill(warden)
    assert not g.solid(24.5, 7.5) and not g.won             # not the end: the Crown is
    crown = Vania(world())
    crown._enter(crown.world.rooms["throne"], 10.0, 16.0)
    c = crown.foes[0]
    c.hp = 0
    crown._kill(c)
    assert crown.won


def test_a_power_says_how_to_use_it(tmp_path):
    scene = DeepScene(folder=tmp_path, music=False)
    assert "Under the moor" in scene.flash                  # a new game says what's happening
    App(scene, headless=(100, 30)).step(dt=0)
    scene._react(("power", "dash"))
    assert "void-dash" in scene.flash and "c dashes" in scene.flash


def test_the_chasm_says_it_needs_the_dash():
    w = world()
    power, words = w.rooms["chasm"].hint
    assert power == "dash" and "Warden" in words
    assert route(w)["order"][:2] == ["map", "dash"]   # the Warden, and the dash, come before the chasm's far side


def test_the_chapel_heart_says_it_needs_a_second_jump():
    w = world()
    assert w.rooms["chapel"].hint[0] == "double"
