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
    assert m.path((1, 1), (3, 3), blocked={(2, 1), (1, 2)}) == []                  # walled in by others
    assert m.path((1, 1), (1, 1)) == [] and m.path((1, 1), (0, 0)) == []
    d = TileMap.from_strings(["#####", "#.+.#", "#####"], {"#": "wall", ".": "floor", "+": "door"})
    assert d.path((1, 1), (3, 1)) == [(2, 1), (3, 1)]                             # through a door
    d[2, 1] = "locked"
    assert d.path((1, 1), (3, 1)) == []


def test_fov_is_symmetric_on_realm_maps():
    d = bsp_dungeon(64, 26, random.Random(4))
    floors = [p for p in d.map.cells() if d.map.transparent(*p)]
    rng = random.Random(1)
    for a in rng.sample(floors, 30):
        seen = d.map.fov(a.x, a.y, 8)
        for b in seen:
            if d.map.transparent(*b):                          # (walls and doors are seen themselves)
                assert a in d.map.fov(b.x, b.y, 8), (a, b)


def test_monsters_hunt_where_they_last_saw_you():
    from hearthglyph.realm.world import Area, Chase, Entity, Guard
    rows = ["##########",
            "#........#",
            "#.######.#",
            "#........#",
            "##########"]
    m = TileMap.from_strings(rows, {"#": "wall", ".": "floor"})
    area = Area("a", "A", m)
    rat = Entity("rat", "r", "#fff", Vec(1, 1), brain=Chase(sight=12, fakeout=0.0))
    area.entities.append(rat)
    rng = random.Random(1)
    you = Vec(8, 1)
    assert rat.brain.step(rat, area, you, rng) == Vec(1, 0) and rat.seen == you
    rat.pos = Vec(2, 1)
    hidden = Vec(5, 3)                                         # behind the wall, out of sight
    assert not m.line_of_sight(rat.pos, hidden)
    for _ in range(6):
        rat.pos = rat.pos + rat.brain.step(rat, area, hidden, rng)
    assert rat.pos == you and rat.seen == you                  # it went to where it saw you
    rat.brain.step(rat, area, hidden, rng)
    assert rat.seen is None or rat.seen == hidden              # then forgot (or saw you again)
    boss = Entity("boss", "B", "#fff", Vec(1, 3), brain=Guard(sight=3, fakeout=0.0))
    boss.seen = Vec(5, 3)
    assert boss.brain.step(boss, area, Vec(8, 1), rng) is None  # bosses keep to their post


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


# ---------------------------------------------------------------- saving
def _played_adventure():
    """An adventure with real changes: moved, fought, opened a chest, accepted a quest, explored."""
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(11)
    adv.party.gold = 321
    adv.party.add("lantern")
    adv.party.members[0].level = 4
    adv.party.members[1].hp = 3
    adv.quests.accept("slimes")
    adv.quests.record_battle(["slime", "slime"])
    adv.talked.add("Old Bram")
    adv.play_time = 754.5
    home = adv.area
    chest = next(e for a in adv.world.areas.values() for e in a.entities if e.kind == "chest")
    chest.data["open"] = True
    deep = adv.world.areas["deep1"]
    victim = next(e for e in deep.entities if e.hostile)
    deep.remove(victim)
    mover = next(e for e in deep.entities if e.hostile)
    mover.pos = next(p for p in deep.map.flood(mover.pos) if p != mover.pos)
    for i in range(0, 200, 3):
        deep.map.explored[i] = 1
    sealed = next(i for i, t in enumerate(deep.map.tiles) if t == "sealed")
    deep.map.tiles[sealed] = "stairs_down"
    adv.rng.random()
    return adv, home, chest, victim, mover, sealed


def test_save_round_trip_keeps_everything():
    from hearthglyph.realm.save import load_game, save_game, snapshot
    adv, home, chest, victim, mover, sealed = _played_adventure()
    save_game(adv, "slot1")
    back = load_game("slot1")
    assert snapshot(back) == snapshot(adv)
    p = back.party
    assert p.gold == 321 and p.has_key("lantern") and p.members[0].level == 4 and p.members[1].hp == 3
    assert back.quests.status("slimes") == "active" and back.quests.kills["slime"] == 2
    assert back.talked == {"Old Bram"} and back.play_time == 754.5
    deep = back.world.areas["deep1"]
    assert [(e.name, e.pos) for e in deep.entities] == [(e.name, e.pos) for e in adv.world.areas["deep1"].entities]
    assert (victim.name, victim.pos) not in [(e.name, e.pos) for e in deep.entities]
    assert any(e.name == mover.name and e.pos == mover.pos for e in deep.entities)
    assert deep.map.tiles[sealed] == "stairs_down" and deep.map.explored[:200] == adv.world.areas["deep1"].map.explored[:200]
    assert back.rng.random() == adv.rng.random()


