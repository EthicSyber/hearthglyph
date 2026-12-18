"""Collision and physics for a :class:`~hearthglyph.engine.entities.World`: boxes against tiles and
solid things, gravity and jumping, moving platforms, triggers and raycasts.

Things move as boxes that never overlap a wall. Each step a body falls by gravity, then moves
across and then up or down, stopping exactly at the first tile or :class:`Solid` in its way (it
can't pass through a wall however fast it goes). What it bumped into is kept on its
:class:`Body`: ``on_ground``, ``wall``, ``on_ceiling``, the platform it stands on::

    from hearthglyph.engine import World, Position, Velocity, Box, Sprite
    from hearthglyph.engine.physics import Physics, Tiles, Body, Solid, Patrol, Trigger

    tiles = Tiles([
        "                    ",
        "        ====        ",     # = is a one-way floor: jump up through it, land on it
        "#                  #",
        "####################",     # # is solid
    ])
    physics = Physics(tiles, gravity=60).attach(world)     # replaces the movement system
    hero = world.spawn(Position(2, 0), Box(1, 2), Body(), Velocity(), Sprite("@"))
    lift = world.spawn(Position(12, 2), Box(4, 1), Solid(), Patrol([(12, 2), (12, -6)], speed=3))

    physics.jump(hero, 22)        # on the ground, just off it (coyote time) or just before landing
    physics.cut_jump(hero)        # key let go early: a shorter jump
    physics.drop(hero)            # down through a one-way floor
    hit = physics.raycast(2, 1, 1, 0)    # what's to the right: a Hit with x, y, distance, normal

Without gravity (``Body(gravity=0)``) the same collisions suit top-down games. Everything runs
in a fixed order on the fixed timestep, so the same input gives the same game.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError, StateError
from ..term.buffer import Surface
from .entities import Entity, Position, Velocity, World
from .spatial import overlaps

EPS = 1e-9
SOLID = "solid"
ONE_WAY = "one_way"
KINDS = (SOLID, ONE_WAY)


# ------------------------------------------------------------------------------- tiles
class Tiles:
    """A grid of tiles that bodies collide with: each tile is solid, one-way or open.

    :param rows: rows of characters; ``legend`` says what each means (``#`` solid, ``=``
        one-way, anything else open)
    :param size: a tile's width and height in world units (1 × 1: a tile is a cell)
    :param outside: what lies beyond the edges: ``None`` (open, the default) or ``"solid"``
    :param ask: instead of rows, a function ``(tx, ty) -> "solid" | "one_way" | None`` for
        tiles worked out on the fly (a generated world, another map type)
    """

    def __init__(self, rows: Sequence[str] | None = None, *, legend: dict[str, str | None] | None = None,
                 size: tuple[float, float] = (1.0, 1.0), outside: str | None = None,
                 ask: Callable[[int, int], str | None] | None = None):
        tw, th = size
        if min(tw, th) <= 0:
            raise HearthValueError(f"tile size must be more than 0, got {size!r}", value=size)
        if outside not in (None, *KINDS):
            raise HearthValueError(f"outside must be None, 'solid' or 'one_way', got {outside!r}", value=outside)
        self.tw, self.th = float(tw), float(th)
        self.outside = outside
        self.legend = dict(legend) if legend is not None else {"#": SOLID, "=": ONE_WAY}
        for ch, kind in self.legend.items():
            if kind not in (None, *KINDS):
                raise HearthValueError(f"legend {ch!r}: a tile is 'solid', 'one_way' or None, got {kind!r}")
        self._ask = ask
        rows = list(rows or [])
        self.height = len(rows)
        self.width = max((len(r) for r in rows), default=0)
        self._cells: list[list[str | None]] = [[self.legend.get(ch) for ch in r.ljust(self.width)] for r in rows]

    @classmethod
    def from_map(cls, tilemap: Any, size: tuple[float, float] = (1.0, 1.0), outside: str | None = SOLID) -> "Tiles":
        """Tiles from any map with ``width``, ``height`` and ``walkable(x, y)`` (such as a realm
        TileMap): what can't be walked on is solid."""
        t = cls(size=size, outside=outside)
        t.width, t.height = tilemap.width, tilemap.height
        t._cells = [[None if tilemap.walkable(x, y) else SOLID for x in range(t.width)] for y in range(t.height)]
        return t

    @staticmethod
    def read(path: Any) -> tuple[list[str], dict[str, str | None] | None]:
        """Rows (and a legend, if the file has one) from a level file: plain text, one row a
        line (after any ``; key: value`` detail lines, see :class:`~.leveledit.LevelFile`), or
        JSON ``{"rows": [...], "legend": {"#": "solid", "=": "one_way"}}``.

        :raises StorageError: the file can't be read
        :raises CorruptSaveError: JSON that isn't a level
        """
        import json
        from pathlib import Path
        from ..errors import CorruptSaveError, StorageError
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        if path.suffix.lower() != ".json":
            from .leveledit import LevelFile
            return LevelFile.parse(text).rows, None
        try:
            data = json.loads(text)
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't valid JSON", cause=e, path=str(path)) from e
        rows = data.get("rows") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
            raise CorruptSaveError(f"{path.name} has no rows", hint='a level is {"rows": ["#  #", "####"]}',
                                   path=str(path))
        legend = data.get("legend")
        if legend is not None and not isinstance(legend, dict):
            raise CorruptSaveError(f"{path.name}: the legend should map characters to kinds", path=str(path))
        return rows, legend

    @classmethod
    def load(cls, path: Any, **kw: Any) -> "Tiles":
        """Tiles from a level file (see :meth:`read`); ``kw`` as for :class:`Tiles`. A legend in
        the file is used unless ``legend=`` is given."""
        rows, legend = cls.read(path)
        if legend is not None and "legend" not in kw:
            kw["legend"] = legend
        return cls(rows, **kw)

    def replace(self, rows: Sequence[str], legend: dict[str, str | None] | None = None) -> None:
        """New rows in place (a level edited while the game runs): everything holding these
        tiles sees the change."""
        if self._ask is not None:
            raise StateError("these tiles come from a function: change what it returns")
        new = Tiles(rows, legend=legend if legend is not None else self.legend, size=(self.tw, self.th),
                    outside=self.outside)
        self.legend, self.width, self.height, self._cells = new.legend, new.width, new.height, new._cells

    def get(self, tx: int, ty: int) -> str | None:
        """What the tile at column ``tx``, row ``ty`` is: ``"solid"``, ``"one_way"`` or None."""
        if self._ask is not None:
            return self._ask(tx, ty)
        if 0 <= ty < self.height and 0 <= tx < self.width:
            return self._cells[ty][tx]
        return self.outside

    def set(self, tx: int, ty: int, kind: str | None) -> None:
        """Change a tile (a door opening, a block breaking). The grid grows to fit."""
        if kind not in (None, *KINDS):
            raise HearthValueError(f"a tile is 'solid', 'one_way' or None, got {kind!r}", value=kind)
        if self._ask is not None:
            raise StateError("these tiles come from a function: change what it returns")
        if tx < 0 or ty < 0:
            raise HearthValueError(f"tile ({tx}, {ty}) is off the grid")
        while ty >= self.height:
            self._cells.append([None] * self.width)
            self.height += 1
        if tx >= self.width:
            for row in self._cells:
                row.extend([None] * (tx + 1 - self.width))
            self.width = tx + 1
        self._cells[ty][tx] = kind

    def at(self, x: float, y: float) -> str | None:
        """The tile under the world point ``x, y``."""
        return self.get(math.floor(x / self.tw), math.floor(y / self.th))

    def solid_at(self, x: float, y: float) -> bool:
        return self.at(x, y) == SOLID

    def draw(self, s: Surface, origin: tuple[float, float] = (0.0, 0.0),
             look: dict[str, Any] | None = None, t: float = 0.0) -> None:
        """Draw the tiles that are on screen (one cell per tile at size 1 × 1). ``look`` maps a
        kind to ``(glyph, style)``, or to something animated (a
        :class:`~hearthglyph.term.weather.TileAnim`, or any ``fn(x, y, t)``) drawn at ``t``."""
        look = look or {SOLID: ("█", "#5a4c43"), ONE_WAY: ("▔", "#c8a060")}
        ox, oy = origin
        for cy in range(s.height):
            for cx in range(s.width):
                kind = self.at(cx + ox, cy + oy)
                if kind in look:
                    got = look[kind]
                    ch, st = got(int(cx + ox), int(cy + oy), t) if callable(got) else got
                    s.text(cx, cy, ch, st)

    def __repr__(self) -> str:
        return f"Tiles({self.width}×{self.height}, tile {self.tw:g}×{self.th:g})"


