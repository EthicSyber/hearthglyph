"""Entities and components: things in a game made from parts, not a class for each kind of thing.

An entity is a number with parts attached: a :class:`Position`, a :class:`Sprite`, some
:class:`Health`, a :class:`Brain`. Any object can be a part (a dataclass of your own is usual),
and an entity has at most one of each class. Systems are functions that run each step over the
entities with the parts they care about::

    from hearthglyph.engine import World, Position, Velocity, Sprite, Health

    world = World()
    world.prefab("goblin", Sprite("g", "#7fbf4f"), Health(5), tags=("enemy",))
    hero = world.spawn(Position(4, 5), Sprite("@", "bold #ffd27a", depth=1), Health(12), name="Kindle")
    gob = world.make("goblin", x=10, y=5)
    gob.add(Velocity(-2, 0))

    def bite(world, dt):                       # a system of your own
        for e, pos in world.query(Position, tag="enemy"):
            if hero[Position].distance(pos) < 1:
                hero[Health].damage(1)

    world.add_system(bite)
    world.step(1 / 60)                         # brains, movement, your systems, lifetimes
    world.draw(surface, alpha)                 # sprites by depth, blended between steps

The world keeps a :class:`~hearthglyph.engine.spatial.SpatialHash` of everything with a
position, so :meth:`World.near`, :meth:`World.within` and :meth:`World.nearest` stay quick with
hundreds of units. Entities destroyed during a step go at its end, so systems can loop safely.
Everything runs in a fixed order, so the same steps give the same game.
"""
from __future__ import annotations

import copy
import math
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError, RegistryError, StateError
from ..term.buffer import Surface
from ..term.pixels import draw_pixels
from .spatial import SpatialHash

DEFAULT_CELL = 8.0


# ---------------------------------------------------------------------------- components
class Position:
    """Where an entity is, in world units (one unit is one cell unless the game says otherwise).

    Like :class:`~hearthglyph.engine.loop.Smooth`, it remembers where it was before the latest
    step, and :meth:`at` blends the two for drawing. The world saves it before each step.
    :meth:`jump` moves with no blending (teleports)."""

    __slots__ = ("x", "y", "px", "py")

    def __init__(self, x: float = 0.0, y: float = 0.0):
        self.x, self.y = float(x), float(y)
        self.px, self.py = self.x, self.y

    def save(self) -> None:
        self.px, self.py = self.x, self.y

    def jump(self, x: float, y: float) -> None:
        self.x, self.y = float(x), float(y)
        self.px, self.py = self.x, self.y

    def move(self, dx: float, dy: float) -> None:
        self.x += dx
        self.y += dy

    def at(self, alpha: float) -> tuple[float, float]:
        k = min(max(alpha, 0.0), 1.0)
        return self.px + (self.x - self.px) * k, self.py + (self.y - self.py) * k

    def distance(self, other: "Position | tuple[float, float]") -> float:
        ox, oy = (other.x, other.y) if isinstance(other, Position) else other
        return math.hypot(self.x - ox, self.y - oy)

    def __iter__(self):
        return iter((self.x, self.y))

    def __eq__(self, other) -> bool:
        return isinstance(other, Position) and (self.x, self.y) == (other.x, other.y)

    def __repr__(self) -> str:
        return f"Position({self.x:g}, {self.y:g})"


@dataclass
class Velocity:
    """Units a second; the movement system adds it to the position every step."""
    dx: float = 0.0
    dy: float = 0.0


@dataclass
class Box:
    """The space an entity takes up, from its position plus ``ox, oy``. Without one an entity with
    a position takes one cell. The spatial hash uses it (and collisions will)."""
    w: float = 1.0
    h: float = 1.0
    ox: float = 0.0
    oy: float = 0.0

    def __post_init__(self):
        if self.w < 0 or self.h < 0:
            raise HearthValueError(f"a box can't have a negative size, got {self.w!r} × {self.h!r}")


