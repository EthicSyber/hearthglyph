"""Currency, shops, and wearing gear from the pack."""
from __future__ import annotations

import json
import random

import pytest

from hearthglyph.errors import HearthValueError, RegistryError
from hearthglyph.realm import CINDERS, GOLD, ITEMS, SHOPS, Currency, Party, default_party, make_hero, shop
from hearthglyph.realm import auto_command
from hearthglyph.realm.battle import Battle, Command
from hearthglyph.realm.bestiary import spawn_group
from hearthglyph.realm.quests import QUESTS, QuestLog
from hearthglyph.realm.shops import buy, sell, sellable
from hearthglyph.realm.ui import Adventure, DialogueScene, ExploreScene, InventoryScene, ShopScene
from hearthglyph.realm.world import npc
from hearthglyph.term import App


# ------------------------------------------------------------------ currency
def test_currency_words():
    assert GOLD.amount(1) == "1 gold" and GOLD.amount(40) == "40 gold" and GOLD.title == "Gold"
    assert CINDERS.amount(1) == "1 cinder" and CINDERS.amount(0) == "0 cinders" and CINDERS.title == "Cinders"
    assert CINDERS.markup(5) == "[#ffa45c]✦ 5[/] cinders"
    shells = Currency("shells", "shell", "◎", "#cfe8ff")
    assert shells.amount(2) == "2 shells" and shells.markup(1).endswith(" shell")


def test_party_money_and_the_old_gold_name():
    p = Party([make_hero("A", "warrior")])
    assert p.currency is GOLD and p.money == 0
    p.gold = 30                                         # the old name still works both ways
    assert p.money == 30 and p.gold == 30
    assert p.earn(12) == "+12 gold" and p.money == 42
    assert not p.spend(50) and p.money == 42
    assert p.spend(42) and p.money == 0
    assert not p.spend(-5) and p.earn(-3) == "+0 gold" and p.money == 0


def test_ashen_deep_uses_cinders():
    p = default_party()
    assert p.currency is CINDERS and p.money == 60


def test_quest_rewards_and_battles_use_the_partys_currency():
    q = QUESTS["slimes"]
    assert "60 cinders" in q.reward_text(CINDERS) and "60 gold" in q.reward_text()
    p = default_party()
    log = QuestLog()
    log.accept("slimes")
    log.kills["slime"] = 4
    log.update(p)
    msgs = log.turn_in("slimes", p)
    assert "+60 cinders" in msgs and p.money == 120

    wins = 0
    for seed in range(6):
        rng = random.Random(seed)
        party = default_party()
        b = Battle(party, spawn_group(["slime", "slime"]), rng)
        for _ in range(5000):
            if b.over:
                break
            b.tick(0.1)
            h = b.next_ready()
            if h:
                b.execute(auto_command(b, h))
        if b.outcome == "victory":
            wins += 1
            assert b.rewards.money > 0 and party.money == 60 + b.rewards.money
            assert b.rewards.gold == b.rewards.money
    assert wins


def test_stealing_money_is_said_in_the_currency():
    party = default_party()
    slime = spawn_group(["slime"])[0]
    slime.steal = None                                  # nothing to steal but money
    b = Battle(party, [slime], random.Random(2))
    rogue = make_hero("Pip", "rogue")
    party.members.append(rogue)
    for _ in range(50):
        ev = b.execute(Command("ability", rogue, [slime], "swipe"))
        lifted = [e for e in ev if e.kind == "steal"]
        if lifted:
            assert "cinder" in lifted[0].text and party.money > 60
            return
    pytest.fail("never stole anything")


# ------------------------------------------------------------------ equipping
def test_equip_from_the_pack_and_see_the_change():
    p = default_party()
    kindle, wren = p.members[0], p.members[1]
    with pytest.raises(HearthValueError):
        p.equip(kindle, "iron_sword")                   # not in the pack
    with pytest.raises(HearthValueError):
        p.equip(kindle, "potion")                       # not gear
    p.inventory["iron_sword"] += 1
    assert p.gear_change(kindle, "iron_sword") == {"atk": 5}
    msg = p.equip(kindle, "iron_sword")
    assert kindle.equipment["weapon"] == "iron_sword" and "iron_sword" not in p.inventory and "Iron Sword" in msg
    p.inventory["bronze_sword"] += 1
    assert p.gear_change(kindle, "bronze_sword") == {"atk": -2}
    p.equip(kindle, "bronze_sword")
    assert kindle.equipment["weapon"] == "bronze_sword" and p.inventory["iron_sword"] == 1
    p.inventory["ember_robe"] += 1
    assert p.gear_change(wren, "ember_robe") == {"defense": 3, "res": 4}
    stranger = make_hero("Nobody", "rogue")
    with pytest.raises(HearthValueError):
        p.equip(stranger, "ember_robe")


