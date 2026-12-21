"""True 3D: the maths, the meshes, the camera, the renderer (against tracing rays through every
pixel) and the gallery."""
import math
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.space3d_ui import PAGES, Space3DScene
from hearthglyph.engine.math3d import Mat4, Vec3
from hearthglyph.engine.mesh3d import LAND, SHAPES, Mesh, box, cube, cylinder, heightfield, hills, sphere, torus
from hearthglyph.engine.render3d import (FOG_STEPS, SHADES, Camera3D, Object3D, PointLight, Renderer3D, SunLight,
                                         shades)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.mode7 import Texture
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
    if name not in ("torus", "box", "cube", "cylinder"):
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


# ------------------------------------------------------------------------------- textures, lamps, fog
MANY = Texture(["abcd", "efgh", "ijkl"], {ch: f"#{i * 20:02x}{255 - i * 9:02x}{40 + i * 7:02x}"
                                          for i, ch in enumerate("abcdefghijkl")}, scale=0.3)


def seen(cam, canvas, x, y):
    """The direction through the middle of a pixel, one unit ahead."""
    r, u, f = cam.axes()
    k = math.tan(math.radians(cam.fov) / 2)
    return f + r * (k * ((x + 0.5) * 2 / canvas.width - 1)) \
        + u * (k * (1 - (y + 0.5) * 2 / canvas.height) * canvas.height * canvas.aspect / canvas.width)


