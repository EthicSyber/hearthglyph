"""3D models: parts, clips, the OBJ file (ours and other programs'), actors, the samples and the
viewer."""
import os

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.modelview import ModelView
from hearthglyph.engine.math3d import Vec3
from hearthglyph.engine.mesh3d import Mesh, box, cube, sphere
from hearthglyph.engine.model3d import SAMPLES, Actor3D, Clip3D, Key3D, Material, Model3D, Part, load_model
from hearthglyph.engine.render3d import Camera3D, Renderer3D
from hearthglyph.engine.sector import brickwork
from hearthglyph.errors import CorruptSaveError, HearthValueError, StorageError
from hearthglyph.term import App, Key, Mouse
from hearthglyph.term.mode7 import Texture
from hearthglyph.term.pixels import PixelCanvas


def near(a, b, off=1e-6):
    return all(abs(p - q) <= off for p, q in zip(a, b))


def arm():
    """An upper arm along x, and a hand at its end."""
    upper = Part("upper", box(2, 0.2, 0.2, "#aa0000").transformed(_at(1, 0, 0)))
    hand = Part("hand", cube(0.4, "#00aa00").transformed(_at(2.2, 0, 0)), pivot=(2, 0, 0), parent="upper")
    clips = [Clip3D("lift", 1, {"upper": [Key3D(0), Key3D(1, turn=(0, 0, 90))]}),
             Clip3D("wave", 1, {"hand": [Key3D(0), Key3D(0.5, turn=(0, 0, 90), scale=2)]}, loop=True)]
    return Model3D([hand, upper], clips, "arm", {"sleeve": "#aa0000"})


def _at(x, y, z):
    from hearthglyph.engine.math3d import Mat4
    return Mat4.translation(x, y, z)


# ------------------------------------------------------------------------------- clips and parts
def test_clips_find_the_pose_between_keys():
    keys = [Key3D(1, turn=(10, 0, 0)), Key3D(0.5, move=(0, 4, 0))]
    c = Clip3D("c", 2, {"a": keys, "none": []})
    assert "none" not in c.tracks and c.pose(0.75)["a"] == ((5, 0, 0), (0, 2, 0), (1, 1, 1))
    assert c.pose(0) == c.pose(0.5) == c.pose(-3) and c.pose(1.5) == c.pose(9)               # held at the ends
    loop = Clip3D("c", 2, {"a": keys}, loop=True)
    assert loop.pose(1.75)["a"][0].x == pytest.approx(5) and loop.pose(0.25)["a"][0].x == pytest.approx(10 / 6)
    assert loop.pose(2.75)["a"] == loop.pose(0.75)["a"]
    soft = Clip3D("c", 2, {"a": keys}, smooth=True)
    assert soft.pose(0.75)["a"] == c.pose(0.75)["a"] and soft.pose(0.6)["a"][0].x < c.pose(0.6)["a"][0].x
    for bad in (lambda: Clip3D("c", 0, {}), lambda: Clip3D("two words", 1, {}), lambda: Clip3D("c", 1, {"a": [Key3D(2)]}),
                lambda: Clip3D("c", 1, {"a": [Key3D(1), Key3D(1)]}), lambda: Clip3D("c", 1, {"a": [Key3D(0, (1, 2))]})):
        with pytest.raises(HearthValueError):
            bad()


