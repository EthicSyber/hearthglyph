"""Real-time strategy: the field, orders, choosing units, and the lab."""
import math

import pytest

from hearthglyph.engine.rts import (CROWD, FORMATIONS, KINDS, ORDERS, SKIRMISH, Field, Selection, UnitKind,
                                    skirmish)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key, Mouse

OPEN = ["#" * 30] + ["#" + "." * 28 + "#" for _ in range(14)] + ["#" * 30]


def run(field, seconds, until=None):
    t = 0.0
    while t < seconds:
        field.step(1 / 30)
        t += 1 / 30
        if until is not None and until():
            return t
    return t


def fighters(f, team=1):
    return [u for u in f.alive(team) if not u.kind.building and not u.kind.carry]


def test_a_group_moves_to_its_own_spots_round_the_place():
    f = skirmish()
    ours = fighters(f)
    assert f.command(ours, "move", at=(30.5, 14.5)) == 6
    goals = [u.order.at for u in ours]
    assert len(set(goals)) == 6 and all(f.walkable(int(x), int(y)) for x, y in goals)
    t = run(f, 30, until=lambda: not any(u.orders for u in ours))
    assert t < 12
    assert all(math.dist(u.at, (30.5, 14.5)) < 3 for u in ours)
    assert all(f.walkable(*u.cell) for u in ours)


def test_the_way_crosses_the_river_by_a_bridge():
    f = skirmish()
    scout = next(u for u in f.alive(1) if u.kind.name == "scout")
    f.command([scout], "move", at=(55.5, 20.5))
    seen = set()
    run(f, 30, until=lambda: (seen.add(f.tile(*scout.cell)), not scout.orders)[1])
    assert "=" in seen and "~" not in seen and not scout.orders


def test_waypoints_are_done_in_turn():
    f = Field(OPEN)
    u = f.add("soldier", 1, 2, 2)
    arrived = []
    f.on_event = lambda name, data: arrived.append(data["at"]) if name == "arrived" else None
    f.command([u], "move", at=(10.5, 2.5))
    f.command([u], "move", at=(10.5, 10.5), queue=True)
    f.command([u], "move", at=(3.5, 10.5), queue=True)
    assert [o.at for o in u.orders] == [(10.5, 2.5), (10.5, 10.5), (3.5, 10.5)]
    run(f, 20, until=lambda: not u.orders)
    assert arrived == [(10.5, 2.5), (10.5, 10.5), (3.5, 10.5)]
    f.command([u], "move", at=(20.5, 5.5))
    assert len(u.orders) == 1                      # a new order without queue replaces them


def test_attack_and_attack_move():
    f = Field(OPEN)
    a = f.add("soldier", 1, 2, 7)
    b = f.add("soldier", 2, 12, 7)
    b.hp = 20
    f.command([a], "attack", target=b)
    run(f, 20, until=lambda: not b.alive)
    assert not b.alive and not a.orders
    c = f.add("ranger", 2, 14, 7)
    a.hp = a.kind.hp                               # (a fresh fight)
    f.command([a], "attack_move", at=(26.5, 7.5))
    run(f, 40, until=lambda: not a.orders or not a.alive)
    assert not c.alive and a.alive                 # fought on the way, then went on
    assert math.dist(a.at, (26.5, 7.5)) < 1
    with pytest.raises(HearthValueError):
        f.command([a], "attack")
    with pytest.raises(HearthValueError):
        f.command([a], "charge", at=(3, 3))
    with pytest.raises(HearthValueError):
        f.command([a], "move")


def test_a_plain_move_walks_past_enemies():
    f = Field(OPEN)
    a = f.add("scout", 1, 2, 7)
    f.add("soldier", 2, 14, 2)
    f.command([a], "move", at=(26.5, 7.5))
    run(f, 10, until=lambda: not a.orders)
    assert not a.orders and math.dist(a.at, (26.5, 7.5)) < 0.5 and a.fighting is None


def test_patrol_goes_to_and_fro_and_fights_what_comes():
    f = Field(OPEN)
    u = f.add("scout", 1, 3, 7)
    f.command([u], "patrol", at=(20.5, 7.5))
    xs = []
    for _ in range(300):
        f.step(1 / 30)
        xs.append(u.x)
    assert max(xs) > 20 and min(xs[150:]) < 5           # there and back again
    assert u.order.kind == "patrol"
    e = f.add("soldier", 2, 12, 9)
    e.hp = 10
    run(f, 20, until=lambda: not e.alive)
    assert not e.alive and u.order.kind == "patrol"
    p = f.add("scout", 1, 3, 12)
    f.command([p], "move", at=(8.5, 12.5))
    f.command([p], "patrol", at=(8.5, 4.5), queue=True)
    assert p.orders[1].points == [(8.5, 12.5), (8.5, 4.5)]   # from the last waypoint


