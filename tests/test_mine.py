"""The Ember Mine: Ashen Deep's third dungeon, Hollis's inn and Pip the peddler."""
from __future__ import annotations

import random

import pytest

from hearthglyph.realm import SHOPS, art, mapart, maps
from hearthglyph.realm.bestiary import BESTIARY, ENCOUNTERS, TIER_SCALE, roll_encounter
from hearthglyph.realm.editor import MapEditor, _describe
from hearthglyph.realm.geometry import Vec
from hearthglyph.realm.quests import QUESTS
from hearthglyph.realm.rpg import ABSORB, WEAK
from hearthglyph.realm.save import load_game, save_game
from hearthglyph.realm.shops import buy
from hearthglyph.realm.ui import Adventure, DialogueScene, ExploreScene, GameOverScene, ShopScene
from hearthglyph.realm.world import ashen_deep, npc
from hearthglyph.term import App


def _reach(m, start, through=()):
    """Every square reachable from ``start`` on foot (plus the tiles named in ``through``)."""
    seen, todo = {start}, [start]
    while todo:
        p = todo.pop()
        for d in (Vec(1, 0), Vec(-1, 0), Vec(0, 1), Vec(0, -1)):
            q = p + d
            if q in seen or not m.in_bounds(*q):
                continue
            if m.walkable(*q) or m.key(*q) in through:
                seen.add(q)
                todo.append(q)
    return seen


# ------------------------------------------------------------------- the map
def test_the_mine_map_is_clean_and_ships():
    data = maps.builtin("mine")
    assert maps.check(data) == []
    assert data["tier"] == "mine" and data["dark"] and data["name"] == "The Ember Mine"
    assert maps.builtin_path("mine").is_file()


def test_the_strongroom_needs_the_key_and_the_key_is_on_the_near_side():
    area, start = maps.map_to_area(maps.builtin("mine"))
    chests = {e.data["item"]: e.pos for e in area.entities if e.kind == "chest"}
    walk = _reach(area.map, start)
    assert chests["small_key"] in walk                       # find the key without it
    assert chests["delvers_band"] not in walk                # the treasure is behind the locked door
    assert chests["delvers_band"] in _reach(area.map, start, through=("locked",))
    foreman = next(e for e in area.entities if e.name == "The Foreman")
    assert foreman.kind == "elite" and foreman.pos in walk and foreman.tier == "mine"


