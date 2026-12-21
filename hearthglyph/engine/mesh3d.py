"""Shapes for the 3D renderer: a :class:`Mesh` of coloured faces, and ready-made ones::

    from hearthglyph.engine.mesh3d import Mesh, cube, sphere

    crate = cube(1.5, "#b07a3a")
    dice = cube(colors=["#c8402a", "#e0c060", "#3a8a5a", "#3a6ab0", "#e8e0d0", "#8a4ab0"])
    ball = sphere(0.8, "#e07a3a")
    roof = Mesh([(-1, 0, 1), (1, 0, 1), (1, 0, -1), (-1, 0, -1), (0, 1, 0)],
                [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (3, 2, 1, 0)], "#a03a2a")

A face lists its corners **anticlockwise as seen from outside**. That's how the renderer knows
which side is the back, to leave it out. Faces can have any number of corners, as long as
they're flat and don't bend inwards.

A face can wear a :class:`~hearthglyph.term.mode7.Texture` instead of its colour, such as
:func:`~hearthglyph.engine.sector.bricks`::

    from hearthglyph.engine.sector import bricks, planks

    crate = cube(1.5, texture=planks())
    tower = cylinder(1.0, 4.0, texture=bricks())

Textures are measured in the mesh's own units and repeat for ever, whatever their ``wrap``;
where a texture is see-through, so is the face.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from ..term.color import Color
from .math3d import Mat4, Vec3, _vec


class Mesh:
    """A shape: ``vertices`` (points), ``faces`` (each a tuple of indexes into them,
    anticlockwise from outside) and ``colors`` (one for each face; give one colour for all of
    them, or a list that's gone round again if it's short).

    :param crease: under smooth shading, faces meeting at less than this many degrees look
        like one curved surface and sharper edges stay sharp, so a ball is round and a cube
        still has corners
    :param textures: a texture for every face, or a list (gone round again if it's short) with
        None for faces that keep their colour
    :param uvs: for each face, the point ``(across, down)`` of its texture at each corner, in
        world units (None for a face, or for them all: laid flat along the nearest axis, so
        that neighbouring walls and floors line up)

    Meshes don't change once made: :meth:`transformed`, :meth:`recolored`, :meth:`textured` and :meth:`join` make
    new ones. To move one about, draw it with an :class:`~hearthglyph.engine.render3d.Object3D`.
    """

    def __init__(self, vertices: Iterable[Sequence[float]], faces: Iterable[Sequence[int]],
                 colors: str | Sequence[str] = "#c8b89a", crease: float = 40.0, textures: Any = None,
                 uvs: Sequence[Sequence[Sequence[float]] | None] | None = None):
        self.vertices: tuple[Vec3, ...] = tuple(_vec(v, "a vertex") for v in vertices)
        self.faces: tuple[tuple[int, ...], ...] = tuple(tuple(f) for f in faces)
        n = len(self.vertices)
        for i, f in enumerate(self.faces):
            if len(f) < 3 or len(set(f)) != len(f):
                raise HearthValueError(f"face {i} needs three or more different corners, not {f}")
            if not all(isinstance(v, int) and 0 <= v < n for v in f):
                raise HearthValueError(f"face {i} uses a vertex that isn't there: {f}",
                                       hint=f"there are {n}, numbered from 0")
        given = [colors] if isinstance(colors, str) else list(colors)
        if not given:
            raise HearthValueError("a mesh needs at least one colour")
        for c in given:
            Color.parse(c)
        self.colors: tuple[str, ...] = tuple(given[i % len(given)] for i in range(len(self.faces)))
        self.crease = crease
        self.normals: tuple[Vec3, ...] = tuple(self._normal(f) for f in self.faces)
        """Which way each face points, one long (all zeros for a face with no area)."""
        wear = list(textures) if isinstance(textures, (list, tuple)) else [textures]
        self.textures: tuple[Any, ...] = tuple(wear[i % len(wear)] if wear else None for i in range(len(self.faces)))
        """Each face's texture, or None."""
        if uvs is not None and len(uvs) != len(self.faces):
            raise HearthValueError(f"there are {len(self.faces)} faces but uvs for {len(uvs)}")
        self.uvs: tuple[tuple[tuple[float, float], ...] | None, ...] = tuple(
            None if t is None else self._uv(i, None if uvs is None else uvs[i]) for i, t in enumerate(self.textures))
        """Where each textured face's corners are on its texture."""
        self._texels: list[list[tuple[float, float]] | None] | None = None
        self._middles: tuple[Vec3, ...] | None = None
        self._smooth: tuple[tuple[Vec3, ...], list[tuple[int, ...]]] | None = None
        lo = Vec3(*(min((v[a] for v in self.vertices), default=0.0) for a in range(3)))
        hi = Vec3(*(max((v[a] for v in self.vertices), default=0.0) for a in range(3)))
        self.bounds: tuple[Vec3, Vec3] = (lo, hi)
        """The corners of the box round it: the lowest numbers, then the highest."""
        self.center: Vec3 = lo.lerp(hi, 0.5)
        """The middle of that box."""
        self.radius: float = max((self.center.distance(v) for v in self.vertices), default=0.0)
        """How far the furthest vertex is from :attr:`center`."""

    def __repr__(self) -> str:
        return f"<Mesh {len(self.vertices)} vertices, {len(self.faces)} faces>"

    def _area_normal(self, face: Sequence[int]) -> Vec3:
        """The face's normal, twice its area long (Newell's method, so any flat polygon)."""
        x = y = z = 0.0
        a = self.vertices[face[-1]]
        for i in face:
            b = self.vertices[i]
            x += (a.y - b.y) * (a.z + b.z)
            y += (a.z - b.z) * (a.x + b.x)
            z += (a.x - b.x) * (a.y + b.y)
            a = b
        return Vec3(x, y, z)

    def _normal(self, face: Sequence[int]) -> Vec3:
        n = self._area_normal(face)
        return n.normalized() if n.length > 1e-12 else Vec3()

    def _uv(self, f: int, given: Sequence[Sequence[float]] | None) -> tuple[tuple[float, float], ...]:
        face, n = self.faces[f], self.normals[f]
        if given is not None:
            if len(given) != len(face):
                raise HearthValueError(f"face {f} has {len(face)} corners but {len(given)} texture points")
            out = tuple((float(u), float(v)) for u, v in given)
            if not all(math.isfinite(k) for uv in out for k in uv):
                raise HearthValueError(f"face {f}'s texture points need finite numbers")
            return out
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        pts = [self.vertices[i] for i in face]                    # seen from outside, never mirrored
        if ay >= ax and ay >= az:
            return tuple((p.x, p.z if n.y >= 0 else -p.z) for p in pts)
        if az >= ax:
            return tuple((p.x if n.z >= 0 else -p.x, -p.y) for p in pts)
        return tuple((-p.z if n.x >= 0 else p.z, -p.y) for p in pts)

    def texels(self) -> list[list[tuple[float, float]] | None]:
        """:attr:`uvs` counted in each texture's own squares, moved by whole repeats so that
        none is below 0: what the renderer reads. Worked out once."""
        if self._texels is None:
            out: list[list[tuple[float, float]] | None] = []
            for t, uv in zip(self.textures, self.uvs):
                if t is None or uv is None:
                    out.append(None)
                    continue
                us, vs = [u / t.scale for u, _ in uv], [v / t.scale for _, v in uv]
                du, dv = math.floor(min(us) / t.width) * t.width, math.floor(min(vs) / t.height) * t.height
                out.append([(u - du, v - dv) for u, v in zip(us, vs)])
            self._texels = out
        return self._texels

    @property
    def middles(self) -> tuple[Vec3, ...]:
        """The middle of each face (the average of its corners)."""
        if self._middles is None:
            self._middles = tuple(sum((self.vertices[i] for i in f), Vec3()) / len(f) for f in self.faces)
        return self._middles

    @property
    def triangles(self) -> int:
        """How many triangles it's drawn as."""
        return sum(len(f) - 2 for f in self.faces)

    def corner_normals(self) -> tuple[tuple[Vec3, ...], list[tuple[int, ...]]]:
        """The normals smooth shading uses: ``(normals, corners)``, where ``corners[f]`` gives,
        for each corner of face ``f``, which of ``normals`` it has. Each is the average of the
        faces round that vertex which meet this one at less than :attr:`crease` degrees, bigger
        faces counting for more. Worked out once, the first time it's needed."""
        if self._smooth is None:
            around: list[list[int]] = [[] for _ in self.vertices]
            for f, face in enumerate(self.faces):
                for v in face:
                    around[v].append(f)
            big = [self._area_normal(f) for f in self.faces]
            limit = math.cos(math.radians(self.crease)) - 1e-9
            index: dict[Vec3, int] = {}
            corners = []
            for f, face in enumerate(self.faces):
                mine = self.normals[f]
                out = []
                for v in face:
                    total = Vec3()
                    for g in around[v]:
                        if g == f or mine.dot(self.normals[g]) >= limit:
                            total = total + big[g]
                    n = total.normalized()
                    key = Vec3(round(n.x, 9), round(n.y, 9), round(n.z, 9))
                    out.append(index.setdefault(key, len(index)))
                corners.append(tuple(out))
            self._smooth = tuple(index), corners
        return self._smooth

    # ---------------------------------------------------------------- new ones from it
    def transformed(self, matrix: Mat4) -> "Mesh":
        """A copy with every vertex put through ``matrix`` (one that mirrors keeps its outside
        outside)."""
        flip = matrix.determinant < 0
        uvs = [uv[::-1] if uv and flip else uv for uv in self.uvs]
        return Mesh([matrix.point(v) for v in self.vertices], [f[::-1] for f in self.faces] if flip else self.faces,
                    self.colors or "#c8b89a", self.crease, self.textures, uvs)

    def recolored(self, colors: str | Sequence[str]) -> "Mesh":
        """A copy in other colours (as for a new mesh)."""
        return Mesh(self.vertices, self.faces, colors, self.crease, self.textures, self.uvs)

    def textured(self, textures: Any, uvs: Sequence[Sequence[Sequence[float]] | None] | None = None) -> "Mesh":
        """A copy wearing other textures (as for a new mesh; None takes them off)."""
        return Mesh(self.vertices, self.faces, self.colors or "#c8b89a", self.crease, textures, uvs)

    @staticmethod
    def join(meshes: Iterable["Mesh"]) -> "Mesh":
        """Several meshes as one (with the first one's crease)."""
        meshes = list(meshes)
        vertices: list[Vec3] = []
        faces: list[tuple[int, ...]] = []
        colors: list[str] = []
        textures: list[Any] = []
        uvs: list[Any] = []
        for m in meshes:
            n = len(vertices)
            vertices += m.vertices
            faces += [tuple(i + n for i in f) for f in m.faces]
            colors += m.colors
            textures += m.textures
            uvs += m.uvs
        return Mesh(vertices, faces, colors or "#c8b89a", meshes[0].crease if meshes else 40.0, textures, uvs)


# ------------------------------------------------------------------------------- ready-made shapes

def box(width: float = 1.0, height: float = 1.0, depth: float = 1.0,
        colors: str | Sequence[str] = "#c8763a", texture: Any = None) -> Mesh:
    """A box centred on the origin. Its faces, for ``colors`` or a list of textures: front (towards ``+z``), back,
    right, left, top, bottom."""
    x, y, z = _size(width) / 2, _size(height) / 2, _size(depth) / 2
    v = [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z)]
    return Mesh(v, [(0, 1, 2, 3), (5, 4, 7, 6), (1, 5, 6, 2), (4, 0, 3, 7), (3, 2, 6, 7), (4, 5, 1, 0)], colors,
                textures=texture)