def test_parts_carry_their_children():
    m = arm()
    assert [p.name for p in m.order] == ["upper", "hand"] and m.triangles == 24
    end = m.placements(m.clip("lift").pose(1))["hand"].point((2, 0, 0))
    assert near(end, (0, 2, 0))                                              # the hand went up with the arm
    assert near(m.placements(m.clip("wave").pose(0.5))["hand"].point((2.5, 0, 0)), (2, 1, 0))   # about its pivot
    assert m.bounds[1].x == pytest.approx(2.4) and m.reach()[1].y == pytest.approx(2.4, abs=1e-3)
    whole = m.mesh("lift", 1)
    assert whole.triangles == 24 and whole.bounds[1].y == pytest.approx(2.4)
    assert set(m.materials) == {"sleeve", "m2"} and m.parts["upper"].materials == ("sleeve",) * 6
    blue = m.recolored({"sleeve": "#0000ff"})
    assert set(blue.parts["upper"].mesh.colors) == {"#0000ff"} and set(m.parts["upper"].mesh.colors) == {"#aa0000"}
    assert set(blue.clips) == {"lift", "wave"}
    a = Part("a", cube())
    for bad in (lambda: Model3D([a, a]), lambda: Model3D([Part("a", cube(), parent="b")]),
                lambda: Model3D([Part("a", cube(), parent="b"), Part("b", cube(), parent="a")]),
                lambda: Model3D([a], [Clip3D("c", 1, {"b": [Key3D(0)]})]), lambda: Model3D([a], [Clip3D("c", 1, {})] * 2),
                lambda: Model3D([Part("a b", cube())]), lambda: Model3D([Part("a", cube(), materials=("x",) * 6)]),
                lambda: m.clip("dance"), lambda: m.recolored({"hat": "#fff"}), lambda: Actor3D(m).where("foot")):
        with pytest.raises(HearthValueError):
            bad()


# ------------------------------------------------------------------------------- the file
def same(a, b):
    assert list(a.parts) == list(b.parts) and list(a.clips) == list(b.clips) and a.name == b.name
    assert {n: m.color for n, m in a.materials.items()} == {n: m.color for n, m in b.materials.items()}
    for p, q in zip(a.parts.values(), b.parts.values()):
        assert (p.parent, p.materials, p.glow, p.two_sided, p.smooth) == (q.parent, q.materials, q.glow, q.two_sided, q.smooth)
        assert near(p.pivot, q.pivot, 1e-5) and p.mesh.crease == q.mesh.crease
        for f, g, uf, ug in zip(p.mesh.faces, q.mesh.faces, p.mesh.uvs, q.mesh.uvs):
            assert all(near(p.mesh.vertices[i], q.mesh.vertices[j], 1.1e-5) for i, j in zip(f, g))
            assert (uf is None) == (ug is None) and (uf is None or all(near(i, j, 1e-3) for i, j in zip(uf, ug)))
        assert len(p.mesh.faces) == len(q.mesh.faces)
        for s, t in zip(p.mesh.textures, q.mesh.textures):
            assert (s is None) == (t is None) and (s is None or s.grid == t.grid and s.scale == t.scale)
    for c, d in zip(a.clips.values(), b.clips.values()):
        assert (c.length, c.loop, c.smooth) == (d.length, d.loop, d.smooth) and set(c.tracks) == set(d.tracks)
        for i in range(11):
            p, q = c.pose(c.length * i / 10.001), d.pose(c.length * i / 10.001)
            assert all(near(u, v, 1e-3) for part in p for u, v in zip(p[part], q[part]))


def test_models_come_back_from_their_files_the_same(tmp_path):
    fence = Texture(["a.b", ".b."], {"a": "#112233", "b": "#445566"}, scale=0.3)
    m = Model3D([Part("ball", sphere(1, texture=brickwork()), smooth=True, two_sided=True),
                 Part("lamp", Mesh.join([cube(1, texture=fence), cube(1, "#ff0000")]), (0, 1.5, 0), "ball", glow=True),
                 Part("sharp", Mesh(cube().vertices, cube().faces, crease=10), smooth=False)],
                [Clip3D("spin", 1.5, {"ball": [Key3D(0), Key3D(1.5, (0, 360, 0), (0, 1, 0), (1, 2, 3))]}, smooth=True)],
                "odds", {"fence": Material("#c8763a", fence)})
    path = m.save(tmp_path / "odds.obj")
    back = Model3D.load(path)
    same(m, back)
    assert back.to_text() == Model3D.from_text(back.to_text()).to_text()
    same(arm(), Model3D.from_text(arm().to_text()))
    plain = [line for line in path.read_text(encoding="utf-8").splitlines() if line and not line.startswith("#")]
    assert {line.split()[0] for line in plain} <= {"o", "v", "vt", "f", "usemtl", "s"}         # still an OBJ