@pytest.mark.parametrize("fog", (None, "#102030"))
def test_textures_and_fog_are_in_perspective(fog):
    """A floor under the camera, cut by the near plane: each pixel shows the very square of the
    texture its ray lands on, as deep in the fog as that is far."""
    floor = Object3D(heightfield([[0, 0], [0, 0]], 40, texture=MANY))
    cam = Camera3D((0.21, 1.3, 0.37), yaw=33, pitch=-25, roll=10)
    c = PixelCanvas(100, 44, mode="quadrant")
    r = Renderer3D(light=None, fog=fog, fog_start=1.5, fog_end=9)
    r.draw(c, cam, [floor])
    checked, steps = 0, set()
    for y in range(c.height):
        for x in range(c.width):
            ray = seen(cam, c, x, y)
            t = -1.3 / ray.y if ray.y < 0 else 0
            at = Vec3(*cam.position) + ray * t
            if not 0 < t or max(abs(at.x), abs(at.z)) > 19.9:
                continue
            assert r.distance_at(x, y) == pytest.approx(t, rel=1e-6)
            u, v, thick = at.x / 0.3, at.z / 0.3, max(0.0, min(1.0, (t - 1.5) / 7.5)) * FOG_STEPS
            if any(abs(k - round(k)) < 1e-6 for k in (u, v)) or 0 < thick < 16 and abs(thick - round(thick)) < 1e-6:
                continue
            want = MANY.sample(at.x, at.z)
            if fog:
                steps.add(int(thick))
                a, b = ([int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in (want, fog))
                k = int(thick) / FOG_STEPS
                want = [p * (1 - k) + q * k for p, q in zip(a, b)]
                got = [int(c.get(x, y)[i:i + 2], 16) for i in (1, 3, 5)]
                assert near(got, want, 0.51)
            else:
                assert c.get(x, y) == want
            checked += 1
    assert checked > 2500 and (not fog or steps == set(range(FOG_STEPS + 1)))


def test_textures_read_the_right_way_round():
    """Seen from outside, no side of a textured box is mirrored or upside down."""
    arrow = Texture(["ab", "cd"], {"a": "#ff0000", "b": "#00ff00", "c": "#0000ff", "d": "#ffffff"}, scale=1)
    # corners at whole texture repeats, so each side shows one whole copy
    for turn in ((0, 0, 0), (0, 90, 0), (0, 180, 0), (0, 270, 0), (90, 0, 0)):
        c = PixelCanvas(40, 40)
        m = box(2, 2, 2).transformed(Mat4.translation(1, -1, 1)).textured(arrow)
        o = Object3D(m, matrix=Mat4.rotation_x(turn[0]) @ Mat4.rotation_y(turn[1]) @ Mat4.translation(-1, 1, -1))
        Renderer3D(light=None).draw(c, Camera3D((0, 0, 3.5), fov=60), [o])
        assert [c.get(x, y) for x, y in ((12, 12), (27, 12), (12, 27), (27, 27))] == \
            ["#ff0000", "#00ff00", "#0000ff", "#ffffff"], turn


def test_far_textures_are_averaged_down():
    """Thin lines a pixel can't hold come out as an even tint, not thick here and missing there."""
    lines = Texture(["aaaaaaaa", "bbbbbbbb", "bbbbbbbb", "bbbbbbbb"], {"a": "#000000", "b": "#c0c0c0"}, scale=0.05)
    wall = Object3D(box(6, 6, 0.1, texture=lines))
    cam = Camera3D((0, 0, 12), fov=50)

    def shades_seen(soften):
        c = PixelCanvas(60, 40)
        Renderer3D(light=None, soften=soften).draw(c, cam, [wall])
        return {c.get(30, y) for y in range(12, 28)}
    assert len(shades_seen(False)) == 2
    (tint,) = shades_seen(True)
    assert all(abs(int(tint[i:i + 2], 16) - 144) < 8 for i in (1, 3, 5))                 # three quarters light
    c, d = PixelCanvas(60, 40), PixelCanvas(60, 40)                                       # close to, the very squares
    close = Camera3D((0.01, 0.02, 0.5), fov=50)
    Renderer3D(light=None).draw(c, close, [wall])
    Renderer3D(light=None, soften=False).draw(d, close, [wall])
    assert c.px == d.px and set(c.px) == {"#000000", "#c0c0c0"}


def test_hidden_things_are_left_out_and_the_picture_stays_the_same():
    wall = Object3D(box(8, 8, 0.2, "#808080"), at=(0, 0, 0))
    behind = [Object3D(cube(0.5, "#ff0000"), at=(x, y, -4)) for x in (-1, 0, 1) for y in (-1, 0, 1)]
    beside, front = Object3D(cube(0.5, "#00ff00"), at=(6.5, 0, -4)), Object3D(cube(0.5, "#0000ff"), at=(0, 0, 2))
    pictures = []
    for skip in (False, True):
        c = PixelCanvas(100, 50)
        r = Renderer3D(skip_hidden=skip)
        r.draw(c, Camera3D((0, 0, 6), fov=90), [*behind, beside, wall, front])
        pictures.append((c.px, r.depth))
        assert r.shown == (3 if skip else 12)
    assert pictures[0] == pictures[1]


def test_a_dim_object():
    c = PixelCanvas(41, 41)
    r = Renderer3D((0, 0, 1), 0.2)
    for light, want in ((1.0, 1.0), (0.5, 0.5), (0.0, 0.0)):
        r.draw(c, Camera3D((0, 0, 5)), [Object3D(cube(2, "#ffffff"), light=light)])
        assert shades("#ffffff").index(c.get(20, 20)) / SHADES == want
    r.draw(c, Camera3D((0, 0, 5)), [Object3D(cube(2, "#ffffff"), light=0.25, glow=True)])
    assert shades("#ffffff").index(c.get(20, 20)) / SHADES == 0.25


def test_see_through_squares_and_mesh_copies():
    fence = Texture(["a."], {"a": "#ff0000"}, scale=0.5)
    c = PixelCanvas(60, 60)
    cam = Camera3D((0, 0, 3))
    r = Renderer3D(light=None)
    r.draw(c, cam, [Object3D(box(2, 2, 0.1, texture=fence)), Object3D(cube(1, "#0000ff"), at=(0, 0, -2))])
    assert {"#ff0000", "#0000ff", None} == set(c.px)                  # the cube shows through the gaps
    r.textures = False
    r.draw(c, cam, [Object3D(cube(1, "#00ff00", texture=fence))])
    assert "#00ff00" in c.px
    m = cube(1, texture=[fence, None])
    assert m.textures == (fence, None) * 3 and m.uvs[1] is None and len(m.uvs[0]) == 4
    moved = m.transformed(Mat4.translation(0.3, 0, 0) @ Mat4.scaling(-1, 1, 1))
    for f in range(0, 6, 2):                                           # the texture goes with the mesh
        assert dict(zip(moved.faces[f], moved.uvs[f])) == dict(zip(m.faces[f], m.uvs[f]))
    both = Mesh.join([m, sphere(texture=MANY), cube()])
    assert both.uvs[:6] == m.uvs and both.textures[-1] is None and both.recolored("#fff").uvs == both.uvs
    assert m.textured(None).uvs == (None,) * 6 and m.textured(MANY).textures == (MANY,) * 6
    assert Mesh([], [], textures=[]).textures == ()
    for uv in all_uvs(sphere(texture=MANY)) + all_uvs(torus(texture=MANY)) + all_uvs(cylinder(texture=MANY)):
        assert min(k for p in uv for k in p) >= 0
    for bad in ([[(0, 0)] * 4], [[(0, 0)] * 3] * 6, [[(0, float("inf"))] * 4] * 6):
        with pytest.raises(HearthValueError):
            cube().textured(MANY, bad)


def all_uvs(m):
    return [uv for uv in m.texels() if uv]


def test_wrapped_textures_meet_at_the_seam():
    for m, across in ((sphere(texture=MANY), 1.2), (cylinder(texture=MANY), 1.2), (torus(texture=MANY), 1.2)):
        us = [u for uv in m.uvs if uv for u, _ in uv]
        turns = max(us) / across
        assert abs(turns - round(turns)) < 1e-9 and turns > 0.9


def test_cylinders_cones_and_land():
    cone = cylinder(1, 2, around=8, top=0)
    assert len(cone.vertices) == 9 and len(cone.faces) == 9 and cone.vertices[-1] == (0, 1, 0)
    assert len(cylinder(1, 2, around=8, top=0.5).faces) == 10
    assert all(cone.middles[f].dot(n) > 0 for f, n in enumerate(cone.normals))
    normals, corners = cylinder(around=12).corner_normals()
    assert len(normals) == 14                                          # round sides, sharp rims
    g = heightfield([[0, 1, 0], [0, 2, 0]], 2, lambda y: "#ff0000" if y > 0.9 else "#0000ff")
    assert len(g.vertices) == 6 and len(g.faces) == 4 and set(g.colors) == {"#ff0000", "#0000ff"}
    assert g.bounds == ((-2, 0, -1), (2, 2, 1)) and all(n.y > 0 for n in g.normals)
    a, b = hills(seed=4), hills(seed=4)
    assert a.vertices == b.vertices and a.colors == b.colors and a.vertices != hills(seed=5).vertices
    assert a.bounds[0].y == 0 and 0.5 < a.bounds[1].y <= 4 and set(a.colors) <= {c for _, c in LAND}
    assert set(hills(colors="#123456").colors) == {"#123456"} and len(hills(cells=1, sea=0.99).faces) == 2
    for bad in (lambda: heightfield([[1, 2]]), lambda: heightfield([[1, 2], [1]]), lambda: hills(sea=1),
                lambda: hills(cells=0), lambda: cylinder(top=-1)):
        with pytest.raises(HearthValueError):
            bad()


def test_lights():
    white, cam = "#ffffff", Camera3D((0, 0, 5))

    def middle(lights, smooth=False, light=None, ambient=0.0, **kw):
        c = PixelCanvas(41, 41)
        o = Object3D(heightfield([[0] * 3] * 3, 1, white), **{"matrix": Mat4.rotation_x(90), **kw})
        r = Renderer3D(light, ambient, smooth, lights=lights)
        r.draw(c, cam, [o])
        return shades(white).index(c.get(20, 20)) / SHADES
    half = SunLight((0, 0, 1), 0.5)
    assert middle([half]) == 0.5 and middle([half, half]) == 1 and middle([half] * 9) == 1       # adds up, to full
    assert middle([half], ambient=0.5) == 0.75 and middle([half], light=(0, 0, -1)) == 0.5
    lamp = PointLight((0, 0, 2), reach=4)
    assert middle([lamp], smooth=True) == pytest.approx(0.25, abs=0.02)                          # halfway: (1 - ½)²
    big = Mat4.rotation_x(90) @ Mat4.scaling(1.5, 9, 1)                                          # stretched: the same
    assert middle([lamp], smooth=True, matrix=big) == pytest.approx(0.25, abs=0.02)
    assert middle([PointLight((0, 0, 2), reach=1.9)], smooth=True) == 0
    assert middle([PointLight((0, 0, -2), reach=4)], smooth=True) == 0                           # behind the sheet
    assert middle([lamp], glow=True) == 1 and middle([]) == 1
    c = PixelCanvas(60, 60)                                              # a pool of light, fading outwards
    floor = Object3D(heightfield([[0] * 17] * 17, 0.5, white), smooth=True)
    Renderer3D(None, 0, lights=[PointLight((0, 1, 0), 4, 1.5)]).draw(c, Camera3D().orbit((0, 0, 0), 5, 0, 90), [floor])
    row = [shades(white).index(p) for p in c.px[30 * 60 + 30:31 * 60]]
    assert row[0] > 20 and row[-1] < 5 and all(a >= b for a, b in zip(row, row[1:]))
    for bad in (dict(fog="#000", fog_start=5, fog_end=5), dict(fog="#000", fog_start=-1)):
        with pytest.raises(HearthValueError):
            Renderer3D(**bad).draw(c, cam, [floor])


# ------------------------------------------------------------------------------- the gallery
def test_the_gallery():
    scene = Space3DScene("quadrant")
    app = App(scene, headless=(100, 30))
    app.step(dt=0.1)
    text = app.screen.front.text()
    assert "solids" in text and "triangles" in text and scene.renderer.drawn > 10
    for i, page in enumerate(PAGES):
        app.feed(Key(str(i + 1)))
        for key in ("s", "z", "b", "m", "t", "g", "s", "z", "b", "t", "g"):
            app.feed(Key(key))
            app.step(dt=0.05)
        assert PAGES[scene.page] == page and scene.renderer.drawn > 10
    app.feed(Key("4"))
    app.step(dt=0)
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
