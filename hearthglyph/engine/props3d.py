"""Things to put in a 3D world: barrels, trees, statues, torches, houses. Each is a
:class:`Prop`, a model and the solid shape you bump into::

    from hearthglyph.engine.props3d import barrel, house, oak

    world.place(barrel(), (3, 0, 2))
    world.place(oak(seed=4), (-6, 0, -8), scale=1.3)
    world.place(house(), (8, 0, -10), turn=90)

:data:`PROPS` has them all by name. :meth:`~hearthglyph.engine.world3d.World3D.from_level` uses it
to stand real barrels and trees where a first-person level has flat pictures of them. They stand
on ``y = 0`` and face south (``+z``). Asking twice for the same one gives the same one, so a wood
of a hundred trees holds only as many as it has kinds.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Sequence

from .math3d import Mat4
from .mesh3d import Mesh, box, cylinder, lathe, lump, octahedron, sphere, torus
from .model3d import Clip3D, Key3D, Model3D, Part
from .sector import planks
from .surfaces import (bark, blades, flame, iron, leaves, needles, panelled, plaster, rock, roof_tiles, staves, stonework,
                       timbered, window)


@dataclass(frozen=True, eq=False)
class Prop:
    """A thing to place: its ``model``, the convex meshes you bump into (``solid``, in the model's
    space; none to walk through it) and a ``lamp`` it gives off, ``(height, reach, strength)``.
    A model with clips plays its first."""
    model: Model3D
    solid: tuple[Mesh, ...] = ()
    lamp: tuple[float, float, float] | None = None
    seen: float | None = None
    """How far off it's still drawn from (None: any distance)."""
    lamps: tuple[tuple[float, float, float, float, float], ...] = ()
    """More lamps, anywhere in it: ``(x, y, z, reach, strength)``."""
    use: str = ""
    """A clip it plays only when it's used, and plays back when it's used again (a chest's
    ``"open"``)."""
    auto: bool = False
    """With ``use``: it does so by itself as someone comes near, and goes back when they leave."""
    moving: tuple[tuple[str, Mesh], ...] = ()
    """With ``use``: more to bump into, each with the name of the part it moves with."""


def _at(m: Mesh, x: float = 0.0, y: float = 0.0, z: float = 0.0, turn: float = 0.0, lean: float = 0.0,
        roll: float = 0.0) -> Mesh:
    return m.transformed(Mat4.translation(x, y, z) @ Mat4.rotation_y(turn) @ Mat4.rotation_x(lean) @ Mat4.rotation_z(roll))


def _post(radius: float, height: float) -> Mesh:
    """An upright solid, eight-sided."""
    return _at(cylinder(radius, height, around=8), y=height / 2)


def _still(name: str, *parts: Part, solid: Sequence[Mesh] = (), lamp: Any = None, clips: Sequence[Clip3D] = (),
           seen: float | None = None) -> Prop:
    return Prop(Model3D(parts, clips, name), tuple(solid), lamp, seen)


@lru_cache(maxsize=64)
def barrel(color: str = "#8a5e36") -> Prop:
    """Staves bulging in the middle, held by iron hoops."""
    side = lathe([(0.34, 0), (0.42, 0.25), (0.45, 0.5), (0.42, 0.75), (0.34, 1.0)], color, 14, staves(color, size=1.0), stretch=True)
    lid = _at(cylinder(0.3, 0.03, color, 14, texture=planks(size=0.8)), y=0.985)
    return _still("barrel", Part("barrel", side, smooth=True), Part("lid", lid), solid=[_post(0.42, 1.0)])


