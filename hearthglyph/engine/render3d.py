"""True 3D on the pixel canvas: a camera that looks any way, and a renderer that draws meshes
as shaded triangles with a depth buffer, so nearer things cover further ones however they
cross::

    from hearthglyph.engine.mesh3d import cube, sphere
    from hearthglyph.engine.render3d import Camera3D, Object3D, Renderer3D
    from hearthglyph.term.pixels import PixelCanvas

    crate = Object3D(cube(1.5, "#b07a3a"), at=(-1.2, 0, 0))
    ball = Object3D(sphere(1.0), at=(1.2, 0, 0), smooth=True)
    camera = Camera3D((0, 1.5, 5)).look_at((0, 0, 0))
    renderer = Renderer3D(light=(-1, 2, 2))

    crate.turn = (0, 30 * t, 0)
    canvas = PixelCanvas.for_cells(100, 30, "quadrant", fill="#0c0a10")
    renderer.draw(canvas, camera, [crate, ball])

What happens to each triangle: the faces pointing away are left out (back-face culling), what's
left is put in front of the camera, anything closer than ``camera.near`` is cut off, and the
rest is filled a row at a time, each pixel only where nothing nearer has been drawn. Flat shading
gives a face one brightness; smooth (Gouraud) shading works it out at the corners and blends
between them. :mod:`hearthglyph.engine.math3d` says which way the axes run.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from ..errors import HearthValueError
from ..term.color import Color
from .math3d import Mat4, Vec3, _vec
from .mesh3d import Mesh

SHADES = 32
"""How many steps of brightness each colour is drawn in, from black to the colour itself."""


@dataclass(eq=False)
class Camera3D:
    """Where you look from, and which way.

    ``yaw`` is the compass direction in degrees, clockwise from north (``-z``) as in the
    first-person sectors, so 90 looks along ``x``; ``pitch`` tips the view up (90 is straight
    up) and ``roll`` leans it over to the right. ``fov`` is how many degrees the view is
    across. Nothing nearer than ``near`` is drawn, nor anything wholly further than ``far``."""
    position: Sequence[float] = (0.0, 0.0, 5.0)
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    fov: float = 70.0
    near: float = 0.1
    far: float = 1000.0

    def axes(self) -> tuple[Vec3, Vec3, Vec3]:
        """Its right, up and forward directions."""
        a, p, r = math.radians(self.yaw), math.radians(self.pitch), math.radians(self.roll)
        ca, sa, cp, sp, cr, sr = math.cos(a), math.sin(a), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
        forward = Vec3(sa * cp, sp, -ca * cp)
        right = Vec3(ca, 0.0, sa)
        up = Vec3(-sa * sp, cp, ca * sp)
        return right * cr - up * sr, up * cr + right * sr, forward

    @property
    def forward(self) -> Vec3:
        """The direction it looks in, one long."""
        return self.axes()[2]

    def look_at(self, target: Sequence[float]) -> "Camera3D":
        """Turn to face ``target`` (its roll stays). Returns the camera."""
        d = _vec(target) - _vec(self.position)
        if d.length < 1e-12:
            raise HearthValueError("the camera is at the point it's asked to look at")
        flat = math.hypot(d.x, d.z)
        if flat > 1e-9 * d.length:                              # straight up or down: keep facing the same way
            self.yaw = math.degrees(math.atan2(d.x, -d.z)) % 360
        self.pitch = math.degrees(math.atan2(d.y, flat))
        return self

    def move(self, forward: float = 0.0, right: float = 0.0, up: float = 0.0) -> None:
        """Go that far along its own directions."""
        r, u, f = self.axes()
        self.position = _vec(self.position) + r * right + u * up + f * forward

    def turn(self, yaw: float = 0.0, pitch: float = 0.0) -> None:
        """Turn right and look up by that many degrees (it stops at straight up and down)."""
        self.yaw = (self.yaw + yaw) % 360
        self.pitch = max(-90.0, min(90.0, self.pitch + pitch))

    def orbit(self, target: Sequence[float], distance: float, yaw: float, pitch: float = 0.0) -> "Camera3D":
        """Go ``distance`` from ``target`` and look at it, facing ``yaw`` and from ``pitch``
        degrees above it. Returns the camera."""
        if distance <= 0:
            raise HearthValueError(f"the distance must be more than 0, not {distance}")
        self.yaw, self.pitch = yaw % 360, -max(-90.0, min(90.0, pitch))
        self.position = _vec(target) - self.forward * distance
        return self

    def view(self) -> Mat4:
        """The matrix that puts the world in front of it: ``x`` right, ``y`` up, looking along ``-z``."""
        r, u, f = self.axes()
        return Mat4.view(_vec(self.position, "a camera's position"), r, u, f)

    def projection(self, canvas: Any) -> Mat4:
        """The perspective matrix for a picture the shape of ``canvas`` (its pixels' aspect allowed for)."""
        return Mat4.perspective(self.fov, max(1, canvas.width) / (max(1, canvas.height) * canvas.aspect),
                                self.near, self.far)

    def project(self, canvas: Any, point: Sequence[float]) -> tuple[float, float, float] | None:
        """Where ``point`` shows on ``canvas``: ``(x, y, distance ahead)`` in pixels, perhaps off
        its edges; None if it's nearer than ``near`` or behind."""
        p = self.view().point(_vec(point))
        if -p.z < self.near:
            return None
        q = self.projection(canvas).point(p)
        return (q.x + 1) * canvas.width / 2, (1 - q.y) * canvas.height / 2, -p.z


@dataclass(eq=False)
class Object3D:
    """A mesh put somewhere: ``at`` a point, turned by ``turn`` (degrees about ``x``, ``y`` and
    ``z``: ``z`` happens first, then ``x``, then ``y``) and scaled (one number, or one per
    axis). Give a ``matrix`` to place it yourself instead.

    ``smooth`` picks Gouraud or flat shading for this one (None: as the renderer says).
    ``two_sided`` draws the backs of its faces as well, for sheets and open shapes."""
    mesh: Mesh
    at: Sequence[float] = (0.0, 0.0, 0.0)
    turn: Sequence[float] = (0.0, 0.0, 0.0)
    scale: float | Sequence[float] = 1.0
    matrix: Mat4 | None = None
    smooth: bool | None = None
    two_sided: bool = False
    visible: bool = True
    name: str = ""

    def placed(self) -> Mat4:
        """The matrix from the mesh's own points to the world."""
        if self.matrix is not None:
            return self.matrix
        x, y, z = self.turn
        m = Mat4.translation(*self.at)
        if y:
            m = m @ Mat4.rotation_y(y)
        if x:
            m = m @ Mat4.rotation_x(x)
        if z:
            m = m @ Mat4.rotation_z(z)
        k = self.scale
        if isinstance(k, (int, float)):
            return m if k == 1 else m @ Mat4.scaling(k)
        return m @ Mat4.scaling(*k)


_ramps: dict[str, tuple[str, ...]] = {}


def shades(color: str) -> tuple[str, ...]:
    """``color`` in :data:`SHADES` + 1 steps, from black to the colour itself."""
    ramp = _ramps.get(color)
    if ramp is None:
        if len(_ramps) > 2000:
            _ramps.clear()
        r, g, b = Color.parse(color).rgb()
        ramp = _ramps[color] = tuple("#%02x%02x%02x" % (round(r * i / SHADES), round(g * i / SHADES),
                                                        round(b * i / SHADES)) for i in range(SHADES + 1))
    return ramp


class Renderer3D:
    """Draws :class:`Object3D` things as a :class:`Camera3D` sees them.

    :param light: the direction the light comes *from* (it's far off, like the sun, so it's the
        same everywhere); None draws every colour as it is
    :param ambient: how bright the sides facing away from it are, 0 to 1
    :param smooth: Gouraud shading, for things that don't say
    :param cull: leave out faces pointing away (turn it off to see what it saves)

    After a draw, :attr:`depth` holds the depth buffer and :attr:`drawn` how many triangles were
    drawn.
    """

    def __init__(self, light: Sequence[float] | None = (-1.0, 2.0, 1.5), ambient: float = 0.25,
                 smooth: bool = False, cull: bool = True):
        self.light = light
        self.ambient = ambient
        self.smooth = smooth
        self.cull = cull
        self.depth: list[float] = []
        """One number per pixel, row by row: 1 ÷ how far ahead the nearest thing drawn there is
        (so nearer is bigger), or 0 where there's nothing."""
        self.size: tuple[int, int] = (0, 0)
        """The width and height of the canvas last drawn on."""
        self.drawn = 0
        """How many triangles the last draw filled (after culling and cutting)."""

    def distance_at(self, x: int, y: int) -> float | None:
        """How far ahead the thing at pixel ``(x, y)`` of the last draw is (None: nothing there)."""
        W, H = self.size
        if not (0 <= x < W and 0 <= y < H) or not self.depth[y * W + x]:
            return None
        return 1 / self.depth[y * W + x]

    def draw(self, canvas: Any, camera: Camera3D, things: Iterable[Object3D], clear: bool = True) -> int:
        """Draw ``things`` onto ``canvas`` in any order; returns how many triangles it took.
        ``clear=False`` keeps the last draw's depths, so a second lot can be drawn among the
        first (on the same canvas, with the same camera)."""
        W, H = canvas.width, canvas.height
        if not 0 <= self.ambient <= 1:
            raise HearthValueError(f"ambient must be from 0 to 1, not {self.ambient}")
        if clear or self.size != (W, H):
            self.depth = [0.0] * (W * H)
            self.size = (W, H)
            self.drawn = 0
        before = self.drawn
        if W and H:
            view = camera.view()
            f = camera.projection(canvas).m[0] * W / 2             # canvas pixels across, one unit off at one ahead
            light = None if self.light is None else _vec(self.light, "a light").normalized()
            for thing in things:
                if thing.visible and thing.mesh.faces:
                    self._object(canvas, camera, view, f, light, thing)
        return self.drawn - before

    # ---------------------------------------------------------------- one object
    def _object(self, canvas: Any, camera: Camera3D, view: Mat4, f: float, light: Vec3 | None,
                thing: Object3D) -> None:
        mesh = thing.mesh
        world = thing.placed()
        to_camera = view @ world
        W, H = self.size
        near, far = camera.near, camera.far
        half_w, half_h, fy = W / 2, H / 2, f / canvas.aspect

        # wholly out of view? the ball round the mesh against each side of what shows
        m0, m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11 = to_camera.m[:12]
        a, b, c, _, d, e, g, _, h, i, j, _ = world.m[:12]
        stretch = math.sqrt(max((a * a + d * d + h * h) + (b * b + e * e + i * i) + (c * c + g * g + j * j), 0.0))
        size = max(math.sqrt(a * a + d * d + h * h), math.sqrt(b * b + e * e + i * i), math.sqrt(c * c + g * g + j * j))
        square = (abs(a * b + d * e + h * i) + abs(a * c + d * g + h * j) + abs(b * c + e * g + i * j) < 1e-9 * stretch ** 2
                  and abs(size * math.sqrt(3) - stretch) < 1e-9 * stretch)
        ball = mesh.radius * (size if square else stretch)
        mid = to_camera.point(mesh.center)
        if -mid.z + ball < near or -mid.z - ball > far:
            return
        if abs(mid.x) * f + mid.z * half_w > ball * math.hypot(f, half_w) or \
                abs(mid.y) * fy + mid.z * half_h > ball * math.hypot(fy, half_h):
            return
        cut = -mid.z - ball < near                                # might some of it need cutting?

        try:                                                      # the eye and the light, as the mesh sees them
            back = world.inverse()
        except HearthValueError:
            return                                                # squashed to nothing
        ex, ey, ez = back.point(_vec(camera.position))
        smooth = self.smooth if thing.smooth is None else thing.smooth
        cull = self.cull and not thing.two_sided
        lit = SHADES * self.ambient
        gain = SHADES - lit
        if light is None:
            lx = ly = lz = 0.0
            lit, gain, smooth = float(SHADES), 0.0, False
        else:
            lx, ly, lz = back.direction(light)
            if square:                                            # turned, moved and evenly scaled: lengths are known
                lx, ly, lz = lx * size, ly * size, lz * size
        bm = back.m

        def glow(n: Vec3) -> float:                               # -1 to 1: how squarely a normal faces the light
            nx, ny, nz = n
            k = nx * lx + ny * ly + nz * lz
            if not square:
                px = bm[0] * nx + bm[4] * ny + bm[8] * nz
                py = bm[1] * nx + bm[5] * ny + bm[9] * nz
                pz = bm[2] * nx + bm[6] * ny + bm[10] * nz
                long = math.sqrt(px * px + py * py + pz * pz)
                k = k / long if long else 0.0
            return k

        # every vertex: where it is from the camera, and on the canvas if it's far enough ahead
        points = []
        for x, y, z in mesh.vertices:
            w = -(m8 * x + m9 * y + m10 * z + m11)
            u = m0 * x + m1 * y + m2 * z + m3
            v = m4 * x + m5 * y + m6 * z + m7
            if w >= near:
                k = 1 / w
                points.append((half_w + f * u * k, half_h - fy * v * k, k, w, u, v))
            else:
                points.append((0.0, 0.0, 0.0, w, u, v))
        corners: list[tuple[int, ...]] = []
        glows: list[float] = []
        if smooth:
            normals, corners = mesh.corner_normals()
            glows = [glow(n) for n in normals]

        vertices, colors, face_normals = mesh.vertices, mesh.colors, mesh.normals
        px, zb = canvas.px, self.depth
        drawn = 0
        for fi, face in enumerate(mesh.faces):
            n = face_normals[fi]
            nx, ny, nz = n
            x, y, z = vertices[face[0]]
            side = nx * (ex - x) + ny * (ey - y) + nz * (ez - z)
            if side <= 0:
                if cull or side == 0:
                    continue
                sign = -1.0                                       # seeing the back: it's lit from behind
            else:
                sign = 1.0
            ramp = shades(colors[fi])
            if smooth:
                light_at = []
                for c in corners[fi]:
                    k = glows[c] * sign
                    light_at.append(lit + gain * k if k > 0 else lit)
                k0 = light_at[0]
                if all(abs(k - k0) < 0.01 for k in light_at):      # the same all over: flat is quicker
                    flat: str | None = ramp[int(k0 + 0.5)]
                else:
                    flat = None
            else:
                k = glow(n) * sign
                flat = ramp[int((lit + gain * k if k > 0 else lit) + 0.5)]
                light_at = [0.0] * len(face)
            shape = [(*points[v], light_at[c]) for c, v in enumerate(face)]
            if cut:
                shape = _clip(shape, near, half_w, half_h, f, fy)
            if len(shape) < 3 or min(p[3] for p in shape) > far:
                continue
            first = shape[0]
            for c in range(1, len(shape) - 1):
                drawn += _triangle(px, zb, W, H, first, shape[c], shape[c + 1], ramp, flat)
        self.drawn += drawn


def _clip(shape: list[tuple], near: float, half_w: float, half_h: float, f: float, fy: float) -> list[tuple]:
    """The part of a face at ``near`` or further. Corners are ``(x, y, 1 / w, w, u, v, light)``;
    each cut is worked out from the visible end, so two faces sharing an edge cut it at the
    very same point and no gap opens between them."""
    out = []
    a = shape[-1]
    for b in shape:
        if (a[3] >= near) != (b[3] >= near):
            p, q = (a, b) if a[3] >= near else (b, a)
            k = (p[3] - near) / (p[3] - q[3])
            u, v = p[4] + (q[4] - p[4]) * k, p[5] + (q[5] - p[5]) * k
            out.append((half_w + f * u / near, half_h - fy * v / near, 1 / near, near, u, v,
                        p[6] + (q[6] - p[6]) * k))
        if b[3] >= near:
            out.append(b)
        a = b
    return out


def _triangle(px: list, zb: list[float], W: int, H: int, a: tuple, b: tuple, c: tuple, ramp: Sequence[str],
              flat: str | None) -> int:
    """Fill one triangle: the pixels whose middles are inside, where it's the nearest so far.
    ``flat`` is its one colour, or None to blend the corners' brightnesses along ``ramp``.
    Returns 1 if it covered any rows of the canvas."""
    ceil = math.ceil
    if a[1] > b[1]:
        a, b = b, a
    if b[1] > c[1]:
        b, c = c, b
        if a[1] > b[1]:
            a, b = b, a
    ax, ay, az, bx, by, cx, cy = a[0], a[1], a[2], b[0], b[1], c[0], c[1]
    top, bottom = ceil(ay - 0.5), ceil(cy - 0.5)
    if top < 0:
        top = 0
    if bottom > H:
        bottom = H
    if top >= bottom:
        return 0
    ux, uy, vx, vy = bx - ax, by - ay, cx - ax, cy - ay
    det = ux * vy - vx * uy
    if -1e-9 < det < 1e-9:
        return 0
    uz, vz = b[2] - az, c[2] - az
    dzx, dzy = (uz * vy - vz * uy) / det, (vz * ux - uz * vx) / det
    al = dlx = dly = 0.0
    if flat is None:
        al = a[6] + 0.5
        ul, vl = b[6] - a[6], c[6] - a[6]
        dlx, dly = (ul * vy - vl * uy) / det, (vl * ux - ul * vx) / det
    long = vx / vy
    left = det < 0                                                # is b's corner on the left of the long edge?
    middle = ceil(by - 0.5)
    for first, last, x0, y0, x1, y1 in ((top, min(middle, bottom), ax, ay, bx, by),
                                        (max(middle, top), bottom, bx, by, cx, cy)):
        if first >= last:
            continue
        short = (x1 - x0) / (y1 - y0)
        for y in range(first, last):
            yc = y + 0.5
            xl, xr = ax + (yc - ay) * long, x0 + (yc - y0) * short
            if left:
                xl, xr = xr, xl
            i0, i1 = ceil(xl - 0.5), ceil(xr - 0.5)
            if i0 < 0:
                i0 = 0
            if i1 > W:
                i1 = W
            if i0 >= i1:
                continue
            dx, dy = i0 + 0.5 - ax, yc - ay
            z = az + dx * dzx + dy * dzy
            row = y * W
            if flat is not None:
                for i in range(row + i0, row + i1):
                    if z > zb[i]:
                        zb[i] = z
                        px[i] = flat
                    z += dzx
            else:
                k = al + dx * dlx + dy * dly
                dk = dlx
                end = k + (i1 - i0 - 1) * dk
                if k < 0 or end < 0 or k > SHADES + 0.9 or end > SHADES + 0.9:     # a sliver's rounding
                    k, end = max(0.0, min(SHADES, k)), max(0.0, min(SHADES, end))
                    dk = (end - k) / max(1, i1 - i0 - 1)
                for i in range(row + i0, row + i1):
                    if z > zb[i]:
                        zb[i] = z
                        px[i] = ramp[int(k)]
                    z += dzx
                    k += dk
    return 1


__all__ = ["Camera3D", "Object3D", "Renderer3D", "SHADES", "shades"]
