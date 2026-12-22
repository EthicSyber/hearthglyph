"""Fighting in 3D levels: weapons, enemies and how they find you, pickups, and playing it."""
import math
from dataclasses import replace

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.worldedit import WorldEditor
from hearthglyph.engine.level3d import FOE_NAMES, SUPPLIES, WEAPON_NAMES, Level3D, LevelWalk3D, load_level3d
from hearthglyph.engine.armoury3d import Armoury3D
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.render3d import Camera3D, Renderer3D
from hearthglyph.engine.settings import SettingsScene
from hearthglyph.engine.shoot3d import FOES, HELP, WEAPONS, Battle3D, Campaign3D, Foe3D, FoeKind3D, Shooter3D, Trail3D, Weapon3D, play_level
from hearthglyph.engine.world3d import Mover3D, World3D, block, door3d, stairs
from hearthglyph.errors import HearthglyphException, HearthValueError
from hearthglyph.term import App, Key, Mouse
from hearthglyph.term.pixels import PixelCanvas

GROUND = block((-20, -1, -20), (20, 0, 20))
STILL = replace(FOES["skeleton"], speed=0.0, damage=0.0, flinch=0.0)


def fight(*foes, world=None, at=(0, 0, 5), **more):
    w = world or World3D([GROUND])
    heard = []
    b = Battle3D(w, Mover3D(w, at), [Foe3D(w, k, p) for k, p in foes], on_event=lambda e, x: heard.append(e), seed=1, **more)
    return b, heard


def run(b, seconds, walk=0.0):
    for _ in range(round(seconds * 60)):
        if walk:
            b.you.walk(walk / 60)
        b.world.update(1 / 60, [b.you, *(f.body for f in b.foes)])
        b.you.update(1 / 60)
        b.update(1 / 60)


# ------------------------------------------------------------------------------- weapons
def test_a_shot_hits_the_first_in_line_and_walls_stop_it():
    b, heard = fight((STILL, (0, 0, 0)), (STILL, (0, 0, -3)), weapons=("crossbow",), ammo={"bolts": 2}, help="off")
    assert b.loaded["crossbow"] == 6 and b.ammo["bolts"] == 8
    assert b.fire() and not b.fire()                                       # not so fast
    run(b, 0.7)
    assert b.foes[0].hp == 40 and b.foes[1].hp == 70 and heard[:2] == ["fire", "hit"] or "hit" in heard
    b.you.yaw = 40
    assert b.fire()
    run(b, 0.7)
    assert b.foes[0].hp == 40                                               # wide of it
    w = World3D([GROUND, block((-3, 0, 2), (3, 3, 2.2))])
    b, heard = fight((STILL, (0, 0, 0)), world=w, weapons=("crossbow",))
    b.fire()
    assert b.foes[0].hp == 70 and "miss" in heard


def test_reloading_running_out_and_choosing():
    b, heard = fight(weapons=("sword", "crossbow"), help="off")
    b.ammo["bolts"] = 2
    b.choose(1)
    run(b, 0.3)
    for _ in range(6):
        assert b.fire()
        run(b, 0.6)
    assert b.loaded["crossbow"] == 0 and not b.fire() and b.loading > 0      # it reloads by itself
    run(b, 2)
    assert b.loaded["crossbow"] == 2 and b.ammo["bolts"] == 0 and "ready" in heard
    for _ in range(2):
        b.fire()
        run(b, 0.6)
    assert not b.fire() and heard[-1] == "empty" and not b.reload()
    b.choose(0)
    run(b, 0.4)
    assert b.weapon.name == "sword" and b.fire()                             # a sword never runs out
    b.choose(7)
    assert b.weapon.name == "sword"


def test_a_sword_reaches_only_what_is_near_and_in_front():
    b, _ = fight((STILL, (0, 0, 3.4)), (STILL, (0, 0, 7)), (STILL, (0, 0, -3)))
    b.fire()
    run(b, 0.3)
    assert [f.hp < 70 for f in b.foes] == [True, False, False]


