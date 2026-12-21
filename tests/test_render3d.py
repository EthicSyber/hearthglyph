"""True 3D: the maths, the meshes, the camera, the renderer (against tracing rays through every
pixel) and the gallery."""
import math
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.space3d_ui import PAGES, Space3DScene
from hearthglyph.engine.math3d import Mat4, Vec3
from hearthglyph.engine.mesh3d import SHAPES, Mesh, box, cube, sphere, torus
from hearthglyph.engine.render3d import SHADES, Camera3D, Object3D, Renderer3D, shades
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas


def near(a, b, off=1e-9):
    return all(abs(p - q) <= off for p, q in zip(a, b)) and len(tuple(a)) == len(tuple(b))


# ------------------------------------------------------------------------------- maths
def test_vectors():
    a = Vec3(1, 2, 3)
    assert a + (1, 1, 1) == (2, 3, 4) and (1, 1, 1) + a == (2, 3, 4)
    assert a - (1, 1, 1) == (0, 1, 2) and (1, 1, 1) - a == (0, -1, -2)
    assert a * 2 == 2 * a == (2, 4, 6) and a / 2 == (0.5, 1, 1.5) and -a == (-1, -2, -3)
    assert a.dot((4, 5, 6)) == 32 and Vec3(1, 0, 0).cross((0, 1, 0)) == (0, 0, 1)
    assert Vec3(3, 4, 0).length == 5 and Vec3(3, 4, 0).normalized() == (0.6, 0.8, 0)
    assert Vec3().normalized() == (0, 0, 0) and a.distance((1, 2, 5)) == 2
    assert a.lerp((3, 2, 3), 0.5) == (2, 2, 3)
    x, y, z = a
    assert (x, y, z) == (1, 2, 3)


def test_matrices():
    m = Mat4.translation(0, 2, 0) @ Mat4.rotation_y(90)
    assert m.point((1, 0, 0)) == (0, 2, -1) and m.direction((1, 0, 0)) == (0, 0, -1)     # the turn comes first
    assert Mat4.rotation_x(90).point((0, 1, 0)) == (0, 0, 1) and Mat4.rotation_z(90).point((1, 0, 0)) == (0, 1, 0)
    for make, axis in ((Mat4.rotation_x, (2, 0, 0)), (Mat4.rotation_y, (0, 1, 0)), (Mat4.rotation_z, (0, 0, 3))):
        assert near(make(37).m, Mat4.rotation(axis, 37).m)
    rnd = random.Random(1)
    for _ in range(20):
        m = Mat4.translation(*(rnd.uniform(-9, 9) for _ in range(3))) \
            @ Mat4.rotation([rnd.uniform(-1, 1) for _ in range(3)], rnd.uniform(0, 360)) \
            @ Mat4.scaling(*(rnd.uniform(0.2, 3) for _ in range(3)))
        assert near((m @ m.inverse()).m, Mat4.identity().m, 1e-9) and near((m.inverse() @ m).m, Mat4().m, 1e-9)
    assert Mat4.scaling(2, 3, 4).determinant == 24 and Mat4.scaling(-1, 1, 1).determinant == -1
    assert m.transposed().transposed() == m and hash(Mat4()) == hash(Mat4.identity())
    for bad in (lambda: Mat4([1, 2]), lambda: Mat4.scaling(1, 0, 1).inverse(), lambda: Mat4.rotation((0, 0, 0), 5),
                lambda: Mat4.perspective(0, 1), lambda: Mat4.perspective(60, 1, near=0),
                lambda: Mat4.look_at((1, 1, 1), (1, 1, 1))):
        with pytest.raises(HearthValueError):
            bad()


def test_look_at_and_perspective():
    v = Mat4.look_at((0, 0, 5), (0, 0, 0))
    assert near(v.point((0, 0, 0)), (0, 0, -5)) and near(v.point((1, 2, 5)), (1, 2, 0))
    down = Mat4.look_at((0, 5, 0), (0, 0, 0))                    # straight along "up" still works
    assert near(down.point((0, 0, 0)), (0, 0, -5)) and abs(down.determinant - 1) < 1e-9
    p = Mat4.perspective(90, 2, near=1, far=100)
    assert near(p.point((3, 0, -3)), (1, 0, p.point((0, 0, -3)).z))         # 45° off is the edge
    assert near(p.point((0, 1.5, -3))[:2], (0, 1))                          # half as tall as wide
    assert near(p.point((0, 0, -1)), (0, 0, -1)) and near(p.point((0, 0, -100)), (0, 0, 1))
    with pytest.raises(HearthValueError):
        p.point((1, 1, 0))