def test_other_programs_models_load(tmp_path):
    (tmp_path / "hut.mtl").write_text("newmtl Red Brick\nKd 1 0 0\nnewmtl grey\nKd 0.2140 0.2140 0.2140\n", encoding="utf-8")
    (tmp_path / "hut.obj").write_text(
        "# made elsewhere\nmtllib hut.mtl\no Big Wall\nv 0 0 0 1.0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvn 0 0 1\n"
        "usemtl Red Brick\ns 1\nf 1/1/1 2/1/1 \\\n 3/1/1 4/1/1\nf 1//1 1//1 2//1\n"
        "o Big Wall\ng stuff\nusemtl grey\nv 0 2 0\ns off\nf -1 -3 -2\nusemtl lost\nf 5 4 3\nl 1 2\n", encoding="utf-8")
    m = Model3D.load(tmp_path / "hut.obj")
    assert m.name == "hut" and list(m.parts) == ["Big_Wall", "Big_Wall_2"]
    wall, roof = m.parts.values()
    assert wall.mesh.colors == ("#ff0000",) and wall.smooth is True and len(wall.mesh.faces[0]) == 4
    assert roof.smooth is False and len(roof.mesh.vertices) == 3 and roof.mesh.colors[0] == "#7f7f7f"
    assert roof.materials == ("grey", "lost") and set(wall.mesh.vertices) == {(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)}
    bare = Model3D.from_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    assert list(bare.parts) == ["model"] and bare.triangles == 1


@pytest.mark.parametrize("text", ("v 1 2", "v 0 0 0\nf 1 2 3", "f 0 0 0", "#: colour a #fff", "#: color a nonsense!",
                                  "#: key a 0", "#: clip a 1 bounce", "#: | aa", "", "o x\n#: part parent=y\n",
                                  "#: part wobble", "#: clip a 1\n#: key x 0 turn 1 2", "#: clip a 1\n#: key x 0 spin 1",
                                  "#: texture t 1 a=#fff\n#: | ab\nv 0 0 0\nv 1 0 0\nv 0 1 0\nusemtl t\nf 1 2 3"))
def test_broken_files_say_so(text):
    with pytest.raises(CorruptSaveError):
        Model3D.from_text(text)


def test_errors_name_the_line_and_missing_files(tmp_path):
    with pytest.raises(CorruptSaveError, match="line 3"):
        Model3D.from_text("v 0 0 0\n\nv 1 x 0\n")
    with pytest.raises(StorageError):
        load_model(tmp_path / "nothing.obj")


# ------------------------------------------------------------------------------- actors
def test_actors_play_fade_and_finish():
    ended = []
    a = Actor3D(arm(), at=(10, 0, 0), turn=(0, 90, 0), scale=2, on_end=ended.append)
    assert near(a.where("hand"), (10, 0, -4)) and near(a.where("hand", (0, 0, 0)), (10, 0, 0))
    a.play("lift", fade=0.5)
    a.update(0.25)
    assert a.pose()["upper"][0].z == pytest.approx(22.5 / 2)                       # halfway out of standing still
    a.play("lift")                                                                 # it's playing: nothing restarts
    assert a.t == 0.25
    a.update(0.5)
    assert a.pose()["upper"][0].z == pytest.approx(67.5) and not ended
    a.update(5)
    a.update(5)
    assert a.finished and ended == ["lift"] and near(a.where("hand"), (10, 4, 0))
    a.play("wave", fade=0)
    assert not a.finished and a.pose() == {"hand": ((0, 0, 0), (0, 0, 0), (1, 1, 1))}
    a.speed = 2
    a.update(0.75)
    assert a.t == pytest.approx(0.5)
    a.seek(-0.25)
    assert a.t == 0.75
    a.play(None, fade=0)
    a.update(1)
    assert a.pose() == {} and a.objects() is a.objects() and len(a.objects()) == 2


