"""A first-person sector engine, drawn on the pixel canvas: rooms (sectors) of any shape with
their own floor and ceiling heights, joined through openings (portals), the way Doom drew its
levels, and looking up and down by shearing the view, the way Dark Forces did::

    from hearthglyph.engine.sector import Camera, Level, Mover, SectorView

    level = Level()
    hall = level.add_sector([(0, 0), (12, 0), (12, 8), (0, 8)], floor=0, ceil=4)
    stair = level.add_sector([(12, 2), (14, 2), (14, 6), (12, 6)], floor=0.5, ceil=4)
    level.link()                                  # shared edges become openings

    you = Mover(level, 3, 4, angle=90)            # facing east (angles are clockwise from north)
    view = SectorView(level, fog="#101018")
    view.draw(canvas, you.camera)

    you.walk(forward=4 * dt, right=0)             # walls stop you, steps are climbed
    you.turn(90 * dt)
    you.look(30 * dt)                             # up; the view shears rather than tilts

World ``x`` runs east and ``y`` south (as rows of a map go down); heights go up. A grid of
characters becomes a level with :meth:`Level.from_grid`, one square sector per open cell: the
raycaster's world, drawn by the same engine.

The drawing is Build-style portal rendering: from the camera's sector each wall is projected,
the columns it covers are filled (ceiling, wall, floor), and through an opening the sector
beyond is drawn into what's left of those columns. Nothing is drawn twice, and nothing behind a
wall is visited.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..errors import HearthValueError

NEAR = 0.05
"""Nothing closer to the camera than this is drawn (walls are cut there)."""


def _rgb(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in c):
        raise HearthValueError(f"not a colour: #{c}", hint="write colours like '#7a6a5a'")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _hex(r: float, g: float, b: float) -> str:
    return "#%02x%02x%02x" % (max(0, min(255, round(r))), max(0, min(255, round(g))), max(0, min(255, round(b))))


@dataclass(eq=False)
class Wall:
    """One edge of a sector, from vertex ``a`` to vertex ``b`` (indexes into the level's
    vertices; a sector's walls go round it clockwise, as seen on a map with ``y`` going down).
    ``portal`` is the sector on the other side when it's an opening, else None. ``color`` is the
    wall's; ``upper`` and ``lower`` colour the step walls above and below an opening (the wall's
    colour when None)."""
    a: int
    b: int
    portal: int | None = None
    color: str = "#8a7a68"
    upper: str | None = None
    lower: str | None = None
    texture: Any = None
    """A :class:`~hearthglyph.term.mode7.Texture` laid along the wall (None: plain ``color``);
    across it runs along the wall, down it from the ceiling, in world units."""
    offset: float = 0.0
    """How far along the texture the wall starts (to line textures up round corners)."""


@dataclass(eq=False)
class Sector:
    """A room: its ``walls`` (indexes into the level's walls, going round it), ``floor`` and
    ``ceil`` heights, their colours, a ``light`` from 0 (black) to 1, and ``sky`` for an open
    ceiling. ``name`` and ``tag`` are yours, for doors, lifts and triggers."""
    walls: list[int]
    floor: float = 0.0
    ceil: float = 3.0
    floor_color: str = "#4a4038"
    ceil_color: str = "#2a2620"
    light: float = 1.0
    sky: bool = False
    name: str = ""
    tag: str = ""
    bbox: tuple[float, float, float, float] = field(default=(0.0, 0.0, 0.0, 0.0), repr=False)
    floor_texture: Any = None
    """A :class:`~hearthglyph.term.mode7.Texture` for the floor, laid on the map (None: plain)."""
    ceil_texture: Any = None
    effect: str = ""
    """How the light moves: ``"flicker"`` (a guttering torch), ``"pulse"`` (slow breathing),
    ``"strobe"`` (on and off), or "" (steady). See :data:`EFFECTS`."""
    speed: float = 1.0
    """How fast the light ``effect`` goes."""

    def light_at(self, t: float, seed: int = 0) -> float:
        """The light at time ``t`` seconds, with its ``effect``."""
        if not self.effect or self.light <= 0:
            return self.light
        low = self.light * 0.35
        if self.effect == "pulse":
            return low + (self.light - low) * (0.5 + 0.5 * math.sin(t * self.speed * 2.2 + seed))
        if self.effect == "strobe":
            return self.light if (t * self.speed * 2 + seed * 0.37) % 1.0 < 0.5 else low
        if self.effect == "flicker":                            # steady-ish, with dips now and then
            n = math.floor(t * self.speed * 12)
            h = ((n * 374761393 + seed * 668265263) & 0xFFFFFFFF) * 1274126177 & 0xFFFFFFFF
            r = (h >> 8) / float(1 << 24)
            return self.light * (0.55 + 0.45 * r) if r < 0.35 else self.light * (0.9 + 0.1 * r)
        return self.light


EFFECTS = ("", "flicker", "pulse", "strobe")
"""The light effects a sector can have."""


@dataclass(eq=False)
class Thing:
    """Something standing in the level, always facing you: pixel art (``pixels`` rows of palette
    letters, ``.`` see-through; or ``frames``, a list of such, played at ``fps``) ``width`` world
    units wide and as tall in proportion, its feet ``z`` above the floor where it stands.
    ``name`` and ``data`` are yours."""
    x: float
    y: float
    pixels: Sequence[str] = ()
    palette: Mapping[str, str] = field(default_factory=dict)
    width: float = 1.0
    z: float = 0.0
    frames: Sequence[Sequence[str]] = ()
    fps: float = 6.0
    name: str = ""
    data: dict = field(default_factory=dict)
    visible: bool = True

    def art(self, t: float = 0.0) -> Sequence[str]:
        """The rows to draw at time ``t``."""
        if self.frames:
            return self.frames[int(t * self.fps) % len(self.frames)]
        return self.pixels


@dataclass
class Camera:
    """Where the eye is: ``x``, ``y`` on the map, ``z`` its height, ``angle`` it faces (degrees
    clockwise from north, so 90 is east), ``pitch`` it looks up (+) or down (−) in degrees,
    ``fov`` across, and the ``sector`` it's in."""
    x: float
    y: float
    z: float = 1.6
    angle: float = 0.0
    pitch: float = 0.0
    fov: float = 75.0
    sector: int = 0


class Level:
    """Vertices, walls and sectors."""

    def __init__(self):
        self.vertices: list[tuple[float, float]] = []
        self.walls: list[Wall] = []
        self.sectors: list[Sector] = []
        self._vindex: dict[tuple[float, float], int] = {}

    # --------------------------------------------------------------- making
    def vertex(self, x: float, y: float) -> int:
        """The index of the vertex at ``(x, y)``, made if new (vertices in the same place are
        shared, which is how :meth:`link` finds openings)."""
        key = (round(float(x), 6), round(float(y), 6))
        i = self._vindex.get(key)
        if i is None:
            i = self._vindex[key] = len(self.vertices)
            self.vertices.append(key)
        return i

    def add_sector(self, points: Sequence[tuple[float, float]], floor: float = 0.0, ceil: float = 3.0,
                   wall: str = "#8a7a68", floor_color: str = "#4a4038", ceil_color: str = "#2a2620",
                   light: float = 1.0, sky: bool = False, name: str = "", tag: str = "",
                   upper: str | None = None, lower: str | None = None, wall_texture: Any = None,
                   floor_texture: Any = None, ceil_texture: Any = None, effect: str = "",
                   speed: float = 1.0) -> int:
        """Add a room with corners at ``points`` (in order round it, either way) and give back its
        index. Its walls are coloured ``wall`` (``upper``/``lower`` for steps above and below
        openings), or textured; its light can flicker, pulse or strobe (``effect``)."""
        if effect not in EFFECTS:
            raise HearthValueError(f"no light effect {effect!r}", hint="one of: " + ", ".join(e or '""' for e in EFFECTS))
        pts = [(float(x), float(y)) for x, y in points]
        if len(pts) < 3:
            raise HearthValueError("a sector needs at least three corners", value=len(pts))
        if ceil <= floor:
            raise HearthValueError(f"a sector's ceiling ({ceil}) must be above its floor ({floor})")
        if not 0 <= light <= 1:
            raise HearthValueError("light runs from 0 to 1", value=light)
        for c in (wall, floor_color, ceil_color, upper, lower):
            if c is not None:
                _rgb(c)
        area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
        if area < 0:                                         # clockwise on a y-down map
            pts.reverse()
        idx = [self.vertex(x, y) for x, y in pts]
        start = len(self.walls)
        along = 0.0
        for a, b in zip(idx, idx[1:] + idx[:1]):
            self.walls.append(Wall(a, b, None, wall, upper, lower, wall_texture, along))
            (ax, ay), (bx, by) = self.vertices[a], self.vertices[b]
            along += math.hypot(bx - ax, by - ay)               # textures run on round the corners
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.sectors.append(Sector(list(range(start, len(self.walls))), float(floor), float(ceil), floor_color,
                                   ceil_color, float(light), sky, name, tag, (min(xs), min(ys), max(xs), max(ys)),
                                   floor_texture, ceil_texture, effect, float(speed)))
        return len(self.sectors) - 1

    def _split(self) -> None:
        """Split walls at any corner lying along them (where a small room opens off a long wall),
        so shared stretches line up exactly."""
        buckets: dict[tuple[int, int], list[int]] = {}
        for i, (x, y) in enumerate(self.vertices):
            buckets.setdefault((math.floor(x), math.floor(y)), []).append(i)
        for s in self.sectors:
            new: list[int] = []
            for wi in s.walls:
                w = self.walls[wi]
                (ax, ay), (bx, by) = self.vertices[w.a], self.vertices[w.b]
                ex, ey = bx - ax, by - ay
                ll = ex * ex + ey * ey
                on = []
                for gx in range(math.floor(min(ax, bx)), math.floor(max(ax, bx)) + 1):
                    for gy in range(math.floor(min(ay, by)), math.floor(max(ay, by)) + 1):
                        for vi in buckets.get((gx, gy), ()):
                            if vi in (w.a, w.b):
                                continue
                            vx, vy = self.vertices[vi]
                            if abs((vx - ax) * ey - (vy - ay) * ex) > 1e-6 * math.sqrt(ll):
                                continue
                            k = ((vx - ax) * ex + (vy - ay) * ey) / ll
                            if 1e-9 < k < 1 - 1e-9:
                                on.append((k, vi))
                if not on:
                    new.append(wi)
                    continue
                points = [w.a] + [vi for _, vi in sorted(on)] + [w.b]
                w.b = points[1]
                new.append(wi)
                start = w.offset + math.hypot(self.vertices[points[1]][0] - ax, self.vertices[points[1]][1] - ay)
                for p, q in zip(points[1:], points[2:]):
                    self.walls.append(Wall(p, q, None, w.color, w.upper, w.lower, w.texture, start))
                    new.append(len(self.walls) - 1)
                    (px_, py_), (qx, qy) = self.vertices[p], self.vertices[q]
                    start += math.hypot(qx - px_, qy - py_)
            s.walls = new

    def link(self, split: bool = True) -> int:
        """Turn every edge two sectors share into an opening between them (splitting long walls
        where a room opens off part of them); gives back how many openings there are."""
        if split:
            self._split()
        owner: dict[tuple[int, int], tuple[int, int]] = {}
        for si, s in enumerate(self.sectors):
            for wi in s.walls:
                w = self.walls[wi]
                owner[(w.a, w.b)] = (si, wi)
        n = 0
        for si, s in enumerate(self.sectors):
            for wi in s.walls:
                w = self.walls[wi]
                other = owner.get((w.b, w.a))
                w.portal = other[0] if other is not None and other[0] != si else None
                n += w.portal is not None
        return n

    @classmethod
    def from_grid(cls, rows: Sequence[str], legend: Mapping[str, Mapping[str, Any]], cell: float = 2.0) -> "Level":
        """A level from rows of characters, one square sector ``cell`` units across per open
        cell. ``legend`` gives each character's room (``floor``, ``ceil``, ``floor_color``,
        ``ceil_color``, ``light``, ``sky``, ``name``, ``tag``) or, with a ``wall`` colour, makes it
        solid. Characters not in the legend are solid walls."""
        if cell <= 0:
            raise HearthValueError("cells must be more than 0 across", value=cell)
        level = cls()
        solid = {ch: spec for ch, spec in legend.items() if "wall" in spec}
        here: dict[tuple[int, int], int] = {}
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                spec = legend.get(ch)
                if spec is None or "wall" in spec:
                    continue
                pts = [(x * cell, y * cell), ((x + 1) * cell, y * cell), ((x + 1) * cell, (y + 1) * cell),
                       (x * cell, (y + 1) * cell)]
                kw = {k: spec[k] for k in ("floor", "ceil", "floor_color", "ceil_color", "light", "sky", "name", "tag",
                                           "floor_texture", "ceil_texture", "effect", "speed") if k in spec}
                here[(x, y)] = level.add_sector(pts, **kw)
        level.link(split=False)

        def ch_at(x: int, y: int) -> str:
            return rows[y][x] if 0 <= y < len(rows) and 0 <= x < len(rows[y]) else ""

        default = next(iter(solid.values()), {}).get("wall", "#8a7a68")
        for (x, y), si in here.items():                      # colour each wall by the block behind it
            for wi in level.sectors[si].walls:
                w = level.walls[wi]
                if w.portal is not None:
                    continue
                (ax, ay), (bx, by) = level.vertices[w.a], level.vertices[w.b]
                mx, my = (ax + bx) / 2 / cell, (ay + by) / 2 / cell
                nx = math.floor(mx + (0.5 if mx > x + 0.5 else -0.5 if mx < x + 0.5 else 0))
                ny = math.floor(my + (0.5 if my > y + 0.5 else -0.5 if my < y + 0.5 else 0))
                block = solid.get(ch_at(nx, ny), {})
                w.color = block.get("wall", default)
                w.texture = block.get("texture")
                w.offset = (ax + ay) % 64                    # each face lines up with the grid
        return level

    # -------------------------------------------------------------- asking
    def corners(self, s: int) -> list[tuple[float, float]]:
        """Sector ``s``'s corners, in order."""
        sec = self.sectors[s]
        return [self.vertices[self.walls[wi].a] for wi in sec.walls]

    def contains(self, s: int, x: float, y: float) -> bool:
        """Is point ``(x, y)`` inside sector ``s``?"""
        x0, y0, x1, y1 = self.sectors[s].bbox
        if not (x0 <= x <= x1 and y0 <= y <= y1):
            return False
        inside = False
        for wi in self.sectors[s].walls:
            w = self.walls[wi]
            (ax, ay), (bx, by) = self.vertices[w.a], self.vertices[w.b]
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                inside = not inside
        return inside

    def sector_at(self, x: float, y: float, near: int | None = None) -> int | None:
        """The sector at ``(x, y)`` (trying ``near`` and its neighbours first), or None outside."""
        if near is not None and 0 <= near < len(self.sectors):
            if self.contains(near, x, y):
                return near
            for wi in self.sectors[near].walls:
                p = self.walls[wi].portal
                if p is not None and self.contains(p, x, y):
                    return p
        for i in range(len(self.sectors)):
            if self.contains(i, x, y):
                return i
        return None

    def tagged(self, tag: str) -> list[int]:
        """The sectors with this ``tag`` (or, failing that, this ``name``)."""
        found = [i for i, s in enumerate(self.sectors) if s.tag == tag]
        return found or [i for i, s in enumerate(self.sectors) if s.name == tag]

    def neighbours(self, s: int) -> list[int]:
        """The sectors through sector ``s``'s openings."""
        return sorted({self.walls[wi].portal for wi in self.sectors[s].walls if self.walls[wi].portal is not None})

    def check(self) -> list[str]:
        """Problems: sectors with no openings when there are others, openings that are too
        short to see through, and so on (an empty list when it's fine)."""
        out = []
        for i, s in enumerate(self.sectors):
            if len(self.sectors) > 1 and not self.neighbours(i):
                out.append(f"sector {i}{' ' + s.name if s.name else ''} has no way in")
        return out


# ------------------------------------------------------------------ drawing
class SectorView:
    """Draws a :class:`Level` from a :class:`Camera` onto a pixel canvas.

    :param fog: the colour things fade to with distance (None: no fog)
    :param fog_start, fog_end: where fading starts and is complete
    :param sky: colours of the sky from its top to the horizon
    :param max_sectors: how many sectors one frame may draw (a guard against loops)
    """

    def __init__(self, level: Level, fog: str | None = "#08080c", fog_start: float = 4.0, fog_end: float = 40.0,
                 sky: Sequence[str] = ("#1a2a5a", "#6a8ac8"), max_sectors: int = 512):
        if fog_end <= fog_start:
            raise HearthValueError("fog_end must be beyond fog_start")
        self.level = level
        self.fog = fog
        self.fog_start, self.fog_end = float(fog_start), float(fog_end)
        self.sky = tuple(sky)
        for c in self.sky + ((fog,) if fog else ()):
            _rgb(c)
        self.max_sectors = max_sectors
        self._shades: dict[tuple[str, int], str] = {}
        self.depth: list[float] = []
        """After a draw: how far away the nearest wall is in each column (for sprites)."""
        self.drawn = 0
        """After a draw: how many sectors were drawn."""

    STEPS = 24

    def shade(self, color: str, depth: float, light: float = 1.0) -> str:
        """``color`` dimmed by ``light`` and faded into the fog by ``depth``."""
        f = 0.0
        if self.fog is not None and depth > self.fog_start:
            f = min(1.0, (depth - self.fog_start) / (self.fog_end - self.fog_start))
        step = round(f * self.STEPS)
        lit = round(max(0.0, min(1.0, light)) * self.STEPS)
        key = (color, step * 64 + lit)
        got = self._shades.get(key)
        if got is None:
            r, g, b = _rgb(color)
            k = lit / self.STEPS
            r, g, b = r * k, g * k, b * k
            if self.fog is not None and step:
                fr, fg, fb = _rgb(self.fog)
                t = step / self.STEPS
                r, g, b = r + (fr - r) * t, g + (fg - g) * t, b + (fb - b) * t
            got = self._shades[key] = _hex(r, g, b)
            if len(self._shades) > 20000:
                self._shades.clear()
        return got

    def _sky_column(self, H: int) -> list[str]:
        cols = self.sky
        if len(cols) == 1:
            return [cols[0]] * H
        out = []
        for y in range(H):
            t = y / max(1, H - 1) * (len(cols) - 1)
            i = min(len(cols) - 2, int(t))
            a, b = _rgb(cols[i]), _rgb(cols[i + 1])
            f = t - i
            out.append(_hex(*(a[k] + (b[k] - a[k]) * f for k in range(3))))
        return out

    def draw(self, canvas, cam: Camera, things: Sequence[Thing] = (), t: float = 0.0) -> None:
        """Draw the view from ``cam`` filling ``canvas``, with ``things`` standing about, at time
        ``t`` (for flickering lights and things' frames)."""
        lv = self.level
        W, H = canvas.width, canvas.height
        if W <= 0 or H <= 0:
            return
        px = canvas.px
        fx = (W / 2) / math.tan(math.radians(max(10.0, min(170.0, cam.fov))) / 2)
        fy = fx / canvas.aspect
        horizon = H / 2 + math.tan(math.radians(max(-60.0, min(60.0, cam.pitch)))) * fy
        a = math.radians(cam.angle)
        sin_a, cos_a = math.sin(a), math.cos(a)               # forward is (sin, -cos) with y down
        cx, cy, cz = cam.x, cam.y, cam.z
        ytop = [0] * W
        ybot = [H - 1] * W
        self.depth = depth = [math.inf] * W
        self.clips = clips = [[] for _ in range(W)]           # per column: (depth, top, bottom) after each wall
        sky = self._sky_column(H)
        shade = self.shade
        start = cam.sector if 0 <= cam.sector < len(lv.sectors) else lv.sector_at(cx, cy)
        if start is not None and not lv.contains(start, cx, cy):
            start = lv.sector_at(cx, cy, near=start) if lv.sector_at(cx, cy, near=start) is not None else start
        if start is not None:
            cx, cy = self._inside(start, cx, cy)
        if start is None:
            for x in range(W):
                px[x:W * H:W] = sky if self.fog is None else [self.fog] * H
            self.drawn = 0
            return
        self._cam = (cx, cy, cz, sin_a, cos_a, fx, fy, horizon)
        queue = deque([(start, 0, W - 1, 0)])
        seen: dict[int, int] = {}
        drawn = 0
        # each row's distance for a flat at height h: d = (h - cz) * fy / (horizon - y)
        while queue and drawn < self.max_sectors:
            si, sx1, sx2, hop = queue.popleft()
            seen[si] = seen.get(si, 0) + 1
            if seen[si] > 8 or hop > 128:
                continue
            drawn += 1
            sec = lv.sectors[si]
            ceil_h, floor_h = sec.ceil - cz, sec.floor - cz
            light = sec.light_at(t, si)
            ftex, ctex = sec.floor_texture, None if sec.sky else sec.ceil_texture
            for wi in sec.walls:
                w = lv.walls[wi]
                (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
                # to view space: across (right +) and along (forward +)
                dx1, dy1, dx2, dy2 = ax - cx, ay - cy, bx - cx, by - cy
                r1, z1 = dx1 * cos_a + dy1 * sin_a, dx1 * sin_a - dy1 * cos_a
                r2, z2 = dx2 * cos_a + dy2 * sin_a, dx2 * sin_a - dy2 * cos_a
                ex, ey = bx - ax, by - ay
                if dy1 * ex - dx1 * ey > 1e-9:                # the camera is behind this wall: it faces away
                    continue
                if z1 <= NEAR and z2 <= NEAR:
                    ll = ex * ex + ey * ey or 1e-12
                    tt = max(0.0, min(1.0, -(dx1 * ex + dy1 * ey) / ll))
                    if math.hypot(dx1 + ex * tt, dy1 + ey * tt) >= 2 * NEAR:
                        continue
                    if w.portal is not None:                  # stepping through an opening: what's beyond
                        queue.append((w.portal, sx1, sx2, hop + 1))     # fills what this room leaves
                        continue
                    flat = shade(w.color, NEAR, light)        # nose to a wall: it's all there is
                    for x in range(sx1, sx2 + 1):
                        if ytop[x] <= ybot[x]:
                            px[ytop[x] * W + x:(ybot[x] + 1) * W + x:W] = [flat] * (ybot[x] + 1 - ytop[x])
                            ytop[x], ybot[x] = H, -1
                            depth[x] = NEAR
                    continue
                # where it is on screen; an end at or behind the eye runs off that edge of the screen
                x1 = W / 2 + r1 * fx / z1 if z1 > NEAR else -math.inf
                x2 = W / 2 + r2 * fx / z2 if z2 > NEAR else math.inf
                if x1 >= x2 or x2 < sx1 or x1 > sx2 + 1:      # edge-on, or outside the window
                    continue
                bx0 = max(sx1, math.ceil(x1 - 0.5)) if x1 > -math.inf else sx1
                bx1 = min(sx2, math.ceil(x2 - 0.5) - 1) if x2 < math.inf else sx2
                if bx0 > bx1:
                    continue
                nb = lv.sectors[w.portal] if w.portal is not None else None
                dr, dz = r2 - r1, z2 - z1
                wall_c, up_c, low_c = w.color, w.upper or w.color, w.lower or w.color
                tex = w.texture
                wlen = math.hypot(bx - ax, by - ay)
                # side lighting: walls running north-south a touch darker
                side = 0.82 + 0.18 * abs(ex) / (math.hypot(ex, ey) or 1)
                lit = light * side
                if nb is not None:
                    n_ceil, n_floor = nb.ceil - cz, nb.floor - cz
                    sky_join = sec.sky and nb.sky
                for x in range(bx0, bx1 + 1):
                    rx = (x + 0.5 - W / 2) / fx                  # this column's ray: (rx, 1) in view space
                    den = dz * rx - dr
                    if abs(den) < 1e-12:
                        continue
                    s = (r1 - z1 * rx) / den                     # how far along the wall (0 at a, 1 at b)
                    z = z1 + s * dz                              # and how far along the ray it meets it
                    if z < NEAR:
                        z = NEAR
                    iz = 1 / z
                    top, bot = ytop[x], ybot[x]
                    if top > bot:
                        continue
                    k = fy * iz
                    ya = int(horizon - ceil_h * k)
                    yb = int(horizon - floor_h * k)
                    cya = top if ya < top else (bot + 1 if ya > bot + 1 else ya)
                    cyb = bot if yb > bot else (top - 1 if yb < top - 1 else yb)
                    # ceiling
                    if cya > top:
                        if sec.sky:
                            px[top * W + x:cya * W + x:W] = sky[top:cya]
                        elif ctex is not None:
                            px[top * W + x:cya * W + x:W] = self._flat(ctex, sec.ceil_color, ceil_h, top, cya, rx, light)
                        else:
                            px[top * W + x:cya * W + x:W] = [
                                shade(sec.ceil_color, ceil_h * fy / (horizon - yy) if horizon - yy > 0.5 else 1e9,
                                      light) for yy in range(top, cya)]
                    # floor
                    if cyb < bot:
                        if ftex is not None:
                            px[(cyb + 1) * W + x:(bot + 1) * W + x:W] = self._flat(ftex, sec.floor_color, floor_h,
                                                                                    cyb + 1, bot + 1, rx, light)
                        else:
                            px[(cyb + 1) * W + x:(bot + 1) * W + x:W] = [
                                shade(sec.floor_color, floor_h * fy / (horizon - yy) if yy - horizon > 0.5 else 1e9,
                                      light) for yy in range(cyb + 1, bot + 1)]
                    u = s * wlen + w.offset
                    if nb is None:
                        if cyb >= cya:
                            px[cya * W + x:(cyb + 1) * W + x:W] = (
                                [shade(wall_c, z, lit)] * (cyb + 1 - cya) if tex is None else
                                self._wall(tex, wall_c, u, sec.ceil, cya, cyb + 1, k, z, lit))
                        ytop[x], ybot[x] = H, -1
                        clips[x].append((z, H, -1))
                        if z < depth[x]:
                            depth[x] = z
                        continue
                    nya = int(horizon - n_ceil * k)
                    nyb = int(horizon - n_floor * k)
                    cnya = cya if nya < cya else (cyb + 1 if nya > cyb + 1 else nya)
                    cnyb = cyb if nyb > cyb else (cya - 1 if nyb < cya - 1 else nyb)
                    if cnya > cya:                            # the step down from a lower ceiling
                        if sky_join:
                            px[cya * W + x:cnya * W + x:W] = sky[cya:cnya]
                        else:
                            px[cya * W + x:cnya * W + x:W] = (
                                [shade(up_c, z, lit)] * (cnya - cya) if tex is None else
                                self._wall(tex, up_c, u, sec.ceil, cya, cnya, k, z, lit))
                    if cnyb < cyb:                            # the step up to a higher floor
                        px[(cnyb + 1) * W + x:(cyb + 1) * W + x:W] = (
                            [shade(low_c, z, lit)] * (cyb - cnyb) if tex is None else
                            self._wall(tex, low_c, u, nb.floor, cnyb + 1, cyb + 1, k, z, lit))
                    ytop[x] = max(cya, cnya)
                    ybot[x] = min(cyb, cnyb)
                    clips[x].append((z, ytop[x], ybot[x]))
                    if (cnya > cya or cnyb < cyb) and z < depth[x]:
                        depth[x] = z                         # a part-wall: sprites beyond are cut by the open part
                if nb is not None:
                    queue.append((w.portal, bx0, bx1, hop + 1))
        self.drawn = drawn
        if things:
            self.draw_things(canvas, cam, things, t)

    # ----------------------------------------------------------- textures
    def _flat(self, tex, color: str, h: float, y0: int, y1: int, rx: float, light: float) -> list[str]:
        """A column of floor (or ceiling) ``h`` above the eye, rows ``y0`` to ``y1``, textured."""
        cx, cy, cz, sin_a, cos_a, fx, fy, horizon = self._cam
        wdx, wdy = rx * cos_a + sin_a, rx * sin_a - cos_a       # the column's ray on the map, per unit ahead
        shade, sample = self.shade, tex.sample
        out = []
        for yy in range(y0, y1):
            dy = horizon - yy - 0.5
            d = h * fy / dy if abs(dy) > 1e-6 else 1e9
            if d <= 0 or d > 1e6:
                out.append(shade(color, 1e9, light))
                continue
            out.append(shade(sample(cx + d * wdx, cy + d * wdy) or color, d, light))
        return out

    def _wall(self, tex, color: str, u: float, top: float, y0: int, y1: int, k: float, z: float,
              light: float) -> list[str]:
        """A column of wall, rows ``y0`` to ``y1``, ``u`` along the texture, measured down from height
        ``top``; ``k`` pixels to a world unit at this distance."""
        cz, horizon = self._cam[2], self._cam[7]
        shade, sample = self.shade, tex.sample
        return [shade(sample(u, top - (cz + (horizon - yy - 0.5) / k)) or color, z, light) for yy in range(y0, y1)]

    # ------------------------------------------------------------- things
    def draw_things(self, canvas, cam: Camera, things: Sequence[Thing], t: float = 0.0) -> int:
        """Draw ``things`` into the view just drawn from ``cam`` (far ones first, each cut off by
        the walls, steps and ledges in front of it). Gives back how many were seen."""
        if not hasattr(self, "_cam") or not self.clips:
            return 0
        lv = self.level
        W, H = canvas.width, canvas.height
        px = canvas.px
        fx = (W / 2) / math.tan(math.radians(max(10.0, min(170.0, cam.fov))) / 2)
        fy = fx / canvas.aspect
        horizon = H / 2 + math.tan(math.radians(max(-60.0, min(60.0, cam.pitch)))) * fy
        sin_a, cos_a = math.sin(math.radians(cam.angle)), math.cos(math.radians(cam.angle))
        cx, cy, cz = cam.x, cam.y, cam.z
        seen = []
        for th in things:
            if not th.visible:
                continue
            dx, dy = th.x - cx, th.y - cy
            d = dx * sin_a - dy * cos_a
            if d <= NEAR:
                continue
            seen.append((d, dx * cos_a + dy * sin_a, th))
        seen.sort(key=lambda e: -e[0])
        shade = self.shade
        drawn = 0
        for d, r, th in seen:
            rows = th.art(t)
            if not rows or not rows[0]:
                continue
            cols = max(len(row) for row in rows)
            s = lv.sector_at(th.x, th.y)
            floor = lv.sectors[s].floor if s is not None else 0.0
            light = lv.sectors[s].light_at(t, s) if s is not None else 1.0
            wide = th.width * fx / d                             # pixels across
            tall = th.width * len(rows) / cols * fy / d          # world height, square art
            mid = W / 2 + r * fx / d
            feet = horizon - (floor + th.z - cz) * fy / d
            x0, x1 = mid - wide / 2, mid + wide / 2
            y0 = feet - tall
            if x1 < 0 or x0 >= W or feet < 0 or y0 >= H:
                continue
            drawn += 1
            for x in range(max(0, math.ceil(x0 - 0.5)), min(W - 1, math.ceil(x1 - 0.5) - 1) + 1):
                top, bot = 0, H - 1
                for cz_, ct, cb in self.clips[x]:                # the window left by walls in front of it
                    if cz_ >= d:
                        break
                    top, bot = ct, cb
                if top > bot:
                    continue
                col = min(cols - 1, int((x + 0.5 - x0) / wide * cols))
                ys, ye = max(top, math.ceil(y0 - 0.5)), min(bot, math.ceil(feet - 0.5) - 1)
                for yy in range(ys, ye + 1):
                    row = rows[min(len(rows) - 1, int((yy + 0.5 - y0) / tall * len(rows)))]
                    ch = row[col] if col < len(row) else "."
                    colour = th.palette.get(ch) if ch not in " ." else None
                    if colour:
                        px[yy * W + x] = shade(colour, d, light)
        return drawn

    EDGE = 1e-4

    def _inside(self, s: int, x: float, y: float) -> tuple[float, float]:
        """The point moved a hair into sector ``s`` when it sits on one of its walls (seen
        edge-on from there, the wall would hide the room beyond it)."""
        lv = self.level
        for wi in lv.sectors[s].walls:
            w = lv.walls[wi]
            (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
            ex, ey = bx - ax, by - ay
            ll = math.hypot(ex, ey)
            if ll < 1e-12:
                continue
            t = max(0.0, min(1.0, ((x - ax) * ex + (y - ay) * ey) / (ll * ll)))
            if math.hypot(x - ax - ex * t, y - ay - ey * t) < self.EDGE:
                x, y = x - ey / ll * 2 * self.EDGE, y + ex / ll * 2 * self.EDGE   # inward, for clockwise walls
        return x, y

    def project(self, canvas, cam: Camera, x: float, y: float, z: float) -> tuple[float, float, float] | None:
        """Where world point ``(x, y, z)`` lands on ``canvas``: ``(px, py, distance)``, or None
        behind the camera."""
        W, H = canvas.width, canvas.height
        fx = (W / 2) / math.tan(math.radians(max(10.0, min(170.0, cam.fov))) / 2)
        fy = fx / canvas.aspect
        horizon = H / 2 + math.tan(math.radians(max(-60.0, min(60.0, cam.pitch)))) * fy
        a = math.radians(cam.angle)
        dx, dy = x - cam.x, y - cam.y
        r, d = dx * math.cos(a) + dy * math.sin(a), dx * math.sin(a) - dy * math.cos(a)
        if d <= NEAR:
            return None
        return W / 2 + r * fx / d, horizon - (z - cam.z) * fy / d, d


# ----------------------------------------------------------------- textures
def _texture(rows: list[str], palette: dict[str, str], size: float):
    from ..term.mode7 import Texture
    return Texture(rows, palette, scale=size / max(len(rows[0]), 1))


def _noise(i: int, j: int, seed: int) -> float:
    h = ((i * 374761393 + j * 668265263 + seed * 2246822519) & 0xFFFFFFFF) * 1274126177 & 0xFFFFFFFF
    return (h >> 8) / float(1 << 24)


def bricks(colors: Sequence[str] = ("#9a5a3a", "#8a4a30", "#a8684a", "#5a4a40"), size: float = 2.0,
           seed: int = 1):
    """A brick wall texture (three brick shades and the mortar), ``size`` world units across."""
    a, b, c, mortar = colors
    rows = []
    for y in range(16):
        course, k = divmod(y, 4)
        row = ""
        for x in range(16):
            if k == 3:
                row += "m"
                continue
            shifted = (x + (4 if course % 2 else 0)) % 16
            if shifted % 8 == 7:
                row += "m"
                continue
            n = _noise(shifted // 8 + course * 3, 0, seed)
            row += "abc"[int(n * 3) % 3] if _noise(x, y, seed) > 0.12 else "c"
        rows.append(row)
    return _texture(rows, {"a": a, "b": b, "c": c, "m": mortar}, size)


def brickwork(colors: Sequence[str] = ("#9a5638", "#86462e", "#ac6a48", "#33261f"), size: float = 2.0,
              seed: int = 6):
    """Bricks that stand out from the wall: finer than :func:`bricks`, each with a lit top and left
    edge and a shadow underneath, no two quite alike (three brick shades and the mortar). For
    walls and columns seen close to, where :func:`bricks` looks flat."""
    from ..term.chroma import mix
    *tones, mortar = colors
    palette = {"m": mortar}
    for i, tone in enumerate(tones):
        for ch, c in zip("lfws", (mix(tone, "#ffe8d0", 0.28), tone, mix(tone, mortar, 0.2),
                                       mix(tone, mortar, 0.6))):
            palette[chr(65 + "lfws".index(ch) * 3 + i)] = c
    rows = []
    for y in range(24):                                            # four courses, two bricks to each
        course, k = divmod(y, 6)
        row = ""
        for x in range(32):
            brick, j = divmod((x + (8 if course % 2 else 0)) % 32, 16)
            if k == 5 or j == 15:
                row += "m"
                continue
            tone = (brick + course * 2 + course // 2 + seed) % len(tones)
            n = _noise(x, y, seed)
            kind = 3 if k == 4 or j == 14 else 0 if k == 0 or j == 0 else 2 if n > 0.8 else 1
            row += chr(65 + kind * 3 + tone)
        rows.append(row)
    return _texture(rows, palette, size)


def flagstones(colors: Sequence[str] = ("#6a6660", "#5a5650", "#78746c", "#3a3834"), size: float = 2.0,
               seed: int = 2):
    """A stone floor (or wall) of uneven slabs."""
    a, b, c, joint = colors
    rows = []
    for y in range(16):
        row = ""
        for x in range(16):
            if y % 8 == 7 or (x + (3 if y // 8 else 0)) % 8 == 7:
                row += "j"
                continue
            slab = _noise((x + (3 if y // 8 else 0)) // 8, y // 8, seed)
            n = _noise(x, y, seed + 5)
            row += "c" if n > 0.92 else ("a" if slab < 0.5 else "b")
        rows.append(row)
    return _texture(rows, {"a": a, "b": b, "c": c, "j": joint}, size)


def planks(colors: Sequence[str] = ("#7a5a3a", "#6a4a2e", "#8a6a48", "#3a2a1c"), size: float = 2.0,
           seed: int = 3):
    """Wooden boards with their grain."""
    a, b, c, gap = colors
    rows = []
    for y in range(16):
        row = ""
        for x in range(16):
            board = x // 4
            if x % 4 == 3 or (y + board * 5) % 16 == 0:
                row += "g"
                continue
            n = _noise(x, y // 3 + board * 7, seed)
            row += "c" if n > 0.85 else ("a" if (board + seed) % 2 else "b")
        rows.append(row)
    return _texture(rows, {"a": a, "b": b, "c": c, "g": gap}, size)


def grass(colors: Sequence[str] = ("#3a6a2a", "#4a7a32", "#2e5a22", "#5a8a3a"), size: float = 2.0, seed: int = 4):
    """A speckled lawn."""
    rows = ["".join("abcd"[min(3, int(_noise(x, y, seed) ** 1.6 * 4))] for x in range(16)) for y in range(16)]
    return _texture(rows, dict(zip("abcd", colors)), size)


# ------------------------------------------------------------------ moving
class Mover:
    """Someone walking the level: walls stop them, they slide along them, climb steps up to
    ``step`` high, can't pass where the gap between floor and ceiling is under ``height``, and
    fall down drops. ``eye`` is how high their eyes are above the floor."""

    def __init__(self, level: Level, x: float, y: float, angle: float = 0.0, eye: float = 1.6,
                 height: float = 1.8, step: float = 0.6, radius: float = 0.3, fov: float = 75.0):
        s = level.sector_at(x, y)
        if s is None:
            raise HearthValueError(f"({x}, {y}) isn't inside any sector")
        self.level = level
        self.x, self.y = float(x), float(y)
        self.sector = s
        self.angle = float(angle) % 360
        self.pitch = 0.0
        self.eye, self.height, self.step, self.radius = eye, height, step, radius
        self.z = level.sectors[s].floor               # feet
        self.vz = 0.0
        self.fov = fov

    @property
    def camera(self) -> Camera:
        """The camera at their eyes."""
        return Camera(self.x, self.y, self.z + self.eye, self.angle, self.pitch, self.fov, self.sector)

    def turn(self, degrees: float) -> None:
        """Turn clockwise (right) by ``degrees``."""
        self.angle = (self.angle + degrees) % 360

    def look(self, degrees: float) -> None:
        """Look up (+) or down (−), within ±50°."""
        self.pitch = max(-50.0, min(50.0, self.pitch + degrees))

    def _fits(self, s: int, z: float) -> bool:
        sec = self.level.sectors[s]
        return sec.floor - z <= self.step + 1e-9 and sec.ceil - max(z, sec.floor) >= self.height - 1e-9

    def _blocked(self, x0: float, y0: float, x1: float, y1: float) -> tuple[int | None, tuple[float, float] | None]:
        """Walking from one point to another: the sector it ends in, or None and the wall's
        direction when a wall (or a step too high) is in the way."""
        lv = self.level
        s = self.sector
        for _ in range(16):
            crossed = None
            for wi in lv.sectors[s].walls:
                w = lv.walls[wi]
                (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
                ex, ey = bx - ax, by - ay
                before = (x0 - ax) * ey - (y0 - ay) * ex      # > 0: the far side of a clockwise wall
                after = (x1 - ax) * ey - (y1 - ay) * ex
                if before > 1e-12 or after <= 1e-12:            # not going out through this wall's line
                    continue
                d = (x1 - x0) * ey - (y1 - y0) * ex
                if abs(d) < 1e-12:
                    continue
                u = ((ax - x0) * (y1 - y0) - (ay - y0) * (x1 - x0)) / d
                if -1e-9 <= u <= 1 + 1e-9:
                    crossed = w
                    break
            if crossed is None:
                return s, None
            if crossed.portal is None or not self._fits(crossed.portal, self._base()):
                (ax, ay), (bx, by) = lv.vertices[crossed.a], lv.vertices[crossed.b]
                return None, (bx - ax, by - ay)
            s = crossed.portal
        return s, None

    def _base(self) -> float:
        """Where their feet count as being for steps (the floor, while still climbing to it)."""
        return max(self.z, self.level.sectors[self.sector].floor)

    def _clear(self, x: float, y: float, s: int) -> bool:
        """Is a body of ``radius`` at ``(x, y)`` clear of the walls it can't pass?"""
        lv = self.level
        r = self.radius
        z = self._base()
        for si in [s] + lv.neighbours(s):
            for wi in lv.sectors[si].walls:
                w = lv.walls[wi]
                if w.portal is not None and self._fits(w.portal, z) and self._fits(si, z):
                    continue
                (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
                ex, ey = bx - ax, by - ay
                ll = ex * ex + ey * ey or 1e-12
                t = max(0.0, min(1.0, ((x - ax) * ex + (y - ay) * ey) / ll))
                if math.hypot(x - ax - ex * t, y - ay - ey * t) < r - 1e-9:
                    return False
        return True

    def walk(self, forward: float = 0.0, right: float = 0.0) -> bool:
        """Move ``forward`` and ``right`` (world units) from where they face; slides along walls.
        True if they moved at all."""
        a = math.radians(self.angle)
        dx = math.sin(a) * forward + math.cos(a) * right
        dy = -math.cos(a) * forward + math.sin(a) * right
        return self.move(dx, dy)

    def move(self, dx: float, dy: float) -> bool:
        """Move by ``(dx, dy)`` on the map, sliding along walls."""
        for _ in range(3):
            if abs(dx) < 1e-9 and abs(dy) < 1e-9:
                return False
            nx, ny = self.x + dx, self.y + dy
            s, wall = self._blocked(self.x, self.y, nx, ny)
            if s is not None and self._clear(nx, ny, s):
                self.x, self.y, self.sector = nx, ny, s
                return True
            if wall is None:                              # too close to a wall corner: try each axis
                if abs(dx) > abs(dy):
                    dx, dy = dx, 0.0
                else:
                    dx, dy = 0.0, dy
                continue
            ex, ey = wall
            ll = ex * ex + ey * ey or 1e-12
            k = (dx * ex + dy * ey) / ll * 0.98                 # slide along the wall
            dx, dy = ex * k, ey * k
        return False

    def facing(self, reach: float = 1.5) -> tuple[int, int] | None:
        """The wall straight ahead within ``reach`` (through openings you could walk through), as
        ``(wall index, sector it belongs to)``, or None. What :meth:`Machines.use` presses."""
        lv = self.level
        a = math.radians(self.angle)
        x0, y0 = self.x, self.y
        x1, y1 = x0 + math.sin(a) * reach, y0 - math.cos(a) * reach
        s = self.sector
        for _ in range(16):
            hit = None
            for wi in lv.sectors[s].walls:
                w = lv.walls[wi]
                (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
                ex, ey = bx - ax, by - ay
                before = (x0 - ax) * ey - (y0 - ay) * ex
                after = (x1 - ax) * ey - (y1 - ay) * ex
                if before > 1e-12 or after <= 1e-12:
                    continue
                d = (x1 - x0) * ey - (y1 - y0) * ex
                if abs(d) < 1e-12:
                    continue
                u = ((ax - x0) * (y1 - y0) - (ay - y0) * (x1 - x0)) / d
                if -1e-9 <= u <= 1 + 1e-9:
                    hit = wi
                    break
            if hit is None:
                return None
            w = lv.walls[hit]
            if w.portal is None or not self._fits(w.portal, self._base()):
                return hit, s
            s = w.portal                                  # open: look on through
        return None

    def update(self, dt: float, gravity: float = 20.0, climb: float = 8.0) -> None:
        """Climb steps smoothly and fall down drops."""
        floor = self.level.sectors[self.sector].floor
        if self.z < floor:
            self.z = min(floor, self.z + max(climb * dt, (floor - self.z) * min(1.0, climb * dt)))
            self.vz = 0.0
        elif self.z > floor:
            self.vz -= gravity * dt
            self.z = max(floor, self.z + self.vz * dt)
            if self.z == floor:
                self.vz = 0.0


# ----------------------------------------------------------------- machines
@dataclass(eq=False)
class Door:
    """A sector whose ceiling comes down to its floor to close it. :meth:`Machines.door` makes
    one. ``state`` is ``"closed"``, ``"opening"``, ``"open"`` or ``"closing"``; it waits ``wait``
    seconds open, then closes (``wait=None``: stays open), and opens again if someone is under
    it. ``key`` is needed to open it, when set; ``by_hand=False`` doors open only when the game
    says (:meth:`Machines.start`)."""
    sector: int
    open_to: float
    speed: float = 2.5
    wait: float | None = 3.0
    key: str | None = None
    state: str = "closed"
    timer: float = 0.0
    by_hand: bool = True


@dataclass(eq=False)
class Lift:
    """A sector whose floor rises from ``low`` to ``high`` when someone steps on it at the
    bottom (or it's used, or :meth:`Machines.start` is called), waits ``wait`` seconds there,
    then comes back down."""
    sector: int
    low: float
    high: float
    speed: float = 2.0
    wait: float = 2.0
    state: str = "down"
    timer: float = 0.0


class Machines:
    """The moving parts of a level: doors, lifts, things that happen when you walk into a
    room, and switches on walls::

        machines = Machines(level)
        machines.door(level.tagged("crypt door")[0], key="iron")
        machines.lift(level.tagged("lift")[0], high=3.5)
        machines.on_enter("crypt", lambda who, s: say("It's cold down here."), once=True)
        machines.on_use("lever", lambda who, wall: machines.start("gate"))

        said = machines.use(you, keys={"iron"})       # space: open what's ahead, press a switch
        machines.update(dt, [you])                    # move them, and carry people on lifts

    ``on_change(event, thing)`` hears ``"opening"``, ``"closing"``, ``"locked"``, ``"rising"`` and
    ``"lowering"`` (for sounds)."""

    def __init__(self, level: Level, on_change=None):
        self.level = level
        self.doors: dict[int, Door] = {}
        self.lifts: dict[int, Lift] = {}
        self.on_change = on_change
        self._enter: list[tuple[Any, Any, bool]] = []
        self._use: list[tuple[Any, Any]] = []
        self._where: dict[int, int] = {}
        self._group: dict[int, tuple[int, ...]] = {}

    def _sectors(self, where) -> list[int]:
        if isinstance(where, int):
            return [where]
        return self.level.tagged(str(where))

    def _tell(self, event: str, thing: Any) -> None:
        if self.on_change is not None:
            self.on_change(event, thing)

    # ------------------------------------------------------------- making
    def _beside(self, group: Sequence[int]) -> list[int]:
        """The sectors next to a group of them (not in it)."""
        inside = set(group)
        return sorted({n for s in group for n in self.level.neighbours(s) if n not in inside})

    def _join(self, group: Sequence[int]) -> None:
        for s in group:
            self._group[s] = tuple(group)

    def door(self, sector, open_to: float | None = None, speed: float = 2.5, wait: float | None = 3.0,
             key: str | None = None, start_open: bool = False, by_hand: bool = True) -> Door:
        """Make ``sector`` a door: an index, or a tag or name. Every sector with that tag becomes
        part of one door, opening and closing together (a wide doorway made of grid cells). It
        opens to ``open_to`` (the lowest ceiling beside it, less a little, by default) and starts
        closed. ``by_hand=False``: using it does nothing (it says ``"shut"``); the game opens it
        with :meth:`start`. Gives back the (first) :class:`Door`."""
        group = self._sectors(sector)
        if not group:
            raise HearthValueError(f"no sector {sector!r} to make a door")
        lv = self.level
        if open_to is None:
            beside = [lv.sectors[n].ceil for n in self._beside(group)] or [lv.sectors[group[0]].ceil]
            open_to = min(beside) - 0.05
        if any(open_to <= lv.sectors[s].floor for s in group):
            raise HearthValueError("a door must open above its floor", value=open_to)
        made = []
        for s in group:
            d = Door(s, float(open_to), speed, wait, key, "open" if start_open else "closed", by_hand=by_hand)
            lv.sectors[s].ceil = d.open_to if start_open else lv.sectors[s].floor
            self.doors[s] = d
            made.append(d)
        self._join(group)
        return made[0]

    def lift(self, sector, low: float | None = None, high: float | None = None, speed: float = 2.0,
             wait: float = 2.0) -> Lift:
        """Make ``sector`` (an index, tag or name) a lift between ``low`` (its floor now) and
        ``high`` (the highest floor beside it). Like doors, every sector with the tag rises and
        falls together. Gives back the (first) :class:`Lift`."""
        group = self._sectors(sector)
        if not group:
            raise HearthValueError(f"no sector {sector!r} to make a lift")
        lv = self.level
        low = lv.sectors[group[0]].floor if low is None else float(low)
        if high is None:
            high = max([lv.sectors[n].floor for n in self._beside(group)] + [low])
        if high <= low:
            raise HearthValueError("a lift's top must be above its bottom", value=high)
        made = []
        for s in group:
            lv.sectors[s].floor = low
            lift = Lift(s, low, float(high), speed, wait)
            self.lifts[s] = lift
            made.append(lift)
        self._join(group)
        return made[0]

    def on_enter(self, where, fn, once: bool = False) -> None:
        """Call ``fn(mover, sector)`` when someone walks into ``where`` (a sector index, tag or
        name)."""
        self._enter.append((where, fn, once))

    def on_use(self, where, fn) -> None:
        """Call ``fn(mover, wall)`` when someone uses a wall: ``where`` is a wall index, or a
        sector's tag or name for any of its walls (a switch)."""
        self._use.append((where, fn))

    # ------------------------------------------------------------- using
    def start(self, where) -> None:
        """Open doors and start lifts at ``where`` (a sector index, tag or name), and the rest of
        their door or lift."""
        for s in sorted({g for s in self._sectors(where) for g in self._group.get(s, (s,))}):
            if s in self.doors and self.doors[s].state in ("closed", "closing"):
                self.doors[s].state = "opening"
                self._tell("opening", self.doors[s])
            if s in self.lifts and self.lifts[s].state == "down":
                self.lifts[s].state, self.lifts[s].timer = "rising", 0.0
                self._tell("rising", self.lifts[s])

    def use(self, mover: "Mover", keys=(), reach: float = 1.5) -> str | None:
        """``mover`` uses what's in front of them: a door opens (or says it's locked), a lift
        starts, a switch runs its ``on_use``. Gives back what happened (``"shut"`` for a door only
        the game opens), or None."""
        hit = mover.facing(reach)
        if hit is None:
            return None
        wi, s = hit
        w = self.level.walls[wi]
        for where, fn in self._use:
            if where == wi or (isinstance(where, str) and s in self.level.tagged(where)):
                fn(mover, wi)
                return "used"
        target = w.portal if w.portal is not None else None
        if target in self.doors:
            d = self.doors[target]
            if not d.by_hand and d.state in ("closed", "closing"):
                self._tell("locked", d)
                return "shut"
            if d.key and d.key not in set(keys):
                self._tell("locked", d)
                return f"locked: needs the {d.key} key"
            if d.state in ("closed", "closing"):
                self.start(target)
                return "opening"
            if d.state == "open":
                for g in self._group.get(target, (target,)):
                    self.doors[g].timer = 0.0
            return None
        if target in self.lifts and self.lifts[target].state == "down":
            self.start(target)
            return "rising"
        return None

    # ------------------------------------------------------------ moving
    def update(self, dt: float, movers: Sequence["Mover"] = ()) -> None:
        """Move doors and lifts on by ``dt`` seconds, carry ``movers`` standing on lifts, reopen
        doors closing on someone, and run ``on_enter`` for those who changed room."""
        lv = self.level
        inside = {m.sector for m in movers}
        for d in self.doors.values():
            sec = lv.sectors[d.sector]
            if d.state == "opening":
                sec.ceil = min(d.open_to, sec.ceil + d.speed * dt)
                if sec.ceil >= d.open_to:
                    d.state, d.timer = "open", 0.0
            elif d.state == "open" and d.wait is not None:
                d.timer += dt
                if d.timer >= d.wait and not inside & set(self._group.get(d.sector, (d.sector,))):
                    d.state = "closing"
                    self._tell("closing", d)
            elif d.state == "closing":
                if d.sector in inside or any(self._near(m, d.sector) for m in movers):
                    self.start(d.sector)                  # someone's in the way
                    continue
                sec.ceil = max(sec.floor, sec.ceil - d.speed * dt)
                if sec.ceil <= sec.floor:
                    d.state = "closed"
        for lift in self.lifts.values():
            sec = lv.sectors[lift.sector]
            riders = [m for m in movers if m.sector == lift.sector]
            if lift.state == "down":
                if riders:
                    lift.timer += dt
                    if lift.timer >= 0.4:                 # a moment to step on properly
                        self.start(lift.sector)
                else:
                    lift.timer = 0.0
            elif lift.state == "rising":
                sec.floor = min(lift.high, sec.floor + lift.speed * dt)
                if sec.floor >= lift.high:
                    lift.state, lift.timer = "up", 0.0
            elif lift.state == "up":
                lift.timer += dt
                if lift.timer >= lift.wait:
                    lift.state = "lowering"
                    self._tell("lowering", lift)
            elif lift.state == "lowering":
                sec.floor = max(lift.low, sec.floor - lift.speed * dt)
                if sec.floor <= lift.low:
                    lift.state, lift.timer = "down", 0.0
            for m in riders:                              # carried: feet on the floor
                if lift.state in ("rising", "lowering", "up"):
                    m.z, m.vz = sec.floor, 0.0
        for m in movers:
            was = self._where.get(id(m))
            self._where[id(m)] = m.sector
            if was is None or was == m.sector:
                continue
            keep = []
            for where, fn, once in self._enter:
                if m.sector in self._sectors(where):
                    fn(m, m.sector)
                    if once:
                        continue
                keep.append((where, fn, once))
            self._enter = keep

    def _near(self, m: "Mover", s: int) -> bool:
        """Is ``m`` so close to sector ``s`` that a door coming down would catch them?"""
        lv = self.level
        for wi in lv.sectors[s].walls:
            (ax, ay), (bx, by) = lv.vertices[lv.walls[wi].a], lv.vertices[lv.walls[wi].b]
            ex, ey = bx - ax, by - ay
            ll = ex * ex + ey * ey or 1e-12
            t = max(0.0, min(1.0, ((m.x - ax) * ex + (m.y - ay) * ey) / ll))
            if math.hypot(m.x - ax - ex * t, m.y - ay - ey * t) < m.radius:
                return True
        return False


__all__ = ["Camera", "Door", "EFFECTS", "Level", "Lift", "Machines", "Mover", "NEAR", "Sector", "SectorView",
           "Thing", "Wall", "bricks", "flagstones", "grass", "planks"]
