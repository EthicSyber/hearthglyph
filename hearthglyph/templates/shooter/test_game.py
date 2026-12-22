"""Tests for __TITLE__. Run them with: pytest"""
import math

import game
from hearthglyph.engine import Stats
from hearthglyph.engine.level3d import Level3D
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.shoot3d import Trail3D
from hearthglyph.term import App, Key


def start(**kw):
    g = game.Game(keep=False, seed=1, **kw)
    app = App(g, headless=(60, 18), fps=30)
    app.step(dt=0)
    return g, app


def test_every_level_can_be_played():
    files = game.level_files()
    assert len(files) >= 2
    for path in files:
        level = Level3D.load(path)
        kinds = [i["kind"] for i in level.items]
        assert "exit" in kinds and "foe" in kinds
        w = level.build()
        locks = {m.key for m in w.machines if m.key}
        assert locks <= {p.data["key"] for p in w.pickups if "key" in p.data}      # every lock has its key


def test_the_crawler_and_the_axe_are_ours():
    arm = Level3D.load(game.level_files()[0]).armoury
    assert set(arm.foes) == {"crawler"} and set(arm.weapons) == {"axe"}
    g, app = start(first=1)
    assert any(f.kind == arm.kinds["crawler"] for f in g.battle.foes)
    assert g.battle.give("axe") and g.battle.weapon.damage == arm.weapons["axe"].damage


def test_enemies_come_for_you():
    g, app = start()
    for _ in range(300):
        app.step(dt=0.1)
        if g.battle.health < 100:
            break
    assert g.battle.health < 100


def test_falling_and_trying_again():
    g, app = start()
    g.battle.hurt(500)
    app.step(dt=0.05)
    assert not g.battle.alive and g.tally.falls == 1
    app.feed(Key("enter"))
    app.step(dt=0)
    assert g.battle.alive and g.index == 0


def go(g, app, goal, seconds=60):
    """Walk to a place, opening doors and fighting what's in sight on the way."""
    way = Trail3D(g.world, reach=90)
    end = g.time + seconds
    while g.time < end and g.battle.alive and not g.finished:
        b, you = g.battle, g.you
        foes = [f for f in b.foes if f.alive and f.middle.distance(you.eyes) < 14 and g.world.sees(you.eyes, f.middle)]
        if foes:
            foe = min(foes, key=lambda f: f.middle.distance(you.eyes))
            look = foe.middle - you.eyes
            you.yaw = math.degrees(math.atan2(look.x, -look.z))
            bow = b.weapons.index("crossbow") if "crossbow" in b.weapons else 0
            b.choose(bow if b.ammo.get("bolts") or b.loaded.get("crossbow") else 0)
            b.fire(look)
            if b.weapon.way == "swing" and look.length > 1.8:
                you.walk(0.12)
        else:
            if Vec3(goal[0] - you.at.x, 0, goal[2] - you.at.z).length < 0.8 and abs(goal[1] - you.at.y) < 1:
                return True
            way.update(goal, 300)
            step = (way.onward(you.at) or Vec3(*goal)) - you.at
            far = math.hypot(step.x, step.z)
            if far > 0.05:
                you.yaw = math.degrees(math.atan2(step.x, -step.z))
                was = you.at
                you.move(step.x / far * 0.16, step.z / far * 0.16)
                if was.distance(you.at) < 0.05 and g.world.use(you, g.keys) == "opening":
                    way.forget()
        app.step(dt=1 / 30)
    return g.finished


def test_the_first_level_can_be_got_out_of():
    g, app = start()
    for goal in ((0, 0.06, 8.5), (12.5, 2.4, -5), (13, 2.4, -13)):          # the crossbow, up the steps, the key
        assert go(g, app, goal), goal
    assert "gold" in g.keys
    assert go(g, app, (0, 0, -13.5)) and go(g, app, (0, 0.4, -20)) and g.finished
    health, bolts = g.battle.health, g.battle.ammo["bolts"] + g.battle.loaded["crossbow"]
    app.feed(Key("enter"))
    app.step(dt=0)
    assert g.index == 1 and g.battle.weapons == ["sword", "crossbow"]          # what you have comes along
    assert g.battle.health == min(100, health + g.rest)
    assert g.battle.ammo["bolts"] + g.battle.loaded["crossbow"] == bolts


def test_the_editor_plays_in_this_game():
    ed = game.editor()
    app = App(ed, headless=(110, 30))
    app.step(dt=0)
    assert ed.trouble == "" and "crawler" in ed.fighting("foe") and "axe" in ed.fighting("weapon")
    app.feed(Key("f5"))
    app.step(dt=0)
    assert isinstance(app.scene, game.Game) and not app.scene.keep


def test_records_are_kept():
    g, app = start()
    g.records = Stats(game.GAME, save=False)
    g.out_of(0, 32.5, g.tally)
    assert g.records["time-1"] == 32.5
