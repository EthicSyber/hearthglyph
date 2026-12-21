"""3D worlds: blocks, tracing through them, walking, jumping and falling, levels turned into
worlds, drawing them, and the gallery."""
import math
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.sectors_ui import keep, keep_things
from hearthglyph.bench.world_ui import WorldScene, yard
from hearthglyph.engine.dungeon import EMBER_CELLAR, build_dungeon
from hearthglyph.engine.level3d import LevelWalk3D
from hearthglyph.engine.math3d import Mat4, Vec3
from hearthglyph.engine.mesh3d import Mesh, cube, cylinder, octahedron
from hearthglyph.engine.render3d import Camera3D, Object3D, PointLight, Renderer3D
from hearthglyph.engine.sector import Level
from hearthglyph.engine.world3d import SKIN, Block, Mover3D, Sprite3D, World3D, block, ramp, stairs
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas

GROUND = block((-20, -1, -20), (20, 0, 20), name="ground")


def near(a, b, off=1e-6):
    return all(abs(p - q) <= off for p, q in zip(a, b))


def steps(m, n, forward=0.0, right=0.0, dt=1 / 60):
    for _ in range(n):
        if forward or right:
            m.walk(forward * dt, right * dt)
        m.update(dt)
    return m


# ------------------------------------------------------------------------------- blocks and tracing
def test_blocks_are_convex_and_checked():
    b = block((1, 2, 3), (0, 0, 0), name="b")                                  # corners either way round
    assert b.mesh.bounds == ((0, 0, 0), (1, 2, 3)) and len(b.planes) == 6 and "b" in repr(b)
    for up, high in (("north", (0.5, 1, 0.01)), ("south", (0.5, 1, 0.99)), ("east", (0.99, 1, 0.5)), ("west", (0.01, 1, 0.5))):
        r = ramp((0, 0, 0), (1, 1, 1), up)
        slope = [n for n in r.mesh.normals if 0.1 < n.y < 0.9]
        assert len(slope) == 1 and slope[0].y == pytest.approx(math.sqrt(0.5))
        w = World3D([r])
        assert w.ray((high[0], 3, high[2]), (0, -1, 0)).at.y > 0.9                # highest at that end
        edges = [(p, q) for f in r.mesh.faces for p, q in zip(f, f[1:] + f[:1])]
        assert all((q, p) in edges for p, q in edges)                          # closed
    s = stairs((0, 0, 0), (2, 3, 6), "east", 4)
    assert [round(b.mesh.bounds[1].y, 2) for b in s] == [0.75, 1.5, 2.25, 3] and s[3].mesh.bounds[1].x == 2
    dented = Mesh.join([cube(1), cube(1).transformed(Mat4.translation(2, 0, 0))])
    assert not Block(dented, solid=False).planes
    for bad in (lambda: Block(dented), lambda: block((0, 0, 0), (1, 0, 1)), lambda: ramp((0, 0, 0), (1, 1, 1), "up"),
                lambda: stairs((0, 0, 0), (1, 1, 1), steps=0), lambda: Block(Mesh([], [])), lambda: World3D(tile=0),
                lambda: Mover3D(World3D(), radius=0)):
        with pytest.raises(HearthValueError):
            bad()


def test_lines_hit_what_a_slow_check_says():
    """Rays against turned shapes, compared with testing every face by hand."""
    rnd = random.Random(2)
    blocks = [Block(m.transformed(Mat4.translation(*(rnd.uniform(-4, 4) for _ in range(3)))
                                  @ Mat4.rotation([rnd.uniform(-1, 1) for _ in range(3)], rnd.uniform(0, 360))))
              for m in (cube(1.5), octahedron(1.2), cylinder(0.6, 2, around=7), cube(0.8), cylinder(1, 1.5, around=5, top=0))]
    w, hits = World3D(blocks), 0
    for _ in range(400):
        a = Vec3(*(rnd.uniform(-9, 9) for _ in range(3)))
        aim = rnd.choice(blocks).mesh.center + [rnd.uniform(-0.8, 0.8) for _ in range(3)]
        b = a + (aim - a) * 2
        want = 1.0
        for blk in blocks:
            for f, n in zip(blk.mesh.faces, blk.mesh.normals):
                p0, d = blk.mesh.vertices[f[0]], (b - a).dot(n)
                if d >= -1e-12:
                    continue
                k = (p0 - a).dot(n) / d
                at = a + (b - a) * k
                ring = [blk.mesh.vertices[i] for i in f]
                if 0 <= k < want and all((q - p).cross(at - p).dot(n) > 0 for p, q in zip(ring, ring[1:] + ring[:1])):
                    want = k
        t = w.trace(a, b)
        if t.stuck:
            continue
        assert t.fraction == pytest.approx(want, abs=1e-6)
        hits += t.block is not None
        assert w.sees(a, b) == (t.block is None)
    assert hits > 60
    t = World3D([GROUND]).ray((0, 5, 0), (0, -2, 0), 10)
    assert near(t.at, (0, 0, 0)) and t.normal == (0, 1, 0) and t.block is GROUND and t.fraction == 0.5
    assert World3D([GROUND]).trace((0, -0.5, 0), (0, 5, 0)).stuck
    assert World3D().ray((0, 0, 0), (1, 0, 0)).fraction == 1