@lru_cache(maxsize=64)
def crate(size: float = 1.0, color: str = "#8a6a44") -> Prop:
    """Boards in a frame."""
    k, b = size, size * 0.09
    parts = [_at(box(k * 0.94, k * 0.94, k * 0.94, color, planks(size=k)), y=k / 2)]
    frame = "#6a4e30"
    for x in (-1, 1):
        for z in (-1, 1):
            parts.append(_at(box(b, k, b, frame), x * (k - b) / 2, k / 2, z * (k - b) / 2))
            parts.append(_at(box(b, b, k - 2 * b, frame), x * (k - b) / 2, k / 2 + z * (k - b) / 2, 0))
            parts.append(_at(box(k - 2 * b, b, b, frame), 0, k / 2 + z * (k - b) / 2, x * (k - b) / 2))
    return _still("crate", Part("crate", Mesh.join(parts)), solid=[_at(box(k, k, k), y=k / 2)])


@lru_cache(maxsize=64)
def pot(color: str = "#b06a42") -> Prop:
    """A clay jar."""
    m = lathe([(0.16, 0), (0.3, 0.2), (0.34, 0.4), (0.26, 0.6), (0.15, 0.7), (0.2, 0.78)], color, 12, plaster(color, 0.8))
    return _still("pot", Part("pot", m, smooth=True), solid=[_post(0.3, 0.78)])


@lru_cache(maxsize=64)
def statue(color: str = "#9a958a") -> Prop:
    """A robed figure leaning on a sword, on a plinth."""
    stone, smooth = rock(color, 1.6), plaster(color, 1.6)
    plinth = Mesh.join([_at(box(1.0, 0.25, 1.0, color, stone), y=0.125), _at(box(0.8, 0.35, 0.8, color, stone), y=0.425),
                        _at(box(0.92, 0.12, 0.92, color, stone), y=0.66)])
    robe = lathe([(0.34, 0), (0.29, 0.3), (0.23, 0.75), (0.26, 1.0), (0.29, 1.15), (0.13, 1.28), (0.08, 1.34)], color, 12, smooth)
    robe = _at(robe.transformed(Mat4.scaling(1, 1, 0.8)), y=0.72)
    head = Mesh.join([_at(lathe([(0, -0.19), (0.12, -0.1), (0.15, 0.02), (0.12, 0.14), (0, 0.2)], color, 10, smooth), y=2.18),
                      _at(cylinder(0.19, 0.3, color, 10, top=0.02, texture=smooth), 0, 2.3, -0.02)])
    arms = []
    for x in (-1, 1):
        arms.append(_at(cylinder(0.09, 0.45, color, 8, top=0.08, texture=smooth), x * 0.28, 1.68, 0.05, roll=x * 14))
        arms.append(_at(cylinder(0.075, 0.42, color, 8, texture=smooth), x * 0.17, 1.44, 0.2, turn=-x * 50, lean=70))
    sword = Mesh.join([_at(box(0.09, 0.85, 0.03, "#b8b4a8"), 0, 1.12, 0.36), _at(box(0.32, 0.06, 0.07, "#8a867a"), 0, 1.55, 0.36),
                       _at(box(0.06, 0.2, 0.06, "#8a867a"), 0, 1.68, 0.36)])
    return _still("statue", Part("plinth", plinth), Part("figure", Mesh.join([robe, head, *arms]), smooth=True),
                  Part("sword", sword), solid=[_at(box(1.0, 0.72, 1.0), y=0.36), _at(_post(0.4, 1.75), y=0.72)])


