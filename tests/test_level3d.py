"""Doors and lifts in 3D worlds, levels as files, playing them, and the level editor."""
import json
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.worldedit import TOOLS, WorldEditor
from hearthglyph.engine.dungeon import EMBER_CELLAR, build_dungeon
from hearthglyph.engine.level3d import BOXES, KINDS, LEVELS, SURFACES, Level3D, LevelWalk3D, carve, load_level3d, skin, value
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.props3d import key
from hearthglyph.engine.world3d import Mover3D, World3D, block, door3d, lift3d
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Mouse

GROUND = block((-20, -1, -20), (20, 0, 20), name="ground")


def run(world, you, seconds, forward=0.0):
    for _ in range(round(seconds * 60)):
        if forward:
            you.walk(forward / 60)
        world.update(1 / 60, [you])
        you.update(1 / 60)


# ------------------------------------------------------------------------------- doors and lifts
def hall(**door):
    w = World3D([GROUND, block((-9, 0, -3), (-1, 3, -2)), block((1, 0, -3), (9, 3, -2))])
    w.add(door3d((-1, 0, -3), (1, 3, -2), "up", name="gate", **door))
    return w, Mover3D(w, (0, 0, 0))


def test_a_door_opens_with_its_key_and_closes_again():
    w, you = hall(key="gold", wait=2)
    heard = []
    w.on_change = lambda event, machine: heard.append(event)
    run(w, you, 1, forward=5)
    assert you.at.z > -2 and w.use(you).startswith("locked") and w.machines[0].state == "closed"
    w.drop("key", key("#ffc030"), you.at, key="gold")
    keys = {p.data["key"] for p in w.take(you)}
    assert keys == {"gold"} and not w.take(you)                       # once only
    assert w.use(you, keys) == "opening"
    w.update(0, [you])                                             # no time at all changes nothing
    assert w.machines[0].state == "opening"
    run(w, you, 1.5)
    assert w.machines[0].state == "open"
    run(w, you, 1, forward=5)
    assert you.at.z < -3.2
    run(w, you, 4)
    assert w.machines[0].state == "closed" and heard[0] == "locked" and heard[-1] == "closed"


def test_a_door_never_shuts_on_anyone():
    w, you = hall(wait=0.5)
    w.start("gate")
    run(w, you, 1.4)
    you.at = Vec3(0, 0, -2.5)
    for _ in range(300):
        w.update(1 / 60, [you])
        you.update(1 / 60)
        assert w.trace(you.middle, you.middle, you.half).block is None
    you.at = Vec3(0, 0, 3)
    run(w, you, 4)
    assert w.machines[0].state == "closed"


def test_an_automatic_door_opens_for_whoever_comes():
    w, you = hall(auto=True)
    you.at = Vec3(0, 0, 12)
    run(w, you, 0.5)
    assert w.machines[0].state == "closed"
    run(w, you, 5, forward=4)
    assert you.at.z < -3


def test_a_lift_carries_you_up_and_goes_back():
    w = World3D([GROUND])
    w.add(lift3d((-1, 0, -1), (1, 0.2, 1), rise=3, wait=1))
    you = Mover3D(w, (0, 0.3, 0))
    top = 0.0
    for _ in range(600):
        w.update(1 / 60, [you])
        you.update(1 / 60)
        top = max(top, you.at.y)
        if you.at.y > 3.1:
            break
    assert top > 3.1
    you.at = Vec3(8, 0, 8)
    run(w, you, 6)
    assert w.machines[0].state == "closed" and w.machines[0].block.offset.y == pytest.approx(0)


def test_dungeons_have_working_doors_and_keys():
    w = World3D.from_dungeon(build_dungeon(EMBER_CELLAR))
    assert w.machines and any(z.name == "exit" for z in w.zones)
    scene = LevelWalk3D(build_dungeon(EMBER_CELLAR), mode="quadrant")
    app = App(scene, headless=(60, 20))
    app.step(dt=0.05)
    assert scene.renderer.drawn > 20