@pytest.mark.parametrize("name", SAMPLES)
def test_the_samples(name):
    m = load_model(name)
    same(m, Model3D.from_text(m.to_text()))
    assert m.name == name and m.clips and abs(m.bounds[0].y) < 1e-6 and m.triangles < 400
    lo, hi = m.bounds
    cam = Camera3D().orbit(lo.lerp(hi, 0.5), 2 * lo.distance(hi), 30, 20)
    pictures = set()
    for clip in m.clips:
        a = Actor3D(m, clip=clip)
        for _ in range(4):
            a.update(m.clips[clip].length / 5)
            c = PixelCanvas(60, 40)
            assert Renderer3D().draw(c, cam, a.objects()) > 20
            pictures.add(tuple(c.px))
    assert len(pictures) >= 3 * len(m.clips)                                        # everything moves


def test_brickwork_has_lit_edges_and_shadows():
    t = brickwork()
    assert (t.width, t.height) == (32, 24) and t.size[0] == 2
    colours = {c for row in t.grid for c in row}
    assert None not in colours and len(colours) == 13

    def light(row):
        return sum(int(c[i:i + 2], 16) for c in t.grid[row] for i in (1, 3, 5))
    assert light(0) > light(2) > light(4) > light(5)                               # top edge, face, shadow, mortar


# ------------------------------------------------------------------------------- the viewer
def test_the_viewer(tmp_path):
    scene = ModelView(mode="quadrant")
    app = App(scene, headless=(110, 32))
    app.step(dt=0.1)
    text = app.screen.front.text()
    assert "golem" in text and "walk" in text and "fist_l" in text
    app.feed(Key("tab"))
    app.step(dt=0)
    assert scene.actor.clip.name == "walk"
    t = scene.actor.t
    app.feed(Key("."))
    app.step(dt=0.1)
    assert scene.paused and scene.actor.t == pytest.approx(t + 1 / 12)
    for key in ("p", "s", "t", "z", "+", "m", ",", "space", "shift+tab"):
        app.feed(Key(key))
        app.step(dt=0.05)
    assert scene.chosen == "body" and not scene.paused and scene.actor.clip.name == "idle"
    far, yaw = scene.far, scene.yaw
    app.feed(Mouse(20, 10, "none", "scroll_down"))
    app.feed(Mouse(20, 10, "left", "press"))
    app.feed(Mouse(25, 12, "left", "drag"))
    app.feed(Mouse(25, 12, "left", "release"))
    app.step(dt=0)
    assert scene.far > far and scene.yaw != yaw
    for name in ("chest", "windmill", "barrel", "crate"):
        app.feed(Key("n"))
        app.step(dt=0.05)
        assert scene.model.name == name
    App(ModelView(), headless=(20, 5)).step(dt=0.1)
    assert ModelView("statue").model.name == "statue"
    got, title = _scene("models", build_parser().parse_args(["models"]))
    assert isinstance(got, ModelView) and title == "models"


def test_the_viewer_reads_a_changed_file_again(tmp_path):
    path = arm().save(tmp_path / "arm.obj")
    scene = ModelView(str(path), "quadrant")
    app = App(scene, headless=(110, 32))
    app.feed(Key("tab"))
    app.step(dt=0.1)
    assert scene.actor.clip.name == "wave"

    def write(text, when):
        path.write_text(text, encoding="utf-8")
        os.utime(path, (when, when))
        for _ in range(6):
            app.step(dt=0.1)
    write("v broken", 1_000_000_000)
    assert "line 1" in app.screen.front.text() and scene.model.name == "arm"       # the last good one stays
    write(arm().recolored({"sleeve": "#123456"}).to_text(), 1_100_000_000)
    assert not scene.error and scene.model.materials["sleeve"].color == "#123456" and scene.actor.clip.name == "wave"


def test_nothing_much():
    empty = Model3D([Part("x", Mesh([], []))])
    assert empty.bounds == (Vec3(), Vec3()) and empty.reach() == empty.bounds