@lru_cache(maxsize=64)
def oak(seed: int = 0, color: str = "#4a7a30") -> Prop:
    """A round-topped tree; each ``seed`` is a different one."""
    from .sector import _noise
    tall = 1.7 + 0.5 * _noise(seed, 1, 3)
    trunk = [_at(lathe([(0.3, 0), (0.2, 0.25), (0.16, tall)], "#6a4e36", 8, bark()))]
    crown = [_at(lump(1.05, color, 0.22, seed * 3 + 1, 9, 6, leaves(color)), 0, tall + 0.65, 0)]
    for i in range(3):
        a = i * 2.1 + _noise(seed, i, 5) * 1.2
        x, z = math.sin(a), math.cos(a)
        r = 0.55 + 0.25 * _noise(seed, i, 6)
        y = tall + 0.1 + 0.5 * _noise(seed, i, 7)
        crown.append(_at(lump(r, color, 0.25, seed * 3 + i + 2, 7, 4, leaves(color)), x * 0.8, y, z * 0.8))
        trunk.append(_at(cylinder(0.07, 0.9, "#6a4e36", 5, top=0.04, texture=bark()), x * 0.28, tall - 0.15, z * 0.28,
                         turn=math.degrees(a), lean=42))
    return _still("oak", Part("trunk", Mesh.join(trunk), smooth=True), Part("crown", Mesh.join(crown), smooth=True),
                  solid=[_post(0.25, tall + 1)])


@lru_cache(maxsize=64)
def pine(seed: int = 0, color: str = "#2e5a38") -> Prop:
    """A fir in four tiers."""
    from .sector import _noise
    k = 0.9 + 0.35 * _noise(seed, 2, 3)
    skin = needles(color)
    tiers = [_at(cylinder(r * k, h * k, color, 9, top=t * k, texture=skin), 0, y * k, 0, turn=20 * i + seed * 13)
             for i, (r, t, h, y) in enumerate(((1.0, 0.3, 0.9, 1.05), (0.82, 0.22, 0.85, 1.65), (0.62, 0.14, 0.8, 2.25),
                                               (0.42, 0, 0.95, 2.9)))]
    return _still("pine", Part("trunk", _at(cylinder(0.14, 0.9, "#5a4430", 7, texture=bark("#5a4430")), y=0.45), smooth=True),
                  Part("tiers", Mesh.join(tiers), smooth=True), solid=[_post(0.25, 2.5)])


@lru_cache(maxsize=64)
def bush(seed: int = 0, color: str = "#4f7f36", berries: str | None = None) -> Prop:
    """A low bush, with ``berries`` of a colour if you like."""
    skin = leaves(color, 1.2)
    parts = [_at(lump(0.5, color, 0.25, seed, 9, 6, skin), 0, 0.36, 0), _at(lump(0.36, color, 0.25, seed + 5, 8, 5, skin), 0.4, 0.26, 0.1),
             _at(lump(0.33, color, 0.25, seed + 9, 8, 5, skin), -0.36, 0.24, 0.16)]
    more = []
    if berries:
        spots = [(math.sin(i * 2.4 + seed) * 0.4, 0.3 + 0.11 * (i % 4), math.cos(i * 2.4 + seed) * 0.44) for i in range(9)]
        more = [Part("berries", Mesh.join(_at(octahedron(0.06, berries), *p) for p in spots))]
    return _still("bush", Part("leaves", Mesh.join(parts), smooth=True), *more)


@lru_cache(maxsize=64)
def tuft(seed: int = 0, color: str = "#5a9a3a", flowers: tuple[str, ...] = ()) -> Prop:
    """Long grass, or flowers with ``flowers=("#e0c040", "#d05080")``: walk through it."""
    t = blades(color, flowers, 1.0, seed + 12)
    w, h = 0.5, t.size[1]
    e = 1e-6
    uv = [(e, h - e), (1 - e, h - e), (1 - e, e), (e, e)]
    sheets = [_at(Mesh([(-w, 0, 0), (w, 0, 0), (w, h, 0), (-w, h, 0)], [(0, 1, 2, 3)], color, textures=t, uvs=[uv]), turn=a + seed * 29)
              for a in (0, 60, 120)]
    return _still("tuft", Part("blades", Mesh.join(sheets), two_sided=True), seen=16.0)


@lru_cache(maxsize=64)
def boulder(seed: int = 0, color: str = "#7a7068") -> Prop:
    """A rock, half in the ground."""
    m = lump(0.7, color, 0.3, seed, 9, 6, rock(color, 1.4)).transformed(Mat4.translation(0, 0.3, 0) @ Mat4.scaling(1.15, 0.8, 1))
    return _still("boulder", Part("rock", m), solid=[_post(0.62, 0.8)])