def cube(size: float = 1.0, colors: str | Sequence[str] = "#c8763a", texture: Any = None) -> Mesh:
    """A cube ``size`` along each edge, centred on the origin (faces as :func:`box`)."""
    return box(size, size, size, colors, texture)


def _solid(points: Sequence[Sequence[float]], faces: Sequence[Sequence[int]], radius: float,
           colors: str | Sequence[str]) -> Mesh:
    k = _size(radius)
    return Mesh([_vec(p).normalized() * k for p in points], faces, colors)


def tetrahedron(radius: float = 1.0, colors: str | Sequence[str] = "#d0502a") -> Mesh:
    """Four triangles, its corners ``radius`` from the origin and one of them at the top."""
    a, b = math.sqrt(8 / 9), math.sqrt(2 / 9)
    c = math.sqrt(2 / 3)
    return _solid([(0, 1, 0), (0, -1 / 3, a), (c, -1 / 3, -b), (-c, -1 / 3, -b)],
                  [(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)], radius, colors)


def octahedron(radius: float = 1.0, colors: str | Sequence[str] = "#e0a83a") -> Mesh:
    """Eight triangles, its corners ``radius`` from the origin along each axis."""
    return _solid([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)],
                  [(2, 4, 0), (2, 0, 5), (2, 5, 1), (2, 1, 4), (3, 0, 4), (3, 5, 0), (3, 1, 5), (3, 4, 1)],
                  radius, colors)


