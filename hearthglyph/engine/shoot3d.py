"""First-person fighting in 3D levels: weapons in your hand, enemies that see you, hunt you round
corners and fight, health, ammunition and things to pick up::

    from hearthglyph.engine.level3d import load_level3d
    from hearthglyph.engine.shoot3d import Shooter3D

    scene = Shooter3D(load_level3d("bone-cellar"))      # a scene to run or push

A level's ``foe``, ``weapon`` and ``supply`` items are all it needs. :data:`WEAPONS` and
:data:`FOES` say how each behaves, as :class:`Weapon3D` and :class:`FoeKind3D`; give the scene your
own to add to them or change them.

The fight itself is a :class:`Battle3D`, which has no screen: call :meth:`Battle3D.fire` and
:meth:`Battle3D.update`, and it tells ``on_event`` what happens. :class:`Trail3D` is how enemies find
their way, and works for anything that walks.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import HearthValueError, StorageError
from ..term import Key, Surface, key_hints
from ..term.pixels import PixelCanvas
from .kit3d import KITS, load_kit
from .level3d import FOE_NAMES, MOUSE, SUPPLIES, WALK_KEYS, WALK_LABELS, WEAPON_NAMES, Level3D, LevelWalk3D, load_level3d
from .math3d import Mat4, Vec3
from .mesh3d import Mesh, cube
from .model3d import SAMPLES, Actor3D, Clip3D, Key3D, Model3D, Part, load_model
from .props3d import Prop
from .render3d import Camera3D, Object3D, PointLight, Renderer3D
from .world3d import Mark3D, Mover3D, World3D

HELP = {"off": (0.0, 0.0), "gentle": (6.5, 42.0), "strong": (13.0, 80.0)}
"""Help with aiming: how far off (in degrees) a shot still goes to an enemy, and how fast the view
drifts towards one near the middle (degrees a second)."""
FIGHT_KEYS: dict[str, dict[str, tuple[str, ...]]] = {
    "arrows": {**WALK_KEYS["arrows"], "jump": ("w",), "attack": ("space",), "reload": ("t",), "next_weapon": ("tab",), "aim_help": ("h",)},
    "wasd": {**WALK_KEYS["wasd"], "attack": ("f",), "reload": ("r",), "next_weapon": ("tab",), "aim_help": ("h",)}}
"""The keys for fighting, in each layout."""
STAY = 14.0
"""How long the fallen lie there, in seconds."""


# ------------------------------------------------------------------------------- what there is
DAMAGE = ("cut", "pierce", "blunt", "fire")
"""The kinds of damage there are."""
SEEN = 36.0
"""How far off an enemy is drawn from: further, it's lost in the fog anyway, and only takes time."""


@dataclass(frozen=True)
class Weapon3D:
    """How a weapon behaves.

    :param way: ``"swing"`` (whatever's in front, within ``reach``), ``"shot"`` (hits at once) or
        ``"bolt"`` (flies at ``speed``)
    :param model: what's in your hand: a sample's name, or a model file's path; it points towards ``+z``
    :param every: seconds between shots
    :param ammo: what it uses up (``""``: nothing), and ``uses`` how many a shot
    :param clip: shots before it needs reloading, which takes ``reload`` seconds (0: never)
    :param shots: how many go off at once, up to ``spread`` degrees apart
    :param splash: a bolt bursts, hurting everyone this near
    :param push: how hard what's hit is knocked back
    :param held: where it's held: right, up and ahead of your eyes, and its size
    :param hits: the kind of damage it does, one of :data:`DAMAGE` (``""``: cutting for a swing,
        piercing for a shot, fire for a bolt)
    """
    name: str
    way: str = "shot"
    model: str = "crossbow"
    damage: float = 25.0
    reach: float = 60.0
    every: float = 0.6
    ammo: str = ""
    uses: int = 1
    clip: int = 0
    reload: float = 1.2
    shots: int = 1
    spread: float = 0.0
    speed: float = 18.0
    splash: float = 0.0
    push: float = 2.0
    color: str = "#e8d8a0"
    sound: str = "whoosh"
    held: tuple[float, float, float, float] = (0.25, -0.18, 0.34, 0.95)
    hits: str = ""

    @property
    def kind(self) -> str:
        """The kind of damage it does."""
        return self.hits or {"swing": "cut", "shot": "pierce", "bolt": "fire"}[self.way]

    def __post_init__(self) -> None:
        if self.hits not in ("", *DAMAGE):
            raise HearthValueError(f"a weapon hits with {', '.join(DAMAGE)}, not {self.hits!r}")
        if self.way not in ("swing", "shot", "bolt"):
            raise HearthValueError(f"a weapon's way is swing, shot or bolt, not {self.way!r}")
        if not (self.damage >= 0 and self.reach > 0 and self.every > 0 and self.speed > 0 and self.shots >= 1 and self.uses >= 0
                and self.clip >= 0 and self.reload >= 0 and self.splash >= 0 and self.spread >= 0):
            raise HearthValueError(f"{self.name}'s numbers don't make sense")


@dataclass(frozen=True)
class FoeKind3D:
    """How an enemy behaves.

    :param model: a sample's name or a model file's path; of its clips, ``idle``, ``walk``,
        ``attack``, ``hurt`` and ``fall`` are played, where it has them
    :param sight: how far it sees; ``reach`` how near it has to be to strike; ``every`` seconds between
        attacks, each landing ``windup`` seconds in
    :param throws: a :class:`Weapon3D` it uses from further off (its ``reach`` is how far)
    :param keep: it tries to stay this far from you
    :param fly: how high it hovers (0: it walks)
    :param flinch: the chance, 0 to 1, that being hurt stops what it's doing
    :param takes: how much of each kind of damage it takes, as ``((kind, share), ...)``; 1 for any kind
        not said. Stone takes little from bolts: ``(("pierce", 0.15), ("blunt", 1.6))``
    :param summons: the name of an enemy it calls to its side as it's hurt, each time its health
        falls to one of ``summon_at`` (shares of all it had, such as ``(0.66, 0.33)``)
    """
    name: str
    model: str = "skeleton"
    hp: float = 50.0
    speed: float = 2.6
    damage: float = 10.0
    sight: float = 18.0
    reach: float = 1.7
    every: float = 1.4
    windup: float = 0.42
    throws: Weapon3D | None = None
    keep: float = 0.0
    fly: float = 0.0
    height: float = 1.7
    radius: float = 0.35
    scale: float = 1.0
    flinch: float = 0.6
    sound: str = "bump"
    takes: tuple[tuple[str, float], ...] = ()
    summons: str = ""
    summon_at: tuple[float, ...] = ()

    def taken(self, kind: str) -> float:
        """The share of a kind of damage it takes."""
        return dict(self.takes).get(kind, 1.0)

    def __post_init__(self) -> None:
        for kind, share in self.takes:
            if kind not in DAMAGE or not share >= 0:
                raise HearthValueError(f"{self.name} takes {', '.join(DAMAGE)}, each 0 or more, not {kind!r} {share!r}")
        if any(not 0 < s < 1 for s in self.summon_at) or bool(self.summon_at) != bool(self.summons):
            raise HearthValueError(f"{self.name} summons something at shares of its health between 0 and 1, or nothing")
        if not (self.hp > 0 and self.height > 0 and self.radius > 0 and self.scale > 0 and self.speed >= 0 and self.every > 0):
            raise HearthValueError(f"{self.name}'s numbers don't make sense")


WEAPONS: dict[str, Weapon3D] = {
    "sword": Weapon3D("sword", "swing", "sword", damage=34, reach=2.3, every=0.5, push=3.5, sound="whoosh", held=(0.31, -0.17, 0.4, 0.8)),
    "crossbow": Weapon3D("crossbow", "shot", "crossbow", damage=30, every=0.55, ammo="bolts", clip=6, reload=1.7, push=2.5, sound="thud"),
    "staff": Weapon3D("staff", "bolt", "staff", damage=45, every=0.85, ammo="embers", splash=2.2, speed=15, push=4, color="#ff9a3a",
                      sound="cast", held=(0.33, -0.2, 0.42, 1.2)),
}
"""The weapons that come with hearthglyph, by name."""
THROWN: dict[str, Weapon3D] = {"spark": Weapon3D("spark", "bolt", "", damage=10, reach=17, speed=10, color="#5ab0ff", sound="zap")}
"""Weapons only enemies use."""
FOES: dict[str, FoeKind3D] = {
    "skeleton": FoeKind3D("skeleton", "skeleton", hp=70, speed=3.3, damage=10, every=1.25, windup=0.4, flinch=0.4),
    "golem": FoeKind3D("golem", "golem", hp=260, speed=2.5, damage=28, sight=16, reach=2.3, every=1.7, windup=0.5, height=2.2, radius=0.6, flinch=0.12,
                       sound="thud"),
    "wisp": FoeKind3D("wisp", "wisp", hp=45, speed=3.0, damage=6, sight=20, reach=1.4, keep=6.0, fly=1.0, height=0.9, radius=0.35, windup=0.35,
                      every=1.6, throws=THROWN["spark"], sound="zap"),
}
"""The enemies that come with hearthglyph, by name."""