def test_a_burst_hurts_everyone_near_it_and_you_too():
    b, heard = fight((STILL, (0, 0, -3)), (STILL, (1.6, 0, -3)), (STILL, (9, 0, -3)), weapons=("staff",))
    b.fire()
    assert len(b.shots) == 1 and len(b.world.lamps) == 0
    run(b, 0.2)
    assert len(b.world.lamps) == 1                                           # it lights its way
    run(b, 1)
    first, second, third = (70 - f.hp for f in b.foes)
    assert first == 45 and 0 < second < 45 and third == 0 and "burst" in heard and not b.shots and not b.world.lamps
    b.fire((0, -1, 0))                                                        # at your own feet
    run(b, 0.5)
    assert b.health < 100


def test_help_with_aiming():
    for help, hits in (("off", False), ("gentle", True), ("strong", True)):
        b, _ = fight((STILL, (0.9, 0, -8)), weapons=("crossbow",), help=help)
        b.fire()
        assert (b.foes[0].hp < 70) == hits
    b, _ = fight((replace(STILL, fly=3.0, model="wisp"), (0, 0, -2)), weapons=("crossbow",))
    b.fire()
    assert b.foes[0].hp < 70                                                  # up in the air, with the view level
    with pytest.raises(HearthValueError):
        fight(help="lots")


# ------------------------------------------------------------------------------- enemies
def test_an_enemy_notices_comes_and_strikes_until_it_falls():
    b, heard = fight((FOES["skeleton"], (0, 0, -6)))
    f = b.foes[0]
    f.body.yaw = 0                                                             # its back to you
    run(b, 1)
    assert f.state == "idle"
    f.body.yaw = 180
    run(b, 4)
    assert "spot" in heard and b.health < 100 and f.middle.distance(b.you.middle) < 2.2
    was = b.health
    while f.alive:
        b.fire()
        run(b, 0.1)
    assert b.beaten == 1 and b.left == 0 and heard[-1] == "dead" and b.health > was - 60
    run(b, 15)
    assert not b.foes                                                          # and they don't lie there for ever


def test_a_wisp_keeps_away_and_throws():
    b, heard = fight((FOES["wisp"], (0, 0, 1)))
    b.foes[0].wake(b)
    run(b, 8)
    f = b.foes[0]
    assert "throw" in heard and "hurt" in heard and f.middle.distance(b.you.middle) > 3 and f.body.at.y > 0.7
    b.hurt(1000)
    assert not b.alive and heard[-1] == "died" and not b.fire()
    b.hurt(5)
    assert b.health == 0


def test_noise_carries_and_being_hurt_wakes_them():
    b, _ = fight((STILL, (4, 0, -4)), (STILL, (15, 0, -15)), weapons=("crossbow",), help="off")
    for f in b.foes:
        f.body.yaw = 0
    b.fire()
    assert [f.state for f in b.foes] == ["hunt", "idle"]
    b.harm(b.foes[1], 5)
    assert b.foes[1].state == "hunt"


def test_they_come_round_corners_through_doors_and_up_stairs():
    w = World3D([GROUND, block((-20, 0, -3), (-1, 3, -2.6)), block((1, 0, -3), (6, 3, -2.6)), block((6, 0, -3), (6.4, 3, 20)),
                 block((-6, 0, 6), (-3, 2, 12)), stairs((-6, 0, 2), (-3, 2, 6), "south", 5)])
    w.add(door3d((-1, 0, -2.95), (1, 3, -2.65), "up"))
    b, heard = fight((FOES["skeleton"], (4, 0, -9)), world=w, at=(-4.5, 2.01, 9))
    f = b.foes[0]
    assert not w.sees(f.body.eyes, b.you.eyes)
    f.wake(b)
    b.health = 1e6
    b.most_health = 1e6
    for _ in range(40):
        f.lost = 0
        run(b, 0.5)
        if f.body.at.y > 1.9:
            break
    assert f.body.at.y > 1.9 and f.middle.distance(b.you.middle) < 3
    t = Trail3D(w)
    assert t.onward((0, 0, 0)) is None
    for _ in range(100):
        t.update((-4.5, 2.01, 9))
    assert t.values and t.onward((3, 0, 0)) is not None and t.onward((19, 0, 19)) is None
    w.machines[0].key = "gold"                                                  # locked: there's no way
    t.forget()
    for _ in range(100):
        t.update((-4.5, 2.01, 9))
    assert not any(p.z < -4 and abs(p.x) < 3 for p in t.values if t.values[p] < 25)


