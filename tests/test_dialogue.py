"""Conversations that branch: conditions, effects, checking, map files, the game and the editor."""
from __future__ import annotations

import json

import pytest

from hearthglyph.realm import maps, save
from hearthglyph.realm.dialogue import Conversation, PartyContext, check_dialogue, flag_store, from_lines
from hearthglyph.realm.editor import MapEditor
from hearthglyph.realm.ui import Adventure, ExploreScene, TalkScene
from hearthglyph.realm.world import npc
from hearthglyph.term import App

TREE = {"start": "hello", "nodes": {
    "hello": {"branch": [{"if": {"flag": "angry"}, "go": "cross"}],
              "say": ["Hello, {hero}. I'm {name}.", "You have {money} {currency}."],
              "choices": [
                  {"text": "Tell me more.", "go": "more"},
                  {"text": "Buy a potion (10).", "do": [{"pay": 10}, {"give": "potion"}], "go": "sold"},
                  {"text": "Buy the crown (9999).", "do": {"pay": 9999}},
                  {"text": "Give back an ether.", "do": {"take": "ether"}, "go": "sold"},
                  {"text": "Secret.", "if": {"seen": "more"}, "go": "secret"},
                  {"text": "Insult them.", "do": {"set": "angry"}},
                  {"text": "Goodbye."}]},
    "more": {"say": "There's not much more.", "do": {"set": {"told": 2}}, "next": "hello"},
    "sold": {"say": "Pleasure."},
    "secret": {"say": "You came back.", "do": [{"earn": 5}, {"clear": "told"}]},
    "cross": {"say": "Go away.", "choices": [{"text": "Sorry.", "do": {"clear": "angry"}, "go": "hello"},
                                              {"text": "Fight me!", "do": {"fight": ["goblin"], "won": "beat_them"}}]}}}


def _talk(tree=TREE, adv=None, who="Mara"):
    adv = adv or Adventure(1)
    return Conversation(tree, PartyContext(adv), who), adv


def test_saying_choosing_and_going_on():
    adv = Adventure(1)
    adv.party.inventory.pop("ether", None)
    t, adv = _talk(adv=adv)
    lead = adv.party.members[0].name
    assert t.text.startswith(f"Hello, {lead}. I'm Mara.") and f"{adv.party.money} {adv.party.currency.name}" in t.text
    labels = [c.text for c in t.choices]
    assert "Buy the crown (9999)." not in labels                     # can't afford it
    assert "Give back an ether." not in labels and "Secret." not in labels
    t.choose(0)
    assert t.node == "more" and t.ends_here and t.ctx.flag("told") == 2
    t.go_on()
    assert t.node == "hello" and "Secret." in [c.text for c in t.choices]
    t.choose([c for c in t.choices if c.text == "Secret."][0])
    money = adv.party.money
    assert t.node == "secret" and t.ctx.flag("told") is None
    t.go_on()
    assert t.done and adv.party.money == money and t.messages[-1] == "+5 " + adv.party.currency.name


def test_paying_giving_and_taking():
    t, adv = _talk()
    adv.party.money = 30
    potions = adv.party.inventory["potion"]
    t.choose([c for c in t.choices if c.text.startswith("Buy a potion")][0])
    assert adv.party.money == 20 and adv.party.inventory["potion"] == potions + 1 and t.node == "sold"
    adv.party.inventory["ether"] = 1
    t, _ = _talk(adv=adv)
    t.choose([c for c in t.choices if c.text.startswith("Give back")][0])
    assert "ether" not in adv.party.inventory


def test_branches_flags_met_and_fights():
    t, adv = _talk()
    t.choose([c for c in t.choices if c.text == "Insult them."][0])
    assert t.done and t.opened is None
    t, _ = _talk(adv=adv)
    assert t.node == "cross" and t.text == "Go away."               # the branch took us there
    t.choose(1)
    assert t.done and t.opened == ("fight", ["goblin"], "beat_them")
    tree = {"nodes": {"a": {"branch": [{"if": {"met": True}, "go": "b"}], "say": "Hi."}, "b": {"say": "Again!"}}}
    assert _talk(tree, adv, "Tobin")[0].text == "Hi."
    assert _talk(tree, adv, "Tobin")[0].text == "Again!"
    assert _talk(tree, adv, "Elwen")[0].text == "Hi."              # per person
    flag_store(adv.world.flags)["defeated:The Rat King"] = True
    tree = {"nodes": {"a": {"branch": [{"if": {"defeated": "The Rat King"}, "go": "b"}], "say": "Rats!"},
                      "b": {"say": "My lamp!"}}}
    assert _talk(tree, adv)[0].text == "My lamp!"


