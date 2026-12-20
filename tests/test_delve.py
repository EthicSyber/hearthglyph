import tempfile

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine.paths import DijkstraMap
from hearthglyph.engine.rogue import KINDS, Run, SLOTS
from hearthglyph.engine.settings import Stats
from hearthglyph.errors import HearthValueError
from hearthglyph.games.delve import DEPTH, DelveRun, DelveScene
from hearthglyph.term import App, Key

KIND = {k.key: k for k in KINDS}

def better(run, thing):
    from hearthglyph.engine.rogue import SLOTS
    slot = SLOTS.get(thing.base.kind)
    if not slot: return False
    cur = run.hero.worn.get(slot)
    score = lambda t: sum(t.stats.values()) if t else -1
    return score(thing) > score(cur)

def step(run):
    h, f = run.hero, run.floor
    # wear better things
    for i, t in enumerate(h.pack):
        if better(run, t) and t not in h.worn.values():
            return run.act("use", i)
    if h.hp * 3 < h.max_hp:
        for i, t in enumerate(h.pack):
            if t.base.kind == "potion":
                return run.act("use", i)
    for dx, dy in ((1,0),(-1,0),(0,1),(0,-1)):
        a = f.actor_at(h.at[0]+dx, h.at[1]+dy)
        if a: return run.act("move", dx, dy)
    if f.items.get(h.at) and len(h.pack) < 18 and id(f.items[h.at][0]) not in run.__dict__.get("junk", ()):
        return run.act("get")
    if run.depth == 0:
        if run.carrying_prize(): return False
        goal = f.down
    elif run.carrying_prize():
        goal = f.up
        if h.at == goal: return run.act("up")
    else:
        goal = f.down if f.down and f.special.get(f.down) == ">" else f.map.exit
        if h.at == goal:
            return run.act("down") if f.special.get(goal) == ">" else run.act("get")
    if h.at == goal and run.depth == 0:
        return run.act("down")
    # pick up loot seen nearby first
    junk = run.__dict__.setdefault("junk", set())
    if len(h.pack) >= 18:
        worn = {id(t) for t in h.worn.values()}
        for i, t in enumerate(h.pack):
            if id(t) not in worn and t.base.kind not in ("potion", "prize"):
                junk.add(id(t))
                return run.act("drop", i)
    near = [c for c in f.items if f.vision.is_seen(*c) and abs(c[0]-h.at[0])+abs(c[1]-h.at[1]) < 12
            and len(h.pack) < 18 and any(id(i) not in junk for i in f.items[c])]
    aim = run.__dict__.get("aim")
    if aim not in f.items or aim == h.at or run.__dict__.get("aim_floor") != run.depth:
        aim = near[0] if near else None
        run.aim, run.aim_floor = aim, run.depth
    goals = [aim] if aim else [goal]
    m = DijkstraMap(f.grid, goals)
    nxt = m.step(*h.at, blocked=({p.at for p in run.life.people} if run.depth == 0 else set()))
    if nxt is None:
        return run.act("wait")
    return run.act("move", nxt[0]-h.at[0], nxt[1]-h.at[1])

def play(run, turns=6000):
    for _ in range(turns):
        if run.over: break
        if not step(run):
            run.act("wait")
    return run


def quiet(seed=1):
    return DelveScene(seed, stats=Stats("delve", folder=tempfile.mkdtemp(), save=False), save=False)


def test_floors():
    run = Run(4, depth=3)
    assert run.depth == 1 and run.floor.special[run.floor.up] == "<"
    for d in (1, 2, 3):
        f = run.floors.get(d) or run.make_floor(d)
        far = DijkstraMap(f.grid, [f.up])
        assert far.at(*f.down) < float("inf")
        assert len(f.actors) >= 4 and all(f.walkable(*a.at) for a in f.actors)
        assert (f.special.get(f.down) == ">") == (d < 3)
    last = run.make_floor(3)
    assert any(a.kind.boss for a in last.actors) and last.items[last.down][0].base.key == "prize"
    assert Run(4, depth=3).floor.map.rows == run.floor.map.rows
    deep = Run(4).make_floor(5)
    rat = next((a for a in deep.actors if a.kind.key == "rat"), None) or Run(4).spawn(deep, KIND["rat"], deep.up)
    assert rat.max_hp > KIND["rat"].hp and rat.attack > KIND["rat"].attack
    with pytest.raises(HearthValueError):
        Run(1, depth=0)


def test_monsters_chase_hit_and_flee():
    run = Run(2, depth=2)
    f = run.floor
    f.actors.clear()
    hx, hy = run.hero.at
    spot = next(c for c in f.grid.cells() if 3 <= abs(c[0] - hx) + abs(c[1] - hy) <= 4
                and f.vision.is_visible(*c))
    goblin = run.spawn(f, KIND["goblin"], spot)
    start = abs(spot[0] - hx) + abs(spot[1] - hy)
    run.act("wait")
    assert abs(goblin.at[0] - hx) + abs(goblin.at[1] - hy) < start          # it saw you and came
    for _ in range(6):
        run.act("wait")
    assert run.hero.hp < run.hero.max_hp and any("goblin" in line for line in run.log)
    goblin.hp = 1                                                            # badly hurt: it runs
    before = abs(goblin.at[0] - hx) + abs(goblin.at[1] - hy)
    run.act("wait")
    run.act("wait")
    assert abs(goblin.at[0] - hx) + abs(goblin.at[1] - hy) > before


