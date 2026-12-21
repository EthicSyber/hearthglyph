"""Models built from pieces, using them in levels, and the model editor."""
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.modeledit import TINTS, TOOLS, ModelEditor
from hearthglyph.bench.worldedit import WorldEditor
from hearthglyph.engine.kit3d import KITS, MOVEMENTS, PIECES, SHAPES, Kit3D, load_kit, load_prop, piece_mesh, value
from hearthglyph.engine.level3d import SURFACES, Level3D, LevelWalk3D
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.model3d import Model3D, load_model
from hearthglyph.engine.world3d import Block, Mover3D, World3D, block
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Mouse


def near(a, b, off=1e-6):
    return all(abs(p - q) <= off for p, q in zip(a, b))


@pytest.mark.parametrize("kind", SHAPES)
def test_every_shape_fills_its_box_and_is_closed(kind):
    low, high = (1, 2, 3), (3, 3, 4.5)
    kit = Kit3D("one")
    kit.add(kind, low=low, high=high)
    m = piece_mesh(kit.items[0])
    slack = 0.13 if kind in ("cylinder", "cone", "ball", "ring", "rock") else 0.02
    assert near(m.bounds[0], low, slack) and near(m.bounds[1], high, slack)
    edges: dict = {}
    for f in m.faces:
        for p, q in zip(f, f[1:] + f[:1]):
            a, b = (tuple(round(v, 6) for v in m.vertices[i]) for i in (p, q))
            edges[a, b] = edges.get((a, b), 0) + 1
    if kind != "arch":                                                 # its top is in strips
        assert all(edges.get((b, a)) == n for (a, b), n in edges.items())
    volume = sum(m.vertices[f[0]].dot(m.vertices[f[i]].cross(m.vertices[f[i + 1]])) for f in m.faces for i in range(1, len(f) - 1)) / 6
    assert 0.2 < volume <= 3.0001                                      # the right way out
    for n, s in kit.solids():
        assert n == 0 and Block(s).planes
    kit.items[0].update(turn=30.0, lean=20.0, surface="stonework")
    assert kit.model().triangles == Kit3D("one", items=kit.items).model().triangles


def test_an_arch_can_be_walked_through_and_a_wall_cannot():
    kit = Kit3D("gate")
    kit.add("arch", low=(-1.5, 0, -0.3), high=(1.5, 3, 0.3), thick=0.5)
    w = World3D([block((-9, -1, -9), (9, 0, 9))])
    w.place(kit.prop())
    for x, through in ((0, True), (1.3, False)):
        you = Mover3D(w, (x, 0, 3))
        for _ in range(120):
            you.walk(5 / 60)
            you.update(1 / 60)
        assert (you.at.z < -1) == through
    kit.solid = False
    assert kit.prop().solid == ()


def test_kits_save_and_load_as_models(tmp_path):
    kit = Kit3D("Garden cart")
    for i, kind in enumerate(SHAPES):
        kit.add(kind, low=(i, 0, 0), high=(i + 1, 1, 1), part="wheel" if kind == "ring" else "body", glow=kind == "ball",
                surface=list(SURFACES)[i], grain=0.5)
    kit.add("light", at=(0, 1, 0), reach=4)
    path = kit.save(tmp_path / "cart.obj")
    again = Kit3D.load(path)
    assert again.to_data() == kit.to_data()
    m = Model3D.load(path)
    assert set(m.parts) == {"body", "body.glow", "wheel"} and m.triangles == kit.model().triangles and m.parts["body.glow"].glow
    p = load_prop(path)
    assert len(p.lamps) == 1 and len(p.solid) >= len(SHAPES)
    w = World3D()
    w.place(p, (5, 0, 0), turn=90, scale=2)
    assert near(w.lamps[0].at, (5, 2, 0)) and w.lamps[0].reach == 8
    load_model("chest").save(tmp_path / "chest.obj")                   # any other model: solid all round
    assert len(load_prop(tmp_path / "chest.obj").solid) == 1
    with pytest.raises(HearthglyphException, match="wasn't built from pieces"):
        Kit3D.load(tmp_path / "chest.obj")
    with pytest.raises(HearthglyphException):
        Kit3D.load(tmp_path / "nowhere.obj")
    with pytest.raises(HearthglyphException):
        Kit3D("empty").to_text()


def test_pieces_are_checked():
    kit = Kit3D()
    ok = {"low": (0, 0, 0), "high": (1, 1, 1)}
    for kind, says in (("blob", ok), ("box", {}), ("box", {"low": (0, 0, 0), "high": (0, 1, 1)}), ("box", {**ok, "surface": "jam"}),
                       ("box", {**ok, "color": "nope"}), ("cylinder", {**ok, "sides": 2}), ("box", {**ok, "sides": 5}),
                       ("box", {**ok, "glow": 1}), ("box", {**ok, "turn": "left"}), ("light", {"at": (0, 0)})):
        with pytest.raises(HearthglyphException):
            kit.add(kind, **says)
    for data in ({}, {"items": [3]}, {"items": [{"kind": "blob"}]}):
        with pytest.raises(HearthglyphException):
            Kit3D.from_data(data)


