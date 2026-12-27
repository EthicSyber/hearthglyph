"""Deckbuilding battles and runs (hearthglyph.engine.deck), with no screen."""
import copy

import pytest

from hearthglyph.engine.deck import (Battle, Card, CardInst, Effect, Run, attack_damage, describe, load_catalog,
                                     Fighter)
from hearthglyph.errors import HearthValueError

DATA = {
    "title": "Test",
    "hp": 50, "gold": 100,
    "cards": [
        {"key": "strike", "name": "Strike", "cost": 1, "rarity": "starter", "effects": [{"do": "damage", "n": 6}],
         "upgrade": {"effects": [{"do": "damage", "n": 9}]}},
        {"key": "guard", "name": "Guard", "cost": 1, "kind": "skill", "rarity": "starter",
         "effects": [{"do": "block", "n": 5}]},
        {"key": "sweep", "name": "Sweep", "cost": 1, "effects": [{"do": "damage", "n": 4, "to": "all"}]},
        {"key": "twin", "name": "Twin", "cost": 1, "effects": [{"do": "damage", "n": 3, "times": 2}]},
        {"key": "expose", "name": "Expose", "cost": 1, "kind": "skill", "rarity": "uncommon",
         "effects": [{"do": "status", "status": "exposed", "n": 2}]},
        {"key": "focus", "name": "Focus", "cost": 1, "kind": "power", "rarity": "uncommon",
         "effects": [{"do": "status", "status": "charge", "n": 2, "to": "self"}]},
        {"key": "rush", "name": "Rush", "cost": 0, "kind": "skill", "rarity": "rare", "exhaust": True,
         "effects": [{"do": "draw", "n": 2}, {"do": "energy", "n": 1}]},
        {"key": "thorns", "name": "Thorns", "cost": 1, "kind": "power", "rarity": "rare",
         "effects": [{"do": "status", "status": "spikes", "n": 3, "to": "self"}]},
    ],
    "foes": [
        {"key": "grunt", "name": "Grunt", "hp": [20, 20], "moves": [
            {"name": "Swing", "effects": [{"do": "damage", "n": 5}]},
            {"name": "Brace", "effects": [{"do": "block", "n": 6}]}]},
        {"key": "hexer", "name": "Hexer", "hp": 14, "pattern": "random", "moves": [
            {"name": "Hex", "effects": [{"do": "status", "status": "drained", "n": 1}]},
            {"name": "Sting", "effects": [{"do": "damage", "n": 2, "times": 3}]},
            {"name": "Rally", "effects": [{"do": "status", "status": "charge", "n": 1}]}]},
        {"key": "warden", "name": "Warden", "hp": 60, "moves": [
            {"name": "Crush", "effects": [{"do": "damage", "n": 12}]},
            {"name": "Scorch", "effects": [{"do": "status", "status": "burn", "n": 3}, {"do": "block", "n": 8}]}]},
    ],
    "starter": ["strike"] * 5 + ["guard"] * 4,
    "encounters": {"battle": [["grunt"], ["hexer", "hexer"]], "elite": [["grunt", "hexer"]], "boss": [["warden"]]},
}


def catalog():
    return load_catalog(copy.deepcopy(DATA))


def deck_of(cat, *keys):
    return [CardInst(cat.cards[k], False, i) for i, k in enumerate(keys)]


def test_a_catalog_reads_and_names_its_mistakes():
    cat = catalog()
    assert len(cat.cards) == 8 and cat.hp == 50 and cat.foes["grunt"].hp == (20, 20)
    assert cat.cards["focus"].kind == "power" and not cat.cards["focus"].targets and cat.cards["strike"].targets
    for change, message in [
        (lambda d: d["cards"][0].update(cost=12), "cost"),
        (lambda d: d["cards"][0]["effects"].append({"do": "fly"}), "isn't something"),
        (lambda d: d["cards"][1]["effects"].append({"do": "status", "status": "sleepy", "n": 1}), "isn't a status"),
        (lambda d: d["foes"][0].update(moves=[]), "needs at least one move"),
        (lambda d: d["starter"].append("nope"), "no card called"),
        (lambda d: d["encounters"].update(elite=[["dragon"]]), "elite fight"),
        (lambda d: d["cards"].append(dict(d["cards"][0])), "two cards"),
    ]:
        bad = copy.deepcopy(DATA)
        change(bad)
        with pytest.raises(HearthValueError, match=message):
            load_catalog(bad)