def test_fighting_loot_and_the_pack():
    run = Run(3, depth=2)
    f = run.floor
    f.actors.clear()
    x, y = run.hero.at
    side = next((dx, dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if f.walkable(x + dx, y + dy))
    rat = run.spawn(f, KIND["rat"], (x + side[0], y + side[1]))
    run.act("move", *side)
    while rat.alive:
        run.hit(rat)
    assert run.beaten == {"rat": 1} and run.hero.xp == 1
    sword = run.forge.make("sword", 1, rarity="rare")
    f.items[run.hero.at] = [sword, run.forge.make("potion", 1, count=2)]
    assert run.act("get") and run.act("get") and not run.act("get")
    assert [t.base.key for t in run.hero.pack] == ["sword", "potion"]
    f.items[run.hero.at] = [run.forge.make("potion", 2)]
    run.act("get")
    assert len(run.hero.pack) == 2 and run.hero.pack[1].count == 3            # potions stack
    before = run.hero.attack
    run.act("use", 0)
    assert run.hero.worn["weapon"] is sword and run.hero.attack == before + sword.stats["attack"] + sum(
        sword.stats.get(k, 0) for k in ("fire", "ice", "shock"))
    run.hero.hp = 5
    run.act("use", 1)
    assert run.hero.hp > 5 and run.hero.pack[1].count == 2
    run.act("drop", 0)
    assert "weapon" not in run.hero.worn and f.items[run.hero.at][-1] is sword
    run.gain(100)
    assert run.hero.level > 2 and run.hero.hp == run.hero.max_hp > 20
    assert set(SLOTS) == {"weapon", "armour", "trinket"}


def test_the_town_and_its_jobs():
    run = DelveRun(5)
    assert run.depth == 0 and run.floor.lit and run.hero.worn["weapon"].base.key == "dagger"
    giver = next(q for q in run.board if q.kind == "hunt")
    person = next(p for p in run.life.people if p.name == giver.giver)
    run.talk(person)
    assert giver.state == "active" and giver.offer in run.log[-2]
    run.hero.at = run.floor.down
    run.act("down")
    assert run.depth == 1
    for d in range(2, DEPTH):                         # walk down to where the hunt is
        if giver.state == "active" and giver.current.goal == "beat":
            break
        run.hero.at = run.floor.down
        run.act("down")
    monster = giver.current.target
    kind = next(k for k in KINDS if k.name == monster)
    for _ in range(giver.current.count):
        foe = run.spawn(run.floor, kind, run.hero.at)
        foe.hp = 0
        run.beaten[kind.key] = run.beaten.get(kind.key, 0) + 1
        run.progress.beat(monster)
    run.check_quests()
    assert giver.state == "ready"
    run.depth = 0
    gold = run.hero.gold
    run.talk(person)
    assert giver.state == "done" and run.hero.gold == gold + giver.gold
    inn = run.town.find("inn")[0]
    run.hero.at, run.hero.hp, run.hero.gold = inn.inside[0], 3, 100
    assert run.rest() and run.hero.hp == run.hero.max_hp and run.hero.gold == 90
    shop = run.town.find("shop")[0]
    run.hero.at = shop.inside[0]
    potions = sum(t.count for t in run.hero.pack if t.base.key == "potion")
    assert run.buy() and sum(t.count for t in run.hero.pack if t.base.key == "potion") == potions + 1
    run.hero.at = run.town.gate
    assert not run.buy() and not run.rest()


def test_a_bot_wins_and_one_loses():
    won = play(DelveRun(1), 3000)
    assert won.over == "won" and won.depth == 0 and won.carrying_prize()
    assert any(k.boss for k in KINDS if won.beaten.get(k.key))
    run = DelveRun(2)
    run.hero.at = run.floor.down
    run.act("down")
    x, y = run.hero.at
    spot = next((x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if run.floor.walkable(x + dx, y + dy))
    run.spawn(run.floor, KIND["skeleton"], spot).awake = True
    run.hero.hp = 2
    for _ in range(50):
        if run.over:
            break
        run.act("wait")
    assert run.over == "dead" and "fall" in run.log[-1]
    assert not run.act("wait")


def test_the_scene():
    scene = quiet(1)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert "Ember Delve · the town" in app.screen.front.text() and "rest" in app.screen.front.text()
    for k in ("right", "right", "i", "down", "escape"):
        app.feed(Key(k))
    app.step(dt=0)
    assert scene.run.turn >= 1 and not scene.pack_open
    run = scene.run
    run.hero.at = run.floor.down
    app.feed(Key(">"))
    app.step(dt=0)
    assert "floor 1 of 6" in app.screen.front.text() and scene.stats["deepest"] == 1
    run.over = "dead"
    app.feed(Key("enter"))
    app.step(dt=0)
    assert scene.run is not run and scene.run.seed == 2
    got, _ = _scene("delve", build_parser().parse_args(["delve", "--seed", "4"]))
    assert isinstance(got, DelveScene) and got.run.seed == 4
