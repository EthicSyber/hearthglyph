"""Places to walk about in true 3D: a :class:`World3D` of solid blocks, and a :class:`Mover3D` who
walks, climbs steps and slopes, jumps and falls in it::

    from hearthglyph.engine.world3d import Mover3D, World3D, block, ramp

    world = World3D([
        block((-10, -1, -10), (10, 0, 10), "#6a6660", flagstones()),       # the ground
        block((2, 0, -4), (6, 2, 0), "#8a7a64"),                           # something to stand on
        ramp((2, 0, 0), (6, 2, 4), "north"),                               # the way up
        block((-6, 3, -4), (-2, 3.3, 4)),                                  # a bridge to walk under
    ])
    you = Mover3D(world, (0, 0, 6))
    renderer = Renderer3D(skip_hidden=True)

    you.walk(forward=4 * dt)                       # slides along walls, climbs steps
    if space:
        you.jump()
    you.update(dt)                                 # gravity
    world.draw(renderer, canvas, you.camera)

Unlike the first-person sectors, one place can be above another, floors can slope and you can
look straight up. The sector levels and text dungeons you have become worlds too, with
:meth:`World3D.from_level` and :meth:`World3D.from_dungeon`.

The axes are :mod:`hearthglyph.engine.math3d`'s: ``x`` east, ``y`` up, ``z`` south. A mover's
``yaw`` is the compass direction it faces, as a sector mover's ``angle``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, NamedTuple, Sequence

from ..errors import HearthValueError
from ..term.mode7 import Texture
from .math3d import Mat4, Vec3, _vec
from .mesh3d import Mesh, box
from .model3d import Actor3D, Model3D
from .props3d import PROPS, Prop
from .render3d import Camera3D, Object3D, PointLight, Renderer3D
from .sky3d import SKIES, Sky
from .spatial import SpatialHash

SKIN = 0.001
"""How close to a surface a body comes to rest."""
STEEP = 0.7
"""Ground whose normal points up less than this (about 45°) is too steep to stand on."""


# ------------------------------------------------------------------------------- blocks
class Block:
    """Something solid: a convex shape (no dents or holes), made from a closed
    :class:`~hearthglyph.engine.mesh3d.Mesh`. Join several for anything else.

    :param mesh: its shape and how it looks
    :param solid: can it be bumped into? (False for grass, banners, beams of light)
    :param visible: is it drawn? (False for an invisible wall)
    :param name: yours, and in every :class:`Touch3D` of it
    """

    def __init__(self, mesh: Mesh, solid: bool = True, visible: bool = True, name: str = "", data: dict | None = None):
        self.mesh, self.solid, self.visible, self.name = mesh, solid, visible, name
        self.data: dict = data if data is not None else {}
        self.planes: list[tuple[float, float, float, float]] = []
        """Its sides as ``(x, y, z, d)``: inside is where ``x·px + y·py + z·pz ≤ d`` for them all."""
        if solid:
            seen = []
            for f, n in zip(mesh.faces, mesh.normals):
                if n == (0, 0, 0):
                    continue
                d = n.dot(mesh.vertices[f[0]])
                if not any(n.dot(m) > 1 - 1e-9 and abs(d - e) < 1e-6 for m, e in seen):
                    seen.append((n, d))
            slack = 1e-6 * (1 + mesh.radius)
            if len(seen) < 4 or any(n.dot(v) > d + slack for n, d in seen for v in mesh.vertices):
                raise HearthValueError("a block must be a closed shape without dents",
                                       hint="make it from several blocks, or give solid=False")
            self.planes = [(*n, d) for n, d in seen]
            lo, hi = mesh.bounds                              # and its box, so bodies slide off slanted corners
            for a in range(3):
                for sign, at in ((1.0, hi[a]), (-1.0, -lo[a])):
                    side = tuple(sign if i == a else 0.0 for i in range(3))
                    if not any(Vec3(*side).dot(n) > 1 - 1e-9 for n, _ in seen):
                        self.planes.append((*side, at))                                    # type: ignore[arg-type]

    def __repr__(self) -> str:
        return f"<Block {self.name or 'unnamed'} {tuple(self.mesh.bounds[0])} to {tuple(self.mesh.bounds[1])}>"


def block(low: Sequence[float], high: Sequence[float], colors: str | Sequence[str] = "#8a8078", texture: Any = None,
          **more: Any) -> Block:
    """A box between two corners (``colors`` and a list of textures go front, back, right, left,
    top, bottom; ``more`` as for :class:`Block`). Textures lie in world units, so blocks side by
    side line up."""
    a, b = _vec(low, "a corner"), _vec(high, "a corner")
    lo, hi = Vec3(*map(min, a, b)), Vec3(*map(max, a, b))
    size = hi - lo
    if min(size) <= 0:
        raise HearthValueError(f"a block needs a size in every direction, not {tuple(size)}")
    m = box(*size, colors).transformed(Mat4.translation(*lo.lerp(hi, 0.5)))
    return Block(m.textured(texture) if texture is not None else m, **more)


_UPHILL = {"north": ((0, 1), (0, 0)), "south": ((0, 0), (0, 1)), "east": ((0, 0), (1, 0)), "west": ((1, 0), (0, 0))}


def ramp(low: Sequence[float], high: Sequence[float], up: str = "north", colors: str | Sequence[str] = "#8a8078",
         texture: Any = None, **more: Any) -> Block:
    """A slope filling the box between two corners, rising towards ``up`` (``"north"``,
    ``"south"``, ``"east"`` or ``"west"``). Steeper than 45° and it can't be walked up."""
    if up not in _UPHILL:
        raise HearthValueError(f"a ramp goes up north, south, east or west, not {up!r}")
    whole = block(low, high, colors).mesh
    (x0, y0, z0), (x1, y1, z1) = whole.bounds
    v = [(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)]
    if up == "north":
        v += [(x0, y1, z0), (x1, y1, z0)]
        faces = [(0, 1, 5, 4), (3, 4, 5, 2), (1, 2, 5), (0, 4, 3), (3, 2, 1, 0)]
    elif up == "south":
        v += [(x0, y1, z1), (x1, y1, z1)]
        faces = [(2, 3, 4, 5), (0, 1, 5, 4), (1, 2, 5), (0, 4, 3), (3, 2, 1, 0)]
    elif up == "east":
        v += [(x1, y1, z1), (x1, y1, z0)]
        faces = [(3, 0, 4, 5), (1, 2, 5, 4), (0, 1, 4), (2, 3, 5), (3, 2, 1, 0)]
    else:
        v += [(x0, y1, z1), (x0, y1, z0)]
        faces = [(1, 2, 5, 4), (0, 4, 5, 3), (0, 1, 4), (2, 3, 5), (3, 2, 1, 0)]
    m = Mesh(v, faces, colors)
    return Block(m.textured(texture) if texture is not None else m, **more)


