"""Tests for __TITLE__: the world is sound and can be finished, each power opens something, every
picture is there, and the first steps and the last fight play."""
import copy
import json

from backdrop import mine
from game import WORLD, Game, check, pictures, world

from hearthglyph.engine.vania import Controls, Vania, load_world, route
from hearthglyph.term import App
from hearthglyph.term.pixels import PixelCanvas


def test_the_world_reads_and_can_be_finished():
    assert check() == []
    assert route(world())["order"] == ["double", "climb"]       # the boots, then the picks


def test_each_power_opens_something():
    data = json.loads(WORLD.read_text("utf-8"))
    for power in ("double", "climb"):
        without = copy.deepcopy(data)
        for room in without["rooms"].values():
            room["things"] = [t for t in room["things"] if t.get("power") != power]
        way = route(load_world(without))
        assert "hall" not in way["rooms"], power                 # no way up to the wyrm without it


def test_every_picture_uses_its_own_colours():
    for name, frames in pictures().items():
        for rows, palette in frames:
            assert rows, name
            assert all(k == "." or k in palette for row in rows for k in row), name


def test_the_backdrop_draws_at_any_size():
    for area in ("upper", "lower", ""):
        for w, h in ((0, 0), (1, 1), (30, 10), (200, 90)):
            mine(PixelCanvas(w, h), 2.5, area)


def test_every_room_draws(tmp_path):
    scene = Game(folder=tmp_path, music=False)
    app = App(scene, headless=(100, 30))
    for room in scene.world.rooms.values():
        scene.game._enter(room, 5.0, 10.0)
        app.step(dt=0.05)
        assert scene.world.areas[room.area] in app.snapshot()   # the place's name along the top


def test_the_first_steps_and_the_last_fight():
    g = Vania(world())
    events = []
    for _ in range(200):                                         # run right from the lamp, into the gallery
        g.step(0.02, Controls(right=True))
        events += g.events
    assert ("shrine",) in events and g.room.key == "gallery"
    g._enter(g.world.rooms["hall"], 5.0, 12.0)
    wyrm = g.foes[0]
    assert wyrm.boss and not g.won
    wyrm.hp = 0
    g._kill(wyrm)
    assert g.won                                                 # the wyrm's fall ends it
