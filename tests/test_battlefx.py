"""Battle effects: every ability and item has one, hits land when the effect arrives, fallen
foes stay until then, and elites and bosses make an entrance."""
from __future__ import annotations

import pytest

from hearthglyph.realm.battle import Battle, Command
from hearthglyph.realm.battlefx import ABILITY_FX, STYLES, BattleFX, style_for
from hearthglyph.realm.bestiary import spawn_group
from hearthglyph.realm.geometry import Vec
from hearthglyph.realm.rpg import ABILITIES, ITEMS, default_party
from hearthglyph.realm.ui import Adventure, BattleScene
from hearthglyph.realm.world import Entity
from hearthglyph.term import App
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.pixels import PixelCanvas


def test_every_ability_and_item_has_an_effect():
    assert set(ABILITY_FX.values()) <= set(STYLES)
    for key in ABILITIES:
        st = style_for(f"ability:{key}")
        assert st in STYLES, key
        assert hasattr(BattleFX, "_" + st), st
    for key, it in ITEMS.items():
        if it.kind == "consumable" and it.target != "self":
            st = style_for(f"item:{key}")
            assert st is None or hasattr(BattleFX, "_" + st), key
    assert style_for("attack") == "slash" and style_for("defend") == "defend"
    assert style_for("") is None and style_for("ability:nothing") is None
    assert style_for("ability:ember") == "fireball" and style_for("ability:inferno") == "inferno"
    assert style_for("ability:spark") == "bolt" and style_for("ability:tempest") == "storm"
    assert style_for("ability:mend") == "heal" and style_for("ability:rally") == "buff"


def _stage():
    party = default_party()
    foes = spawn_group(["golem", "slime", "bat"])
    bfx = BattleFX(seed=1)
    for i, f in enumerate(foes):
        bfx.place(f, 6 + i * 22, 30, 16, 20)
    for i, h in enumerate(party.members):
        bfx.place(h, 80 + i * 14, 30, 12, 18)
    return bfx, party.members, foes


@pytest.mark.parametrize("key", list(ABILITIES))
def test_every_ability_plays_out(key):
    bfx, heroes, foes = _stage()
    ab = ABILITIES[key]
    targets = heroes if ab.target in ("ally", "allies", "self", "ally_dead") else foes
    if ab.target in ("ally", "enemy", "self", "ally_dead"):
        targets = targets[:1]
    delays = bfx.play(f"ability:{key}", heroes[1], targets)
    assert set(delays) == {id(t) for t in targets}
    assert all(0 <= d < 1.5 for d in delays.values())
    drawn = 0
    for _ in range(200):
        bfx.update(1 / 30)
        c = PixelCanvas(120, 60, "#12100e")
        bfx.draw(c)
        drawn = max(drawn, sum(1 for p in c.px if p != "#12100e"))
        if not len(bfx):
            break
    assert not len(bfx), f"{key} never finished"
    assert drawn > 5, key


def test_no_stage_no_effect_and_knockouts():
    bfx = BattleFX(seed=1)
    party = default_party()
    foe = spawn_group(["slime"])[0]
    assert bfx.play("ability:ember", party.members[1], [foe]) == {id(foe): 0.0}
    assert not len(bfx)
    bfx.knocked_out(foe)
    assert not len(bfx)
    bfx.place(foe, 10, 10, 12, 12)
    bfx.knocked_out(foe)
    assert len(bfx) == 2                                              # dust, and embers rising


def test_events_say_what_caused_them():
    party = default_party()
    import random
    b = Battle(party, spawn_group(["slime"]), random.Random(1))
    wren = party.members[1]
    ev = b.execute(Command("defend", party.members[0]))
    assert ev[0].cause == "defend"
    ev = b.execute(Command("ability", wren, [b.enemies[0]], ability="frost"))
    assert ev and all(e.cause == "ability:frost" and e.actor is wren for e in ev if e.kind not in ("ko", "victory"))