def test_guard_hold_stop_and_hitting_back():
    f = Field(OPEN)
    g = f.add("soldier", 1, 5, 7)
    f.command([g], "guard", at=(5.5, 7.5))
    e = f.add("scout", 2, 10, 7)
    e.hp = 5
    run(f, 10, until=lambda: not e.alive)
    assert not e.alive
    run(f, 10)
    assert math.dist(g.at, (5.5, 7.5)) < 0.5            # back at its post
    h = f.add("ranger", 1, 20, 3)
    f.command([h], "hold")
    x = f.add("soldier", 2, 26, 3)                       # in sight, out of reach, and staying put
    f.command([x], "hold")
    run(f, 3)
    assert h.at == (20.5, 3.5) and x.hp == x.kind.hp
    f.command([x], "move", at=(23.5, 3.5))               # into the ranger's reach: it shoots, still holding
    run(f, 3)
    assert h.at == (20.5, 3.5) and x.hp < x.kind.hp
    f.command([h], "stop")
    assert not h.orders
    w = f.add("soldier", 1, 3, 13)
    y = f.add("ranger", 2, 9, 13)                        # it shoots from 5 away: the soldier goes for it
    f.command([y], "attack", target=w)
    run(f, 20, until=lambda: not y.alive or not w.alive)
    assert not y.alive and w.alive


def test_guarding_a_unit_follows_it():
    f = Field(OPEN)
    leader = f.add("soldier", 1, 3, 3)
    escort = f.add("soldier", 1, 3, 5)
    f.command([escort], "guard", target=leader)
    f.command([leader], "move", at=(24.5, 12.5))
    run(f, 15, until=lambda: not leader.orders)
    run(f, 3)
    assert escort.distance(leader) < 3


def test_a_barracks_sends_new_units_to_its_rally_point():
    f = Field(OPEN)
    f.money[1] = 1000
    b = f.add("barracks", 1, 3, 3)
    assert b.cells == [(3, 3), (4, 3), (3, 4), (4, 4)] and not f.walkable(4, 4)
    assert f.command([b], "move", at=(20.5, 10.5)) == 1 and b.rally == (20.5, 10.5)
    assert f.produce(b, "ranger") == "needs a refinery"              # the tech tree
    f.add("plant", 1, 10, 3)                                          # (without power, half speed)
    for _ in range(3):
        assert f.produce(b, "scout") == ""
    assert f.money[1] == 1000 - 3 * 120 and b.queue == ["scout"] * 3
    assert f.produce(b, "tank") == "a barracks doesn't make a tank"
    made = []
    f.on_event = lambda name, data: made.append(data["unit"]) if name == "made" else None
    run(f, 4.1)
    assert len(made) == 1 and len(b.queue) == 2 and b.doing == "making scout"
    assert f.cancel(b) == "scout" and f.money[1] == 1000 - 2 * 120         # not started: all back
    run(f, 2)
    assert f.cancel(b, 0) == "scout" and 1000 - 240 + 50 <= f.money[1] <= 1000 - 240 + 60   # half made: about half back
    assert f.produce(b, "scout") == ""
    run(f, 9)
    assert len(made) == 2 and not b.queue
    assert all(math.dist(u.at, (20.5, 10.5)) < 3 for u in made)
    f.command([b], "stop")
    assert b.rally is None