def test_cards_describe_themselves_and_upgrade():
    cat = catalog()
    assert cat.cards["sweep"].describe() == "Deal 4 damage to every enemy."
    assert cat.cards["twin"].describe() == "Deal 3 damage 2 times."
    assert cat.cards["rush"].describe() == "Draw 2 cards. Gain 1 energy. Exhaust."
    up = cat.cards["strike"].upgraded()
    assert up.name == "Strike+" and up.effects[0].n == 9 and cat.cards["strike"].effects[0].n == 6
    assert describe([Effect("status", 2, status="charge", to="self")]) == "Gain 2 charge."


def test_damage_counts_charge_drain_and_exposure():
    a, t = Fighter("a", 10, 10), Fighter("t", 10, 10)
    assert attack_damage(6, a, t) == 6
    a.give("charge", 2)
    assert attack_damage(6, a, t) == 8
    t.give("exposed", 1)
    assert attack_damage(6, a, t) == 12
    a.give("drained", 1)
    assert attack_damage(6, a, t) == 9                         # (6 + 2) × ¾ = 6, × 1½ = 9


def test_a_battle_draws_plays_and_ends_turns():
    cat = catalog()
    b = Battle(deck_of(cat, *["strike"] * 5, *["guard"] * 4), [cat.foes["grunt"]], 50, 50, seed=1)
    assert len(b.hand) == 5 and b.energy == 3 and b.intent(b.foes[0]) == ("attack", "5")
    strike = next(i for i, c in enumerate(b.hand) if c.card.key == "strike")
    assert b.play(strike, 0) and b.foes[0].hp == 14 and b.energy == 2 and len(b.hand) == 4
    if any(c.card.key == "guard" for c in b.hand):
        b.play(next(i for i, c in enumerate(b.hand) if c.card.key == "guard"))
        assert b.player.block == 5
    block = b.player.block
    b.end_turn()
    assert b.player.hp == 50 - max(0, 5 - block) and b.turn == 2 and len(b.hand) == 5
    assert b.intent(b.foes[0]) == ("defend", "6") and ("move", "Grunt", "Swing") in b.events
    while b.energy and not b.over:                             # can't spend what you haven't got
        if not b.play(0, 0):
            break
    assert not b.can_play(0) or b.energy >= b.hand[0].play.cost


def test_the_draw_pile_shuffles_the_discards_back():
    cat = catalog()
    b = Battle(deck_of(cat, *["guard"] * 7), [cat.foes["warden"]], 50, 50, seed=2)
    b.end_turn()
    assert len(b.hand) == 5 and ("shuffle",) in b.events and len(b.draw_pile) + len(b.discard) == 2


def test_powers_exhaust_and_spikes():
    cat = catalog()
    b = Battle(deck_of(cat, "focus", "rush", "strike", "thorns", "strike"), [cat.foes["grunt"]], 50, 50, seed=3)
    b.play(next(i for i, c in enumerate(b.hand) if c.card.key == "focus"))
    assert b.player.has("charge") == 2 and len(b.in_play) == 1
    b.play(next(i for i, c in enumerate(b.hand) if c.card.key == "strike"), 0)
    assert b.foes[0].hp == 20 - 8
    b.play(next(i for i, c in enumerate(b.hand) if c.card.key == "rush"))
    assert len(b.exhausted) == 1 and b.energy == 2
    b.play(next(i for i, c in enumerate(b.hand) if c.card.key == "thorns"))
    b.end_turn()                                               # Grunt swings into the spikes
    assert b.foes[0].hp == 12 - 3 and ("spikes", "Grunt", 3) in b.events


