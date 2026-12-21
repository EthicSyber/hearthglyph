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
between them. A face with a texture takes each pixel's colour from it, worked out in
perspective, so floors and walls run away from you without swimming. Fog fades everything
towards one colour with distance. :mod:`hearthglyph.engine.math3d` says which way the axes run.

Lamps light what's round them, on top of the far-off light::

    renderer = Renderer3D(light=None, ambient=0.15, lights=[PointLight((0, 2, 0), reach=8)],
                          fog="#0c0a10", fog_start=5, fog_end=25)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from weakref import WeakKeyDictionary
from typing import Any, Iterable, Sequence

from ..errors import HearthValueError
from ..term.color import Color
from .math3d import Mat4, Vec3, _vec
from .mesh3d import Mesh

SHADES = 32
"""How many steps of brightness each colour is drawn in, from black to the colour itself."""

FOG_STEPS = 16
"""How many steps the fog thickens in, from none to nothing but fog."""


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
    ``two_sided`` draws the backs of its faces as well, for sheets and open shapes. ``glow``
    draws its colours as they are, whatever the light (lamps, flames), though fog still
    hides it. ``light`` is how much of the ambient and far-off light gets to it, 0 to 1 (a dim
    room; lamps light it all the same). ``seen`` is how far off it's drawn from, for small things
    not worth drawing beyond that (None: any distance)."""
    mesh: Mesh
    at: Sequence[float] = (0.0, 0.0, 0.0)
    turn: Sequence[float] = (0.0, 0.0, 0.0)
    scale: float | Sequence[float] = 1.0
    matrix: Mat4 | None = None
    smooth: bool | None = None
    two_sided: bool = False
    glow: bool = False
    light: float = 1.0
    visible: bool = True
    name: str = ""
    seen: float | None = None

    @property
    def moved(self) -> bool:
        """Is it anywhere but where its mesh was made?"""
        return self.matrix is not None or self.scale != 1 or any(self.at) or any(self.turn)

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


@dataclass(eq=False)
class SunLight:
    """A light so far off that it's the same everywhere: the ``direction`` it comes from, and how
    strong it is (1 lights a face square on to it fully)."""
    direction: Sequence[float] = (-1.0, 2.0, 1.5)
    strength: float = 1.0


@dataclass(eq=False)
class PointLight:
    """A lamp ``at`` a point, brightest beside it and fading to nothing ``reach`` away. A face is
    lit from its middle, or from its corners when smooth, so a big floor needs cutting into
    tiles for a lamp to make a pool of light on it. Nothing casts a shadow."""
    at: Sequence[float] = (0.0, 0.0, 0.0)
    reach: float = 8.0
    strength: float = 1.0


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


class _Bank(dict):
    """A colour's :func:`shades` at each step of a fog, each worked out when it's first asked for."""

    def __init__(self, color: str, fog: str):
        self.rgb, self.fog = Color.parse(color).rgb(), Color.parse(fog).rgb()

    def __missing__(self, step: int) -> tuple[str, ...]:
        k = step / FOG_STEPS
        j = (1 - k) / SHADES
        (r, g, b), (fr, fg, fb) = self.rgb, self.fog
        ramp = self[step] = tuple("#%02x%02x%02x" % (round(r * i * j + fr * k), round(g * i * j + fg * k),
                                                     round(b * i * j + fb * k)) for i in range(SHADES + 1))
        return ramp


_banks: dict[tuple[str, str | None], Any] = {}


def _bank(color: str, fog: str | None) -> Any:
    """The colour's :func:`shades` by step of the fog (just step 0 without any)."""
    key = (color, fog)
    bank = _banks.get(key)
    if bank is None:
        if len(_banks) > 2000:
            _banks.clear()
        bank = _banks[key] = (shades(color),) if fog is None else _Bank(color, fog)
    return bank