def test_buildings_power_and_placing():
    f = Field(OPEN)
    f.money[1] = 3000
    yard = f.add("yard", 1, 2, 2)
    assert f.power(1) == (20, 0) and not f.low_power(1)
    assert f.produce(yard, "refinery") == "needs a plant"
    assert f.produce(yard, "plant") == ""
    ready = []
    f.on_event = lambda name, data: ready.append(data["kind"]) if name == "ready" else None
    run(f, 8.1)
    assert ready == ["plant"] and f.ready[1] == ["plant"]
    assert f.can_place(1, "plant", 24, 2) == "too far from your buildings"
    assert f.can_place(1, "plant", 2, 2) == "the ground's taken or can't be built on"
    s = f.add("soldier", 1, 7, 2)
    assert f.can_place(1, "plant", 6, 2) == "units are in the way"
    f.remove(s)
    assert f.can_place(1, "refinery", 6, 2) == "no refinery is ready"
    plant = f.place(1, "plant", 6, 2)
    assert f.ready[1] == [] and f.power(1) == (120, 0) and plant.cells[0] == (6, 2)
    with pytest.raises(HearthValueError):
        f.place(1, "plant", 9, 2)
    f.add("barracks", 1, 2, 7)
    f.add("factory", 1, 6, 7)
    f.add("factory", 1, 10, 7)
    f.add("factory", 1, 14, 7)
    f.add("factory", 1, 18, 7)                          # 20 + 100 made, 20 + 4 × 30 used
    assert f.power(1) == (120, 140) and f.low_power(1)
    f.produce(yard, "barracks")
    run(f, 8.1)
    assert not f.ready[1] and abs(yard.progress - 4.0) < 0.1      # half speed on low power
    plant.hp = 0
    f.step(1 / 30)
    assert f.walkable(6, 2) and f.unit_at(6.5, 2.5) is None        # the ground's free again


def test_harvesting():
    rows = ["#" * 20] + ["#" + "." * 18 + "#" for _ in range(3)] + ["#" + "." * 13 + "*****" + "#"] + \
        ["#" + "." * 18 + "#" for _ in range(3)] + ["#" * 20]
    f = Field(rows)
    f.money[1] = 0
    r = f.add("refinery", 1, 2, 2)
    h = f._give(r)
    assert h.kind.name == "harvester" and h.order.kind == "harvest"
    delivered = []
    f.on_event = lambda name, data: delivered.append(data["amount"]) if name == "delivered" else None
    run(f, 30)
    assert delivered and all(a == h.kind.carry for a in delivered) and f.money[1] == sum(delivered)
    assert sum(f.ore.values()) == 5 * 500 - sum(delivered) - h.load
    for c in f.ore:
        f.ore[c] = 0
    f.ore[(18, 4)] = 30
    run(f, 20)
    assert f.ore[(18, 4)] == 0 and h.load == 0                     # dug it out and took the last back
    s = f.add("soldier", 1, 9, 6)
    assert f.command([s, h], "harvest") == 1                         # only harvesters harvest


def test_weapons_armour_shots_and_splash():
    f = Field(OPEN)
    tank = f.add("tank", 1, 3, 7)
    soldier = f.add("soldier", 2, 6, 7)
    assert f.harm(tank, 9, "blade") == 3 and f.harm(soldier, 30, "shell") == 15      # blades barely scratch a tank
    assert f.harm(soldier, 8, "arrow") == 8 and f.harm(tank, 8, "arrow") == 2
    f.remove(soldier)
    r = f.add("ranger", 1, 3, 3)
    target = f.add("soldier", 2, 7, 3)
    f.command([target], "hold")
    shots = []
    f.on_event = lambda name, data: shots.append(name) if name in ("shot", "hit") else None
    f.command([r], "attack", target=target)
    f.step(1 / 30)
    assert shots == ["shot"] and len(f.shots) == 1 and target.hp == target.kind.hp      # in the air
    run(f, 0.5)
    assert shots[:2] == ["shot", "hit"] and not f.shots and target.hp == target.kind.hp - 8
    f.remove(r)
    f.remove(target)
    crowd = [f.add("soldier", 2, x, y) for x, y in ((10, 7), (11, 7), (10, 8), (14, 7))]
    for c in crowd:
        f.command([c], "hold")
    f.command([tank], "attack", target=crowd[0])
    run(f, 1.5)
    assert crowd[0].hp == 60 - 15 and crowd[1].hp == 60 - 8 and crowd[2].hp == 60 - 8   # half from the splash
    assert crowd[3].hp == 60
    f.versus = {**f.versus, "shell": {**f.versus["shell"], "none": 2.0}}
    assert f.harm(crowd[3], 30, "shell") == 60
    g = Field(OPEN)
    gone = g.add("scout", 2, 20, 12)
    g.command([gone], "hold")
    g.add("ranger", 1, 16, 12)
    run(g, 0.1, until=lambda: g.shots)                  # it notices, then shoots
    assert len(g.shots) == 1
    gone.hp = 0                                         # dies before the shot gets there: it lands on nothing
    run(g, 1)
    assert not g.shots


