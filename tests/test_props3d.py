"""3D props, the surfaces they wear, the shapes they're made with, and the sky."""
import math

import pytest

from hearthglyph.engine import surfaces
from hearthglyph.engine.math3d import Mat4, Vec3
from hearthglyph.engine.mesh3d import Mesh, cube, lathe, lump
from hearthglyph.engine.model3d import Model3D, Part, load_model
from hearthglyph.engine.props3d import PROPS, barrel, house, oak, statue, torch, tuft
from hearthglyph.engine.render3d import Camera3D, Object3D, Renderer3D
from hearthglyph.engine.sky3d import SKIES, Sky
from hearthglyph.engine.world3d import Mover3D, World3D, block
from hearthglyph.errors import HearthValueError
from hearthglyph.term.pixels import PixelCanvas

GROUND = block((-20, -1, -20), (20, 0, 20), "#336633", name="ground")


def closed(m):
    edges = [(a, b) for f in m.faces for a, b in zip(f, f[1:] + f[:1])]
    return len(set(edges)) == len(edges) and {(b, a) for a, b in edges} == set(edges)


# ------------------------------------------------------------------------------- shapes
def test_lathes_and_lumps():
    pointed = lathe([(0, 0), (1, 1), (0.5, 2), (0, 3)], around=8)
    flat = lathe([(1, 0), (1.5, 1), (1, 2)], around=8, texture=surfaces.staves(), stretch=True)
    for m in (pointed, flat, lump(2, seed=3), lump(1, texture=surfaces.rock())):
        assert closed(m) and all(n.dot(p - m.center) > 0 for n, p in zip(m.normals, m.middles))         # outwards
    assert pointed.bounds[0].y == 0 and pointed.bounds[1].y == 3 and len(flat.faces) == 18
    tall = surfaces.staves().size[1]
    downs = [v for uv in flat.uvs[:16] for _, v in uv]
    assert min(downs) == pytest.approx(0, abs=1e-5) and max(downs) == pytest.approx(tall, abs=1e-5)      # just once
    assert flat.vertices[0].y == 0 and flat.uvs[0][0][1] == max(downs)                                  # right way up
    far = [p.length for p in lump(2, rough=0.3, seed=1).vertices]
    assert 1.4 <= min(far) < 1.9 and 2.1 < max(far) <= 2.6 and lump(seed=1).vertices != lump(seed=2).vertices
    for bad in (lambda: lathe([(1, 0)]), lambda: lathe([(1, 0), (0, 1), (1, 2)]), lambda: lathe([(-1, 0), (1, 1)]),
                lambda: lathe([(0, 0), (0, 1)]), lambda: lump(rough=1)):
        with pytest.raises(HearthValueError):
            bad()


# ------------------------------------------------------------------------------- surfaces
@pytest.mark.parametrize("name", [n for n in surfaces.__all__])
def test_surfaces(name):
    make = getattr(surfaces, name)
    t, again = make(), make()
    assert t.grid == again.grid
    colours = {c for row in t.grid for c in row}
    assert 3 <= len(colours - {None}) <= 62                                   # some depth, and fits in a model file
    assert (None in colours) == (name == "blades")
    assert make(size=2.0).size[0] == pytest.approx(2.0)
    m = Model3D.from_text(Model3D([Part("p", cube(texture=t))]).to_text())
    assert m.parts["p"].mesh.textures[0].grid == t.grid


# ------------------------------------------------------------------------------- props
@pytest.mark.parametrize("name", PROPS)
def test_props(name):
    p = PROPS[name]()
    assert PROPS[name]() is p                                                 # made once
    m = p.model
    lo, hi = m.bounds
    assert -0.75 < lo.y <= 0.02 or name in ("banner", "key", "beacon")
    assert hi.y > 0.2 and m.triangles < 700 and any(t for q in m.parts.values() for t in q.mesh.textures) or name in ("bones", "banner", "key", "beacon")
    w = World3D([GROUND])
    actor = w.place(p, (1, 0, 0), turn=30, scale=1.5)
    assert (actor is not None) == bool(m.clips) and len(w.actors) == bool(m.clips) and len(w.lamps) == (p.lamp is not None)
    w.update(0.1)
    r = Renderer3D()
    c = PixelCanvas(60, 40)
    mid = lo.lerp(hi, 0.5) * 1.5 + (1, 0, 0)
    w.draw(r, c, Camera3D().orbit(mid, 2.5 * lo.distance(hi) * 1.5, 20, 15))
    assert len(set(c.px)) > (3 if name == "beacon" else 6)                  # it only glows
    for s in p.solid:                                                         # what you bump into is about where it looks
        a, b = s.bounds
        assert a.x >= lo.x - 0.2 and b.x <= hi.x + 0.2 and b.y <= hi.y + 0.5