# ------------------------------------------------------------------------------- parts
@dataclass
class Body:
    """A thing that moves under physics: falls, lands, bumps into walls, rides platforms.

    :param gravity: how strongly gravity pulls it (1 normal, 0 none: top-down games, flying things)
    :param bounce: speed kept on hitting something (0 stops dead, 0.8 a lively ball)
    :param max_fall: fastest fall in units a second (``None``: the Physics setting)
    :param solid: stopped by tiles and solids (False: a ghost that passes through)
    :param coyote: seconds after walking off an edge in which a jump still works
    :param buffer: seconds a jump pressed just before landing is remembered

    Physics keeps the rest up to date: ``on_ground``, ``on_ceiling``, ``wall`` (-1 left,
    1 right, 0 none), ``ground`` (the id of the solid stood on), ``air_time`` and ``crushed``.
    """
    gravity: float = 1.0
    bounce: float = 0.0
    max_fall: float | None = None
    solid: bool = True
    coyote: float = 0.1
    buffer: float = 0.1
    on_ground: bool = False
    on_ceiling: bool = False
    wall: int = 0
    ground: int | None = None
    air_time: float = 0.0
    crushed: bool = False
    jump_wait: float = field(default=0.0, repr=False)
    jump_speed: float = field(default=0.0, repr=False)
    jumped: bool = field(default=False, repr=False)
    dropping: float = field(default=0.0, repr=False)