def test_turrets():
    f = Field(OPEN)
    f.add("plant", 1, 2, 2)
    turret = f.add("turret", 1, 10, 7)
    assert turret.kind.building and f.power(1) == (100, 15)
    raider = f.add("soldier", 2, 24, 7)
    f.command([raider], "move", at=(14.5, 7.5))
    run(f, 10, until=lambda: not raider.alive)
    assert not raider.alive and turret.hits >= 5
    for i in range(6):
        f.add("turret", 1, 2 + i, 12)                   # 7 × 15 = 105 used: low power, and the turrets go quiet
    assert f.low_power(1)
    second = f.add("soldier", 2, 15, 7)
    f.command([second], "hold")
    run(f, 3)
    assert second.hp == second.kind.hp


def test_weapons_and_armour_of_your_own(tmp_path):
    from hearthglyph.engine.rts import (VERSUS, check_versus, load_kinds, load_rules, rules_from_data,
                                        rules_to_data, save_rules)
    from hearthglyph.errors import CorruptSaveError
    versus = {w: {**row, "magic": 0.5} for w, row in VERSUS.items()}
    versus["flame"] = {"none": 1.5, "light": 1.2, "heavy": 0.5, "building": 0.8, "magic": 0.1}
    kinds = {**KINDS, "pyro": UnitKind("pyro", "p", weapon="flame", reach=2.0, damage=10),
             "wizard": UnitKind("wizard", "w", armour="magic")}
    f = Field(OPEN, kinds=kinds, versus=versus)
    f.add("pyro", 1, 3, 3)
    wizard, soldier = f.add("wizard", 2, 9, 9), f.add("soldier", 2, 12, 9)
    assert f.harm(soldier, 10, "flame") == 15 and f.harm(wizard, 10, "flame") == 1 and f.harm(wizard, 10, "blade") == 5
    with pytest.raises(HearthValueError, match="weapon isn't in the table"):
        Field(OPEN, kinds=kinds)                               # the stock table has no flame
    with pytest.raises(HearthValueError, match="every armour"):
        check_versus({"a": {"x": 1}, "b": {"y": 1}})
    with pytest.raises(HearthValueError, match="0 or more"):
        check_versus({"a": {"x": -1}})
    data = rules_to_data(kinds, versus)
    assert rules_from_data(data) == (kinds, versus)
    save_rules(tmp_path / "rules.json", kinds, versus)
    assert load_rules(tmp_path / "rules.json") == (kinds, versus)
    assert load_kinds(tmp_path / "rules.json") == kinds         # takes the kinds from a rules file
    assert rules_from_data(rules_to_data(KINDS)["kinds"]) == (KINDS, VERSUS)   # a plain list keeps VERSUS
    with pytest.raises(CorruptSaveError):
        rules_from_data({"versus": versus, "kinds": data["kinds"] + [{"name": "x", "glyph": "x", "weapon": "ice"}]})
    with pytest.raises(CorruptSaveError):
        rules_from_data({"versus": {"a": "b"}, "kinds": []})
    with pytest.raises(CorruptSaveError):
        rules_from_data("nonsense")
    with pytest.raises(HearthValueError):
        save_rules(tmp_path / "bad.json", kinds)                # flame isn't in the stock table


def test_veterans():
    from hearthglyph.engine.rts import RANKS
    f = Field(OPEN)
    hero = f.add("soldier", 1, 3, 7)
    assert hero.rank == 0 and hero.rank_name == "recruit" and hero.damage == 9
    promoted = []
    f.on_event = lambda name, data: promoted.append(data["rank"]) if name == "promoted" else None
    for i in range(RANKS[2][0]):
        foe = f.add("scout", 2, 5, 7)
        foe.hp = 1
        f.command([foe], "hold")
        run(f, 3, until=lambda: not foe.alive)
        assert not foe.alive
    assert hero.kills == 7 and promoted == ["veteran", "elite"] and hero.rank == 2
    assert hero.damage == round(9 * 1.4)
    hero.hp = 30
    run(f, 5)
    assert 34 <= hero.hp <= 36                             # elites heal a little
    tower = f.add("turret", 1, 20, 3)
    tower.kills = 50
    assert tower.rank == 0                                  # buildings don't rise


