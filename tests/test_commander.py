"""The computer's side in a strategy game."""
import math

import pytest

from hearthglyph.engine.commander import LEVELS, Commander, Level
from hearthglyph.engine.rts import skirmish
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key


def play(field, commanders, seconds, until=None):
    t = 0.0
    while t < seconds:
        field.step(1 / 30)
        for c in commanders:
            c.update(1 / 30)
        t += 1 / 30
        if until is not None and until():
            break
    return t


def kinds(field, team):
    out = {}
    for u in field.alive(team):
        out[u.kind.name] = out.get(u.kind.name, 0) + 1
    return out


def test_it_builds_its_base_by_its_order():
    f = skirmish(seed=1)
    f.money[2] = 6000
    them = Commander(f, 2, level=4)
    play(f, [them], 150)
    have = kinds(f, 2)
    assert have["plant"] >= 2 and have["factory"] == 1 and have["turret"] >= 1 and have["barracks"] >= 1
    for b in [u for u in f.alive(2) if u.kind.building]:
        for x, y in b.cells:                                  # nothing stands on ore or off the map
            assert f.tile(x, y) != "*" and 0 < x < f.width - 1
    assert not f.low_power(2)
    assert any("placed a factory" in line for line in them.log)


def test_it_keeps_harvesters_and_saves_for_them():
    f = skirmish(seed=1)
    them = Commander(f, 2, level=5)
    play(f, [them], 420)
    refineries = kinds(f, 2).get("refinery", 0)
    assert refineries >= 1 and kinds(f, 2).get("harvester", 0) >= 2 * refineries
    assert all(u.order is not None for u in f.alive(2) if u.kind.carry)


def test_it_scouts_defends_and_attacks():
    f = skirmish(seed=1)
    them = Commander(f, 2, level=3)
    them.think()
    scout = next(u for u in f.alive(2) if u.kind.name == "scout")
    assert scout.order is not None and scout.order.kind == "move" and any("scouting" in x for x in them.log)
    raiders = [f.add("soldier", 1, x, y) for x, y in ((69, 22), (70, 22), (71, 22))]
    f.step(1 / 30)
    them.think()
    near_home = [u for u in them.army() if u.distance((70.5, 22.5)) < 15]
    assert them._defending and any(u.order and u.order.kind == "attack_move" for u in near_home)
    play(f, [them], 30, until=lambda: not any(r.alive for r in raiders))
    assert not any(r.alive for r in raiders)
    for i in range(10):                                       # an army big enough for a wave, after its first wait
        f.add("soldier", 2, 66 + i % 5, 3 + i // 5)
    f.time = them.play.first + 1
    them.think()
    assert them.waves == 1 and len(them._wave_ids) >= them.play.wave
    wave = [f.by_id(i) for i in them._wave_ids]
    assert all(u.order.kind == "attack_move" and u.order.at[0] < 40 for u in wave)   # at the west bank
    assert them.wave_size() == them.play.wave + them.play.grow


def test_what_it_aims_at():
    f = skirmish(seed=1, fog=False)
    them = Commander(f, 2, level=3)
    assert math.dist(them.guess(), (10.5, 16.5)) < 4          # across the map from its yard
    them.think()                                              # with no fog it sees your buildings
    assert them.known and them.target() in [(x, y) for x, y, _ in them.known.values()]
    plant = next(u for u in f.alive(1) if u.kind.name == "plant")
    assert them.target() == plant.at                          # the nearest of them


def test_levels_and_a_whole_match():
    with pytest.raises(HearthValueError):
        Commander(skirmish(), 2, level=9)
    with pytest.raises(HearthValueError):
        Commander(skirmish(), 2, mix=(("dragon", 1),))
    gentle = Level(think=3.0, first=999.0, wave=50, grow=0, harvesters=1, reserve=0, build=0.2)
    c = Commander(skirmish(), 2, level=gentle)
    assert c.play is gentle and len(LEVELS) == 5
    f = skirmish(seed=1)
    strong, weak = Commander(f, 1, level=5, seed=1), Commander(f, 2, level=1, seed=2)
    play(f, [strong, weak], 900, until=lambda: not any(u.kind.building for u in f.alive(2)))
    assert not any(u.kind.building for u in f.alive(2)) and any(u.kind.building for u in f.alive(1))
    assert strong.waves >= 2


def test_the_lab_plays_against_you():
    from hearthglyph.bench.rts_ui import RtsScene
    sc = RtsScene()
    app = App(sc, headless=(120, 34))
    app.step(dt=0)
    assert sc.them is not None and sc.them.level == 2 and sc.them.team == 2
    for _ in range(90):
        app.step(dt=1 / 30)
    assert sc.them.log                                         # it's thinking
    app.feed(Key.parse("l"))
    app.step(dt=0)
    assert sc.level == 3 and sc.them.level == 3
    for _ in range(3):
        app.feed(Key.parse("l"))
    app.step(dt=0)
    assert sc.level == 0 and sc.them is None
    for u in sc.field.alive(2):
        if u.kind.building:
            u.hp = 0
    sc.field.step(1 / 30)
    app.step(dt=1 / 30)
    assert sc.over == "won" and "You won" in sc.message


def test_watching_the_computer_play_both_sides():
    from hearthglyph.bench.rts_ui import RtsScene
    sc = RtsScene()
    app = App(sc, headless=(120, 34))
    app.step(dt=0)
    sc.sel.box(0, 0, 40, 40)
    app.feed(Key.parse("z"))
    app.step(dt=0)
    assert sc.watching and sc.watching[0].team == 1 and not sc.field.fog and not sc.sel.units
    sc.sel.box(0, 0, 40, 40)
    assert sc.order("move", at=(30.5, 14.5)) == 0 and "watching" in sc.message
    for _ in range(30 * 20):
        app.step(dt=1 / 30)
    assert sc.watching[0].log and sc.them.log                 # both sides at work
    soldier = next(u for u in sc.field.alive(1) if u.kind.name == "soldier")
    soldier.kills = 3
    sc.sel.set([soldier])
    assert "veteran" in sc._summary() and "3 beaten" in sc._summary()
    app.feed(Key.parse("z"))
    app.step(dt=0)
    assert not sc.watching and sc.field.fog