# ------------------------------------------------------------------ shops
def test_every_shop_item_has_a_price_and_registry_checks():
    for s in SHOPS.values():
        for k, need in s.stock:
            assert ITEMS[k].price > 0 and (need is None or need in QUESTS)
    with pytest.raises(HearthValueError):
        shop("bad", "Bad", "Nobody", "hi", ["small_key"])  # key items have no price
    with pytest.raises(RegistryError):
        shop("bad", "Bad", "Nobody", "hi", ["no_such_thing"])
    assert "bad" not in SHOPS


def test_buying():
    p = default_party()
    forge = SHOPS["forge"]
    ok, msg = buy(p, forge, "iron_sword")
    assert not ok and msg == "You need 100 cinders more for the Iron Sword." and p.money == 60
    ok, msg = buy(p, forge, "leather_vest")
    assert ok and msg == "Bought the Leather Vest for 60 cinders." and p.money == 0 and p.inventory["leather_vest"] == 1
    p.money = 10_000
    assert buy(p, forge, "steel_sword", done=lambda q: False) == (False, "Orla doesn't have that for sale.")
    assert buy(p, forge, "steel_sword", done=lambda q: q == "forge")[0]
    assert not buy(p, forge, "potion")[0]               # the forge doesn't stock potions
    assert buy(p, SHOPS["remedies"], "potion") == (True, "Bought Potion for 30 cinders.")


def test_selling():
    p = default_party()
    remedies, forge = SHOPS["remedies"], SHOPS["forge"]
    p.inventory["chain_mail"] += 1
    p.key_items["small_key"] += 1
    assert sellable(p, remedies) == ["antidote", "ether", "phoenix_ash", "potion"]
    assert sellable(p, forge)[-1] == "chain_mail"
    assert sell(p, remedies, "chain_mail") == (False, "Mara doesn't buy gear.")
    assert sell(p, forge, "chain_mail") == (True, "Sold the Chain Mail for 110 cinders.")
    assert p.money == 170 and "chain_mail" not in p.inventory
    assert sell(p, forge, "chain_mail") == (False, "There's no Chain Mail in the pack.")
    p.inventory["small_key"] += 1
    assert sell(p, forge, "small_key") == (False, "Orla doesn't buy keepsakes.")
    assert sell(p, remedies, "potion")[0] and p.inventory["potion"] == 3


def test_worn_gear_cant_be_sold():
    p = default_party()
    p.inventory["iron_sword"] += 1
    p.equip(p.members[0], "iron_sword")
    assert "iron_sword" not in sellable(p, SHOPS["forge"])
    assert not sell(p, SHOPS["forge"], "iron_sword")[0]


# ------------------------------------------------------------------ the screens
def explore_app(money=500, size=(110, 32)):
    adv = Adventure(3)
    adv.party.money = money
    ex = ExploreScene(adv)
    app = App(ex, headless=size)
    app.step()
    return app, adv, ex


def person(adv, name):
    return next(e for a in adv.world.areas.values() for e in a.entities if e.name == name)


def test_shop_screen_buy_wear_and_sell():
    app, adv, ex = explore_app(500)
    app.push(ShopScene(adv, SHOPS["forge"], person(adv, "Orla")))
    screen = app.step()
    assert "Orla's Forge" in screen and "✦ 500" in screen and "cinders" in screen and "Bronze Sword" in screen
    assert "steel" in screen.lower()                    # the note about what's held back
    assert "Steel Sword" not in screen
    app.feed("down", "down", "down")                    # Iron Sword
    screen = app.step()
    assert "Kindle" in screen and "ATK +5" in screen
    app.feed("enter")
    screen = app.step()
    assert "Who wears the Iron Sword?" in screen and adv.party.money == 340
    app.feed("enter")                                   # Kindle
    app.step()
    assert adv.party.members[0].equipment["weapon"] == "iron_sword"
    app.feed("up", "up", "up", "enter")                 # Bronze Sword: keep it in the pack
    app.step()
    app.feed("up")                                      # "Keep it in the pack" is last
    app.feed("enter")
    app.step()
    assert adv.party.inventory["bronze_sword"] == 1 and adv.party.money == 270
    app.feed("tab")
    screen = app.step()
    assert "Bronze Sword" in screen and "They pay" in screen
    while app.stack[-1].menu.current and app.stack[-1].menu.current.value != "bronze_sword":
        app.feed("down")
        app.step()
    app.feed("enter")
    app.step()
    assert "bronze_sword" not in adv.party.inventory and adv.party.money == 305
    app.feed("escape")
    app.step()
    assert app.stack == [ex]