def test_words_and_colours():
    from hearthglyph.engine.rts import ABOUT, ROLES, TEAM_COLOURS, VERSUS, about_from_data, rules_to_data
    from hearthglyph.errors import CorruptSaveError
    assert KINDS["yard"].label == "Construction yard" and KINDS["soldier"].label == "Soldier"
    assert all(k.role in ROLES and k.about for k in KINDS.values())
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", role="wizard")
    data = rules_to_data(KINDS)
    assert set(data["about"]) == {"blade", "arrow", "shell", "bolt", "rail", "rocket", "none", "light", "heavy",
                                  "building"}
    assert about_from_data(data) == ABOUT and about_from_data(data["kinds"]) == ABOUT
    mine = {**ABOUT, "flame": "Hot."}
    versus = {**{w: dict(r) for w, r in VERSUS.items()}, "flame": {"none": 1, "light": 1, "heavy": 1, "building": 1}}
    assert about_from_data(rules_to_data(KINDS, versus, mine))["flame"] == "Hot."
    with pytest.raises(CorruptSaveError):
        about_from_data({"about": {"blade": 3}})
    assert len(TEAM_COLOURS) >= 2 and all(len(c) == 3 for c in TEAM_COLOURS.values())


def test_kinds_as_data(tmp_path):
    from hearthglyph.engine.rts import kinds_from_data, kinds_to_data, load_kinds, save_kinds
    from hearthglyph.errors import CorruptSaveError, StorageError
    data = kinds_to_data(KINDS)
    assert {"name": "soldier", "glyph": "s", "damage": 9, "cost": 100, "role": "infantry",
            "about": KINDS["soldier"].about} == data[0]
    assert kinds_from_data(data) == KINDS
    save_kinds(tmp_path / "kinds.json", KINDS)
    assert load_kinds(tmp_path / "kinds.json") == KINDS
    with pytest.raises(CorruptSaveError):
        kinds_from_data([{"name": "a", "glyph": "a", "builds": ["b"]}])
    with pytest.raises(CorruptSaveError):
        kinds_from_data([{"name": "a", "glyph": "a", "wings": 2}])
    with pytest.raises(CorruptSaveError):
        kinds_from_data([{"name": "a", "glyph": "a", "needs": ["b"]}, {"name": "b", "glyph": "b"}])
    with pytest.raises(CorruptSaveError):
        kinds_from_data([{"name": "a", "glyph": "a", "speed": 2, "size": [2, 2]}])
    with pytest.raises(CorruptSaveError, match="weapon isn't in the table"):
        kinds_from_data([{"name": "a", "glyph": "a", "weapon": "banana"}])
    with pytest.raises(CorruptSaveError):
        kinds_from_data([{"name": "a", "glyph": "a", "weapon": ""}])
    assert UnitKind.from_data(KINDS["tank"].to_data()) == KINDS["tank"]
    with pytest.raises(StorageError):
        load_kinds(tmp_path / "missing.json")
    f = Field(OPEN, kinds=kinds_from_data(data[:1] + [{"name": "hut", "glyph": "H", "speed": 0, "builds": ["soldier"]}]))
    f.money[1] = 100
    assert f.produce(f.add("hut", 1, 3, 3), "soldier") == ""


def test_choosing_units():
    f = skirmish()
    s = Selection(f, team=1)
    found = s.box(0, 0, 30, 30)
    assert len(found) == 7 and all(not u.kind.building for u in found)   # units win over buildings
    barracks = next(u for u in f.alive(1) if u.kind.name == "barracks")
    assert s.box(7, 19, 9, 21) == [barracks]
    enemy = next(u for u in f.alive(2) if not u.kind.building)
    assert s.click(*enemy.at) is enemy and s.units == [enemy] and s.ours == []
    soldier = next(u for u in f.alive(1) if u.kind.name == "soldier")
    s.click(*soldier.at)
    ranger = next(u for u in f.alive(1) if u.kind.name == "ranger")
    s.click(*ranger.at, add=True)
    assert s.units == [soldier, ranger]
    s.click(*ranger.at, add=True)
    assert s.units == [soldier]
    assert len(s.same_kind(soldier)) == 3
    assert len(s.same_kind(soldier, within=(0, 0, 14.0, 40))) == 1
    s.box(0, 0, 30, 30)
    assert s.assign("1") == 7
    s.clear()
    assert not s.recall("1", now=10.0) and len(s) == 7
    assert s.recall("1", now=10.2)                      # twice quickly: look at them
    assert not s.recall("1", now=11.0)
    soldier.hp = 0
    f.step(1 / 30)
    assert len(s.units) == 6 and s.recall("1") is False and len(s.groups["1"]) == 6
    with pytest.raises(HearthValueError):
        s.assign("0")
    s.click(1.5, 1.5)
    assert not s.units


