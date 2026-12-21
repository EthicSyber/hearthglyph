"""The maths behind 3D: points and directions (:class:`Vec3`) and the matrices that move, turn,
scale and project them (:class:`Mat4`)::

    from hearthglyph.engine.math3d import Mat4, Vec3

    up = Vec3(0, 1, 0)
    side = up.cross((0, 0, 1))                        # any three numbers will do for the other one
    m = Mat4.translation(0, 2, 0) @ Mat4.rotation_y(90)
    m.point((1, 0, 0))                                # turned first, then moved: (0, 2, -1)

**Which way is which.** ``x`` runs right (east), ``y`` up and ``z`` towards you (south), so
looking north is looking along ``-z``. It's the right-handed set most 3D tools use, and it
lines up with the first-person sectors: a sector level's ``(x, y)`` at height ``h`` is
``(x, h, y)`` here.

Angles are in degrees. A positive turn about an axis is anticlockwise when you look back along
the axis from its tip. Matrices multiply columns, so in ``a @ b`` the ``b`` happens first.
"""
from __future__ import annotations

import math
from typing import Iterable, NamedTuple, Sequence

from ..errors import HearthValueError


class Vec3(NamedTuple):
    """Three numbers: a point, or a direction with a length. It's a tuple, so it unpacks,
    compares and hashes like one, but ``+ - * /`` work on it as a vector. Wherever a
    ``Vec3`` is asked for, a plain ``(x, y, z)`` will do."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __add__(self, other: Sequence[float]) -> "Vec3":            # type: ignore[override]
        ox, oy, oz = other
        return Vec3(self.x + ox, self.y + oy, self.z + oz)

    __radd__ = __add__

    def __sub__(self, other: Sequence[float]) -> "Vec3":
        ox, oy, oz = other
        return Vec3(self.x - ox, self.y - oy, self.z - oz)

    def __rsub__(self, other: Sequence[float]) -> "Vec3":
        ox, oy, oz = other
        return Vec3(ox - self.x, oy - self.y, oz - self.z)

    def __mul__(self, k: float) -> "Vec3":                          # type: ignore[override]
        return Vec3(self.x * k, self.y * k, self.z * k)

    __rmul__ = __mul__                                              # type: ignore[assignment]

    def __truediv__(self, k: float) -> "Vec3":
        return Vec3(self.x / k, self.y / k, self.z / k)

    def __neg__(self) -> "Vec3":
        return Vec3(-self.x, -self.y, -self.z)

    def dot(self, other: Sequence[float]) -> float:
        """How far the two point the same way: the product of their lengths when they do, 0 at
        right angles, negative when they're opposed."""
        ox, oy, oz = other
        return self.x * ox + self.y * oy + self.z * oz

    def cross(self, other: Sequence[float]) -> "Vec3":
        """The direction at right angles to both (``x`` cross ``y`` is ``z``)."""
        ox, oy, oz = other
        return Vec3(self.y * oz - self.z * oy, self.z * ox - self.x * oz, self.x * oy - self.y * ox)

    @property
    def length(self) -> float:
        """How long it is."""
        return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)

    def normalized(self) -> "Vec3":
        """The same direction, one long (all zeros if it has no direction to keep)."""
        n = self.length
        return Vec3(self.x / n, self.y / n, self.z / n) if n > 0 else Vec3()

    def distance(self, other: Sequence[float]) -> float:
        """How far it is to another point."""
        return (self - other).length

    def lerp(self, other: Sequence[float], k: float) -> "Vec3":
        """The point ``k`` of the way to ``other`` (0 here, 1 there)."""
        ox, oy, oz = other
        return Vec3(self.x + (ox - self.x) * k, self.y + (oy - self.y) * k, self.z + (oz - self.z) * k)


def _vec(v: Sequence[float], what: str = "a point") -> Vec3:
    """``v`` as a Vec3 of finite numbers, or a clear error."""
    try:
        x, y, z = v
        out = Vec3(float(x), float(y), float(z))
    except (TypeError, ValueError):
        raise HearthValueError(f"{what} needs three numbers, not {v!r}", hint="write it like (0, 1, 0)") from None
    if not (math.isfinite(out.x) and math.isfinite(out.y) and math.isfinite(out.z)):
        raise HearthValueError(f"{what} needs finite numbers, not {v!r}")
    return out