def stairs(low: Sequence[float], high: Sequence[float], up: str = "north", steps: int = 6,
           colors: str | Sequence[str] = "#8a8078", texture: Any = None, **more: Any) -> list[Block]:
    """Steps filling the box between two corners, rising towards ``up`` (as :func:`ramp`)."""
    if up not in _UPHILL:
        raise HearthValueError(f"stairs go up north, south, east or west, not {up!r}")
    if steps < 1:
        raise HearthValueError(f"stairs need a step or more, not {steps}")
    (x0, y0, z0), (x1, y1, z1) = block(low, high).mesh.bounds
    out = []
    for i in range(steps):
        a, b, top = i / steps, (i + 1) / steps, y0 + (y1 - y0) * (i + 1) / steps
        if up == "north":
            lo, hi = (x0, y0, z1 + (z0 - z1) * b), (x1, top, z1 + (z0 - z1) * a)
        elif up == "south":
            lo, hi = (x0, y0, z0 + (z1 - z0) * a), (x1, top, z0 + (z1 - z0) * b)
        elif up == "east":
            lo, hi = (x0 + (x1 - x0) * a, y0, z0), (x0 + (x1 - x0) * b, top, z1)
        else:
            lo, hi = (x1 + (x0 - x1) * b, y0, z0), (x1 + (x0 - x1) * a, top, z1)
        out.append(block(lo, hi, colors, texture, **more))
    return out


# ------------------------------------------------------------------------------- moving through them
class Touch3D(NamedTuple):
    """What stopped a movement (see :meth:`World3D.trace`)."""
    fraction: float
    """How much of the way it got: 1 if nothing was hit."""
    at: Vec3
    """Where it got to."""
    normal: Vec3
    """Which way the surface it hit faces."""
    block: Block | None
    """What it hit, or None."""
    stuck: bool = False
    """True if it was inside something to begin with."""


@dataclass(eq=False)
class Sprite3D:
    """Pixel art standing in the world, always turned to face you: a creature, a torch, a key.
    ``at`` is its feet; ``frames`` are lists of rows of ``palette`` letters, played at ``fps``;
    it's ``width`` wide and as tall in proportion. ``glow`` ones ignore the light."""
    at: Sequence[float]
    frames: Sequence[Sequence[str]]
    palette: Mapping[str, str]
    width: float = 1.0
    fps: float = 6.0
    glow: bool = False
    visible: bool = True
    name: str = ""
    data: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.frames or not self.frames[0] or self.width <= 0:
            raise HearthValueError("a sprite needs a frame of art and a width")

    @property
    def height(self) -> float:
        """How tall it is."""
        return self.width * len(self.frames[0]) / max(len(r) for r in self.frames[0])

    def object(self, camera: Camera3D, t: float = 0.0, light: float = 1.0) -> Object3D:
        """What to give the renderer: this moment's frame, turned to the camera."""
        rows = self.frames[int(t * self.fps) % len(self.frames)]
        mesh = _sheet(tuple(rows), tuple(sorted(self.palette.items())), self.width)
        x, y, z = self.at
        cx, _, cz = camera.position
        turn = math.degrees(math.atan2(cx - x, cz - z))
        return Object3D(mesh, (x, y, z), (0, turn, 0), glow=True, light=1.0 if self.glow else light, name=self.name)