def test_the_samples():
    for name in KITS:
        kit = load_kit(name)
        assert kit.name == name and (abs(kit.bounds[0].y) < 0.01 or name in ("wisp", "crossbow", "staff", "sword")) and kit.model().triangles < 800
    w = World3D([block((-20, -1, -20), (20, 0, 20))])
    w.place(load_kit("cottage").prop())
    you = Mover3D(w, (-0.95, 0, 5))

    def walk(n):
        for _ in range(n):
            you.walk(3 / 60)
            w.update(1 / 60, [you])
            you.update(1 / 60)
    walk(90)
    assert 1.6 < you.at.z < 2.6                                          # the door's shut
    assert w.use(you) == "opening"
    walk(150)
    assert you.at.z < 1 and you.at.y == pytest.approx(0.34, abs=0.02)   # up the step and in at the door


def test_levels_use_models_from_their_own_folder(tmp_path):
    load_kit("table").save(tmp_path / "table.obj")
    lv = Level3D("Room")
    lv.add("prop", at=[0, 0, 0], prop="table.obj")
    with pytest.raises(HearthglyphException, match="table.obj"):
        lv.build()                                                       # not in this folder
    lv.save(tmp_path / "room.json")
    lv = Level3D.load(tmp_path / "room.json")
    w = lv.copy().build()
    assert w.ray((0, 3, 0), (0, -1, 0)).at.y == pytest.approx(0.8, abs=0.01)
    for bad in ("../table.obj", "/table.obj", "C:\\table.obj", "spoon"):
        with pytest.raises(HearthglyphException):
            lv.add("prop", at=[0, 0, 0], prop=bad)
    ed = WorldEditor(tmp_path / "room.json", mode="quadrant")
    app = App(ed, headless=(120, 36))
    app.step(dt=0.01)
    assert "table.obj" in ed.props()
    ed.pick(0)
    ed.edit_model()
    app.step(dt=0.01)
    inner = app.scene
    assert isinstance(inner, ModelEditor) and inner.path == tmp_path / "table.obj"
    inner.pick(0)
    inner.set("high", 0.5)
    inner.save()
    app.feed(Key("q"))
    app.step(dt=0.01)
    assert app.scene is ed and ed.world.ray((0, 3, 0), (0, -1, 0)).at.y == pytest.approx(1.22, abs=0.01)


# ------------------------------------------------------------------------------- moving
def chest():
    kit = Kit3D("chest")
    kit.add("box", low=(-0.5, 0, -0.3), high=(0.5, 0.4, 0.3))
    kit.add("box", low=(-0.5, 0.4, -0.3), high=(0.5, 0.5, 0.3), part="lid")
    kit.add("box", low=(-0.05, 0.38, 0.3), high=(0.05, 0.46, 0.34), part="lock", solid=False)
    kit.joint("lock", parent="lid")
    kit.animate("lid", "lift the lid")
    return kit


def test_movements_keys_and_joints(tmp_path):
    kit = chest()
    assert kit.clips[0]["name"] == "open" and kit.pivot("lid") == Vec3(0, 0.4, -0.3) and kit.carried(["lid"]) == {"lid", "lock"}
    m = Model3D.load(kit.save(tmp_path / "chest.obj"))
    assert Kit3D.load(tmp_path / "chest.obj").to_data() == kit.to_data()
    clip = m.clip("open")
    places = m.placements(clip.pose(clip.length))
    lock = places["lock"].point((0, 0.42, 0.32))
    assert lock.y > 0.9 and lock.z < 0                                   # carried up with the lid
    kit.key("open", "lid", 0.35, turn=(-20, 0, 0))
    assert kit.pose("open", 0.35)["lid"][0].x == -20 and len(kit.clip("open")["keys"]) == 3
    kit.key("open", "body", 0.7, move=(0, 1, 0))
    assert kit.pose("open", 0)["body"][1] == Vec3() and kit.pose("open", 0.7)["body"][1].y == 1
    for name in MOVEMENTS:
        k = chest()
        k.clips.clear()
        made = k.animate("lid", name)
        assert k.model().clips[made].tracks["lid"] and k.animate("lid", name) != made
        k.prop()
    for wrong in (lambda k: k.animate("lid", "explode"), lambda k: k.animate("hat", "spin round"), lambda k: k.joint("lid", parent="lock"),
                  lambda k: k.key("open", "lid", 99), lambda k: k.key("shut", "lid", 0), lambda k: k.clips.append({"name": "open"}) or k.check(),
                  lambda k: k.clips.append({"name": "b", "when": "never"}) or k.check(), lambda k: k.clips.append({"name": "b", "length": 0}) or k.check()):
        with pytest.raises(HearthglyphException):
            wrong(chest())
    kit.items = [i for i in kit.items if i.get("part") != "lid"]          # its pieces gone: no harm done
    assert set(kit.model().parts) == {"body", "lock"}


