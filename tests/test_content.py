"""An adventure's own items, monsters, quests and encounter tables."""
from __future__ import annotations

import copy
import json

import pytest

from hearthglyph.realm import maps
from hearthglyph.realm.adventure import check_adventure, load_adventure, write_sample
from hearthglyph.realm.bestiary import BESTIARY, ENCOUNTERS, roll_encounter, spawn
from hearthglyph.realm.content import borrowed, content_problems, register_content, unregister_content
from hearthglyph.realm.library import BUILTIN
from hearthglyph.realm.quests import QUESTS
from hearthglyph.realm.rpg import ITEMS, RESIST, WEAK

RAT = {"name": "Rat", "look": "bat", "stats": {"hp": 20, "atk": 8, "defense": 3, "mag": 1, "res": 2, "spd": 12,
                                                "luck": 3},
       "abilities": ["attack", "bite"], "affinities": {"blunt": "weak", "ice": "resist"}, "dtype": "pierce",
       "exp": 5, "money": 2, "drops": [["oil", 0.5]]}
STORY = {"items": {"oil": {"name": "Oil", "kind": "consumable", "heal": 20, "price": 5},
                   "spear": {"name": "Spear", "kind": "weapon", "stats": {"atk": 4}, "dtype": "pierce", "price": 60},
                   "rat_tail": {"name": "Rat's Tail", "kind": "key"}},
         "monsters": {"rat": RAT},
         "quests": {"tails": {"title": "Tails", "giver": "Mara", "goal": {"find": "rat_tail"}, "offer": "o",
                              "waiting": "w", "thanks": "t", "after": "a", "money": 10, "items": [["oil", 2]]},
                    "ratting": {"title": "Ratting", "giver": "Mara", "goal": {"defeat": "rat", "count": 2},
                                "offer": "o", "waiting": "w", "thanks": "t", "after": "a"}},
         "encounters": {"burrow": {"scale": 1.2, "groups": [[1, ["rat", "rat"]]]}}}


def test_good_content_has_no_problems():
    assert content_problems(STORY) == []


@pytest.mark.parametrize("change, problem", [
    (("items", "potion", {"name": "P", "kind": "consumable"}), "one of the game's own"),
    (("items", "Bad Name", {"name": "x", "kind": "key"}), "lower-case"),
    (("items", "oil", {"name": "Oil", "kind": "snack"}), '"kind" is one of'),
    (("items", "oil", {"name": "Oil", "kind": "consumable", "heel": 3}), "did you mean 'heal'"),
    (("items", "oil", {"name": "Oil", "kind": "consumable", "heal": -3}), "'heal' must be a whole number"),
    (("items", "oil", {"name": "Oil", "kind": "weapon"}), 'gear needs "stats"'),
    (("items", "oil", {"name": "Oil", "kind": "consumable", "status": "itchy"}), "unknown status 'itchy'"),
    (("monsters", "goblin", RAT), "one of the game's own"),
    (("monsters", "rat", {**RAT, "stats": {"hp": 3}}), '"stats" gives whole numbers'),
    (("monsters", "rat", {**RAT, "abilities": ["gnaw"]}), "unknown ability 'gnaw'"),
    (("monsters", "rat", {**RAT, "affinities": {"cheese": "weak"}}), "an affinity to 'cheese'"),
    (("monsters", "rat", {**RAT, "affinities": {"fire": "loves"}}), "weak, resist, immune, absorb"),
    (("monsters", "rat", {**RAT, "drops": [["cake", 0.5]]}), "a drop is"),
    (("monsters", "rat", {**RAT, "look": "unicorn"}), "isn't one of the game's monsters"),
    (("monsters", "rat", {**RAT, "sprite": "ratty"}), "isn't in \"sprites\""),
    (("monsters", "rat", {**RAT, "ai": "genius"}), '"ai" is one of'),
    (("quests", "ratting", {"title": "x", "giver": "y", "goal": {"defeat": "dragonfly"}, "offer": "o",
                            "waiting": "w", "thanks": "t", "after": "a"}), "unknown monster 'dragonfly'"),
    (("quests", "ratting", {"title": "x", "giver": "y", "goal": {"find": "oil"}, "offer": "o",
                            "waiting": "w", "thanks": "t", "after": "a"}), "is a key item"),
    (("quests", "ratting", {"title": "x", "goal": {"slay": "Bob"}}), "needs 'giver'"),
    (("encounters", "meadow", {"groups": [[1, ["rat"]]]}), "one of the game's own"),
    (("encounters", "burrow", {"groups": [[1, ["mole"]]]}), "unknown monster 'mole'"),
    (("encounters", "burrow", {"groups": []}), '{"groups":'),
])
def test_problems_are_explained(change, problem):
    story = copy.deepcopy(STORY)
    section, key, value = change
    story[section][key] = value
    probs = content_problems(story)
    assert any(problem in p for p in probs), probs


