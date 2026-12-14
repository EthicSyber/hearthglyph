import random

import pytest

from hearthglyph.realm import Battle, Command, TileMap, auto_command, bsp_dungeon, cave, default_party
from hearthglyph.realm.bestiary import roll_encounter
from hearthglyph.realm.geometry import CARDINALS, Vec
from hearthglyph.realm.rpg import ABSORB, gain_exp, make_hero
from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene
from hearthglyph.realm.world import SH, SW, ashen_deep
from hearthglyph.term import App


def test_fov_blocked_by_walls():
    m = TileMap.from_strings(["#######", "#.....#", "#..#..#", "#.....#", "#######"], {"#": "wall", ".": "floor"})
    vis = m.fov(1, 2, 8)
    assert (2, 2) in vis and (3, 2) in vis       # the wall itself is seen
    assert (5, 2) not in vis                     # but not what's behind it


def test_astar():
    m = TileMap.from_strings(["#####", "#...#", "#.#.#", "#...#", "#####"], {"#": "wall", ".": "floor"})
    p = m.path((1, 1), (3, 3))
    assert len(p) == 4 and p[-1] == (3, 3)


@pytest.mark.parametrize("seed", range(20))
def test_bsp_connected(seed):
    d = bsp_dungeon(64, 26, random.Random(seed))
    reach = d.map.flood(d.start, passable=lambda t: t.walkable or t.has("door"))
    assert all(r.center in reach for r in d.rooms)


def test_cave_single_region():
    m = cave(40, 20, random.Random(1))
    cells = [p for p in m.cells() if m.walkable(*p)]
    assert cells and len(m.flood(cells[0])) == len(cells)


@pytest.mark.parametrize("seed", range(25))
def test_adventure_objectives_reachable(seed):
    w = ashen_deep(seed)
    for key in ("deep1", "deep2"):
        a = w.areas[key]
        start = next(p for (k, p) in w.links if k == key and a.map.key(*p) == "stairs_up")
        reach = a.map.flood(start, passable=lambda t: t.walkable or t.has("door") or t.has("locked"))
        for e in a.entities:
            if e.kind in ("chest", "boss"):
                assert any((e.pos + d) in reach for d in CARDINALS), (key, e.name)
    for a in w.areas.values():
        if a.kind == "overworld":
            reach = a.map.flood(Vec(SW // 2, SH // 2))
            for e in a.entities:
                if e.kind == "chest":
                    assert any((e.pos + d) in reach for d in CARDINALS)


def test_leveling():
    h = make_hero("T", "mage")
    msgs = gain_exp(h, 10_000)
    assert h.level > 5 and any("learned" in m for m in msgs)


def test_absorb_heals():
    party = default_party()
    slime = roll_encounter("meadow", random.Random(0))[0]
    slime.affinities["fire"] = ABSORB
    slime.hp = 1
    b = Battle(party, [slime], random.Random(0))
    wren = party.members[1]
    ev = b.execute(Command("ability", wren, [slime], "ember"))
    assert slime.hp > 1 and any(e.kind == "heal" for e in ev)


def test_battles_resolve():
    for seed in range(10):
        rng = random.Random(seed)
        p = default_party()
        b = Battle(p, roll_encounter("meadow", rng), rng)
        for _ in range(5000):
            if b.over:
                break
            b.tick(0.1)
            h = b.next_ready()
            if h:
                b.execute(auto_command(b, h))
        assert b.outcome in ("victory", "defeat", "fled")


def test_explore_and_battle_scenes_headless():
    adv = Adventure(3)
    ex = ExploreScene(adv)
    app = App(ex, headless=(80, 24))
    app.feed("left", "left", "up")
    out = app.step(frames=2)
    assert "@" in out and "Hearthstead" in out
    mon = next(e for a in adv.world.areas.values() for e in a.entities if e.hostile)
    ex.pending = mon
    app.push(BattleScene(adv, roll_encounter("meadow", random.Random(1)), mon))
    app.feed("tab")
    for _ in range(3000):
        app.step(dt=0.1)
        if app.scene.stage == "result":
            break
    app.step(dt=1.0)
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, (ExploreScene,)) or app.scene.__class__.__name__ == "GameOverScene"
