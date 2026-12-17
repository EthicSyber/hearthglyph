"""An adventure's own shops, and writing an adventure's own things in the adventure editor."""
from __future__ import annotations

import copy
import json

import pytest

from hearthglyph.realm.adventure import write_sample
from hearthglyph.realm.content import content_problems, register_content
from hearthglyph.realm.library import BUILTIN
from hearthglyph.realm.shops import SHOPS, buy, sell
from hearthglyph.term import App

STORY = {"items": {"oil": {"name": "Oil", "kind": "consumable", "heal": 20, "price": 8},
                   "spear": {"name": "Spear", "kind": "weapon", "stats": {"atk": 4}, "price": 60},
                   "note": {"name": "Note", "kind": "key"}},
         "quests": {"q": {"title": "Q", "giver": "G", "goal": {"slay": "Bob"}, "offer": "o", "waiting": "w",
                          "thanks": "t", "after": "a"}},
         "shops": {"stall": {"name": "The Stall", "keeper": "Wynn", "greeting": "Hello!",
                             "stock": ["potion", "oil", ["spear", "q"]], "buys": ["consumable"], "sell_rate": 0.25,
                             "locked_note": "Later."}}}


def test_a_shop_of_your_own():
    assert content_problems(STORY) == []
    register_content(STORY)
    stall = SHOPS["stall"]
    assert stall.name == "The Stall" and stall.available(lambda q: False) == ["potion", "oil"]
    assert stall.locked(lambda q: False) == ["spear"] and stall.available(lambda q: True)[-1] == "spear"
    assert stall.offer("oil") == 2 and stall.offer("spear") == 0          # a quarter, and it won't buy gear
    from hearthglyph.realm.rpg import default_party
    party = default_party()
    party.money = 100
    ok, msg = buy(party, stall, "oil")
    assert ok and party.money == 92 and party.inventory["oil"] == 1
    ok, msg = sell(party, stall, "oil")
    assert ok and party.money == 94


@pytest.mark.parametrize("shop, problem", [
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": ["unicorn"]}, "unknown item 'unicorn'"),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": ["note"]}, "which has no price"),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": [["spear", "nope"]]}, "unknown quest 'nope'"),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": [["spear"]]}, "a stock entry is"),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": []}, '"stock" lists'),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": ["oil"], "buys": ["junk"]}, '"buys" lists kinds'),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": ["oil"], "sell_rate": 2}, "'sell_rate' must be"),
    ({"name": "x", "keeper": "y", "stock": ["oil"]}, "needs 'greeting'"),
    ({"name": "x", "keeper": "y", "greeting": "z", "stock": ["oil"], "prices": {}}, "unknown field 'prices'"),
])
def test_bad_shops_are_explained(shop, problem):
    story = copy.deepcopy(STORY)
    story["shops"]["stall"] = shop
    assert any(problem in p for p in content_problems(story)), content_problems(story)
    story["shops"] = {"forge": STORY["shops"]["stall"]}
    assert any("one of the game's own" in p for p in content_problems(story))


def test_the_lamplighter_keeps_a_shop():
    from hearthglyph.realm.ui import Adventure, ExploreScene, ShopScene, TalkScene
    adv = Adventure(1, source=str(BUILTIN / "lamplighter"))
    sc = ExploreScene(adv)
    app = App(sc, headless=(100, 32))
    app.step()
    lamp = next(e for e in adv.world.areas["village"].entities if e.name == "The Lamplighter")
    sc._interact(lamp)
    app.step()
    talk = app.scene
    assert isinstance(talk, TalkScene)
    trade = next(i for i in talk.menu.items if i.label.startswith("Let's trade"))
    assert "Cupboard" in trade.label
    talk._pick(trade)
    app.step()
    shop = app.scene
    assert isinstance(shop, ShopScene) and shop.shop.key == "lamplighter"
    out = app.snapshot()
    assert "Lamp Oil" in out and "Rat Spear" not in out and "The spear's for whoever deals with the rats." in out


def test_the_spear_is_held_back_for_the_rats():
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(1, source=str(BUILTIN / "lamplighter"))
    stall = SHOPS["lamplighter"]
    done = lambda q: adv.quests.status(q) == "done"                 # noqa: E731
    assert "rat_spear" in stall.locked(done)
    adv.quests.state["rats"] = "done"
    assert "rat_spear" in stall.available(done)
    adv.party.money = 500
    ok, msg = buy(adv.party, stall, "rat_spear", done)
    assert ok and msg == "Bought the Rat Spear for 90 pennies."


def test_writing_an_adventures_shops_in_its_editor(tmp_path):
    from hearthglyph.realm.adveditor import AdventureEditor
    from hearthglyph.realm.talkedit import ConversationEditor
    write_sample(tmp_path / "q")
    ed = AdventureEditor(tmp_path / "q")
    app = App(ed, headless=(110, 32))
    app.step()
    labels = [c.label for c in ed.commands()]
    for sec in ("items", "monsters", "quests", "shops", "encounter tables"):
        assert f"The adventure's {sec}…" in labels
    ed.edit_content("shops")
    app.step()
    w = app.scene
    assert isinstance(w, ConversationEditor) and "shops" in app.snapshot()
    shops = json.loads("\n".join(w.area.lines))
    assert "lamplighter" in shops
    shops["stall"] = {"name": "Stall", "keeper": "Wynn", "greeting": "Hi", "stock": ["unicorn"]}
    w.area.lines = json.dumps(shops, indent=2).split("\n")
    w._recheck()
    assert any("unknown item 'unicorn'" in p for p in w.errors)
    shops["stall"]["stock"] = ["lamp_oil"]
    w.area.lines = json.dumps(shops, indent=2).split("\n")
    w._recheck()
    assert not w.errors
    w.save()
    assert ed.story["shops"]["stall"]["stock"] == ["lamp_oil"] and SHOPS["stall"].name == "Stall"
    ed.save()
    assert json.loads((tmp_path / "q" / "adventure.json").read_text("utf-8"))["shops"]["stall"]["keeper"] == "Wynn"
    ed.grid.history.undo()
    assert "stall" not in ed.story["shops"]