_NOTHING = Mesh([], [])
_sheets: dict[tuple, Mesh] = {}


def _sheet(rows: tuple[str, ...], palette: tuple, width: float) -> Mesh:
    key = (rows, palette, width)
    m = _sheets.get(key)
    if m is None:
        if len(_sheets) > 500:
            _sheets.clear()
        across = max(len(r) for r in rows)
        t = Texture(rows, dict(palette), scale=width / across)
        h, w = width * len(rows) / across, width / 2
        edge = width * 1e-6                                       # just inside, so no edge wraps round
        uv = [(edge, h - edge), (width - edge, h - edge), (width - edge, edge), (edge, edge)]
        m = _sheets[key] = Mesh([(-w, 0, 0), (w, 0, 0), (w, h, 0), (-w, h, 0)], [(0, 1, 2, 3)], textures=t, uvs=[uv])
    return m


class World3D:
    """Solid blocks, and everything needed to draw them and move among them.

    :param blocks: :class:`Block`\\ s (lists of them too, such as :func:`stairs`)
    :param sprites: :class:`Sprite3D`\\ s standing in it
    :param lamps: :class:`~hearthglyph.engine.render3d.PointLight`\\ s; the ones that matter most to
        what you see are lit
    :param tile: faces are cut into pieces this size, so lamps make pools on them and what's out
        of sight is left out a piece at a time
    :param sky: a :class:`~hearthglyph.engine.sky3d.Sky`, or just its colours from the horizon up
        (None: whatever the canvas was filled with)
    """

    def __init__(self, blocks: Iterable[Block | Iterable[Block]] = (), sprites: Iterable[Sprite3D] = (),
                 lamps: Iterable[PointLight] = (), tile: float = 4.0, sky: "Sky | Sequence[str] | None" = None):
        if not tile > 0:
            raise HearthValueError(f"tile must be more than 0, not {tile}")
        self.tile = tile
        self.blocks: list[Block] = []
        self.sprites = list(sprites)
        self.lamps = list(lamps)
        self.sky = sky
        self.most_lamps = 4
        """How many lamps are lit at once (each one costs time)."""
        self.actors: list[Actor3D] = []
        """Models that move, played by :meth:`update` and drawn with the rest."""
        self._hash = SpatialHash(4.0)
        self._pieces: list[Object3D] | None = None
        self._extra: list[Object3D] = []                          # drawn, but not from blocks
        for b in blocks:
            self.add(b)

    def add(self, what: Block | Iterable[Block]) -> None:
        """Put in another block, or several."""
        if not isinstance(what, Block):
            for b in what:
                self.add(b)
            return
        if what.solid:
            (x0, _, z0), (x1, _, z1) = what.mesh.bounds
            self._hash.insert(len(self.blocks), x0 - 0.1, z0 - 0.1, x1 - x0 + 0.2, z1 - z0 + 0.2)
        self.blocks.append(what)
        self._pieces = None

    def place(self, what: "Prop | Model3D | Mesh", at: Sequence[float] = (0.0, 0.0, 0.0), turn: float = 0.0,
              scale: float = 1.0, solid: bool = True, light: float = 1.0) -> Actor3D | None:
        """Stand something in the world: a :mod:`~hearthglyph.engine.props3d` prop, a model or a
        mesh, ``turn`` degrees round (anticlockwise from above). A prop is solid where it says,
        and lit if it's a lamp; for a model or mesh, add a block of your own if it should be. One
        with clips becomes an actor, playing its first, and is returned; anything else becomes
        part of the place. ``light`` is how much far-off light gets to it."""
        spot, far = Object3D(_NOTHING, at, (0, turn, 0), scale), None
        m = spot.placed()
        if isinstance(what, Prop):
            if solid:
                self.add([Block(s.transformed(m), visible=False, name=what.model.name) for s in what.solid])
            if what.lamp:
                high, reach, strength = what.lamp
                self.lamps.append(PointLight(m.point((0, high, 0)), reach * max(1.0, scale), strength))
            far = None if what.seen is None else what.seen * scale
            what = what.model
        self._pieces = None
        if isinstance(what, Mesh):
            self._extra.append(Object3D(what.transformed(m), light=light))
            return None
        if what.clips:
            actor = Actor3D(what, at, (0, turn, 0), scale, next(iter(what.clips)))
            actor.update((len(self.actors) * 0.37) % 1.0)          # so no two flicker together
            self.actors.append(actor)
            return actor
        for p in what.order:
            self._extra.append(Object3D(p.mesh.transformed(m), smooth=p.smooth, two_sided=p.two_sided, glow=p.glow,
                                        light=light, name=p.name, seen=far))
        return None

    def update(self, dt: float) -> None:
        """Play the actors on by ``dt`` seconds."""
        for a in self.actors:
            a.update(dt)

    def remove(self, what: Block) -> None:
        """Take a block out."""
        self.blocks.remove(what)
        self._hash = SpatialHash(4.0)
        blocks, self.blocks = self.blocks, []
        for b in blocks:
            self.add(b)
        self._pieces = None

    @property
    def bounds(self) -> tuple[Vec3, Vec3]:
        """The corners of the box round all of it."""
        boxes = [b.mesh.bounds for b in self.blocks]
        if not boxes:
            return Vec3(), Vec3()
        return Vec3(*(min(b[0][a] for b in boxes) for a in range(3))), Vec3(*(max(b[1][a] for b in boxes) for a in range(3)))

    # ---------------------------------------------------------------- bumping into it
    def _near(self, a: Vec3, b: Vec3, hx: float, hz: float) -> list[Block]:
        x0, x1, z0, z1 = min(a.x, b.x) - hx, max(a.x, b.x) + hx, min(a.z, b.z) - hz, max(a.z, b.z) + hz
        return [self.blocks[i] for i in self._hash.query(x0, z0, x1 - x0, z1 - z0)]

    def trace(self, start: Sequence[float], end: Sequence[float],
              half: Sequence[float] = (0.0, 0.0, 0.0)) -> Touch3D:
        """Move a box from ``start`` to ``end`` (its middle; it's ``half`` that far to each side)
        and say what it hits first. With no ``half``, it's a line: a shot, or a look."""
        a, b = _vec(start), _vec(end)
        hx, hy, hz = half
        d = b - a
        best, normal, hit = 1.0, Vec3(), None
        length = d.length
        pull = SKIN if hx or hy or hz else 0.0
        ax, ay, az = a
        bx, by, bz = b
        for blk in self._near(a, b, hx, hz):
            enter, leave, side = -1.0, 1.0, None
            inside = True
            for nx, ny, nz, far in blk.planes:
                far += abs(nx) * hx + abs(ny) * hy + abs(nz) * hz
                p = nx * ax + ny * ay + nz * az - far
                q = nx * bx + ny * by + nz * bz - far
                if p >= 0:
                    inside = False
                    if q >= p - 1e-12 or q > 0:
                        break                                     # never crosses this side
                    k = (p - pull) / (p - q)
                    if k > enter:
                        enter, side = k, (nx, ny, nz)
                elif q > 0:
                    leave = min(leave, p / (p - q))
            else:
                if inside:
                    return Touch3D(0.0, a, Vec3(), blk, True)
                if enter < leave and side is not None and enter < best:
                    best, normal, hit = max(0.0, enter), Vec3(*side), blk
        if hit is None:
            return Touch3D(1.0, b, Vec3(), None)
        return Touch3D(best, a + d * best if length else a, normal, hit)

    def ray(self, start: Sequence[float], direction: Sequence[float], reach: float = 100.0) -> Touch3D:
        """What's straight ahead in a ``direction``, up to ``reach`` away: a shot, or what's being
        looked at."""
        a = _vec(start)
        return self.trace(a, a + _vec(direction, "a direction").normalized() * reach)

    def sees(self, a: Sequence[float], b: Sequence[float]) -> bool:
        """Is there a clear line between two points?"""
        return self.trace(a, b).block is None

    # ---------------------------------------------------------------- drawing it
    @property
    def pieces(self) -> list[Object3D]:
        """What's drawn: every block's faces, cut into tiles and gathered by place, without those
        pressed against another block. Worked out when first needed."""
        if self._pieces is None:
            shown = [b for b in self.blocks if b.visible]
            faces = [(b, i) for b in shown for i in range(len(b.mesh.faces))]
            flat: dict[tuple, list[tuple[Block, list[Vec3]]]] = {}
            for b, i in faces:                                    # faces by the plane they're in
                if b.solid:
                    n = b.mesh.normals[i]
                    pts = [b.mesh.vertices[v] for v in b.mesh.faces[i]]
                    flat.setdefault(_plane(n, pts[0]), []).append((b, pts))
            groups: dict[tuple[int, int, int], list] = {}
            for b, i in faces:
                m = b.mesh
                n = m.normals[i]
                pts = [m.vertices[v] for v in m.faces[i]]
                if b.solid and any(o is not b and all(_within(p, cover, -n) for p in pts)
                                   for o, cover in flat.get(_plane(-n, pts[0]), ())):
                    continue                                      # wholly covered by a neighbour
                _cut_into(groups, pts, m.uvs[i], m.colors[i], m.textures[i], self.tile)
            self._pieces = [Object3D(_gather(g)) for g in groups.values()] + self._extra
        return self._pieces

    def draw(self, renderer: Renderer3D, canvas: Any, camera: Camera3D, things: Iterable[Object3D] = (),
             t: float = 0.0) -> int:
        """Draw it, its sprites at ``t`` seconds and any other ``things`` (such as an actor's
        ``objects()``); returns how many triangles it took. Give a renderer with
        ``skip_hidden=True`` and only what can be seen costs much, however big the world is. The
        renderer's own lights are kept, and the nearest lamps added to them."""
        eye = _vec(camera.position)
        own = renderer.lights
        lit = sorted(self.lamps, key=lambda la: eye.distance(la.at) - la.reach)[:self.most_lamps]
        extra = [s.object(camera, t, self.brightness(renderer, _vec(s.at) + (0, s.height / 2, 0)))
                 for s in self.sprites if s.visible]
        renderer.lights = [*own, *lit]
        try:
            n = renderer.draw(canvas, camera, [*self.pieces, *(o for a in self.actors for o in a.objects()), *things, *extra])
        finally:
            renderer.lights = own
        if self.sky:
            if not isinstance(self.sky, Sky):
                self.sky = Sky(tuple(self.sky))
            self.sky.paint(canvas, camera, renderer.depth, t)
        return n

    def brightness(self, renderer: Renderer3D, point: Sequence[float]) -> float:
        """Roughly how light it is at a point, 0 to 1: the ambient light and its lamps' (sprites
        are drawn by this)."""
        p = _vec(point)
        k = renderer.ambient if renderer.light is None else (1 + renderer.ambient) / 2
        for la in self.lamps:
            away = p.distance(la.at)
            if away < la.reach:
                k += la.strength * (1 - away / la.reach) ** 2 * 0.7
        return min(1.0, k)

    # ---------------------------------------------------------------- from what there is already
    @classmethod
    def from_level(cls, level: Any, things: Iterable[Any] = (), tile: float = 4.0,
                   props: "Mapping[str, Callable[[], Prop]] | None" = None) -> "World3D":
        """A world from a first-person :class:`~hearthglyph.engine.sector.Level`, as it stands now:
        its floors, ceilings, walls and steps with their colours, textures and light, and its
        :class:`~hearthglyph.engine.sector.Thing`\\ s: those with a name in ``props``
        (:data:`~hearthglyph.engine.props3d.PROPS` unless you say) as solid 3D props, the rest as
        sprites. (Its doors and lifts stay where they are.)"""
        props = PROPS if props is None else props
        world = cls(tile=tile, sky=SKIES["day"] if any(s.sky for s in level.sectors) else None)
        for si, sec in enumerate(level.sectors):
            ring = [Vec3(x, 0, y) for x, y in level.corners(si)]
            near = [level.sectors[n] for n in level.neighbours(si)]
            under = min([sec.floor] + [n.floor for n in near]) - 0.3
            over = max([sec.ceil] + [n.ceil for n in near]) + 0.3
            groups: dict[tuple[int, int, int], list] = {}
            for poly in _convex(ring):
                world.add(_prism(poly, under, sec.floor, f"floor {si}"))
                pts = [Vec3(p.x, sec.floor, p.z) for p in reversed(poly)]
                _cut_into(groups, pts, [(p.x, p.z) for p in pts], sec.floor_color, sec.floor_texture, tile)
                if not sec.sky:
                    world.add(_prism(poly, sec.ceil, over, f"ceiling {si}"))
                    pts = [Vec3(p.x, sec.ceil, p.z) for p in poly]
                    _cut_into(groups, pts, [(p.x, p.z) for p in pts], sec.ceil_color, sec.ceil_texture, tile)
            for wi in sec.walls:
                w = level.walls[wi]
                (ax, ay), (bx, by) = level.vertices[w.a], level.vertices[w.b]
                long = math.hypot(bx - ax, by - ay)

                def face(low: float, high: float, color: str, top: float) -> None:
                    if high - low > 1e-9:
                        pts = [Vec3(ax, low, ay), Vec3(bx, low, by), Vec3(bx, high, by), Vec3(ax, high, ay)]
                        u0, u1 = w.offset, w.offset + long
                        uv = [(u0, top - low), (u1, top - low), (u1, top - high), (u0, top - high)]
                        _cut_into(groups, pts, uv, color, w.texture, tile)
                if w.portal is None:
                    face(sec.floor, sec.ceil, w.color, sec.ceil)
                    nx, ny = (by - ay) / long * 0.05, -(bx - ax) / long * 0.05         # just outside
                    high = sec.ceil + (30 if sec.sky else 0.3)
                    wall = [Vec3(ax, 0, ay), Vec3(ax + nx, 0, ay + ny), Vec3(bx + nx, 0, by + ny), Vec3(bx, 0, by)]
                    world.add(_prism(wall, under, high, f"wall {wi}"))
                else:
                    other = level.sectors[w.portal]
                    face(sec.floor, min(other.floor, sec.ceil), w.lower or w.color, other.floor)
                    if not (sec.sky and other.sky):
                        face(max(other.ceil, sec.floor), sec.ceil, w.upper or w.color, sec.ceil)
            world._extra += [Object3D(_gather(g), light=sec.light, name=f"sector {si}") for g in groups.values()]
        for th in things:
            s = level.sector_at(th.x, th.y)
            if s is None:
                continue
            if th.name in props and th.visible:
                sec = level.sectors[s]
                prop = props[th.name]()
                size = 1.0
                if th.name in ("tree", "oak", "pine"):            # as big as its picture was
                    size = max(0.6, th.width / 2.6)
                spin = (th.x * 47 + th.y * 91) % 360 if th.name not in ("statue", "torch") else 0.0
                world.place(prop, (th.x, sec.floor + th.z - (0.5 if th.name == "torch" and th.z > 0.5 else 0), th.y), spin, size,
                            light=sec.light)
                continue
            sprite = Sprite3D((th.x, level.sectors[s].floor + th.z, th.y), th.frames or [th.pixels], th.palette, th.width,
                              th.fps, name=th.name, visible=th.visible, data=dict(th.data))
            world.sprites.append(sprite)
            sprite.glow = th.name in ("torch", "beacon", "wisp")
        return world

    @classmethod
    def from_dungeon(cls, dungeon: Any, tile: float = 2.0,
                     props: "Mapping[str, Callable[[], Prop]] | None" = None) -> "World3D":
        """A world from a dungeon drawn as text (:func:`~hearthglyph.engine.dungeon.build_dungeon`),
        with its things and its torches lit. :meth:`Mover3D.at_start` puts you at its start."""
        return cls.from_level(dungeon.level, dungeon.things, tile, props)