# ------------------------------------------------------------------------------- walking
def test_walls_stop_you_and_you_slide():
    w = World3D([GROUND, block((-20, 0, -5), (20, 3, -4), name="wall")])
    m = steps(Mover3D(w, (0, 0, 0)), 120, forward=5)
    assert near(m.at, (0, SKIN, -4 + 0.3 + SKIN), 1e-3) and m.on_ground and m.ground is GROUND
    m.yaw = 45
    steps(m, 60, forward=5)
    assert m.at.x == pytest.approx(5 * math.sqrt(0.5), abs=0.01) and m.at.z == pytest.approx(-3.699, abs=1e-3)
    corner = World3D([GROUND, block((-20, 0, -5), (20, 3, -4)), block((3, 0, -4), (4, 3, 20))])
    m = steps(Mover3D(corner, (0, 0, 0), yaw=45), 200, forward=5)
    assert near(m.at, (2.699, SKIN, -3.699), 2e-3) and not m.walk(0.1)             # into the corner, and there it ends


def test_steps_stairs_and_slopes():
    low, high = block((-2, 0, -4), (2, 0.5, -2)), block((-2, 0, -8), (2, 1.3, -4))
    m = steps(Mover3D(World3D([GROUND, low, high])), 90, forward=5)
    assert m.at.y == pytest.approx(0.5, abs=0.01) and m.at.z == pytest.approx(-3.7, abs=0.01)     # 0.8 is too high
    up = World3D([GROUND, stairs((-2, 0, -6), (2, 3, 0), steps=6), block((-2, 0, -12), (2, 3, -6), name="top")])
    m = Mover3D(up, (0, 0, 2))
    heights = []
    for _ in range(100):
        steps(m, 1, forward=5)
        heights.append(m.eyes.y)
    assert m.ground.name == "top" and m.at.y == pytest.approx(3, abs=0.01)
    assert all(-1e-9 <= b - a < 0.3 for a, b in zip(heights, heights[1:]))             # the view rises smoothly
    m.turn(180)
    for _ in range(100):
        steps(m, 1, forward=5)
        assert m.on_ground                                                       # and keeps to them going down
    assert m.at.y < 0.01
    for rise, climbs in ((5.9, True), (6.3, False)):
        slope = World3D([GROUND, ramp((-2, 0, -6), (2, rise, 0)), block((-2, 0, -12), (2, rise, -6))])
        m = steps(Mover3D(slope, (0, 0, 2)), 150, forward=5)
        assert (m.at.y > 5) == climbs and (climbs or m.at.y < 0.7)
        if climbs:
            assert m.on_ground