# ------------------------------------------------------------------------------- meshes
@pytest.mark.parametrize("name", SHAPES)
def test_shapes_are_closed_and_face_outwards(name):
    m = SHAPES[name]()
    edges = [(a, b) for f in m.faces for a, b in zip(f, f[1:] + f[:1])]
    assert len(set(edges)) == len(edges) and all((b, a) in set(edges) for a, b in edges)
    holes = 1 if name == "torus" else 0
    assert len(m.vertices) - len(edges) // 2 + len(m.faces) == 2 - 2 * holes
    volume = 0.0
    for f, n in zip(m.faces, m.normals):
        a = m.vertices[f[0]]
        assert abs(n.length - 1) < 1e-9
        assert all(abs(n.dot(m.vertices[v] - a)) < 0.03 for v in f)                  # flat (a ring's nearly)
        for b, c in zip(f[1:], f[2:]):
            volume += a.dot(m.vertices[b].cross(m.vertices[c])) / 6
    assert volume > 0                                                                # not inside out
    if name not in ("torus", "box", "cube"):
        assert all(abs(v.length - 1) < 1e-9 for v in m.vertices) and abs(m.radius - 1) < 0.35


def test_meshes_check_copy_and_join():
    c = cube(2, ["#ff0000", "#00ff00"])
    assert c.triangles == 12 and c.colors == ("#ff0000", "#00ff00") * 3
    assert c.bounds == ((-1, -1, -1), (1, 1, 1)) and c.center == (0, 0, 0)
    assert abs(c.radius - math.sqrt(3)) < 1e-12
    moved = c.transformed(Mat4.translation(5, 0, 0) @ Mat4.scaling(-1, 1, 1))        # mirrored: still outside out
    assert moved.center == (5, 0, 0)
    assert all((moved.vertices[f[0]] - moved.center).dot(n) > 0 for f, n in zip(moved.faces, moved.normals))
    both = Mesh.join([c, moved.recolored("#0000ff")])
    assert len(both.vertices) == 16 and both.colors[6:] == ("#0000ff",) * 6 and max(both.faces[-1]) > 7
    assert Mesh([], []).triangles == 0 and Mesh.join([]).faces == ()
    points = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
    for v, f, col in ((points, [(0, 1)], "#fff"), (points, [(0, 1, 3)], "#fff"), (points, [(0, 1, 1)], "#fff"),
                      (points, [(0, 1, -1)], "#fff"), (points, [(0, 1, 2)], []), (points, [(0, 1, 2)], "nonsense!"),
                      ([(0, 0)], [], "#fff"), ([(0, 0, float("nan"))], [], "#fff")):
        with pytest.raises(HearthValueError):
            Mesh(v, f, col)
    for bad in (lambda: cube(0), lambda: sphere(around=2), lambda: torus(sides=2), lambda: box(1, -1)):
        with pytest.raises(HearthValueError):
            bad()


def test_smooth_normals_stop_at_creases():
    normals, corners = sphere().corner_normals()
    ball = sphere()
    for f, face in enumerate(ball.faces):
        for c, v in enumerate(face):
            assert normals[corners[f][c]].dot(ball.vertices[v]) > 0.99               # straight out
    c = cube()
    normals, corners = c.corner_normals()
    assert len(normals) == 6
    assert all(near(normals[i], c.normals[f]) for f, row in enumerate(corners) for i in row)
    round_cube = Mesh(c.vertices, c.faces, crease=100)
    assert len(round_cube.corner_normals()[0]) == 8


