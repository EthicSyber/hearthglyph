"""Turn-by-turn battles, battle speed, statuses and abilities written as data, and learning them."""
from __future__ import annotations

import random

import pytest

from hearthglyph.realm import maps
from hearthglyph.realm.battle import TURN_GAP, Battle, Command
from hearthglyph.realm.bestiary import BESTIARY, spawn
from hearthglyph.realm.content import content_problems, register_content, unregister_content
from hearthglyph.realm.dialogue import Conversation, PartyContext, check_dialogue
from hearthglyph.realm.rpg import ABILITIES, STATUS_EFFECTS, STATUSES, default_party
from hearthglyph.realm.ui import Adventure, BattleScene, ExploreScene, PauseScene, battle_settings
from hearthglyph.term import App

CONTENT = {
    "statuses": {
        "soaked": {"name": "Soaked", "color": "#6fb8ff", "description": "Slower; magic hurts more.",
                   "speed": 0.5, "taken": {"magic": 1.5}},
        "burning": {"name": "Burning", "color": "#ff7a3a", "hp": -0.1},
        "mending": {"name": "Mending", "hp": 0.1, "mp": 0.25, "harmful": False},
        "dazed": {"name": "Dazed", "skip": True, "wake": True},
        "frenzy": {"name": "Frenzy", "stats": {"atk": 2.0, "defense": 0.5}, "taken": {"physical": 2.0},
                   "harmful": False}},
    "abilities": {
        "drench": {"name": "Drench", "kind": "status", "target": "enemies", "mp": 4, "status": "soaked",
                   "status_turns": 3, "description": "Soak every foe."},
        "searing_claw": {"name": "Searing Claw", "kind": "physical", "target": "enemy", "scale": "light",
                         "dtype": "slash", "status": "burning", "chance": 1.0}},
    "monsters": {
        "eel": {"name": "Bog Eel", "look": "slime", "stats": {"hp": 40, "atk": 12, "defense": 6, "mag": 5, "res": 5,
                                                             "spd": 9, "luck": 4},
                "abilities": ["attack", "searing_claw"], "tactics": [{"use": "searing_claw"}]}},
}


@pytest.fixture
def content():
    assert content_problems(CONTENT) == []
    register_content(CONTENT)
    yield
    unregister_content()


def _battle(*keys, mode="wait", seed=1, speed=1.0):
    party = default_party()
    return Battle(party, [spawn(k) for k in keys], random.Random(seed), mode=mode, speed=speed), party.members


# ------------------------------------------------------------------ turns
def _until(b, n=200):
    """Run a turn battle until a hero needs a command; returns what happened."""
    ev = []
    for _ in range(n):
        ev += b.tick(TURN_GAP)
        if b.next_ready() is not None or b.over:
            break
    return ev


def test_turns_go_in_rounds_fastest_first():
    b, heroes = _battle("slime", "bat", mode="turn")
    b._new_round()
    speeds = [c.stat("spd") for c in b.order]
    assert b.round == 1 and len(speeds) == 5 and speeds[0] == max(speeds) and speeds[-1] == min(speeds)
    acted = set()
    for _ in range(40):
        hero = b.next_ready()
        if hero is not None:
            acted.add(hero.name)
            b.execute(Command("defend", hero))
        b.tick(TURN_GAP)
        if b.round > 1:
            break
    assert acted == {h.name for h in heroes} and b.round == 2


def test_turns_wait_for_the_hero_and_the_gap_scales_with_speed():
    b, heroes = _battle("ogre", mode="turn", speed=2.0)
    _until(b)
    hero = b.next_ready()
    assert hero is not None and hero.atb == 100
    assert b.tick(10.0) == [] and b.next_ready() is hero               # nothing moves while they choose
    b.execute(Command("defend", hero))
    assert b._gap == TURN_GAP
    assert b.tick(TURN_GAP / 2 - 0.01) == [] and b._gap > 0           # twice as fast: half the wait
    b.tick(0.02)
    assert b._gap == TURN_GAP or b.next_ready() is not None             # the next fighter has gone


def test_haste_twice_a_round_slow_every_other():
    b, (kindle, wren, sera) = _battle("slime", mode="turn")
    kindle.statuses["haste"] = 9
    wren.statuses["slow"] = 9
    b._new_round()
    names = [c.name for c in b.order]
    assert names.count("Kindle") == 2 and names[-1] == "Kindle" and names.count("Wren") == 1
    b._new_round()
    assert "Wren" not in [c.name for c in b.order]