_PHI = (1 + math.sqrt(5)) / 2
_ICO_POINTS = [(-1, _PHI, 0), (1, _PHI, 0), (-1, -_PHI, 0), (1, -_PHI, 0), (0, -1, _PHI), (0, 1, _PHI),
               (0, -1, -_PHI), (0, 1, -_PHI), (_PHI, 0, -1), (_PHI, 0, 1), (-_PHI, 0, -1), (-_PHI, 0, 1)]
_ICO_FACES = [(0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9), (5, 11, 4), (11, 10, 2),
              (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2), (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11),
              (6, 2, 10), (8, 6, 7), (9, 8, 1)]


def icosahedron(radius: float = 1.0, colors: str | Sequence[str] = "#5a9ad0") -> Mesh:
    """Twenty triangles, its corners ``radius`` from the origin."""
    return _solid(_ICO_POINTS, _ICO_FACES, radius, colors)


def dodecahedron(radius: float = 1.0, colors: str | Sequence[str] = "#6ab07a") -> Mesh:
    """Twelve pentagons, its corners ``radius`` from the origin."""
    pts = [_vec(p) for p in _ICO_POINTS]                       # an icosahedron inside out: a corner per face
    middles = [(pts[a] + pts[b] + pts[c]) / 3 for a, b, c in _ICO_FACES]
    faces = []
    for v in range(len(pts)):                                 # and a face per corner, going round it
        after = {}
        for i, f in enumerate(_ICO_FACES):
            if v in f:
                k = f.index(v)
                after[f[(k + 1) % 3]] = (i, f[(k + 2) % 3])
        at = start = next(iter(after))
        ring = []
        while True:
            i, at = after[at]
            ring.append(i)
            if at == start:
                break
        faces.append(ring)
    return _solid(middles, faces, radius, colors)