@lru_cache(maxsize=64)
def bones(color: str = "#d8d0b8") -> Prop:
    """What's left of someone."""
    skull = Mesh.join([_at(sphere(0.15, color, 8, 6), 0.3, 0.14, 0.1), _at(box(0.16, 0.08, 0.12, color), 0.3, 0.05, 0.2),
                       _at(box(0.05, 0.05, 0.03, "#2a2420"), 0.25, 0.15, 0.235), _at(box(0.05, 0.05, 0.03, "#2a2420"), 0.35, 0.15, 0.235)])
    ribs = [_at(cylinder(0.025, 0.5 - abs(i) * 0.06, color, 5), -0.05 + i * 0.09, 0.1, -0.05, turn=8 * i, lean=90) for i in range(-2, 3)]
    spine = _at(cylinder(0.035, 0.6, color, 5), -0.05, 0.13, -0.05, turn=90, lean=90)
    legs = [_at(cylinder(0.035, 0.55, color, 5), -0.55, 0.04, z, turn=80 + z * 60, lean=90) for z in (-0.15, 0.12)]
    return _still("bones", Part("bones", Mesh.join([skull, *ribs, spine, *legs]), smooth=True))


def _flame(x: float, y: float, z: float, k: float = 1.0) -> tuple[list[Part], Clip3D]:
    """A flickering flame: two tongues of it turning against each other."""
    parts, tracks = [], {}
    skin = flame()
    for i, (r, h) in enumerate(((0.13, 0.44), (0.1, 0.36))):
        m = lathe([(r * 0.6 * k, 0), (r * k, h * 0.28 * k), (r * 0.6 * k, h * 0.6 * k), (0, h * k)], "#ffa030", 7, skin, stretch=True)
        name = f"flame{i + 1}"
        at = (x + 0.05 * i * k, y, z - 0.03 * i * k)
        parts.append(Part(name, _at(m, *at), at, glow=True))
        s = 1 - 2 * i
        tracks[name] = [Key3D(0), Key3D(0.13 + i * 0.05, (0, s * 80, 7 * s), scale=(0.92, 1.18, 0.92)),
                        Key3D(0.3, (0, s * 180, -6 * s), scale=(1.08, 0.86, 1.08)), Key3D(0.45 + i * 0.04, (0, s * 270, 4), scale=(0.95, 1.12, 0.95)),
                        Key3D(0.6, (0, s * 360, 0))]
    return parts, Clip3D("burn", 0.6, tracks, loop=True)


@lru_cache(maxsize=64)
def torch() -> Prop:
    """A burning torch in an iron cup, about 0.9 tall: it lights what's near."""
    stick = _at(cylinder(0.045, 0.5, "#6a4a2e", 6, top=0.055, texture=bark("#6a4a2e", 0.5)), y=0.25)
    cup = _at(lathe([(0.05, 0), (0.12, 0.1), (0.13, 0.17)], "#55555e", 8, iron(size=0.4)), y=0.42)
    flames, burn = _flame(0, 0.52, 0)
    return _still("torch", Part("stick", Mesh.join([stick, cup]), smooth=True), *flames, lamp=(0.8, 6.0, 0.9), clips=[burn])


@lru_cache(maxsize=64)
def lamp_post(color: str = "#4a4e58") -> Prop:
    """An iron post with a lantern on it."""
    metal = iron(color, 0.6)
    post = Mesh.join([_at(box(0.4, 0.15, 0.4, color, metal), y=0.075),
                      lathe([(0.13, 0.1), (0.07, 0.35), (0.05, 1.2), (0.05, 2.3), (0.14, 2.42)], color, 8, metal),
                      _at(cylinder(0.27, 0.22, color, 6, top=0.03, texture=metal), y=3.0)])
    bars = [_at(box(0.03, 0.45, 0.03, color), 0.17 * math.sin(a), 2.65, 0.17 * math.cos(a)) for a in (0.5, 1.6, 2.6, 3.7, 4.7, 5.8)]
    light = _at(cylinder(0.13, 0.42, "#ffd880", 6), y=2.65)
    return _still("lamp_post", Part("post", Mesh.join([post, *bars])), Part("light", light, glow=True), solid=[_post(0.16, 3.1)],
                  lamp=(2.65, 8.0, 1.1))