def test_shop_screen_too_poor_and_escape_from_choosing():
    app, adv, ex = explore_app(65)
    scene = ShopScene(adv, SHOPS["forge"], person(adv, "Orla"))
    app.push(scene)
    app.step()
    app.feed("down", "down", "down", "enter")           # Iron Sword: 95 short
    assert "short" in app.step() and adv.party.money == 65 and scene.bought is None
    app.feed("up", "up", "up", "enter")                 # Bronze Sword: 70, 5 short
    app.step()
    assert adv.party.money == 65
    app.feed("down", "down", "enter")                   # Leather Vest: 60
    app.step()
    assert scene.bought == "leather_vest"
    app.feed("escape")                                  # not now: it stays in the pack
    app.step()
    assert scene.bought is None and adv.party.inventory["leather_vest"] == 1 and app.stack[-1] is scene


def test_finished_forge_quest_unlocks_steel():
    app, adv, ex = explore_app(2000)
    adv.quests.state["forge"] = "done"
    app.push(ShopScene(adv, SHOPS["forge"], person(adv, "Orla")))
    screen = app.step()
    assert "Steel Sword" in screen and "Ember Rod" in screen and "wisp cores" not in screen


def test_talking_to_mara_offers_trade():
    app, adv, ex = explore_app(200)
    app.push(DialogueScene(ex, person(adv, "Mara")))
    screen = app.step()
    assert "Let's trade (Mara's Remedies)" in screen
    app.feed("t")
    screen = app.step()
    assert isinstance(app.stack[-1], ShopScene) and "Mara's Remedies" in screen and "Potion" in screen


def test_a_shopkeeper_without_a_quest_opens_the_shop():
    app, adv, ex = explore_app(200)
    peddler = npc(adv.pos + (1, 0), "Pell", shop="remedies")
    adv.area.entities.append(peddler)
    ex._interact(peddler)
    app.step()
    assert isinstance(app.stack[-1], ShopScene) and app.stack[-1].shop.key == "remedies"


def test_inventory_puts_on_gear_from_the_pack():
    app, adv, ex = explore_app()
    adv.party.inventory["ember_robe"] += 1
    app.push(InventoryScene(adv))
    screen = app.step()
    assert "Ember Robe" in screen and "wear" in screen
    inv = app.stack[-1]
    inv.menu.index = [it.value for it in inv.menu.items].index("ember_robe")
    app.feed("enter")
    screen = app.step()
    assert "Who wears it?" in screen and "DEF +3" in screen
    app.feed("down", "enter")                           # Wren
    app.step()
    assert adv.party.members[1].equipment["armor"] == "ember_robe" and "ember_robe" not in adv.party.inventory


def test_side_panel_and_defeat_use_cinders():
    app, adv, ex = explore_app(77)
    assert "✦ 77" in app.step() and "cinders" in app.step()


@pytest.mark.parametrize("size", [(40, 12), (60, 18), (84, 24), (200, 60)])
def test_shop_screen_at_any_size(size):
    app, adv, ex = explore_app(5000, size)
    app.push(ShopScene(adv, SHOPS["forge"], person(adv, "Orla")))
    rng = random.Random(size[0])
    for _ in range(120):
        app.feed(rng.choice(["up", "down", "enter", "tab", "left", "right", "b", "s", "escape", "q", "x"]))
        app.step()
        if app.stack == [ex]:
            app.push(ShopScene(adv, SHOPS[rng.choice(["forge", "remedies"])], None))


# ------------------------------------------------------------------ saves
def test_old_saves_with_gold_load_as_money(tmp_path):
    from hearthglyph.realm.save import load_game, save_game, saves
    from hearthglyph.term.store import Store
    adv = Adventure(5)
    adv.party.money = 432
    store = saves(tmp_path)
    save_game(adv, "slot1", store)
    path = store.path("slot1")
    envelope = json.loads(path.read_text("utf-8"))
    data = envelope["data"] if "data" in envelope else envelope
    assert data["party"]["money"] == 432
    # make it look like a version 1 save, which called it gold
    data["party"]["gold"] = data["party"].pop("money")
    old = Store("hearthglyph", version=1, kind="ashen-deep", folder=tmp_path)
    old.save("slot2", data)
    again = load_game("slot2", store)
    assert again.party.money == 432 and again.party.currency is CINDERS
    assert again.world.areas  # and the world came back
    mara = next(e for a in again.world.areas.values() for e in a.entities if e.name == "Mara")
    assert mara.data["shop"] == "remedies"