@dataclass
class Solid:
    """Bodies can't pass into this entity's box: a wall, a crate, a moving platform.

    With ``one_way`` they can come up through it from below and stand on it.
    Give it a :class:`~hearthglyph.engine.entities.Velocity` or a :class:`Patrol` to move it:
    it carries what stands on it and pushes what's in its way."""
    one_way: bool = False


@dataclass
class Trigger:
    """An area that reports bodies touching it (coins, spikes, doors, checkpoints) without blocking them."""
    once: bool = False


@dataclass
class Patrol:
    """Moves an entity along ``points`` at ``speed`` units a second: back and forth, or round
    and round with ``loop``, resting ``wait`` seconds at each point. Moving platforms, guards."""
    points: list[tuple[float, float]]
    speed: float = 4.0
    loop: bool = False
    wait: float = 0.0
    index: int = 1
    direction: int = 1
    resting: float = 0.0

    def __post_init__(self):
        self.points = [(float(x), float(y)) for x, y in self.points]
        if len(self.points) < 2:
            raise HearthValueError("a patrol needs at least two points")
        if self.speed <= 0:
            raise HearthValueError(f"patrol speed must be more than 0, got {self.speed!r}")


@dataclass
class Hit:
    """Where a ray stopped: the point, how far along, the side it struck (``normal``) and what
    it struck: a tile's ``(column, row)`` or an entity."""
    x: float
    y: float
    distance: float
    normal: tuple[int, int]
    tile: tuple[int, int] | None = None
    entity: Entity | None = None