def test_the_mine_is_linked_from_the_foothills_and_changes_nothing_else(monkeypatch):
    from hearthglyph.realm import world as world_mod
    for seed in (1, 7, 42, 1234):
        w = ashen_deep(seed)
        assert "mine" in w.areas and w.areas["mine"].name == "The Ember Mine"
        caves = [(src, dst) for src, dst in w.links.items() if src[0] == "ow:1,2" and dst[0] == "mine"]
        assert len(caves) == 1
        (_, spot), (_, arrive) = caves[0]
        foot = w.areas["ow:1,2"]
        assert foot.map.key(*spot) == "cave"
        assert w.links[("mine", arrive)] == ("ow:1,2", spot)          # and back up the stairs
        # the cave can be reached from the middle of the screen
        assert spot in _reach(foot.map, Vec(world_mod.SW // 2, world_mod.SH // 2), through=("cave",))

    before = ashen_deep(7)
    monkeypatch.setattr(world_mod, "_add_mine", lambda world, seed: None)
    without = ashen_deep(7)
    for key, a in without.areas.items():
        b = before.areas[key]
        diff = [i for i, (x, y) in enumerate(zip(a.map.tiles, b.map.tiles)) if x != y]
        if key == "ow:1,2":
            assert len(diff) <= 2                                       # the cave and its sign
        else:
            assert diff == [] and [e.pos for e in a.entities] == [e.pos for e in b.entities]


# ----------------------------------------------------------------- monsters
def test_the_slag_golem_and_the_mine_tier():
    g = BESTIARY["golem"]
    assert g.name == "Slag Golem" and g.affinities["ice"] == WEAK and g.affinities["fire"] == ABSORB
    frames = art.SPRITES["golem"]
    assert len(frames) == 2 and len({len(r) for f in frames for r in f}) == 1
    assert len({len(f) for f in frames}) == 1
    assert set("".join(frames[0])) - {"."} <= set(art.palette("golem"))
    assert maps.LOOKS["golem"][0] == "Slag Golem"
    assert set("".join(mapart.MAP4["golem"])) - {"."} <= set(mapart.MAP_PAL)
    assert "mine" in maps.TIERS and TIER_SCALE["deep1"] > TIER_SCALE["mine"] > TIER_SCALE["forest"]
    assert all(k in BESTIARY for _, group in ENCOUNTERS["mine"] for k in group)
    rolled = {c.key for i in range(80) for c in roll_encounter("mine", random.Random(i))}
    assert "golem" in rolled


# ------------------------------------------------------------- the peddler
def test_pips_pack_holds_back_the_slagplate_until_the_foreman_falls():
    pack = SHOPS["peddler"]
    assert pack.keeper == "Pip" and pack.sell_rate == 0.6
    assert "slagplate" not in pack.available(lambda q: False)
    assert "slagplate" in pack.available(lambda q: q == "foreman")
    assert "smelling_salts" in pack.available(lambda q: False)
    adv = Adventure(7)
    adv.party.money = 1000
    ok, msg = buy(adv.party, pack, "slagplate", lambda q: False)
    assert not ok and adv.party.money == 1000
    assert QUESTS["foreman"].goal == ("slay", "The Foreman") and QUESTS["foreman"].giver == "Hollis"


def _in_the_mine(seed=7):
    adv = Adventure(seed)
    adv.area_key = "mine"
    adv.pos = Vec(8, 2)
    ex = ExploreScene(adv)
    app = App(ex, headless=(100, 30))
    app.step()
    people = {e.name: e for e in adv.area.entities if e.kind == "npc"}
    return adv, ex, app, people


def test_talking_to_pip_opens_his_pack():
    adv, ex, app, people = _in_the_mine()
    ex._interact(people["Pip"])
    assert isinstance(app.stack[-1], ShopScene) and app.stack[-1].shop.key == "peddler"
    assert "Pip's Pack" in app.step()


# ------------------------------------------------------------------- the inn
def test_a_night_at_the_inn_restores_the_party_and_moves_the_respawn():
    adv, ex, app, people = _in_the_mine()
    hollis = people["Hollis"]
    assert hollis.data["inn"] == 25 and hollis.data["quest"] == "foreman"
    for m in adv.party.members:
        m.hp, m.mp = 1, 0
    adv.party.money = 30
    assert ex.stay_at_inn(hollis)
    assert adv.party.money == 5 and all(m.hp == m.max_hp and m.mp == m.max_mp for m in adv.party.members)
    assert adv.respawn == ("mine", Vec(8, 2))

    adv.party.members[0].hp = 1
    assert not ex.stay_at_inn(hollis)                       # 5 cinders won't buy a bed
    assert adv.party.money == 5 and adv.party.members[0].hp == 1
    assert "need 20 cinders more" in "\n".join(ex.log.lines)


def test_the_innkeeper_offers_a_room_in_conversation():
    adv, ex, app, people = _in_the_mine()
    from hearthglyph.realm.ui import TalkScene
    ex._interact(people["Hollis"])
    d = app.stack[-1]
    assert isinstance(d, TalkScene)                          # Hollis has a conversation of his own
    labels = [it.label for it in d.menu.items]
    assert labels[0] == "What is this place?" and labels[-1] == "Goodbye." and "Stay the night (✦ 25)" in labels
    out = app.step()
    assert "little flame" in out
    adv.party.members[1].hp = 1
    app.feed("r")                                           # the room's hotkey
    app.step()
    assert app.stack[-1] is ex and adv.party.members[1].hp == adv.party.members[1].max_hp
    assert adv.party.money == 60 - 25


def test_an_innkeeper_without_a_quest_and_the_game_over_wording():
    adv, ex, app, people = _in_the_mine()
    keeper = npc(Vec(3, 3), "Maud", ["Beds upstairs."], inn=10, shop="remedies")
    ex._interact(keeper)
    d = app.stack[-1]
    assert isinstance(d, DialogueScene) and d.q is None
    labels = [it.label for it in d.menu.items]
    assert labels == ["Let's trade (Mara's Remedies)", "Stay the night (✦ 10)", "Goodbye"]
    out = app.step()
    assert "Maud" in out and "Beds upstairs." in out and "10 cinders" in out
    app.pop(d)
    over = GameOverScene(adv, ex)
    assert over.menu.items[0].label == "Rise again where you last rested"


def test_the_respawn_from_an_inn_is_saved(tmp_path):
    from hearthglyph.term.store import Store
    adv, ex, app, people = _in_the_mine()
    ex.stay_at_inn(people["Hollis"])
    store = Store("hearthglyph-test", kind="saves", folder=tmp_path)
    save_game(adv, "slot1", store)
    back = load_game("slot1", store)
    assert back.respawn == ("mine", Vec(8, 2)) and back.party.money == 35


# ---------------------------------------------------------------- map files
def test_people_in_map_files_keep_shops_and_inns():
    data = maps.parse(_small_map(shop="peddler", inn=12))
    assert maps.check(data) == []
    area, _ = maps.map_to_area(data)
    person = next(e for e in area.entities if e.kind == "npc")
    assert person.data["shop"] == "peddler" and person.data["inn"] == 12
    back = next(t for t in maps.area_to_map(area)["things"] if t["type"] == "npc")
    assert back["shop"] == "peddler" and back["inn"] == 12
    free = _small_map(inn=0)
    assert maps.check(free) == []


@pytest.mark.parametrize("bad, words", [
    ({"shop": "bakery"}, "unknown shop 'bakery'"),
    ({"inn": -1}, "inn price"),
    ({"inn": "ten"}, "inn price"),
    ({"inn": True}, "inn price"),
    ({"quest": "dragons"}, "unknown quest 'dragons'"),
    ({"gift": "pony"}, "unknown item 'pony'"),
])
def test_map_files_catch_bad_shops_inns_and_quests(bad, words):
    problems = maps.check(_small_map(**bad))
    assert any(p.startswith("error:") and words in p for p in problems), problems


def _small_map(**person):
    return {"format": maps.FORMAT, "version": maps.VERSION, "key": "inn", "name": "The Inn", "kind": "dungeon", "tier": "mine",
            "legend": {"#": "wall", ".": "floor", "<": "stairs_up"},
            "rows": ["#####", "#<..#", "#...#", "#####"], "start": [1, 1],
            "things": [{"type": "npc", "x": 3, "y": 2, "name": "Maud", **person}]}


# ----------------------------------------------------------------- the editor
def test_the_editor_makes_shopkeepers_innkeepers_and_dresses_people(tmp_path):
    ed = MapEditor(tmp_path / "inn.json")
    app = App(ed, headless=(110, 32))
    app.step()
    if app.scene is not ed:                    # "Couldn't open" a file not made yet: as wide as its
        app.feed("enter")                      # path, so on a Mac it covered the sidebar's lines
        app.step()
    assert app.scene is ed
    ed._use(_small_map())
    ed.mode = "things"
    ed.grid.x, ed.grid.y = 3, 2

    ed.person_shop()
    app.feed(*"Pip's", "enter")
    app.step()
    ed.person_inn()
    app.feed("backspace", *"15", "enter")
    app.step()
    ed.person_look()
    app.feed(*"Hollis", "enter")
    app.step()
    t = ed.thing_at(3, 2)
    assert t["shop"] == "peddler" and t["inn"] == 15 and t["look"] == "hollis" and t["portrait"] == "hollis"
    assert _describe(t) == "person: Maud · sells at peddler · inn 15"
    assert "person: Maud · sells" in app.step()

    ed.person_inn()
    app.feed(*["backspace"] * 3, "enter")                   # empty: no longer an inn
    app.step()
    assert "inn" not in ed.thing_at(3, 2)
    ed.grid.history.undo()
    assert ed.thing_at(3, 2)["inn"] == 15

    ed.grid.x = 1
    ed.person_shop()
    assert "Put the cursor on a person" in app.step()


def test_the_editor_opens_the_ember_mine():
    ed = MapEditor()
    app = App(ed, headless=(110, 32))
    app.step()
    names = [c.label for c in ed.commands()]
    assert "Open the Ember Mine" in names and "Import The Ember Mine" not in names
    next(c for c in ed.commands() if c.label == "Open the Ember Mine").action()
    assert ed.meta["key"] == "mine" and "Ember Mine" in app.step()