class _Skin:
    """A texture ready to draw in one fog colour: ``banks`` has a :func:`_bank` for each of its
    squares, row by row (None where it's see-through)."""

    def __init__(self, grid: Sequence[Sequence[str | None]], fog: str | None):
        self.grid, self.fog = grid, fog
        self.width, self.height = len(grid[0]), len(grid)
        self.banks = [None if c is None else _bank(c, fog) for row in grid for c in row]
        self._small: dict[tuple[int, int], tuple[_Skin, int, int]] = {}
        self._flat: dict[tuple[int, int], list[str | None]] = {}

    def flat(self, step: int, level: int) -> list[str | None]:
        """Its colours at one step of fog and one brightness."""
        got = self._flat.get((step, level))
        if got is None:
            got = self._flat[step, level] = [None if b is None else b[step][level] for b in self.banks]
        return got


    def smaller(self, across: int, down: int) -> "tuple[_Skin, int, int]":
        """The same with its squares averaged together in twos, ``across`` and ``down`` times over
        (or as often as it divides), and how many of its squares went into each."""
        asked = (across, down)
        got = self._small.get(asked)
        if got is None:
            w = h = 1
            while across and self.width // w % 2 == 0:
                w, across = w * 2, across - 1
            while down and self.height // h % 2 == 0:
                h, down = h * 2, down - 1
            key = (w, h)
            got = next((v for v in self._small.values() if v[1:] == key), None)
            if got is None:
                got = (self if key == (1, 1) else _Skin(
                    [[_blend([c for row in self.grid[y:y + h] for c in row[x:x + w]]) for x in range(0, self.width, w)]
                     for y in range(0, self.height, h)], self.fog)), w, h
            self._small[asked] = got
        return got


def _blend(colors: Sequence[str | None]) -> str | None:
    """The average colour, rounded so that few different ones come out; see-through if most are."""
    seen = [Color.parse(c).rgb() for c in colors if c is not None]
    if len(seen) * 2 < len(colors):
        return None
    return "#%02x%02x%02x" % tuple(min(255, round(sum(c[i] for c in seen) / len(seen) / 6) * 6) for i in range(3))


_skins: "WeakKeyDictionary[Any, dict[str | None, _Skin]]" = WeakKeyDictionary()


def _skin(texture: Any, fog: str | None) -> _Skin:
    made = _skins.get(texture)
    if made is None:
        made = _skins[texture] = {}
    skin = made.get(fog)
    if skin is None:
        if len(made) > 8:                                     # a fog that changes colour, say
            made.clear()
        skin = made[fog] = _Skin(texture.grid, fog)
    return skin


_STILL = Mat4()