@lru_cache(maxsize=64)
def well(color: str = "#8a8478") -> Prop:
    """A stone well with a little roof and a bucket."""
    stone = stonework(size=1.6)
    ring = lathe([(0.75, 0), (0.75, 0.8), (0.55, 0.8), (0.55, 0.5)], color, 12, stone)
    water = _at(cylinder(0.56, 0.02, "#2a5a8a", 12), y=0.51)
    wood = planks(size=0.8)
    posts = [_at(box(0.12, 1.5, 0.12, "#6a4a2e", wood), x * 0.68, 1.45, 0) for x in (-1, 1)]
    beam = _at(cylinder(0.06, 1.3, "#6a4a2e", 7, texture=wood), y=1.75, roll=90)
    rope = _at(cylinder(0.02, 0.5, "#c8b080", 4), y=1.5)
    bucket = _at(cylinder(0.13, 0.24, "#8a5e36", 8, top=0.16, texture=staves(size=0.8)), y=1.15)
    roof = _gable(1.9, 1.3, 0.55, 2.15, roof_tiles())
    return _still("well", Part("ring", Mesh.join([ring, water])), Part("frame", Mesh.join([*posts, beam, rope, bucket])),
                  Part("roof", roof), solid=[_post(0.8, 0.8)])


def _gable(width: float, depth: float, rise: float, y: float, skin: Any, color: str = "#a0482e", thick: float = 0.1,
           ends: Any = None) -> Mesh:
    """A pitched roof, its ridge running along ``x``: two slabs of tiles, the gaps filled by ``ends``."""
    w, d = width / 2, depth / 2
    long = math.hypot(d, rise)
    out = []
    for s in (1, -1):
        v = [(-w, y, s * d), (w, y, s * d), (w, y + rise, 0), (-w, y + rise, 0),
             (-w, y - thick, s * d), (w, y - thick, s * d), (w, y + rise - thick, 0), (-w, y + rise - thick, 0)]
        f = [(0, 1, 2, 3), (7, 6, 5, 4), (4, 5, 1, 0), (1, 5, 6, 2), (4, 0, 3, 7)]
        uv = [[(0, long), (width, long), (width, 0), (0, 0)], *[None] * 4]
        if s < 0:
            f = [q[::-1] for q in f]
            uv[0] = uv[0][::-1]
        out.append(Mesh(v, f, [color, "#5a3e28", "#5a3e28", "#5a3e28", "#5a3e28"], textures=[skin, None, None, None, None], uvs=uv))
    return Mesh.join(out)