def _battle(monsters, source=None, size=(110, 34)):
    adv = Adventure(3)
    for h in adv.party.members:
        h.mp = h.max_mp = 99
    sc = BattleScene(adv, spawn_group(monsters), source)
    app = App(sc, headless=size)
    app.step(dt=1 / 30)
    return app, sc


def _cast(sc, who, key, targets):
    hero = sc.battle.heroes[who]
    sc._run(Command("ability", hero, targets, ability=key))


def test_hits_land_when_the_effect_arrives():
    app, sc = _battle(["slime", "bat"])
    sc.battle.paused = True
    foe = sc.battle.enemies[1]
    _cast(sc, 1, "frost", [foe])
    assert not sc.popups.for_key(foe) and sc._later                  # the shard is still flying
    assert "Wren uses Frost!" in sc.log.lines[-2] or "Frost" in "".join(sc.log.lines)
    for _ in range(15):
        app.step(dt=1 / 30)
    assert sc.popups.for_key(foe) and not sc._later


def test_a_fallen_foe_stays_until_the_blow_lands():
    app, sc = _battle(["slime", "bat"])
    sc.battle.paused = True
    foe = sc.battle.enemies[0]
    foe.hp = 1
    _cast(sc, 1, "frost", [foe])
    assert not foe.alive and id(foe) in sc._dying
    app.step(dt=1 / 30)
    assert id(foe) in sc._hit                                         # still drawn, name and all
    for _ in range(20):
        app.step(dt=1 / 30)
    assert id(foe) not in sc._dying and id(foe) not in sc._hit


def test_elites_make_an_entrance_and_it_can_be_skipped():
    src = Entity("The Foreman", "Q", "#ff8c42", Vec(0, 0), "elite")
    app, sc = _battle(["golem", "golem", "shaman"], src)
    app.step(dt=1 / 30)
    ent = sc.bfx.entrance
    assert ent is not None and ent.title == "THE FOREMAN" and ent.subtitle == "Slag Golem"
    assert sc.battle.paused
    for _ in range(45):
        app.step(dt=1 / 30)
    assert "THE FOREMAN" in app.snapshot() and "Active Time" in app.snapshot()
    atb = [h.atb for h in sc.battle.heroes]
    app.step(dt=1 / 30)
    assert [h.atb for h in sc.battle.heroes] == atb                  # nobody moves meanwhile
    app.feed("enter")
    for _ in range(25):
        app.step(dt=1 / 30)
    assert sc.bfx.entrance is None and not sc.battle.paused
    app.step(dt=0.5)
    assert any(h.atb > a for h, a in zip(sc.battle.heroes, atb))


def test_bosses_too_and_ordinary_fights_dont():
    app, sc = _battle(["slime"])
    app.step(dt=1 / 30)
    assert sc.bfx.entrance is None and not sc.battle.paused
    app, sc = _battle(["dragon"])
    app.step(dt=1 / 30)
    assert sc.bfx.entrance is not None and sc.bfx.entrance.subtitle == "The Cinder Dragon"
    assert len(sc.bfx) > 1                                           # lightning and embers too


def test_entrances_are_shorter_with_reduced_motion():
    set_reduce_motion(True)
    app, sc = _battle(["dragon"])
    app.step(dt=1 / 30)
    assert sc.bfx.entrance.duration < 2 and len(sc.bfx) == 1


def test_a_whole_fight_with_effects_runs_through():
    app, sc = _battle(["golem", "slime", "bat"])
    sc.auto = True
    for _ in range(3000):
        app.step(dt=1 / 15)
        if sc.stage == "result":
            break
    assert sc.stage == "result"


def test_a_tiny_stage():
    app, sc = _battle(["slime"], size=(30, 8))
    _cast(sc, 1, "tempest", list(sc.battle.enemies))
    for _ in range(20):
        app.step(dt=1 / 30)