def model_of(name: str) -> Model3D:
    """A weapon's or an enemy's model, by its name; a file is read again if it has changed."""
    return _model(name, _stamp(name))


def _stamp(name: str) -> int:
    if name in KITS or name in SAMPLES or name in SUPPLIES:
        return 0
    try:
        return Path(name).stat().st_mtime_ns
    except OSError as e:
        raise StorageError(f"couldn't find the model {Path(name).name}", cause=e, path=name) from e


@lru_cache(maxsize=64)
def _model(name: str, stamp: int) -> Model3D:
    return load_kit(name).model() if name in KITS else load_model(name) if name in SAMPLES else load_model(Path(name))


@lru_cache(maxsize=64)
def _turning(name: str, size: float, stamp: int) -> Prop:
    """A model to be picked up: at an angle, turning and bobbing."""
    if name in SUPPLIES:
        parts = [Part("it", _supply(name), glow=name == "embers")]
    else:
        parts = [replace(p, parent=p.parent or "it", materials=()) for p in _model(name, stamp).order]
        parts.insert(0, Part("it", Mesh([], [])))
    lo, hi = Model3D(parts).bounds
    k = size / max(0.01, *(hi - lo))
    base = Mat4.translation(0, 0.75, 0) @ Mat4.rotation_x(-25) @ Mat4.scaling(k) @ Mat4.translation(*(lo.lerp(hi, 0.5) * -1))
    whole = Mesh.join(p.mesh.transformed(base) for p in parts if p.mesh.faces)
    spin = Clip3D("spin", 3.0, {"it": [Key3D(0), Key3D(1.5, (0, 180, 0), (0, 0.08, 0)), Key3D(3.0, (0, 360, 0))]}, loop=True)
    return Prop(Model3D([Part("it", whole, (0, 0, 0), glow=parts[0].glow)], [spin], "pickup"))


def _supply(name: str) -> Mesh:
    from .mesh3d import box, cylinder, octahedron
    if name == "health":                                           # a round flask of something red
        from .mesh3d import sphere
        return Mesh.join([sphere(0.16, "#d8302a", 8, 6), cylinder(0.05, 0.16, "#e8c0b0", 8).transformed(Mat4.translation(0, 0.2, 0)),
                          cylinder(0.065, 0.05, "#7a5230", 8).transformed(Mat4.translation(0, 0.29, 0))])
    if name == "bolts":
        return Mesh.join(box(0.03, 0.03, 0.5, "#e8d8a0").transformed(Mat4.translation(x, y, 0)) for x, y in ((-0.05, 0), (0.05, 0), (0, 0.06)))
    return Mesh.join([octahedron(0.16, ["#ffb050", "#ff7a2a"]), octahedron(0.09, "#ffd890").transformed(Mat4.translation(0.17, 0.05, 0.05))])


def pickup_model(kind: str, name: str, arms: Mapping[str, Weapon3D] | None = None) -> Prop:
    """What a ``weapon`` (one of ``arms``, or of :data:`WEAPONS`) or a ``supply`` looks like, waiting
    to be picked up."""
    if kind == "weapon":
        name = (WEAPONS if arms is None else arms)[name].model
    return _turning(name, 0.9 if kind == "weapon" else 0.5, _stamp(name))


# ------------------------------------------------------------------------------- finding the way
class Trail3D:
    """The way to somewhere that moves, for any number of followers: up stairs, through doors that
    aren't locked, and round what's in the way. The ground is felt out as it's needed, a little
    each :meth:`update`, and remembered; :meth:`forget` it when the world changes.

    :param reach: how far the trail goes, in steps of ``cell``
    :param radius: how wide a body has to fit
    """

    def __init__(self, world: World3D, cell: float = 0.75, reach: int = 48, radius: float = 0.34, height: float = 1.6, step: float = 0.6):
        self.world, self.cell, self.reach = world, cell, reach
        self.half, self.height, self.step = (radius, height / 2, radius), height, step
        self.forget()

    def forget(self) -> None:
        """Feel the ground out again."""
        self._cells: dict[tuple[int, int], list[Vec3]] = {}
        self._next: dict[Vec3, list[Vec3]] = {}
        self.values: dict[Vec3, int] = {}
        """How many steps from each place it knows to the end of the trail."""
        self._growing: dict[Vec3, int] | None = None
        self._edge: deque[Vec3] = deque()
        self._goal: Vec3 | None = None

    def _known(self, at: Vec3) -> Vec3 | None:
        """The place that's been felt out nearest to a point, if it's in one's cell."""
        x, z = round(at.x / self.cell), round(at.z / self.cell)
        best = None
        for p in self._cells.get((x, z), ()):
            if abs(p.y - at.y) < 0.9 and (best is None or abs(p.y - at.y) < abs(best.y - at.y)):
                best = p
        return best

    def _place(self, at: Vec3) -> Vec3:
        p = self._known(at)
        if p is None:
            p = at
            self._cells.setdefault((round(at.x / self.cell), round(at.z / self.cell)), []).append(p)
        return p

    def _go(self, a: Vec3, b: Vec3) -> Vec3 | None:
        """Can a body walk from standing at one point to over another? Where it ends up."""
        up, w = (0, self.height / 2, 0), self.world
        top = w.trace(a + up, a + up + (0, self.step, 0), self.half).at
        over = w.trace(top, Vec3(b.x, top.y, b.z), self.half)
        if over.block is not None:
            return None
        down = w.trace(over.at, over.at - (0, top.y - up[1] - a.y + self.step + 0.05, 0), self.half)
        if down.block is None or down.stuck or down.normal.y < 0.7:
            return None
        return down.at - up

    def _beside(self, at: Vec3) -> list[Vec3]:
        got = self._next.get(at)
        if got is None:
            c = self.cell
            x, z = round(at.x / c), round(at.z / c)
            got = []
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                p = self._go(at, Vec3((x + dx) * c, at.y, (z + dz) * c))
                if p is not None:
                    got.append(self._place(p))
            self._next[at] = got
        return got

    def update(self, goal: Sequence[float], work: int = 40) -> None:
        """Lead to ``goal`` (someone's feet), feeling out at most ``work`` new places now."""
        goal = Vec3(*goal)
        if self._growing is None:
            if self._goal is not None and self._goal.distance(goal) < self.cell * 0.7:
                return
            self._goal = goal
            c = self.cell
            start = self._known(goal)
            if start is None:                                      # onto the grid: the nearest crossing that can be walked to
                here = sorted((Vec3(x * c, goal.y, z * c) for x in (math.floor(goal.x / c), math.ceil(goal.x / c))
                               for z in (math.floor(goal.z / c), math.ceil(goal.z / c))), key=goal.distance)
                start = next((self._place(p) for p in (self._go(goal, h) for h in here) if p is not None), None)
            if start is None:
                self._goal = None
                return
            self._growing, self._edge = {start: 0}, deque([start])
        shut = [m.block for m in self.world.machines if m.kind == "door" and not m.key and m.by_hand and not m.block.off]
        shut += [b for g in self.world.gadgets for b in g.shut if not b.off]
        for b in shut:                                             # doors that would open to a push
            b.off = True
        try:
            new, old = 0, 0
            while self._edge and new < work and old < 400:
                at = self._edge.popleft()
                far = self._growing[at] + 1
                if far > self.reach:
                    continue
                if at in self._next:
                    old += 1
                else:
                    new += 1
                for p in self._beside(at):
                    if p not in self._growing:
                        self._growing[p] = far
                        self._edge.append(p)
        finally:
            for b in shut:
                b.off = False
        if not self._edge:
            self.values, self._growing = self._growing, None

    def onward(self, at: Sequence[float]) -> Vec3 | None:
        """Where someone standing at ``at`` should head next (None: the trail doesn't come here)."""
        here = Vec3(*at)
        p = self._known(here)
        if p is None or p not in self.values:
            c = self.cell
            near = [q for dx in (-1, 0, 1) for dz in (-1, 0, 1)
                    for q in self._cells.get((round(here.x / c) + dx, round(here.z / c) + dz), ()) if q in self.values and abs(q.y - here.y) < 0.9]
            if not near:
                return None
            return min(near, key=lambda q: here.distance(q) + self.values[q] * 0.1)
        path = [p]
        for _ in range(4):                                          # look a few steps on, to cut corners
            on = min((q for q in self._beside(path[-1]) if q in self.values), key=lambda q: self.values[q], default=None)
            if on is None or self.values[on] >= self.values[path[-1]]:
                break
            path.append(on)
        up = Vec3(0, self.height / 2 + 0.25, 0)
        for q in reversed(path[2:]):
            if abs(q.y - here.y) < 0.15 and self.world.trace(here + up, q + up, self.half).block is None:
                return q
        return path[1] if len(path) > 1 else path[0]