def test_burn_and_harmful_statuses_from_foes():
    cat = catalog()
    b = Battle(deck_of(cat, *["guard"] * 10), [cat.foes["warden"]], 80, 80, seed=4)
    b.end_turn()                                               # Crush: 12
    assert b.player.hp == 68
    b.end_turn()                                               # Scorch: burn 3 on the player, block on itself
    assert b.player.has("burn") == 3 and b.foes[0].block == 8
    hp = b.player.hp
    b.end_turn()                                               # the burn bites at the end of the turn
    assert ("burn", "You", 3) in b.events and b.player.hp <= hp - 3
    hexer = Battle(deck_of(cat, *["guard"] * 10), [cat.foes["hexer"]], 50, 50, seed=5)
    seen = set()
    for _ in range(8):
        seen.add(hexer.foes[0].move.name)
        before = hexer.foes[0].next
        hexer.end_turn()
        assert hexer.foes[0].next != before                   # random, but never the same twice running
    assert len(seen) == 3


def test_winning_and_losing():
    cat = catalog()
    b = Battle(deck_of(cat, *["sweep"] * 10), [cat.foes["hexer"], cat.foes["hexer"]], 50, 50, seed=6)
    while not b.over:
        played = False
        for i in range(len(b.hand)):
            if b.can_play(i):
                b.play(i)
                played = True
                break
        if not played:
            b.end_turn()
    assert b.won and not b.lost and ("won",) in b.events
    weak = Battle(deck_of(cat, *["guard"] * 6), [cat.foes["warden"]], 5, 50, seed=7)
    weak.end_turn()
    assert weak.lost and weak.over and ("lost",) in weak.events and not weak.play(0)


def test_the_map_leads_from_the_bottom_to_the_boss():
    cat = catalog()
    for seed in range(20):
        run = Run(cat, seed=seed, floors=12)
        assert [n.kind for n in run.map[-1]] == ["boss"] and all(n.kind == "rest" for n in run.map[-2])
        assert all(n.kind == "battle" for n in run.map[0])
        reach = {n.index for n in run.map[0]}
        for f in range(11):
            for n in run.map[f]:
                assert n.links and all(0 <= j < len(run.map[f + 1]) for j in n.links)
            nxt = {j for n in run.map[f] if n.index in reach for j in n.links}
            assert nxt == set(range(len(run.map[f + 1]))), (seed, f)   # every place can be reached
            reach = nxt
        assert not any(n.kind == "elite" for f in run.map[:3] for n in f)


def _fight(run):
    """Play the run's battle with a plain plan: attacks at the weakest foe, guards when hurt."""
    b = run.battle
    while not b.over:
        target = min((i for i, f in enumerate(b.foes) if f.alive), key=lambda i: b.foes[i].hp)
        for i, c in enumerate(b.hand):
            if b.can_play(i):
                b.play(i, target)
                break
        else:
            b.end_turn()
    return run.finish()


def test_a_whole_run_plays_through_and_saves():
    cat = catalog()
    finished = 0
    for seed in range(6):
        run = Run(cat, seed=seed, floors=6)
        guard = 0
        while not run.over and guard < 50:
            guard += 1
            nxt = run.choices()
            node = nxt[0]
            kind = run.go(node)
            if kind in ("battle", "elite", "boss"):
                reward = _fight(run)
                if run.lost:
                    break
                if run.reward is not None:
                    assert reward.cards and reward.gold > 0
                    run.take(reward.cards[0].key)
            elif kind == "rest":
                run.rest()
            elif kind == "shop":
                if run.stock:
                    run.buy(0)
                run.leave()
            elif kind == "shrine":
                run.shrine(upgrade=0)
            if not run.over:
                data = run.save()
                again = Run.load(cat, data)
                assert again.save() == data and [n.index for n in again.choices()] == [n.index for n in run.choices()]
        assert run.over
        finished += run.won
    assert finished >= 1