def test_conditions():
    t, adv = _talk({"nodes": {"a": {"say": ""}}})
    adv.party.money = 50
    adv.party.inventory["potion"] = 3
    h = t.holds
    assert h(None) and h({}) and h([])
    assert h({"money": 50}) and not h({"money": 51})
    assert h({"item": "potion", "count": 3}) and not h({"item": "potion", "count": 4})
    assert h({"not": {"flag": "x"}}) and not h({"flag": "x"})
    t.ctx.set_flag("x", "red")
    assert h({"flag": "x", "is": "red"}) and not h({"flag": "x", "is": "blue"})
    assert h({"any": [{"flag": "nope"}, {"money": 1}]}) and not h({"all": [{"flag": "nope"}, {"money": 1}]})
    assert h([{"money": 1}, {"item": "potion"}]) and h({"level": 1}) and not h({"level": 99})
    assert h({"quest": "foreman", "is": "new"}) and not h({"quest": "foreman"})


def test_quests_by_conversation():
    adv = Adventure(1)
    tree = {"nodes": {"a": {"say": "Help?", "choices": [{"text": "Yes", "do": {"quest": "slimes"}}]}}}
    t, _ = _talk(tree, adv)
    t.choose(0)
    assert adv.quests.status("slimes") in ("active", "ready") and t.messages[0].startswith("New quest")


def test_a_runaway_loop_stops():
    t, _ = _talk({"nodes": {"a": {"branch": [{"if": {}, "go": "b"}]}, "b": {"branch": [{"if": {}, "go": "a"}]}}})
    assert t.node in ("a", "b")


@pytest.mark.parametrize("tree, problem", [
    ([], "a conversation is"),
    ({"nodes": {}}, 'needs "nodes"'),
    ({"start": "nowhere", "nodes": {"a": {}}}, "starts at 'nowhere'"),
    ({"nodes": {"a": {"next": "b"}}}, "goes to 'b'"),
    ({"nodes": {"a": {"choices": [{"text": "x", "go": "zz"}]}}}, "answer 1 goes to 'zz'"),
    ({"nodes": {"a": {"choices": [{"go": "a"}]}}}, 'needs some "text"'),
    ({"nodes": {"a": {"do": {"teleport": 1}}}}, "unknown effect 'teleport'"),
    ({"nodes": {"a": {"do": {"give": "unicorn"}}}}, "unknown item 'unicorn'"),
    ({"nodes": {"a": {"do": {"pay": -3}}}}, "'pay' must be a whole number"),
    ({"nodes": {"a": {"do": {"fight": ["dragonfly"]}}}}, "unknown monster 'dragonfly'"),
    ({"nodes": {"a": {"do": {"shop": "nowhere"}}}}, "unknown shop 'nowhere'"),
    ({"nodes": {"a": {"do": {"quest": "nope"}}}}, "unknown quest 'nope'"),
    ({"nodes": {"a": {"do": {"shop": True, "inn": 4}}}}, "only one of shop"),
    ({"nodes": {"a": {"choices": [{"text": "x", "if": {"wished": True}}]}}}, "unknown condition 'wished'"),
    ({"nodes": {"a": {"branch": [{"if": {"quest": "foreman", "is": "maybe"}, "go": "a"}]}}}, "a quest is one of"),
    ({"nodes": {"a": {"say": 3}}}, '"say" is some text'),
    ({"nodes": {"a": {"says": "hi"}}}, "unknown field 'says'"),
])
def test_bad_conversations_are_explained(tree, problem):
    from hearthglyph.realm.maps import _check_talk
    assert any(problem in p for p in _check_talk(tree) if p.startswith("error")), _check_talk(tree)