# ------------------------------------------------------------------------------- those who fight
class Foe3D:
    """An enemy in the world: a body (a :class:`~hearthglyph.engine.world3d.Mover3D`), a model that
    plays its clips, and a mind of its own. Its ``state`` is ``"idle"``, ``"hunt"``, ``"attack"``,
    ``"hurt"`` or ``"dead"``."""

    def __init__(self, world: World3D, kind: FoeKind3D, at: Sequence[float], yaw: float = 0.0, name: str = "", carries: str = ""):
        self.kind, self.name = kind, name
        self.carries = carries
        """The name of a key it drops when it's beaten."""
        self.summoned = 0                                          # how many of kind.summon_at have been called
        lift = kind.fly
        self.body = Mover3D(world, (at[0], at[1] + lift, at[2]), yaw, kind.height, kind.radius, eye=kind.height * 0.85, gravity=0.0 if lift else 20.0)
        self.actor = Actor3D(model_of(kind.model), scale=kind.scale)
        self.hp = kind.hp
        self.state = "idle"
        self.since = 0.0
        """Seconds in this state."""
        self.sees = False
        self.wait = 0.0                                            # until it can attack again
        self.lost = 0.0                                            # since it last saw you
        self.throwing: Weapon3D | None = None
        self.struck = False                                        # has this attack landed?
        self.flash = 0.0
        self._look = 0.0
        self._next: Vec3 | None = None
        self._think = 0.0
        self._stuck = 0.0
        self._shove = Vec3()
        self._play("idle")
        self._stand()

    def __repr__(self) -> str:
        return f"<Foe3D {self.kind.name}, {self.state}, {self.hp:g} left>"

    @property
    def alive(self) -> bool:
        """Is it still up?"""
        return self.state != "dead"

    @property
    def middle(self) -> Vec3:
        """The middle of its body."""
        return self.body.middle

    def _play(self, *names: str) -> None:
        clip = next((n for n in names if n in self.actor.model.clips), None)
        if clip is not None:
            self.actor.play(clip, restart=names[0] in ("attack", "hurt"))

    def _become(self, state: str) -> None:
        self.state, self.since = state, 0.0

    def _stand(self) -> None:
        b = self.body
        drop = 0.5 * self.kind.scale if self.kind.fly else 0.0     # a hovering model's middle is half a unit up
        self.actor.at = b.at + (0, self.kind.height / 2 - drop if self.kind.fly else -b._dip, 0)
        self.actor.turn = (0, 180 - b.yaw, 0)

    def objects(self) -> list[Object3D]:
        """What to draw."""
        things = self.actor.objects()
        for o, p in zip(things, self.actor.model.order):
            o.glow = p.glow or self.flash > 0
            o.seen = SEEN
        return things

    def _face(self, at: Vec3, dt: float, speed: float = 360.0) -> float:
        """Turn towards a point; how far off it still is, in degrees."""
        b = self.body
        want = math.degrees(math.atan2(at.x - b.at.x, -(at.z - b.at.z)))
        off = (want - b.yaw + 180) % 360 - 180
        b.turn(max(-speed * dt, min(speed * dt, off)))
        return abs(off)

    def update(self, dt: float, battle: "Battle3D") -> None:
        """Think and act for ``dt`` seconds."""
        k, b, you = self.kind, self.body, battle.you
        self.since += dt
        self.flash = max(0.0, self.flash - dt)
        self.wait = max(0.0, self.wait - dt)
        if self._shove.length > 0.05:
            b.move(self._shove.x * dt, self._shove.z * dt)
            self._shove = self._shove * math.exp(-7 * dt)
        if self.state == "dead":
            if k.fly and self.since < 0.7:
                b._go(b.at, (0, -dt, 0))
            elif not k.fly:
                b.update(dt)
            self.actor.update(dt)
            self._stand()
            return
        self._look -= dt
        apart = you.middle - self.middle
        far = Vec3(apart.x, 0, apart.z).length
        if self._look <= 0:
            self._look = 0.18 + battle.rng.random() * 0.08
            near = battle.alive and apart.length < k.sight
            if near and self.state == "idle":                       # it has to be looking your way, or you're very close
                a = math.radians(b.yaw)
                near = far < 3 or (apart.x * math.sin(a) - apart.z * math.cos(a)) > far * 0.2
            self.sees = near and b.world.sees(b.eyes, you.eyes)
        self.lost = 0.0 if self.sees else self.lost + dt
        if self.state == "idle":
            if self.sees:
                self.wake(battle)
        elif not battle.alive or self.lost > 12:
            if self.state != "idle":
                self._become("idle")
                self._play("idle")
        elif self.state == "hurt":
            if self.since > 0.32:
                self._become("hunt")
        elif self.state == "attack":
            self._face(you.at, dt, 160)
            if not self.struck and self.since >= k.windup:
                self.struck = True
                if self.throwing is not None:
                    battle.launch(self.throwing, self.middle + apart.normalized() * (k.radius + 0.15), you.middle + (0, 0.2, 0) - self.middle, self)
                elif far <= k.reach + 0.35 and abs(apart.y) < k.height and b.world.sees(b.eyes, you.eyes):
                    battle.hurt(k.damage, self.middle)
            if self.since > max(k.windup + 0.3, getattr(self.actor.clip, "length", 0.6)):
                self._become("hunt")
        if self.state == "hunt":
            self._hunt(dt, battle, apart, far)
        if k.fly:
            floor = b._go(b.at, (0, -k.fly - 1.0, 0)).at.y
            want = max(floor + k.fly, min(you.at.y + 0.9, floor + k.fly + 1.5) if self.sees else floor + k.fly)
            b.at = b._go(b.at, (0, max(-2 * dt, min(2 * dt, want - b.at.y)), 0)).at
        else:
            b.update(dt)
        self.actor.update(dt)
        self._stand()

    def wake(self, battle: "Battle3D") -> None:
        """Notice you."""
        if self.state == "idle":
            self._become("hunt")
            self.wait = max(self.wait, 0.35)
            self.lost = 0.0
            battle.tell("spot", self)

    def _hunt(self, dt: float, battle: "Battle3D", apart: Vec3, far: float) -> None:
        k, b, you = self.kind, self.body, battle.you
        if self.sees and self.wait <= 0:
            strike = far <= k.reach and abs(apart.y) < k.height
            if strike or k.throws is not None and apart.length <= k.throws.reach:
                if self._face(you.at, dt) < 25:
                    self.throwing, self.struck = None if strike else k.throws, False
                    self.wait = k.every * (0.85 + battle.rng.random() * 0.3)
                    self._become("attack")
                    self._play("attack")
                    return
        self._think -= dt
        back = self.sees and k.keep and far < k.keep * 0.8
        if self._think <= 0:
            self._think = 0.2
            if self.sees and (abs(apart.y) < 0.8 or k.fly):
                self._next = you.at
            else:
                self._next = battle.trail_for(b.radius).onward(b.at - (0, k.fly, 0))
        if self.sees and (far < k.reach * 0.8 or k.keep and k.keep * 0.8 <= far <= k.keep * 1.2):
            self._face(you.at, dt)
            self._play("idle")
            return
        if self._next is None:
            self._play("idle")
            return
        way = Vec3(self._next.x - b.at.x, 0, self._next.z - b.at.z)
        if way.length < 0.12:
            self._think = 0.0
            return
        way = way.normalized()
        self._face(you.at if back else b.at + way, dt, 420)
        go = min(k.speed * dt, 1.0) * (-0.8 if back else 1)
        was = b.at
        b.move(way.x * go, way.z * go)
        moved = Vec3(b.at.x - was.x, 0, b.at.z - was.z).length
        self._stuck = self._stuck + dt if moved < abs(go) * 0.3 else 0.0
        if self._stuck > 0.25:                                     # a door, perhaps
            self._stuck = 0.0
            said = None if back else b.world.use(b, (), k.radius + 1.0)
            if said == "closing":
                b.world.use(b, (), k.radius + 1.0)                 # it was open already: leave it so
            if said != "opening":                                  # caught on something: a step to one side
                side = battle.rng.choice((-1, 1))
                self._next, self._think = b.at + (way.z * side - way.x * 0.5, 0, -way.x * side - way.z * 0.5), 0.35
        self._play("walk", "idle")