def test_using_a_chest_and_never_shutting_on_anyone():
    w = World3D([block((-9, -1, -9), (9, 0, 9))])
    kit = Kit3D("gate")
    kit.add("box", low=(-0.6, 0, -0.05), high=(0.6, 2.2, 0.05), part="door")
    kit.animate("door", "swing open")
    w.place(kit.prop(), name="gate")
    g = w.gadgets[0]
    heard = []
    w.on_change = lambda event, what: heard.append((event, what.kind))
    you = Mover3D(w, (0, 0, 1.5))

    def run(n, forward=0.0):
        for _ in range(n):
            if forward:
                you.walk(forward / 60)
            w.update(1 / 60, [you])
            you.update(1 / 60)
    run(60, 4)
    assert you.at.z > 0.2 and w.use(you) == "opening"
    run(20)
    assert g.state == "opening" and w.use(you) == "closing" and w.use(you) == "opening"
    run(60)
    assert g.state == "open"
    run(30, 1)
    you.at = Vec3(0, 0, 0)                                                # standing in the doorway
    w.start("gate")
    run(120)
    assert g.state == "closed" and all(b.off for b in g.shut) and w.trace(you.middle, you.middle, you.half).block is None
    you.at = Vec3(0, 0, 2)
    run(5)
    assert not any(b.off for b in g.shut) and heard[0] == ("opening", "prop") and heard[-1] == ("closed", "prop")
    w = World3D([block((-9, -1, -9), (9, 0, 9)), block((-2, 0, 0.6), (2, 3, 0.8))])
    w.place(chest().prop(), (0, 0, 0))
    you = Mover3D(w, (0, 0, 1.4))
    assert w.use(you) is None                                              # there's a wall between
    you = Mover3D(w, (0, 0, -1.4), 180)
    assert w.use(you) == "opening"                                         # though it's below where you look


def test_near_always_and_models_from_elsewhere(tmp_path):
    kit = chest()
    kit.clips[0]["when"] = "near"
    w = World3D([block((-20, -1, -20), (20, 0, 20))])
    w.place(kit.prop())
    you = Mover3D(w, (0, 0, 12))
    for z, state in ((12, "closed"), (1.5, "open"), (12, "closed")):
        you.at = Vec3(0, 0, z)
        for _ in range(90):
            w.update(1 / 60, [you])
        assert w.gadgets[0].state == state
    wheel = load_kit("waterwheel").prop()
    assert not wheel.use and not wheel.moving and wheel.solid              # it turns by itself
    w.place(wheel, (5, 0, 0))
    a = w.actors[-1]
    was = a.t
    w.update(0.5)
    assert a.t != was
    load_model("chest").save(tmp_path / "old.obj")
    w = World3D([block((-9, -1, -9), (9, 0, 9))])
    w.place(load_prop(tmp_path / "old.obj"))
    assert w.use(Mover3D(w, (0, 0, 1.6))) == "opening"


# ------------------------------------------------------------------------------- the editor
def test_giving_a_part_a_movement():
    ed, app, press = editor("table")
    ed.pick(0)
    press("b")
    assert app.scene is not ed
    press("escape")
    ed.set("part", "top")
    press("a")
    assert ed.moving and ed.part == "top" and not ed.clip
    press("n", "enter")                                                    # the first in the list: swing open
    assert ed.clip == "open" and ed.playing and ed.level.clips[0]["when"] == "use"
    for _ in range(60):
        app.step(dt=1 / 30)
    assert not ed.playing and ed.time == 0.8 and ed.world.actors[0].t == 0.8
    press(",", ",")
    assert ed.time == pytest.approx(0.6)
    assert ed.set("turn y", 30) and ed.get("turn y") == 30 and len(ed.level.clips[0]["keys"]) == 3
    press("{")
    assert ed.time == 0
    press("}", "x")
    assert len(ed.level.clips[0]["keys"]) == 2
    ed.set("length", 1.6)
    assert ed.level.clips[0]["keys"][-1]["at"] == 1.6
    ed.at = Vec3(0.25, 0.5, 0)
    press("o")
    assert ed.level.pivot("top") == Vec3(0.25, 0.5, 0)
    press("]")
    assert ed.part == "body" and ed.set("joined to", "top") and ed.options("joined to") == ("nothing",) or ed.get("joined to") == "top"
    for row in range(len(ed.fields())):
        ed.row = row
        press("right", "left")
    r = ed.rects["top"]
    n = len(ed.level.items)
    for action, dx in (("press", 0), ("drag", 4), ("release", 4)):         # the mouse only moves the cross
        app.feed(Mouse(r.x + 5 + dx, r.y + 3, "left", action))
    app.step(dt=0.01)
    assert ed.moving and ed.settings and len(ed.level.items) == n
    press("?", "escape", "space", "a")
    assert not ed.moving and not ed.settings
    while ed.undo_stack:
        press("ctrl+z")
    assert not ed.level.clips and not ed.trouble