# ------------------------------------------------------------------------------ raycasts
def _ray_tiles(tiles: Tiles, x: float, y: float, ux: float, uy: float, reach: float,
               one_way: bool) -> Hit | None:
    """Walk the tiles along a ray (Amanatides and Woo) to the first solid one."""
    tw, th = tiles.tw, tiles.th
    tx, ty = math.floor(x / tw), math.floor(y / th)
    if tiles.get(tx, ty) == SOLID:
        return Hit(x, y, 0.0, (0, 0), tile=(tx, ty))
    sx = 1 if ux > 0 else -1 if ux < 0 else 0
    sy = 1 if uy > 0 else -1 if uy < 0 else 0
    next_x = ((tx + (sx > 0)) * tw - x) / ux if sx else math.inf
    next_y = ((ty + (sy > 0)) * th - y) / uy if sy else math.inf
    step_x = tw / abs(ux) if sx else math.inf
    step_y = th / abs(uy) if sy else math.inf
    while True:
        if next_x < next_y:
            t, normal = next_x, (-sx, 0)
            tx += sx
            next_x += step_x
        else:
            t, normal = next_y, (0, -sy)
            ty += sy
            next_y += step_y
        if t > reach:
            return None
        kind = tiles.get(tx, ty)
        if kind == SOLID or (one_way and kind == ONE_WAY and normal == (0, -1)):
            return Hit(x + ux * t, y + uy * t, t, normal, tile=(tx, ty))


def _ray_box(x: float, y: float, ux: float, uy: float, box) -> tuple[float, tuple[int, int]] | None:
    """Where a ray enters a box (slab test): distance and the side, or None."""
    bx, by, bw, bh = box
    t0, t1, normal = -math.inf, math.inf, (0, 0)
    for o, d, lo, hi, axis in ((x, ux, bx, bx + bw, 0), (y, uy, by, by + bh, 1)):
        if abs(d) < EPS:
            if not lo <= o <= hi:
                return None
            continue
        a, b = (lo - o) / d, (hi - o) / d
        n = -1 if d > 0 else 1
        if a > b:
            a, b = b, a
        if a > t0:
            t0, normal = a, ((n, 0) if axis == 0 else (0, n))
        t1 = min(t1, b)
        if t0 > t1:
            return None
    if t1 < 0:
        return None
    if t0 < 0:
        return 0.0, (0, 0)                               # starts inside
    return t0, normal


def raycast(x: float, y: float, dx: float, dy: float, reach: float = 100.0, *, tiles: Tiles | None = None,
            world: World | None = None, kinds: Iterable[type] = (Solid,), tag: str | None = None,
            ignore: "Entity | Iterable[Entity] | None" = None, one_way: bool = False) -> Hit | None:
    """Follow a ray from ``x, y`` in direction ``dx, dy`` (any length) up to ``reach`` units, and
    say where it first strikes a solid tile or an entity (by default one with a :class:`Solid`;
    ``kinds`` and ``tag`` choose others). One-way floors stop it only with ``one_way`` and only
    from above. None if it strikes nothing."""
    length = math.hypot(dx, dy)
    if length < EPS:
        raise HearthValueError("a ray needs a direction", hint="dx and dy can't both be 0")
    if not 0 <= reach < math.inf:
        raise HearthValueError(f"reach must be 0 or more (and not endless), got {reach!r}", value=reach)
    ux, uy = dx / length, dy / length
    best = _ray_tiles(tiles, x, y, ux, uy, reach, one_way) if tiles is not None else None
    if world is not None:
        skip = {ignore.id} if isinstance(ignore, Entity) else {e.id for e in (ignore or ())}
        far = best.distance if best else reach
        ex, ey = x + ux * far, y + uy * far
        kinds = tuple(kinds)
        for e in world.within(min(x, ex), min(y, ey), abs(ex - x), abs(ey - y), *kinds, tag=tag):
            if e.id in skip:
                continue
            found = _ray_box(x, y, ux, uy, world.box_of(e))
            if found is not None and found[0] <= far and (best is None or found[0] < best.distance):
                best = Hit(x + ux * found[0], y + uy * found[0], found[0], found[1], entity=e)
                far = found[0]
    return best