def sphere(radius: float = 1.0, colors: str | Sequence[str] = "#e07a3a", around: int = 16, down: int = 10,
           texture: Any = None) -> Mesh:
    """A ball of ``around`` × ``down`` faces: more of them for a rounder edge, fewer for speed.
    A ``texture`` goes round it like a map round a globe, a whole number of times."""
    _count(around, 3, "around")
    _count(down, 2, "down")
    r = _size(radius)
    v = [Vec3(0, r, 0)]
    for j in range(1, down):
        a = math.pi * j / down
        for i in range(around):
            b = 2 * math.pi * i / around
            v.append(Vec3(r * math.sin(a) * math.sin(b), r * math.cos(a), r * math.sin(a) * math.cos(b)))
    v.append(Vec3(0, -r, 0))
    last = len(v) - 1

    def at(j: int, i: int) -> int:
        return 1 + (j - 1) * around + i % around
    faces: list[tuple[int, ...]] = []
    for i in range(around):
        faces.append((0, at(1, i), at(1, i + 1)))
    for j in range(1, down - 1):
        for i in range(around):
            faces.append((at(j, i), at(j + 1, i), at(j + 1, i + 1), at(j, i + 1)))
    for i in range(around):
        faces.append((at(down - 1, i), last, at(down - 1, i + 1)))
    us, vs = _repeats(texture, 2 * math.pi * r, math.pi * r)
    rows = [[(us * i / around, vs * j / down) for j in range(down + 1)] for i in range(around + 1)]
    uvs: list[Any] = [((us * (i + 0.5) / around, 0.0), rows[i][1], rows[i + 1][1]) for i in range(around)]
    for j in range(1, down - 1):
        uvs += [(rows[i][j], rows[i][j + 1], rows[i + 1][j + 1], rows[i + 1][j]) for i in range(around)]
    uvs += [(rows[i][down - 1], (us * (i + 0.5) / around, vs), rows[i + 1][down - 1]) for i in range(around)]
    return Mesh(v, faces, colors, max(40.0, 1.5 * 360 / around, 1.5 * 180 / down), texture, uvs)