@lru_cache(maxsize=64)
def house(width: float = 6.0, depth: float = 5.0, floors: int = 2, seed: int = 0, lit: bool = False) -> Prop:
    """A timbered house on stone footings, with a tiled roof, windows, a door and a chimney.
    ``lit`` puts lamps behind the windows. The door doesn't open: it's to look at."""
    w, d, storey = width / 2, depth / 2, 2.6
    top = storey * floors
    wall = ("#d8ccb0", "#d0b890", "#c8d0c0")[seed % 3]
    tiles = roof_tiles(("#a0482e", "#7a4a3a", "#5a6070")[seed % 3])
    beams, stones = timbered(wall, size=storey), stonework(size=2.4)
    low = [stones] * 4 + [None, None]
    parts = [_at(box(width, 0.5, depth, "#8a8478", low), y=0.25),
             _at(box(width - 0.12, storey - 0.5, depth - 0.12, wall, plaster(wall)), y=0.5 + (storey - 0.5) / 2)]
    for k in range(1, floors):
        parts.append(_at(box(width + 0.3, 0.16, depth + 0.3, "#5a3e28", planks(size=1.6)), y=storey * k))
        parts.append(_at(box(width + 0.16, storey - 0.08, depth + 0.16, wall, beams), y=storey * (k + 0.5) + 0.04))
    rise = depth * 0.42
    end = w + 0.08
    gables = Mesh([(end, top, d), (end, top, -d), (end, top + rise, 0), (-end, top, -d), (-end, top, d), (-end, top + rise, 0)],
                  [(0, 1, 2), (3, 4, 5)], wall, textures=beams)
    roof = Mesh.join([_gable(width + 0.7, depth + 0.9, rise * (depth + 0.9) / depth, top - 0.05, tiles), gables])
    chimney = Mesh.join([_at(box(0.6, rise + 1.2, 0.6, "#8a8478", stonework(size=1.4)), w * 0.55, top + (rise + 1.2) / 2, -d * 0.4),
                         _at(box(0.76, 0.14, 0.76, "#5a564e"), w * 0.55, top + rise + 1.2, -d * 0.4)])
    door = Mesh.join([_at(box(1.0, 1.95, 0.08, "#6a4a2e", panelled()).textured([panelled()] * 2 + [None] * 4, _once(1.0, 1.95, 1.0, 2.0)),
                          -w * 0.35, 0.98, d + 0.03), _at(box(1.24, 0.14, 0.3, "#8a8478"), -w * 0.35, 0.07, d + 0.18),
                      _at(box(1.2, 0.14, 0.16, "#5a3e28"), -w * 0.35, 2.02, d + 0.03)])
    glass = window(glass="#ffc860" if lit else "#8ab0c8")
    panes = []
    size = 0.9
    pane = box(size, size, 0.08, "#5a3e28").textured([glass] * 2 + [None] * 4, _once(size, size, 1.0, 1.0))
    for k in range(floors):
        out = d + (0.1 if k else -0.04)
        side = w + (0.1 if k else -0.04)
        y = storey * k + 1.55
        across = [w * 0.45] + ([-w * 0.35] if k else [])
        for x in across:
            panes += [_at(pane, x, y, out), _at(pane, -x, y, -out, turn=180)]
        panes += [_at(pane, side, y, 0, turn=90), _at(pane, -side, y, 0, turn=-90)]
    solid = [_at(box(width + 0.16, top, depth + 0.16), y=top / 2),
             Mesh([(-w, top, d), (w, top, d), (w, top, -d), (-w, top, -d), (-w, top + rise, 0), (w, top + rise, 0)],
                  [(0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4), (3, 2, 1, 0)])]
    return _still("house", Part("walls", Mesh.join(parts)), Part("roof", Mesh.join([roof, chimney])), Part("door", door),
                  Part("windows", Mesh.join(panes), glow=lit), solid=solid, lamp=(1.6, 6.0, 0.5) if lit else None)


def _once(width: float, height: float, across: float, down: float) -> list:
    """Places for a texture ``across`` × ``down`` units big to go once over a box's front and back."""
    e = 1e-6
    uv = [(e, down - e), (across - e, down - e), (across - e, e), (e, e)]
    return [uv, uv, None, None, None, None]


@lru_cache(maxsize=64)
def fence(length: float = 3.0, color: str = "#7a5a3a") -> Prop:
    """Posts and rails, along ``x``."""
    wood = planks(size=0.8)
    n = max(2, round(length / 1.5) + 1)
    parts = [_at(box(0.12, 1.1, 0.12, color, wood), -length / 2 + i * length / (n - 1), 0.55, 0) for i in range(n)]
    parts += [_at(box(length, 0.12, 0.06, color, wood), 0, y, 0) for y in (0.45, 0.85)]
    return _still("fence", Part("fence", Mesh.join(parts)), solid=[_at(box(length, 1.1, 0.12), y=0.55)])