def test_what_a_field_refuses_and_keeps_the_same():
    with pytest.raises(HearthValueError):
        Field([])
    f = Field(OPEN)
    with pytest.raises(HearthValueError):
        f.add("soldier", 1, 0, 0)
    with pytest.raises(HearthValueError):
        f.add("dragon", 1, 3, 3)
    with pytest.raises(HearthValueError):
        UnitKind("x", "xx")
    assert set(ORDERS) == {"move", "attack", "attack_move", "patrol", "guard", "hold", "stop", "harvest", "board",
                           "unload"}
    assert len({len(r) for r in SKIRMISH}) == 1

    def play():
        g = skirmish(seed=3)
        g.command(fighters(g), "attack_move", at=(64.5, 13.5))
        run(g, 40)
        return [(u.id, round(u.x, 6), round(u.y, 6), u.hp) for u in g.units]
    assert play() == play()


def test_formations():
    f = Field(OPEN)
    line = f.formation((14.5, 7.5), 5, "line", facing=(1, 0))        # facing east: a rank north to south
    assert {x for x, _ in line} == {14.5} and sorted(y for _, y in line) == [5.5, 6.5, 7.5, 8.5, 9.5]
    line = f.formation((14.5, 7.5), 5, "line", facing=(0, 1))
    assert {y for _, y in line} == {7.5}
    col = f.formation((14.5, 7.5), 6, "column", facing=(1, 0))
    assert len({x for x, _ in col}) == 3 and len({y for _, y in col}) == 2
    box = f.formation((14.5, 7.5), 9, "box", facing=(1, 0))
    assert len({x for x, _ in box}) == 3 and len({y for _, y in box}) == 3
    wedge = f.formation((14.5, 7.5), 6, "wedge", facing=(1, 0))
    assert wedge[0] == (14.5, 7.5) and all(x < 14.5 for x, _ in wedge[1:])   # the point in front
    for kind in FORMATIONS:
        spots = f.formation((2.5, 1.5), 12, kind, facing=(-1, -1))       # into a corner: all still open
        assert len(set(spots)) == 12 and all(f.walkable(int(x), int(y)) for x, y in spots)
    with pytest.raises(HearthValueError):
        f.formation((5.5, 5.5), 3, "phalanx")
    rangers = [f.add("ranger", 1, 2, y) for y in (2, 3)]
    soldiers = [f.add("soldier", 1, 3, y) for y in (2, 3, 4)]
    f.command(rangers + soldiers, "move", at=(20.5, 7.5), formation="column")
    by_x = sorted(rangers + soldiers, key=lambda u: -u.order.at[0])
    assert by_x[0].order.at[0] == 20.5 and all(u.kind.name == "soldier" for u in by_x[:2])   # in front
    assert by_x[-1].kind.name == "ranger"                                                    # at the back
    with pytest.raises(HearthValueError):
        f.command(soldiers, "move", at=(9.5, 9.5), formation="phalanx")


def test_a_crowd_shares_a_flow_field_and_crosses_a_bridge():
    f = Field(SKIRMISH)
    cells = [(x, y) for y in range(13, 27) for x in range(8, 18) if f.walkable(x, y)]
    crowd = [f.add("soldier", 1, x, y) for x, y in cells[:40]]
    f.command(crowd, "move", at=(62.5, 20.5), formation="box")
    slots = {u.id: u.order.at for u in crowd}
    f.step(1 / 30)
    assert len({u.order.via for u in crowd}) == 1 and len(f._flows) == 1
    t = run(f, 60, until=lambda: not any(u.orders for u in crowd))
    assert t < 45
    run(f, 10)                                               # the last shuffle into place
    assert all(math.dist(u.at, slots[u.id]) < 0.8 for u in crowd)
    few = crowd[:CROWD - 1]
    f.command(few, "move", at=(20.5, 20.5))
    assert all(u.order.via is None for u in few)           # a few find their own ways


def test_keeping_together():
    f = Field(OPEN)
    fast = f.add("scout", 1, 2, 3)
    slow = f.add("soldier", 1, 2, 5)
    f.command([fast, slow], "move", at=(25.5, 4.5), together=True)
    assert fast.order.pace == slow.order.pace == slow.kind.speed
    run(f, 4)
    assert abs(fast.x - slow.x) < 1.0
    f.command([fast, slow], "move", at=(2.5, 4.5))
    run(f, 2)
    assert fast.x < slow.x - 3                                # each at its own pace