class Mat4:
    """A 4 × 4 matrix: any mix of moving, turning, scaling and projecting. ``m`` holds its 16
    numbers row by row. Matrices never change; ``@`` makes a new one from two, the right-hand
    one happening first."""
    __slots__ = ("m",)

    def __init__(self, m: Iterable[float] | None = None):
        self.m: tuple[float, ...] = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0) \
            if m is None else tuple(m)
        if len(self.m) != 16:
            raise HearthValueError(f"a Mat4 has 16 numbers, not {len(self.m)}")

    def __repr__(self) -> str:
        return "Mat4(" + ", ".join(f"{v:g}" for v in self.m) + ")"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Mat4) and self.m == other.m

    def __hash__(self) -> int:
        return hash(self.m)

    # ---------------------------------------------------------------- making them
    @staticmethod
    def identity() -> "Mat4":
        """The one that changes nothing."""
        return Mat4()

    @staticmethod
    def translation(x: float, y: float, z: float) -> "Mat4":
        """Moves by ``(x, y, z)``."""
        return Mat4((1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1))

    @staticmethod
    def scaling(x: float, y: float | None = None, z: float | None = None) -> "Mat4":
        """Scales by a different amount along each axis, or by ``x`` along them all."""
        return Mat4((x, 0, 0, 0, 0, x if y is None else y, 0, 0, 0, 0, x if z is None else z, 0, 0, 0, 0, 1))

    @staticmethod
    def rotation_x(degrees: float) -> "Mat4":
        """Turns about ``x`` (the top comes towards you)."""
        c, s = _cos_sin(degrees)
        return Mat4((1, 0, 0, 0, 0, c, -s, 0, 0, s, c, 0, 0, 0, 0, 1))

    @staticmethod
    def rotation_y(degrees: float) -> "Mat4":
        """Turns about ``y`` (anticlockwise from above)."""
        c, s = _cos_sin(degrees)
        return Mat4((c, 0, s, 0, 0, 1, 0, 0, -s, 0, c, 0, 0, 0, 0, 1))

    @staticmethod
    def rotation_z(degrees: float) -> "Mat4":
        """Turns about ``z`` (anticlockwise as you look at it)."""
        c, s = _cos_sin(degrees)
        return Mat4((c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1))

    @staticmethod
    def rotation(axis: Sequence[float], degrees: float) -> "Mat4":
        """Turns about any ``axis`` through the origin."""
        a = _vec(axis, "an axis").normalized()
        if a == (0, 0, 0):
            raise HearthValueError("an axis needs a direction, not (0, 0, 0)")
        x, y, z = a
        c, s = _cos_sin(degrees)
        k = 1 - c
        return Mat4((c + x * x * k, x * y * k - z * s, x * z * k + y * s, 0,
                     y * x * k + z * s, c + y * y * k, y * z * k - x * s, 0,
                     z * x * k - y * s, z * y * k + x * s, c + z * z * k, 0,
                     0, 0, 0, 1))

    @staticmethod
    def look_at(eye: Sequence[float], target: Sequence[float], up: Sequence[float] = (0, 1, 0)) -> "Mat4":
        """The view from ``eye`` towards ``target``: it moves the world so the eye is at the
        origin looking along ``-z`` with ``up`` upwards. Looking straight along ``up`` is
        fine: another way up is chosen."""
        e = _vec(eye)
        forward = _vec(target) - e
        if forward.length < 1e-12:
            raise HearthValueError("the eye and the target are the same point", hint="look at something further off")
        forward = forward.normalized()
        right = forward.cross(_vec(up, "up").normalized())
        if right.length < 1e-6:
            right = forward.cross((0, 0, -1) if abs(forward.z) < 0.9 else (0, 1, 0))
        right = right.normalized()
        return Mat4.view(e, right, right.cross(forward), forward)

    @staticmethod
    def view(eye: Sequence[float], right: Sequence[float], up: Sequence[float], forward: Sequence[float]) -> "Mat4":
        """The view from ``eye`` with these three directions, each one long and at right angles."""
        (ex, ey, ez), (rx, ry, rz), (ux, uy, uz), (fx, fy, fz) = eye, right, up, forward
        return Mat4((rx, ry, rz, -(rx * ex + ry * ey + rz * ez),
                     ux, uy, uz, -(ux * ex + uy * ey + uz * ez),
                     -fx, -fy, -fz, fx * ex + fy * ey + fz * ez,
                     0, 0, 0, 1))

    @staticmethod
    def perspective(fov: float, ratio: float, near: float = 0.1, far: float = 1000.0) -> "Mat4":
        """Far things smaller: a view ``fov`` degrees across, ``ratio`` times as wide as it is
        tall. What shows lands between -1 and 1 across (right), up and in depth (``near`` to
        ``far``)."""
        if not 1 <= fov <= 170:
            raise HearthValueError(f"fov must be from 1 to 170 degrees, not {fov}")
        if ratio <= 0 or not 0 < near < far:
            raise HearthValueError("a perspective needs a positive ratio and 0 < near < far")
        k = 1 / math.tan(math.radians(fov) / 2)
        return Mat4((k, 0, 0, 0, 0, k * ratio, 0, 0,
                     0, 0, (far + near) / (near - far), 2 * far * near / (near - far), 0, 0, -1, 0))

    # ---------------------------------------------------------------- using them
    def __matmul__(self, other: "Mat4") -> "Mat4":
        if not isinstance(other, Mat4):
            return NotImplemented
        a, b = self.m, other.m
        return Mat4([a[r] * b[c] + a[r + 1] * b[c + 4] + a[r + 2] * b[c + 8] + a[r + 3] * b[c + 12]
                     for r in (0, 4, 8, 12) for c in (0, 1, 2, 3)])

    def point(self, p: Sequence[float]) -> Vec3:
        """Where the point ``p`` ends up (divided through by its depth after a perspective)."""
        x, y, z = p
        m = self.m
        out = Vec3(m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7],
                   m[8] * x + m[9] * y + m[10] * z + m[11])
        w = m[12] * x + m[13] * y + m[14] * z + m[15]
        if w == 1:
            return out
        if w == 0:
            raise HearthValueError("that point is level with the eye, so it has no place on the screen")
        return out / w

    def direction(self, d: Sequence[float]) -> Vec3:
        """Which way the direction ``d`` ends up pointing (moving doesn't change it)."""
        x, y, z = d
        m = self.m
        return Vec3(m[0] * x + m[1] * y + m[2] * z, m[4] * x + m[5] * y + m[6] * z, m[8] * x + m[9] * y + m[10] * z)

    def transposed(self) -> "Mat4":
        """Rows for columns."""
        return Mat4([self.m[r * 4 + c] for c in range(4) for r in range(4)])

    @property
    def determinant(self) -> float:
        """How much it scales volumes: 0 when it squashes things flat, negative when it
        mirrors them. (Of the turning and scaling part.)"""
        a, b, c, _, d, e, f, _, g, h, i = self.m[:11]
        return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)

    def inverse(self) -> "Mat4":
        """The one that undoes it (:class:`HearthValueError` if nothing can)."""
        rows = [list(self.m[r * 4:r * 4 + 4]) + [1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
        for c in range(4):                                         # Gauss and Jordan, biggest pivot first
            p = max(range(c, 4), key=lambda r: abs(rows[r][c]))
            if abs(rows[p][c]) < 1e-300:
                raise HearthValueError("this matrix can't be undone", hint="does it scale something to 0?")
            rows[c], rows[p] = rows[p], rows[c]
            k = rows[c][c]
            rows[c] = [v / k for v in rows[c]]
            for r in range(4):
                if r != c and rows[r][c]:
                    k = rows[r][c]
                    rows[r] = [v - k * w for v, w in zip(rows[r], rows[c])]
        return Mat4([v for row in rows for v in row[4:]])


_QUARTERS = {0.0: (1.0, 0.0), 90.0: (0.0, 1.0), 180.0: (-1.0, 0.0), 270.0: (0.0, -1.0)}


def _cos_sin(degrees: float) -> tuple[float, float]:
    """Cosine and sine, exact at quarter turns."""
    exact = _QUARTERS.get(degrees % 360)
    if exact is not None:
        return exact
    r = math.radians(degrees)
    return math.cos(r), math.sin(r)


__all__ = ["Vec3", "Mat4"]