def test_rests_shops_and_shrines():
    cat = catalog()
    run = Run(cat, seed=11, floors=6)
    run.at, run.done_here = run.map[-2][0], False            # stand at a rest
    run.hp = 20
    run.rest()
    assert run.hp == 35 and run.done_here
    run.done_here = False
    run.rest(upgrade=0)
    assert run.deck[0].upgraded and run.deck[0].play.name == "Strike+"
    shop = next((n for f in run.map for n in f if n.kind == "shop"), None)
    if shop is not None:
        prev = run.map[shop.floor - 1][next(n.index for n in run.map[shop.floor - 1] if shop.index in n.links)]
        run.at, run.done_here = prev, True
        assert run.go(shop) == "shop" and len(run.stock) == 5
        run.gold = 1000
        size = len(run.deck)
        assert run.buy(0) and len(run.deck) == size + 1
        assert run.remove(1) and run.remove_price == 100 and len(run.deck) == size
        run.gold = 0
        assert not run.buy(0)
    run.at, run.done_here = run.map[1][0], False
    run.at.kind = "shrine"
    size = len(run.deck)
    run.shrine(remove=0)
    assert len(run.deck) == size - 1
    with pytest.raises(HearthValueError):
        run.shrine(upgrade=0)
    with pytest.raises(HearthValueError):
        run.go(run.map[-1][0])                               # not from here


def test_a_damaged_save_is_refused():
    cat = catalog()
    data = Run(cat, seed=3).save()
    data["deck"][0][0] = "missing-card"
    with pytest.raises(HearthValueError, match="doesn't fit"):
        Run.load(cat, data)
    assert Card("x", "X", 1).upgraded().name == "X+"


ARMS = {
    "arms": [
        {"key": "heart", "name": "Heart", "rarity": "starter", "when": "win",
         "tiers": [[{"do": "heal", "n": 4}], [{"do": "heal", "n": 8}]]},
        {"key": "wall", "name": "Wall", "when": "fight", "tiers": [[{"do": "block", "n": 7}], [{"do": "block", "n": 11}],
                                                                   [{"do": "block", "n": 15}]]},
        {"key": "flag", "name": "Flag", "rarity": "uncommon", "when": "turn", "effects": [{"do": "block", "n": 2}]},
        {"key": "cell", "name": "Cell", "rarity": "rare", "when": "fight", "tiers": [[{"do": "energy", "n": 1}]]},
        {"key": "purse", "name": "Purse", "when": "win", "tiers": [[{"do": "gold", "n": 10}]]},
    ],
    "starter_arms": ["heart"],
}


def armed(**more):
    return load_catalog({**DATA, **ARMS, **more})


def test_cards_upgrade_twice():
    cat = load_catalog(DATA)
    strike = cat.cards["strike"]
    assert strike.at_level(0) is strike
    assert strike.at_level(1).name == "Strike+" and strike.at_level(1).effects[0].n == 9
    two = strike.at_level(2)
    assert two.name == "Strike++" and two.effects[0].n == 12              # grows again by as much
    guard = cat.cards["guard"].at_level(2)                                 # no upgrade written: a quarter more
    assert guard.name == "Guard++" and guard.effects[0].n > 5
    own = load_catalog({**DATA, "cards": DATA["cards"] + [
        {"key": "x", "name": "X", "cost": 2, "effects": [{"do": "damage", "n": 5}], "upgrade": {"cost": 1},
         "upgrade2": {"name": "Big X", "effects": [{"do": "damage", "n": 20}]}}]}).cards["x"]
    assert own.at_level(1).cost == 1 and own.at_level(2).name == "Big X" and own.at_level(2).effects[0].n == 20
    inst = CardInst(strike, 2)
    assert inst.upgraded and inst.play.name == "Strike++"