def test_fog_of_war():
    rows = ["#" * 30] + ["#" + "." * 28 + "#" for _ in range(5)] + ["#" + "." * 13 + "TT" + "." * 13 + "#"] + \
        ["#" + "." * 28 + "#" for _ in range(5)] + ["#" * 30]
    f = Field(rows)
    spotted = []
    f.on_event = lambda name, data: spotted.append((data["team"], data["unit"].kind.name)) if name == "spotted" else None
    me = f.add("scout", 1, 3, 6)                          # sight 10
    behind = f.add("soldier", 2, 18, 6)                   # behind the woods, in range
    near = f.add("ranger", 2, 9, 9)
    f.step(1 / 30)
    assert f.visible(1, 9, 9) and not f.visible(1, 18, 6) and not f.visible(1, 25, 2)
    assert f.sees(1, near) and not f.sees(1, behind) and f.sees(1, me)
    assert f.explored(1, 9, 9) and not f.explored(1, 25, 2)
    assert (1, "ranger") in spotted and (1, "soldier") not in spotted
    assert f.enemies_near(me, 20) == [near]               # only who it can see
    f.command([me], "move", at=(25.5, 2.5))
    run(f, 8, until=lambda: not me.orders or not me.alive)
    assert f.explored(1, 25, 2)
    assert f.explored(1, 3, 6) and not f.visible(1, 3, 6) or not me.alive   # explored stays explored
    f.fog = False
    assert f.visible(1, 27, 10) and f.sees(1, behind)
    open_ = Field(["." * 12 for _ in range(6)])           # no walls round it: sight runs to the edge
    open_.add("soldier", 1, 1, 1)
    assert (0, 0) in open_.view(1, 1, 7.0) and (11, 5) not in open_.view(1, 1, 7.0)


def test_the_lab_in_the_fog():
    from hearthglyph.bench.rts_ui import RtsScene
    sc = RtsScene()
    app = App(sc, headless=(120, 34))
    app.step(dt=0)
    hidden = next(u for u in sc.field.alive(2) if u.kind.name == "scout")
    assert not sc.field.sees(1, hidden)
    sc.look_at(hidden.at)
    app.step(dt=0)
    sc._clicked(*hidden.at, adding=False)
    assert not sc.sel.units                              # can't choose what you can't see
    sc.sel.box(0, 0, 40, 40)
    sc.smart(hidden.at)
    assert all(u.order.kind == "move" for u in sc.sel.ours)   # so a right-click there only moves
    mx, my, cols, rows, k = sc.mini_at
    app.feed(Mouse(mx + cols - 1, my + rows - 1, "left", "press"))
    app.step(dt=0)
    vw, vh = sc.view_tiles()
    assert sc.cam[0] + vw >= sc.field.width - 1                # looked at the far corner
    app.feed(Mouse(mx + 2, my + 1, "right", "press"))
    app.step(dt=0)
    assert all(u.order.kind == "move" and u.order.at[0] < 15 for u in sc.sel.ours)
    app.feed(Key.parse("tab"))
    app.step(dt=0)
    assert sc.mini_at is None
    app.feed(Key.parse("v"))
    app.step(dt=0)
    assert not sc.field.fog and sc.field.sees(1, hidden)
    app.feed(Key.parse("o"))                             # re-forms the chosen at once
    app.step(dt=0)
    assert sc.formation == "line" and all(u.order.kind == "move" for u in sc.sel.ours)


def test_the_lab_sidebar():
    from hearthglyph.bench.rts_ui import SIDE, RtsScene
    sc = RtsScene()
    app = App(sc, headless=(120, 34))
    app.step(dt=0)
    f = sc.field

    def row(what, name):
        return next(r for r, w, n in sc.items if (w, n) == (what, name))

    def click(x, y, button="left"):
        app.feed(Mouse(x, y, button, "press"))
        app.step(dt=0)
    side = 120 - SIDE + 4
    yard = sc.maker()
    assert yard.kind.name == "yard" and [n for _, w, n in sc.items if w == "make"] == list(yard.kind.builds)
    click(side, row("make", "plant"))
    click(side, row("make", "plant"))
    assert yard.queue == ["plant", "plant"] and f.money[1] == 900
    click(side, row("make", "plant"), "right")
    assert yard.queue == ["plant"] and f.money[1] == 1200
    money = f.money[1]
    f.money[1] = 50
    click(side, row("make", "factory"))
    assert "needs 750 more" in sc.message and yard.queue == ["plant"]
    f.money[1] = money
    for _ in range(30 * 9):
        app.step(dt=1 / 30)
    assert f.ready[1] == ["plant"]
    click(side, row("place", "plant"))
    assert sc.placing == "plant"

    def at(wx, wy):
        return (int(wx) - sc.cam[0]) * 2, int(wy) - sc.cam[1] + 1
    click(*at(30, 12))                                                # too far from the base
    assert sc.placing == "plant" and "too far" in sc.message
    app.feed(Mouse(*at(14, 12), "none", "move"))
    app.step(dt=0)
    assert sc.hover is not None
    click(*at(14, 12))
    assert not sc.placing and f.taken.get((14, 12)) is not None and f.taken[(14, 12)].kind.name == "plant"
    app.feed(Key.parse("b"))
    app.step(dt=0)
    assert sc.maker().kind.name == "barracks" and sc.sel.units == [sc.maker()]
    app.feed(Key.parse("]"))
    app.feed(Key.parse("enter"))
    app.step(dt=0)
    assert sc.maker().queue == ["soldier"] or sc.maker().queue == ["ranger"] or "Can't" in sc.message
    app.feed(Key.parse("backspace"))
    app.step(dt=0)
    assert sc.maker().queue == []
    f.ready[1] = ["barracks"]
    app.step(dt=0)
    app.feed(Key.parse("b"))
    app.step(dt=0)
    sc.pick = 0
    app.feed(Key.parse("enter"))
    app.step(dt=0)
    assert sc.placing == "barracks"
    app.feed(Key.parse("escape"))
    app.step(dt=0)
    assert not sc.placing and f.ready[1] == ["barracks"]