def test_save_files_are_small_and_listed():
    from hearthglyph.realm.save import saves, save_game
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(5)
    save_game(adv, "slot2")
    info = saves().list()[0]
    assert info.name == "slot2" and info.meta["area"] == adv.area.name and info.meta["levels"] == [1, 1, 1]
    assert saves().path("slot2").stat().st_size < 20_000


def test_restore_tolerates_a_changed_world_and_bad_values():
    from hearthglyph.realm.save import restore, snapshot
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(3)
    data = snapshot(adv)
    data["areas"]["nowhere"] = {"entities": [{"i": 0, "name": "Ghost", "pos": [1, 1], "data": {}}]}
    first = next(iter(data["areas"]))
    data["areas"][first]["entities"].append({"i": 999, "name": "Nobody", "pos": [0, 0], "data": {}})
    data["areas"][first]["tiles"] = [[-5, "wall"], [10**9, "wall"], [0, "not-a-tile"]]
    data["pos"] = [-40, 9999]                       # off the map: back to the start
    data["party"]["inventory"] = {"potion": 2, "unobtainium": 4}
    data["party"]["members"][0]["equipment"] = {"weapon": "laser"}
    data["party"]["members"][0]["hp"] = 10**6
    data["quests"]["state"]["no-such-quest"] = "active"
    back = restore(data)
    assert back.pos == back.world.start_pos and back.party.inventory == {"potion": 2}
    m = back.party.members[0]
    assert m.equipment == {} and m.hp == m.max_hp and "no-such-quest" not in back.quests.state


@pytest.mark.parametrize("bad", [None, [], {"seed": "x"}, {"seed": 1}, {"seed": 1, "party": {"members": []}},
                                 {"seed": 1, "party": {"members": [{"name": "A"}]}, "areas": {"ow:1,1": 5}}])
def test_restore_rejects_nonsense_cleanly(bad):
    from hearthglyph import errors as E
    from hearthglyph.realm.save import restore
    with pytest.raises(E.CorruptSaveError):
        restore(bad)


def _start_app(size=(100, 30)):
    from hearthglyph.realm.ui import RealmStartScene
    app = App(RealmStartScene(seed=7), headless=size)
    app.step()
    return app


def test_pause_menu_save_and_continue_flow():
    from hearthglyph.realm.ui import ExploreScene, PauseScene
    app = _start_app()
    assert "New game" in app.snapshot() and "Continue" not in app.snapshot()
    app.feed("enter")                               # New game
    app.step(dt=0.1, frames=8)
    ex = app.scene
    assert isinstance(ex, ExploreScene) and ex.adv.seed == 7
    app.feed("left", "left")
    app.step(dt=0.1, frames=6)
    pos = ex.adv.pos
    app.feed("escape")
    app.step()
    assert isinstance(app.scene, PauseScene) and "Paused" in app.snapshot()
    app.feed("down", "enter")                       # Save game
    app.step()
    assert "Save game" in app.snapshot() and "empty" in app.snapshot()
    app.feed("enter")                               # Slot 1
    app.step()
    assert "Saved to Slot 1" in app.snapshot()
    app.feed("escape")                              # back out of pause
    app.step()
    app.feed("ctrl+s", "down", "enter")             # quick save into Slot 2
    app.step()
    assert isinstance(app.scene, ExploreScene)
    app.feed("escape", *["down"] * 9, "enter")      # Quit to title (autosaves)
    app.step(dt=0.1, frames=3)
    assert not app.stack                            # the start screen was replaced by the game

    app2 = _start_app()
    assert "Continue" in app2.snapshot()
    app2.feed("enter")
    app2.step(dt=0.1, frames=8)
    assert isinstance(app2.scene, ExploreScene) and app2.scene.adv.pos == pos


def test_load_from_pause_replaces_the_game():
    from hearthglyph.realm.save import save_game
    from hearthglyph.realm.ui import Adventure, ExploreScene
    saved = Adventure(9)
    saved.party.gold = 999
    save_game(saved, "slot3")
    app = App(ExploreScene(Adventure(2)), headless=(100, 30))
    app.step()
    app.feed("escape", "down", "down", "enter")    # Load game
    app.step()
    assert "Load game" in app.snapshot() and "Autosave" in app.snapshot()
    app.feed("down", "down", "down", "enter")       # Slot 3 (autosave and empty slots are skipped)
    app.step(dt=0.1, frames=10)
    assert len(app.stack) == 1 and isinstance(app.scene, ExploreScene) and app.scene.adv.party.gold == 999