def test_nobody_stands_in_anybody_else():
    b, _ = fight(*[(FOES["skeleton"], (0.1 * i, 0, 2)) for i in range(4)])
    for f in b.foes:
        f.wake(b)
    b.health = b.most_health = 1e6
    run(b, 3)
    where = [f.body.at for f in b.foes] + [b.you.at]
    for i, p in enumerate(where):
        for q in where[i + 1:]:
            assert math.hypot(p.x - q.x, p.z - q.z) > 0.5


def test_weapons_and_kinds_are_checked():
    for bad in ({"way": "poke"}, {"damage": -1}, {"every": 0}, {"shots": 0}):
        with pytest.raises(HearthValueError):
            Weapon3D("x", **bad)
    with pytest.raises(HearthValueError):
        FoeKind3D("x", hp=0)
    assert set(FOE_NAMES) == set(FOES) and set(WEAPON_NAMES) == set(WEAPONS)
    for k in FOES.values():
        Foe3D(World3D([GROUND]), k, (0, 0, 0))


# ------------------------------------------------------------------------------- the game
def cellar():
    lv = Level3D("Cellar", sky="none", start=(0, 0.4, 5, 0), light=0.6)
    lv.add("room", low=[-5, 0, -14], high=[5, 4, 7])
    lv.add("weapon", at=[0, 0.4, 3], weapon="crossbow")
    lv.add("supply", at=[0, 0.4, 1], supply="health")
    lv.add("supply", at=[0, 0.4, 1], supply="bolts", amount=3)
    lv.add("key", at=[0, 0.4, 1], name="red")
    lv.add("foe", at=[0, 0.4, -10], foe="skeleton", turn=180, name="guard")
    lv.add("exit", low=[-4, 0.4, -13], high=[4, 3, -12])
    return lv


def test_picking_up_fighting_and_getting_out():
    done = []
    sc = Shooter3D(cellar(), on_finish=done.append, mode="quadrant", seed=2)
    app = App(sc, headless=(80, 24))
    app.step(dt=0.01)
    b = sc.battle
    assert b.weapons == ["sword"] and sc.foes == 1 and b.foes[0].name == "guard"
    sc.you.at = Vec3(0, 0.401, 3)
    app.step(dt=0.01)
    assert b.weapon.name == "crossbow" and b.loaded["crossbow"] == 6
    sc.you.at = Vec3(0, 0.401, 1)
    app.step(dt=0.01)
    assert sc.keys == {"red"} and b.ammo["bolts"] == 9 and sum(not p.taken for p in sc.world.pickups) == 1     # health isn't wanted yet
    b.hurt(40, (3, 1, 1))
    app.step(dt=0.01)
    assert b.health == 60 + SUPPLIES["health"]
    app.feed(Key("1"))
    app.step(dt=0.3)
    assert b.weapon.name == "sword"
    app.feed(Key("tab"))
    for _ in range(5):
        app.step(dt=0.1)
    hp = b.foes[0].hp
    app.feed(Key("space"))
    app.step(dt=0.05)
    assert b.loaded["crossbow"] == 5 and b.foes[0].hp < hp
    assert "guard" not in app.screen.front.text() and "crossbow" in app.screen.front.text()
    app.feed(Key("h"))
    app.step(dt=0.01)
    assert b.help == list(HELP)[2]
    for k in ("t", "w", "c", "m", "e", "left", "r"):
        app.feed(Key(k))
        app.step(dt=0.05)
    sc.you.at = Vec3(0, 0.401, -12.5)
    app.step(dt=0.01)
    assert done and sc.finished and "health" in sc.message