def test_warnings():
    probs = check_dialogue({"nodes": {"a": {"say": "x", "choices": [{"text": "y", "if": {"flag": "f"}}], "next": "a"},
                                      "lost": {"say": "hello?"}}})
    assert any("never reached" in p for p in probs)
    assert any("both choices" in p for p in probs)
    assert any("may be none to give" in p for p in probs)
    assert not [p for p in check_dialogue(TREE) if p.startswith("error")]
    assert check_dialogue(from_lines(["Hi."])) == []


def _village(**extra):
    person = {"type": "npc", "x": 2, "y": 1, "name": "Mara", "lines": ["Hello."], **extra}
    return {"format": maps.FORMAT, "version": maps.VERSION, "key": "talky", "name": "Talky", "kind": "overworld", "tier": "meadow",
            "legend": {"#": "wall", ".": "grass"}, "rows": ["#####", "#...#", "#####"], "start": [1, 1],
            "things": [person]}


def test_map_files_hold_conversations():
    data = _village(dialogue="mara")
    data["dialogues"] = {"mara": TREE}
    assert not [p for p in maps.check(data) if p.startswith("error")]
    area, start = maps.map_to_area(maps.parse(data))
    mara = next(e for e in area.entities if e.kind == "npc")
    assert mara.data["dialogue"] == TREE and mara.data["dialogue_ref"] == "mara"
    back = maps.area_to_map(area, start)
    assert back["dialogues"] == {"mara": TREE} and back["things"][0]["dialogue"] == "mara"
    text = maps.dumps(back)
    assert '\n "dialogues": {\n   "mara": {' in text and json.loads(text)["dialogues"] == {"mara": TREE}
    inline = _village(dialogue={"nodes": {"a": {"do": {"give": "unicorn"}}}})
    assert any("npc at 2,1's conversation: node 'a': unknown item 'unicorn'" in p for p in maps.check(inline))
    assert any("isn't in \"dialogues\"" in p for p in maps.check(_village(dialogue="nobody")))
    bad = _village()
    bad["dialogues"] = {"mara": {"nodes": {"a": {"next": "b"}}}}
    assert any("conversation 'mara': node 'a' goes to 'b'" in p for p in maps.check(bad))


def _game(person):
    sc = ExploreScene(Adventure(1))
    app = App(sc, headless=(100, 32))
    app.step()
    sc.adv.area.entities.append(person)
    return app, sc


def test_talking_in_the_game():
    mara = npc((3, 3), "Mara", ["Hello."], shop="remedies")
    mara.data["dialogue"] = TREE
    app, sc = _game(mara)
    sc._interact(mara)
    app.step()
    talk = app.scene
    assert isinstance(talk, TalkScene) and "I'm Mara" in app.snapshot()
    labels = [i.label for i in talk.menu.items]
    assert labels[-1] == "Goodbye." and any(l.startswith("Let's trade") for l in labels)   # offered first thing
    talk._pick(talk.menu.items[0])                                  # tell me more
    app.step()
    assert "not much more" in app.snapshot() and talk.menu.items[0].label == "…"
    assert not any(i.label.startswith("Let's trade") for i in talk.menu.items)
    talk._pick(talk.menu.items[0])
    talk._pick(next(i for i in talk.menu.items if i.label == "Goodbye."))
    app.step()
    assert app.scene is sc and "Mara" in sc.adv.talked


def test_a_conversation_can_end_in_a_fight_that_sets_a_flag():
    from hearthglyph.realm.ui import BattleScene
    grump = npc((3, 3), "Grump", [])
    grump.data["dialogue"] = {"nodes": {"a": {"say": "Well?", "choices": [
        {"text": "Fight!", "do": {"fight": ["slime"], "won": "beat_grump"}}]}}}
    app, sc = _game(grump)
    sc._interact(grump)
    app.step()
    app.scene._pick(app.scene.menu.items[0])
    app.step()
    battle = app.scene
    assert isinstance(battle, BattleScene) and [e.key for e in battle.battle.enemies] == ["slime"]
    for e in battle.battle.enemies:
        e.hp = 0
    battle.battle.outcome = "victory"
    sc._last_battle = battle.battle
    app.pop(battle)
    app.step()
    assert flag_store(sc.adv.world.flags).get("beat_grump") is True and grump in sc.adv.area.entities