def _prism(ring: Sequence[Vec3], low: float, high: float, name: str) -> Block:
    """An unseen solid under a convex outline (clockwise from above)."""
    n = len(ring)
    v = [(p.x, low, p.z) for p in ring] + [(p.x, high, p.z) for p in ring]
    faces: list[Sequence[int]] = [tuple(range(n)), tuple(range(2 * n - 1, n - 1, -1))]
    faces += [((i + 1) % n, i, n + i, n + (i + 1) % n) for i in range(n)]
    return Block(Mesh(v, faces), visible=False, name=name)


def _turn(a: Vec3, b: Vec3, c: Vec3) -> float:
    """> 0 where an outline going clockwise from above turns the right way at ``b``."""
    return (b.x - a.x) * (c.z - b.z) - (b.z - a.z) * (c.x - b.x)


def _convex(ring: list[Vec3]) -> list[list[Vec3]]:
    """A room's outline (clockwise from above) as convex pieces: itself, or triangles."""
    pts = [p for i, p in enumerate(ring) if p.distance(ring[i - 1]) > 1e-9]
    while len(pts) > 3:                                           # corners along a straight wall don't matter
        i = next((i for i in range(len(pts)) if abs(_turn(pts[i - 1], pts[i], pts[(i + 1) % len(pts)])) < 1e-9), None)
        if i is None:
            break
        del pts[i]
    if all(_turn(pts[i - 1], pts[i], pts[(i + 1) % len(pts)]) > 0 for i in range(len(pts))):
        return [pts]
    out = []
    while len(pts) > 3:                                           # clip off ears
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            if _turn(a, b, c) > 1e-12 and not any(
                    _turn(a, b, p) >= 0 and _turn(b, c, p) >= 0 and _turn(c, a, p) >= 0
                    for p in pts if p not in (a, b, c)):
                out.append([a, b, c])
                del pts[i]
                break
        else:
            raise HearthValueError("a room's outline crosses itself")
    return out + [pts]