class Renderer3D:
    """Draws :class:`Object3D` things as a :class:`Camera3D` sees them.

    :param light: the direction the light comes *from* (it's far off, like the sun, so it's the
        same everywhere); None for no such light (with no ``lights`` either, colours are drawn
        as they are)
    :param ambient: how bright the sides facing away from it are, 0 to 1
    :param smooth: Gouraud shading, for things that don't say
    :param cull: leave out faces pointing away (turn it off to see what it saves)
    :param lights: more lights, :class:`SunLight` and :class:`PointLight`, adding up
    :param fog: the colour things fade to with distance (fill the canvas with it too), or None
    :param fog_start: how far ahead it begins, and ``fog_end`` where nothing else shows
    :param textures: draw textures (off: faces wear their colours, to compare or for speed)
    :param soften: average a texture's squares together where it's too far off for each to have a
        pixel, so thin lines don't come and go (off: always the exact square)
    :param skip_hidden: draw the nearest things first and leave out those wholly behind what's
        been drawn; for levels made of many pieces

    After a draw, :attr:`depth` holds the depth buffer and :attr:`drawn` how many triangles were
    drawn.
    """

    def __init__(self, light: Sequence[float] | None = (-1.0, 2.0, 1.5), ambient: float = 0.25,
                 smooth: bool = False, cull: bool = True, lights: Iterable[SunLight | PointLight] = (),
                 fog: str | None = None, fog_start: float = 4.0, fog_end: float = 40.0, textures: bool = True, soften: bool = True,
                 skip_hidden: bool = False):
        self.light = light
        self.ambient = ambient
        self.smooth = smooth
        self.cull = cull
        self.lights = list(lights)
        self.fog = fog
        self.fog_start = fog_start
        self.fog_end = fog_end
        self.textures = textures
        self.soften = soften
        self.skip_hidden = skip_hidden
        self.depth: list[float] = []
        """One number per pixel, row by row: 1 ÷ how far ahead the nearest thing drawn there is
        (so nearer is bigger), or 0 where there's nothing."""
        self.size: tuple[int, int] = (0, 0)
        """The width and height of the canvas last drawn on."""
        self.drawn = 0
        """How many triangles the last draw filled (after culling and cutting)."""
        self.shown = 0
        """How many things the last draw drew, after leaving out those out of view or hidden."""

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
        if self.fog is not None and not 0 <= self.fog_start < self.fog_end:
            raise HearthValueError("fog needs 0 <= fog_start < fog_end",
                                   value=(self.fog_start, self.fog_end))
        if clear or self.size != (W, H):
            self.depth = [0.0] * (W * H)
            self.size = (W, H)
            self.drawn = self.shown = 0
        before = self.drawn
        if W and H:
            view = camera.view()
            f = camera.projection(canvas).m[0] * W / 2             # canvas pixels across, one unit off at one ahead
            suns = [] if self.light is None else [(_vec(self.light, "a light").normalized(), 1.0)]
            lamps = []
            for li in self.lights:
                if isinstance(li, PointLight):
                    if li.reach > 0:
                        lamps.append((_vec(li.at, "a light"), li.reach, li.strength))
                else:
                    suns.append((_vec(li.direction, "a light").normalized(), li.strength))
            lit = self.light is not None or bool(self.lights)
            ready = [thing for thing in things if thing.visible and thing.mesh.faces]
            if self.skip_hidden:
                m8, m9, m10, m11 = view.m[8:12]

                def ahead(thing: Object3D) -> float:
                    x, y, z = thing.placed().point(thing.mesh.center) if thing.moved else thing.mesh.center
                    return -(m8 * x + m9 * y + m10 * z + m11) - thing.mesh.radius
                ready.sort(key=ahead)
            for thing in ready:
                self._object(canvas, camera, view, f, suns, lamps, lit and not thing.glow, thing)
        return self.drawn - before

    # ---------------------------------------------------------------- one object
    def _hidden(self, to_camera: Mat4, mesh: Mesh, near: float, f: float, fy: float) -> bool:
        """Is the whole box round the mesh behind what's been drawn (or off the canvas)?"""
        W, H = self.size
        m0, m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11 = to_camera.m[:12]
        xs, ys, closest = [], [], math.inf
        for x in (mesh.bounds[0].x, mesh.bounds[1].x):
            for y in (mesh.bounds[0].y, mesh.bounds[1].y):
                for z in (mesh.bounds[0].z, mesh.bounds[1].z):
                    w = -(m8 * x + m9 * y + m10 * z + m11)
                    if w < near:
                        return False
                    xs.append((m0 * x + m1 * y + m2 * z + m3) / w)
                    ys.append((m4 * x + m5 * y + m6 * z + m7) / w)
                    closest = min(closest, w)
        x0, x1 = max(0, math.floor(W / 2 + f * min(xs))), min(W, math.ceil(W / 2 + f * max(xs)))
        y0, y1 = max(0, math.floor(H / 2 - fy * max(ys))), min(H, math.ceil(H / 2 - fy * min(ys)))
        if x0 >= x1 or y0 >= y1:
            return True
        k, zb = 1 / closest, self.depth
        return all(min(zb[row + x0:row + x1]) > k for row in range(y0 * W, y1 * W, W))

    def _object(self, canvas: Any, camera: Camera3D, view: Mat4, f: float,
                suns: list[tuple[Vec3, float]], lamps: list[tuple[Vec3, float, float]], lighted: bool,
                thing: Object3D) -> None:
        mesh = thing.mesh
        moved = thing.moved
        world = thing.placed() if moved else _STILL
        to_camera = view @ world if moved else view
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
        if -mid.z + ball < near or -mid.z - ball > (far if thing.seen is None else min(far, thing.seen)):
            return
        if abs(mid.x) * f + mid.z * half_w > ball * math.hypot(f, half_w) or \
                abs(mid.y) * fy + mid.z * half_h > ball * math.hypot(fy, half_h):
            return
        cut = -mid.z - ball < near                                # might some of it need cutting?
        if self.skip_hidden and not cut and self._hidden(to_camera, mesh, near, f, fy):
            return
        self.shown += 1

        try:                                                      # the eye and the light, as the mesh sees them
            back = world.inverse() if moved else _STILL
        except HearthValueError:
            return                                                # squashed to nothing
        ex, ey, ez = back.point(_vec(camera.position))
        smooth = self.smooth if thing.smooth is None else thing.smooth
        cull = self.cull and not thing.two_sided
        smooth = smooth and lighted
        reach = max(0.0, min(1.0, thing.light))                   # how much of the far-off light gets here
        lit = SHADES * self.ambient if lighted else float(SHADES)
        gain = SHADES - lit
        lit *= reach
        bm, wm = back.m, world.m
        # the suns, as the mesh sees them; turned, moved and evenly scaled, lengths are known
        aims = [(back.direction(d) * (size if square else 1.0), k * reach) for d, k in suns] if lighted else []
        if lighted and lamps:                                     # only the lamps that reach it
            middle = world.point(mesh.center)
            lamps = [la for la in lamps if middle.distance(la[0]) < la[1] + ball]
        else:
            lamps = []

        def outward(n: Vec3) -> Vec3:                             # a normal, turned and stretched with the mesh
            nx, ny, nz = n
            return Vec3(bm[0] * nx + bm[4] * ny + bm[8] * nz, bm[1] * nx + bm[5] * ny + bm[9] * nz,
                        bm[2] * nx + bm[6] * ny + bm[10] * nz)

        def sunlit(n: Vec3, sign: float) -> float:                 # how brightly the suns light a normal
            total = 0.0
            for d, k in aims:
                c = n.dot(d) * sign
                if c > 0:
                    if not square:
                        c /= outward(n).length or 1.0
                    total += c * k
            return total

        def lamplit(n: Vec3, p: Vec3, sign: float) -> float:       # and the lamps, at a point on the mesh
            total = 0.0
            x, y, z = p
            wx, wy, wz = wm[0] * x + wm[1] * y + wm[2] * z + wm[3], wm[4] * x + wm[5] * y + wm[6] * z + wm[7], \
                wm[8] * x + wm[9] * y + wm[10] * z + wm[11]
            nx, ny, nz = outward(n).normalized()
            for (ax, ay, az), reach, k in lamps:
                ax -= wx
                ay -= wy
                az -= wz
                c = (nx * ax + ny * ay + nz * az) * sign
                if c > 0:
                    d = math.sqrt(ax * ax + ay * ay + az * az)
                    if d < reach:
                        fade = 1 - d / reach
                        total += k * fade * fade * c / d
            return total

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
        normals: tuple[Vec3, ...] = ()
        if smooth:
            normals, corners = mesh.corner_normals()
        known: dict[tuple[int, int, float], float] = {}           # corners shared by faces are worked out once
        middles = mesh.middles if lamps and not smooth else ()

        fog = self.fog
        fog_from = self.fog_start
        fog_by = 0.0 if fog is None else FOG_STEPS / (self.fog_end - self.fog_start)
        textures = mesh.textures if self.textures else (None,) * len(mesh.faces)
        texels = mesh.texels() if self.textures else []
        soften = self.soften and not cut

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

            # its brightness: one for the whole face, or one at each corner
            level = -1
            if smooth:
                light_at = []
                for c, v in zip(corners[fi], face):
                    key = (c, v if lamps else 0, sign)
                    k = known.get(key, -1.0)
                    if k < 0:
                        k = sunlit(normals[c], sign)
                        if lamps:
                            k += lamplit(normals[c], vertices[v], sign)
                        k = known[key] = max(0.0, min(float(SHADES), lit + gain * k))
                    light_at.append(k)
                k0 = light_at[0]
                if all(abs(k - k0) < 0.01 for k in light_at):      # the same all over: flat is quicker
                    level = int(k0 + 0.5)
            else:
                k = sunlit(n, sign)
                if lamps:
                    k += lamplit(n, middles[fi], sign)
                k0 = max(0.0, min(float(SHADES), lit + gain * k))
                level = int(k0 + 0.5)
                light_at = [k0] * len(face)

            texture = textures[fi]
            uv = texels[fi] if texture is not None else None
            skin: _Skin | None = None
            if uv is not None:
                skin = _skin(texture, fog)
                if soften:
                    skin, wide, tall = _soft(skin, uv, [points[v] for v in face])
                    if wide != 1 or tall != 1:
                        uv = [(u / wide, v / tall) for u, v in uv]
                shape = [(*points[v], light_at[c], *uv[c]) for c, v in enumerate(face)]
            else:
                shape = [(*points[v], light_at[c], 0.0, 0.0) for c, v in enumerate(face)]
            if cut:
                shape = _clip(shape, near, half_w, half_h, f, fy)
                if len(shape) < 3:
                    continue
            nearest, furthest = min(p[3] for p in shape), max(p[3] for p in shape)
            if nearest > far:
                continue
            step, thickens = 0, False
            if fog is not None:
                step = max(0, min(FOG_STEPS, int((nearest - fog_from) * fog_by)))
                thickens = step != max(0, min(FOG_STEPS, int((furthest - fog_from) * fog_by)))

            # the quickest way to fill it: one colour, a ramp, a texture evenly lit, or everything
            flat: str | None = None
            ramp: Sequence[str] | None = None
            tiles: list | None = None
            if skin is not None:
                tiles = skin.banks if thickens or level < 0 else skin.flat(step, level)
                full = thickens or level < 0
            else:
                bank = _bank(colors[fi], fog)
                full = thickens
                if thickens:
                    tiles = [bank]
                elif level < 0:
                    ramp = bank[step]
                else:
                    flat = bank[step][level]
            wide, tall = (skin.width, skin.height) if skin else (1, 1)
            first = shape[0]
            for c in range(1, len(shape) - 1):
                drawn += _triangle(px, zb, W, H, first, shape[c], shape[c + 1], flat, ramp, tiles, wide, tall,
                                   full, fog_from, fog_by)
        self.drawn += drawn


