"""How monsters fight: tactics, phases and reactions."""
from __future__ import annotations

import copy
import random

import pytest

from hearthglyph.realm.battle import Battle, Command
from hearthglyph.realm.bestiary import spawn
from hearthglyph.realm.content import content_problems
from hearthglyph.realm.rpg import WEAK, default_party
from hearthglyph.realm.tactics import choose, holds, pick_targets


def _battle(*keys, seed=1):
    party = default_party()
    foes = [spawn(k) for k in keys]
    return Battle(party, foes, random.Random(seed)), party.members, foes


def test_conditions():
    b, heroes, (foe,) = _battle("goblin")
    assert holds(b, foe, None) and holds(b, foe, {})
    foe.hp = foe.max_hp // 4
    assert holds(b, foe, {"hp_below": 0.3}) and not holds(b, foe, {"hp_above": 0.3})
    assert holds(b, foe, {"ally_hp_below": 0.3}) and not holds(b, foe, {"hero_hp_below": 0.5})
    heroes[0].hp = 1
    assert holds(b, foe, {"hero_hp_below": 0.5}) and holds(b, foe, {"allies_below": 2})
    assert not holds(b, foe, {"heroes_below": 3}) and holds(b, foe, {"hero_lacks": "poison"})
    heroes[1].affinities["fire"] = WEAK
    assert holds(b, foe, {"hero_weak_to": "fire"}) and not holds(b, foe, {"hero_weak_to": "ice"})
    assert holds(b, foe, {"self_lacks": "haste"}) and not holds(b, foe, {"self_has": "haste"})
    assert holds(b, foe, {"every": 1}) and not holds(b, foe, {"every": 2})
    foe.turns = 1
    assert holds(b, foe, {"every": 2}) and holds(b, foe, {"turn_at_least": 2}) and not holds(b, foe, {"phase": 1})
    assert holds(b, foe, [{"hp_below": 0.5}, {"every": 2}]) and not holds(b, foe, {"wished": True})


def test_targets():
    b, heroes, (foe, other) = _battle("goblin", "slime")
    heroes[1].hp = 3
    ab = __import__("hearthglyph.realm.rpg", fromlist=["ABILITIES"]).ABILITIES
    assert pick_targets(b, foe, "weakest_hero", ab["attack"]) == [heroes[1]]
    assert pick_targets(b, foe, "strongest_hero", ab["attack"]) == [max(heroes, key=lambda h: h.hp)]
    assert pick_targets(b, foe, "all_heroes", ab["attack"]) == heroes and pick_targets(b, foe, "self", ab["attack"]) == [foe]
    other.hp = 1
    assert pick_targets(b, foe, "weakest_ally", ab["dark_mend"]) == [other]
    assert pick_targets(b, foe, "weak_hero", ab["ember"]) == []
    heroes[2].affinities["fire"] = WEAK
    assert pick_targets(b, foe, "weak_hero", ab["ember"]) == [heroes[2]]
    assert pick_targets(b, foe, "attacker", ab["attack"], heroes[0]) == [heroes[0]]


def test_tactics_choose_in_order():
    b, heroes, (foe,) = _battle("shaman")
    foe.tactics = [{"if": {"hp_below": 0.5}, "use": "dark_mend", "on": "self"},
                   {"use": "wisp_flare", "on": "weakest_hero"}]
    heroes[2].hp = 5
    cmd = choose(b, foe)
    assert cmd.ability == "wisp_flare" and cmd.targets == [heroes[2]]
    foe.hp = 10
    assert choose(b, foe).ability == "dark_mend" and choose(b, foe).targets == [foe]
    foe.tactics = [{"use": "maul"}]                                   # not one of its abilities
    assert choose(b, foe) is None
    foe.tactics = [{"use": "wisp_flare", "chance": 0.0}]
    assert choose(b, foe) is None


def test_no_tactics_no_dice():
    b, _heroes, (foe,) = _battle("goblin")
    state = b.rng.getstate()
    assert choose(b, foe) is None and b.rng.getstate() == state


def test_the_clever_ai_heals_and_hits_weaknesses():
    b, heroes, (shaman, goblin) = _battle("shaman", "goblin")
    shaman.ai = "clever"
    goblin.hp = 2
    cmd = choose(b, shaman)
    assert cmd.ability == "dark_mend" and cmd.targets == [goblin]
    goblin.hp = goblin.max_hp
    assert choose(b, shaman) is None                                  # nobody weak to bolt yet
    heroes[0].affinities["bolt"] = WEAK
    cmd = choose(b, shaman)
    assert cmd.ability == "wisp_flare" and cmd.targets == [heroes[0]]