def _plane(n: Vec3, p: Vec3) -> tuple[float, ...]:
    return (*(round(k, 4) + 0.0 for k in n), round(n.dot(p), 3) + 0.0)


def _within(p: Vec3, ring: Sequence[Vec3], n: Vec3) -> bool:
    """Is ``p`` inside a convex face (corners anticlockwise round ``n``), or on its edge?"""
    return all((b - a).cross(p - a).dot(n) >= -1e-6 for a, b in zip(ring, [*ring[1:], ring[0]]))


def _cut_into(groups: dict, pts: Sequence[Vec3], uv: Sequence | None, color: str, texture: Any, tile: float) -> None:
    """Cut a face along the world's grid of tiles, and put each piece with its neighbours'."""
    pieces = [[(p, uv[i] if uv is not None else (0.0, 0.0)) for i, p in enumerate(pts)]]
    for axis in (0, 1, 2):
        done = []
        for piece in pieces:
            low, high = min(p[axis] for p, _ in piece), max(p[axis] for p, _ in piece)
            for k in range(math.floor(low / tile + 1e-6) + 1, math.ceil(high / tile - 1e-6)):
                below, piece = _split(piece, axis, k * tile)
                if len(below) >= 3:
                    done.append(below)
            if len(piece) >= 3:
                done.append(piece)
        pieces = done
    big = tile * 2                                                # pieces drawn or left out together
    for piece in pieces:
        n = len(piece)
        mid = [sum(p[a] for p, _ in piece) / n for a in range(3)]
        key = tuple(math.floor(m / big) for m in mid)
        groups.setdefault(key, []).append((piece, uv is not None, color, texture))


