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
    assert "▀" in out and "Hearthstead" in out           # the pixel-art map
    app.feed("v")
    assert "@" in app.step()                              # the classic map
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


# --- the reworked realm: art, tiles, quests, named foes ----------------------------------------
def test_every_sprite_is_well_formed():
    from hearthglyph.realm.art import LARGE, SPRITES, palette
    from hearthglyph.realm.bestiary import BESTIARY
    for large, table in ((False, SPRITES), (True, LARGE)):
        for key, frames in table.items():
            width = len(frames[0][0])
            pal = palette(key, large)
            for f in frames:
                assert len(f) == len(frames[0]), key
                assert all(len(row) == width for row in f), key
                assert all(ch == "." or ch in pal for row in f for ch in row), key
    for key, t in BESTIARY.items():
        assert t.sprite in SPRITES, key
    assert {"dragon", "abomination", "shade", "wraith", "kindle", "wren", "alien", "tobin", "aldric"} <= set(SPRITES)


def test_tiles_vary_but_are_stable():
    from hearthglyph.realm.tiles import TILES
    grass = TILES["grass"]
    looks = {grass.look(x, y)[0] for x in range(20) for y in range(10)}
    assert len(looks) > 2                                    # not one repeated character
    assert grass.look(3, 4, 0.0) == grass.look(3, 4, 9.0)    # grass doesn't animate
    water = TILES["water"]
    assert len({water.look(5, 5, t / 4)[0] for t in range(20)}) > 1   # water does


def test_kindle_leads_the_party():
    p = default_party()
    assert p.members[0].name == "Kindle" and p.members[0].sprite == "kindle"


def test_quest_givers_and_targets_exist():
    from hearthglyph.realm.bestiary import ENCOUNTERS
    from hearthglyph.realm.quests import QUESTS
    w = ashen_deep(7)
    people = {e.data.get("quest"): e for a in w.areas.values() for e in a.entities if e.kind == "npc"}
    elites = {e.name for a in w.areas.values() for e in a.entities if e.kind == "elite"}
    in_tables = {k for table in ENCOUNTERS.values() for _, group in table for k in group}
    for key, q in QUESTS.items():
        assert key in people and people[key].name == q.giver, key
        if q.goal[0] == "defeat":
            assert q.goal[1] in in_tables, key
        elif q.goal[0] == "slay":
            assert q.goal[1] in elites, key


def test_quest_flow():
    from hearthglyph.realm.quests import QuestLog
    log, party = QuestLog(), default_party()
    log.record_battle(["slime"] * 5)                         # before accepting: doesn't count
    log.accept("slimes")
    assert log.progress("slimes") == (0, 4)
    msgs = log.record_battle(["slime", "slime", "goblin"], party=party)
    assert any("2/4" in m for m in msgs) and log.status("slimes") == "active"
    log.record_battle(["slime", "slime"], party=party)
    assert log.status("slimes") == "ready"
    gold = party.gold
    log.turn_in("slimes", party)
    assert log.status("slimes") == "done" and party.gold > gold and party.inventory["tonic"] >= 2

    log.accept("lantern")
    assert log.update(party) == []
    party.add("lantern")
    assert log.update(party) == ["The Old Lantern"]


def test_talking_and_fighting_a_named_foe_headless():
    from hearthglyph.realm.ui import DialogueScene
    adv = Adventure(3)
    ex = ExploreScene(adv)
    app = App(ex, headless=(84, 26))
    app.step()
    bram = next(e for e in adv.area.entities if e.name == "Old Bram")
    app.push(DialogueScene(ex, bram))
    assert "Lantern" in app.step()
    app.feed("enter")                                        # Accept
    app.step()
    assert adv.quests.status("lantern") == "active" and adv.party.inventory["potion"] >= 7

    grub = next(e for a in adv.world.areas.values() for e in a.entities if e.name == "Warchief Grub")
    ex.pending = grub
    ex._launch_battle()
    scene = app.scene
    assert [c.key for c in scene.battle.enemies] == ["goblin", "shaman", "goblin"]
    app.step(dt=0.1)
    assert "Warchief Grub" in app.snapshot()


def test_portraits_use_their_own_palettes():
    from hearthglyph.realm import art
    from hearthglyph.realm.ui import DialogueScene
    adv = Adventure(7)
    ex = ExploreScene(adv)
    app = App(ex, headless=(90, 26))
    app.step()
    aldric = next(e for e in adv.area.entities if e.name == "Sir Aldric")
    app.push(DialogueScene(ex, aldric))
    app.step()
    svg = app.screenshot()
    assert any(colour in svg for colour in art.palette("aldric").values())


def test_pixel_map_draws_every_tile_and_creature():
    from hearthglyph.realm import mapart
    from hearthglyph.realm.tiles import TILES
    from hearthglyph.term import PixelCanvas
    for N in (4, 6):
        for key in TILES:
            g = mapart.ground(mapart.ground_key(key), N, 3, 5, 1.0)
            assert len(g) == N * N and all(c.startswith("#") for c in g), key
            for dx, dy, c in mapart.obj(key, N, 3, 5, 1.0):
                assert -N <= dy < N and 0 <= dx < N and c.startswith("#"), key
    w = ashen_deep(7)
    for a in w.areas.values():
        for e in a.entities:
            if e.kind in ("monster", "elite", "boss", "npc", "chest"):
                assert mapart.entity_sprite(e, 4, 0.0) is not None, e.name
    c = PixelCanvas(60, 40)
    mapart.render(c, w.areas["ow:1,1"], Vec(0, 0), 4, 0.5, None, w.start_pos)
    assert all(p is not None for p in c.px)                   # the village fills the view
    d = w.areas["deep1"]
    start = next(p for (k, p) in w.links if k == "deep1")
    vis = d.map.fov(start.x, start.y, 6)
    d.map.explore(vis)
    c = PixelCanvas(60, 40)
    mapart.render(c, d, Vec(max(0, start.x * 4 - 30), max(0, start.y * 4 - 20)), 4, 0.5, vis, start)
    assert any(p is None for p in c.px) and any(p is not None for p in c.px)   # darkness and light


def test_pixel_canvas():
    from hearthglyph.term import PixelCanvas
    from hearthglyph.term.buffer import Buffer, Surface
    c = PixelCanvas(4, 3)
    c.fill("#102010", 0, 0, 4, 2)
    c.blit(1, 1, ["AB", ".A"], {"A": "#ff0000", "B": "#00ff00"})
    assert c.get(1, 1) == "#ff0000" and c.get(0, 2) is None and c.get(9, 9) is None
    s = Surface(Buffer(4, 2))
    c.draw(s)
    assert s.buffer.get(0, 1)[0] == " "        # fully transparent cell untouched
    assert s.buffer.get(2, 1)[0] == "▀"        # a pixel on the last (odd) row: top half only
