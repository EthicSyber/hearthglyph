"""Front and back rows, ranged blows, row and spread targeting, and limit and combo moves."""
from __future__ import annotations

import random

from hearthglyph.realm.battle import Battle, Command, auto_command
from hearthglyph.realm.bestiary import spawn
from hearthglyph.realm.rpg import ABILITIES, Ability, default_party
from hearthglyph.realm.rules import Rules, describe_ability
from hearthglyph.term import App


def _battle(*keys, seed=1, rules=None):
    party = default_party()
    foes = [spawn(k) for k in keys]
    return Battle(party, foes, random.Random(seed), rules=rules), party.members, foes


def _hit(b, actor, target, ab=None, seed=5):
    """The damage one blow does, with the same dice each time."""
    b.rng = random.Random(seed)
    target.hp = target.max_hp
    b._physical(actor, target, ab or _plain(), 1.0)
    return target.max_hp - target.hp


def _plain(**kw):
    return Ability(**{"key": "attack", "name": "Attack", "kind": "physical", "target": "enemy", "power": 1.0,
                      "accuracy": 100, **kw})


def test_the_back_row_hits_and_is_hit_half_as_hard():
    b, heroes, (foe,) = _battle("ogre")
    kindle = heroes[0]
    front = _hit(b, kindle, foe)
    kindle.row = "back"
    assert abs(_hit(b, kindle, foe) - front * 0.5) <= 1
    kindle.row = "front"
    foe.row = "back"
    assert abs(_hit(b, kindle, foe) - front * 0.5) <= 1
    assert _hit(b, kindle, foe, _plain(ranged=True)) == front           # ranged blows reach it


def test_ranged_weapons_reach_the_back_row():
    from hearthglyph.realm.content import register_content
    register_content({"items": {"bow": {"name": "Bow", "kind": "weapon", "stats": {"atk": 0}, "dtype": "pierce",
                                        "ranged": True, "price": 10}}})
    b, heroes, (foe,) = _battle("ogre")
    kindle = heroes[0]
    kindle.equipment["weapon"] = "bow"
    assert kindle.ranged
    foe.row = "back"
    back = _hit(b, kindle, foe, ABILITIES["attack"])
    foe.row = "front"
    assert abs(back - _hit(b, kindle, foe, ABILITIES["attack"])) <= 1


def test_stepping_back_takes_a_turn_and_is_kept():
    b, heroes, _ = _battle("slime")
    ev = b.execute(Command("row", heroes[1]))
    assert heroes[1].row == "back" and ev[0].text == "Wren steps to the back row."
    b.execute(Command("row", heroes[1]))
    assert heroes[1].row == "front"
    from hearthglyph.realm import save
    from hearthglyph.realm.ui import Adventure
    import json
    adv = Adventure(1)
    adv.party.members[1].row = "back"
    again = save.restore(json.loads(json.dumps(save.snapshot(adv))))
    assert again.party.members[1].row == "back" and again.party.members[0].row == "front"


def test_row_and_spread_targeting():
    b, heroes, foes = _battle("goblin", "goblin", "bat")
    foes[2].row = "back"
    opts = b.target_options(heroes[0], "enemy_row")
    assert opts == [foes[:2], [foes[2]]]
    sweep = Ability("sweep", "Sweep", "physical", "enemy_row", 1.0, accuracy=100)
    ev = b._ability(heroes[0], sweep, foes[:2])
    assert {e.target.name for e in ev if e.kind == "damage"} == {foes[0].name, foes[1].name}
    for f in foes:
        f.hp = f.max_hp
    splash = Ability("splash", "Splash", "magic", "enemy_spread", 30, element="fire")
    ev = b._ability(heroes[1], splash, [foes[0]])
    dmg = {id(e.target): e.amount for e in ev if e.kind == "damage"}
    assert len(dmg) == 3 and dmg[id(foes[0])] > 1.6 * dmg[id(foes[1])]
    assert describe_ability(splash) == "Fire · severe · one foe, splashing the rest"
    assert describe_ability(sweep, "slash") == "Slash · medium · a row of foes"


def test_the_limit_gauge_fills_and_a_limit_is_used():
    b, heroes, (foe,) = _battle("ogre", rules=Rules(limit_hurt=2.0))
    kindle = heroes[0]
    assert kindle.charge == 0 and b.limit_for(kindle) is None
    kindle.hp = kindle.max_hp
    b._apply_damage(foe, kindle, kindle.max_hp // 4, "none")
    assert 45 <= kindle.charge <= 55
    b._apply_damage(foe, kindle, kindle.max_hp // 2, "none")
    assert kindle.charge == 100
    limit = b.limit_for(kindle)
    assert limit.key == "hearthfire" and limit.limit
    hp = foe.hp
    ev = b.execute(Command("limit", kindle, [foe], "hearthfire"))
    assert ev[0].kind == "limit" and ev[0].text == "Kindle: Hearthfire!" and foe.hp < hp
    assert kindle.charge == 0 and all(e.cause == "ability:hearthfire" for e in ev if e.kind != "ko")
    ev = b.execute(Command("limit", kindle, [foe], "hearthfire"))
    assert ev[0].text == "Kindle's limit isn't ready."


def test_hitting_fills_it_a_little_and_monsters_have_none():
    b, heroes, (foe,) = _battle("ogre")
    b._apply_damage(heroes[0], foe, 10, "none")
    assert heroes[0].charge == b.rules.limit_hit and foe.charge == 0


def test_combos_need_both_charged_and_spend_both():
    b, heroes, foes = _battle("slime", "slime")
    kindle, wren, sera = heroes
    kindle.charge = 100
    assert b.combo_for(kindle) is None
    wren.charge = 100
    move, partner = b.combo_for(kindle)
    assert move.key == "twin_flame" and partner is wren
    wren.atb = 100
    b.ready.append(wren)
    ev = b.execute(Command("combo", kindle, list(foes), "twin_flame"))
    assert ev[0].text == "Kindle and Wren: Twin Flame!"
    assert kindle.charge == wren.charge == 0 and wren.atb == 0 and wren not in b.ready
    sera.charge = 100
    assert b.combo_for(sera) is None and b.limit_for(sera).key == "sanctuary"


def test_auto_battle_uses_limits():
    b, heroes, foes = _battle("ogre")
    heroes[0].charge = 100
    assert auto_command(b, heroes[0]).kind == "limit"
    heroes[1].charge = 100
    assert auto_command(b, heroes[0]).kind == "combo"
    heroes[2].charge = 100
    assert auto_command(b, heroes[2]).kind != "limit"                 # nobody needs healing


def test_charge_starts_empty_each_battle():
    party = default_party()
    party.members[0].charge = 80
    Battle(party, [spawn("slime")], random.Random(1))
    assert party.members[0].charge == 0


def test_the_battle_menu_offers_limits_combos_and_rows():
    from hearthglyph.realm.ui import Adventure, BattleScene
    adv = Adventure(1)
    sc = BattleScene(adv, [spawn("slime")])
    app = App(sc, headless=(110, 32))
    for _ in range(3):
        app.step(dt=0.1)
    kindle, wren, _ = sc.battle.heroes
    kindle.charge = wren.charge = 100
    sc._open_command(kindle)
    labels = [i.label for i in sc.menu.items]
    assert labels[:2] == ["Limit: Hearthfire", "Combo: Twin Flame"] and "Row" in labels
    app.step(dt=0.05)
    assert "LIMIT" in app.snapshot()
    sc._on_command(next(i for i in sc.menu.items if i.value == "row"))
    assert kindle.row == "back"
    app.step(dt=0.05)
    assert "Back" in app.snapshot()