@lru_cache(maxsize=64)
def banner(color: str = "#a02a2a", trim: str = "#e0b040") -> Prop:
    """A cloth hanging from a pole, stirring in the wind."""
    pole = _at(cylinder(0.04, 1.0, "#6a4a2e", 6), y=2.4, roll=90)
    parts, tracks = [Part("pole", pole)], {}
    before = "pole"
    for i in range(3):
        y = 2.38 - i * 0.55
        cloth = [_at(box(0.8, 0.56, 0.03, color), y=y - 0.27)] + [_at(box(0.06, 0.56, 0.035, trim), x * 0.33, y - 0.27, 0) for x in (-1, 1)]
        if i == 1:
            cloth.append(_at(octahedron(0.2, trim).transformed(Mat4.scaling(1, 1, 0.25)), y=y - 0.25))
        name = f"cloth{i + 1}"
        parts.append(Part(name, Mesh.join(cloth), (0, y, 0), before))
        tracks[name] = [Key3D(k * 0.8, (4 * math.sin(k * math.pi / 2 - i), 0, 0)) for k in range(4)]
        before = name
    return _still("banner", *parts, clips=[Clip3D("stir", 3.2, tracks, loop=True, smooth=True)])


@lru_cache(maxsize=64)
def key(color: str = "#e8b840") -> Prop:
    """A key turning in the air, to be picked up."""
    ring = _at(torus(0.12, 0.035, color, 10, 5), y=1.05, lean=90)
    bar = [_at(cylinder(0.03, 0.42, color, 6), y=0.72), _at(box(0.14, 0.05, 0.05, color), 0.07, 0.55),
           _at(box(0.1, 0.05, 0.05, color), 0.05, 0.65)]
    spin = Clip3D("spin", 2.4, {"key": [Key3D(0, move=(0, -0.04, 0)), Key3D(1.2, (0, 180, 0), (0, 0.06, 0)), Key3D(2.4, (0, 360, 0), (0, -0.04, 0))]}, loop=True)
    return _still("key", Part("key", Mesh.join([ring, *bar]), (0, 0.8, 0), smooth=True), clips=[spin])


@lru_cache(maxsize=64)
def beacon(color: str = "#ffd040") -> Prop:
    """Rings of light rising from the ground: the way out."""
    parts, tracks = [], {}
    for i in range(3):
        name = f"ring{i + 1}"
        parts.append(Part(name, _at(torus(0.7, 0.04, color, 16, 4), y=0.1), (0, 0.1, 0), glow=True))
        keys = [Key3D(0, move=(0, i * 0.6, 0), scale=1 - i * 0.2), Key3D(1.8 - i * 0.6, move=(0, 1.8, 0), scale=0.4)]
        if i:
            keys += [Key3D(1.801 - i * 0.6, scale=1.0), Key3D(1.8, move=(0, i * 0.6, 0), scale=1 - i * 0.2)]
        tracks[name] = keys
    return _still("beacon", *parts, lamp=(0.8, 5.0, 0.8), clips=[Clip3D("rise", 1.8, tracks, loop=True)])


#: Every prop by name: a function that makes one.
PROPS: dict[str, Callable[[], Prop]] = {
    "barrel": barrel, "crate": crate, "pot": pot, "statue": statue, "oak": oak, "tree": oak, "pine": pine, "bush": bush,
    "tuft": tuft, "boulder": boulder, "bones": bones, "torch": torch, "lamp_post": lamp_post, "well": well, "house": house,
    "fence": fence, "banner": banner,
    "key": key, "beacon": beacon}

__all__ = ["Prop", "PROPS", "barrel", "crate", "pot", "statue", "oak", "pine", "bush", "tuft", "boulder", "bones", "torch",
           "lamp_post", "well", "house", "fence", "banner", "key", "beacon"]