@dataclass
class Sprite:
    """How an entity looks: a glyph (with a style), or pixel art.

    :param glyph: text drawn at the position (may be several characters, and several lines,
        whose spaces are see-through)
    :param style: its style (``"bold #ffd27a"``)
    :param pixels: rows of palette characters instead of a glyph; two pixels a cell, top and
        bottom (see :func:`~hearthglyph.term.pixels.draw_pixels`)
    :param palette: pixel character → colour
    :param depth: drawing order: higher draws later, on top
    :param dx, dy: where to draw it from the position, in cells (``dx=-1`` centres a 3-wide sprite)
    """
    glyph: str = "@"
    style: str | None = None
    pixels: Sequence[str] | None = None
    palette: dict[str, str] | None = None
    depth: int = 0
    visible: bool = True
    dx: int = 0
    dy: int = 0


@dataclass
class Health:
    """Hit points. :meth:`damage` and :meth:`heal` keep them between 0 and ``max``."""
    hp: float = 10.0
    max: float | None = None

    def __post_init__(self):
        if self.max is None:
            self.max = self.hp

    @property
    def dead(self) -> bool:
        return self.hp <= 0

    @property
    def fraction(self) -> float:
        return 0.0 if not self.max else max(0.0, min(1.0, self.hp / self.max))

    def damage(self, amount: float) -> float:
        """Take ``amount`` off; returns how much was really lost."""
        before = self.hp
        self.hp = max(0.0, self.hp - amount)
        return before - self.hp

    def heal(self, amount: float) -> float:
        """Add ``amount``, up to ``max``; returns how much was really gained."""
        before = self.hp
        self.hp = min(self.max, self.hp + amount)
        return self.hp - before


@dataclass
class Brain:
    """What an entity does on its own: ``think(entity, world, dt)`` runs every step.

    Keep its memory in ``state`` (a dict), so a brain is a plain function shared by many."""
    think: Callable[["Entity", "World", float], Any]
    state: dict = field(default_factory=dict)


@dataclass
class Lifetime:
    """The entity is destroyed after this many seconds (sparks, bullets, corpses)."""
    seconds: float


# -------------------------------------------------------------------------------- entity
class Entity:
    """One thing in a :class:`World`: an ``id`` with parts, tags and a name.

    ``e[Health]`` gets a part (KeyError if it has none), ``e.get(Health)`` gets it or None,
    ``Health in e`` asks. Handles are cheap; two for the same id are equal."""

    __slots__ = ("world", "id")

    def __init__(self, world: "World", id: int):
        self.world = world
        self.id = id

    def __getitem__(self, kind: type) -> Any:
        try:
            return self.world._stores[kind][self.id]
        except KeyError:
            raise KeyError(f"{self!r} has no {kind.__name__}") from None

    def get(self, kind: type, default: Any = None) -> Any:
        store = self.world._stores.get(kind)
        return default if store is None else store.get(self.id, default)

    def __contains__(self, kind: type) -> bool:
        store = self.world._stores.get(kind)
        return store is not None and self.id in store

    def has(self, *kinds: type) -> bool:
        return all(k in self for k in kinds)

    def add(self, *parts: Any) -> "Entity":
        """Attach parts (one of a class replaces the one it had). Returns the entity."""
        self.world._add(self.id, parts)
        return self

    def remove(self, kind: type) -> Any:
        """Detach the part of class ``kind``; returns it (None if there was none)."""
        return self.world._remove(self.id, kind)

    @property
    def parts(self) -> list[Any]:
        """Every part attached, in the order they were first added to the world."""
        return [st[self.id] for st in self.world._stores.values() if self.id in st]

    @property
    def tags(self) -> frozenset[str]:
        return frozenset(self.world._tags.get(self.id, ()))

    def tag(self, *tags: str) -> "Entity":
        self.world._tag(self.id, tags)
        return self

    def untag(self, *tags: str) -> "Entity":
        self.world._untag(self.id, tags)
        return self

    def tagged(self, tag: str) -> bool:
        return tag in self.world._tags.get(self.id, ())

    @property
    def name(self) -> str:
        return self.world._names.get(self.id, "")

    @name.setter
    def name(self, value: str) -> None:
        self.world._names[self.id] = str(value)

    @property
    def alive(self) -> bool:
        """False once destroyed (or marked to go at the end of this step)."""
        return self.id in self.world._alive and self.id not in self.world._doomed

    def destroy(self) -> None:
        self.world.destroy(self)

    def __eq__(self, other) -> bool:
        return isinstance(other, Entity) and other.world is self.world and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    def __repr__(self) -> str:
        label = f" {self.name!r}" if self.name else ""
        return f"<Entity {self.id}{label}{'' if self.alive else ' (gone)'}>"


