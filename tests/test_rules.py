"""The damage model: rules as data (the usual numbers by default), attack types and their
affinities, the damage scale, and what abilities can say about how they hit."""
from __future__ import annotations

import json
import random

import pytest

from hearthglyph.realm.adventure import check_adventure, write_sample
from hearthglyph.realm.battle import Battle
from hearthglyph.realm.bestiary import spawn
from hearthglyph.realm.rpg import ABILITIES, Ability, default_party, make_hero
from hearthglyph.realm.rules import (DEFAULT, MAGIC_SCALE, SCALE, Rules, describe_ability, rules_problems,
                                     scale_name)


def _battle(foes, rules=None, seed=1):
    party = default_party()
    return Battle(party, foes, random.Random(seed), rules=rules), party


def test_the_usual_rules_are_the_old_numbers():
    r = Rules()
    assert (r.phys_attack, r.phys_defense, r.phys_level, r.phys_spread) == (1.6, 0.7, 0.04, 0.1)
    assert (r.mag_magic, r.mag_resist, r.mag_level, r.mag_spread) == (1.2, 0.6, 0.05, 0.08)
    assert (r.crit_base, r.crit_luck, r.crit_multiplier) == (0.03, 0.004, 1.6)
    assert (r.evade_base, r.evade_speed, r.blind_evade) == (0.04, 0.006, 0.5)
    assert (r.protect, r.shell, r.guard, r.weak, r.resist) == (0.67, 0.67, 0.5, 2.0, 0.5)
    assert Rules.from_dict(None) is DEFAULT and DEFAULT.to_dict() == {}
    tuned = Rules.from_dict({"crit_multiplier": 2, "type_weak": 2.0})
    assert tuned.crit_multiplier == 2.0 and tuned.to_dict() == {"crit_multiplier": 2.0, "type_weak": 2.0}


def test_a_plain_hit_works_out_exactly_as_before():
    """The old formula, worked out by hand with the same dice, matches the engine's."""
    foe = spawn("goblin")
    b, party = _battle([foe], seed=7)
    kindle = party.members[0]
    rng = random.Random()
    rng.setstate(b.rng.getstate())                     # the same dice, from here on
    evade = 0.04 + max(0, foe.stat("spd") - kindle.stat("spd")) * 0.006
    assert rng.random() >= evade
    base = max(1.0, kindle.stat("atk") * 1.6 - foe.stat("defense") * 0.7) * (1 + kindle.level * 0.04)
    base *= rng.uniform(0.9, 1.1)
    if rng.random() < 0.03 + kindle.stat("luck") * 0.004:
        base *= 1.6
    hp = foe.hp
    b._physical(kindle, foe, ABILITIES["attack"])
    assert hp - foe.hp == max(1, int(base))


def test_bad_rules_are_explained():
    assert rules_problems([]) == ['"rules" maps names to numbers, like {"crit_multiplier": 2.0}']
    assert "did you mean 'crit_multiplier'" in rules_problems({"crit_mult": 2})[0]
    assert "must be a number" in rules_problems({"guard": "half"})[0]
    assert "must be a number" in rules_problems({"guard": -1})[0]
    assert "is a chance" in rules_problems({"evade_base": 3})[0]
    assert rules_problems({"weak": 3, "phys_attack": 2}) == []


def test_attack_types():
    kindle, wren, sera = default_party().members
    assert (kindle.attack_type(), wren.attack_type(), sera.attack_type()) == ("slash", "blunt", "blunt")
    assert make_hero("Pip", "rogue").attack_type() == "pierce"
    wren.equipment["weapon"] = "bronze_sword"
    assert wren.attack_type() == "slash"
    assert kindle.attack_type(ABILITIES["maul"]) == "blunt" and kindle.attack_type(ABILITIES["power_strike"]) == "slash"
    assert spawn("bat").attack_type() == "pierce" and spawn("slime").attack_type() == "blunt"


def test_types_meet_affinities_gently():
    golem, slime, shade = spawn("golem"), spawn("slime"), spawn("shade")
    b, _ = _battle([golem])
    assert b.affinity(golem, "none", "blunt") == 1.5 and b.affinity(golem, "none", "slash") == 1.0
    assert b.affinity(slime, "none", "pierce") == 0.75
    assert b.affinity(shade, "none", "blunt") == 0.5                 # resists anything physical
    assert b.affinity(golem, "ice", "") == 2.0 and b.affinity(golem, "fire", "") == -1.0
    harsh, _ = _battle([golem], Rules(type_weak=2.0, weak=3.0))
    assert harsh.affinity(golem, "none", "blunt") == 2.0 and harsh.affinity(golem, "ice") == 3.0
    sk = spawn("skeleton")
    assert b.affinity(sk, "none", "blunt") == 1.5 and b.affinity(sk, "none", "pierce") == 0.75


def test_a_staff_cracks_a_golem():
    golem = spawn("golem")
    b, party = _battle([golem], seed=3)
    wren = party.members[1]
    ev = []
    for _ in range(20):
        ev += [e for e in b._physical(wren, golem, ABILITIES["attack"]) if e.kind == "damage"]
        golem.hp = golem.max_hp
    assert ev and all("super effective" in e.text or "Critical" in e.text for e in ev)