def test_jumping_falling_and_ceilings():
    w = World3D([GROUND, block((-2, 0, -4), (2, 1.2, -2), name="crate"), block((5, 2.2, -2), (9, 3, 2))])
    m = Mover3D(w)
    assert m.on_ground and m.jump() and not m.jump()
    top = 0.0
    for _ in range(60):
        steps(m, 1)
        top = max(top, m.at.y)
    assert top == pytest.approx(7.5 ** 2 / 40, abs=0.02) and m.on_ground             # as high as it says
    m.jump()
    steps(m, 60, forward=4)
    assert m.ground.name == "crate"
    steps(m, 60, forward=4)                                                      # off the far side
    assert m.ground is GROUND and m.at.z < -4
    m = Mover3D(w, (7, 0, 0))
    m.jump()
    assert max(steps(m, 1).at.y for _ in range(20)) == pytest.approx(0.4, abs=0.01)     # bumped their head
    m = Mover3D(w, (0, 10, 10))
    assert not m.on_ground
    speeds = [steps(m, 1).landed for _ in range(90)]
    assert max(speeds) == pytest.approx(20, abs=0.5) and speeds.count(0.0) == 89 and m.on_ground
    off = steps(Mover3D(World3D([GROUND]), (0, 0, -19)), 120, forward=5)
    assert off.at.y < -5 and not off.on_ground
    slide = World3D([GROUND, ramp((-2, 0, -2), (2, 8, 2))])                         # too steep to stand on
    m = steps(Mover3D(slide, (0, 9, 0)), 180)
    assert m.on_ground and m.at.y < 0.01 and m.at.z > 2


def test_frame_rate_changes_little():
    w = World3D([GROUND, block((-2, 0, -6), (2, 1.0, -3))])
    ends = []
    for rate in (20, 60, 144):
        m = Mover3D(w)
        m.jump()
        steps(m, int(rate * 0.9), forward=5, dt=1 / rate)
        ends.append(m.at)
    assert all(near(e, ends[1], 0.3) for e in ends)


def test_nobody_gets_stuck_or_falls_through():
    d = build_dungeon(EMBER_CELLAR)
    worlds = [(yard(), (2, 0, 3)), (World3D.from_level(keep()), (3, 0, 5)), (World3D.from_dungeon(d), (3, 0, 3))]
    for w, at in worlds:
        lo, hi = w.bounds
        for seed in range(3):
            rnd = random.Random(seed)
            m = Mover3D(w, at)
            turn = 0
            for i in range(700):
                if i % 25 == 0:
                    turn = rnd.choice((-4, -2, 0, 0, 0, 2, 4))
                m.turn(turn)
                m.walk(rnd.uniform(0.1, 0.3), rnd.uniform(-0.1, 0.1))
                if rnd.random() < 0.04:
                    m.jump()
                m.update(1 / 30)
                assert not w.trace(m.middle, m.middle, m.half).stuck
                assert lo.y < m.at.y and lo.x < m.at.x < hi.x and lo.z < m.at.z < hi.z


def test_the_tower_can_be_climbed():
    m = Mover3D(yard(), (12, 0, -5))
    for x, z in ((12, -9.2), (15.4, -9.0), (15.4, -16), (13.8, -15.7), (9.0, -15.6), (9, -14), (12, -12)):
        for _ in range(400):
            dx, dz = x - m.at.x, z - m.at.z
            far = math.hypot(dx, dz)
            if far < 0.25:
                break
            m.move(dx / far * 0.12, dz / far * 0.12)
            m.update(1 / 30)
        else:
            pytest.fail(f"never got to {x}, {z}: {m.at}")
    assert m.ground.name == "roof" and m.at.y == pytest.approx(6.5, abs=0.01)


# ------------------------------------------------------------------------------- drawing
def test_covered_faces_go_and_tiles_come():
    a, b = block((0, 0, 0), (2, 2, 2), "#ff0000"), block((2, 0, 0), (4, 2, 2), "#00ff00")
    w = World3D([a, b], tile=10)
    assert sum(len(p.mesh.faces) for p in w.pieces) == 10                          # the two between them are gone
    w.remove(b)
    assert sum(len(p.mesh.faces) for p in w.pieces) == 6 and w.bounds == a.mesh.bounds
    small = World3D([a], tile=1)
    assert sum(len(p.mesh.faces) for p in small.pieces) == 24
    area = sum(m._area_normal(f).length / 2 for m in (p.mesh for p in small.pieces) for f in m.faces)
    assert area == pytest.approx(24)
    small.add(block((0, 5, 0), (1, 6, 1), visible=False))
    assert sum(len(p.mesh.faces) for p in small.pieces) == 24 and small.trace((0.5, 9, 0.5), (0.5, 3, 0.5)).block