# ------------------------------------------------------------------------------- the file
def test_carving_a_hole_leaves_the_rest():
    def size(boxes):
        return sum((h - lo).x * (h - lo).y * (h - lo).z for lo, h in boxes)
    parts = carve(Vec3(0, 0, 0), Vec3(4, 4, 1), [(Vec3(1, 1, -1), Vec3(2, 3, 2)), (Vec3(9, 9, 9), Vec3(10, 10, 10))])
    assert size(parts) == pytest.approx(16 - 2)
    assert carve(Vec3(0, 0, 0), Vec3(1, 1, 1), [(Vec3(-1, -1, -1), Vec3(2, 2, 2))]) == []


def test_levels_save_load_and_say_what_is_wrong(tmp_path):
    lv = Level3D("Mine", sky="night", start=(1, 0, 2, 90), intro="Hello", light=0.3)
    for kind in KINDS:
        lv.add(kind, **({"low": [0, 0, 0], "high": [2, 2, 2]} if kind in BOXES else {"at": [1, 1, 1]}))
    path = lv.save(tmp_path / "mine.json")
    again = Level3D.load(path)
    assert again.to_data() == lv.to_data() and again.copy().to_data() == lv.to_data()
    assert len(path.read_text(encoding="utf-8").splitlines()) >= len(KINDS)
    w = again.build()
    assert len(w.machines) == 2 and len(w.zones) == 2 and len(w.pickups) == 3 and len(w.marks) == 1
    for kind, says in (("sofa", {}), ("block", {"low": [0, 0, 0]}), ("block", {"low": [0, 0, 0], "high": [1, 1, 1], "surface": "jam"}),
                       ("prop", {"at": [0, 0, 0], "prop": "whale"}), ("door", {"low": [0, 0, 0], "high": [1, 1, 1], "opens": "sesame"}),
                       ("lamp", {"at": [0, 0]}), ("block", {"low": [0, 0, 0], "high": [1, 1, 1], "wobble": 1})):
        with pytest.raises(HearthglyphException):
            lv.copy().add(kind, **says)
    for text in ("[]", "{", json.dumps({"format": 1, "items": [3]}), json.dumps({"format": 9, "items": []})):
        (tmp_path / "bad.json").write_text(text, encoding="utf-8")
        with pytest.raises(HearthglyphException):
            load_level3d(tmp_path / "bad.json")
    with pytest.raises(HearthglyphException):
        load_level3d(tmp_path / "nowhere.json")


def test_surfaces_can_be_tinted():
    for name in SURFACES:
        assert skin(name).width > 1
    assert skin("plaster", "#c03a2a").grid != skin("plaster").grid


def test_rooms_have_walls_and_doorways():
    lv = Level3D()
    lv.add("room", low=[-4, 0, -4], high=[4, 4, 4])
    shut = lv.build()
    assert shut.ray((0, 2, 0), (0, 0, -1)).block and shut.ray((0, 2, 0), (0, 1, 0)).block
    lv.add("hole", low=[-1, 0.4, -5], high=[1, 3, -3])
    lv.items[0]["ceiling"] = "none"
    w = lv.build()
    assert w.ray((0, 2, 0), (0, 0, -1)).block is None and w.ray((0, 2, 0), (0, 1, 0)).block is None
    assert w.ray((2, 2, 0), (0, 0, -1)).block.data["item"] == 0


def test_the_sample_can_be_built_and_has_all_it_needs():
    for name in LEVELS:
        lv = load_level3d(name)
        kinds = [i["kind"] for i in lv.items]
        assert "exit" in kinds
        assert {i["key"] for i in lv.items if i.get("key")} <= {value(i, "name") for i in lv.items if i["kind"] == "key"}
        w = lv.build()
        you = Mover3D(w, lv.start[:3], lv.start[3])
        run(w, you, 1)
        assert you.ground is not None