def line_of_sight(ax: float, ay: float, bx: float, by: float, *, tiles: Tiles | None = None,
                  world: World | None = None, kinds: Iterable[type] = (Solid,),
                  ignore: "Entity | Iterable[Entity] | None" = None) -> bool:
    """True if nothing solid lies between the two points."""
    d = math.hypot(bx - ax, by - ay)
    if d < EPS:
        return True
    return raycast(ax, ay, bx - ax, by - ay, d, tiles=tiles, world=world, kinds=kinds, ignore=ignore) is None


# -------------------------------------------------------------------------------- physics
class Physics:
    """The physics system. :meth:`attach` it to a world: each step it moves patrols and
    platforms (carrying and pushing bodies), then every :class:`Body` (gravity, then across,
    then up or down, stopping at tiles and solids), then anything else with a Velocity, and
    finally records what bodies touch.

    :param tiles: the level's :class:`Tiles` (or None)
    :param gravity: units a second, each second, downwards (negative pulls up)
    :param max_fall: fastest fall, in units a second
    :param on_touch: ``fn(body_entity, other_entity)`` for each touch, after each step
    """

    def __init__(self, tiles: Tiles | None = None, gravity: float = 60.0, max_fall: float = 50.0,
                 on_touch: Callable[[Entity, Entity], Any] | None = None):
        self.tiles = tiles
        self.gravity = float(gravity)
        self.max_fall = float(max_fall)
        self.on_touch = on_touch
        self.world: World | None = None
        self.touches: list[tuple[Entity, Entity]] = []
        self._fired: set[tuple[int, int]] = set()

    def attach(self, world: World, order: int = 0) -> "Physics":
        """Run in ``world`` from now on, in place of its movement system. Returns itself."""
        if self.world is not None and self.world is not world:
            raise StateError("this Physics already runs in another world")
        world.remove_system("movement")
        world.remove_system("physics")
        world.add_system(self, order, "physics")
        self.world = world
        return self

    def _need_world(self) -> World:
        if self.world is None:
            raise StateError("attach the Physics to a world first", hint="physics.attach(world)")
        return self.world

    # ----------------------------------------------------------------- moving
    def _solids(self, w: World, area, skip: int):
        for e in w.within(*area, Solid):
            if e.id != skip:
                yield e, w.box_of(e), e[Solid].one_way

    def _sweep(self, w: World, eid: int, box, axis: int, d: float, through: bool) -> tuple[float, Any, Any]:
        """How far ``box`` can move by ``d`` on ``axis`` before something stops it, what does, and
        the edge it stopped against (to place it exactly, with no rounding drift)."""
        if d == 0:
            return 0.0, None, None
        x, y, bw, bh = box
        allowed, what, edge_at = d, None, None
        lead = (x + bw if d > 0 else x) if axis == 0 else (y + bh if d > 0 else y)
        tiles = self.tiles
        if tiles is not None:
            size = tiles.tw if axis == 0 else tiles.th
            osize = tiles.th if axis == 0 else tiles.tw
            o0 = (y if axis == 0 else x)
            o1 = o0 + (bh if axis == 0 else bw)
            others = range(math.floor(o0 / osize + EPS), math.ceil(o1 / osize - EPS))
            if d > 0:
                start, end = math.ceil(lead / size - EPS), math.ceil((lead + d) / size - EPS)
                lines = range(start, end)
            else:
                start, end = math.floor(lead / size + EPS) - 1, math.floor((lead + d) / size + EPS) - 1
                lines = range(start, end, -1)
            for line in lines:
                hit = False
                for o in others:
                    kind = tiles.get(line, o) if axis == 0 else tiles.get(o, line)
                    if kind == SOLID or (kind == ONE_WAY and axis == 1 and d > 0 and not through
                                         and lead <= line * size + EPS):
                        hit = True
                        break
                if hit:
                    edge = line * size if d > 0 else (line + 1) * size
                    allowed, what, edge_at = edge - lead, (line, "tile"), edge
                    break
        if axis == 0:
            area = (x + min(d, 0), y, bw + abs(d), bh)
        else:
            area = (x, y + min(d, 0), bw, bh + abs(d))
        for e, sb, one_way in self._solids(w, area, eid):
            sx, sy, sw, sh = sb
            if axis == 0:
                if one_way or not (y < sy + sh - EPS and sy < y + bh - EPS):
                    continue
                edge = sx if d > 0 else sx + sw
            else:
                if not (x < sx + sw - EPS and sx < x + bw - EPS):
                    continue
                if one_way and (d < 0 or through):
                    continue
                edge = sy if d > 0 else sy + sh
            gap = edge - lead
            if (d > 0 and -EPS <= gap < allowed) or (d < 0 and allowed < gap <= EPS):
                allowed, what, edge_at = gap, e, edge
        if abs(allowed) < EPS:
            allowed = 0.0
        return allowed, what, edge_at

    def move(self, e: Entity, dx: float, dy: float, through: bool = False) -> tuple[float, float, Any, Any]:
        """Slide ``e`` by ``dx, dy`` (across first), stopping at tiles and solids.

        Returns how far it went on each axis and what stopped it on each (None, an entity, or
        ``(line, "tile")``). Works for any entity with a position, not only bodies."""
        w = self._need_world()
        pos = e[Position]
        body = e.get(Body)
        if body is not None and not body.solid:
            pos.x += dx
            pos.y += dy
            w.place(e)
            return dx, dy, None, None
        mx, hx = self._slide(w, e, pos, 0, dx, through)
        my, hy = self._slide(w, e, pos, 1, dy, through)
        w.place(e)
        return mx, my, hx, hy

    def _slide(self, w: World, e: Entity, pos: Position, axis: int, d: float, through: bool) -> tuple[float, Any]:
        box = w.box_of(e)
        moved, what, edge = self._sweep(w, e.id, box, axis, d, through)
        start = pos.x if axis == 0 else pos.y
        if edge is not None:
            # put the box's leading side exactly on the edge
            off = (box[0] - pos.x) if axis == 0 else (box[1] - pos.y)
            size = box[2] if axis == 0 else box[3]
            new = edge - off - (size if d > 0 else 0.0)
        else:
            new = start + moved
        if axis == 0:
            pos.x = new
        else:
            pos.y = new
        return new - start, what

    def blocked(self, e: Entity, dx: float, dy: float) -> bool:
        """Would moving by ``dx, dy`` bump into something? (Probes; nothing moves.)"""
        w = self._need_world()
        box = w.box_of(e)
        if dx and self._sweep(w, e.id, box, 0, dx, False)[1] is not None:
            return True
        return bool(dy) and self._sweep(w, e.id, box, 1, dy, False)[1] is not None

    # ----------------------------------------------------------------- jumping
    def jump(self, e: Entity, speed: float) -> bool:
        """Jump at ``speed`` units a second if on the ground or just off it (coyote time).
        Otherwise remember it for ``buffer`` seconds and jump on landing. True if it jumped now."""
        body = e[Body]
        if self._can_jump(body):
            self._do_jump(e, body, speed)
            return True
        body.jump_wait, body.jump_speed = body.buffer, speed
        return False

    @staticmethod
    def _can_jump(body: Body) -> bool:
        return body.on_ground or (not body.jumped and body.air_time <= body.coyote)

    def _do_jump(self, e: Entity, body: Body, speed: float) -> None:
        vel = e.get(Velocity) or e.add(Velocity()).get(Velocity)
        vel.dy = -abs(speed) if self.gravity >= 0 else abs(speed)
        body.on_ground, body.ground, body.jumped, body.jump_wait = False, None, True, 0.0

    def cut_jump(self, e: Entity, keep: float = 0.5) -> None:
        """The jump key was let go: keep only ``keep`` of the speed still going up (shorter hops)."""
        vel = e.get(Velocity)
        if vel is not None and vel.dy * (1 if self.gravity >= 0 else -1) < 0:
            vel.dy *= keep

    def drop(self, e: Entity, seconds: float = 0.25) -> None:
        """Fall through one-way floors for a moment."""
        body = e[Body]
        body.dropping = seconds
        body.on_ground = False

    def raycast(self, x: float, y: float, dx: float, dy: float, reach: float = 100.0, **kw) -> Hit | None:
        """:func:`raycast` against this physics' tiles and world."""
        return raycast(x, y, dx, dy, reach, tiles=self.tiles, world=self.world, **kw)

    def line_of_sight(self, a: "Entity | tuple[float, float]", b: "Entity | tuple[float, float]") -> bool:
        """True if nothing solid lies between two points or the centres of two entities."""
        w = self._need_world()

        def centre(p):
            if isinstance(p, Entity):
                bx, by, bw, bh = w.box_of(p)
                return bx + bw / 2, by + bh / 2
            return p
        (ax, ay), (bx, by) = centre(a), centre(b)
        ignore = [p for p in (a, b) if isinstance(p, Entity)]
        return line_of_sight(ax, ay, bx, by, tiles=self.tiles, world=w, ignore=ignore)

    # ----------------------------------------------------------------- one step
    def __call__(self, world: World, dt: float) -> None:
        if self.world is None:
            self.world = world
        for body in world._stores.get(Body, {}).values():
            body.crushed = False
        self._patrols(world, dt)
        self._platforms(world, dt)
        self._bodies(world, dt)
        for e, pos, vel in world.query(Position, Velocity):
            if Body not in e and Solid not in e:
                pos.x += vel.dx * dt
                pos.y += vel.dy * dt
                world.place(e)
        self._touches(world)

    def _patrols(self, w: World, dt: float) -> None:
        for e, pos, pat in w.query(Position, Patrol):
            vel = e.get(Velocity) or e.add(Velocity()).get(Velocity)
            if pat.resting > 0:
                pat.resting -= dt
                vel.dx = vel.dy = 0.0
                continue
            tx, ty = pat.points[pat.index]
            dist = math.hypot(tx - pos.x, ty - pos.y)
            if dist <= pat.speed * dt + EPS:
                vel.dx, vel.dy = (tx - pos.x) / dt, (ty - pos.y) / dt     # land exactly on the point
                n = len(pat.points)
                if pat.loop:
                    pat.index = (pat.index + 1) % n
                else:
                    if not 0 <= pat.index + pat.direction < n:
                        pat.direction = -pat.direction
                    pat.index += pat.direction
                pat.resting = pat.wait
            else:
                vel.dx, vel.dy = (tx - pos.x) / dist * pat.speed, (ty - pos.y) / dist * pat.speed

    def _platforms(self, w: World, dt: float) -> None:
        movers = w.query(Position, Solid, Velocity)
        if not movers:
            return
        standing: dict[int, list[Entity]] = {}
        for e, b in w.query(Body):
            if b.ground is not None:
                standing.setdefault(b.ground, []).append(e)
        for plat, pos, solid, vel in movers:
            riders = standing.get(plat.id, [])
            for axis, d in ((0, vel.dx * dt), (1, vel.dy * dt)):
                if d == 0:
                    continue
                old = w.box_of(plat)
                if axis == 0:
                    pos.x += d
                else:
                    pos.y += d
                w.place(plat)
                for r in riders:
                    self.move(r, d if axis == 0 else 0.0, d if axis == 1 else 0.0)
                new = w.box_of(plat)
                area = (min(old[0], new[0]), min(old[1], new[1]), old[2] + abs(new[0] - old[0]),
                        old[3] + abs(new[1] - old[1]))
                for e in w.within(*area, Body):
                    if e in riders or not e[Body].solid:
                        continue
                    bb = w.box_of(e)
                    if not overlaps((bb[0] + EPS, bb[1] + EPS, bb[2] - 2 * EPS, bb[3] - 2 * EPS), new):
                        continue
                    if solid.one_way and not (axis == 1 and d < 0 and bb[1] + bb[3] <= old[1] + EPS):
                        continue
                    if axis == 0:
                        push = (new[0] + new[2]) - bb[0] if d > 0 else new[0] - (bb[0] + bb[2])
                        moved = self.move(e, push, 0.0)[0]
                    else:
                        push = (new[1] + new[3]) - bb[1] if d > 0 else new[1] - (bb[1] + bb[3])
                        moved = self.move(e, 0.0, push)[1]
                    if abs(moved - push) > 1e-6:
                        e[Body].crushed = True

    def _bodies(self, w: World, dt: float) -> None:
        down = 1 if self.gravity >= 0 else -1
        for e, pos, body in w.query(Position, Body):
            vel = e.get(Velocity) or e.add(Velocity()).get(Velocity)
            body.dropping = max(0.0, body.dropping - dt)
            body.jump_wait = max(0.0, body.jump_wait - dt)
            was_ground = body.on_ground
            vel.dy += self.gravity * body.gravity * dt
            limit = self.max_fall if body.max_fall is None else body.max_fall
            if body.gravity and vel.dy * down > limit:
                vel.dy = limit * down
            mx, my, hx, hy = self.move(e, vel.dx * dt, vel.dy * dt, through=body.dropping > 0)
            body.wall = 0
            if hx is not None:
                body.wall = 1 if vel.dx > 0 else -1
                vel.dx = -vel.dx * body.bounce
            body.on_ceiling = False
            landed = False
            if hy is not None:
                if vel.dy * down > 0:
                    landed = True
                    body.ground = hy.id if isinstance(hy, Entity) else None
                else:
                    body.on_ceiling = True
                bounced = -vel.dy * body.bounce
                vel.dy = bounced if abs(bounced) > abs(self.gravity) * dt * 2 else 0.0
            body.on_ground = landed
            if not landed:
                body.ground = None
            if body.on_ground:
                body.air_time, body.jumped = 0.0, False
            else:
                body.air_time += dt
            if body.on_ground and body.jump_wait > 0:
                self._do_jump(e, body, body.jump_speed)
            elif was_ground and not body.on_ground and vel.dy * down < 0:
                body.jumped = True

    def _touches(self, w: World) -> None:
        self.touches = []
        seen: set[tuple[int, int]] = set()
        for e, body in w.query(Body):
            box = w.box_of(e)
            if box is None:
                continue
            for other in w.within(*box):
                if other.id == e.id or not (Trigger in other or Body in other):
                    continue
                ob = w.box_of(other)
                inner = (box[0] + EPS, box[1] + EPS, box[2] - 2 * EPS, box[3] - 2 * EPS)
                if not overlaps(inner, ob):
                    continue                                 # only touching edges
                key = (min(e.id, other.id), max(e.id, other.id)) if Body in other else (e.id, other.id)
                if key in seen:
                    continue
                seen.add(key)
                trig = other.get(Trigger)
                if trig is not None and trig.once:
                    if key in self._fired:
                        continue
                    self._fired.add(key)
                if Body in other and other.id < e.id:
                    pair = (other, e)                        # two bodies: older first
                else:
                    pair = (e, other)                        # a body and a trigger: body first
                self.touches.append(pair)
        if self.on_touch is not None:
            for a, b in self.touches:
                self.on_touch(a, b)

    def touching(self, e: Entity, tag: str | None = None) -> list[Entity]:
        """What ``e`` touched in the last step (optionally only things with ``tag``)."""
        out = []
        for a, b in self.touches:
            other = b if a == e else a if b == e else None
            if other is not None and other.alive and (tag is None or other.tagged(tag)):
                out.append(other)
        return out