def _split(piece: list, axis: int, at: float) -> tuple[list, list]:
    below, above = [], []
    for (p, s), (q, t) in zip(piece, [*piece[1:], piece[0]]):
        i, j = p[axis] - at, q[axis] - at
        if i <= 1e-9:
            below.append((p, s))
        if i >= -1e-9:
            above.append((p, s))
        if i * j < 0 and abs(i) > 1e-9 and abs(j) > 1e-9:
            if i > 0:                                             # the same way along the edge from both sides
                k = -j / (i - j)
                cut = q.lerp(p, k), (t[0] + (s[0] - t[0]) * k, t[1] + (s[1] - t[1]) * k)
            else:
                k = -i / (j - i)
                cut = p.lerp(q, k), (s[0] + (t[0] - s[0]) * k, s[1] + (t[1] - s[1]) * k)
            below.append(cut)
            above.append(cut)
    return below, above


def _gather(group: list) -> Mesh:
    index: dict[tuple, int] = {}
    faces, uvs, colors, textures = [], [], [], []
    for piece, mapped, color, texture in group:
        face = []
        uv = []
        for p, t in piece:
            i = index.setdefault((round(p.x, 6), round(p.y, 6), round(p.z, 6)), len(index))
            if i not in face:
                face.append(i)
                uv.append(t)
        if len(face) >= 3:
            faces.append(face)
            uvs.append(uv if mapped else None)
            colors.append(color)
            textures.append(texture)
    return Mesh(list(index), faces, colors or "#000000", textures=textures or None, uvs=uvs or None)