def test_sleepers_lose_their_turn():
    b, heroes = _battle("slime", mode="turn")
    for c in heroes + b.enemies:
        c.statuses["sleep"] = 9
    ev = []
    for _ in range(4):
        ev += b.tick(TURN_GAP)
    assert [e.text for e in ev if e.kind == "info"][:4] and all(e.text.endswith("is fast asleep.") for e in ev
                                                               if e.kind == "info")
    assert b.next_ready() is None and b.round == 1


def test_a_bad_mode_is_refused():
    with pytest.raises(ValueError, match="turn"):
        _battle("slime", mode="sideways")


def test_battle_speed_fills_the_gauges_faster():
    slow, _ = _battle("slime", speed=1.0)
    fast, _ = _battle("slime", speed=2.0)
    a, b = slow.heroes[0], fast.heroes[0]
    a.atb = b.atb = 0
    slow.tick(0.2)
    fast.tick(0.2)
    assert b.atb == pytest.approx(a.atb * 2)


def test_settings_choose_the_mode_and_speed():
    assert battle_settings({}) == ("wait", 1.0)
    assert battle_settings({"battle_mode": "turn", "battle_speed": "fast"}) == ("turn", 1.5)
    assert battle_settings({"battle_mode": "bogus", "battle_speed": "warp"}) == ("wait", 1.0)
    adv = Adventure(1)
    prefs = {}
    ex = ExploreScene(adv, prefs)
    app = App(ex, headless=(100, 30))
    app.step()
    pause = PauseScene(ex)
    app.push(pause)
    pause._pick(next(i for i in pause.menu.items if i.value == "battle_mode"))
    pause._pick(next(i for i in pause.menu.items if i.value == "battle_speed"))
    assert prefs["battle_mode"] == "turn" and prefs["battle_speed"] == "fast"
    app.step()
    assert "turn by turn" in app.snapshot() and "fast" in app.snapshot()
    app.pop(pause)
    ex.start_fight(["slime"])
    sc = app.scene
    assert isinstance(sc, BattleScene) and sc.battle.mode == "turn" and sc.battle.speed == 1.5
    for _ in range(30):
        app.step(dt=0.1)
    assert "Round 1" in app.snapshot()


# -------------------------------------------------------- statuses as data
def test_statuses_change_stats_speed_and_damage_taken(content):
    b, (kindle, wren, _) = _battle("slime")
    atk, defense = kindle.stat("atk"), kindle.stat("defense")
    kindle.statuses["frenzy"] = 3
    assert kindle.stat("atk") == round(atk * 2) and kindle.stat("defense") == round(defense * 0.5)
    assert b._taken(kindle, "physical") == 2.0 and b._taken(kindle, "magic") == 1.0
    wren.statuses["soaked"] = 3
    assert wren.speed_factor() == 0.5 and b._taken(wren, "magic") == 1.5
    wren.statuses["haste"] = 3
    assert wren.speed_factor() == 0.75


def test_statuses_hurt_heal_and_restore_each_turn(content):
    b, (kindle, wren, _) = _battle("slime")
    kindle.statuses["burning"] = 2
    ev = b._end_turn_statuses(kindle)
    assert kindle.hp == kindle.max_hp - round(kindle.max_hp * 0.1)
    assert any(e.text == f"Kindle takes {round(kindle.max_hp * 0.1)} damage from Burning." for e in ev)
    wren.hp, wren.mp = 10, 0
    wren.statuses["mending"] = 1
    ev = b._end_turn_statuses(wren)
    assert wren.hp == 10 + round(wren.max_hp * 0.1) and wren.mp == round(wren.max_mp * 0.25)
    assert "mending" not in wren.statuses and ev[-1].text == "Wren's Mending wears off."
    kindle.hp = 1
    kindle.statuses["burning"] = 2
    ev = b._end_turn_statuses(kindle)
    assert not kindle.alive and ev[-1].text == "Kindle succumbs to Burning!"


def test_a_skipping_status_loses_turns_until_hit(content):
    b, (kindle, *_), = _battle("slime")
    (slime,) = b.enemies
    kindle.statuses["dazed"] = 5
    assert kindle.cannot_act()
    kindle.atb = 99.99
    ev = b.tick(0.5)
    assert any(e.text == "Kindle can't move." for e in ev) and kindle not in b.ready
    ev = b._apply_damage(slime, kindle, 3, "none")
    assert "dazed" not in kindle.statuses and ev[-1].text == "Kindle shakes off Dazed!"
    slime.boss = True
    assert b._inflict(slime, "dazed", 3)[0].text.endswith("shrugs it off.")