def test_hollis_talks_his_quest_through():
    mine = maps.map_to_area(maps.parse(maps.builtin("mine")))[0]
    hollis = next(e for e in mine.entities if e.name == "Hollis")
    app, sc = _game(hollis)
    adv = sc.adv
    sc._interact(hollis)
    app.step()
    talk = app.scene
    labels = [i.label for i in talk.menu.items]
    assert labels[0] == "What is this place?" and any(l.startswith("Stay the night") for l in labels)
    talk._pick(next(i for i in talk.menu.items if i.label == "Where did the miners go?"))
    talk._pick(next(i for i in talk.menu.items if i.label == "I'll stop it."))
    assert adv.quests.status("foreman") == "active"
    talk._pick(talk.menu.items[0])
    app.step()
    adv.party.money = 15
    sc._interact(hollis)
    app.step()
    assert "past the lava" in app.snapshot()


def test_story_flags_are_saved():
    adv = Adventure(1)
    flag_store(adv.world.flags)["hollis_round"] = True
    again = save.restore(json.loads(json.dumps(save.snapshot(adv))))
    assert flag_store(again.world.flags)["hollis_round"] is True


def test_the_sample_lamplighter_gives_once():
    from hearthglyph.realm.adventure import build_world, load_adventure
    from hearthglyph.realm.library import BUILTIN
    world = build_world(load_adventure(BUILTIN / "lamplighter"))
    lamp = next(e for a in world.areas.values() for e in a.entities if e.name == "The Lamplighter")
    adv = Adventure(1)
    t, _ = _talk(lamp.data["dialogue"], adv, lamp.name)
    potions = adv.party.inventory["potion"]
    t.choose(next(c for c in t.choices if c.text.startswith("Got anything")))
    assert adv.party.inventory["potion"] == potions + 1
    t, _ = _talk(lamp.data["dialogue"], adv, lamp.name)
    assert not any(c.text.startswith("Got anything") for c in t.choices)


def test_writing_a_conversation_in_the_editor():
    from hearthglyph.realm.talkedit import ConversationEditor, TryTalk
    data = _village()
    ed = MapEditor(data=data)
    app = App(ed, headless=(110, 34))
    app.step()
    ed.grid.move_to(2, 1)
    ed.person_talk()
    app.step()
    w = app.scene
    assert isinstance(w, ConversationEditor) and "Nothing wrong" in app.snapshot()
    assert json.loads("\n".join(w.area.lines))["nodes"]["hello"]["say"] == ["Hello."]   # starts from their lines
    w.area.lines[0] = "{oops"
    w._recheck()
    app.step()
    assert w.errors and "line 1" in app.snapshot()
    app.feed("ctrl+s")
    app.step()
    assert app.scene is w                                            # not with problems
    w.area.lines = json.dumps(TREE, indent=2).split("\n")
    w._recheck()
    app.feed("ctrl+t")
    app.step()
    assert isinstance(app.scene, TryTalk)
    app.scene._pick(next(i for i in app.scene.menu.items if i.label.startswith("Buy a potion")))
    app.step()
    assert "Got Potion." in app.snapshot()
    app.feed("escape")
    app.feed("ctrl+s")
    app.step()
    assert app.scene is ed and ed.thing_at(2, 1, ("npc",))["dialogue"] == TREE
    assert not [p for p in maps.check(ed.data()) if p.startswith("error")]
    ed.person_untalk()
    assert "dialogue" not in ed.thing_at(2, 1, ("npc",))
    ed.grid.history.undo()
    assert ed.thing_at(2, 1, ("npc",))["dialogue"] == TREE


def test_editing_a_named_conversation_keeps_it_named():
    from hearthglyph.realm.talkedit import ConversationEditor
    data = _village(dialogue="mara")
    data["dialogues"] = {"mara": from_lines(["Hi."])}
    ed = MapEditor(data=data)
    app = App(ed, headless=(110, 34))
    app.step()
    ed.grid.move_to(2, 1)
    ed.person_talk()
    w = app.scene
    assert isinstance(w, ConversationEditor)
    w.area.lines = json.dumps(TREE).split("\n")
    w._recheck()
    w.save()
    assert ed.dialogues["mara"] == TREE and ed.thing_at(2, 1, ("npc",))["dialogue"] == "mara"
    assert ed.data()["dialogues"] == {"mara": TREE}
    ed.grid.history.undo()
    assert ed.dialogues["mara"] == from_lines(["Hi."])
