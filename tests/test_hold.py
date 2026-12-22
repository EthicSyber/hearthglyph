"""Ember Hold: true 3D, the Ash Road to the Cinder Warden."""
import math

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine import Stats
from hearthglyph.engine.armoury3d import hits
from hearthglyph.engine.level3d import Level3D
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.shoot3d import Trail3D
from hearthglyph.errors import HearthValueError
from hearthglyph.games.hold import EmberHold, level_files, trophies
from hearthglyph.games.title import TitleScene
from hearthglyph.term import App, Key


def start(first=0):
    g = EmberHold(first=first, save=False, seed=1, mode="quadrant")
    app = App(g, headless=(40, 12), fps=30)
    app.step(dt=0)
    return g, app


def test_the_levels():
    files = level_files()
    assert [Level3D.load(p).name for p in files] == ["The Ash Road", "The Cinder Halls", "The Forge"]
    arm = Level3D.load(files[0]).armoury
    assert set(arm.foes) == {"ash wolf", "ash spider", "black widow", "cinder wisp", "shade", "royal wraith", "armoured wraith", "wraith king",
                             "guard golem", "stone golem", "cinder lord", "cinder warden"}
    assert set(arm.weapons) == {"war axe", "maul", "cinder", "violet fire", "venom", "king's fire", "ember storm"}
    warden, kinds = arm.kinds["cinder warden"], arm.arms
    assert hits(kinds["crossbow"], warden) > 100 and hits(kinds["maul"], warden) <= 8 and hits(kinds["staff"], warden) <= 11   # bolts hardly scratch it
    for i, path in enumerate(files):
        w = Level3D.load(path).build()
        keys = {p.data["key"] for p in w.pickups if "key" in p.data} | {m.data["carries"] for m in w.marks if m.data.get("carries")}
        locks = {m.key for m in w.machines if m.key}
        assert locks and locks <= keys                                          # every lock has its key, on the ground or carried
        assert any(f.kind.name == "cinder warden" for f in EmberHold(first=i, save=False).battle.foes) == (i == 2)


def go(g, app, goal, seconds=90, tough=False):
    """Walk somewhere, opening doors and fighting what's in sight (``tough``: whatever it costs)."""
    way = Trail3D(g.world, reach=110)
    end = g.time + seconds
    while g.time < end and g.battle.alive and not g.finished:
        b, you = g.battle, g.you
        if tough:
            b.health = b.most_health
        foes = [f for f in b.foes if f.alive and f.middle.distance(you.eyes) < 16 and g.world.sees(you.eyes, f.middle)]
        if foes:
            look = min(foes, key=lambda f: f.middle.distance(you.eyes)).middle - you.eyes
            you.yaw = math.degrees(math.atan2(look.x, -look.z))
            b.choose(b.weapons.index("crossbow") if "crossbow" in b.weapons and (b.ammo.get("bolts") or b.loaded.get("crossbow")) else 0)
            b.fire(look)
            if b.weapon.way == "swing" and look.length > 1.9:
                you.walk(0.12)
        else:
            if Vec3(goal[0] - you.at.x, 0, goal[2] - you.at.z).length < 0.8:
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


def test_up_the_ash_road():
    g, app = start()
    for goal in ((0, 0, 26), (6.4, 0, 14.2), (6.8, 0, 2.6), (0, 0, -21), (0, 0, -27)):  # the crossbow is beside a cottage
        assert go(g, app, goal, tough=True), goal
    assert "gate" in g.keys and any(f.kind.name == "shade" for f in g.battle.foes)   # the guard golem called for help, and dropped the key
    for _ in range(30):
        g.world.use(g.you, g.keys)
        app.step(dt=1 / 30)
    assert go(g, app, (0, 0.4, -36)) and g.finished and g.battle.alive
    app.feed(Key("enter"))
    app.step(dt=0)
    assert g.index == 1 and "crossbow" in g.battle.weapons


def test_the_warden_carries_the_last_key():
    g, app = start(2)
    g.records = Stats("hold-test", save=False)
    g.trophies = trophies(g.records, save=False)
    assert g.world.use(g.you, set()) is None
    warden = next(f for f in g.battle.foes if f.kind.name == "cinder warden")
    assert warden.hp == 680
    g.battle.give("crossbow")
    g.battle.harm(warden, 30, kind="pierce")
    app.step(dt=0.05)
    assert warden.hp == pytest.approx(680 - 3.6) and "hardly feels" in g.message
    g.battle.give("war axe")
    g.battle.harm(warden, 1000)
    app.step(dt=0.05)
    assert "ember" in g.keys and "drops the ember key" in g.message
    assert g.trophies.has("warden") and g.trophies.has("axe")
    g.you.at = Vec3(17.4, 0.4, -11)
    g.you.yaw = 90
    assert g.world.use(g.you, g.keys) == "opening"                          # the way out, past the wraiths


def test_the_forge_door_shuts_behind_you():
    g, app = start(2)
    door = next(m for m in g.world.machines if m.name == "forge door")
    g.you.at = Vec3(0, 0.4, 2.2)
    g.you.yaw = 0
    assert g.world.use(g.you, g.keys) == "opening"
    for f in g.battle.foes:
        f.hp = 0                                                               # nobody in the way
    app.step(dt=1)
    g.you.at = Vec3(0, 0.4, -2)
    app.step(dt=1 / 30)
    assert g.you.at.z < -1.2 and g.sealed and "shut behind you" in g.message
    for _ in range(150):
        app.step(dt=1 / 30)
    assert door.state == "closed"
    g.you.yaw = 180
    g.you.at = Vec3(0, 0.4, -0.6)
    assert g.world.use(g.you, g.keys) != "opening"


def test_the_hidden_shrine():
    g, app = start(1)
    g.records = Stats("hold-test", save=False)
    g.trophies = trophies(g.records, save=False)
    lord = next(f for f in g.battle.foes if f.kind.name == "cinder lord")
    assert lord.kind.taken("fire") == 0.2 and lord.kind.summons == "cinder wisp"
    wisps = sum(f.kind.name == "cinder wisp" for f in g.battle.foes)
    g.battle.harm(lord, 140)
    app.step(dt=0.05)
    assert sum(f.kind.name == "cinder wisp" for f in g.battle.foes) == wisps + 1 and "answers the call" in g.message
    g.battle.harm(lord, 1000)
    app.step(dt=0.05)
    assert g.trophies.has("lord")


def test_the_command_and_the_menu():
    scene, title = _scene("hold", build_parser().parse_args(["hold", "3"]))
    assert isinstance(scene, EmberHold) and scene.index == 2 and title == "Ember Hold"
    with pytest.raises(HearthValueError):
        _scene("hold", build_parser().parse_args(["hold", "9"]))
    t = TitleScene()
    app = App(t, headless=(84, 26))
    app.step(dt=0)
    t.menu.index = [i.value for i in t.menu.items].index("hold")
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, EmberHold) and app.scene.index == 0