def test_harmful_or_not_and_cleared_after_a_win(content):
    b, (kindle, wren, _) = _battle("slime")
    assert b._inflict(kindle, "burning", 2)[0].text == "Kindle is afflicted with Burning."
    assert b._inflict(wren, "frenzy", 2)[0].text == "Wren gains Frenzy."
    b.enemies[0].hp = 0
    b._check_end([])
    assert b.outcome == "victory" and not kindle.statuses and not wren.statuses


def test_abilities_from_the_adventure_in_battle(content):
    b, heroes = _battle("eel")
    eel = b.enemies[0]
    ev = b._enemy_turn(eel)
    assert any("Searing Claw" in e.text for e in ev)
    hit = [e.target for e in ev if e.kind == "damage"]
    assert hit and hit[0].has("burning")
    wren = heroes[1]
    wren.abilities.append("drench")
    ev = b.execute(Command("ability", wren, [eel], "drench"))
    assert eel.has("soaked") and any(e.cause == "ability:drench" for e in ev)


# --------------------------------------------------------- adventure files
def test_content_registers_and_unregisters_them(content):
    assert STATUSES["soaked"][0] == "Soaked" and STATUS_EFFECTS["burning"].hp == -0.1
    assert ABILITIES["drench"].target == "enemies" and ABILITIES["searing_claw"].power == 0.75
    assert BESTIARY["eel"].abilities == ("attack", "searing_claw")
    unregister_content()
    assert "soaked" not in STATUSES and "burning" not in STATUS_EFFECTS and "drench" not in ABILITIES


def test_the_rest_of_the_content_can_use_them():
    data = {**CONTENT, "items": {"soak_flask": {"name": "Soak Flask", "kind": "consumable", "target": "enemies",
                                                 "status": "soaked", "price": 10},
                                  "dry_towel": {"name": "Towel", "kind": "consumable", "cures": ["soaked"]}}}
    assert content_problems(data) == []
    assert "soaked" not in STATUSES and "drench" not in ABILITIES                  # only while checking


@pytest.mark.parametrize("change, problem", [
    ({"statuses": {"poison": {"name": "Mine"}}}, "status 'poison' is one of the game's own"),
    ({"statuses": {"wet": {"name": "Wet", "hp": -2}}}, "'hp' must be a number, -1 or more (up to 1)"),
    ({"statuses": {"wet": {"name": "Wet", "stats": {"charm": 2}}}}, '"stats" multiplies'),
    ({"statuses": {"wet": {"name": "Wet", "wake": True}}}, '"wake" goes with "skip"'),
    ({"statuses": {"wet": {"name": "Wet", "taken": {"fire": 2}}}}, '"taken" multiplies'),
    ({"statuses": {"wet": {"name": "Wet", "colour": "#000000"}}}, "unknown field 'colour' (did you mean 'color'?)"),
    ({"abilities": {"ember": {"name": "Ember", "kind": "magic", "target": "enemy", "power": 9}}},
     "ability 'ember' is one of the game's own"),
    ({"abilities": {"zap": {"name": "Zap", "kind": "drain", "target": "enemy", "power": 9}}}, '"kind" is one of'),
    ({"abilities": {"zap": {"name": "Zap", "kind": "magic", "target": "everyone", "power": 9}}}, '"target" is one of'),
    ({"abilities": {"zap": {"name": "Zap", "kind": "magic", "target": "enemy"}}}, "say how hard it hits"),
    ({"abilities": {"zap": {"name": "Zap", "kind": "magic", "target": "enemy", "scale": "huge"}}}, '"scale" is one of'),
    ({"abilities": {"zap": {"name": "Zap", "kind": "status", "target": "enemy", "status": "wet"}}},
     "unknown status 'wet'"),
    ({"abilities": {"zap": {"name": "Zap", "kind": "physical", "target": "enemy", "power": 1, "hits": 0}}},
     "'hits' must be a whole number, 1 or more"),
    ({"monsters": {"eel": {**CONTENT["monsters"]["eel"], "abilities": ["attack", "zapper"]}}},
     "unknown ability 'zapper'"),
])
def test_bad_statuses_and_abilities_are_explained(change, problem):
    data = {**CONTENT, **change}
    probs = content_problems(data)
    assert any(problem in p for p in probs), probs