def test_damaged_save_shows_an_error_not_a_crash():
    from hearthglyph.realm.save import saves, save_game
    from hearthglyph.realm.ui import Adventure
    save_game(Adventure(4), "slot1")
    st = saves()
    st.path("slot1").write_text("{ broken", encoding="utf-8")
    for bak in st.folder.glob("*.bak"):
        bak.unlink()
    app = _start_app()
    assert "Continue" not in app.snapshot()
    app.feed("down", "enter")                       # Load game lists it as damaged
    app.step()
    assert "damaged" in app.snapshot()
    app.feed("enter")                               # picking it explains instead of crashing
    app.step()
    assert "Couldn't load" in app.snapshot()
    app.feed("enter", "d", "enter")                 # close the alert, delete it
    app.step()
    assert not st.exists("slot1")


def test_settings_are_remembered():
    from hearthglyph.realm.ui import Adventure, ExploreScene
    app = App(ExploreScene(Adventure(2)), headless=(90, 26))
    app.step()
    app.feed("v")
    app.step()
    assert ExploreScene(Adventure(2)).pixel is False
    app.feed("escape", *["down"] * 5, "enter", "escape")   # autosave off
    app.step()
    ex = ExploreScene(Adventure(2))
    assert ex.prefs.get("autosave") is False and ex.autosave() is False
    app.feed("escape", *["down"] * 4, "enter", "enter", "escape")   # map zoom: far, then middle
    app.step()
    assert ExploreScene(Adventure(2)).zoom == 6


def test_unwritable_data_folder_never_crashes(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("not a folder", encoding="utf-8")
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(blocker))
    from hearthglyph.realm.ui import Adventure, ExploreScene
    app = _start_app()
    assert "New game" in app.snapshot()
    ex = ExploreScene(Adventure(2))
    app.push(ex)
    app.step()
    assert ex.autosave() is False
    app.step()
    assert "Autosave failed" in app.snapshot()
    app.feed("ctrl+s", "enter")
    app.step()
    assert "Couldn't save" in app.snapshot()


# ------------------------------------------------------------------ zoom
def test_outlines_hug_the_sprite():
    from hearthglyph.realm.mapart import WARM, outlined
    assert outlined(["x"]) == (".@.", "@x@", ".@.")
    assert outlined(["F"], glow="F") == ("." + WARM + ".", WARM + "F" + WARM, "." + WARM + ".")   # flame glows
    assert outlined(["F"]) == (".@.", "@F@", ".@.")                                 # only the letters it is told glow
    out = outlined(["x.", ".x"])
    assert len(out) == 4 and all(len(r) == 4 for r in out) and out[1][2] == "@"


@pytest.mark.parametrize("N", [4, 6, 8])
def test_every_area_draws_at_every_zoom(N):
    from hearthglyph.realm import mapart
    from hearthglyph.term.pixels import PixelCanvas
    adv = Adventure(5)
    for key, area in adv.world.areas.items():
        canvas = PixelCanvas(120, 60, "#000000")
        for e in area.entities:                     # every creature, chest and person can be drawn
            spr = mapart.entity_sprite(e, N, 0.0)
            assert spr is None or all(ch in spr[1] or ch == "." for r in spr[0] for ch in r), (key, e.name)
        mapart.render(canvas, area, Vec(0, 0), N, 0.5, None, adv.pos)


def test_zooming_in_and_out_is_remembered():
    prefs = {"pixel_map": True, "autosave": False, "map_zoom": 0}
    ex = ExploreScene(Adventure(7), prefs=prefs)
    app = App(ex, headless=(100, 30))
    app.step()
    assert ex.zoom == 0 and ex._last_n == 4                       # fits the window until chosen
    app.feed("+")
    app.step()
    assert ex.zoom == 6 and prefs["map_zoom"] == 6 and ex._pix[1] == 6
    app.feed("=", "+")                                            # = is + without shift
    app.step()
    assert ex.zoom == 8 and "Closest zoom" in app.snapshot()
    app.feed("-", "-", "-")
    app.step()
    assert ex.zoom == 4 and prefs["map_zoom"] == 4
    assert ExploreScene(Adventure(7), prefs=prefs).zoom == 4      # next time too
    prefs["map_zoom"] = 5                                         # a hand-edited value: back to fitting
    assert ExploreScene(Adventure(7), prefs=prefs).zoom == 0
    ex.pixel = False
    app.feed("+")
    app.step()
    assert ex.zoom == 4 and "pixel map" in app.snapshot()
    titles = [c.title for c in ex.commands()]
    assert "View: Zoom in" in titles and "View: Zoom out" in titles