# ------------------------------------------------------------------------------- someone in it
class Mover3D:
    """Someone (or something) with a body in the world: a box ``radius`` to each side and ``height``
    tall. Walls stop them and they slide along; steps up to ``step`` high and slopes up to 45° are
    walked up; they fall when there's nothing underneath.

    :param at: where their feet are
    :param yaw: the compass direction they face (0 north, 90 east)
    :param eye: how high their eyes are, for :attr:`camera`
    """

    def __init__(self, world: World3D, at: Sequence[float] = (0.0, 0.0, 0.0), yaw: float = 0.0, height: float = 1.8,
                 radius: float = 0.3, step: float = 0.6, eye: float = 1.6, fov: float = 75.0, gravity: float = 20.0):
        if not (height > 0 and radius > 0):
            raise HearthValueError("a mover needs a height and a radius of more than 0")
        self.world = world
        self.yaw, self.pitch = float(yaw) % 360, 0.0
        self.height, self.radius, self.step, self.eye, self.fov = height, radius, step, eye, fov
        self.gravity = gravity
        self.vy = 0.0
        """How fast they're rising (or falling, below 0)."""
        self.on_ground = False
        """Are they standing on something?"""
        self.ground: Block | None = None
        """What they're standing on."""
        self.landed = 0.0
        """How fast they were falling when they landed in the last :meth:`update` (0 if they didn't)."""
        self._dip = 0.0                                           # the eyes catch up with steps smoothly
        self.at = _vec(at) + (0, SKIN, 0)
        self._free()
        self._settle()

    @classmethod
    def at_start(cls, world: World3D, dungeon: Any, **more: Any) -> "Mover3D":
        """At the start of the dungeon the world was made from, facing its way."""
        x, y, facing = dungeon.start
        floor = dungeon.level.sectors[dungeon.level.sector_at(x, y)].floor
        return cls(world, (x, floor, y), facing, **more)

    @property
    def half(self) -> tuple[float, float, float]:
        """Half the size of their body, for :meth:`World3D.trace`."""
        return self.radius, self.height / 2, self.radius

    @property
    def middle(self) -> Vec3:
        """The middle of their body."""
        return self.at + (0, self.height / 2, 0)

    @property
    def eyes(self) -> Vec3:
        """Where they see from."""
        return self.at + (0, self.eye - self._dip, 0)

    @property
    def camera(self) -> Camera3D:
        """The camera at their eyes."""
        return Camera3D(self.eyes, self.yaw, self.pitch, fov=self.fov, near=min(0.1, self.radius * 0.5))

    def turn(self, degrees: float) -> None:
        """Turn right by that many degrees."""
        self.yaw = (self.yaw + degrees) % 360

    def look(self, degrees: float) -> None:
        """Look up (or down, below 0), as far as straight up and down."""
        self.pitch = max(-89.0, min(89.0, self.pitch + degrees))

    # ---------------------------------------------------------------- moving
    def _go(self, start: Vec3, by: Sequence[float]) -> Touch3D:
        """Move the body from having its feet at ``start``; the answer's ``at`` is the feet."""
        up = (0, self.height / 2, 0)
        t = self.world.trace(start + up, start + up + by, self.half)
        return t._replace(at=t.at - up)

    def _free(self) -> None:
        """If the body is inside something, bring it up to the nearest clear place above (within its
        own height): a start set a little into the floor, or a lift that rose underfoot."""
        if not self._go(self.at, (0, 0, 0)).stuck:
            return
        for i in range(1, 33):
            at = self.at + (0, self.height * i / 32, 0)
            if not self._go(at, (0, 0, 0)).stuck:
                self.at = self._go(at, (0, -self.height / 32, 0)).at
                return

    def _slide(self, start: Vec3, by: Vec3, walking: bool) -> Vec3:
        """Move, turning along whatever is hit; where the feet end up."""
        at, left, met = start, by, []
        for _ in range(4):
            if left.length < 1e-9:
                break
            t = self._go(at, left)
            if t.stuck:
                break
            at = t.at
            if t.block is None:
                break
            left = left * (1 - t.fraction)
            n = t.normal
            if walking and 0 <= n.y <= STEEP:                     # too steep to be walked up: a wall
                n = Vec3(n.x, 0, n.z).normalized()
            met.append(n)
            for m in met:
                if left.dot(m) < 0:
                    left = left - m * left.dot(m)
            if any(left.dot(m) < -1e-6 for m in met):              # a corner: along the crease, or not at all
                if len(met) != 2:
                    break
                crease = met[0].cross(met[1]).normalized()
                left = crease * crease.dot(left)
                if walking and left.y > 0 and abs(crease.y) > STEEP:
                    break
        return at

    def walk(self, forward: float = 0.0, right: float = 0.0) -> bool:
        """Go that far along the ground, the way they face (or in the air, across it). Returns
        False if something stopped them altogether."""
        a = math.radians(self.yaw)
        return self.move(math.sin(a) * forward + math.cos(a) * right, -math.cos(a) * forward + math.sin(a) * right)

    def move(self, east: float, south: float) -> bool:
        """Go that far in the world's own directions."""
        by = Vec3(east, 0, south)
        if by.length < 1e-12:
            return False
        before = self.at
        flat = self._slide(before, by, True)
        if self.on_ground:
            if (flat - before - by).length > 1e-6:                # something's in the way: try stepping onto it
                up = self._go(before, (0, self.step, 0)).at
                over = self._slide(up, by, True)
                down = self._go(over, (0, before.y - up.y - SKIN, 0))
                gone = (Vec3(over.x, 0, over.z) - (before.x, 0, before.z)).length
                far = (Vec3(flat.x, 0, flat.z) - (before.x, 0, before.z)).length
                if down.block is not None and down.normal.y > STEEP and gone > far + 1e-6:
                    flat = down.at
            under = self._go(flat, (0, -self.step - SKIN, 0))      # and keep to the ground going down
            if under.block is not None and under.normal.y > STEEP and not under.stuck:
                flat = under.at
            self._dip += flat.y - before.y if abs(flat.y - before.y) > 0.05 else 0.0
        self.at = flat
        return (flat - before).length > 1e-6

    def jump(self, speed: float = 7.5) -> bool:
        """Leap up, if they're standing on something: 7.5 clears about 1.4 units. True if they did."""
        if not self.on_ground:
            return False
        self.vy, self.on_ground, self.ground = speed, False, None
        return True

    def update(self, dt: float) -> None:
        """Fall, land and rise."""
        self._dip *= math.exp(-14 * dt)
        self.landed = 0.0
        self._free()
        if self.on_ground:
            self._settle()
            if self.on_ground:
                return
        by = self.vy * dt - self.gravity * dt * dt / 2
        self.vy = max(-60.0, self.vy - self.gravity * dt)
        t = self._go(self.at, (0, by, 0))
        self.at = t.at
        if t.block is None:
            return
        if self.vy > 0:                                           # a ceiling
            if t.normal.y < 0:
                self.vy = 0.0
        elif t.normal.y > STEEP or t.stuck:
            self.landed, self.vy = -self.vy, 0.0
            self.on_ground, self.ground = True, t.block
        else:                                                     # slides off anything steeper
            left = Vec3(0, by * (1 - t.fraction), 0)
            before = self.at
            self.at = self._slide(self.at, left - t.normal * left.dot(t.normal), False)
            if (self.at - before).length < 1e-6 and -self.vy * dt > 1e-3:      # wedged in a crack: that's ground
                self.on_ground, self.ground, self.vy = True, t.block, 0.0

    def _settle(self) -> None:
        """Is there ground right underneath?"""
        t = self._go(self.at, (0, -4 * SKIN, 0))
        self.on_ground = t.block is not None and (t.normal.y > STEEP or t.stuck)
        self.ground = t.block if self.on_ground else None
        if self.on_ground:
            self.vy = 0.0


__all__ = ["World3D", "Block", "block", "ramp", "stairs", "Mover3D", "Sprite3D", "Touch3D", "SKIN", "STEEP"]