def test_what_you_see_is_what_you_bump_into():
    """Every pixel drawn is as far off as a line through the solid blocks says."""
    lv = keep()
    level = World3D.from_level(lv)
    spots = [(level, (x, lv.sectors[lv.sector_at(x, y)].floor + 1.6, y), yaw, pitch) for x, y, yaw, pitch in
             ((3, 5, 90, 0), (7, 4, 0, 10), (20, 5, 70, -20), (26, 4, 190, 5), (6, 17, 30, -5))]
    made = yard()
    spots += [(made, at, yaw, pitch) for at, yaw, pitch in
              (((0, 1.6, 4), 330, 5), ((12, 1.6, -9), 10, 20), ((-10, 4.6, -9), 80, -10), ((14, 1.6, 15), 330, -30))]
    checked = 0
    for w, at, yaw, pitch in spots:
        if w is made:                                           # just the blocks, not the things about the place
            for b in [b for b in w.blocks if not b.visible]:
                w.remove(b)
            w._extra.clear()
        cam = Camera3D(at, yaw, pitch, fov=75)
        c = PixelCanvas(40, 24)
        r = Renderer3D(skip_hidden=True)
        r.draw(c, cam, w.pieces)
        right, up, ahead = cam.axes()
        k = math.tan(math.radians(75 / 2))
        for y in range(24):
            for x in range(40):
                way = ahead + right * (k * ((x + 0.5) / 20 - 1)) + up * (k * (1 - (y + 0.5) / 12) * 24 / 40)
                t = w.trace(at, Vec3(*at) + way * 90)
                seen = r.distance_at(x, y)
                if t.block is None or (seen is None and t.at.y > 5):
                    continue                                        # the sky (sector walls go up unseen under it)
                checked += 1
                assert seen == pytest.approx(t.fraction * 90, rel=0.01, abs=0.02), (at, x, y, t)
    assert checked > 5000


def test_a_level_becomes_a_world():
    lv = Level()
    lv.add_sector([(0, 0), (6, 0), (6, 3), (3, 3), (3, 6), (0, 6)], floor=1, ceil=4, light=0.5)      # an L
    lv.add_sector([(6, 0), (9, 0), (9, 3), (6, 3)], floor=1.4, ceil=3.5, sky=True)
    lv.link()
    w = World3D.from_level(lv)
    assert w.sky and {p.light for p in w.pieces} == {0.5, 1.0}
    m = steps(Mover3D(w, (1, 1, 5), yaw=0), 60, forward=5)
    assert m.at.z == pytest.approx(0.301, abs=0.01) and m.at.y == pytest.approx(1, abs=0.01)
    m.yaw = 90
    steps(m, 120, forward=5)
    assert m.at.x == pytest.approx(8.699, abs=0.01) and m.at.y == pytest.approx(1.4, abs=0.01)         # up the step
    assert w.trace((4.5, 2, 1), (4.5, 2, 5)).at.z == pytest.approx(3, abs=1e-6)                       # the L's dent
    assert w.ray((1, 2, 1), (0, 1, 0)).at.y == pytest.approx(4) and w.ray((7, 2, 1), (0, 1, 0)).block is None


def test_sprites_lamps_and_the_sky():
    art = Sprite3D((0, 0, -3), [["aa", "aa", "aa", "aa"], ["bb", "bb", "bb", "bb"]], {"a": "#ff0000", "b": "#00ff00"}, 1.0,
                   fps=1, glow=True)
    assert art.height == 2
    w = World3D([GROUND], [art], sky=("#0000ff",))
    r = Renderer3D()
    for yaw, at in ((0, (0, 1, 2)), (90, (-5, 1, -3)), (225, (3, 1, -6))):          # it turns to face you
        for t, colour in ((0.5, "#ff0000"), (1.5, "#00ff00")):
            c = PixelCanvas(41, 41)
            w.draw(r, c, Camera3D(at, yaw), t=t)
            assert c.get(20, 20) == colour
            wide = sum(p == colour for p in c.px[20 * 41:21 * 41])
            assert 5 <= wide <= 7
    assert c.get(20, 0) == "#0000ff" and None not in c.px
    lamp = PointLight((0, 1, 0), 5)
    w.lamps = [PointLight((50 + i, 1, 0), 5) for i in range(9)] + [lamp]
    own = r.lights
    w.draw(r, c, Camera3D((0, 1, 2)))
    assert r.lights is own and w.brightness(r, (0, 1, 1)) > w.brightness(r, (10, 1, 10))
    with pytest.raises(HearthValueError):
        Sprite3D((0, 0, 0), [], {})