def test_enemy_turns_use_tactics_and_count():
    b, heroes, (foe,) = _battle("goblin")
    foe.tactics = [{"if": {"every": 2}, "use": "attack", "on": "weakest_hero"}]
    b._enemy_turn(foe)
    assert foe.turns == 1
    heroes[1].hp = 5
    ev = b._enemy_turn(foe)
    assert foe.turns == 2 and any(e.target is heroes[1] for e in ev if e.kind in ("damage", "miss"))


def test_phases():
    b, heroes, (foe,) = _battle("ogre")
    foe.phases = [{"at": 0.5, "say": "It roars!", "stats": {"atk": 2.0}, "abilities": ["attack", "maul"],
                   "tactics": [{"use": "maul"}], "status": "haste", "summon": ["slime", "slime"]},
                  {"at": 0.2, "say": "It staggers."}]
    atk = foe.atk
    ev = b.execute(Command("defend", heroes[0]))
    assert foe.phase == 0 and not [e for e in ev if e.kind == "phase"]
    foe.hp = foe.max_hp // 3
    ev = b.execute(Command("defend", heroes[1]))
    phases = [e for e in ev if e.kind == "phase"]
    assert phases and phases[0].text == "It roars!" and foe.phase == 1
    assert foe.atk == atk * 2 and foe.abilities == ["attack", "maul"] and foe.tactics == [{"use": "maul"}]
    assert foe.has("haste") and [e.key for e in b.enemies].count("slime") == 2
    assert any("joins the fight" in e.text for e in ev)
    foe.hp = 1
    ev = b.execute(Command("defend", heroes[2]))
    assert [e.text for e in ev if e.kind == "phase"] == ["It staggers."] and foe.phase == 2
    ev = b.execute(Command("defend", heroes[0]))
    assert not [e for e in ev if e.kind == "phase"]


def test_summons_stop_at_five():
    b, heroes, foes = _battle("goblin", "goblin", "goblin", "goblin")
    foes[0].phases = [{"at": 0.9, "summon": ["slime", "slime", "slime"]}]
    foes[0].hp = 1
    b.execute(Command("defend", heroes[0]))
    assert len([e for e in b.enemies if e.alive]) == 5


def test_reactions():
    b, heroes, (foe,) = _battle("ogre")
    foe.reactions = [{"when": "physical", "use": "attack", "on": "attacker", "say": "It lashes back!"}]
    kindle = heroes[0]
    hp, atb = kindle.hp, foe.atb
    ev = b.execute(Command("attack", kindle, [foe]))
    if any(e.kind == "damage" and e.target is foe for e in ev):
        assert any(e.text == "It lashes back!" for e in ev)
        assert any(e.target is kindle and e.kind in ("damage", "miss") for e in ev) and foe.atb == atb
    ev = b.execute(Command("ability", heroes[1], [foe], "ember"))
    assert not any(e.text == "It lashes back!" for e in ev)              # magic isn't physical
    foe.reactions = [{"when": "fire", "use": "attack", "chance": 0.0}]
    ev = b.execute(Command("ability", heroes[1], [foe], "ember"))
    assert not any(e.actor is foe and e.kind == "damage" for e in ev)
    assert hp >= kindle.hp


def test_reactions_by_type_and_when_an_ally_falls():
    b, heroes, (golem, slime) = _battle("golem", "slime")
    golem.reactions = [{"when": "blunt", "use": "attack", "on": "attacker", "say": "Clang!"}]
    slime.reactions = [{"when": "ally_down", "use": "bite", "say": "The slime shrieks!"}]
    ev = b.execute(Command("attack", heroes[0], [golem]))               # Kindle slashes
    assert not any(e.text == "Clang!" for e in ev)
    ev = b.execute(Command("attack", heroes[1], [golem]))               # Wren's staff is blunt
    if any(e.kind == "damage" and e.target is golem for e in ev):
        assert any(e.text == "Clang!" for e in ev)
    golem.hp = 1
    golem.reactions = []
    for _ in range(10):
        ev = b.execute(Command("attack", heroes[0], [golem]))
        if not golem.alive:
            break
    assert any(e.text == "The slime shrieks!" for e in ev)