def _soft(skin: _Skin, uv: Sequence[tuple[float, float]], at: Sequence[tuple]) -> tuple[_Skin, int, int]:
    """The skin to use for a face: averaged down if more than one of its squares falls on a pixel.
    A face that runs far into the distance keeps the exact one, as part of it is close."""
    a, b, c = at[0], at[1], at[2]
    ka, kb, kc = a[3], b[3], c[3]
    if ka > 2 * kb or kb > 2 * ka or ka > 2 * kc or kc > 2 * ka or kb > 2 * kc or kc > 2 * kb:
        return skin, 1, 1
    ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
    (ua, va), (ub, vb), (uc, vc) = uv[0], uv[1], uv[2]
    det = abs(ux * vy - vx * uy)
    if det < 1e-6:
        if len(at) == 3:
            return skin, 1, 1
        c = at[3]                                                 # the first three are in a line: try the next
        uc, vc = uv[3]
        vx, vy = c[0] - a[0], c[1] - a[1]
        det = abs(ux * vy - vx * uy)
        if det < 1e-6:
            return skin, 1, 1
    few = 1.2 * det                                               # squares to a pixel, whichever way is more
    p, q = ub - ua, uc - ua
    across = max(abs(p * vy - q * uy), abs(q * ux - p * vx))
    p, q = vb - va, vc - va
    down = max(abs(p * vy - q * uy), abs(q * ux - p * vx))
    if across <= few and down <= few:
        return skin, 1, 1
    return skin.smaller(0 if across <= few else min(4, round(math.log2(across / det) + 0.2)),
                        0 if down <= few else min(4, round(math.log2(down / det) + 0.2)))