def test_starting_inside_the_floor():
    w = World3D([GROUND, block((-1, 0, -1), (1, 0.4, 1), name="slab")])
    m = Mover3D(w)
    assert m.at.y == pytest.approx(0.4, abs=0.01) and m.ground.name == "slab"
    m.at = Vec3(0, 0.2, 0)                                      # and if something comes up underneath
    assert steps(m, 30, forward=5).at.z < -1.5
    assert Mover3D(World3D([block((-9, -9, -9), (9, 9, 9))])).at.y < 0.1                 # nowhere to go


def test_dungeons_start_where_they_should():
    d = build_dungeon(EMBER_CELLAR)
    w = World3D.from_dungeon(d)
    m = Mover3D.at_start(w, d)
    assert m.on_ground and m.yaw == d.start[2] and len(w.lamps) == sum(t.name == "torch" for t in d.things) + 1 > 4   # and the way out
    pictures = []
    for skip in (False, True):
        c = PixelCanvas(80, 40)
        r = Renderer3D(skip_hidden=skip)
        w.draw(r, c, m.camera, [Object3D(cube(0.5), at=(5, 1, 3))])
        pictures.append(r.depth)
        assert (r.shown < 90) if skip else (r.shown > 90)
    assert pictures[0] == pictures[1]


def test_faces_in_the_same_place_dont_flicker():
    red, blue = "#c03020", "#2040c0"
    w = World3D([block((-3, 0, -1), (3, 3, 0), red), block((-1, 0, -0.5), (1, 2, 0), blue)])
    c = PixelCanvas(120, 60)
    seen = set()
    for yaw in range(-20, 21, 5):                                              # the later one shows, from anywhere
        r = Renderer3D(light=None)
        w.draw(r, c, Camera3D((math.sin(math.radians(yaw)) * 6, 1, 6), yaw=-yaw, fov=12))
        seen |= set(c.px)
    assert seen == {blue}
    w = World3D([block((-1, 0, -0.5), (1, 2, 0), blue), block((-3, 0, -1), (3, 3, 0), red)])
    blue_faces = [o for o in w.pieces if blue in o.mesh.colors and any(n.z > 0.9 for n, k in zip(o.mesh.normals, o.mesh.colors) if k == blue)]
    assert not blue_faces                                                       # wholly hidden: not drawn at all


# ------------------------------------------------------------------------------- the gallery
def test_the_gallery(tmp_path):
    scene = WorldScene(mode="quadrant")
    app = App(scene, headless=(110, 32))
    app.step(dt=0.1)
    text = app.screen.front.text()
    assert "yard" in text and "on the street" in text and scene.renderer.drawn > 20
    start = scene.you.at
    for _ in range(8):
        app.feed(Key("up"))
        app.step(dt=0.05)
    assert start.distance(scene.you.at) > 1
    app.feed(Key("space"))
    app.step(dt=0.1)
    assert not scene.you.on_ground and "in the air" in app.screen.front.text()
    for key in ("2", "t", "h", "g", "m", "c", "3", "t", "h", "g"):
        app.feed(Key(key))
        app.step(dt=0.05)
        assert scene.renderer.drawn > 5
    app.feed(Key("1"))
    app.step(dt=0)
    scene.you.at = Vec3(12.5, 6.501, -12)
    app.step(dt=0.1)
    assert scene.chest.clip.name == "open"                                          # you're near it
    App(WorldScene(), headless=(4, 2)).step(dt=0.1)
    path = tmp_path / "mine.txt"
    path.write_text("; name: Mine\n#####\n#@.E#\n#####\n", encoding="utf-8")
    got, title = _scene("world", build_parser().parse_args(["world", str(path)]))
    assert isinstance(got, LevelWalk3D) and title == "world" and got.level.name == "Mine" and got.world.zones


def test_keep_things_come_along():
    w = World3D.from_level(keep(), keep_things())
    names = [t.name for t in keep_things()]
    assert not w.sprites and len(w.actors) == len(w.lamps) == names.count("torch")     # all real 3D now
    assert sum(b.name == "barrel" for b in w.blocks) == names.count("barrel")
    m = steps(Mover3D(w, (10, 0, 1.2), yaw=90), 90, forward=5)
    assert 12 < m.at.x < 12.2                                                        # you bump into a barrel
    flat = World3D.from_level(keep(), keep_things(), props={})
    assert len(flat.sprites) == len(names) and sum(s.glow for s in flat.sprites) == names.count("torch")