def test_the_lab():
    from hearthglyph.bench.rts_ui import RtsScene
    clock = [0.0]
    sc = RtsScene(clock=lambda: clock[0])
    app = App(sc, headless=(120, 34))
    app.step(dt=0)

    def at(wx, wy):
        return (int(wx) - sc.cam[0]) * 2, int(wy) - sc.cam[1] + 1

    def feed(*evs):
        for ev in evs:
            app.feed(ev)
        app.step(dt=0)
    feed(Mouse(*at(11, 15), "left", "press"), Mouse(*at(16, 19), "left", "drag"), Mouse(*at(16, 19), "left", "release"))
    assert len(sc.sel.units) == 6
    feed(Key.parse("c"), Key.parse("1"))
    assert len(sc.sel.groups["1"]) == 6
    feed(Mouse(*at(30, 14), "right", "press"))
    assert all(u.order and u.order.kind == "move" for u in sc.sel.units)
    for _ in range(60):
        app.step(dt=1 / 30)
    assert sc.field.time > 1.5
    enemy = next(u for u in sc.field.alive(2) if u.kind.name == "scout")
    sc.field.fog = False                                 # (it's out in the fog)
    sc.look_at(enemy.at)
    app.step(dt=0)
    feed(Key.parse("w"), Mouse(*at(*enemy.at), "right", "press"))
    assert sc.queue and all(u.orders[-1].kind == "attack" and u.orders[-1].target is enemy for u in sc.sel.units)
    feed(Key.parse("w"), Key.parse("a"), Mouse(*at(55, 20), "left", "press"))
    assert all(u.orders[0].kind == "attack_move" and len(u.orders) == 1 for u in sc.sel.units)
    feed(Key.parse("h"))
    assert all(u.order.kind == "hold" for u in sc.sel.units)
    feed(Key.parse("escape"))
    assert not sc.sel.units
    feed(Key.parse("1"))
    assert len(sc.sel.units) == 6
    clock[0] = 0.2
    feed(Key.parse("1"))                                 # twice: looks at them
    mid = sc.sel.middle()
    vw, vh = sc.view_tiles()
    assert sc.cam[0] <= mid[0] <= sc.cam[0] + vw
    feed(Key.parse("ctrl+2"))
    assert len(sc.sel.groups["2"]) == 6
    barracks = next(u for u in sc.field.alive(1) if u.kind.building)
    sc.look_at(barracks.at)
    app.step(dt=0)
    feed(Mouse(*at(*barracks.at), "left", "press"), Mouse(*at(*barracks.at), "left", "release"))
    assert sc.sel.units == [barracks]
    feed(Mouse(*at(barracks.x + 4, barracks.y), "right", "press"))
    assert barracks.rally is not None and "Rally" in sc.message
    feed(Key.parse("o"), Key.parse("o"), Key.parse("j"))
    assert sc.formation == "column" and sc.together
    n = len(sc.field.alive(1))
    feed(Key.parse("x"))
    assert len(sc.field.alive(1)) == n + 20
    feed(Key.parse("space"))
    t = sc.field.time
    app.step(dt=0.5)
    assert sc.paused and sc.field.time == t
    feed(Key.parse("r"))
    assert sc.field.time == 0 and not sc.sel.units
    feed(Key.parse("q"))
    assert not app.running