def test_falling_and_trying_again():
    sc = Shooter3D(cellar(), mode="quadrant")
    app = App(sc, headless=(60, 20))
    app.step(dt=0.01)
    sc.battle.hurt(500, (0, 1, -10))
    for _ in range(20):
        app.step(dt=0.1)
    assert not sc.battle.alive and sc.you.eye < 0.5 and "try again" in app.screen.front.text()
    app.feed(Key("space"))
    app.step(dt=0.01)
    app.feed(Key("enter"))
    app.step(dt=0.01)
    assert sc.battle.health == 100 and sc.you.eye == 1.6


def test_a_click_attacks_where_it_points():
    lv = cellar()
    sc = Shooter3D(lv, mode="quadrant", weapons=("crossbow",), help="off")
    sc.options.set("mouse", "click")
    app = App(sc, headless=(80, 24))
    app.step(dt=0.01)
    sc.battle.foes[0].body.at = Vec3(3, 0.401, 0)
    cam = sc.you.camera
    c = PixelCanvas.for_cells(80, 21, "quadrant")
    x, y, _ = cam.project(c, sc.battle.foes[0].middle)
    app.feed(Mouse(int(x // 2), int(y // 2) + 1, "left", "press"))
    app.step(dt=0.01)
    assert sc.battle.foes[0].hp == 40 and 20 < sc.you.yaw < 45
    app.feed(Mouse(5, 0, "left", "press"))
    app.step(dt=0.01)


def test_rooms_that_share_a_wall_have_no_gaps():
    w = load_level3d("bone-cellar").build()
    c = PixelCanvas.for_cells(100, 27, "quadrant")
    for x, z, yaw in ((0.5, 3, 190), (0, 4.5, 170), (0.3, 11.6, 3)):       # by the archway the first two rooms share
        r, cam = Renderer3D(light=None, skip_hidden=True), Camera3D((x, 2.0, z), yaw=yaw)
        w.draw(r, c, cam)
        right, up, ahead = cam.axes()
        k = math.tan(math.radians(cam.fov) / 2)
        for i in range(len(r.depth)):
            px, py = i % c.width, i // c.width
            across, high = (px + 0.5) * 2 / c.width - 1, (c.height / 2 - py - 0.5) * 2 * c.aspect / c.width
            hit = w.ray(cam.position, ahead + right * (k * across) + up * (k * high), 60)
            if 5.9 < hit.at.z < 6.5:                                          # that wall, all of it
                assert 1 / r.depth[i] < (hit.at - cam.position).dot(ahead) + 0.03, (yaw, px, py, hit.at)


def test_aiming_with_the_mouse():
    sc = Shooter3D(cellar(), mode="quadrant", weapons=("sword", "crossbow"), help="off")
    app = App(sc, headless=(80, 24))
    app.step(dt=0.01)
    b = sc.battle

    def move(x, y, action="move", button="none"):
        app.feed(Mouse(x, y, button, action))
        app.step(dt=0.01)
    move(40, 11)
    assert sc.pointer is None                                              # it has to move to take over
    move(44, 11)
    assert sc.pointer == (44, 11)
    yaw = sc.you.yaw
    for _ in range(5):
        app.step(dt=0.05)
    assert sc.you.yaw == yaw                                               # near the middle only the aim moves
    move(78, 11)
    for _ in range(10):
        app.step(dt=0.05)
    assert 40 < sc.you.yaw < 170
    for _ in range(80):
        app.step(dt=0.1)
    yaw = sc.you.yaw
    app.step(dt=0.1)
    assert sc.you.yaw == yaw                                               # left at the edge: it doesn't spin for ever
    app.feed(Key("left"))
    app.step(dt=0.05)
    assert sc.pointer is None                                              # the keys take over
    move(10, 11, "scroll_down")
    assert b.weapon.name == "crossbow"
    for _ in range(4):
        app.step(dt=0.1)
    was = b.loaded["crossbow"]
    move(44, 9, "press", "left")
    for _ in range(8):
        app.step(dt=0.1)
    assert b.loaded["crossbow"] <= was - 2                                 # for as long as it's down
    move(44, 9, "release", "left")
    was = b.loaded["crossbow"]
    for _ in range(12):
        app.step(dt=0.1)
    assert b.loaded["crossbow"] == was
    sc.options.set("mouse", "off")
    sc.pointer = None
    move(60, 9, "press", "left")
    assert sc.pointer is None and b.loaded["crossbow"] == was


def test_changing_the_controls():
    sc = Shooter3D(cellar(), mode="quadrant")
    app = App(sc, headless=(100, 40))

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
            app.step(dt=0.05)
    app.step(dt=0.01)
    press("o")
    menu = app.scene
    assert isinstance(menu, SettingsScene) and "Aim help" in app.screen.front.text() and "arrows" in app.screen.front.text()
    menu.menu.index = next(i for i, it in enumerate(menu.menu.items) if it.value[0] == "layout")
    press("right")
    assert sc.controls.layout == "wasd"
    menu.menu.index = next(i for i, it in enumerate(menu.menu.items) if it.value == ("action", "jump"))
    press("enter", "o")
    assert "kept for the game" in menu.message                              # or there'd be no way back here
    press("enter", "backspace", "o")
    assert "o" not in sc.controls.keys("jump")
    press("enter", "x", "escape")
    assert app.scene is sc and sc.controls.keys("jump") == ("x",) and sc.controls.layout == "my own"
    z = sc.you.at.z
    press("w", "w", "w")
    assert sc.you.at.z < z                                                 # forward, now
    press("x")
    assert not sc.you.on_ground
    again = Shooter3D(cellar(), mode="quadrant")
    assert again.controls.keys("forward") == ("w",) and again.controls.keys("jump") == ("x",)      # kept
    walk = LevelWalk3D(cellar(), mode="quadrant")
    assert walk.controls.layout == "arrows"                                # each has its own
    press("h")
    assert sc.battle.help == sc.options["aim_help"] == "strong"
    sc.options.set("aim_help", "off")
    app.step(dt=0.05)
    assert sc.battle.help == "off"


def test_enemies_that_summon_and_carry_keys():
    lv = Level3D("Hall", sky="none", start=(0, 0.4, 5, 0))
    lv.add("room", low=[-6, 0, -9], high=[6, 4, 7])
    lv.add("door", low=[-1, 0.4, -9.2], high=[1, 3, -8.6], key="brass")
    lv.armoury = Armoury3D(foes=[replace(FOES["golem"], name="caller", hp=100, summons="skeleton", summon_at=(0.75, 0.25), sight=0.1)])
    lv.add("foe", at=[0, 0.4, -4], foe="caller", carries="brass")
    sc = Shooter3D(lv, mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0.01)
    b = sc.battle
    caller = b.foes[0]
    b.harm(caller, 10)
    assert len(b.foes) == 1
    b.harm(caller, 70)                                                       # past both marks at once
    app.step(dt=0.01)
    assert [f.kind.name for f in b.foes] == ["caller", "skeleton", "skeleton"] and sc.foes == 3 and all(f.state == "hunt" for f in b.foes[1:])
    assert all(f.body.at.distance(caller.body.at) < 2.5 for f in b.foes[1:])
    b.harm(caller, 50)
    app.step(dt=0.01)
    assert "brass" in sc.keys and "drops the brass key" in sc.message
    with pytest.raises(HearthValueError):
        replace(FOES["golem"], summon_at=(0.5,))                              # summons nothing
    with pytest.raises(HearthValueError):
        replace(FOES["golem"], summons="skeleton", summon_at=(1.5,))
    with pytest.raises(HearthValueError):
        Armoury3D(foes=[replace(FOES["golem"], name="x", summons="dragon", summon_at=(0.5,))])


def test_level_after_level():
    def hall(name):
        lv = Level3D(name, sky="none", start=(0, 0.4, 5, 0))
        lv.add("room", low=[-5, 0, -9], high=[5, 4, 7])
        lv.add("exit", low=[-1, 0.4, -8], high=[1, 3, -6])
        return lv
    left, done = [], []
    sc = Campaign3D([hall("one"), hall("two")], on_level=lambda *a: left.append(a[:2]), on_finish=lambda s, t: done.append((s, t.levels)), mode="quadrant",
                    help="off", weapons=("sword", "crossbow"))
    app = App(sc, headless=(100, 24))
    app.step(dt=0.5)
    b = sc.battle
    b.give("staff", 3)
    b.choose(1)
    b.fire()
    b.hurt(40)
    have = b.ammo["bolts"] + b.loaded["crossbow"]
    app.feed(Key("enter"))
    app.step(dt=0)
    assert sc.index == 0                                                       # not until you're out
    sc.you.at = Vec3(0, 0.4, -7)
    app.step(dt=0.01)
    assert sc.finished and left[0][0] == 0 and not done and "the next level" in app.screen.front.text()
    app.feed(Key("enter"))
    app.step(dt=0)
    b = sc.battle
    assert sc.index == 1 and sc.last and sc.level.name == "two" and b.weapons == ["sword", "crossbow", "staff"] and b.weapon.name == "crossbow"
    assert b.health == 85 and b.ammo == {"bolts": have - 6, "embers": 3} and b.loaded == {"crossbow": 6}
    b.give("bolts", 50)
    b.hurt(500)
    app.feed(Key("enter"))
    app.step(dt=0)
    assert sc.index == 1 and sc.battle.health == 85 and sc.battle.ammo["bolts"] == have - 6     # as you came
    assert sc.tally.falls == 1 and sc.tally.hurt == 540
    sc.you.at = Vec3(0, 0.4, -7)
    app.step(dt=0.01)
    assert done[0][1] == 2 and done[0][0] >= sum(s for _, s in left)
    app.feed(Key("enter"))
    app.step(dt=0)
    assert sc.index == 0 and sc.battle.weapons == ["sword", "crossbow"] and sc.tally.levels == 0   # all over again
    for wrong in (dict(levels=[]), dict(levels=[hall("one")], first=1)):
        with pytest.raises(HearthValueError):
            Campaign3D(**wrong)


def test_which_scene_a_level_gets_the_command_and_the_editor():
    assert isinstance(play_level(load_level3d("bone-cellar")), Shooter3D)
    assert type(play_level(load_level3d("lantern-keep"))) is LevelWalk3D
    scene, _ = _scene("shoot", build_parser().parse_args(["shoot"]))
    assert isinstance(scene, Shooter3D) and scene.foes == 11
    ed = WorldEditor(mode="quadrant")
    app = App(ed, headless=(120, 36))
    app.step(dt=0.01)
    ed.choose("foe", foe="golem")
    ed.put()
    ed.choose("supply", supply="embers")
    ed.put()
    app.step(dt=0.01)
    assert ed.item["supply"] == "embers" and ed.level.items[1]["foe"] == "golem" and len(ed.world.actors) == 2 and not ed.trouble
    app.feed(Key("p"))
    app.step(dt=0.01)
    assert isinstance(app.scene, Shooter3D) and app.scene.foes == 1
    app.feed(Key("escape"))
    app.step(dt=0.01)
    assert app.scene is ed
    with pytest.raises(HearthglyphException):
        ed.level.add("foe", at=[0, 0, 0], foe="dragon")


def test_the_same_seed_and_moves_make_the_same_fight():
    def play():
        b, _ = fight((FOES["skeleton"], (3, 0, -6)), (FOES["wisp"], (-4, 0, -6)), weapons=("crossbow",))
        for f in b.foes:
            f.wake(b)
        for _ in range(20):
            b.fire()
            run(b, 0.25)
        return b.health, [(f.hp, f.body.at) for f in b.foes], b.beaten
    assert play() == play()