def test_you_bump_into_props_but_walk_through_grass():
    w = World3D([GROUND])
    w.place(barrel(), (0, 0, -3))
    w.place(tuft(), (5, 0, -3))
    w.place(cube(1, "#ff0000"), (9, 0.5, -3))                                    # a plain mesh isn't solid by itself
    ends = []
    for x in (0, 5, 9):
        m = Mover3D(w, (x, 0, 0))
        for _ in range(60):
            m.walk(0.1)
            m.update(1 / 60)
        ends.append(m.at.z)
    assert -2.4 < ends[0] < -2.2 and ends[1] < -5.5 and ends[2] < -5.5
    top = Mover3D(w, (0, 3, -3))                                                # and you can stand on it
    for _ in range(90):
        top.update(1 / 60)
    assert top.on_ground and top.at.y == pytest.approx(1, abs=0.01) and top.ground.name == "barrel"


def test_placing_turns_scales_and_dims():
    w = World3D([GROUND])
    w.place(house(4, 4, 1), (10, 0, 0), turn=90, scale=2)
    solid = [b for b in w.blocks if b.name == "house"][0]
    assert solid.mesh.center.distance((10, 2.6, 0)) < 0.01 and solid.mesh.bounds[1].x == pytest.approx(14.16, abs=0.01)
    w.place(oak(), (0, 0, 0), light=0.4, solid=False)
    assert {p.light for p in w.pieces if p.name == "crown"} == {0.4} and not any(b.name == "oak" for b in w.blocks)
    lamp = World3D()
    lamp.place(torch(), (1, 2, 3))
    assert lamp.lamps[0].at.distance((1, 2.8, 3)) < 1e-9
    golem = lamp.place(load_model("golem"), (0, 0, 0))
    assert golem.clip.name == "idle" and len(lamp.actors) == 2
    assert lamp.place(statue()) is None


def test_small_things_go_when_far_off():
    w = World3D()
    w.place(tuft(), (0, 0, 0))
    r = Renderer3D()
    for far, shown in ((10, 1), (30, 0)):
        w.draw(r, PixelCanvas(60, 40), Camera3D((0, 0.5, far)))
        assert r.shown == shown
    r.draw(PixelCanvas(60, 40), Camera3D((0, 0, 9)), [Object3D(cube(), seen=5)])
    assert r.shown == 0


# ------------------------------------------------------------------------------- the sky
def test_the_sky_goes_behind_everything():
    w = World3D([GROUND], sky=Sky(("#0000ff",)))
    c = PixelCanvas(100, 40)
    r = Renderer3D(light=None)
    w.draw(r, c, Camera3D((0, 1.6, 0)))
    for y in range(40):
        for x in range(100):
            assert (c.get(x, y) == "#0000ff") == (r.distance_at(x, y) is None)


def test_the_sun_is_where_it_says():
    sky = Sky(("#000000",), sun=(1, 1, 0), sun_color="#ffffff", halo=0)
    for yaw, pitch, seen in ((90, 45, True), (270, 45, False), (0, 90, False), (90, 0, False)):
        for size in (60, 120):
            c = PixelCanvas(size, 40)
            sky.paint(c, Camera3D((0, 0, 0), yaw, pitch, fov=40))
            assert (c.get(size // 2, 20) == "#ffffff") == seen
            if seen:                                                          # as wide as it says, near enough
                wide = sum(p == "#ffffff" for p in c.px[20 * size:21 * size]) / size
                assert wide == pytest.approx(math.tan(math.radians(3.5)) / math.tan(math.radians(20)), abs=0.04)


def test_clouds_cover_what_they_should_and_drift():
    def look(clouds, t=0.0, seed=1):
        c = PixelCanvas(70, 70)
        Sky(("#0000ff",), clouds=clouds, cloud_color="#ffffff", seed=seed).paint(c, Camera3D((0, 0, 0), pitch=89.9, fov=150), t=t)
        return c.px
    shares = [sum(p != "#0000ff" for p in look(k)) / 4900 for k in (0, 0.3, 0.7, 1)]
    assert shares[0] == 0 and shares[1] == pytest.approx(0.3, abs=0.15) and shares[2] == pytest.approx(0.7, abs=0.15) and shares[3] > 0.9
    assert look(0.4) == look(0.4) != look(0.4, t=9) and look(0.4) != look(0.4, seed=2)


def test_skies():
    for name, sky in SKIES.items():
        c = PixelCanvas(80, 40)
        sky.paint(c, Camera3D((0, 0, 0), 200, 30))
        assert None not in c.px and len(set(c.px)) > 8, name
    night = [PixelCanvas(80, 40) for _ in range(2)]
    Sky(("#000000",), stars=300).paint(night[0], Camera3D((0, 0, 0), 0, 40))
    assert 10 < sum(p != "#000000" for p in night[0].px) < 200
    behind = [1.0] * 3200                                                      # nothing shows through what's drawn
    Sky(("#000000",), stars=300, clouds=0.5, sun=(0, 1, -1)).paint(night[1], Camera3D((0, 0, 0), 0, 40), behind)
    assert set(night[1].px) == {None}
    Sky().paint(PixelCanvas(0, 0), Camera3D())
    for bad in (lambda: Sky(()), lambda: Sky(clouds=2), lambda: Sky(sun=(1, 2))):
        with pytest.raises(HearthValueError):
            bad()


def test_joined_props_can_be_one_mesh():
    m = oak(2).model.mesh().transformed(Mat4.translation(1, 0, 0))
    assert isinstance(m, Mesh) and m.triangles == oak(2).model.triangles and m.center.distance(Vec3(1, 2, 0)) < 1