def test_arms_are_read_and_name_their_mistakes():
    cat = armed()
    assert set(cat.arms) == {"heart", "wall", "flag", "cell", "purse"} and cat.starter_arms == ["heart"]
    assert cat.arms["wall"].describe(2) == "At the start of each fight: Gain 11 block."
    assert cat.arms["flag"].describe() == "At the start of each turn: Gain 2 block."
    assert cat.arms["purse"].describe() == "After each win: Gain 10 gold."
    for bad, words in (({"arms": [{"key": "a", "when": "never", "tiers": [[{"do": "block", "n": 1}]]}]}, "when"),
                       ({"arms": [{"key": "a", "tiers": []}]}, "tiers"),
                       ({"arms": [{"key": "a", "tiers": [[{"do": "block", "n": 1}]] * 4}]}, "tiers"),
                       ({"starter_arms": ["nope"]}, "nope"), ({"deeper": 3}, "share")):
        with pytest.raises(HearthValueError, match=words):
            load_catalog({**DATA, **bad})


def test_arms_act_in_battle():
    cat = armed()
    from hearthglyph.engine.deck import ArmInst
    arms = [ArmInst(cat.arms["wall"], 2), ArmInst(cat.arms["flag"]), ArmInst(cat.arms["cell"]), ArmInst(cat.arms["heart"])]
    deck = [CardInst(cat.cards["strike"]) for _ in range(8)]
    b = Battle(deck, [cat.foes["grunt"]], 50, 50, seed=1, arms=arms)
    assert b.player.block == 11 + 2 and b.energy == 4                    # the fight's arms and the turn's
    assert ("arm", "Wall II") in b.events and ("arm", "Heart") not in b.events
    b.end_turn()
    assert b.player.block == 2 and b.energy == 3                           # the next turn: only the flag


def test_a_run_with_arms_rewards_and_the_forge():
    cat = armed()
    run = Run(cat, seed=5, floors=8)
    assert [a.arm.key for a in run.arms] == ["heart"]
    run.go(run.choices()[0])
    b = run.battle
    for f in b.foes:
        f.hp = 0
    b.end_turn()
    run.battle.player.hp = 30
    run.at.kind = "elite"
    reward = run.finish()
    assert run.hp == 34                                                    # the heart healed after the win
    assert 35 <= reward.gold <= 50 and len(reward.arms) == 2 and len(reward.cards) == 3
    run.take(reward.cards[0].key, arm=reward.arms[0].key)
    assert len(run.arms) == 2 and len(run.deck) == len(cat.starter) + 1
    node = type(run.at)
    run.at, run.done_here, run.gold = node(3, 0, "forge"), False, 300
    assert run.forge_price(card=0) == 40
    assert run.forge(card=0) and run.forge(card=0) and run.deck[0].level == 2
    assert run.forge_price(card=0) is None
    with pytest.raises(HearthValueError, match="stronger"):
        run.forge(card=0)
    assert run.forge(arm=0) and run.arms[0].tier == 2 and run.arms[0].top
    assert run.gold == 300 - 40 - 70 - 90
    run.gold = 10
    assert not run.forge(card=1)
    run.leave()
    run.at, run.done_here, run.gold = node(4, 0, "shop"), False, 999
    run.arm_stock = [(cat.arms["purse"], 110)]
    assert run.buy_arm(0) and run.arms[-1].arm.key == "purse" and run.gold == 889
    again = Run.load(cat, run.save())
    assert [(a.arm.key, a.tier) for a in again.arms] == [(a.arm.key, a.tier) for a in run.arms]
    assert again.deck[0].level == 2


def test_foes_grow_tougher_deeper_in():
    cat = armed(deeper=0.5)
    run = Run(cat, seed=2, floors=8)
    run.go(run.choices()[0])
    low = run.battle.foes[0].max_hp
    node = type(run.at)
    run.battle, run.done_here = None, True
    run.at = node(4, 0, "battle", [0])
    run.map[5] = [node(5, 0, "battle")]
    run.go(run.map[5][0])
    assert run.battle.foes[0].max_hp > low * 2                             # floor 5: three and a half times