# ------------------------------------------------------------------------------- the camera
def test_the_camera():
    cam = Camera3D((0, 0, 0))
    assert near(cam.forward, (0, 0, -1))
    cam.turn(90)
    assert near(cam.forward, (1, 0, 0)) and near(cam.axes()[0], (0, 0, 1))          # east, the south on its right
    cam.move(forward=2, right=1, up=3)
    assert near(cam.position, (2, 3, 1))
    cam.turn(0, 200)
    assert cam.pitch == 90
    rnd = random.Random(2)
    canvas = PixelCanvas(160, 60, mode="quadrant")
    for _ in range(30):
        eye, target = (Vec3(*(rnd.uniform(-5, 5) for _ in range(3))) for _ in range(2))
        cam = Camera3D(eye, roll=rnd.uniform(-180, 180)).look_at(target)
        r, u, f = cam.axes()
        assert near(f, (target - eye).normalized()) and near(r.cross(u), -f)
        x, y, ahead = cam.project(canvas, target)
        assert near((x, y, ahead), (80, 30, eye.distance(target)), 1e-6)
        cam.roll = 0
        assert near(cam.view().m, Mat4.look_at(eye, target).m, 1e-9)
    assert cam.project(canvas, cam.position - cam.forward) is None                  # behind
    cam.orbit((1, 2, 3), 4, yaw=0, pitch=90)
    assert near(cam.position, (1, 6, 3)) and near(cam.forward, (0, -1, 0))
    cam = Camera3D((0, 0, 0), roll=90)
    assert near(cam.axes()[1], (1, 0, 0))                                           # leaning right
    with pytest.raises(HearthValueError):
        cam.look_at((0, 0, 0))
    with pytest.raises(HearthValueError):
        cam.orbit((0, 0, 0), 0, 0)