def _clip(shape: list[tuple], near: float, half_w: float, half_h: float, f: float, fy: float) -> list[tuple]:
    """The part of a face at ``near`` or further. Corners are ``(x, y, 1 / w, w, u, v, light,
    across, down)``, the last two on the texture;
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
                        p[6] + (q[6] - p[6]) * k, p[7] + (q[7] - p[7]) * k, p[8] + (q[8] - p[8]) * k))
        if b[3] >= near:
            out.append(b)
        a = b
    return out


def _triangle(px: list, zb: list[float], W: int, H: int, a: tuple, b: tuple, c: tuple, flat: str | None,
              ramp: Sequence[str] | None, tiles: list | None, wide: int, tall: int, full: bool, fog_from: float,
              fog_by: float) -> int:
    """Fill one triangle: the pixels whose middles are inside, where it's the nearest so far.
    It's drawn in ``flat``, its one colour; or by blending the corners' brightnesses along
    ``ramp``; or from ``tiles``, a texture ``wide`` × ``tall`` squares of colours. When
    ``full``, the tiles are banks of colours by fog and brightness, both worked out at each
    pixel. Returns 1 if it covered any rows of the canvas."""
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
    if ramp is not None or full:
        al = a[6] + 0.5
        ul, vl = b[6] - a[6], c[6] - a[6]
        dlx, dly = (ul * vy - vl * uy) / det, (vl * ux - ul * vx) / det
    au = dux = duy = av = dvx = dvy = 0.0
    if tiles is not None:                                         # places on the texture ÷ distance run evenly
        bz, cz = b[2], c[2]                                       # across the screen, so blend those
        au, av = a[7] * az, a[8] * az
        ul, vl = b[7] * bz - au, c[7] * cz - au
        dux, duy = (ul * vy - vl * uy) / det, (vl * ux - ul * vx) / det
        ul, vl = b[8] * bz - av, c[8] * cz - av
        dvx, dvy = (ul * vy - vl * uy) / det, (vl * ux - ul * vx) / det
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
                continue
            if tiles is not None and not full:
                u, v = au + dx * dux + dy * duy, av + dx * dvx + dy * dvy
                for i in range(row + i0, row + i1):
                    if z > zb[i]:
                        w = 1 / z
                        t = tiles[int(v * w) % tall * wide + int(u * w) % wide]
                        if t is not None:
                            zb[i] = z
                            px[i] = t
                    z += dzx
                    u += dux
                    v += dvx
                continue
            k = al + dx * dlx + dy * dly
            dk = dlx
            end = k + (i1 - i0 - 1) * dk
            if k < 0 or end < 0 or k > SHADES + 0.9 or end > SHADES + 0.9:         # a sliver's rounding
                k, end = max(0.0, min(SHADES, k)), max(0.0, min(SHADES, end))
                dk = (end - k) / max(1, i1 - i0 - 1)
            if ramp is not None:
                for i in range(row + i0, row + i1):
                    if z > zb[i]:
                        zb[i] = z
                        px[i] = ramp[int(k)]
                    z += dzx
                    k += dk
                continue
            u, v = au + dx * dux + dy * duy, av + dx * dvx + dy * dvy
            for i in range(row + i0, row + i1):
                if z > zb[i]:
                    w = 1 / z
                    t = tiles[int(v * w) % tall * wide + int(u * w) % wide]        # type: ignore[index]
                    if t is not None:
                        zb[i] = z
                        s = int((w - fog_from) * fog_by) if w > fog_from else 0
                        px[i] = t[s if s < FOG_STEPS else FOG_STEPS][int(k)]
                z += dzx
                k += dk
                u += dux
                v += dvx
    return 1


__all__ = ["Camera3D", "Object3D", "Renderer3D", "SunLight", "PointLight", "SHADES", "FOG_STEPS", "shades"]