def test_clicking_to_walk_works_when_zoomed():
    from hearthglyph.term import Mouse
    prefs = {"pixel_map": True, "autosave": False, "map_zoom": 8}
    ex = ExploreScene(Adventure(7), prefs=prefs)
    app = App(ex, headless=(100, 30))
    app.step()
    cam, N = ex._pix
    assert N == 8
    s = ex._map_surface
    start = ex.adv.pos
    target = start + Vec(2, 0)
    if not ex.adv.area.map.walkable(*target):
        target = start + Vec(-2, 0)
    x = s.rect.x + (target.x * N + N // 2 - cam.x)
    y = s.rect.y + (target.y * N + N // 2 - cam.y) // 2
    for _ in range(2):                              # each click is a step towards the spot
        app.feed(Mouse(x, y, "left", "press"))
        app.step(dt=0.3)
        cam, N = ex._pix
        x = s.rect.x + (target.x * N + N // 2 - cam.x)    # the map may have scrolled
        y = s.rect.y + (target.y * N + N // 2 - cam.y) // 2
    assert ex.adv.pos == target


# ------------------------------------------------------------------ heroes
@pytest.mark.parametrize("key", ["kindle", "wren", "sera"])
def test_heroes_are_drawn_alike_with_their_own_palettes(key):
    from hearthglyph.realm import art
    frames = art.SPRITES[key]
    pal = art.palette(key)
    assert len(frames) == 2 and pal is not art.PALETTE                    # an idle frame and own colours
    for rows in frames:
        assert len(rows) == 16 and {len(r) for r in rows} == {12}
        assert set("".join(rows)) - {"."} <= set(pal)
    assert set(art.GLOW.get(key, "")) <= set(pal)


def test_heroes_stand_out_in_battle():
    from hearthglyph.realm import art
    from hearthglyph.realm.bestiary import spawn_group
    from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene
    from hearthglyph.term.export import to_svg
    ex = ExploreScene(Adventure(7))
    app = App(ex, headless=(110, 34))
    app.step()
    app.push(BattleScene(ex.adv, spawn_group(["goblin"])))
    app.step(dt=0.1)
    svg = to_svg(app.screen.front)
    assert art.OUTLINE_PALETTE["@"] in svg and art.OUTLINE_PALETTE["%"] in svg   # dark edges, warm by the flames
    assert all(art.palette(k)["s"] in svg for k in ("kindle", "wren", "sera"))


# ------------------------------------------------------------------ townsfolk
def test_every_townsperson_has_a_look_of_their_own():
    from hearthglyph.realm.mapart import PEOPLE, entity_sprite
    from hearthglyph.realm.ui import Adventure
    folk = [e for a in Adventure(3).world.areas.values() for e in a.entities if e.kind == "npc"]
    assert len(folk) >= 8
    looks = {}
    for e in folk:
        assert e.data["portrait"] in PEOPLE, e.name
        looks[e.name] = entity_sprite(e, 8, 0.0)[0]
    assert len({tuple(rows) for rows in looks.values()}) == len(looks)       # nobody shares a drawing


@pytest.mark.parametrize("key", ["bram", "mara", "aldric", "tobin", "wynn", "elwen", "hask", "orla"])
def test_townsfolk_drawings_are_complete(key):
    from hearthglyph.realm.mapart import PEOPLE
    pal, drawings = PEOPLE[key]
    assert set(drawings) == {4, 6, 8}
    for n, rows in drawings.items():
        assert len({len(r) for r in rows}) == 1, (key, n)
        assert set("".join(rows)) - {"."} <= set(pal), (key, n)
    assert len(drawings[4]) < len(drawings[6]) < len(drawings[8])           # more of them the closer you are


def test_new_game_and_continue_work_when_ashen_deep_is_started_on_its_own():
    """``hearthglyph realm`` starts on this screen with nothing under it; starting a game used to
    end the app, because the fade replacing the only screen emptied the stack for a moment."""
    from hearthglyph.realm.save import save_game
    from hearthglyph.realm.ui import ExploreScene, RealmStartScene
    app = App(RealmStartScene(7), headless=(100, 30))
    app.step()
    app.feed("enter")                                          # New game
    app.step(dt=0.1, frames=8)
    assert app.running and isinstance(app.scene, ExploreScene) and len(app.stack) == 1
    save_game(app.scene.adv)
    again = App(RealmStartScene(7), headless=(100, 30))
    again.step()
    assert again.scene.menu.items[0].label == "Continue"
    again.feed("enter")
    again.step(dt=0.1, frames=8)
    assert again.running and isinstance(again.scene, ExploreScene)