def test_things_keep_their_shape_in_every_mode():
    for mode in ("half", "quadrant", "sextant", "octant"):
        c = PixelCanvas.for_cells(60, 30, mode)
        Renderer3D().draw(c, Camera3D((0, 0, 8), fov=60), [Object3D(sphere(2, around=32, down=16))])
        ys = [i // c.width for i, p in enumerate(c.px) if p]
        xs = [i % c.width for i, p in enumerate(c.px) if p]
        wide, tall = max(xs) - min(xs) + 1, (max(ys) - min(ys) + 1) * c.aspect
        assert abs(wide - tall) <= 2 * c.aspect and abs((min(xs) + max(xs) + 1) / 2 - c.width / 2) <= 1


# ------------------------------------------------------------------------------- the renderer
def trace(canvas, cam, things, x, y):
    """The nearest front face through the middle of a pixel, the slow and certain way: (distance
    ahead, colour, how close the ray passes to an edge)."""
    r, u, f = cam.axes()
    k = math.tan(math.radians(cam.fov) / 2)
    ray = f + r * (k * ((x + 0.5) * 2 / canvas.width - 1)) \
        + u * (k * (1 - (y + 0.5) * 2 / canvas.height) * canvas.height * canvas.aspect / canvas.width)
    best, edge = None, 9.0
    for o in things:
        m = o.mesh.transformed(o.placed())
        for face, n, color in zip(m.faces, m.normals, m.colors):
            down = ray.dot(n)
            if abs(down) < 1e-12:
                continue
            p0 = m.vertices[face[0]]
            t = (p0 - cam.position).dot(n) / down                     # also how far ahead, as ray·forward is 1
            if t < cam.near:
                edge = min(edge, abs(t - cam.near) * 20)
                continue
            at = Vec3(*cam.position) + ray * t
            inside = min((b - a).normalized().cross(at - a).dot(n) for a, b in
                         ((m.vertices[i], m.vertices[j]) for i, j in zip(face, face[1:] + face[:1])))
            edge = min(edge, abs(inside) / t)
            if inside > 0 and down < 0 and (best is None or t < best[0]):
                best = t, color
    return best, edge


def test_drawing_agrees_with_tracing_rays():
    """Colour and depth at every pixel, for shapes crossing each other, some cut by the near
    plane, from odd angles. Pixels whose middle is a hair from an edge may go either way."""
    rnd = random.Random(3)
    colors = [f"#{r:02x}{g:02x}80" for r in (80, 160, 240) for g in (60, 150, 240)]
    checked = cut = 0
    for trial in range(12):
        things = [Object3D(SHAPES[rnd.choice(("cube", "octahedron", "tetrahedron", "icosahedron"))](1.2, colors),
                           at=[rnd.uniform(-1, 1) for _ in range(3)], turn=[rnd.uniform(0, 360) for _ in range(3)],
                           scale=rnd.choice((1.0, (1.5, 0.6, -1.0)))) for _ in range(3)]
        far = 3.0 if trial % 2 else 1.3                                # every other one from among them
        cam = Camera3D([rnd.uniform(-1, 1) * far for _ in range(3)], roll=rnd.uniform(0, 360), near=0.5)
        cam.look_at((0, 0, 0))
        c = PixelCanvas(40, 24, mode=rnd.choice(("half", "quadrant")))
        r = Renderer3D(light=None)
        r.draw(c, cam, things)
        for y in range(c.height):
            for x in range(c.width):
                want, edge = trace(c, cam, things, x, y)
                got = r.distance_at(x, y)
                if edge < 1e-6 or (want and got and abs(want[0] - got) < 1e-6 and c.get(x, y) != want[1]):
                    continue
                checked += 1
                if want is None:
                    assert got is None and c.get(x, y) is None
                else:
                    assert got == pytest.approx(want[0], rel=1e-6) and c.get(x, y) == want[1]
        for o in things:
            ahead = [-(cam.view() @ o.placed()).point(v).z for v in o.mesh.vertices]
            cut += min(ahead) < cam.near < max(ahead)
    assert checked > 11000 and cut >= 6


def test_no_gaps_or_overlaps_between_faces():
    """A tiled sheet filling the view covers every pixel once, right up to and past the camera."""
    pts = [(x * 0.7 - 7, 0, z * 0.7 - 7) for z in range(21) for x in range(21)]
    faces = [(a, a + 21, a + 22, a + 1) for z in range(20) for x in range(20) for a in (z * 21 + x,)]
    sheet = Object3D(Mesh(pts, faces, ["#ff0000", "#00ff00", "#0000ff"]))
    for yaw in range(0, 360, 40):
        c = PixelCanvas(90, 50)
        r = Renderer3D()
        r.draw(c, Camera3D((0.013, 0.4, -0.02), yaw=yaw, pitch=-50, fov=60), [sheet])
        assert None not in c.px
        once = [0] * len(c.px)

        class Count(list):
            def __setitem__(self, i, v):
                once[i] += 1
        counting = PixelCanvas(90, 50)
        counting.px = Count(counting.px)
        for f in faces:                                       # each face alone, so nothing hides a second go
            r.draw(counting, Camera3D((0.013, 0.4, -0.02), yaw=yaw, pitch=-50, fov=60),
                   [Object3D(Mesh(pts, [f]))])
        assert set(once) == {1}


def test_order_culling_and_second_draws():
    a, b = Object3D(cube(1, "#ff0000"), at=(-0.7, 0, -1)), Object3D(cube(1, "#00ff00"), at=(0.2, 0, 0))
    cam, shots = Camera3D((0, 0, 4)), []
    for order in ([a, b], [b, a]):
        c = PixelCanvas(60, 40)
        r = Renderer3D(light=None)
        assert r.draw(c, cam, order) == r.drawn > 0
        shots.append(list(c.px))
    assert shots[0] == shots[1] and "#ff0000" in shots[0] and "#00ff00" in shots[0]
    c = PixelCanvas(60, 40)
    r.draw(c, cam, [b])
    r.draw(c, cam, [a], clear=False)
    assert c.px == shots[0]
    everything = Renderer3D(light=None, cull=False)
    c = PixelCanvas(60, 40)
    assert everything.draw(c, cam, [a, b]) > r.drawn and c.px == shots[0]            # backs are hidden anyway
    sheet = Mesh([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [(3, 2, 1, 0)])
    assert r.draw(c, cam, [Object3D(sheet)]) == 0 and r.draw(c, cam, [Object3D(sheet, two_sided=True)]) == 2
    assert r.distance_at(30, 20) == pytest.approx(4) and r.distance_at(-1, 0) is None and r.distance_at(0, 0) is None
    for hidden in (Object3D(cube(), at=(0, 0, 9)), Object3D(cube(), at=(90, 0, 0)), Object3D(cube(), at=(0, 90, 0)),
                   Object3D(cube(), at=(0, 0, -2000)), Object3D(cube(), visible=False), Object3D(cube(), scale=0),
                   Object3D(Mesh([], []))):
        assert r.draw(c, cam, [hidden]) == 0
    assert Renderer3D().draw(PixelCanvas(0, 0), cam, [a]) == 0
    with pytest.raises(HearthValueError):
        Renderer3D(ambient=2).draw(c, cam, [a])


def test_shading():
    white, cam = "#ffffff", Camera3D((0, 0, 5))

    def middle(light, smooth=False, ambient=0.25, **kw):
        c = PixelCanvas(41, 41)
        Renderer3D(light=light, smooth=smooth, ambient=ambient).draw(c, cam, [Object3D(cube(2, white), **kw)])
        return shades(white).index(c.get(20, 20)) / SHADES
    assert middle((0, 0, 1)) == 1 and middle((0, 0, -1)) == 0.25 and middle(None) == 1
    assert middle((0, math.sqrt(3), 1), ambient=0) == 0.5                            # 60° off: half as bright
    assert middle((0, math.sqrt(3), 1), ambient=0, scale=3, at=(0, 0, -5)) == 0.5    # size changes nothing
    assert middle((0, math.sqrt(3), 1), ambient=0, scale=(4, 1, 0.5)) == 0.5         # nor does stretching
    slanted = Mesh([(-1, -1, 1), (1, -1, 1), (1, 1, -1), (-1, 1, -1)], [(0, 1, 2, 3)], white)
    c = PixelCanvas(41, 41)                                    # stretched 3 times in z it leans further back
    Renderer3D(light=(0, 0, 1), ambient=0).draw(c, cam, [Object3D(slanted, scale=(1, 1, 3))])
    assert shades(white).index(c.get(20, 20)) == round(SHADES / math.sqrt(10))
    back = Mesh([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [(3, 2, 1, 0)], white)
    c = PixelCanvas(41, 41)                                    # a sheet's back is lit from its own side
    Renderer3D(light=(0, 0, 1)).draw(c, cam, [Object3D(back, two_sided=True)])
    assert c.get(20, 20) == white
    ball = sphere(1.5, white, around=10, down=6)
    flat, smooth = PixelCanvas(80, 80), PixelCanvas(80, 80)
    Renderer3D().draw(flat, cam, [Object3D(ball)])
    Renderer3D(smooth=True).draw(smooth, cam, [Object3D(ball)])
    assert [p is None for p in flat.px] == [p is None for p in smooth.px]            # the same outline

    def biggest_step(c):
        level = {s: i for i, s in enumerate(shades(white))}
        row = [level[p] for p in c.px[40 * 80:41 * 80] if p]
        return max(abs(p - q) for p, q in zip(row, row[1:]))
    assert biggest_step(smooth) <= 2 < biggest_step(flat)
    assert shades("#ff8040")[0] == "#000000" and shades("#ff8040")[-1] == "#ff8040" and len(shades("red")) == SHADES + 1


# ------------------------------------------------------------------------------- the gallery
def test_the_gallery():
    scene = Space3DScene("quadrant")
    app = App(scene, headless=(100, 30))
    app.step(dt=0.1)
    text = app.screen.front.text()
    assert "solids" in text and "triangles" in text and scene.renderer.drawn > 10
    for i, page in enumerate(PAGES):
        app.feed(Key(str(i + 1)))
        for key in ("s", "z", "b", "m", "s", "z", "b"):
            app.feed(Key(key))
            app.step(dt=0.05)
        assert PAGES[scene.page] == page and scene.renderer.drawn > 10
    start = scene.camera.position
    for _ in range(8):
        app.feed(Key("up"))
        app.step(dt=0.05)
    assert scene.camera.position[2] < start[2] - 1                                   # flew forward
    app.feed(Key("c"))
    app.step(dt=0)
    app.feed(Key("1"))
    yaw = scene.orbits["solids"][1]
    for _ in range(4):
        app.feed(Key("right"))
        app.step(dt=0.05)
    assert scene.orbits["solids"][1] != yaw
    far = scene.orbits["solids"][0]
    app.feed(Key("+"))
    app.feed(Key("space"))
    app.step(dt=0.1)
    t = scene.t
    app.step(dt=0.1)
    assert scene.orbits["solids"][0] < far and scene.paused and scene.t == t
    tiny = App(Space3DScene(), headless=(5, 2))
    tiny.step(dt=0.1)
    got, title = _scene("3d", build_parser().parse_args(["3d"]))
    assert isinstance(got, Space3DScene) and title == "3d"