# ------------------------------------------------------------- learning
def test_a_conversation_teaches_an_ability(content):
    adv = Adventure(1)                     # (Ashen Deep takes out an adventure's things: put them back)
    register_content(CONTENT)
    ctx = PartyContext(adv)
    tree = {"start": "a", "nodes": {"a": {"say": "Watch.", "choices": [
        {"text": "Teach Wren", "do": {"learn": "drench", "who": "wren"}, "go": "b"}]},
        "b": {"say": "Now everyone.", "do": {"learn": "drench"}}}}
    assert check_dialogue(tree) == []
    talk = Conversation(tree, ctx, "Sage")
    talk.choose(talk.choices[0])
    names = {h.name: h for h in adv.party.members}
    assert all("drench" in h.abilities for h in names.values())
    assert talk.messages == ["Wren learns Drench!", "Kindle learns Drench!", "Sera learns Drench!"]
    assert ABILITIES["drench"] in names["Kindle"].known_abilities()


def test_learning_by_job_and_bad_lessons(content):
    adv = Adventure(1)
    register_content(CONTENT)
    assert PartyContext(adv).learn("drench", "cleric") == ["Sera learns Drench!"]
    tree = {"start": "a", "nodes": {"a": {"say": "x", "do": [{"learn": "unicorn"}, {"learn": "hearthfire"},
                                                              {"learn": "drench", "who": ""}]}}}
    probs = check_dialogue(tree)
    assert any("unknown ability 'unicorn'" in p for p in probs)
    assert any("'hearthfire' is a limit move" in p for p in probs)
    assert any('"who" names a hero or a job' in p for p in probs)


def test_an_event_teaches_too(content):
    from hearthglyph.realm.events import check_events
    data = {"format": maps.FORMAT, "version": maps.VERSION, "key": "hall", "name": "Hall", "kind": "dungeon",
            "tier": "deep1", "legend": {"#": "wall", ".": "floor"}, "rows": ["#####", "#...#", "#####"],
            "start": [1, 1], "things": []}
    ok = [{"when": {"enter": True}, "do": [{"say": "The water speaks.", "who": "The Pool"},
                                           {"learn": "drench", "who": "Wren"}]}]
    assert check_events(ok, data) == []
    bad = [{"when": {"enter": True}, "do": {"who": "Wren", "give": "potion"}}]
    assert any('"who" names who says it' in p for p in check_events(bad, data))
    data["events"] = ok
    area, start = maps.map_to_area(maps.parse(data))
    adv = Adventure(1)
    register_content(CONTENT)
    adv.world.areas["hall"] = area
    adv.area_key, adv.pos = "hall", start
    app = App(ExploreScene(adv), headless=(100, 30))
    for _ in range(3):
        app.step()
    while app.scene.__class__.__name__ == "SayScene":
        app.feed("enter")
        app.step()
    wren = next(h for h in adv.party.members if h.name == "Wren")
    kindle = adv.party.members[0]
    assert "drench" in wren.abilities and "drench" not in kindle.abilities


def test_learned_abilities_are_kept_in_the_save(content):
    import json

    from hearthglyph.realm import save
    adv = Adventure(1)
    adv.party.members[1].abilities.append("drench")
    again = save.restore(json.loads(json.dumps(save.snapshot(adv))))
    assert "drench" in again.party.members[1].abilities


def test_auto_battle_uses_abilities_of_your_own():
    from hearthglyph.realm import Combatant, Party, ability, auto_command
    from hearthglyph.realm.rpg import ABILITIES
    made = [ability("patch", "Patch", "heal", "ally", 30, mp=2), ability("rally_cry", "Rally Cry", "heal", "allies", 20, mp=4),
            ability("raise", "Raise", "revive", "ally_dead", 0.5, mp=6),
            ability("haymaker", "Haymaker", "physical", "enemy", 2.0, mp=3, hits=2)]
    try:
        a = Combatant("A", max_hp=100, hp=100, max_mp=30, mp=30, is_hero=True,
                      abilities=["attack", "patch", "rally_cry", "raise", "haymaker"])
        b_ = Combatant("B", max_hp=100, hp=100, is_hero=True)
        c = Combatant("C", max_hp=100, hp=100, is_hero=True)
        b = Battle(Party([a, b_, c]), [spawn("slime")], random.Random(1))
        assert auto_command(b, a).ability == "haymaker"
        b_.hp = 20
        cmd = auto_command(b, a)
        assert (cmd.ability, cmd.targets) == ("patch", [b_])
        c.hp = 10
        assert auto_command(b, a).ability == "rally_cry"
        c.hp = 0
        cmd = auto_command(b, a)
        assert (cmd.ability, cmd.targets) == ("raise", [c])
    finally:
        for ab in made:
            ABILITIES.pop(ab.key)
