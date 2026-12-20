"""Tests for __TITLE__: run them with pytest."""
from hearthglyph.engine.paths import DijkstraMap
from hearthglyph.term import App, Key

from game import game, scene


def test_the_files_load():
    g = game()
    assert g.kinds and g.forge.bases and "chest" in g.tables
    assert any(k.boss for k in g.kinds), "the last floor needs a boss to guard the prize"
    for k in g.kinds:
        assert not k.loot or k.loot in g.tables, f"{k.name} drops from a table that isn't there"


def test_every_floor_can_be_crossed():
    run = game().run(1)
    for _ in range(game().depth - 1):
        f = run.floor
        assert DijkstraMap(f.grid, [f.up]).at(*f.down) < float("inf")
        run.hero.at = f.down
        run.act("down")
    assert run.depth == game().depth and any(a.kind.boss for a in run.floor.actors)


def test_you_set_out_ready():
    run = game().run(2)
    assert run.hero.pack and "weapon" in run.hero.worn


def test_it_plays():
    s = scene(3)
    app = App(s, headless=(100, 30))
    for key in ("right", "down", "left", "up", ".", "i", "i"):
        app.feed(Key(key))
    app.step(dt=0)
    assert s.run.turn >= 1 and game().name in app.screen.front.text()