def test_playing_a_level_from_start_to_finish():
    lv = Level3D("Short", start=(0, 0, 4, 0), items=[])
    lv.add("block", low=[-9, -1, -9], high=[9, 0, 9])
    lv.add("note", low=[-9, 0, 1], high=[9, 3, 3], text="Mind the step")
    lv.add("key", at=[0, 0, 0], name="red")
    lv.add("exit", low=[-9, 0, -8], high=[9, 3, -5])
    done = []
    scene = LevelWalk3D(lv, on_finish=done.append, mode="quadrant")
    app = App(scene, headless=(60, 20))
    app.step(dt=0)
    said = []
    for _ in range(200):
        app.feed(Key("up"))
        app.step(dt=0.05)
        said.append(scene.message)
    assert done and scene.finished and scene.keys == {"red"} and "Mind the step" in said
    app.feed(Key("enter"))
    app.step(dt=0)
    assert not scene.finished and not scene.keys


# ------------------------------------------------------------------------------- the editor
def editor(level=None, size=(120, 36)):
    ed = WorldEditor(level, mode="quadrant")
    app = App(ed, headless=size)
    app.step(dt=0.01)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
            app.step(dt=0.01)
    return ed, app, press


def test_drawing_a_room_with_keys_and_undoing_it():
    ed, app, press = editor()
    assert not ed.dirty and ed.view == "top"
    press("2", "space", *["right"] * 8, *["up"] * 8)
    assert ed.corner is not None
    press("space")
    room = ed.item
    assert room["kind"] == "room" and room["high"][0] - room["low"][0] == 4 and room["high"][1] - room["low"][1] == 4
    assert ed.dirty
    press("g", "right", "space")
    assert ed.item["low"][0] == room["low"][0] + 0.5
    press("z", "right", "escape")
    assert ed.item["high"][0] == room["high"][0] + 1 and ed.item["low"][0] == room["low"][0] + 0.5
    press("d", "space")
    assert len(ed.level.items) == 3
    press("x")
    assert len(ed.level.items) == 2 and ed.chosen is None
    press(*["ctrl+z"] * 5)
    assert not ed.dirty and len(ed.level.items) == 1
    press("ctrl+z")


def test_the_views_move_the_cross_their_own_way():
    ed, app, press = editor()
    ed.at = Vec3(0, 0, 0)
    press("right", "up")
    assert ed.at == Vec3(0.5, 0, -0.5)                               # north is up from above
    press("tab", "up")
    assert ed.view == "front" and ed.at == Vec3(0.5, 0.5, -0.5)
    press(",", ".", ".", ",")
    assert ed.at == Vec3(0.5, 0.5, -0.5)
    press(",")
    assert ed.at.z == -1                                             # , goes away from you: north, here
    press(".")
    press("tab", "right")
    assert ed.view == "side" and ed.at == Vec3(0.5, 0.5, 0)
    press("tab")
    yaw, at = ed.yaw, ed.at
    press("left")
    assert ed.view == "3d" and ed.yaw != yaw and ed.at == at
    press("]", "tab", ".")
    assert ed.step == 1 and ed.at.y == 1.5


def test_the_mouse_draws_chooses_and_turns():
    ed, app, press = editor()
    ed.choose("block", surface="rock")
    r = ed.rects["top"]
    x, y = r.x + 10, r.y + 4
    for action, dx, dy in (("press", 0, 0), ("drag", 4, 2), ("drag", 8, 4), ("release", 8, 4)):
        app.feed(Mouse(x + dx, y + dy, "left", action))
        app.step(dt=0.01)
    made = ed.item
    assert made["kind"] == "block" and made["surface"] == "rock" and made["high"][0] > made["low"][0]
    ed.pick(None)
    app.step(dt=0.01)
    cx, cy = ((made["low"][k] + made["high"][k]) / 2 for k in (0, 2))
    x = round(r.x + r.w / 2 + (cx - ed.middle.x) / ed.close - 0.5)
    y = round(r.y + r.h / 2 + (cy - ed.middle.z) / ed.close / 2 - 0.5)
    for action in ("press", "release"):
        app.feed(Mouse(x, y, "left", action))
    app.step(dt=0.01)
    assert ed.item == made
    r, yaw = ed.rects["3d"], ed.yaw
    for action, dx in (("press", 0), ("drag", 5), ("release", 5)):
        app.feed(Mouse(r.x + 5 + dx, r.y + 5, "left", action))
    app.step(dt=0.01)
    assert ed.yaw != yaw and len(ed.level.items) == 2
    ed.pick(None)
    x, y = r.x + r.w // 2, r.y + r.h // 2
    for action in ("press", "release"):
        app.feed(Mouse(x, y, "left", action))
    app.step(dt=0.01)
    assert ed.chosen is not None                                       # the middle of the 3D view is something
    far = ed.far
    app.feed(Mouse(x, y, "none", "scroll_up"))
    app.step(dt=0.01)
    assert ed.far < far