def test_registering_and_taking_out():
    before = (set(ITEMS), set(BESTIARY), set(QUESTS), set(ENCOUNTERS))
    register_content(STORY)
    assert ITEMS["oil"].heal == 20 and ITEMS["spear"].slot == "weapon" and ITEMS["spear"].dtype == "pierce"
    rat = spawn("rat")
    assert rat.name == "Rat" and rat.attack_type() == "pierce" and rat.affinities == {"blunt": WEAK, "ice": RESIST}
    assert rat.sprite == BESTIARY["bat"].sprite and maps.LOOKS["rat"][0] == "Rat"
    assert QUESTS["ratting"].goal_text() == "Defeat 2 Rats" and QUESTS["tails"].reward_text() == "2× Oil, 10 gold"
    assert [m.key for m in roll_encounter("burrow", __import__("random").Random(1))] == ["rat", "rat"]
    register_content({"items": {"oil": {"name": "Other oil", "kind": "consumable"}}})
    assert ITEMS["oil"].name == "Other oil" and "rat" not in BESTIARY        # the last adventure's are gone
    unregister_content()
    assert (set(ITEMS), set(BESTIARY), set(QUESTS), set(ENCOUNTERS)) == before


def test_borrowing_for_a_check_leaves_nothing_behind():
    with borrowed(STORY):
        assert "rat" in BESTIARY
    assert "rat" not in BESTIARY
    register_content(STORY)
    changed = copy.deepcopy(STORY)
    changed["items"]["oil"]["heal"] = 99
    with borrowed(changed):
        assert ITEMS["oil"].heal == 99
    assert ITEMS["oil"].heal == 20                                     # the playing adventure's, as it was


def _map(**over):
    data = {"format": maps.FORMAT, "version": maps.VERSION, "key": "burrow", "name": "Burrow", "kind": "dungeon",
            "tier": "burrow", "legend": {"#": "wall", ".": "floor", "<": "stairs_up"},
            "rows": ["#####", "#<..#", "#####"], "start": [1, 1],
            "things": [{"type": "monster", "x": 3, "y": 1, "look": "rat", "encounter": ["rat", "rat"]},
                       {"type": "chest", "x": 2, "y": 1, "item": "oil"}]}
    data.update(over)
    return data


def test_maps_use_an_adventures_tiers_monsters_and_items():
    assert any("tier" in e for e in maps.check(_map()))
    assert any("unknown look 'rat'" in e for e in maps.check(_map(tier="deep1")))
    with borrowed(STORY):
        assert not [p for p in maps.check(_map()) if p.startswith("error")]
        area, start = maps.map_to_area(maps.parse(_map()))
        rat = next(e for e in area.entities if e.kind == "monster")
        assert rat.data["encounter"] == ["rat", "rat"] and rat.glyph == "w"
        assert maps.area_to_map(area, start)["things"][0]["encounter"] == ["rat", "rat"]
        bad = _map(things=[{"type": "monster", "x": 3, "y": 1, "look": "rat", "encounter": ["unicorn"]}])
        assert any("its encounter is a list" in p for p in maps.check(bad))


def test_the_sample_adventure_has_its_own_rat(tmp_path):
    from hearthglyph.realm.ui import Adventure
    write_sample(tmp_path / "q")
    story = load_adventure(tmp_path / "q")
    assert check_adventure(story) == []
    adv = Adventure(1, source=str(tmp_path / "q"))
    cellar = adv.world.areas["cellar"]
    assert cellar.tier == "cellar" and "cellar_rat" in BESTIARY and ITEMS["lamp_oil"].price == 12
    rat = next(e for e in cellar.entities if e.data.get("look") == "cellar_rat")
    assert rat.data["sprite"] == "adv_cellar_rat"
    fighter = spawn("cellar_rat")
    assert fighter.sprite == "adv_cellar_rat" and fighter.affinity("fire") == WEAK
    assert QUESTS["rats"].goal_text() == "Defeat 3 Cellar Rats"
    Adventure(1)                                                       # Ashen Deep: no rats in it
    assert "cellar_rat" not in BESTIARY and "lamp_oil" not in ITEMS


def test_the_rat_quest_through_the_lamplighter():
    from hearthglyph.realm.dialogue import Conversation, PartyContext
    from hearthglyph.realm.ui import Adventure
    adv = Adventure(1, source=str(BUILTIN / "lamplighter"))
    lamp = next(e for e in adv.world.areas["village"].entities if e.name == "The Lamplighter")
    t = Conversation(lamp.data["dialogue"], PartyContext(adv), lamp.name)
    t.choose(next(c for c in t.choices if c.text == "Any work going?"))
    t.choose(next(c for c in t.choices if c.text == "Consider it done."))
    assert adv.quests.status("rats") == "active"
    adv.quests.record_battle(["cellar_rat", "cellar_rat", "cellar_rat"], None, adv.party)
    t = Conversation(lamp.data["dialogue"], PartyContext(adv), lamp.name)
    oil = adv.party.inventory["lamp_oil"]
    t.choose(next(c for c in t.choices if c.text == "We've thinned out the rats."))
    assert adv.quests.status("rats") == "done" and adv.party.inventory["lamp_oil"] == oil + 2


def test_saves_of_an_adventure_with_its_own_things_load(tmp_path):
    from hearthglyph.realm import save
    from hearthglyph.realm.ui import Adventure
    write_sample(tmp_path / "q")
    adv = Adventure(1, source=str(tmp_path / "q"))
    adv.party.add("lamp_oil", 2)
    data = json.loads(json.dumps(save.snapshot(adv)))
    Adventure(1)
    again = save.restore(data)
    assert again.party.inventory["lamp_oil"] >= 2 and "cellar_rat" in BESTIARY