def torus(radius: float = 1.0, tube: float = 0.4, colors: str | Sequence[str] = "#b06ad0", around: int = 20,
          sides: int = 10, texture: Any = None) -> Mesh:
    """A ring lying flat: ``radius`` from the middle of the hole to the middle of the tube,
    the tube ``tube`` in radius, in ``around`` × ``sides`` faces. A ``texture``
    goes round it both ways, a whole number of times."""
    _count(around, 3, "around")
    _count(sides, 3, "sides")
    r, k = _size(radius), _size(tube)
    v = []
    for i in range(around):
        a = 2 * math.pi * i / around
        for j in range(sides):
            b = 2 * math.pi * j / sides
            out = r + k * math.cos(b)
            v.append((out * math.sin(a), k * math.sin(b), out * math.cos(a)))
    faces, uvs = [], []
    us, vs = _repeats(texture, 2 * math.pi * r, 2 * math.pi * k)
    for i in range(around):
        n = (i + 1) % around
        for j in range(sides):
            m = (j + 1) % sides
            faces.append((i * sides + j, n * sides + j, n * sides + m, i * sides + m))
            u0, u1 = us * i / around, us * (i + 1) / around
            v0, v1 = vs * (1 - j / sides), vs * (1 - (j + 1) / sides)
            uvs.append(((u0, v0), (u1, v0), (u1, v1), (u0, v1)))
    return Mesh(v, faces, colors, max(40.0, 1.5 * 360 / around, 1.5 * 360 / sides), texture, uvs)


def cylinder(radius: float = 0.5, height: float = 1.0, colors: str | Sequence[str] = "#a8947c", around: int = 16,
             top: float | None = None, texture: Any = None) -> Mesh:
    """An upright cylinder centred on the origin, or a cone or a tapering one with a ``top`` of
    another radius (0 comes to a point). Its faces, for ``colors``: the ``around`` sides, the
    top (if there is one), the bottom. A ``texture`` goes round it a whole number of times."""
    _count(around, 3, "around")
    r, h = _size(radius), _size(height) / 2
    t = r if top is None else 0.0 if top == 0 else _size(top)
    ring = [(math.sin(2 * math.pi * i / around), math.cos(2 * math.pi * i / around)) for i in range(around)]
    v = [(r * s, -h, r * c) for s, c in ring] + ([(t * s, h, t * c) for s, c in ring] if t else [(0, h, 0)])
    us, _ = _repeats(texture, 2 * math.pi * max(r, t), 1.0)
    faces: list[tuple[int, ...]] = []
    uvs: list[Any] = []
    for i in range(around):
        n = (i + 1) % around
        a, b = us * i / around, us * (i + 1) / around
        if t:
            faces.append((i, n, around + n, around + i))
            uvs.append(((a, 2 * h), (b, 2 * h), (b, 0), (a, 0)))
        else:
            faces.append((i, n, around))
            uvs.append(((a, 2 * h), (b, 2 * h), ((a + b) / 2, 0)))
    if t:
        faces.append(tuple(range(around, 2 * around)))
        uvs.append(None)
    faces.append(tuple(range(around - 1, -1, -1)))
    uvs.append(None)
    return Mesh(v, faces, colors, min(80.0, max(40.0, 1.5 * 360 / around)), texture, uvs)


