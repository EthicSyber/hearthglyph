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
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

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

    Meshes don't change once made: :meth:`transformed`, :meth:`recolored` and :meth:`join` make
    new ones. To move one about, draw it with an :class:`~hearthglyph.engine.render3d.Object3D`.
    """

    def __init__(self, vertices: Iterable[Sequence[float]], faces: Iterable[Sequence[int]],
                 colors: str | Sequence[str] = "#c8b89a", crease: float = 40.0):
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
        return Mesh([matrix.point(v) for v in self.vertices], [f[::-1] for f in self.faces] if flip else self.faces,
                    self.colors or "#c8b89a", self.crease)

    def recolored(self, colors: str | Sequence[str]) -> "Mesh":
        """A copy in other colours (as for a new mesh)."""
        return Mesh(self.vertices, self.faces, colors, self.crease)

    @staticmethod
    def join(meshes: Iterable["Mesh"]) -> "Mesh":
        """Several meshes as one (with the first one's crease)."""
        meshes = list(meshes)
        vertices: list[Vec3] = []
        faces: list[tuple[int, ...]] = []
        colors: list[str] = []
        for m in meshes:
            n = len(vertices)
            vertices += m.vertices
            faces += [tuple(i + n for i in f) for f in m.faces]
            colors += m.colors
        return Mesh(vertices, faces, colors or "#c8b89a", meshes[0].crease if meshes else 40.0)


# ------------------------------------------------------------------------------- ready-made shapes

def box(width: float = 1.0, height: float = 1.0, depth: float = 1.0,
        colors: str | Sequence[str] = "#c8763a") -> Mesh:
    """A box centred on the origin. Its faces, for ``colors``: front (towards ``+z``), back,
    right, left, top, bottom."""
    x, y, z = _size(width) / 2, _size(height) / 2, _size(depth) / 2
    v = [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z)]
    return Mesh(v, [(0, 1, 2, 3), (5, 4, 7, 6), (1, 5, 6, 2), (4, 0, 3, 7), (3, 2, 6, 7), (4, 5, 1, 0)], colors)


def cube(size: float = 1.0, colors: str | Sequence[str] = "#c8763a") -> Mesh:
    """A cube ``size`` along each edge, centred on the origin (faces as :func:`box`)."""
    return box(size, size, size, colors)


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


def sphere(radius: float = 1.0, colors: str | Sequence[str] = "#e07a3a", around: int = 16, down: int = 10) -> Mesh:
    """A ball of ``around`` × ``down`` faces: more of them for a rounder edge, fewer for speed."""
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
    return Mesh(v, faces, colors, crease=max(40.0, 1.5 * 360 / around, 1.5 * 180 / down))


def torus(radius: float = 1.0, tube: float = 0.4, colors: str | Sequence[str] = "#b06ad0", around: int = 20,
          sides: int = 10) -> Mesh:
    """A ring lying flat: ``radius`` from the middle of the hole to the middle of the tube,
    the tube ``tube`` in radius, in ``around`` × ``sides`` faces."""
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
    faces = []
    for i in range(around):
        n = (i + 1) % around
        for j in range(sides):
            m = (j + 1) % sides
            faces.append((i * sides + j, n * sides + j, n * sides + m, i * sides + m))
    return Mesh(v, faces, colors, crease=max(40.0, 1.5 * 360 / around, 1.5 * 360 / sides))


def _size(v: float) -> float:
    if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
        raise HearthValueError(f"a shape's size must be more than 0, not {v!r}")
    return float(v)


def _count(n: int, least: int, what: str) -> None:
    if n < least:
        raise HearthValueError(f"{what} must be {least} or more, not {n}")


#: Every ready-made shape by name, each a function that makes one about a unit in size.
SHAPES = {"tetrahedron": tetrahedron, "cube": cube, "octahedron": octahedron, "dodecahedron": dodecahedron,
          "icosahedron": icosahedron, "sphere": sphere, "torus": torus, "box": box}

__all__ = ["Mesh", "box", "cube", "tetrahedron", "octahedron", "dodecahedron", "icosahedron", "sphere", "torus",
           "SHAPES"]