def editor(level=None, size=(120, 36)):
    ed = ModelEditor(level, mode="quadrant")
    app = App(ed, headless=size)
    app.step(dt=0.01)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
            app.step(dt=0.01)
    return ed, app, press


def test_laying_bricks():
    ed, app, press = editor()
    press("2", "space", "space", "space")
    assert [i["low"][0] for i in ed.level.items] == [0, 0.5, 1.0] and all(i["kind"] == "brick" for i in ed.level.items)
    press("tab", "up", "left", "left", "left", "left", "left", "space")  # the next course, half a brick along
    assert ed.item["low"] == [0.25, 0.25, 0] and not ed.trouble
    press("ctrl+z", "ctrl+z", "ctrl+z", "ctrl+z")
    assert not ed.level.items


def test_shaping_turning_mirroring_and_painting(tmp_path):
    ed, app, press = editor(tmp_path / "thing.obj")
    ed.at = Vec3(1, 0, 0)
    press("3", "space", "right", "right", "up", "up", "space")
    assert ed.item["kind"] == "cylinder" and ed.item["high"][1] == 1
    press("r", "R")
    assert ed.item["turn"] == 15 and ed.item["lean"] == 15
    ed.set("lean", 0)
    press("m")
    assert len(ed.level.items) == 2 and ed.item["low"][0] == -1.5 and ed.item["high"][0] == -1 and ed.item["turn"] == 345
    ed.paint("#c03a2a")
    ed.face("stonework")
    assert ed.item["color"] == "#c03a2a" and ed.item["surface"] == "stonework"
    ed.choose("box")
    ed.box(Vec3(-0.5, 0, -0.5), Vec3(0.5, 0, 0.5))
    assert ed.item["color"] == "#c03a2a" and ed.item["surface"] == "stonework"   # and what comes next
    press("m")
    assert len(ed.level.items) == 3                                       # in the middle already
    press("ctrl+s")
    assert not ed.dirty and Kit3D.load(tmp_path / "thing.obj").to_data() == ed.level.to_data()
    press("p")
    assert isinstance(app.scene, LevelWalk3D)
    app.feed(Key("up"))
    app.step(dt=0.1)
    press("escape")
    assert app.scene is ed
    r = ed.rects["top"]
    ed.pick(None)
    n = len(ed.level.items)
    ed.kind = "ball"
    x, y = r.x + 2, r.y + 1
    for action, dx, dy in (("press", 0, 0), ("drag", 4, 2), ("release", 4, 2)):
        app.feed(Mouse(x + dx, y + dy, "left", action))
    app.step(dt=0.01)
    assert len(ed.level.items) == n + 1 and ed.item["kind"] == "ball"


def test_every_setting_and_the_command():
    ed, app, press = editor()
    for kind in PIECES:
        ed.choose(kind)
        ed.at = ed.at + (1, 0, 0)
        ed.put()
        if ed.corner is not None:
            ed.put()
        assert ed.item["kind"] == kind
        for row, name in enumerate(ed.fields()):
            ed.row = row
            if not isinstance(ed.get(name), str) or ed.options(name):
                ed.nudge(1)
                app.step(dt=0.01)
    assert not ed.trouble and all(c == "" or value({"kind": "box", "color": c}, "color") for c in TINTS.values())
    ed.pick(None)
    ed.set("solid", False)
    ed.shift(Vec3(0, 1, 0))
    assert not ed.level.solid
    assert len(TOOLS) == 10
    scene, _ = _scene("modeledit", build_parser().parse_args(["modeledit", "cottage"]))
    assert isinstance(scene, ModelEditor) and scene.level.name == "cottage" and scene.path is None


def test_any_keys_at_all():
    rng = random.Random(9)
    ed, app, press = editor(size=(90, 26))
    keys = ["left", "right", "up", "down", ",", ".", "space", "tab", "1", "2", "3", "5", "7", "8", "0", "g", "z", "d", "x", "j", "k", "r", "R",
            "m", "a", "n", "o", "b", "{", "}", "enter", "[", "]", "+", "-", "v", "h", "ctrl+z", "p"]
    for _ in range(400):
        press(rng.choice(keys))
        for _ in range(3):
            if app.scene is not ed:
                press("escape")
        ed.level.check()
    assert not ed.trouble