def drag(app, path, button="left"):
    (x, y), *more = path
    app.feed(Mouse(x, y, button, "press"))
    for x, y in more:
        app.feed(Mouse(x, y, button, "drag"))
        app.step(dt=0.01)
    app.feed(Mouse(x, y, button, "release"))
    app.step(dt=0.01)


def test_dragging_moves_and_stretches_what_is_there():
    ed, app, press = editor()
    ed.edit(lambda lv: (lv.add("block", low=[-4, 0, -4], high=[2, 2, 2]), lv.add("prop", at=[6, 0, -3], prop="statue")))
    app.step(dt=0.01)

    def cell(view, *p):
        left, top, _, _ = ed.cells(view, {"at": p})
        return round(left), round(top)
    x, y = cell("top", 6, 0, -3)
    undos = len(ed.undo_stack)
    drag(app, [(x, y), (x - 2, y), (x - 6, y + 1)])                      # a thing comes along at once
    x0, _, z0 = ed.level.items[2]["at"]
    assert x0 < 5 and z0 > -3 and ed.chosen == 2 and len(ed.undo_stack) == undos + 1
    press("ctrl+z")
    assert ed.level.items[2]["at"] == [6, 0, -3]
    ed.pick(1)
    app.step(dt=0.01)
    x, y = cell("top", -1, 0, -1)
    drag(app, [(x, y), (x + 3, y)])                                      # a box, once it's chosen
    low, high = ed.level.items[1]["low"], ed.level.items[1]["high"]
    assert low[0] > -4 and high[0] - low[0] == 6 and low[2] == -4 and len(ed.level.items) == 3
    left, top, right, bottom = ed.cells("top", ed.item)
    drag(app, [(round(right), round(bottom)), (round(right) + 4, round(bottom))])
    assert ed.item["high"][0] > high[0] and ed.item["low"] == low        # its corner
    drag(app, [(round(right), round(bottom)), (round(right) + 1, round(bottom)), (round(right), round(bottom))])
    assert ed.item["low"] == low
    ed.pick(0)                                                           # the ground: drawing on it doesn't move it
    app.step(dt=0.01)
    ground = dict(ed.item)
    x, y = cell("top", 7, 0, 5)
    drag(app, [(x, y), (x + 4, y + 1)])
    assert ed.level.items[0] == ground and len(ed.level.items) == 4
    middle = ed.middle
    drag(app, [(x, y), (x + 4, y + 1)], "right")
    assert ed.middle.x < middle.x and len(ed.level.items) == 4


def test_dragging_in_3d_keeps_to_the_floor():
    ed, app, press = editor()
    ed.edit(lambda lv: lv.add("prop", at=[0, 0, 0], prop="statue", scale=2))
    app.step(dt=0.01)
    r = ed.rects["3d"]
    x, y = next((x, y) for y in range(r.y, r.y + r.h) for x in range(r.x, r.x + r.w) if ed.under("3d", x, y) == 1)
    yaw = ed.yaw
    drag(app, [(x, y), (x + 2, y), (x + 5, y)])
    assert ed.yaw == yaw and ed.level.items[1]["at"][1] == 0 and ed.level.items[1]["at"] != [0, 0, 0]
    press("?")
    assert app.scene is not ed
    press("escape")
    assert app.scene is ed