def _ab(**kw) -> Ability:
    base = dict(key="test_move", name="Test", kind="physical", target="enemy", power=1.0)
    return Ability(**{**base, **kw})


def test_hits_accuracy_crits_pierce_fixed_and_percent():
    foe = spawn("ogre", 3.0)
    b, party = _battle([foe], seed=2)
    kindle = party.members[0]
    ev = b._physical(kindle, foe, _ab(hits=3, accuracy=10))
    assert [e.kind for e in ev].count("damage") == 3
    miss = b._physical(kindle, foe, _ab(accuracy=0, status="poison", chance=1.0))
    assert [e.kind for e in miss] == ["miss"] and not foe.has("poison")
    assert all("Critical" in e.text for e in b._physical(kindle, foe, _ab(crit=1.0)) if e.kind == "damage")
    foe.hp = foe.max_hp
    a = random.Random(5)
    b.rng = a
    plain = foe.hp - (b._physical(kindle, foe, _ab()) and foe.hp)
    foe.hp = foe.max_hp
    b.rng = random.Random(5)
    pierced = foe.hp - (b._physical(kindle, foe, _ab(pierce=1.0)) and foe.hp)
    assert pierced > plain
    foe.hp = 400
    b._physical(kindle, foe, _ab(fixed=50, accuracy=10))
    assert foe.hp == 350
    b._physical(kindle, foe, _ab(percent=0.5, accuracy=10))
    assert foe.hp == 175
    weak = spawn("golem")
    b._physical(party.members[1], weak, _ab(fixed=20, accuracy=10))
    assert weak.max_hp - weak.hp == 30                               # blunt, ×1.5
    b._magic_damage(party.members[1], weak, 0, "ice", _ab(kind="magic", fixed=10))
    assert weak.max_hp - weak.hp == 50                               # ice, ×2


def test_hits_stop_when_the_foe_falls():
    foe = spawn("slime")
    b, party = _battle([foe], seed=2)
    foe.hp = 1
    ev = b._physical(party.members[0], foe, _ab(hits=5, accuracy=10))
    assert [e.kind for e in ev].count("damage") == 1 and not foe.alive


def test_the_damage_scale():
    assert _ab(scale="heavy").power == SCALE["heavy"] == 1.5
    assert _ab(kind="magic", scale="severe").power == MAGIC_SCALE["severe"]
    assert scale_name(1.7) == "heavy" and scale_name(0.75) == "light" and scale_name(2.2) == "severe"
    assert scale_name(14, magic=True) == "medium" and scale_name(22, magic=True) == "heavy"


def test_abilities_say_how_they_hit():
    A = ABILITIES
    assert describe_ability(A["ember"]) == "Fire · medium · one foe"
    assert describe_ability(A["inferno"]) == "Fire · heavy · all foes"
    assert describe_ability(A["cleave"]) == "Slash · light · all foes"
    assert describe_ability(A["power_strike"], "slash") == "Slash · heavy · one foe"
    assert describe_ability(A["mend"]) == "Heal 30 · one ally"
    assert describe_ability(A["purify"]) == "Cure · one ally"
    assert describe_ability(A["venom_edge"]) == "Pierce · medium · one foe · poison 80%"
    assert describe_ability(A["rally"]) == "Protect · the party"
    assert describe_ability(_ab(hits=3, pierce=0.5, accuracy=0.8, crit=0.2), "blunt") == \
        "Blunt · medium ×3 · one foe · pierces 50% · 80% to hit · +20% crit"
    assert describe_ability(_ab(fixed=50)) == "Physical · 50 damage · one foe"
    assert describe_ability(_ab(percent=0.25)) == "Physical · 25% of HP · one foe"


def test_adventures_can_change_the_rules(tmp_path):
    from hearthglyph.realm.ui import Adventure, BattleScene
    write_sample(tmp_path / "quest")
    path = tmp_path / "quest" / "adventure.json"
    data = json.loads(path.read_text("utf-8"))
    data["rules"] = {"crit_multiplier": 3.0, "crit_mult": 1}
    assert any("did you mean" in p for p in check_adventure({**data, "_dir": str(tmp_path / "quest")}))
    data["rules"] = {"crit_multiplier": 3.0}
    path.write_text(json.dumps(data), "utf-8")
    adv = Adventure(1, source=str(tmp_path / "quest"))
    assert adv.rules.crit_multiplier == 3.0
    assert BattleScene(adv, [spawn("slime")]).battle.rules.crit_multiplier == 3.0
    assert Adventure(1).rules is DEFAULT


def test_the_battle_menu_says_what_a_skill_does():
    from hearthglyph.realm.ui import Adventure, BattleScene
    from hearthglyph.term import App
    adv = Adventure(1)
    sc = BattleScene(adv, [spawn("slime")])
    app = App(sc, headless=(110, 32))
    sc.battle.paused = True
    hero = sc.battle.heroes[0]
    hero.atb = 100
    sc.battle.ready.append(hero)
    for _ in range(3):
        app.step(dt=0.1)
    app.feed("s")
    app.step()
    assert "Slash · heavy · one foe" in app.snapshot()


@pytest.mark.parametrize("key", list(ABILITIES))
def test_every_ability_describes_itself(key):
    assert describe_ability(ABILITIES[key], "slash")