def lathe(profile: Sequence[Sequence[float]], colors: str | Sequence[str] = "#a8947c", around: int = 12,
          texture: Any = None, stretch: bool = False) -> Mesh:
    """A shape turned on a lathe: ``profile`` is its outline from the bottom up, as ``(radius,
    height)`` points, spun round the ``y`` axis. Pots, barrels, bottles, columns, robes. An end
    with a radius of 0 comes to a point; any other is closed off flat. A ``texture`` goes round a
    whole number of times, and up it by length, or exactly once if ``stretch``."""
    _count(around, 3, "around")
    pts = [(float(r), float(y)) for r, y in profile]
    if len(pts) < 2 or any(r < 0 for r, _ in pts) or any(r == 0 for r, _ in pts[1:-1]) or all(r == 0 for r, _ in pts):
        raise HearthValueError("a profile needs two or more (radius, height) points, with a radius of 0 only at its ends")
    ring = [(math.sin(2 * math.pi * i / around), math.cos(2 * math.pi * i / around)) for i in range(around)]
    v: list[tuple[float, float, float]] = []
    rows: list[list[int]] = []
    for r, y in pts:
        first = len(v)
        v += [(r * s, y, r * c) for s, c in ring] if r else [(0.0, y, 0.0)]
        rows.append([first + i if r else first for i in range(around)])
    far = [0.0]
    for (r0, y0), (r1, y1) in zip(pts, pts[1:]):
        far.append(far[-1] + math.hypot(r1 - r0, y1 - y0))
    us, _ = _repeats(texture, 2 * math.pi * max(r for r, _ in pts), 1.0)
    tall = texture.size[1] / far[-1] if stretch and texture is not None and not isinstance(texture, (list, tuple)) else 1.0
    down = [(far[-1] - f) * tall for f in far]
    if stretch and tall != 1.0:
        down = [min(max(d, 1e-6), far[-1] * tall - 1e-6) for d in down]   # so neither end wraps round
    faces: list[tuple[int, ...]] = []
    uvs: list[Any] = []
    for k in range(len(pts) - 1):
        for i in range(around):
            n = (i + 1) % around
            a, b, mid = us * i / around, us * (i + 1) / around, us * (i + 0.5) / around
            low, high = rows[k], rows[k + 1]
            if pts[k][0] == 0:
                faces.append((low[i], high[n], high[i]))
                uvs.append(((mid, down[k]), (b, down[k + 1]), (a, down[k + 1])))
            elif pts[k + 1][0] == 0:
                faces.append((low[i], low[n], high[i]))
                uvs.append(((a, down[k]), (b, down[k]), (mid, down[k + 1])))
            else:
                faces.append((low[i], low[n], high[n], high[i]))
                uvs.append(((a, down[k]), (b, down[k]), (b, down[k + 1]), (a, down[k + 1])))
    if pts[-1][0]:
        faces.append(tuple(rows[-1]))
        uvs.append(None)
    if pts[0][0]:
        faces.append(tuple(rows[0][::-1]))
        uvs.append(None)
    return Mesh(v, faces, colors, min(80.0, max(40.0, 1.5 * 360 / around)), texture, uvs)


def lump(radius: float = 1.0, colors: str | Sequence[str] = "#7a7068", rough: float = 0.25, seed: int = 0,
         around: int = 10, down: int = 7, texture: Any = None) -> Mesh:
    """An uneven ball: a rock, a bush, the leaves of a tree. ``rough`` is how far in and out it
    goes, as a share of its ``radius``; each ``seed`` is a different one."""
    from .generate import value_noise
    if not 0 <= rough < 1:
        raise HearthValueError(f"rough must be from 0 up to 1, not {rough}")
    m = sphere(1.0, colors, around, down, texture)
    out = []
    for p in m.vertices:
        n = (value_noise(p.x * 1.7 + 9, p.y * 1.7 + 31, seed) + value_noise(p.z * 1.7 + 57, p.y * 1.7 + 13, seed + 7)) / 2
        out.append(p * (_size(radius) * (1 + rough * (n * 2 - 1))))
    k = radius if texture is not None else 1.0                     # the texture keeps its own size
    if texture is not None:
        us, vs = _repeats(texture, 2 * math.pi * k, math.pi * k)
        u0, v0 = _repeats(texture, 2 * math.pi, math.pi)
        uvs = [None if uv is None else [(u * us / u0, v * vs / v0) for u, v in uv] for uv in m.uvs]
    else:
        uvs = None
    return Mesh(out, m.faces, colors, 80.0, texture, uvs)