def test_settings_change_and_bad_ones_are_refused():
    ed, app, press = editor()
    press("4", "space", "right", "right", "space", "enter")
    assert ed.item["kind"] == "door" and ed.settings
    press("down", "right")
    assert value(ed.item, "opens") != "up"
    assert ed.set("key", "gold") and ed.item["key"] == "gold"
    assert not ed.set("wide", -1) and not ed.set("surface", "jam")
    assert ed.set("wide", 3) and ed.get("wide") == 3
    assert ed.set("x", 5) and ed.item["low"][0] == 5 and ed.item["high"][0] == 8
    app.step(dt=0.01)
    ed.pick(None)
    assert ed.set("sky", "night") and ed.set("facing", 450) and ed.level.start[3] == 90
    for name in ed.fields():
        ed.get(name)
    for kind in TOOLS:
        ed.choose(kind)
        ed.put()
        ed.at = ed.at + (1, 1, 1)
        if kind in BOXES:
            ed.put()
        assert ed.item["kind"] == kind
        for row in range(len(ed.fields())):
            ed.row = row
            if not isinstance(ed.get(ed.fields()[row]), str) or ed.options(ed.fields()[row]):
                ed.nudge(1)
        app.step(dt=0.01)
    assert not ed.trouble


def test_roofs_come_off_in_3d_only():
    ed, app, press = editor("lantern-keep")
    before, n = ed.level.to_data(), len(ed.world.blocks)
    press("h")
    assert ed.cut and len(ed.world.blocks) < n and ed.level.to_data() == before
    assert all(b.data.get("item", 0) < len(ed.numbers) for b in ed.world.blocks)
    press("h")
    assert len(ed.world.blocks) == n


def test_saving_playing_and_the_commands(tmp_path):
    path = tmp_path / "den.json"
    ed, app, press = editor(path)
    assert ed.level.name == "den" and not path.exists()
    press("8", "space", "ctrl+s")
    assert not ed.dirty and load_level3d(path).items[-1]["kind"] == "prop"
    press("f5")
    assert isinstance(app.scene, LevelWalk3D)
    press("escape")
    assert app.scene is ed
    ed.at = Vec3(3, 0, 3)
    press("f6")
    assert app.scene.you.at.x == pytest.approx(3)
    press("escape", "x", "q")
    assert app.scene is not ed                                         # it asks first
    scene, _ = _scene("worldedit", build_parser().parse_args(["worldedit", str(path)]))
    assert isinstance(scene, WorldEditor) and scene.path == path
    for what in (str(path), "lantern-keep"):
        scene, _ = _scene("world", build_parser().parse_args(["world", what]))
        assert isinstance(scene, LevelWalk3D)


def test_any_keys_at_all():
    rng = random.Random(4)
    ed, app, press = editor(size=(90, 26))
    keys = ["left", "right", "up", "down", ",", ".", "space", "tab", "1", "2", "3", "4", "6", "8", "0", "g", "z", "d", "x", "j", "k",
            "enter", "[", "]", "+", "-", "v", "h", "ctrl+z"]
    for _ in range(400):
        press(rng.choice(keys))
        if app.scene is not ed:
            press("escape")
        ed.level.check()
    assert not ed.trouble
    for size in ((40, 12), (20, 5), (200, 60)):
        WorldEditor("lantern-keep", mode="half")
        App(ed, headless=size).step(dt=0.01)


def test_a_tap_turns_a_little_without_key_releases():
    sc = LevelWalk3D(load_level3d("bone-cellar"), mode="quadrant")
    app = App(sc, headless=(60, 18))
    app.step(dt=0)
    was = sc.you.yaw
    app.feed(Key("right"))
    for _ in range(30):
        app.step(dt=1 / 30)
    tapped = sc.you.yaw - was
    was = sc.you.yaw
    app.feed(Key("right"))
    for i in range(60):
        if 12 <= i < 45:
            app.feed(Key("right", repeat=True))
        app.step(dt=1 / 30)
    assert 5 < tapped < 25 and sc.you.yaw - was > 120                    # a tap, then held for a second and a half
    app.feed(Key("up"))
    for i in range(90):
        if 12 <= i < 30:
            app.feed(Key("up", repeat=True))
        if i == 30:
            app.feed(Key("right"))
        if 42 <= i < 55:
            app.feed(Key("right", repeat=True))
        app.step(dt=1 / 30)
        if i == 50:
            assert app.held.is_held("up")                                   # walking goes on while you turn
    assert not app.held.is_held("up")                                       # and stops soon after