# --------------------------------------------------------------------------------- world
System = Callable[["World", float], Any]


def brains(world: "World", dt: float) -> None:
    """Runs every :class:`Brain`."""
    for e, brain in world.query(Brain):
        brain.think(e, world, dt)


def movement(world: "World", dt: float) -> None:
    """Adds each :class:`Velocity` to its :class:`Position`."""
    for _, pos, vel in world.query(Position, Velocity):
        pos.x += vel.dx * dt
        pos.y += vel.dy * dt


def lifetimes(world: "World", dt: float) -> None:
    """Counts down each :class:`Lifetime` and destroys the entity at 0."""
    for e, life in world.query(Lifetime):
        life.seconds -= dt
        if life.seconds <= 1e-9:
            e.destroy()


def animations(world: "World", dt: float) -> None:
    """Steps each :class:`~hearthglyph.engine.animation.Animation` and shows its frame."""
    from .animation import animate
    animate(world, dt)


DEFAULT_SYSTEMS = ((brains, -100), (movement, 0), (animations, 90), (lifetimes, 100))


class World:
    """All the entities of a game (or of one level), their parts, and the systems that run them.

    :param cell: bucket size of the spatial hash, in world units
    :param systems: start with the built-in systems: :func:`brains` (order -100),
        :func:`movement` (0), :func:`animations` (90) and :func:`lifetimes` (100)
    """

    def __init__(self, cell: float = DEFAULT_CELL, systems: bool = True):
        self._next = 1
        self._alive: dict[int, None] = {}
        self._stores: dict[type, dict[int, Any]] = {}
        self._tags: dict[int, set[str]] = {}
        self._by_tag: dict[str, dict[int, None]] = {}
        self._names: dict[int, str] = {}
        self._doomed: dict[int, None] = {}
        self._systems: list[tuple[int, int, str, System]] = []
        self._prefabs: dict[str, tuple[tuple[Any, ...], tuple[str, ...]]] = {}
        self._added = 0
        self.stepping = False
        self.time = 0.0
        self.steps = 0
        self.profile = False                   # True: time each system (the developer overlay does)
        self.timings: dict[str, float] = {}    # system name -> milliseconds, smoothed
        self.grid = SpatialHash(cell)
        if systems:
            for fn, order in DEFAULT_SYSTEMS:
                self.add_system(fn, order)

    # ---------------------------------------------------------------- entities
    def spawn(self, *parts: Any, tags: Iterable[str] = (), name: str = "") -> Entity:
        """A new entity with these parts. Ids count up from 1 and are never reused."""
        eid = self._next
        self._next += 1
        self._alive[eid] = None
        if name:
            self._names[eid] = str(name)
        e = Entity(self, eid)
        self._add(eid, parts)
        self._tag(eid, tuple(tags))
        return e

    def prefab(self, key: str, *parts: Any, tags: Iterable[str] = ()) -> None:
        """Remember a kind of thing; :meth:`make` copies its parts for each new one."""
        if not isinstance(key, str) or not key:
            raise HearthValueError(f"a prefab needs a name, got {key!r}")
        self._prefabs[key] = (parts, tuple(tags))

    @property
    def prefabs(self) -> list[str]:
        return list(self._prefabs)

    def make(self, key: str, *extra: Any, x: float | None = None, y: float | None = None,
             tags: Iterable[str] = (), name: str = "") -> Entity:
        """A new entity from a :meth:`prefab`: fresh copies of its parts, then ``extra`` parts.
        ``x`` and ``y`` give it a :class:`Position` (or move the prefab's)."""
        try:
            parts, ptags = self._prefabs[key]
        except KeyError:
            raise RegistryError(f"no prefab called {key!r}", hint=f"known: {', '.join(self._prefabs) or 'none'}",
                                value=key) from None
        e = self.spawn(*copy.deepcopy(parts), *extra, tags=(*ptags, *tags), name=name or key)
        if x is not None or y is not None:
            pos = e.get(Position)
            if pos is None:
                e.add(Position(x or 0.0, y or 0.0))
            else:
                pos.jump(pos.x if x is None else x, pos.y if y is None else y)
                self._place(e.id)
        return e

    def get(self, eid: int) -> Entity | None:
        """The entity with this id, if it's alive."""
        return Entity(self, eid) if eid in self._alive and eid not in self._doomed else None

    @property
    def entities(self) -> list[Entity]:
        return [Entity(self, i) for i in self._alive if i not in self._doomed]

    def __len__(self) -> int:
        return len(self._alive) - len(self._doomed)

    def __iter__(self):
        return iter(self.entities)

    def __contains__(self, e: Entity) -> bool:
        return isinstance(e, Entity) and e.world is self and e.alive

    def named(self, name: str) -> Entity | None:
        """The first living entity with this name."""
        for eid, n in self._names.items():
            if n == name and eid in self._alive and eid not in self._doomed:
                return Entity(self, eid)
        return None

    def destroy(self, e: "Entity | int") -> None:
        """Remove an entity. During :meth:`step` it goes at the end of the step."""
        eid = e.id if isinstance(e, Entity) else e
        if eid not in self._alive:
            return
        if self.stepping:
            self._doomed[eid] = None
        else:
            self._drop(eid)

    def _drop(self, eid: int) -> None:
        self._alive.pop(eid, None)
        self._doomed.pop(eid, None)
        for store in self._stores.values():
            store.pop(eid, None)
        for t in self._tags.pop(eid, ()):
            self._by_tag[t].pop(eid, None)
        self._names.pop(eid, None)
        self.grid.remove(eid)

    def clear(self) -> None:
        """Remove every entity (systems and prefabs stay)."""
        for eid in list(self._alive):
            self._drop(eid)

    # ------------------------------------------------------------------- parts
    def _add(self, eid: int, parts: Sequence[Any]) -> None:
        if eid not in self._alive:
            raise StateError(f"entity {eid} is gone", hint="spawn a new one")
        placed = False
        for p in parts:
            if p is None:
                continue
            if isinstance(p, (type, str, int, float, bool, tuple, list)):
                raise HearthValueError(f"a part is an object such as Position(1, 2), got {p!r}", value=p)
            self._stores.setdefault(type(p), {})[eid] = p
            placed = placed or isinstance(p, (Position, Box))
        if placed:
            self._place(eid)

    def _remove(self, eid: int, kind: type) -> Any:
        store = self._stores.get(kind)
        part = None if store is None else store.pop(eid, None)
        if kind is Position:
            self.grid.remove(eid)
        elif kind is Box:
            self._place(eid)
        return part

    def _tag(self, eid: int, tags: Sequence[str]) -> None:
        for t in tags:
            if not isinstance(t, str) or not t:
                raise HearthValueError(f"a tag is a word, got {t!r}", value=t)
            self._tags.setdefault(eid, set()).add(t)
            self._by_tag.setdefault(t, {})[eid] = None

    def _untag(self, eid: int, tags: Sequence[str]) -> None:
        for t in tags:
            self._tags.get(eid, set()).discard(t)
            self._by_tag.get(t, {}).pop(eid, None)

    def box_of(self, e: "Entity | int") -> tuple[float, float, float, float] | None:
        """The space an entity takes up: ``(x, y, w, h)`` from its Position and Box (1 × 1 without one)."""
        eid = e.id if isinstance(e, Entity) else e
        pos = self._stores.get(Position, {}).get(eid)
        if pos is None:
            return None
        b = self._stores.get(Box, {}).get(eid)
        if b is None:
            return pos.x, pos.y, 1.0, 1.0
        return pos.x + b.ox, pos.y + b.oy, b.w, b.h

    def _place(self, eid: int) -> None:
        box = self.box_of(eid)
        if box is None:
            self.grid.remove(eid)
        else:
            self.grid.insert(eid, *box)

    def place(self, e: "Entity | int") -> None:
        """Bring one entity's place in the spatial hash up to date (physics does this as it moves things)."""
        self._place(e.id if isinstance(e, Entity) else e)

    def reindex(self) -> None:
        """Bring the spatial hash up to date with every position (done after each step for you;
        call it after moving things outside a step if you then ask what's near)."""
        for eid in self._stores.get(Position, {}):
            self._place(eid)

    # ----------------------------------------------------------------- queries
    def query(self, *kinds: type, tag: str | None = None) -> list[tuple]:
        """``(entity, part, part, ...)`` for every living entity that has all ``kinds`` (and ``tag``).

        A list made now, so systems can add, remove and destroy while looping over it."""
        if not kinds:
            raise HearthValueError("query needs at least one part class", hint="world.query(Position, Velocity)")
        stores = []
        for k in kinds:
            st = self._stores.get(k)
            if not st:
                return []
            stores.append(st)
        lead = min(stores, key=len)
        tagged = self._by_tag.get(tag, {}) if tag is not None else None
        out = []
        for eid in list(lead):
            if eid in self._doomed or (tagged is not None and eid not in tagged):
                continue
            try:
                parts = tuple(st[eid] for st in stores)
            except KeyError:
                continue
            out.append((Entity(self, eid), *parts))
        out.sort(key=lambda row: row[0].id)           # oldest first, whichever store led
        return out

    def first(self, *kinds: type, tag: str | None = None) -> tuple | None:
        rows = self.query(*kinds, tag=tag)
        return rows[0] if rows else None

    def tagged(self, tag: str) -> list[Entity]:
        """Living entities with this tag, oldest first."""
        return [Entity(self, i) for i in self._by_tag.get(tag, {}) if i not in self._doomed]

    def count(self, tag: str | None = None) -> int:
        return len(self) if tag is None else len(self.tagged(tag))

    def _found(self, ids: list, tag: str | None, kinds: tuple[type, ...]) -> list[Entity]:
        out = []
        for eid in ids:
            if eid in self._doomed or eid not in self._alive:
                continue
            if tag is not None and tag not in self._tags.get(eid, ()):
                continue
            if kinds and not all(eid in self._stores.get(k, {}) for k in kinds):
                continue
            out.append(Entity(self, eid))
        return out

    def near(self, x: float, y: float, radius: float, *kinds: type, tag: str | None = None) -> list[Entity]:
        """Entities whose space comes within ``radius`` of ``x, y``, nearest first."""
        return self._found(self.grid.near(x, y, radius), tag, kinds)

    def within(self, x: float, y: float, w: float, h: float, *kinds: type, tag: str | None = None) -> list[Entity]:
        """Entities whose space overlaps the rectangle (drag-selecting units, what's on screen)."""
        return self._found(self.grid.query(x, y, w, h), tag, kinds)

    def nearest(self, x: float, y: float, *kinds: type, tag: str | None = None, radius: float = math.inf,
                exclude: "Entity | None" = None) -> Entity | None:
        """The nearest entity to ``x, y`` (with these parts and tag), or None."""
        skip = exclude.id if exclude is not None else None

        def ok(eid):
            return eid != skip and bool(self._found([eid], tag, kinds))
        eid = self.grid.nearest(x, y, radius, where=ok)
        return None if eid is None else Entity(self, eid)

    def distance(self, a: Entity, b: Entity) -> float:
        """Gap between two entities' spaces (0 when they touch or overlap)."""
        ba, bb = self.box_of(a), self.box_of(b)
        if ba is None or bb is None:
            raise StateError("both entities need a Position")
        dx = max(bb[0] - (ba[0] + ba[2]), ba[0] - (bb[0] + bb[2]), 0.0)
        dy = max(bb[1] - (ba[1] + ba[3]), ba[1] - (bb[1] + bb[3]), 0.0)
        return math.hypot(dx, dy)

    # ----------------------------------------------------------------- systems
    def add_system(self, fn: System, order: int = 0, name: str | None = None) -> System:
        """Run ``fn(world, dt)`` every step. Lower ``order`` runs first; equal orders run in the
        order they were added. Returns ``fn``, so it works as a decorator."""
        if not callable(fn):
            raise HearthValueError(f"a system is a function (world, dt), got {fn!r}", value=fn)
        label = name or getattr(fn, "__name__", "system")
        self._added += 1
        self._systems.append((order, self._added, label, fn))
        self._systems.sort(key=lambda s: (s[0], s[1]))
        return fn

    def system(self, order: int = 0, name: str | None = None) -> Callable[[System], System]:
        """Decorator form: ``@world.system(order=10)``."""
        return lambda fn: self.add_system(fn, order, name)

    def remove_system(self, fn_or_name: "System | str") -> bool:
        before = len(self._systems)
        self._systems = [s for s in self._systems if s[3] is not fn_or_name and s[2] != fn_or_name]
        return len(self._systems) != before

    @property
    def systems(self) -> list[str]:
        """System names in the order they run."""
        return [s[2] for s in self._systems]

    def step(self, dt: float) -> None:
        """One step: save positions (for blending), run the systems, remove what was destroyed,
        update the spatial hash."""
        if self.stepping:
            raise StateError("world.step() called from inside a step")
        for pos in self._stores.get(Position, {}).values():
            pos.save()
        self.stepping = True
        try:
            if self.profile:
                for _, _, name, fn in list(self._systems):
                    t0 = time.perf_counter()
                    fn(self, dt)
                    ms = (time.perf_counter() - t0) * 1000
                    old = self.timings.get(name)
                    self.timings[name] = ms if old is None else old * 0.9 + ms * 0.1
            else:
                for _, _, _, fn in list(self._systems):
                    fn(self, dt)
        finally:
            self.stepping = False
            for eid in list(self._doomed):
                self._drop(eid)
            self.reindex()
        self.time += dt
        self.steps += 1

    # ----------------------------------------------------------------- drawing
    def draw(self, s: Surface, alpha: float = 1.0, origin: tuple[float, float] = (0.0, 0.0),
             y_sort: bool = False) -> int:
        """Draw every visible sprite, blended ``alpha`` of the way from the last step.

        :param origin: the world point at the surface's top-left (a camera)
        :param y_sort: within a depth, draw lower things later (top-down games, where
            what's nearer the bottom stands in front)
        :returns: how many sprites were drawn
        """
        ox, oy = origin
        rows = []
        for e, pos, sp in self.query(Position, Sprite):
            if not sp.visible:
                continue
            x, y = pos.at(alpha)
            rows.append((sp.depth, y if y_sort else 0.0, e.id, x, y, sp))
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        drawn = 0
        for _, _, _, x, y, sp in rows:
            cx, cy = round(x - ox) + sp.dx, round(y - oy) + sp.dy
            if sp.pixels is not None:
                h = (len(sp.pixels) + 1) // 2
                w = max((len(r) for r in sp.pixels), default=0)
                if cx + w <= 0 or cy + h <= 0 or cx >= s.width or cy >= s.height:
                    continue
                draw_pixels(s, cx, cy * 2, sp.pixels, sp.palette or {})
            elif "\n" in sp.glyph:
                lines = sp.glyph.split("\n")
                if cy + len(lines) <= 0 or cy >= s.height or cx >= s.width:
                    continue
                for i, line in enumerate(lines):
                    if 0 <= cy + i < s.height:
                        for j, ch in enumerate(line):
                            if ch != " ":
                                s.text(cx + j, cy + i, ch, sp.style)
            else:
                if cy < 0 or cy >= s.height or cx >= s.width or cx + len(sp.glyph) <= 0:
                    continue
                s.text(cx, cy, sp.glyph, sp.style)
            drawn += 1
        return drawn

    def __repr__(self) -> str:
        return f"World({len(self)} entities, {len(self._systems)} systems, step {self.steps})"