def heightfield(heights: Sequence[Sequence[float]], cell: float = 1.0,
                colors: str | Sequence[str] | Callable[[float], str] = "#5a8a44", texture: Any = None) -> Mesh:
    """Ground from rows of heights, ``cell`` apart, centred on the origin: rows run south
    (``z``), the numbers in them east (``x``). ``colors`` may be a function from a height to a
    colour, asked for the middle of each triangle. A ``texture`` is laid flat over it."""
    rows = [list(r) for r in heights]
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(r) != len(rows[0]) for r in rows):
        raise HearthValueError("a heightfield needs two or more rows, all as long as each other (two or more)")
    k, H, W = _size(cell), len(rows), len(rows[0])
    v = [Vec3((x - (W - 1) / 2) * k, rows[z][x], (z - (H - 1) / 2) * k) for z in range(H) for x in range(W)]
    faces: list[tuple[int, ...]] = []
    for z in range(H - 1):
        for x in range(W - 1):
            a = z * W + x
            b, c, d = a + W, a + W + 1, a + 1
            if abs(v[a].y - v[c].y) <= abs(v[b].y - v[d].y):       # fold along the flatter way across
                faces += [(a, b, c), (a, c, d)]
            else:
                faces += [(a, b, d), (b, c, d)]
    if callable(colors):
        colors = [colors((v[a].y + v[b].y + v[c].y) / 3) for a, b, c in faces]
    uvs = [tuple((v[i].x, v[i].z) for i in f) for f in faces]
    return Mesh(v, faces, colors, 60.0, texture, uvs)


#: Land colours by height, as shares of the way up: up to each limit, that colour.
LAND = ((0.0, "#2e6290"), (0.08, "#c8b078"), (0.45, "#4a7a32"), (0.65, "#3a6a2a"), (0.85, "#7a7268"),
        (1.01, "#e8e8f0"))


def hills(size: float = 24.0, cells: int = 20, height: float = 4.0, seed: int = 0, scale: float = 8.0,
          sea: float = 0.35, colors: Any = None, texture: Any = None) -> Mesh:
    """Land from noise: ``size`` units along each side in ``cells`` × ``cells`` squares, from the
    sea at 0 up to about ``height``, coloured by height from :data:`LAND` (or by ``colors``, as
    :func:`heightfield`). The same ``seed`` always gives the same land.

    :param scale: how far across a broad hill is
    :param sea: how much of the noise is under water, 0 to 1
    """
    from .generate import fractal
    _count(cells, 1, "cells")
    if not 0 <= sea < 1:
        raise HearthValueError(f"sea must be from 0 up to 1, not {sea}")
    top, step = _size(height), _size(size) / cells
    k = step / _size(scale)
    rows = [[max(0.0, (fractal(x * k, z * k, seed) - sea) / (1 - sea)) * top for x in range(cells + 1)]
            for z in range(cells + 1)]
    highest = max(max(r) for r in rows) or 1.0

    def land(y: float) -> str:
        return next(c for limit, c in LAND if y / highest <= limit)
    return heightfield(rows, step, land if colors is None else colors, texture)


def _repeats(texture: Any, across: float, down: float) -> tuple[float, float]:
    """The nearest sizes to these that hold a whole number of the texture, so its ends meet."""
    if texture is None or isinstance(texture, (list, tuple)):
        return across, down
    w, h = texture.size
    return max(1, round(across / w)) * w, max(1, round(down / h)) * h


def _size(v: float) -> float:
    if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
        raise HearthValueError(f"a shape's size must be more than 0, not {v!r}")
    return float(v)


def _count(n: int, least: int, what: str) -> None:
    if n < least:
        raise HearthValueError(f"{what} must be {least} or more, not {n}")


#: Every ready-made shape by name, each a function that makes one about a unit in size.
SHAPES = {"tetrahedron": tetrahedron, "cube": cube, "octahedron": octahedron, "dodecahedron": dodecahedron,
          "icosahedron": icosahedron, "sphere": sphere, "torus": torus, "box": box,
          "cylinder": cylinder}

__all__ = ["Mesh", "box", "cube", "tetrahedron", "octahedron", "dodecahedron", "icosahedron", "sphere", "torus",
           "cylinder", "lathe", "lump", "heightfield", "hills", "LAND", "SHAPES"]