class Shot3D:
    """Something flying: a bolt of fire, a spark."""

    def __init__(self, weapon: Weapon3D, at: Vec3, way: Vec3, by: Any):
        self.weapon, self.at, self.by = weapon, at, by
        self.speed = way.normalized() * weapon.speed
        self.left = weapon.reach / weapon.speed
        self.lamp = PointLight(at, 5.0, 0.9)
        self._thing = Object3D(cube(0.2, weapon.color), glow=True)

    def object(self, t: float) -> Object3D:
        """What to draw."""
        self._thing.at, self._thing.turn = self.at, (t * 500 % 360, t * 700 % 360, 0)
        return self._thing


class Battle3D:
    """A fight: you, your weapons and health, the enemies, and everything in the air.

    :param you: your body
    :param on_event: ``fn(event, what)``: ``fire`` (the weapon), ``empty``, ``reload``, ``ready``,
        ``hit`` and ``dead`` (the enemy), ``spot`` (an enemy that has seen you), ``throw``, ``burst``
        (where), ``hurt`` (how much), ``died``, ``got`` (what you picked up)
    :param help: how much help with aiming: a key of :data:`HELP`
    :param seed: the same seed and the same moves make the same fight
    """
    most_health = 100.0

    def __init__(self, world: World3D, you: Mover3D, foes: Iterable[Foe3D] = (), weapons: Sequence[str] = ("sword",),
                 ammo: Mapping[str, int] | None = None, on_event: Callable[[str, Any], Any] | None = None, help: str = "gentle",
                 arms: Mapping[str, Weapon3D] | None = None, seed: int | None = None, kinds: Mapping[str, FoeKind3D] | None = None):
        if help not in HELP:
            raise HearthValueError(f"no such help with aiming: {help!r}", hint=", ".join(HELP))
        self.world, self.you, self.foes = world, you, list(foes)
        self.arms = {**WEAPONS, **(arms or {})}
        self.kinds = {**FOES, **(kinds or {})}
        """The enemies there are, for those that summon others."""
        self.on_event, self.help = on_event, help
        self.rng = random.Random(seed)
        self.health = self.most_health
        self.ammo: dict[str, int] = dict(ammo or {})
        self.loaded: dict[str, int] = {}
        self.weapons: list[str] = []
        """The names of those you carry, in order."""
        self.using = 0
        self.shots: list[Shot3D] = []
        self.trails: dict[float, Trail3D] = {}
        """The way to you, for bodies of different widths (see :meth:`trail_for`)."""
        self.t = 0.0
        self.beaten = 0
        self.cool = 0.0
        """Seconds until you can attack again."""
        self.loading = 0.0
        """Seconds until your weapon's reloaded."""
        self.swung = 9.0
        """Seconds since you last attacked."""
        self.hurt_from: tuple[float, Vec3] = (9.0, Vec3())
        """Seconds since you were last hurt, and where from."""
        self._sparks: list[list[Any]] = []
        self._spark_things = [Object3D(cube(0.06), glow=True) for _ in range(28)]
        self._swing: tuple[float, Vec3 | None] | None = None
        self._lamps = list(world.lamps)
        for w in weapons:
            self.give(w)
        self.using, self.cool = 0, 0.0

    # ---------------------------------------------------------------- you
    @property
    def alive(self) -> bool:
        """Are you still up?"""
        return self.health > 0

    @property
    def weapon(self) -> Weapon3D | None:
        """What's in your hand."""
        return self.arms[self.weapons[self.using]] if self.weapons else None

    @property
    def left(self) -> int:
        """How many enemies are still up."""
        return sum(f.alive for f in self.foes)

    def tell(self, event: str, what: Any = None) -> None:
        """Pass an event on."""
        if self.on_event is not None:
            self.on_event(event, what)

    def give(self, name: str, amount: int | None = None) -> bool:
        """Give yourself a weapon (with some ammunition), or a supply: ``health``, or any kind of
        ammunition. False if you've no use for it."""
        if name in self.arms:
            w = self.arms[name]
            if w.ammo:
                self.ammo[w.ammo] = self.ammo.get(w.ammo, 0) + (amount if amount is not None else max(w.clip * 2, 8))
            if name not in self.weapons:
                self.weapons.append(name)
                if w.clip:
                    self.loaded[name] = 0
                    self._load(name)
                self.choose(len(self.weapons) - 1)
            return True
        if amount is None:
            amount = SUPPLIES.get(name, 10)
        if name == "health":
            if self.health >= self.most_health:
                return False
            self.health = min(self.most_health, self.health + amount)
        else:
            self.ammo[name] = self.ammo.get(name, 0) + amount
        return True

    def choose(self, n: int) -> None:
        """Take another weapon in hand, by its place in :attr:`weapons`."""
        if 0 <= n < len(self.weapons) and n != self.using:
            self.using, self.loading, self.cool, self.swung, self._swing = n, 0.0, max(self.cool, 0.25), 9.0, None

    def _load(self, name: str) -> None:
        w = self.arms[name]
        take = min(w.clip - self.loaded.get(name, 0), self.ammo.get(w.ammo, 0) if w.ammo else w.clip)
        self.loaded[name] = self.loaded.get(name, 0) + take
        if w.ammo:
            self.ammo[w.ammo] -= take

    def reload(self) -> bool:
        """Start reloading, if there's any need and anything to do it with."""
        w = self.weapon
        if w is None or not w.clip or self.loading > 0 or self.loaded.get(w.name, 0) >= w.clip or w.ammo and not self.ammo.get(w.ammo, 0):
            return False
        self.loading = w.reload
        self.tell("reload", w)
        return True

    def aim(self, way: Sequence[float] | None = None) -> Vec3:
        """Which way a shot would go: straight ahead (or ``way``), or to an enemy near enough to that
        for the help with aiming."""
        ahead = self.you.camera.forward if way is None else Vec3(*way).normalized()
        yaw, pitch = math.degrees(math.atan2(ahead.x, -ahead.z)), math.degrees(math.asin(max(-1.0, min(1.0, ahead.y))))
        side = HELP[self.help][0]
        if not side:
            return ahead
        eyes = self.you.eyes
        best = None
        for f in self.foes:
            if f.alive:
                way = f.middle - eyes
                off = abs((math.degrees(math.atan2(way.x, -way.z)) - yaw + 180) % 360 - 180)
                rise = math.degrees(math.atan2(way.y, math.hypot(way.x, way.z)))
                near = side + math.degrees(math.atan2(f.kind.radius, max(0.3, way.length)))
                if off < near and abs(rise - pitch) < side * 5 and (best is None or off < best[0]) and self.world.sees(eyes, f.middle):
                    best = off, way
        return best[1].normalized() if best else ahead

    def fire(self, way: Sequence[float] | None = None) -> bool:
        """Attack with what's in your hand, ``way`` if you say (else where you're looking). False
        if it isn't ready."""
        w = self.weapon
        if w is None or not self.alive or self.cool > 0 or self.loading > 0:
            return False
        have = self.loaded.get(w.name, 0) if w.clip else self.ammo.get(w.ammo, 0) if w.ammo else w.uses
        if have < w.uses:
            self.cool = 0.3
            if not self.reload():
                self.tell("empty", w)
            return False
        if w.clip:
            self.loaded[w.name] = have - w.uses
        elif w.ammo:
            self.ammo[w.ammo] = have - w.uses
        self.cool, self.swung = w.every, 0.0
        self.tell("fire", w)
        aim = Vec3(*way).normalized() if way is not None else self.aim()
        if w.way == "swing":
            self._swing = (0.12, aim if way is not None else None)   # it lands a moment later
            return True
        for f in self.foes:                                         # the noise carries
            if f.state == "idle" and f.middle.distance(self.you.at) < 11:
                f.wake(self)
        for _ in range(w.shots):
            go = aim
            if w.spread:
                go = (aim + Vec3(*(self.rng.gauss(0, math.radians(w.spread) / 2) for _ in range(3)))).normalized()
            if w.way == "bolt":
                self.launch(w, self.you.eyes + go * 0.4 - (0, 0.12, 0), go, None)
            else:
                self._shoot(w, self.you.eyes, go)
        if w.clip and self.loaded[w.name] < w.uses:
            self.cool = max(self.cool, 0.2)
        return True

    def _shoot(self, w: Weapon3D, start: Vec3, way: Vec3) -> None:
        hit = self.world.ray(start, way, w.reach)
        far = start.distance(hit.at)
        foe, at = self.struck(start, way, far)
        if foe is not None:
            self.harm(foe, w.damage, way, w.push, start + way * at, w.kind)
        elif hit.block is not None:
            self.spark(hit.at + hit.normal * 0.05, w.color, 4, hit.normal)
            self.tell("miss", hit.at)

    def struck(self, start: Vec3, way: Vec3, reach: float) -> tuple[Foe3D | None, float]:
        """The first enemy along a line, and how far off."""
        best: tuple[Foe3D | None, float] = (None, reach)
        for f in self.foes:
            if f.alive:
                far = _through(start, way, f.middle, (f.kind.radius + 0.12, f.kind.height / 2 + 0.08, f.kind.radius + 0.12))
                if far is not None and far < best[1]:
                    best = f, far
        return best

    def _slash(self, w: Weapon3D, aim: Vec3) -> None:
        eyes, any_hit = self.you.eyes, False
        for f in self.foes:
            way = f.middle - eyes
            flat, ahead = Vec3(way.x, 0, way.z), Vec3(aim.x, 0, aim.z).normalized()
            if f.alive and flat.length < w.reach + f.kind.radius and abs(way.y) < w.reach and flat.dot(ahead) > flat.length * 0.6 \
                    and self.world.sees(eyes, f.middle):
                self.harm(f, w.damage, flat.normalized(), w.push, f.middle - flat.normalized() * f.kind.radius, w.kind)
                any_hit = True
        if not any_hit:
            t = self.world.ray(eyes, aim, w.reach)
            if t.block is not None:
                self.spark(t.at + t.normal * 0.05, "#ffe8a0", 5, t.normal)
                self.tell("miss", t.at)

    # ---------------------------------------------------------------- what happens to people
    def harm(self, foe: Foe3D, damage: float, way: Sequence[float] = (0, 0, 0), push: float = 0.0, at: Vec3 | None = None,
             kind: str = "") -> None:
        """Hurt an enemy, with a kind of damage (one of :data:`DAMAGE`, or ``""`` for all of it)."""
        if not foe.alive:
            return
        share = foe.kind.taken(kind) if kind else 1.0
        damage *= share
        if share < 0.5:
            self.tell("shrug", foe)                                # it hardly felt that
        foe.hp -= damage
        foe.flash = 0.09
        way = Vec3(*way)
        foe._shove = foe._shove + Vec3(way.x, 0, way.z) * (push / max(0.5, foe.kind.radius * 2.6))
        self.spark(at or foe.middle, "#ffffff" if foe.kind.fly else "#e8c890", 7, way * -1)
        foe.lost = 0.0
        if foe.hp <= 0:
            foe.hp = 0
            foe._become("dead")
            foe._play("fall")
            self.beaten += 1
            self.tell("dead", foe)
            if foe.carries:
                self.tell("drop", foe)
            return
        self.tell("hit", foe)
        self._summon(foe)
        if foe.state == "idle":
            foe.wake(self)
        if foe.state != "hurt" and self.rng.random() < foe.kind.flinch:
            foe._become("hurt")
            foe._play("hurt", "idle")

    def _summon(self, foe: Foe3D) -> None:
        k = foe.kind
        marks = sorted(k.summon_at, reverse=True)
        while foe.summoned < len(marks) and foe.hp <= k.hp * marks[foe.summoned]:
            foe.summoned += 1
            kind = self.kinds.get(k.summons)
            if kind is None:
                return
            for turn in (90, -90, 180, 45, -45, 0):                 # beside it, wherever there's room
                a = math.radians(foe.body.yaw + turn)
                at = foe.body.at + Vec3(math.sin(a), 0, -math.cos(a)) * (k.radius + kind.radius + 0.6)
                if self.world.trace(foe.middle, Vec3(at.x, foe.middle.y, at.z), (kind.radius, kind.height / 3, kind.radius)).fraction >= 1:
                    break
            new = Foe3D(self.world, kind, (at.x, foe.body.at.y, at.z), foe.body.yaw)
            self.foes.append(new)
            new.wake(self)
            self.spark(new.middle, "#c8a0ff", 16, Vec3(0, 1, 0))
            self.tell("summon", new)

    def hurt(self, damage: float, source: Sequence[float] | None = None) -> None:
        """Hurt you, from somewhere."""
        if not self.alive or damage <= 0:
            return
        self.health = max(0.0, self.health - damage)
        self.hurt_from = (0.0, Vec3(*source) if source is not None else self.you.at)
        self.tell("hurt", damage)
        if not self.alive:
            self.tell("died")

    def launch(self, weapon: Weapon3D, at: Vec3, way: Vec3, by: Any) -> Shot3D:
        """Send something flying."""
        s = Shot3D(weapon, at, way, by)
        self.shots.append(s)
        if by is not None:
            self.tell("throw", by)
        return s

    def spark(self, at: Vec3, color: str, n: int = 6, way: Vec3 = Vec3(0, 1, 0)) -> None:
        """A few bright bits, thrown out."""
        r = self.rng
        for _ in range(n):
            go = Vec3(r.uniform(-1, 1), r.uniform(-0.2, 1.4), r.uniform(-1, 1)) * 2 + way * 1.5
            self._sparks.append([at, go, r.uniform(0.2, 0.45), color])
        del self._sparks[:-len(self._spark_things)]

    # ---------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        """Move the fight on by ``dt`` seconds. (Move yourself, and update the world, first.)"""
        self.t += dt
        self.cool, self.swung = max(0.0, self.cool - dt), self.swung + dt
        self.hurt_from = (self.hurt_from[0] + dt, self.hurt_from[1])
        w = self.weapon
        if self.loading > 0 and w is not None:
            self.loading -= dt
            if self.loading <= 0:
                self.loading = 0.0
                self._load(w.name)
                self.tell("ready", w)
        if self._swing is not None:
            left, aim = self._swing
            self._swing = (left - dt, aim) if left > dt else None
            if self._swing is None and w is not None and self.alive:
                self._slash(w, aim or self.aim())
        if self.alive:                                             # only the trails hunters use, sharing the work
            busy = {id(t): t for t in (self.trail_for(f.kind.radius) for f in self.foes if f.state not in ("idle", "dead"))}
            for t in busy.values():
                t.update(self.you.at, max(12, 40 // len(busy)))
        for f in self.foes:
            f.update(dt, self)
        self.foes = [f for f in self.foes if f.alive or f.since < STAY]
        self._apart()
        for s in list(self.shots):
            self._fly(s, dt)
        for p in self._sparks:
            p[0], p[1], p[2] = p[0] + p[1] * dt, p[1] - (0, 9 * dt, 0), p[2] - dt
        self._sparks = [p for p in self._sparks if p[2] > 0]
        self.world.lamps = self._lamps + [s.lamp for s in self.shots[-2:]]

    def trail_for(self, radius: float) -> Trail3D:
        """The way to you for a body that wide."""
        wide = next((w for w in (0.4, 0.65, 1.0) if radius <= w - 0.03), radius + 0.05)
        if wide not in self.trails:
            self.trails[wide] = Trail3D(self.world, radius=wide)
            self.trails[wide].update(self.you.at)
        return self.trails[wide]

    def forget(self) -> None:
        """The world has changed: feel out the ways through it again."""
        for t in self.trails.values():
            t.forget()

    def _apart(self) -> None:
        """Nobody stands in anybody else."""
        up = [f for f in self.foes if f.alive]
        for i, f in enumerate(up):
            for other in (*[g.body for g in up[i + 1:]], self.you):
                a, b = f.body, other
                gap = Vec3(b.at.x - a.at.x, 0, b.at.z - a.at.z)
                near = a.radius + b.radius + 0.05 - gap.length
                if near > 0 and abs(b.middle.y - a.middle.y) < (a.height + b.height) / 2:
                    way = gap.normalized() if gap.length > 1e-3 else Vec3(1, 0, 0)
                    a.move(-way.x * near / 2, -way.z * near / 2)
                    b.move(way.x * near / 2, way.z * near / 2)

    def _fly(self, s: Shot3D, dt: float) -> None:
        by = s.speed * dt
        way, far = s.speed.normalized(), by.length
        t = self.world.ray(s.at, way, far)
        reach = s.at.distance(t.at) if t.block is not None else far
        hit: Any = None
        if s.by is None:
            foe, at = self.struck(s.at, way, reach)
            if foe is not None:
                hit, reach = foe, at
        elif self.alive:
            at_you = _through(s.at, way, self.you.middle, (self.you.radius + 0.08, self.you.height / 2, self.you.radius + 0.08))
            if at_you is not None and at_you <= reach:
                hit, reach = self.you, at_you
        s.at = s.at + way * reach
        s.lamp.at = s.at
        s.left -= dt
        if hit is None and t.block is None and s.left > 0:
            return
        self.shots.remove(s)
        w = s.weapon
        if hit is self.you:
            self.hurt(w.damage, s.at - way)
        elif hit is not None:
            self.harm(hit, w.damage, way, w.push, s.at, w.kind)
        if hit is not None or t.block is not None:
            self.spark(s.at - way * 0.1, w.color, 14 if w.splash else 6, way * -1)
        if w.splash:
            self.tell("burst", s.at)
            for f in self.foes:
                gap = f.middle.distance(s.at)
                if f is not hit and f.alive and gap < w.splash + f.kind.radius and self.world.sees(s.at - way * 0.15, f.middle):
                    self.harm(f, w.damage * (1 - 0.6 * gap / (w.splash + f.kind.radius)), (f.middle - s.at).normalized(), w.push, kind=w.kind)
            gap = self.you.middle.distance(s.at)
            if gap < w.splash * 0.8:
                self.hurt(w.damage * 0.35 * (1 - gap / w.splash), s.at)

    def things(self) -> list[Object3D]:
        """Everyone and everything in the fight, to draw with the world."""
        out = [o for f in self.foes for o in f.objects()]
        out += [s.object(self.t) for s in self.shots]
        for thing, (at, _, left, color) in zip(self._spark_things, self._sparks):
            if thing.mesh.colors[0] != color:
                thing.mesh = cube(0.06, color)
            thing.at, thing.scale = at, min(1.0, left * 5)
            out.append(thing)
        return out


def _through(start: Vec3, way: Vec3, middle: Vec3, half: Sequence[float]) -> float | None:
    """How far along a line a box is met (None: it isn't)."""
    enter, leave = 0.0, math.inf
    for p, d, m, h in zip(start, way, middle, half):
        if abs(d) < 1e-12:
            if abs(p - m) > h:
                return None
            continue
        a, b = (m - h - p) / d, (m + h - p) / d
        enter, leave = max(enter, min(a, b)), min(leave, max(a, b))
    return enter if enter <= leave else None


# ------------------------------------------------------------------------------- the game
class Shooter3D(LevelWalk3D):
    """Play a level with fighting in it.

    ↑↓ walk · ←→ turn · a d aside · r f look · space attacks · w jumps · 1–9 and tab weapons · t reloads ·
    e opens · h help with aiming · c looks level · m pixel mode · enter tries again · esc leaves. o
    changes any of these, or all of them to WASD.

    With the mouse: point to aim, turning as you near the edge; the left button attacks for as long as it's
    down, the right one opens, and the wheel changes weapon.

    The parameters are :class:`~hearthglyph.engine.level3d.LevelWalk3D`'s, and:

    :param weapons: the names of those you start with
    :param ammo: what you start with, such as ``{"bolts": 12}``
    :param arms: more :class:`Weapon3D`\\ s by name, besides those the level can use (see
        :attr:`Level3D.armoury <hearthglyph.engine.level3d.Level3D.armoury>`) or in place of them
    :param kinds: the same for enemies
    :param help: help with aiming: ``"off"``, ``"gentle"`` or ``"strong"`` (None: as the player has chosen)
    """
    layouts, keep = FIGHT_KEYS, "shoot3d"
    labels = {**WALK_LABELS, "aim_help": "Help with aiming"}
    choices = {**MOUSE, "aim_help": ("Aim help", tuple(HELP), "gentle", "Shots go to an enemy near where you aim, and the view eases that way.")}

    def __init__(self, level: Level3D, back: Callable[[], None] | None = None, on_finish: Callable[[float], Any] | None = None,
                 sounds: Any = None, mode: str | None = None, start: Sequence[float] | None = None, weapons: Sequence[str] = ("sword",),
                 ammo: Mapping[str, int] | None = None, arms: Mapping[str, Weapon3D] | None = None,
                 kinds: Mapping[str, FoeKind3D] | None = None, help: str | None = None, seed: int | None = None, controls: Any = None, options: Any = None):
        self.starting = tuple(weapons), dict(ammo or {})
        self._more = dict(arms or {}), dict(kinds or {})
        self.help, self.seed = help, seed
        super().__init__(level, back, on_finish, sounds, mode, start, controls, options)

    _shrugged = 0.0

    def restart(self) -> None:
        """From the start again."""
        super().restart()
        own = self.level.armoury if isinstance(self.level, Level3D) else None
        self.arms = {**(own.arms if own else WEAPONS), **self._more[0]}
        self.kinds = {**(own.kinds if own else FOES), **self._more[1]}
        foes = []
        for m in self.world.marks:
            if m.kind == "foe":
                foes.append(Foe3D(self.world, self.kinds[m.name], m.at, 180 - m.turn, m.data.get("name", ""), m.data.get("carries", "")))
        self.battle = Battle3D(self.world, self.you, foes, *self.starting, on_event=self.event, help=self.help or self.options["aim_help"], arms=self.arms, seed=self.seed, kinds=self.kinds)
        self.foes = len(foes)
        self.walked = 0.0
        self.firing = 0.0
        self.trigger = False                                      # is the left button down?
        self.hand = Renderer3D((-0.6, 1.2, 0.8), 0.45, soften=True)

    # ---------------------------------------------------------------- what happens
    def event(self, event: str, what: Any) -> None:
        """Something in the fight: a sound, or a word."""
        sound = {"fire": getattr(what, "sound", ""), "empty": "bump", "reload": "hum", "ready": "select", "hit": "hit", "miss": "bump",
                 "dead": "splash" if event == "dead" and what.kind.fly else "thud", "burst": "explosion", "hurt": "hurt", "throw": "zap",
                 "spot": "thud" if event == "spot" and (what.kind.hp >= 200 or what.kind.radius >= 0.6) else "hiss", "died": "explosion",
                 "summon": "cast", "drop": "coin"}.get(event, "")
        if sound:
            self.play(sound)
        if event == "empty":
            self.say(f"No {what.ammo} left.")
        elif event == "died":
            self.say("You fall. Enter tries again.")
        elif event == "dead" and self.battle.left == 0:
            self.say("All quiet.")
        elif event == "summon":
            self.foes += 1
            self.say(f"A {what.kind.name} answers the call!")
        elif event == "drop":
            self.keys.add(what.carries)
            self.say(f"The {what.name or what.kind.name} drops the {what.carries} key.")
        elif event == "shrug" and self.time >= self._shrugged:
            self._shrugged = self.time + 4
            self.say(f"The {what.kind.name} hardly feels {'that' if self.battle.weapon.way == 'swing' else 'those'}. Try something else.")

    def changed(self, event: str, machine: Any) -> None:
        super().changed(event, machine)
        if event == "open" and getattr(machine, "key", None):       # there's a new way through
            machine.key = None
            self.battle.forget()

    def finish(self) -> None:
        if not self.finished:
            super().finish()
            self.say(f"Out in {self.time:.1f} s, with {self.battle.health:.0f} health and {self.battle.beaten} of {self.foes} beaten.")

    def take(self) -> None:
        """Pick up what you've walked into."""
        b = self.battle
        for p in self.world.pickups:                               # leave what's no use
            if not p.taken and p.data.get("gives") == "health" and b.health >= b.most_health:
                p.taken = True
                p.data["left"] = True
        for p in self.world.take(self.you):
            gives = p.data.get("gives")
            if gives is None:
                self.keys.add(p.data.get("key", p.name))
                self.say(f"You pick up the {p.data.get('key', p.name)} key.")
                self.play("coin")
                continue
            new = gives in self.arms and gives not in b.weapons
            b.give(gives, p.data.get("amount") or None)
            self.say(f"You take the {gives}: {b.weapons.index(gives) + 1} on the keys." if new
                     else f"+{p.data.get('amount') or SUPPLIES.get(gives, '')} {gives}" if gives in SUPPLIES else f"More for the {gives}.")
            self.play("powerup" if new or gives == "health" else "coin")
        for p in self.world.pickups:
            if p.data.pop("left", False):
                p.taken = False

    # ---------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        b = self.battle
        if isinstance(ev, Key):
            k = str(ev)
            if k == "enter" and not b.alive:
                self.restart()
                return True
            if k.isdigit() and k != "0" and self.controls.action_for(k) is None:
                b.choose(int(k) - 1)
                return True
        return super().handle(ev)

    def act(self, action: str) -> None:
        b = self.battle
        if action == "aim_help":
            if self.help is not None:                              # the game chose at first; now the player has
                self.options.set("aim_help", self.help)
                self.help = None
            b.help = self.options.step("aim_help")
            self.say(f"Help with aiming: {b.help}")
        elif not b.alive or self.finished:
            return
        elif action == "attack":
            self.firing = 0.12
        elif action == "reload":
            b.reload()
        elif action == "next_weapon":
            if b.weapons:
                b.choose((b.using + 1) % len(b.weapons))
        else:
            super().act(action)

    def mouse(self, ev: Any) -> bool:
        if ev.action in ("scroll_up", "scroll_down") and self.options["mouse"] != "off" and self.battle.weapons and self.battle.alive:
            b = self.battle
            b.choose((b.using + (1 if ev.action == "scroll_down" else -1)) % len(b.weapons))
            return True
        return super().mouse(ev)

    def click(self, button: str, at: tuple[int, int]) -> None:
        b = self.battle
        self.trigger = False
        if not b.alive or self.finished or not button:
            return
        if button == "right":
            self.act("use")
        elif self.options["mouse"] == "aim":
            self.trigger, self.firing = True, 0.12
        else:                                                      # attack there, and turn to face it
            way = self.through(*at)
            if way is not None and b.fire(b.aim(way)):
                self.you.yaw = math.degrees(math.atan2(way.x, -way.z)) % 360
                self.you.pitch = math.degrees(math.asin(max(-1, min(1, way.y))))

    def toward(self) -> Vec3 | None:
        """Where the mouse is aiming (None: it isn't, so straight ahead)."""
        return self.through(*self.pointer) if self.pointer is not None and self.options["mouse"] == "aim" else None

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        b, you, was = self.battle, self.you, self.you.at
        if not b.alive:                                            # you lie where you fell
            self.t += dt
            you.eye = max(0.35, you.eye - 2.2 * dt)
            self.world.update(dt, [you])
            you.update(dt)
            b.update(dt)
            return
        super().update(dt)
        if self.finished:
            return
        if self.help is None and b.help != self.options["aim_help"]:   # changed in the options
            b.help = self.options["aim_help"]
        turning = self.held("turn_left", "turn_right") or self.held("look_down", "look_up")
        self.firing = max(0.0, self.firing - dt)
        toward = self.toward()
        if self.firing > 0 or self.trigger or self.app.held.is_held(*self.controls.keys("attack")):
            b.fire(None if toward is None else b.aim(toward))
        speed = HELP[b.help][1]
        if speed and not turning and toward is None and b.weapon is not None and b.weapon.way != "swing":
            self._drift(speed * dt)
        self.walked += math.hypot(you.at.x - was.x, you.at.z - was.z)
        b.update(dt)

    def _drift(self, most: float) -> None:
        """The view eases towards an enemy near the middle of it."""
        you, best = self.you, None
        for f in self.battle.foes:
            if f.alive and f.sees:
                way = f.middle - you.eyes
                off = (math.degrees(math.atan2(way.x, -way.z)) - you.yaw + 180) % 360 - 180
                if abs(off) < 14 and way.length < 25 and (best is None or abs(off) < abs(best[0])):
                    best = off, math.degrees(math.atan2(way.y, math.hypot(way.x, way.z))) - you.pitch
        if best:
            you.turn(max(-most, min(most, best[0] * 0.16)))
            you.look(max(-most, min(most, best[1] * 0.16)))

    # ---------------------------------------------------------------- drawing
    def holding(self) -> list[Object3D]:
        """The weapon in your hand, about a camera at the origin looking north."""
        b, w = self.battle, self.battle.weapon
        if w is None or not w.model:
            return []
        x, y, z, size = w.held
        turn, lean, roll = (195.0, -14.0, 0.0) if w.way == "bolt" else (186.0, -3.0, 0.0)
        bob = math.sin(self.walked * 3.2)
        x, y = x + bob * 0.012, y - abs(math.cos(self.walked * 3.2)) * 0.012
        if self.pointer is not None and self._area[0]:             # it points where you do
            turn -= ((self.pointer[0] + 0.5) * 2 / self._area[0] - 1) * 12
            lean += ((self.pointer[1] - 0.5) * 2 / max(1, self._area[1]) - 1) * 9
        s = b.swung
        if w.way == "swing":
            turn, lean = 195.0, -38.0
            if s < 0.32:                                           # from high on the right, down and across
                k = s / 0.32
                k = k * k * (3 - 2 * k)
                turn, lean, roll = 165 + 95 * k, -48 + 50 * k, -50 * k
                x, y, z = x - 0.28 * k, y + 0.06 - 0.02 * k, z + 0.1 * math.sin(k * math.pi)
        elif s < 0.3:
            k = (1 - s / 0.3) ** 2
            z, lean, y = z - 0.13 * k, -9 * k, y + 0.03 * k
        if b.loading > 0 and w.reload:
            k = math.sin(math.pi * min(1.0, b.loading / w.reload))
            y, roll, lean = y - 0.16 * k, 35 * k, lean + 20 * k
        m = Mat4.translation(x, y, -z) @ Mat4.rotation_y(turn) @ Mat4.rotation_x(lean) @ Mat4.rotation_z(roll) @ Mat4.scaling(size)
        light = 0.35 + 0.65 * self.world.brightness(self.renderer, self.you.eyes)
        ready = not w.clip or b.loaded.get(w.name, 0) > 0 and b.loading <= 0
        return [Object3D(p.mesh, matrix=m, smooth=p.smooth, glow=p.glow, light=light)
                for p in model_of(w.model).order if ready or p.name != "bolt"]

    def draw(self, s: Surface) -> None:
        b = self.battle
        W, H = s.width, max(1, s.height - 3)
        self._area = W, H
        c = PixelCanvas.for_cells(W, H, self.mode, fill=self.renderer.fog or "#000000")
        self.world.draw(self.renderer, c, self.you.camera, b.things(), t=self.t)
        if b.alive and not self.finished:
            self.hand.ambient = 0.45
            across = 2 * math.degrees(math.atan(math.tan(math.radians(24)) * c.width / (c.height * c.aspect)))
            self.hand.draw(c, Camera3D((0, 0, 0), fov=min(110.0, across), near=0.04), self.holding())
            mx, my = self.sight(c)
            ready = b.cool <= 0 and b.loading <= 0
            for dx, dy in ((-3, 0), (3, 0), (0, -2), (0, 2)) if ready else ((-4, 0), (4, 0), (0, -3), (0, 3)):
                c.set(mx + dx, my + dy, "#fff0c8" if ready else "#a89878")
        since, source = b.hurt_from
        if since < 0.8 or not b.alive:                              # red at the side it came from
            way = source - self.you.at
            off = (math.degrees(math.atan2(way.x, -way.z)) - self.you.yaw + 180) % 360 - 180
            deep = max(1, round(c.width * 0.03 * (1.6 - since)) if b.alive else c.width // 40)
            red = "#c01a1a"
            tall = max(1, round(deep / c.aspect))
            if not b.alive or -150 < off < -30:
                c.rect(0, 0, deep, c.height, red, fill=True)
            if not b.alive or 30 < off < 150:
                c.rect(c.width - deep, 0, deep, c.height, red, fill=True)
            if not b.alive or abs(off) <= 45:
                c.rect(0, 0, c.width, tall, red, fill=True)
            if not b.alive or abs(off) >= 135:
                c.rect(0, c.height - tall, c.width, tall, red, fill=True)
        c.draw(s, 0, 1)
        self.draw_top(s)
        self.draw_status(s, s.height - 2)
        key_hints(s, s.height - 1, self.hints(), 1)

    def hints(self) -> list[tuple[str, str]]:
        """The keys shown along the bottom."""
        if not self.battle.alive:
            return [("enter", "try again"), ("esc", "leave")]
        if self.finished and not self.back:
            return [("enter", "again"), ("esc", "leave")]
        return [(self.key("attack"), "attack"), (self.key("forward", "back"), "walk"), (self.key("turn_left", "turn_right"), "turn"), ("o", "options"),
                  (self.key("step_left", "step_right"), "aside"), (self.key("jump"), "jump"), (self.key("use"), "open"), ("1-9", "weapon"),
                  (self.key("reload"), "reload"), ("esc", "leave")]

    def draw_status(self, s: Surface, y: int) -> None:
        """Health, the weapon and what's left for it."""
        b, W = self.battle, s.width
        s.text(0, y, " " * W, "on #10141c")
        k = b.health / b.most_health
        full = round(k * 12)
        color = "#e04a3a" if k < 0.3 else "#e0a040" if k < 0.6 else "#6ac05a"
        s.text(1, y, "♥", f"{color} on #10141c")
        s.text(3, y, "█" * full, f"{color} on #10141c")
        s.text(3 + full, y, "░" * (12 - full), "#3a4050 on #10141c")
        s.text(16, y, f"{math.ceil(b.health)}", f"bold {color} on #10141c")
        w = b.weapon
        x = 21
        for i, name in enumerate(b.weapons):
            on = i == b.using
            text = f" {i + 1} {name} "
            s.text(x, y, text, "bold #10141c on #e0b060" if on else "#8a98b0 on #10141c")
            x += len(text)
        if w is not None and w.ammo:
            have = b.ammo.get(w.ammo, 0)
            text = "reloading…" if b.loading > 0 else f"{b.loaded.get(w.name, 0)} of {w.clip} · {have} {w.ammo}" if w.clip else f"{have} {w.ammo}"
            s.text(x + 1, y, text[:max(0, W - x - 2)], "#ffd27a on #10141c")
        if self.foes:
            text = f"{b.beaten} of {self.foes} beaten "
            if x + 30 < W - len(text):
                s.text(W - len(text), y, text, "#8a98b0 on #10141c")


@dataclass
class Tally3D:
    """How a :class:`Campaign3D` has gone so far."""
    seconds: float = 0.0
    beaten: int = 0
    hurt: float = 0.0
    """The damage you've taken."""
    falls: int = 0
    levels: int = 0


class Campaign3D(Shooter3D):
    """Levels one after another. Your weapons, what they use and your health come with you, and if
    you fall you try that level again with what you brought to it::

        Campaign3D(["1-yard.json", "2-vault.json"], on_finish=lambda seconds, tally: ...)

    Enter goes on once you're out. The parameters are :class:`Shooter3D`'s, but for:

    :param levels: :class:`~hearthglyph.engine.level3d.Level3D`\\ s, names or files
    :param first: which to begin with, from 0
    :param on_level: ``fn(index, seconds, tally)`` at each way out
    :param on_finish: ``fn(seconds, tally)`` at the last, with the time for them all
    """
    rest = 25.0
    """The health you get back between levels."""

    def __init__(self, levels: Sequence[Any], first: int = 0, on_level: Callable[[int, float, Tally3D], Any] | None = None,
                 on_finish: Callable[[float, Tally3D], Any] | None = None, **more: Any):
        self.levels = [lv if isinstance(lv, Level3D) else load_level3d(lv) for lv in levels]
        if not 0 <= first < len(self.levels):
            raise HearthValueError(f"there's no level {first + 1}", hint=f"there are {len(self.levels)}")
        self.index = first
        """The level you're in, from 0."""
        self.on_level, self.on_end = on_level, on_finish
        self.tally = Tally3D()
        self._brought: tuple[list[str], dict[str, int], float, int] | None = None
        super().__init__(self.levels[first], **more)

    @property
    def last(self) -> bool:
        """Is this the last level?"""
        return self.index == len(self.levels) - 1

    def restart(self) -> None:
        super().restart()
        if self._brought is not None:
            b = self.battle
            names, ammo, b.health, using = self._brought
            b.weapons = [n for n in names if n in b.arms]
            b.ammo, b.loaded = dict(ammo), {}
            for n in b.weapons:
                if b.arms[n].clip:
                    b._load(n)
            b.using = min(using, max(0, len(b.weapons) - 1))

    def event(self, event: str, what: Any) -> None:
        super().event(event, what)
        if event == "dead":
            self.tally.beaten += 1
        elif event == "hurt":
            self.tally.hurt += what
        elif event == "died":
            self.tally.falls += 1
            self.tally.seconds += self.time

    def finish(self) -> None:
        if self.finished:
            return
        super().finish()
        self.tally.seconds += self.time
        self.tally.levels += 1
        if self.on_level is not None:
            self.on_level(self.index, self.time, self.tally)
        if self.last and self.on_end is not None:
            self.on_end(self.tally.seconds, self.tally)

    def onward(self) -> None:
        """Into the next level, with what you've got; after the last, from the beginning again."""
        b = self.battle
        if self.last:
            self.index, self._brought, self.tally = 0, None, Tally3D()
        else:
            ammo = dict(b.ammo)
            for n, k in b.loaded.items():                          # what's loaded is reloaded there
                if b.arms[n].ammo:
                    ammo[b.arms[n].ammo] = ammo.get(b.arms[n].ammo, 0) + k
            self._brought = list(b.weapons), ammo, min(b.most_health, b.health + self.rest), b.using
            self.index += 1
        self.level, self.begin = self.levels[self.index], None
        self.restart()

    def handle(self, ev: Any) -> bool:
        if self.finished and str(ev) == "enter" and not (self.last and self.back):
            self.onward()
            return True
        return super().handle(ev)

    def hints(self) -> list[tuple[str, str]]:
        if self.battle.alive and self.finished and not self.last:
            return [("enter", "the next level"), ("esc", "leave")]
        return super().hints()


def play_level(level: Any, **more: Any) -> LevelWalk3D:
    """The scene to play a level (or a dungeon) with: a :class:`Shooter3D` if there's anyone to fight
    or anything to fight with, or else a plain :class:`~hearthglyph.engine.level3d.LevelWalk3D`."""
    fights = isinstance(level, Level3D) and any(i["kind"] in ("foe", "weapon", "supply") for i in level.items)
    return (Shooter3D if fights else LevelWalk3D)(level, **more)


def show_marks(world: World3D, marks: Iterable[Mark3D] | None = None, kinds: Mapping[str, FoeKind3D] | None = None) -> None:
    """Stand a level's enemies (of ``kinds``, or :data:`FOES`) in its world, to look at: what the
    level editor does."""
    kinds = FOES if kinds is None else kinds
    for m in world.marks if marks is None else marks:
        if m.kind == "foe" and m.name in kinds:
            k = kinds[m.name]
            a = Actor3D(model_of(k.model), m.at + (0, k.fly + k.height / 2 - 0.5 if k.fly else 0, 0), (0, m.turn, 0), k.scale)
            a.play("idle" if "idle" in a.model.clips else None)
            world.actors.append(a)


assert set(WEAPON_NAMES) == set(WEAPONS) and set(FOE_NAMES) == set(FOES)

__all__ = ["Weapon3D", "WEAPONS", "THROWN", "FoeKind3D", "FOES", "Foe3D", "Shot3D", "Battle3D", "Trail3D", "DAMAGE", "Shooter3D", "Campaign3D", "Tally3D", "HELP", "FIGHT_KEYS", "play_level", "pickup_model",
           "model_of", "show_marks"]