def test_reactions_never_chain():
    b, heroes, (foe,) = _battle("ogre")
    foe.reactions = [{"when": "hit", "use": "attack"}]
    heroes[0].reactions = [{"when": "hit", "use": "attack"}]
    ev = b.execute(Command("attack", heroes[0], [foe]))
    assert sum(1 for e in ev if "counters" in e.text) <= 1


def test_ashmaw_has_phases_and_a_temper():
    b, heroes, (dragon,) = _battle("dragon")
    assert len(dragon.phases) == 2 and dragon.reactions[0]["when"] == "ice"
    dragon.hp = int(dragon.max_hp * 0.55)
    ev = b.execute(Command("defend", heroes[0]))
    assert any("magma answers" in e.text for e in ev if e.kind == "phase")


GOOD = {"name": "Brute", "look": "ogre", "stats": {"hp": 90, "atk": 15, "defense": 9, "mag": 3, "res": 4, "spd": 7,
                                                   "luck": 3},
        "abilities": ["attack", "maul"], "ai": "clever",
        "tactics": [{"if": {"hp_below": 0.5}, "use": "maul", "on": "weakest_hero"}],
        "phases": [{"at": 0.5, "say": "It's angry.", "stats": {"atk": 1.2}, "summon": ["slime"]}],
        "reactions": [{"when": "physical", "use": "attack", "on": "attacker", "chance": 0.3}]}


@pytest.mark.parametrize("change, problem", [
    ({"tactics": [{"use": "fireball"}]}, "unknown ability 'fireball'"),
    ({"tactics": [{"use": "bite"}]}, "isn't one of its abilities"),
    ({"tactics": [{"use": "maul", "if": {"hp_belw": 0.5}}]}, "did you mean 'hp_below'"),
    ({"tactics": [{"use": "maul", "if": {"hp_below": 5}}]}, "is a share"),
    ({"tactics": [{"use": "maul", "on": "the moon"}]}, '"on" is one of'),
    ({"tactics": [{"use": "maul", "chance": 2}]}, '"chance" is from 0 to 1'),
    ({"phases": [{"at": 1.5}]}, '"at" is a share'),
    ({"phases": [{"at": 0.3}, {"at": 0.6}]}, "isn't below the phase before"),
    ({"phases": [{"at": 0.5, "summon": ["unicorn"]}]}, "summons an unknown monster"),
    ({"phases": [{"at": 0.5, "stats": {"hp": 2}}]}, '"stats" multiplies'),
    ({"phases": [{"at": 0.5, "roar": True}]}, "unknown field 'roar'"),
    ({"reactions": [{"when": "sneezed", "use": "attack"}]}, '"when" is one of'),
    ({"reactions": [{"when": "hit", "use": "tickle"}]}, "unknown ability 'tickle'"),
    ({"ai": "genius"}, '"ai" is one of'),
])
def test_bad_tactics_are_explained(change, problem):
    m = copy.deepcopy(GOOD)
    m.update(change)
    probs = content_problems({"monsters": {"brute": m}})
    assert any(problem in p for p in probs), probs


def test_an_adventures_monster_fights_its_way():
    from hearthglyph.realm.content import register_content
    assert content_problems({"monsters": {"brute": GOOD}}) == []
    register_content({"monsters": {"brute": GOOD}})
    brute = spawn("brute")
    assert brute.ai == "clever" and brute.tactics == GOOD["tactics"] and brute.phases[0]["at"] == 0.5
    brute.tactics.append({"use": "attack"})
    assert spawn("brute").tactics == GOOD["tactics"]                     # each fight gets its own copy


def test_a_phase_change_shows_in_battle():
    from hearthglyph.realm.ui import Adventure, BattleScene
    from hearthglyph.term import App
    adv = Adventure(1)
    sc = BattleScene(adv, [spawn("dragon")])
    app = App(sc, headless=(110, 32))
    for _ in range(3):
        app.step(dt=0.1)
    sc.battle.paused = True
    dragon = sc.battle.enemies[0]
    dragon.hp = int(dragon.max_hp * 0.55)
    if sc.bfx.entrance is not None:
        sc.bfx.entrance.t = sc.bfx.entrance.duration
        app.step(dt=0.1)
    sc._run(Command("defend", sc.battle.heroes[0]))
    app.step(dt=0.05)
    assert "magma answers" in "".join(sc.log.lines) and len(sc.bfx) > 0 and sc.shake.trauma > 0
