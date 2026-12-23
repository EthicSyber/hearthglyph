"""Real-time strategy: units on a field, the orders they're given, and choosing them.

:class:`Field` is the battlefield without a screen: a map of tiles, the units on it, and
:meth:`Field.step`, which moves them along their orders a fixed step at a time. Orders are
``move``, ``attack``, ``attack_move`` (go there, fighting whatever you meet), ``patrol`` (to and
fro between points, fighting), ``guard`` (stay by a spot or a unit and see off whoever comes),
``hold`` (never move, but hit what comes in reach) and ``stop``; each unit keeps a queue of
them, so orders given with ``queue=True`` are waypoints done one after another.

Each side has money, earned by harvesters bringing ore to a refinery, and power, made and used
by its buildings. A building makes what its kind ``builds``, one after another in its queue,
paid for when queued (slower on low power); units come out and go to its rally point, and a
building made waits in :attr:`Field.ready` for :meth:`Field.place`. What a side may make
depends on what it has (``needs``: the tech tree). Kinds of unit are plain data
(:func:`kinds_to_data`, :func:`load_kinds`).

:class:`Selection` is what the player has chosen: by a click, a box, every one of a kind, and
the control groups 1 to 9.

    field = Field(SKIRMISH)
    ours = [field.add("soldier", 1, x, 5) for x in (4, 5, 6)]
    field.command(ours, "move", at=(30, 12))
    for _ in range(300):
        field.step(1 / 30)

Positions are in tiles, with ``(x + 0.5, y + 0.5)`` the middle of tile ``(x, y)``. A group sent
somewhere stands in a formation, shares one flow field most of the way and finds its own place
at the end; units steer round others standing in their way, and friends with nothing to do give
way. With fog of war (on by default) each side sees only what its units can see, past rock and
woods, and remembers what it has explored. Each kind hits with a weapon against the other's
armour (:data:`VERSUS`); ranged ones fire shots that fly (:class:`Shot`), some splashing those
nearby, and turrets are buildings that shoot. Units that keep finishing enemies off become
veterans, then elite (:data:`RANKS`). Kinds carry their own words (``title``, ``about``,
``role``), and :data:`ABOUT` says what each weapon and armour is.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field as _field, replace

from ..errors import CorruptSaveError, HearthValueError, StorageError
from ..term.fov import Vision
from .paths import DijkstraMap, FlowField, Grid, astar

ORDERS = ("move", "attack", "attack_move", "patrol", "guard", "hold", "stop", "harvest", "board", "unload")
HACK_TIME = 3.0                     # seconds a hacker needs beside a machine to take it over
LIQUIDS = ("", "water", "lava", "mud")     # what a kind of ground is, if it isn't solid
MONEY = "money"                             # the store that pays for things by default
MOVES = ("land", "water", "both")           # how a kind gets about: on foot, by boat, or either


@dataclass(frozen=True)
class Resource:
    """Something harvesters dig out of the ground (a :class:`Terrain` that ``yields`` it) and
    bring to a refinery.

    :param into: the store it fills when it's brought in (:data:`MONEY`, or its own name if "")
    :param worth: how much of the store each unit dug is worth
    :param amount: how much there is in each tile of its ground to begin with
    :param glyph: one character to show it by, with ``colour``
    """
    name: str
    into: str = ""
    worth: int = 1
    amount: int = 500
    glyph: str = "◆"
    colour: str = "#ffd27a"
    about: str = ""

    def __post_init__(self):
        if not self.name or self.worth < 1 or self.amount < 1 or len(self.glyph) != 1:
            raise HearthValueError(f"the resource {self.name!r} doesn't make sense", value=self.name)

    @property
    def store(self) -> str:
        """The store it fills."""
        return self.into or self.name

    def to_data(self) -> dict:
        data = {"name": self.name}
        for f in ("into", "worth", "amount", "glyph", "colour", "about"):
            if getattr(self, f) != _RESOURCE_DEFAULTS[f]:
                data[f] = getattr(self, f)
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Resource":
        try:
            return cls(str(data["name"]), **{f: data[f] for f in _RESOURCE_DEFAULTS if f in data})
        except (KeyError, TypeError) as e:
            raise CorruptSaveError(f"a resource doesn't make sense: {data!r}") from e
        except HearthValueError as e:
            raise CorruptSaveError(str(e)) from None


_RESOURCE_DEFAULTS = {"into": "", "worth": 1, "amount": 500, "glyph": "◆", "colour": "#ffd27a", "about": ""}
RESOURCES = {r.name: r for r in (
    Resource("ore", MONEY, 1, 500, "∴", "#e8c050", "Dug from ore fields and brought in as money."),
    Resource("gold", MONEY, 3, 200, "●", "#ffe070", "Rich veins: each load is worth three of ore."),
    Resource("crystal", "", 1, 300, "◆", "#c08aff", "Rare crystal, kept as crystal for the things that need it."),
)}


@dataclass(frozen=True)
class Terrain:
    """A kind of ground, shown on a map as its ``key``, one character.

    :param walk: whether units can walk on it (rock, deep water, woods: no)
    :param slow: how much longer it takes to cross than open ground (1 for the same)
    :param build: whether buildings can stand on it
    :param sight: whether it blocks sight
    :param harm: damage a second to a unit standing on it (lava); paths keep off it where they can
    :param liquid: one of :data:`LIQUIDS` (``"water"`` is what ships will float on)
    :param yields: a resource harvesters dig out of it (a name in :data:`RESOURCES`), or ""
    :param look: ``(two characters, colour, ground colour)`` for a game to draw it with
    """
    key: str
    name: str
    walk: bool = True
    slow: float = 1.0
    build: bool = True
    sight: bool = False
    harm: float = 0.0
    liquid: str = ""
    look: tuple[str, str, str] = ("  ", "#2a3a22", "#22321c")
    about: str = ""
    yields: str = ""

    def __post_init__(self):
        if len(self.key) != 1 or self.key.isspace():
            raise HearthValueError(f"a kind of ground's key is one character, not {self.key!r}", value=self.key)
        if self.slow < 0.25 or self.harm < 0 or self.liquid not in LIQUIDS:
            raise HearthValueError(f"the {self.name} doesn't make sense", value=self.name)
        if len(self.look) != 3 or len(self.look[0]) != 2:
            raise HearthValueError(f"the {self.name}'s look is (two characters, colour, ground colour)",
                                   value=self.look)

    @property
    def cost(self) -> float:
        """What a path pays to cross it: its slowness, and a lot more if it harms."""
        return self.slow * (1 + self.harm / 4)

    def to_data(self) -> dict:
        data = {"key": self.key, "name": self.name, "look": list(self.look)}
        for f in ("walk", "slow", "build", "sight", "harm", "liquid", "about", "yields"):
            if getattr(self, f) != _GROUND_DEFAULTS[f]:
                data[f] = getattr(self, f)
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Terrain":
        try:
            extra = {f: data[f] for f in _GROUND_DEFAULTS if f in data}
            return cls(str(data["key"]), str(data["name"]), look=tuple(data.get("look", cls.look)), **extra)
        except (KeyError, TypeError) as e:
            raise CorruptSaveError(f"a kind of ground doesn't make sense: {data!r}") from e
        except HearthValueError as e:
            raise CorruptSaveError(str(e)) from None


_GROUND_DEFAULTS = {"walk": True, "slow": 1.0, "build": True, "sight": False, "harm": 0.0, "liquid": "", "about": "",
                    "yields": ""}
TERRAINS = {t.key: t for t in (
    Terrain(".", "grass", look=("  ", "#2a3a22", "#22321c"), about="Open ground."),
    Terrain(",", "dirt", slow=1.3, look=("  ", "#4a3c28", "#3e3222"), about="Bare earth, a little slower."),
    Terrain("=", "road", look=("  ", "#5a5040", "#4e4636"), about="Quick going."),
    Terrain("#", "rock", walk=False, build=False, sight=True, look=("▓▓", "#6a6470", "#3e3a44"),
            about="Crags nobody gets over or sees past."),
    Terrain("~", "deep water", walk=False, build=False, liquid="water", look=("≈ ", "#5a8ad0", "#1e3c6a"),
            about="Too deep to wade; ships will sail it."),
    Terrain("-", "shallows", slow=1.8, build=False, liquid="water", look=("~ ", "#7aaae0", "#2a527e"),
            about="Water you can wade through slowly; ships sail it too."),
    Terrain("T", "woods", walk=False, build=False, sight=True, look=("♣♣", "#3a8a34", "#1a3416"),
            about="Thick trees: no way through, and no seeing past."),
    Terrain("*", "ore", build=False, look=("∴ ", "#e8c050", "#3a3420"), about="Ore for harvesters to dig.",
            yields="ore"),
    Terrain("$", "gold", build=False, look=("● ", "#ffe070", "#4a3a10"), about="A rich gold vein.", yields="gold"),
    Terrain("&", "crystal", build=False, look=("◆ ", "#c08aff", "#2a1a3a"), about="A crystal field.",
            yields="crystal"),
    Terrain('"', "swamp", slow=2.0, build=False, liquid="mud", look=("ʬ ", "#6a8a3a", "#26301a"),
            about="Sucking mud and reeds: slow going, and nothing will stand on it."),
    Terrain("%", "lava", slow=1.5, build=False, harm=12.0, liquid="lava", look=("≋ ", "#ffb040", "#8a2a0a"),
            about="Molten rock: it burns whatever crosses it."),
    Terrain("^", "volcanic rock", walk=False, build=False, sight=True, look=("▲▲", "#4a3a3a", "#1e1616"),
            about="Black, jagged rock round the lava."),
    Terrain(":", "ash", slow=1.15, look=("··", "#8a8480", "#3a3634"), about="Grey ash fields, a little slow."),
    Terrain("'", "snow", slow=1.4, look=("  ", "#e8eef4", "#c8d4e0"), about="Deep snow, slow to wade through."),
    Terrain("_", "ice", slow=0.8, build=False, look=("  ", "#c0e0f0", "#8ab8d0"),
            about="Quick but too slippery to build on."),
    Terrain(";", "sand", slow=1.25, look=("  ", "#d8c080", "#b8a060"), about="Desert sand, a little slow."),
    Terrain("|", "cliff", walk=False, build=False, look=("▔▔", "#8a7a6a", "#4a4036"),
            about="A drop nobody can climb, but you can see over it."),
)}
WALLS = "".join(k for k, t in TERRAINS.items() if not t.walk)      # can't be walked on
TILES = {k: t.name for k, t in TERRAINS.items()}
SLOW = {k: t.slow for k, t in TERRAINS.items() if t.slow != 1.0}
ORE = "*"                           # ore to harvest; walkable, but nothing can be built on it
ORE_AMOUNT = 500                    # ore in each ore tile to begin with (RESOURCES["ore"].amount)
CHASE = 6.0                         # how far a guard, or an idle unit, goes after someone before coming back
GROUPS = "123456789"
FORMATIONS = ("loose", "line", "column", "box", "wedge")
CROWD = 4                           # a group this big shares one flow field instead of an A* each
FLOWS = 12                          # flow fields kept, newest first
LEAVE = 3.5                         # how near the group's goal a unit leaves the flow field for its own place
OPAQUE = "".join(k for k, t in TERRAINS.items() if t.sight)      # rock and woods block sight (water doesn't)
LOOK_EVERY = 0.2                    # seconds between working out what each side can see
NEAR_BASE = 5                       # a new building must be within this many tiles of one of yours
LOW_POWER = 0.5                     # how fast production goes when a side uses more power than it makes
ARMOURS = ("none", "light", "heavy", "building")
ROLES = ("infantry", "vehicle", "harvester", "structure", "defence", "ship")
ABOUT = {                           # what each weapon and armour is, in words
    "blade": "Swords and knives: fine against the unarmoured, poor against plate and walls.",
    "arrow": "Shot from afar: deadly to the unarmoured, all but useless against plate and walls.",
    "shell": "Explodes where it lands, splashing those beside it: made for armour and buildings.",
    "bolt": "A turret's quick shot: steady against anything but heavy armour.",
    "rail": "A sniper's rail shot from far off: tears through the unarmoured, glances off plate and walls.",
    "rocket": "A shoulder-fired rocket: made for tanks and buildings, wasted on soldiers.",
    "none": "Cloth and leather: everything hurts.",
    "light": "Mail or a light hull: takes the edge off blades and arrows.",
    "heavy": "Plate and steel: shrugs off blades and arrows, but shells get through.",
    "building": "Stone and timber: blades and arrows barely mark it; shells knock it down.",
}
TEAM_COLOURS = {                    # each side's colours: main, dark, light
    1: ("#6ab0ff", "#2a5a9a", "#c0e0ff"),
    2: ("#ff6a5a", "#9a3a2a", "#ffc0b0"),
    3: ("#7ad06a", "#3a7a2a", "#c8f0c0"),
    4: ("#e8c050", "#8a6a20", "#f8e8a8"),
}
RANKS = ((0, "recruit"), (3, "veteran"), (7, "elite"))   # kills needed for each rank
RANK_DAMAGE = 0.2                   # more damage for each rank above recruit
ELITE_HEAL = 1.0                    # health an elite unit gets back each second
VERSUS = {                          # how much of a weapon's damage gets through each armour
    "blade": {"none": 1.0, "light": 0.8, "heavy": 0.35, "building": 0.4},
    "arrow": {"none": 1.0, "light": 0.7, "heavy": 0.25, "building": 0.15},
    "shell": {"none": 0.5, "light": 0.9, "heavy": 1.0, "building": 1.2},
    "bolt": {"none": 1.0, "light": 1.0, "heavy": 0.6, "building": 0.5},
    "rail": {"none": 1.6, "light": 1.0, "heavy": 0.3, "building": 0.2},
    "rocket": {"none": 0.35, "light": 1.2, "heavy": 1.6, "building": 1.2},
}


@dataclass(frozen=True)
class UnitKind:
    """A kind of unit or building.

    :param speed: tiles a second (0 for buildings)
    :param reach: how near it must be to hit (tiles, from its middle to the middle of a unit, or
        the edge of a building)
    :param every: seconds between hits
    :param sight: how far it sees and notices enemies
    :param cost: money to make one; ``time`` seconds to make it; ``costs`` what else it takes
        from a side's stores (``{"crystal": 50}``)
    :param size: a building's tiles across and down
    :param power: power a building makes (more than 0) or uses (less than 0)
    :param needs: buildings a side must have before it can make this (the tech tree)
    :param builds: what a building makes, in its production queue
    :param carry: how much a harvester holds; ``gather`` how much it digs a second
    :param refinery: harvesters bring what they dig here
    :param digs: the resources a harvester digs, or a refinery takes (all, if none named)
    :param moves: one of :data:`MOVES`: ``"land"`` (ground that can be walked), ``"water"`` (a
        ship: ground whose liquid is water) or ``"both"`` (amphibious)
    :param shore: a building that must stand by water (a shipyard; ships it makes come out there)
    :param heal: health a second a medic gives back to the most hurt of its side's soldiers in reach
    :param hacks: a hacker: seconds a machine (a vehicle, ship or turret) it takes over stays its
        side's; it takes :data:`HACK_TIME` beside it to do it
    :param holds: how many soldiers it carries (an APC): ``board`` it, ``unload`` them
    :param charge: a superweapon: seconds it takes to charge (half as fast on low power); then
        :meth:`Field.strike` hits everything within ``blast`` tiles of anywhere on the map for its
        ``damage``, with its ``weapon``
    :param gives: a unit that comes free with the building, when it's placed
    :param weapon: what it hits with, and ``armour`` what it wears: names in the field's table
        of weapons against armour (:data:`VERSUS` unless it has its own); damage is scaled by
        ``versus[weapon][armour]``
    :param shot_speed: tiles a second its shots fly (0: the hit lands at once)
    :param splash: how far round where a shot lands enemies take half its damage
    :param title: its name to show (its ``name`` with a capital, if not given)
    :param about: what it is and what it's good for, in a sentence or two
    :param role: one of :data:`ROLES` (or "")
    """
    name: str
    glyph: str
    hp: int = 60
    speed: float = 3.0
    reach: float = 1.5
    damage: int = 8
    every: float = 1.0
    sight: float = 7.0
    cost: int = 0
    time: float = 5.0
    size: tuple[int, int] = (1, 1)
    power: int = 0
    needs: tuple[str, ...] = ()
    builds: tuple[str, ...] = ()
    carry: int = 0
    gather: float = 0.0
    refinery: bool = False
    gives: str = ""
    weapon: str = "blade"
    armour: str = "none"
    shot_speed: float = 0.0
    splash: float = 0.0
    title: str = ""
    about: str = ""
    role: str = ""
    costs: tuple[tuple[str, int], ...] = ()
    digs: tuple[str, ...] = ()
    moves: str = "land"
    shore: bool = False
    charge: float = 0.0
    blast: float = 0.0
    heal: float = 0.0
    hacks: float = 0.0
    holds: int = 0

    def __post_init__(self):
        if self.heal < 0 or self.hacks < 0 or self.holds < 0:
            raise HearthValueError("healing, hacking and carrying are 0 or more", value=self.name)
        if self.charge < 0 or self.blast < 0 or (self.charge > 0 and (self.speed > 0 or self.blast <= 0)):
            raise HearthValueError("a superweapon is a building with a charge time and a blast", value=self.name)
        if self.moves not in MOVES:
            raise HearthValueError("no such way of moving", value=self.moves, hint=", ".join(MOVES))
        costs = self.costs.items() if isinstance(self.costs, dict) else self.costs
        try:
            costs = tuple(sorted((str(n), int(v)) for n, v in costs if int(v)))
        except (TypeError, ValueError):
            raise HearthValueError("a unit kind's costs are {store: amount}", value=self.name) from None
        if any(v < 0 for _, v in costs) or any(n == MONEY for n, _ in costs):
            raise HearthValueError("a unit kind's other costs are above 0, and money is its cost",
                                   value=self.name)
        object.__setattr__(self, "costs", costs)
        object.__setattr__(self, "digs", tuple(self.digs))
        if self.role and self.role not in ROLES:
            raise HearthValueError("no such role", value=self.role, hint=", ".join(ROLES))
        if len(self.glyph) != 1:
            raise HearthValueError("a unit's glyph is one character", value=self.glyph)
        if self.hp < 1 or self.speed < 0 or self.reach <= 0 or self.every <= 0 or self.sight < 0:
            raise HearthValueError("a unit kind needs health, reach and time between hits", value=self.name)
        if not isinstance(self.weapon, str) or not self.weapon or not isinstance(self.armour, str) or not self.armour:
            raise HearthValueError("a unit kind's weapon and armour are names", value=(self.weapon, self.armour))
        if self.shot_speed < 0 or self.splash < 0:
            raise HearthValueError("a shot's speed and splash can't be below 0", value=self.name)
        if self.cost < 0 or self.time <= 0 or self.carry < 0 or self.gather < 0:
            raise HearthValueError("a unit kind's cost, time and carrying can't be below 0", value=self.name)
        if len(self.size) != 2 or min(self.size) < 1 or (self.speed > 0 and tuple(self.size) != (1, 1)):
            raise HearthValueError("only buildings take more than one tile", value=self.name)
        object.__setattr__(self, "size", tuple(self.size))
        object.__setattr__(self, "needs", tuple(self.needs))
        object.__setattr__(self, "builds", tuple(self.builds))

    @property
    def building(self) -> bool:
        return self.speed == 0

    @property
    def label(self) -> str:
        """Its name to show."""
        return self.title or self.name.capitalize()

    @property
    def price(self) -> dict[str, int]:
        """Everything it takes to make one, store by store (money first)."""
        return {**({MONEY: self.cost} if self.cost else {}), **dict(self.costs)}

    def takes(self, resource: str) -> bool:
        """Whether a harvester of this kind digs ``resource`` (or a refinery takes it)."""
        return not self.digs or resource in self.digs

    def to_data(self) -> dict:
        """As plain data, leaving out what's as it is by default."""
        out: dict = {"name": self.name, "glyph": self.glyph}
        for f in _KIND_FIELDS[2:]:
            value = getattr(self, f)
            if value != _KIND_DEFAULTS[f]:
                out[f] = dict(value) if f == "costs" else list(value) if isinstance(value, tuple) else value
        return out

    @classmethod
    def from_data(cls, data: dict) -> "UnitKind":
        if not isinstance(data, dict) or "name" not in data or "glyph" not in data:
            raise CorruptSaveError("a unit kind needs a name and a glyph")
        unknown = set(data) - set(_KIND_FIELDS)
        if unknown:
            raise CorruptSaveError("a unit kind has fields it doesn't know", value=sorted(unknown))
        try:
            return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items()})
        except (TypeError, HearthValueError) as e:
            raise CorruptSaveError(f"unit kind {data.get('name')!r}: {e}") from None


_KIND_FIELDS = [f for f in UnitKind.__dataclass_fields__]
_KIND_DEFAULTS = {f: UnitKind.__dataclass_fields__[f].default for f in _KIND_FIELDS[2:]}


def kinds_to_data(kinds: dict[str, UnitKind]) -> list[dict]:
    """A side's kinds of unit as plain data, for a file."""
    return [k.to_data() for k in kinds.values()]


def check_versus(versus: dict, kinds: Iterable[UnitKind] = ()) -> dict[str, dict[str, float]]:
    """Check a table of weapons against armour: every weapon gives a share (0 or more) for every
    armour any weapon names, and every kind's weapon and armour is in it. Returns it with the
    shares as floats; raises :class:`HearthValueError` naming what's wrong."""
    if not isinstance(versus, dict) or not versus:
        raise HearthValueError("weapons against armour is a table of weapon → {armour: share}")
    armours = {a for row in versus.values() if isinstance(row, dict) for a in row}
    out: dict[str, dict[str, float]] = {}
    for weapon, row in versus.items():
        if not isinstance(weapon, str) or not isinstance(row, dict):
            raise HearthValueError("each weapon has a table of armour → share", value=weapon)
        missing = armours - set(row)
        if missing:
            raise HearthValueError(f"the {weapon} doesn't say what it does to every armour", value=sorted(missing))
        out[weapon] = {}
        for armour, share in row.items():
            if isinstance(share, bool) or not isinstance(share, (int, float)) or share < 0:
                raise HearthValueError(f"the {weapon} against {armour} needs a share of 0 or more", value=share)
            out[weapon][armour] = float(share)
    for k in kinds:
        if k.weapon not in out:
            raise HearthValueError(f"the {k.name}'s weapon isn't in the table", value=k.weapon, hint=", ".join(out))
        if k.armour not in armours:
            raise HearthValueError(f"the {k.name}'s armour isn't in the table", value=k.armour,
                                   hint=", ".join(sorted(armours)))
    return out


def kinds_from_data(data: list, versus: dict | None = None) -> dict[str, UnitKind]:
    """Kinds of unit from plain data, checking that everything they build and need exists, and
    that their weapons and armour are in ``versus`` (:data:`VERSUS` by default)."""
    if not isinstance(data, list):
        raise CorruptSaveError("unit kinds are a list")
    kinds: dict[str, UnitKind] = {}
    for d in data:
        k = UnitKind.from_data(d)
        if k.name in kinds:
            raise CorruptSaveError("two unit kinds share a name", value=k.name)
        kinds[k.name] = k
    for k in kinds.values():
        for other in (*k.needs, *k.builds, *((k.gives,) if k.gives else ())):
            if other not in kinds:
                raise CorruptSaveError(f"{k.name} names a kind there isn't", value=other)
        for other in k.needs:
            if not kinds[other].building:
                raise CorruptSaveError(f"{k.name} needs {other}, which isn't a building")
    try:
        check_versus(VERSUS if versus is None else versus, kinds.values())
    except HearthValueError as e:
        raise CorruptSaveError(str(e)) from None
    return kinds


def rules_to_data(kinds: dict[str, UnitKind], versus: dict | None = None, about: dict | None = None,
                  terrain: dict[str, Terrain] | None = None, resources: dict[str, Resource] | None = None) -> dict:
    """A side's kinds of unit, its weapons against armour and what each weapon and armour is
    (``about``: name → words; :data:`ABOUT` by default), and the kinds of ground and resources if
    given, as plain data for one file."""
    table = VERSUS if versus is None else versus
    words = ABOUT if about is None else about
    names = set(table) | {a for row in table.values() for a in row}
    data = {"versus": {w: dict(row) for w, row in table.items()},
            "about": {n: words[n] for n in sorted(names) if n in words},
            "kinds": kinds_to_data(kinds)}
    if terrain is not None:
        data["ground"] = [t.to_data() for t in terrain.values()]
    if resources is not None:
        data["resources"] = [r.to_data() for r in resources.values()]
    return data


def resources_from_data(data) -> dict[str, Resource]:
    """The resources from a rules file's data (:data:`RESOURCES` if it doesn't say)."""
    if not isinstance(data, dict) or "resources" not in data:
        return dict(RESOURCES)
    if not isinstance(data["resources"], list) or not all(isinstance(r, dict) for r in data["resources"]):
        raise CorruptSaveError("a rules file's \"resources\" is a list of {\"name\": ...}")
    found = [Resource.from_data(r) for r in data["resources"]]
    if len({r.name for r in found}) != len(found):
        raise CorruptSaveError("two resources share a name")
    return {r.name: r for r in found}


def terrain_from_data(data) -> dict[str, Terrain]:
    """The kinds of ground from a rules file's data (:data:`TERRAINS` if it doesn't say)."""
    if not isinstance(data, dict) or "ground" not in data:
        return dict(TERRAINS)
    if not isinstance(data["ground"], list) or not data["ground"]:
        raise CorruptSaveError("a rules file's \"ground\" is a list of kinds of ground")
    ground = [Terrain.from_data(t) if isinstance(t, dict) else None for t in data["ground"]]
    if None in ground:
        raise CorruptSaveError("each kind of ground is {\"key\": ..., \"name\": ...}")
    keys = [t.key for t in ground]
    if len(set(keys)) != len(keys):
        raise CorruptSaveError("two kinds of ground share a key")
    if all(t.walk for t in ground):
        raise CorruptSaveError("one kind of ground at least must be impassable, for a map's edge")
    return {t.key: t for t in ground}


def about_from_data(data) -> dict[str, str]:
    """What each weapon and armour is, from a rules file's data (:data:`ABOUT` if it doesn't say)."""
    if isinstance(data, dict) and "about" in data:
        about = data["about"]
        if not isinstance(about, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in about.items()):
            raise CorruptSaveError("a rules file's \"about\" is name → words")
        return dict(about)
    return dict(ABOUT)


def rules_from_data(data) -> tuple[dict[str, UnitKind], dict[str, dict[str, float]]]:
    """``(kinds, versus)`` from :func:`rules_to_data`'s data (or a plain list of kinds, which
    keeps :data:`VERSUS`)."""
    if isinstance(data, list):
        return kinds_from_data(data), {w: dict(row) for w, row in VERSUS.items()}
    if not isinstance(data, dict) or "kinds" not in data:
        raise CorruptSaveError("rules are {\"versus\": ..., \"kinds\": [...]}")
    try:
        versus = check_versus(data.get("versus", VERSUS))
    except HearthValueError as e:
        raise CorruptSaveError(str(e)) from None
    return kinds_from_data(data["kinds"], versus), versus


def _read_json(path):
    import json
    from pathlib import Path
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path}: {e}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise CorruptSaveError(f"{path} isn't JSON: {e}") from None


def load_kinds(path) -> dict[str, UnitKind]:
    """Kinds of unit from a JSON file: a list of kinds, as :func:`kinds_to_data` gives (or a
    whole rules file, whose kinds it takes)."""
    return rules_from_data(_read_json(path))[0]


def save_kinds(path, kinds: dict[str, UnitKind]) -> None:
    import json
    from ..term.store import atomic_write
    atomic_write(path, json.dumps(kinds_to_data(kinds), indent=1) + "\n")


def load_rules(path) -> tuple[dict[str, UnitKind], dict[str, dict[str, float]]]:
    """``(kinds, versus)`` from a JSON file written by :func:`save_rules`."""
    return rules_from_data(_read_json(path))


def save_rules(path, kinds: dict[str, UnitKind], versus: dict | None = None, about: dict | None = None,
               terrain: dict[str, Terrain] | None = None, resources: dict[str, Resource] | None = None) -> None:
    """Kinds of unit, weapons against armour, what each weapon and armour is and, if given, the
    kinds of ground and the resources, in one JSON file."""
    import json
    from ..term.store import atomic_write
    data = rules_to_data(kinds, versus, about, terrain, resources)
    check_versus(data["versus"], kinds.values())
    atomic_write(path, json.dumps(data, indent=1) + "\n")


KINDS = {k.name: k for k in (
    UnitKind("soldier", "s", hp=60, speed=3.0, reach=1.5, damage=9, every=1.0, sight=7, cost=100, time=5),
    UnitKind("ranger", "r", hp=40, speed=3.2, reach=5.0, damage=8, every=1.3, sight=8, cost=150, time=6,
             needs=("refinery",), weapon="arrow", shot_speed=14),
    UnitKind("scout", "k", hp=30, speed=5.5, reach=1.5, damage=4, every=0.8, sight=10, cost=120, time=4,
             armour="light"),
    UnitKind("harvester", "h", hp=160, speed=2.4, reach=1.5, damage=0, sight=5, cost=700, time=10,
             carry=100, gather=25, armour="heavy"),
    UnitKind("tank", "t", hp=220, speed=2.2, reach=4.5, damage=30, every=2.0, sight=7, cost=600, time=10,
             needs=("factory",), weapon="shell", armour="heavy", shot_speed=9, splash=1.0),
    UnitKind("yard", "Y", hp=1000, speed=0, reach=1.0, damage=0, sight=7, size=(3, 3), power=20,
             builds=("plant", "refinery", "barracks", "factory", "armory", "turret", "shipyard", "spire"),
             armour="building"),
    UnitKind("plant", "P", hp=400, speed=0, reach=1.0, damage=0, sight=4, size=(2, 2), power=100,
             cost=300, time=8, armour="building"),
    UnitKind("refinery", "R", hp=600, speed=0, reach=1.0, damage=0, sight=5, size=(3, 2), power=-30,
             cost=1000, time=12, refinery=True, gives="harvester", needs=("plant",), armour="building"),
    UnitKind("barracks", "B", hp=500, speed=0, reach=1.0, damage=0, sight=5, size=(2, 2), power=-20,
             cost=300, time=8, needs=("plant",), builds=("soldier", "ranger", "scout", "medic", "sniper", "rocketeer",
                                                         "hacker"), armour="building"),
    UnitKind("factory", "F", hp=600, speed=0, reach=1.0, damage=0, sight=5, size=(3, 2), power=-30,
             cost=800, time=12, needs=("refinery",), builds=("harvester", "tank", "lancer", "apc", "buggy"), armour="building"),
    UnitKind("lancer", "l", hp=120, speed=3.6, reach=4.0, damage=24, every=1.5, sight=8, cost=400, time=9,
             needs=("factory",), weapon="bolt", armour="light", shot_speed=18, costs={"crystal": 100}),
    UnitKind("medic", "+", hp=70, speed=3.2, reach=2.5, damage=0, sight=7, cost=250, time=7, needs=("barracks",),
             armour="light", heal=3.0),
    UnitKind("sniper", "n", hp=50, speed=2.6, reach=9.0, damage=30, every=2.6, sight=10, cost=450, time=9,
             needs=("armory",), weapon="rail", shot_speed=30),
    UnitKind("rocketeer", "x", hp=70, speed=2.8, reach=5.0, damage=36, every=2.4, sight=7, cost=350, time=8,
             needs=("armory",), weapon="rocket", armour="light", shot_speed=12, splash=0.4),
    UnitKind("hacker", "c", hp=45, speed=3.6, reach=2.0, damage=0, sight=8, cost=500, time=10,
             needs=("armory",), hacks=45.0),
    UnitKind("apc", "A", hp=320, speed=3.8, reach=4.0, damage=6, every=0.5, sight=7, cost=600, time=10,
             needs=("factory",), weapon="bolt", armour="heavy", shot_speed=16, holds=6),
    UnitKind("buggy", "u", hp=110, speed=6.0, reach=3.5, damage=7, every=0.45, sight=13, cost=300, time=6,
             needs=("factory",), weapon="bolt", armour="light", shot_speed=16),
    UnitKind("armory", "M", hp=700, speed=0, reach=1.0, damage=0, sight=5, size=(2, 2), power=-25, cost=700,
             time=12, needs=("barracks",), builds=(), armour="building"),
    UnitKind("shipyard", "D", hp=600, speed=0, reach=1.0, damage=0, sight=6, size=(3, 2), power=-20,
             cost=600, time=12, needs=("refinery",), builds=("gunboat", "hover"), armour="building", shore=True),
    UnitKind("gunboat", "g", hp=200, speed=3.4, reach=5.5, damage=18, every=1.6, sight=8, cost=500, time=9,
             weapon="shell", armour="heavy", shot_speed=11, splash=0.5, moves="water"),
    UnitKind("hover", "v", hp=90, speed=4.4, reach=3.5, damage=10, every=1.0, sight=8, cost=350, time=7,
             weapon="bolt", armour="light", shot_speed=16, moves="both"),
    UnitKind("spire", "Z", hp=800, speed=0, reach=1.0, damage=300, sight=6, size=(2, 2), power=-60,
             cost=2000, time=25, needs=("factory",), weapon="shell", armour="building", costs={"crystal": 200},
             charge=180.0, blast=3.5),
    UnitKind("turret", "T", hp=300, speed=0, reach=5.5, damage=12, every=1.0, sight=6, power=-15,
             cost=500, time=10, needs=("barracks",), weapon="bolt", armour="building", shot_speed=16),
)}
_WORDS = {
    "soldier": ("infantry", "Cheap and plentiful, with a blade: good against the unarmoured."),
    "ranger": ("infantry", "Shoots arrows from five tiles: thins out soldiers before they arrive."),
    "scout": ("infantry", "The quickest on the field and sees furthest: for finding things, not fights."),
    "harvester": ("harvester", "Digs ore, gold or crystal and brings it to a refinery. Can't fight."),
    "gunboat": ("ship", "Sails deep water and shallows and shells the shore from five tiles out."),
    "hover": ("vehicle", "Skims over land and water alike: quick, lightly armoured, and good for raids."),
    "shipyard": ("structure", "Stands by the water and launches gunboats and hovercraft."),
    "medic": ("infantry", "Heals the most hurt of your soldiers near by, and goes to the hurt it sees."),
    "sniper": ("infantry", "Kneels far back and picks soldiers off with a rail rifle; useless against armour."),
    "rocketeer": ("infantry", "Shoulder rockets that break tanks and buildings, and little else."),
    "hacker": ("infantry", "Gets beside a vehicle, ship or turret and takes it over for a while."),
    "apc": ("vehicle", "Six wheels and heavy plate: carries six soldiers and lets them out where they're needed."),
    "buggy": ("vehicle", "Quick and light, with a radar dish that sees a long way: for scouting and raids."),
    "armory": ("structure", "Weapons and know-how: lets the barracks train snipers, rocketeers and hackers."),
    "spire": ("defence", "A storm spire: charges for three minutes, then strikes anywhere you can name."),
    "lancer": ("vehicle", "A quick skimmer with a bolt lance: costs crystal as well as money."),
    "tank": ("vehicle", "Heavy armour and a shell that splashes: breaks lines and buildings."),
    "yard": ("structure", "Your base's heart: it builds every other building."),
    "plant": ("structure", "Makes power. Without enough, everything takes twice as long."),
    "refinery": ("structure", "Where harvesters bring what they dig. Comes with a harvester."),
    "barracks": ("structure", "Trains soldiers, rangers and scouts."),
    "factory": ("structure", "Builds harvesters and tanks."),
    "turret": ("defence", "Shoots whoever comes in reach; goes quiet when power's low."),
}
KINDS = {name: replace(k, role=_WORDS[name][0], about=_WORDS[name][1], title="Construction yard" if name == "yard"
                       else "Power plant" if name == "plant" else "") for name, k in KINDS.items()}


@dataclass
class Order:
    """One order: ``kind`` from :data:`ORDERS`, a place ``at``, a ``target`` unit, and for a
    patrol its ``points`` (``step`` is the one it's heading for)."""
    kind: str
    at: tuple[float, float] | None = None
    target: "Unit | None" = None
    points: list[tuple[float, float]] = _field(default_factory=list)
    step: int = 0
    via: tuple[int, int] | None = None      # the group's shared goal, followed by flow field
    pace: float | None = None               # the group's speed, when keeping together

    def __post_init__(self):
        if self.kind not in ORDERS:
            raise HearthValueError("no such order", value=self.kind, hint=", ".join(ORDERS))


@dataclass
class Shot:
    """A shot in flight, from ``by`` towards ``target`` (it follows it), at ``(x, y)``."""
    by: "Unit"
    target: "Unit"
    x: float
    y: float
    speed: float
    damage: int
    weapon: str
    splash: float
    team: int

    @property
    def at(self) -> tuple[float, float]:
        return (self.x, self.y)


class Unit:
    """A unit or building on a :class:`Field`."""

    def __init__(self, uid: int, kind: UnitKind, team: int, x: float, y: float):
        self.id = uid
        self.kind = kind
        self.team = team
        self.x, self.y = x, y
        self.hp = kind.hp
        self.orders: list[Order] = []
        self.path: list[tuple[int, int]] = []
        self.goal: tuple[int, int] | None = None     # the cell its path leads to
        self.fighting: Unit | None = None             # someone it took on by itself
        self.home: tuple[float, float] = (x, y)       # where it goes back to after taking someone on
        self.cool = 0.0
        self.rally: tuple[float, float] | None = None
        self.queue: list[str] = []                     # what a building is making, first first
        self.progress = 0.0                            # seconds spent on the first
        self.auto = ""                                 # a kind a building keeps making while it can pay
        self.load = 0                                  # what a harvester carries
        self.carrying = ""                             # and of which resource
        self.dug = 0.0
        self.tag = ""                                  # a name a mission knows it by
        self.charged = 0.0                             # a superweapon's charge so far, in seconds
        self.cargo: list[Unit] = []                    # who's aboard (an APC)
        self.aboard: Unit | None = None                # what it's aboard
        self.healing: Unit | None = None               # who a medic's healing now
        self.mended = 0.0                              # healing not yet whole
        self.hacking: Unit | None = None               # what a hacker's taking over, and how far it's got
        self.hacked = 0.0
        self.taken_from = 0                            # a machine taken over: the side it goes back to
        self.taken_until = 0.0
        self.facing = 0.0
        self.hits = 0                                  # hits landed
        self.kills = 0                                 # enemies it's finished off (for its rank)
        self.best = math.inf                           # nearest it's been to where it's going, and when
        self.since = 0.0

    def __repr__(self) -> str:
        return f"Unit({self.id}, {self.kind.name!r}, team {self.team}, at {self.x:.1f}, {self.y:.1f})"

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def at(self) -> tuple[float, float]:
        return (self.x, self.y)

    @property
    def cell(self) -> tuple[int, int]:
        return (int(self.x), int(self.y))

    @property
    def order(self) -> Order | None:
        return self.orders[0] if self.orders else None

    @property
    def doing(self) -> str:
        """What it's doing, in words."""
        if not self.alive:
            return "dead"
        if self.fighting is not None:
            return f"fighting {self.fighting.kind.name}"
        if self.hacking is not None:
            return f"hacking a {self.hacking.kind.name} ({int(100 * self.hacked / HACK_TIME)}%)"
        if self.healing is not None:
            return f"healing a {self.healing.kind.name}"
        o = self.order
        if o is None:
            if self.queue:
                return f"making {self.queue[0]}"
            return "waiting"
        if o.kind == "harvest":
            return f"taking {self.carrying or 'ore'} back" if self.load >= self.kind.carry else \
                f"harvesting {self.carrying}".strip()
        return {"move": "moving", "attack": f"attacking {o.target.kind.name if o.target else ''}".strip(),
                "attack_move": "attack-moving", "patrol": "patrolling", "guard": "guarding",
                "hold": "holding", "stop": "stopping",
                "board": f"boarding the {o.target.kind.name if o.target else ''}".strip(),
                "unload": "taking them to unload"}[o.kind]

    @property
    def rank(self) -> int:
        """0 a recruit, 1 a veteran, 2 elite (see :data:`RANKS`); buildings stay 0."""
        if self.kind.building:
            return 0
        return max(i for i, (needed, _) in enumerate(RANKS) if self.kills >= needed)

    @property
    def rank_name(self) -> str:
        return RANKS[self.rank][1]

    @property
    def damage(self) -> int:
        """What it hits for, with its rank."""
        return round(self.kind.damage * (1 + RANK_DAMAGE * self.rank))

    @property
    def box(self) -> tuple[float, float, float, float]:
        """The tiles it covers, as ``(x0, y0, x1, y1)``: a building its footprint, a unit a point."""
        w, h = self.kind.size
        if not self.kind.building:
            return (self.x, self.y, self.x, self.y)
        return (self.x - w / 2, self.y - h / 2, self.x + w / 2, self.y + h / 2)

    @property
    def cells(self) -> list[tuple[int, int]]:
        """The tiles it stands on."""
        if not self.kind.building:
            return [self.cell]
        x0, y0 = round(self.x - self.kind.size[0] / 2), round(self.y - self.kind.size[1] / 2)
        return [(x0 + i, y0 + j) for j in range(self.kind.size[1]) for i in range(self.kind.size[0])]

    def distance(self, other: "Unit | tuple[float, float]") -> float:
        """From this one to another (to a building's nearest edge) or to a point."""
        if isinstance(other, Unit) and other.kind.building:
            x0, y0, x1, y1 = other.box
            return math.hypot(max(x0 - self.x, 0, self.x - x1), max(y0 - self.y, 0, self.y - y1))
        ox, oy = other.at if isinstance(other, Unit) else other
        if self.kind.building:
            x0, y0, x1, y1 = self.box
            return math.hypot(max(x0 - ox, 0, ox - x1), max(y0 - oy, 0, oy - y1))
        return math.hypot(ox - self.x, oy - self.y)


class Field:
    """A battlefield: tiles, units and their orders.

    :param rows: the map as text rows (see :data:`TILES`; :data:`WALLS` can't be walked on)
    :param kinds: the kinds of unit, by name (:data:`KINDS` by default)
    :param seed: for anything chosen at random
    :param on_event: ``fn(name, data)`` for ``"made"`` (a unit), ``"ready"`` (a building to place),
        ``"placed"``, ``"hit"``, ``"died"``, ``"arrived"``, ``"delivered"`` (ore brought in),
        ``"spotted"`` (an enemy coming into a side's view), ``"shot"`` (a shot fired),
        ``"promoted"`` (a unit reaching a new rank) and
        ``"low power"`` (a side starting to use more power than it makes)
    :param fog: each side sees only what its units can see (see :meth:`visible`)
    :param versus: weapons against armour (:data:`VERSUS` by default; see :func:`check_versus`)
    """

    def __init__(self, rows: Sequence[str], kinds: dict[str, UnitKind] | None = None, seed: int = 1,
                 on_event: Callable[[str, dict], None] | None = None, fog: bool = True,
                 versus: dict | None = None, terrain: dict[str, Terrain] | None = None,
                 resources: dict[str, Resource] | None = None):
        if not rows or not rows[0]:
            raise HearthValueError("a field needs at least one row")
        width = max(len(r) for r in rows)
        self.terrain = dict(TERRAINS if terrain is None else terrain)
        edge = next((k for k, t in self.terrain.items() if not t.walk), "#")
        self.rows = [r.ljust(width, edge) for r in rows]
        odd = sorted({c for r in self.rows for c in r} - set(self.terrain))
        if odd:
            raise HearthValueError(f"ground the field doesn't know: {''.join(odd)}", value=odd)
        self.walls = frozenset(k for k, t in self.terrain.items() if not t.walk)
        water = {k for k, t in self.terrain.items() if t.liquid == "water"}
        self.passes = {"land": frozenset(self.terrain) - self.walls, "water": frozenset(water),
                       "both": frozenset(self.terrain) - self.walls | water}
        self.opaque = frozenset(k for k, t in self.terrain.items() if t.sight)
        self._slow = {k: t.slow for k, t in self.terrain.items()}
        self._harm = {k: t.harm for k, t in self.terrain.items() if t.harm > 0}
        self.width, self.height = width, len(self.rows)
        self.kinds = dict(KINDS if kinds is None else kinds)
        self._costs = {k: t.cost for k, t in self.terrain.items()}
        self.taken: dict[tuple[int, int], Unit] = {}                 # tiles under buildings
        self.grids: dict[str, Grid] = {}
        self.grid = self.grid_for("land")
        self.shots: list[Shot] = []
        self.versus = check_versus(VERSUS if versus is None else versus, self.kinds.values())
        self.resources = dict(RESOURCES if resources is None else resources)
        self.deposits = {(x, y): self.resources[self.terrain[c].yields].amount
                         for y, r in enumerate(self.rows) for x, c in enumerate(r)
                         if self.terrain[c].yields in self.resources}
        self.ore = self.deposits                       # (its old name)
        self.money: dict[int, int] = {}
        self.near_base: float | None = NEAR_BASE      # how near your buildings a new one must be (None: anywhere)
        self.no_build: set[tuple[int, int]] = set()    # tiles nothing may be built on, whatever the ground
        self.stock: dict[int, dict[str, int]] = {}     # each side's stores other than money
        self.ready: dict[int, list[str]] = {}                        # buildings made, waiting to be placed
        self._power_was: dict[int, bool] = {}
        self.units: list[Unit] = []
        self.rng = random.Random(seed)
        self.on_event = on_event
        self.time = 0.0
        self._next = 1
        self._flows: dict[tuple, FlowField] = {}
        self._near: dict[tuple[int, int], list[Unit]] = {}
        self.fog = fog
        self.vision: dict[int, Vision] = {}
        self._views: dict[tuple[int, int, float], frozenset] = {}
        self._blocks: list[int] | None = None
        self._looked = -math.inf
        self._spotted: dict[int, set[int]] = {}

    # ------------------------------------------------------------------ units
    def kind(self, name: str) -> UnitKind:
        try:
            return self.kinds[name]
        except KeyError:
            raise HearthValueError("no such kind of unit", value=name, hint=", ".join(self.kinds)) from None

    def add(self, kind: str | UnitKind, team: int, x: float, y: float) -> Unit:
        """Put a unit in the middle of tile ``(x, y)`` (or at a point, if given as floats). A
        building's ``(x, y)`` is its top left tile, and it takes up its ``size`` from there
        (nothing else checked: see :meth:`can_place` for a player's building)."""
        k = kind if isinstance(kind, UnitKind) else self.kind(kind)
        if k.building:
            x, y = int(x), int(y)
            cells = [(x + i, y + j) for j in range(k.size[1]) for i in range(k.size[0])]
            if any(not self.walkable(*c) for c in cells):
                raise HearthValueError(f"a {k.name} can't stand there", value=(x, y))
            u = Unit(self._next, k, team, x + k.size[0] / 2, y + k.size[1] / 2)
            for c in cells:
                self.taken[c] = u
                for grid in self.grids.values():
                    grid.set(*c, False)
            self._flows.clear()
        else:
            if isinstance(x, int) and isinstance(y, int):
                x, y = x + 0.5, y + 0.5
            if not self.walkable(int(x), int(y), k.moves):
                raise HearthValueError(f"a {k.name} can't stand there", value=(int(x), int(y)))
            u = Unit(self._next, k, team, x, y)
        self._next += 1
        self.units.append(u)
        return u

    def remove(self, unit: Unit) -> None:
        if unit in self.units:
            self.units.remove(unit)
        self._clear_tiles(unit)

    def _clear_tiles(self, unit: Unit) -> None:
        mine = [c for c, u in self.taken.items() if u is unit]
        for c in mine:
            del self.taken[c]
            for moves, grid in self.grids.items():
                grid.set(*c, self.rows[c[1]][c[0]] in self.passes[moves])
        if mine:
            self._flows.clear()

    def alive(self, team: int | None = None) -> list[Unit]:
        return [u for u in self.units if u.alive and (team is None or u.team == team)]

    def by_id(self, uid: int) -> Unit | None:
        return next((u for u in self.units if u.id == uid and u.alive), None)

    def walkable(self, x: int, y: int, moves: str = "land") -> bool:
        """Whether a unit that ``moves`` so can be on tile ``(x, y)`` (no building there)."""
        return 0 <= x < self.width and 0 <= y < self.height and self.rows[y][x] in self.passes[moves] \
            and (x, y) not in self.taken

    def grid_for(self, moves: str = "land") -> Grid:
        """The grid paths are found on, for units that move so."""
        grid = self.grids.get(moves)
        if grid is None:
            ok, costs = self.passes[moves], self._costs
            cost = (lambda x, y: costs[self.rows[y][x]]) if moves == "land" else \
                (lambda x, y: 1.0 if self.rows[y][x] in self.walls else costs[self.rows[y][x]])
            grid = self.grids[moves] = Grid(self.width, self.height,
                                             lambda x, y: self.rows[y][x] in ok and (x, y) not in self.taken,
                                             cost=cost, diagonal=True)
        return grid

    def on_shore(self, x: int, y: int, size: tuple[int, int] = (1, 1)) -> bool:
        """Whether a building of ``size`` with its top left on tile ``(x, y)`` stands by water."""
        w, h = size
        ring = [(x + i, y - 1) for i in range(-1, w + 1)] + [(x + i, y + h) for i in range(-1, w + 1)] + \
            [(x - 1, y + j) for j in range(h)] + [(x + w, y + j) for j in range(h)]
        return any(0 <= cx < self.width and 0 <= cy < self.height and self.rows[cy][cx] in self.passes["water"]
                   for cx, cy in ring)

    def tile(self, x: int, y: int) -> str:
        return self.rows[y][x] if 0 <= x < self.width and 0 <= y < self.height else "#"

    def ground(self, x: int, y: int) -> Terrain:
        """The kind of ground on tile ``(x, y)`` (rock off the map)."""
        return self.terrain.get(self.tile(x, y)) or TERRAINS["#"]

    def unit_at(self, x: float, y: float, reach: float = 0.75, team: int | None = None) -> Unit | None:
        """The living unit nearest the point, within ``reach``; a building if the point's on it."""
        b = self.taken.get((int(x), int(y)))
        if b is not None and b.alive and (team is None or b.team == team):
            return b
        best, far = None, reach
        for u in self.units:
            if not u.alive or u.kind.building or (team is not None and u.team != team):
                continue
            d = math.hypot(u.x - x, u.y - y)
            if d <= far:
                best, far = u, d
        return best

    def in_box(self, x0: float, y0: float, x1: float, y1: float, team: int | None = None) -> list[Unit]:
        """Living units whose middles are inside the box (corners either way round)."""
        lo_x, hi_x = sorted((x0, x1))
        lo_y, hi_y = sorted((y0, y1))
        return [u for u in self.units if u.alive and (team is None or u.team == team)
                and lo_x <= u.x <= hi_x and lo_y <= u.y <= hi_y]

    def enemies_near(self, unit: Unit, reach: float) -> list[Unit]:
        """Enemies within ``reach``, nearest first."""
        found = [(unit.distance(u), u.id, u) for u in self.units
                 if u.alive and u.team != unit.team and unit.distance(u) <= reach and self.sees(unit.team, u)]
        return [u for _, _, u in sorted(found)]

    # -------------------------------------------------------------------- fog
    def view(self, x: int, y: int, radius: float) -> frozenset:
        """The tiles seen from tile ``(x, y)`` within ``radius`` (rock and woods block the view);
        kept, as the map doesn't change."""
        key = (x, y, radius)
        got = self._views.get(key)
        if got is None:
            r = int(radius)
            if self._clear(x - r, y - r, x + r, y + r):           # nothing in the way: a disc
                reach = radius * (radius + 1)
                got = frozenset((x + dx, y + dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1)
                                if dx * dx + dy * dy <= reach and 0 <= x + dx < self.width and 0 <= y + dy < self.height)
            else:
                got = frozenset(_shadowcast(self.rows, x, y, radius, self.width, self.height, self.opaque))
            if len(self._views) > 6000:
                self._views.clear()
            self._views[key] = got
        return got

    def _clear(self, x0: int, y0: int, x1: int, y1: int) -> bool:
        """Is there nothing in the box (inclusive) blocking the view? The map's edge rows and
        columns don't count: what they'd hide is off the map anyway."""
        x0, y0 = max(x0, 1), max(y0, 1)
        x1, y1 = min(x1, self.width - 2), min(y1, self.height - 2)
        if x0 > x1 or y0 > y1:
            return True
        if self._blocks is None:
            w = self.width + 1
            sums = [0] * (w * (self.height + 1))
            for yy in range(self.height):
                row = self.rows[yy]
                for xx in range(self.width):
                    sums[(yy + 1) * w + xx + 1] = (row[xx] in self.opaque) + sums[yy * w + xx + 1] + \
                        sums[(yy + 1) * w + xx] - sums[yy * w + xx]
            self._blocks = sums
        w, s = self.width + 1, self._blocks
        return s[(y1 + 1) * w + x1 + 1] - s[y0 * w + x1 + 1] - s[(y1 + 1) * w + x0] + s[y0 * w + x0] == 0

    def look(self) -> None:
        """Work out again what each side sees now (``step`` does this every :data:`LOOK_EVERY`
        seconds); what's seen once stays explored."""
        self._looked = self.time
        teams = {u.team for u in self.units}
        for team in teams:
            v = self.vision.get(team)
            if v is None:
                v = self.vision[team] = Vision(self.width, self.height)
            now: set[tuple[int, int]] = set()
            for u in self.units:
                if u.alive and u.team == team:
                    now |= self.view(u.cell[0], u.cell[1], u.kind.sight)
            v.visible = now
            v.reveal(now)
            seen = self._spotted.setdefault(team, set())
            for u in self.units:
                if u.alive and u.team != team and u.cell in now and u.id not in seen:
                    seen.add(u.id)
                    self._event("spotted", team=team, unit=u)
            seen &= {u.id for u in self.units if u.alive and u.team != team and u.cell in now}

    def visible(self, team: int, x: float, y: float) -> bool:
        """Can ``team`` see the tile at ``(x, y)`` now? Always, without fog."""
        if not self.fog:
            return True
        v = self.vision.get(team)
        return v is not None and (int(x), int(y)) in v.visible

    def explored(self, team: int, x: float, y: float) -> bool:
        """Has ``team`` ever seen the tile at ``(x, y)``? Always, without fog."""
        if not self.fog:
            return True
        v = self.vision.get(team)
        return v is not None and v.is_seen(int(x), int(y))

    def sees(self, team: int, unit: "Unit") -> bool:
        """Can ``team`` see ``unit``? A side always sees its own."""
        return unit.team == team or self.visible(team, unit.x, unit.y)

    # ---------------------------------------------------------------- economy
    def power(self, team: int) -> tuple[int, int]:
        """``(made, used)``: the power a side's buildings make and use."""
        made = used = 0
        for u in self.units:
            if u.alive and u.team == team and u.kind.power:
                if u.kind.power > 0:
                    made += u.kind.power
                else:
                    used -= u.kind.power
        return made, used

    def low_power(self, team: int) -> bool:
        made, used = self.power(team)
        return used > made

    def has(self, team: int, name: str) -> bool:
        """Has the side a living one of this kind?"""
        return any(u.alive and u.team == team and u.kind.name == name for u in self.units)

    def why_not(self, team: int, name: str, by: Unit | None = None) -> str:
        """Why the side can't start making ``name`` now (at ``by``, if given), or "" if it can."""
        k = self.kind(name)
        if by is not None and name not in by.kind.builds:
            return f"a {by.kind.name} doesn't make a {name}"
        if by is None and not any(u.alive and u.team == team and name in u.kind.builds for u in self.units):
            return f"nothing of yours makes a {name}"
        missing = [n for n in k.needs if not self.has(team, n)]
        if missing:
            return "needs a " + " and a ".join(missing)
        for store, need in k.price.items():
            have = self.held(team, store)
            if have < need:
                return f"needs {need - have} more" + ("" if store == MONEY else f" {store}")
        return ""

    def held(self, team: int, store: str = MONEY) -> int:
        """How much of a store a side has (money, or a resource kept as itself)."""
        return self.money.get(team, 0) if store == MONEY else self.stock.get(team, {}).get(store, 0)

    def stores(self, team: int) -> dict[str, int]:
        """Each store a side has, money first."""
        return {MONEY: self.money.get(team, 0), **self.stock.get(team, {})}

    def give(self, team: int, store: str, amount: int) -> None:
        """Add to (or, below 0, take from) a side's store."""
        if store == MONEY:
            self.money[team] = self.money.get(team, 0) + amount
        else:
            mine = self.stock.setdefault(team, {})
            mine[store] = mine.get(store, 0) + amount

    def produce(self, building: Unit, name: str) -> str:
        """Add ``name`` to a building's queue, paying for it now; "" if it went in, else why not.
        Units come out by the building and go to its rally point; a building made is waiting in
        :attr:`ready` for :meth:`place`."""
        reason = self.why_not(building.team, name, building)
        if reason:
            return reason
        for store, need in self.kind(name).price.items():
            self.give(building.team, store, -need)
        building.queue.append(name)
        return ""

    def cancel(self, building: Unit, index: int = -1) -> str | None:
        """Take one out of a building's queue (the last by default), giving back what wasn't spent
        on it; the name, or None if the queue's empty."""
        if not building.queue:
            return None
        index = index % len(building.queue)
        name = building.queue.pop(index)
        k = self.kind(name)
        spent = building.progress / k.time if index == 0 else 0.0
        for store, paid in k.price.items():
            self.give(building.team, store, int(paid * (1 - min(1.0, spent))))
        if index == 0:
            building.progress = 0.0
        return name

    def can_place(self, team: int, name: str, x: int, y: int) -> str:
        """Why the side can't put a ``name`` with its top left on tile ``(x, y)``, or "" if it can:
        it must be ready, on open ground (not ore), clear of units, and within
        :data:`NEAR_BASE` tiles of one of the side's buildings (``field.near_base``; None for
        anywhere), and off ``field.no_build``."""
        k = self.kind(name)
        if name not in self.ready.get(team, []):
            return f"no {name} is ready"
        cells = [(x + i, y + j) for j in range(k.size[1]) for i in range(k.size[0])]
        for c in cells:
            if not self.walkable(*c) or not self.ground(*c).build:
                return "the ground's taken or can't be built on"
            if c in self.no_build:
                return "nothing can be built there"
        if k.shore and not self.on_shore(x, y, k.size):
            return "it must stand by water"
        if any(u.alive and not u.kind.building and u.cell in cells for u in self.units):
            return "units are in the way"
        own = [u for u in self.units if u.alive and u.team == team and u.kind.building]
        if own and self.near_base is not None:
            mid = (x + k.size[0] / 2, y + k.size[1] / 2)
            near = min(max(0.0, (Unit(0, k, team, *mid).distance(b)) - max(k.size) / 2) for b in own)
            if near > self.near_base:
                return "too far from your buildings"
        return ""

    def place(self, team: int, name: str, x: int, y: int) -> Unit:
        """Put a ready building down (see :meth:`can_place`); a refinery's free harvester comes with
        it, and starts harvesting."""
        reason = self.can_place(team, name, x, y)
        if reason:
            raise HearthValueError(f"can't place the {name}: {reason}", value=(x, y))
        self.ready[team].remove(name)
        b = self.add(name, team, x, y)
        self._event("placed", unit=b)
        if b.kind.gives:
            self._give(b)
        return b

    def _give(self, b: Unit) -> Unit | None:
        spot = self._door(b, self.kind(b.kind.gives).moves)
        if spot is None:
            return None
        u = self.add(b.kind.gives, b.team, *spot)
        if u.kind.carry:
            self.command([u], "harvest")
        return u

    def _door(self, b: Unit, moves: str = "land") -> tuple[float, float] | None:
        """An open tile next to a building, below it if it can be, for a unit that ``moves`` so (a
        ship comes out on the water by a shipyard)."""
        x0, y0, x1, y1 = (int(v) for v in b.box)
        ring = [(x, y1) for x in range(x0, x1)] + [(x1, y) for y in range(y0, y1)] + \
            [(x0 - 1, y) for y in range(y0, y1)] + [(x, y0 - 1) for x in range(x0, x1)]
        if moves != "land":
            ring += [(x0 - 1, y0 - 1), (x1, y0 - 1), (x0 - 1, y1), (x1, y1)]
        for c in ring:
            if self.walkable(*c, moves) and not any(u.cell == c for u in self.units if u.alive and not u.kind.building):
                return (c[0] + 0.5, c[1] + 0.5)
        spots = self.spots((b.x, y1 + 0.5), 1, moves)
        if moves != "land" and spots and math.dist(spots[0], (b.x, b.y)) > max(b.kind.size) + 3:
            return None                                # no water near enough
        return spots[0] if spots else None

    def _produce(self, b: Unit, dt: float) -> None:
        if not b.queue and b.auto and not self.why_not(b.team, b.auto, b):
            self.produce(b, b.auto)
        if not b.queue:
            return
        b.progress += dt * (LOW_POWER if self.low_power(b.team) else 1.0)
        k = self.kind(b.queue[0])
        if b.progress < k.time:
            return
        if k.building:
            b.queue.pop(0)
            b.progress = 0.0
            self.ready.setdefault(b.team, []).append(k.name)
            self._event("ready", team=b.team, kind=k.name, by=b)
            return
        spot = self._door(b, k.moves)
        if spot is None:
            b.progress = k.time                            # waits for room at the door
            return
        b.queue.pop(0)
        b.progress = 0.0
        u = self.add(k.name, b.team, *spot)
        if u.kind.carry:
            self.command([u], "harvest")
        elif b.rally is not None:
            self.command([u], "move", at=b.rally)
        self._event("made", unit=u, by=b)

    def yields(self, x: int, y: int) -> str:
        """The resource tile ``(x, y)`` gives, if it has any left ("" if not)."""
        if self.deposits.get((x, y), 0) <= 0:
            return ""
        return self.ground(x, y).yields

    def nearest_ore(self, at: tuple[float, float], around: tuple[float, float] | None = None,
                    digger: UnitKind | None = None, resource: str = "") -> tuple[int, int] | None:
        """The tile with something left to dig nearest ``at`` (near ``around``, the field it was
        digging, first): only what ``digger`` digs, and only ``resource`` if named."""
        best, far = None, math.inf
        for c, left in self.deposits.items():
            if left <= 0 or c in self.taken:
                continue
            if digger is not None or resource:
                what = self.ground(*c).yields
                if (resource and what != resource) or (digger is not None and not digger.takes(what)):
                    continue
            d = math.hypot(c[0] + 0.5 - at[0], c[1] + 0.5 - at[1])
            if around is not None:
                d += 2 * math.hypot(c[0] + 0.5 - around[0], c[1] + 0.5 - around[1])
            if d < far:
                best, far = c, d
        return best

    def _harvest(self, u: Unit, o: Order, dt: float) -> None:
        sent = (int(o.at[0]), int(o.at[1])) if o.at is not None else None
        other = u.load and sent is not None and self.yields(*sent) not in ("", u.carrying)
        if u.load >= u.kind.carry or other:                # full, or sent to dig something else: back first
            home = min((b for b in self.units if b.alive and b.team == u.team and b.kind.refinery
                        and b.kind.takes(u.carrying)),
                       key=lambda b: (u.distance(b), b.id), default=None)
            if home is None:
                return
            if u.distance(home) <= 1.0:
                res = self.resources.get(u.carrying)
                store, worth = (res.store, res.worth) if res is not None else (MONEY, 1)
                self.give(u.team, store, u.load * worth)
                self._event("delivered", unit=u, amount=u.load * worth, to=home, resource=u.carrying, store=store)
                u.load = 0
                u.path, u.goal = [], None
                return
            door = self._door(home, u.kind.moves) or home.at
            self._go(u, door, dt, near=0.3)
            return
        cell = sent
        what = self.yields(*cell) if cell is not None else ""
        if not what or not u.kind.takes(what) or (u.load and what != u.carrying):
            was = u.carrying or (self.ground(*cell).yields if cell is not None else "")
            tries = [was] if was else []
            if not u.load:                                 # money first, then anything
                tries += [r.name for r in self.resources.values() if r.store == MONEY and r.name != was] + [""]
            cell = None
            for resource in tries:
                cell = self.nearest_ore(u.at, around=o.at, digger=u.kind, resource=resource)
                if cell is not None:
                    break
            if cell is None:
                if u.load:
                    u.load = u.kind.carry                  # nothing left: take back what it has
                return
            o.at = (cell[0] + 0.5, cell[1] + 0.5)
            u.path, u.goal = [], None
        if u.cell != cell:
            self._go(u, o.at, dt, near=0.3)
            return
        if not u.load:
            u.carrying = self.ground(*cell).yields
        dig = min(self.deposits[cell], u.kind.gather * dt + u.dug, u.kind.carry - u.load)
        whole = int(dig)
        u.dug = dig - whole
        u.load += whole
        self.deposits[cell] -= whole

    # ----------------------------------------------------------------- orders
    def spots(self, at: tuple[float, float], n: int, moves: str = "land") -> list[tuple[float, float]]:
        """``n`` open places round ``at`` for a group to stand, nearest first, so they don't all
        aim for one tile (places on water, for ships)."""
        cx, cy = int(at[0]), int(at[1])
        if not self.walkable(cx, cy, moves):
            near = self._nearest_open(cx, cy, moves=moves)
            if near is None:
                return []
            cx, cy = near
        out, seen, ring = [], set(), [(cx, cy)]
        seen.add((cx, cy))
        while ring and len(out) < n:                   # rings out from the spot, only through open tiles
            out.extend((x + 0.5, y + 0.5) for x, y in ring[:n - len(out)])
            nxt = []
            for x, y in ring:
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, 1), (1, -1), (-1, -1)):
                    c = (x + dx, y + dy)
                    if c not in seen and self.walkable(*c, moves):
                        seen.add(c)
                        nxt.append(c)
            nxt.sort(key=lambda c: (abs(c[0] - cx) + abs(c[1] - cy), c[1], c[0]))
            ring = nxt
        return out

    def formation(self, at: tuple[float, float], n: int, kind: str = "loose",
                  facing: tuple[float, float] = (1.0, 0.0), moves: str = "land") -> list[tuple[float, float]]:
        """``n`` places for a group to stand at ``at`` in a formation, front ranks first:
        ``loose`` (rings round the place), ``line`` (abreast, ten to a rank), ``column`` (two
        abreast, one behind another), ``box`` (as square as can be) or ``wedge`` (a point in front,
        each rank wider). ``facing`` is the way it faces; places on rock or water move to the
        nearest open tile."""
        if kind not in FORMATIONS:
            raise HearthValueError("no such formation", value=kind, hint=", ".join(FORMATIONS))
        if n <= 0:
            return []
        if kind == "loose":
            return self.spots(at, n, moves)
        fx, fy = facing
        d = math.hypot(fx, fy) or 1.0
        fx, fy = fx / d, fy / d
        sx, sy = -fy, fx                                   # to the right of facing
        offsets: list[tuple[float, float]] = []            # (forward, side)
        if kind == "wedge":
            rank = 0
            while len(offsets) < n:
                offsets += [(-rank, j - rank / 2) for j in range(rank + 1)][:n - len(offsets)]
                rank += 1
        else:
            per = {"line": min(n, 10), "column": min(n, 2), "box": max(1, math.ceil(math.sqrt(n)))}[kind]
            for i in range(n):
                row, col = divmod(i, per)
                across = min(per, n - row * per)
                offsets.append((-row, col - (across - 1) / 2))
        out: list[tuple[float, float]] = []
        taken: set[tuple[int, int]] = set()
        for fwd, side in offsets:
            x, y = at[0] + fx * fwd + sx * side, at[1] + fy * fwd + sy * side
            cell = (int(math.floor(x)), int(math.floor(y)))
            if not self.walkable(*cell, moves) or cell in taken:
                cell = self._nearest_open(*cell, avoid=taken, moves=moves)
                if cell is None:
                    continue
            taken.add(cell)
            out.append((cell[0] + 0.5, cell[1] + 0.5))
        return out

    @staticmethod
    def _assign(units: Sequence[Unit], slots: Sequence[tuple[float, float]]) -> dict[int, tuple[float, float]]:
        """Which unit takes which place: shorter reach to the front ranks, and within that, each
        place to the nearest unit left."""
        out: dict[int, tuple[float, float]] = {}
        order = sorted(units, key=lambda u: (u.kind.reach, u.id))
        i = 0
        while i < len(order) and i < len(slots):
            band = [u for u in order[i:] if u.kind.reach == order[i].kind.reach]
            mine = list(slots[i:i + len(band)])
            left = list(band)
            for spot in mine:
                u = min(left, key=lambda u: (math.dist(u.at, spot), u.id))
                left.remove(u)
                out[u.id] = spot
            i += len(band)
        return out

    def flow(self, goal: tuple[int, int], moves: str = "land") -> FlowField:
        """The flow field to ``goal`` (kept, so a group shares one)."""
        f = self._flows.pop((goal, moves), None)
        if f is None:
            f = FlowField(DijkstraMap(self.grid_for(moves), [goal]))
        self._flows[goal, moves] = f
        while len(self._flows) > FLOWS:
            self._flows.pop(next(iter(self._flows)))
        return f

    def _nearest_open(self, x: int, y: int, avoid: set[tuple[int, int]] | None = None,
                      moves: str = "land") -> tuple[int, int] | None:
        for r in range(1, max(self.width, self.height)):
            ring = [(x + dx, y + dy) for dy in range(-r, r + 1) for dx in range(-r, r + 1) if max(abs(dx), abs(dy)) == r]
            ring.sort(key=lambda c: (math.hypot(c[0] - x, c[1] - y), c[1], c[0]))
            for c in ring:
                if self.walkable(*c, moves) and (avoid is None or c not in avoid):
                    return c
        return None

    def command(self, units: Iterable[Unit], kind: str, at: tuple[float, float] | None = None,
                target: Unit | None = None, queue: bool = False,
                points: Sequence[tuple[float, float]] = (), formation: str = "loose",
                together: bool = False) -> int:
        """Give ``units`` an order; with ``queue`` it goes after the ones they have (a waypoint).

        ``move``, ``attack_move`` and ``guard`` of a spot place the group at ``at`` in a
        ``formation`` (see :meth:`formation`), facing the way it came; a group of :data:`CROWD`
        or more shares one flow field there. With ``together`` they keep to the slowest one's
        pace. A ``patrol`` goes between where each unit is (or its last waypoint) and ``points``
        (or ``at``). ``harvest`` sends harvesters to dig ore (at ``at``, or the nearest) and bring
        it to the nearest refinery, over and over. Buildings take only ``stop``, and ``move`` sets
        their rally point. Returns how many took the order."""
        if formation not in FORMATIONS:
            raise HearthValueError("no such formation", value=formation, hint=", ".join(FORMATIONS))
        if kind not in ORDERS:
            raise HearthValueError("no such order", value=kind, hint=", ".join(ORDERS))
        if kind in ("attack", "board") and target is None:
            raise HearthValueError(f"{kind} needs a target" + (" (attack_move goes to a place)" if kind == "attack" else ""))
        if kind in ("move", "attack_move", "patrol") and at is None and not points:
            raise HearthValueError(f"{kind} needs a place")
        group = [u for u in units if u.alive]
        movers = [u for u in group if not u.kind.building and (kind != "harvest" or u.kind.carry)
                  and (kind != "board" or self.can_board(u, target))
                  and (kind != "unload" or u.kind.holds)]
        if kind == "unload" and at is None:
            for u in movers:
                self.unload(u)
            return len(movers)
        for b in group:
            if b.kind.building and kind == "move" and at is not None:
                b.rally = (at[0], at[1])
            elif b.kind.building and kind == "stop":
                b.rally = None
        places: dict[int, tuple[float, float]] = {}
        vias: dict[str, tuple[int, int] | None] = {}
        if at is not None and kind in ("move", "attack_move", "guard") and target is None and movers:
            starts = [u.orders[-1].at if queue and u.orders and u.orders[-1].at else u.at for u in movers]
            mx, my = sum(p[0] for p in starts) / len(starts), sum(p[1] for p in starts) / len(starts)
            facing = (at[0] - mx, at[1] - my) if math.dist((mx, my), at) > 0.5 else (1.0, 0.0)
            for moves in sorted({u.kind.moves for u in movers}):
                some = [u for u in movers if u.kind.moves == moves]
                places.update(self._assign(some, self.formation(at, len(some), formation, facing, moves)))
                if len(some) >= CROWD and kind != "guard":
                    vias[moves] = (int(at[0]), int(at[1])) if self.walkable(int(at[0]), int(at[1]), moves) else \
                        self._nearest_open(int(at[0]), int(at[1]), moves=moves)
        pace = min(u.kind.speed for u in movers) if together and movers else None
        for u in movers:
            spot = places.get(u.id, at)
            if kind == "stop":
                o = None
            elif kind == "patrol":
                start = u.orders[-1].at if queue and u.orders and u.orders[-1].at else (u.x, u.y)
                o = Order("patrol", points=[start, *(points or [at])])
            elif kind == "hold":
                o = Order("hold", at=(u.x, u.y))
            elif kind == "board":
                o = Order("board", target=target)
            else:
                o = Order(kind, at=spot, target=target, via=vias.get(u.kind.moves), pace=pace)
            if not queue or kind in ("stop", "hold"):
                u.orders.clear()
                u.fighting = None
                u.path, u.goal = [], None
                u.best, u.since = math.inf, self.time
            if o is not None:
                u.orders.append(o)
            u.home = (u.x, u.y)
        return len(movers) + sum(1 for b in group if b.kind.building and kind in ("move", "stop"))

    # ------------------------------------------------------------------- time
    def step(self, dt: float) -> None:
        """Move the world on by ``dt`` seconds."""
        self.time += dt
        if self.fog and self.time - self._looked >= LOOK_EVERY:
            self.look()
        self._near = {}
        for u in self.units:
            if u.alive:
                self._near.setdefault(u.cell, []).append(u)
        for u in list(self.units):
            if u.alive:
                self._run(u, dt)
        self._fly(dt)
        self._spread(dt)
        for u in [u for u in self.units if not u.alive]:
            if u.cargo:                                 # those aboard scramble out, hurt
                self.unload(u, hurt=0.5)
            self.remove(u)
        for team in {u.team for u in self.units}:
            low = self.low_power(team)
            if low and not self._power_was.get(team, False):
                self._event("low power", team=team)
            self._power_was[team] = low

    def _event(self, name: str, **data) -> None:
        if self.on_event is not None:
            self.on_event(name, data)

    def _run(self, u: Unit, dt: float) -> None:
        u.cool = max(0.0, u.cool - dt)
        if u.taken_until and self.time >= u.taken_until:
            self._release(u)
        if u.rank >= 2 and u.hp < u.kind.hp:
            u.heal = getattr(u, "heal", 0.0) + ELITE_HEAL * dt
            if u.heal >= 1:
                u.hp = min(u.kind.hp, u.hp + int(u.heal))
                u.heal -= int(u.heal)
        if self._harm and not u.kind.building:
            burn = self._harm.get(self.tile(*u.cell), 0.0)
            if burn:
                u.burn = getattr(u, "burn", 0.0) + burn * dt
                if u.burn >= 1:
                    self._scorch(u, int(u.burn))
                    u.burn -= int(u.burn)
                    if not u.alive:
                        return
        if u.kind.building:
            self._produce(u, dt)
            if u.kind.charge:                              # a superweapon: charges up
                was = u.charged
                u.charged = min(u.kind.charge, u.charged + dt * (LOW_POWER if self.low_power(u.team) else 1.0))
                if was < u.kind.charge <= u.charged:
                    self._event("charged", unit=u, team=u.team)
            elif u.kind.damage > 0 and not self.low_power(u.team):     # a turret: shoots what comes near
                near = self.enemies_near(u, u.kind.reach)
                if near:
                    self._hit(u, next((e for e in near if not e.kind.building), near[0]))
            return
        if u.kind.heal and self._mend(u, dt):
            return
        if u.kind.hacks and self._hack(u, dt):
            return
        if u.fighting is not None:                     # someone it took on by itself
            f = u.fighting
            gone = not f.alive or u.distance(f) > u.kind.sight + 2
            leash = u.order is None or u.order.kind in ("guard", "hold")
            if gone or (leash and u.order is not None and u.order.kind != "hold"
                        and math.dist(f.at, self._anchor(u)) > CHASE + u.kind.reach):
                u.fighting = None
                u.path, u.goal = [], None
                u.best, u.since = math.inf, self.time
            else:
                self._fight(u, f, dt, chase=not (u.order and u.order.kind == "hold"))
                return
        o = u.order
        if o is None:
            if u.kind.damage > 0:
                self._idle(u, dt)
            return
        if o.kind == "harvest":
            self._harvest(u, o, dt)
            return
        if o.kind == "board":
            c = o.target
            if c is None or not c.alive or c.team != u.team or len(c.cargo) >= c.kind.holds:
                self._done(u)
            elif u.distance(c) <= 1.4:
                self.board(u, c)
            else:
                self._go(u, c.at, dt, near=1.0)
            return
        if o.kind == "unload":
            if o.at is None or self._go(u, o.at, dt, via=o.via):
                self.unload(u)
                self._done(u)
            return
        if o.kind == "move":
            if self._go(u, o.at, dt, via=o.via, pace=o.pace):
                self._done(u)
        elif o.kind == "attack":
            if o.target is None or not o.target.alive or o.target.team == u.team:
                self._done(u)
            else:
                self._fight(u, o.target, dt)
        elif o.kind == "attack_move":
            if not self._engage(u):
                if self._go(u, o.at, dt, via=o.via, pace=o.pace):
                    self._done(u)
        elif o.kind == "patrol":
            if not self._engage(u):
                if self._go(u, o.points[o.step], dt):
                    o.step = (o.step + 1) % len(o.points)
                    u.path, u.goal = [], None
                    u.best, u.since = math.inf, self.time
        elif o.kind == "guard":
            spot = o.target.at if o.target is not None and o.target.alive else o.at
            if o.target is not None and not o.target.alive:
                o.target, o.at = None, (u.x, u.y)
                spot = o.at
            if not self._engage(u):
                if spot is not None and math.dist(spot, u.at) > (2.0 if o.target else 0.3):
                    self._go(u, spot, dt, near=1.5 if o.target else 0.1)
        elif o.kind == "hold":
            near = self.enemies_near(u, u.kind.reach)
            if near:
                self._hit(u, near[0])

    def _anchor(self, u: Unit) -> tuple[float, float]:
        o = u.order
        if o is not None and o.kind == "guard":
            return o.target.at if o.target is not None and o.target.alive else (o.at or u.home)
        return u.home

    def _done(self, u: Unit) -> None:
        o = u.orders.pop(0)
        u.path, u.goal = [], None
        u.best, u.since = math.inf, self.time
        u.home = o.at if o.kind == "move" and o.at and self.walkable(int(o.at[0]), int(o.at[1]), u.kind.moves) \
            else (u.x, u.y)
        if o.kind == "move":
            self._event("arrived", unit=u, at=o.at)

    def _idle(self, u: Unit, dt: float) -> None:
        """An idle unit takes on enemies who come near, then goes back to where it stood."""
        if self._engage(u):
            return
        if math.dist(u.home, u.at) > 0.6:
            self._go(u, u.home, dt)

    def _engage(self, u: Unit) -> bool:
        """Take on the nearest enemy in sight; True if there was one."""
        near = self.enemies_near(u, u.kind.sight)
        if not near:
            return False
        target = next((e for e in near if not e.kind.building), near[0])
        if u.order is None or u.order.kind in ("guard",):
            if math.dist(target.at, self._anchor(u)) > CHASE + u.kind.sight:
                return False
        u.fighting = target
        u.path, u.goal = [], None
        u.best, u.since = math.inf, self.time
        return True

    def _fight(self, u: Unit, target: Unit, dt: float, chase: bool = True) -> None:
        if target.team == u.team:                      # taken over: it's ours now
            u.fighting = None
            return
        if u.distance(target) <= u.kind.reach:
            u.path, u.goal = [], None
            self._hit(u, target)
        elif chase:
            self._go(u, target.at, dt, near=u.kind.reach * 0.8)

    def _hit(self, u: Unit, target: Unit) -> None:
        """Strike or shoot at ``target``, if ready."""
        u.facing = math.atan2(target.y - u.y, target.x - u.x)
        if u.cool > 0 or u.kind.damage <= 0:
            return
        u.cool = u.kind.every
        if u.kind.shot_speed > 0:
            self.shots.append(Shot(u, target, u.x, u.y, u.kind.shot_speed, u.damage, u.kind.weapon,
                                   u.kind.splash, u.team))
            self._event("shot", unit=u, target=target)
        else:
            self._land(u, target, u.damage, u.kind.weapon)

    def harm(self, unit: Unit, damage: int, weapon: str = "blade") -> int:
        """How much of ``damage`` from ``weapon`` gets through ``unit``'s armour."""
        share = self.versus.get(weapon, {}).get(unit.kind.armour, 1.0)
        return max(1, round(damage * share)) if share > 0 and damage > 0 else 0

    # ---------------------------------------------------------- medics, hackers and carriers
    def _mend(self, u: Unit, dt: float) -> bool:
        """A medic heals the most hurt of its side's soldiers in reach; idle, it goes to one it
        can see. True if that took its turn."""
        hurt = [v for v in self._near_units(u, u.kind.sight) if v.team == u.team and v is not u and
                self.can_heal(v) and v.hp < v.kind.hp]
        near = [v for v in hurt if u.distance(v) <= u.kind.reach]
        was = u.healing
        u.healing = min(near, key=lambda v: (v.hp / v.kind.hp, v.id)) if near else None
        if u.healing is not None and u.healing is not was:
            self._event("healing", unit=u, target=u.healing)
        if u.healing is not None:
            v = u.healing
            u.mended += u.kind.heal * dt
            if u.mended >= 1:
                v.hp = min(v.kind.hp, v.hp + int(u.mended))
                u.mended -= int(u.mended)
                u.cool = 0.4
            return False
        if u.order is None and hurt:
            v = min(hurt, key=lambda v: (u.distance(v), v.id))
            self._go(u, v.at, dt, near=u.kind.reach * 0.8)
            return True
        return False

    def can_heal(self, v: Unit) -> bool:
        """Whether a medic can heal ``v``: a soldier (no machines, no buildings)."""
        return not v.kind.building and (v.kind.role == "infantry" or v.kind.armour == "none") and v.kind.moves == "land"

    def can_hack(self, target: Unit) -> bool:
        """Whether a hacker can take ``target`` over: a machine (a vehicle, ship, harvester or a
        turret), not a soldier, and not another building."""
        k = target.kind
        if k.building:
            return k.damage > 0 and not k.charge
        return k.role in ("vehicle", "ship", "harvester") or k.armour == "heavy" or k.moves != "land" or k.carry > 0

    def _hack(self, u: Unit, dt: float) -> bool:
        """A hacker works on the machine it was sent to (or, idle, one in reach) and takes it
        over after :data:`HACK_TIME` beside it. True if that took its turn."""
        o = u.order
        target = None
        if o is not None and o.kind == "attack" and o.target is not None and o.target.alive \
                and o.target.team != u.team and self.can_hack(o.target):
            target = o.target
        elif o is None or o.kind in ("guard", "hold"):
            near = [v for v in self.enemies_near(u, u.kind.reach) if self.can_hack(v)]
            target = min(near, key=lambda v: (u.distance(v), v.id)) if near else None
        if target is None:
            u.hacking, u.hacked = None, 0.0
            return False
        if u.distance(target) > u.kind.reach + (max(target.kind.size) / 2 if target.kind.building else 0):
            u.hacking, u.hacked = None, 0.0
            if o is not None and o.kind == "attack":
                self._go(u, target.at, dt, near=u.kind.reach * 0.8)
                return True
            return False
        if u.hacking is not target:
            u.hacking, u.hacked = target, 0.0
        u.path, u.goal = [], None
        u.hacked += dt
        u.cool = 0.3
        if u.hacked >= HACK_TIME:
            self.take_over(target, u.team, u.kind.hacks, by=u)
            u.hacking, u.hacked = None, 0.0
            if o is not None and o.kind == "attack":
                self._done(u)
        return True

    def take_over(self, target: Unit, team: int, seconds: float, by: Unit | None = None) -> None:
        """``team`` takes ``target`` over for ``seconds`` (0: for good); taken back by its own
        side, it's theirs for good again."""
        old = target.team
        if target.taken_from and team == target.taken_from:
            target.taken_from, target.taken_until = 0, 0.0
        else:
            if not target.taken_from:
                target.taken_from = old
            target.taken_until = self.time + seconds if seconds else 0.0
            if not seconds:
                target.taken_from = 0
        target.team = team
        target.orders.clear()
        target.fighting = None
        target.path, target.goal = [], None
        if target.kind.building:
            target.queue.clear()
        self._event("hacked", unit=target, by=by, team=team, was=old, until=target.taken_until)

    def _release(self, u: Unit) -> None:
        back = u.taken_from
        u.taken_from, u.taken_until = 0, 0.0
        was, u.team = u.team, back
        u.orders.clear()
        u.fighting = None
        u.path, u.goal = [], None
        self._event("released", unit=u, team=back, was=was)

    def can_board(self, u: Unit, carrier: Unit) -> bool:
        """Whether ``u`` can get into ``carrier``: one of its side's soldiers, and there's room."""
        return carrier.alive and carrier.kind.holds > len(carrier.cargo) and u.team == carrier.team \
            and u is not carrier and not u.kind.holds and self.can_heal(u) and not u.kind.carry

    def board(self, u: Unit, carrier: Unit) -> bool:
        """Put ``u`` aboard ``carrier`` now (it leaves the field until it's let out)."""
        if not self.can_board(u, carrier):
            return False
        u.orders.clear()
        u.fighting = None
        u.path, u.goal = [], None
        u.aboard = carrier
        carrier.cargo.append(u)
        self.remove(u)
        self._event("boarded", unit=u, carrier=carrier)
        return True

    def unload(self, carrier: Unit, hurt: float = 0.0) -> list[Unit]:
        """Let everyone aboard ``carrier`` out round it (each losing ``hurt`` of its health)."""
        out = []
        spots = self.spots(carrier.at, len(carrier.cargo)) if carrier.cargo else []
        for u, spot in zip(list(carrier.cargo), spots):
            u.x, u.y = spot
            u.aboard = None
            u.hp = max(1, int(u.hp * (1 - hurt)))
            u.home = spot
            self.units.append(u)
            out.append(u)
        carrier.cargo = carrier.cargo[len(out):]
        if out:
            self._event("unloaded", unit=carrier, out=out)
        return out

    def _near_units(self, u: Unit, radius: float) -> list[Unit]:
        return [v for v in self.alive() if v is not u and u.distance(v) <= radius]

    def ready_to_strike(self, u: Unit) -> bool:
        """Whether a superweapon is charged."""
        return u.alive and u.kind.charge > 0 and u.charged >= u.kind.charge

    def strike(self, u: Unit, at: tuple[float, float]) -> list[Unit]:
        """Fire a charged superweapon at ``at``: everything within its ``blast`` (yours too) takes
        its damage through its armour. Returns what was hit; raises if it isn't charged."""
        if not self.ready_to_strike(u):
            raise HearthValueError(f"the {u.kind.name} isn't charged", value=round(u.charged, 1))
        u.charged = 0.0
        hit = [v for v in self.alive() if v is not u and math.dist(v.at, at) <= u.kind.blast + max(v.kind.size) / 2]
        self._event("strike", unit=u, team=u.team, at=at, hit=len(hit))
        for v in hit:
            self._land(u, v, u.kind.damage, u.kind.weapon)
        return hit

    def _scorch(self, u: Unit, damage: int) -> None:
        """The ground burns a unit (no armour helps)."""
        u.hp -= damage
        self._event("burned", unit=u, damage=damage, ground=self.ground(*u.cell).name)
        if u.hp <= 0:
            u.hp = 0
            self._event("died", unit=u, by=None)
            for other in self.units:
                if other.fighting is u:
                    other.fighting = None
                if any(o.kind == "attack" and o.target is u for o in other.orders):
                    other.orders = [o for o in other.orders if not (o.kind == "attack" and o.target is u)]
                    other.path, other.goal = [], None

    def _land(self, u: Unit, target: Unit, damage: int, weapon: str) -> None:
        if not target.alive:
            return
        got = self.harm(target, damage, weapon)
        target.hp -= got
        u.hits += 1
        self._event("hit", unit=u, target=target, damage=got)
        if target.hp <= 0:
            target.hp = 0
            self._event("died", unit=target, by=u)
            if u.team != target.team and not u.kind.building:
                was = u.rank
                u.kills += 1
                if u.rank > was:
                    self._event("promoted", unit=u, rank=u.rank_name)
            for other in self.units:
                if other.fighting is target:
                    other.fighting = None
                if any(o.kind == "attack" and o.target is target for o in other.orders):
                    first = other.order
                    other.orders = [o for o in other.orders if not (o.kind == "attack" and o.target is target)]
                    if other.order is not first:
                        other.path, other.goal = [], None
                        other.home = (other.x, other.y)
        elif u.alive and target.fighting is None and (target.order is None or target.order.kind in ("guard", "patrol")) \
                and not target.kind.building and target.kind.damage > 0 \
                and u.distance(target) <= target.kind.sight and self.sees(target.team, u):
            target.fighting = u                          # hit back

    def _fly(self, dt: float) -> None:
        """Shots move on, and land when they reach what they're after (or where it fell)."""
        for shot in list(self.shots):
            tx, ty = shot.target.at
            dx, dy = tx - shot.x, ty - shot.y
            d = math.hypot(dx, dy)
            pace = shot.speed * dt
            if d > pace:
                shot.x += dx / d * pace
                shot.y += dy / d * pace
                continue
            shot.x, shot.y = tx, ty
            self.shots.remove(shot)
            if shot.target.alive:
                self._land(shot.by, shot.target, shot.damage, shot.weapon)
            if shot.splash > 0:
                for other in self.units:
                    if other.alive and other is not shot.target and other.team != shot.team \
                            and other.distance((tx, ty)) <= shot.splash:
                        self._land(shot.by, other, shot.damage // 2, shot.weapon)

    def _go(self, u: Unit, at: tuple[float, float], dt: float, near: float = 0.15,
            via: tuple[int, int] | None = None, pace: float | None = None) -> bool:
        """Walk towards ``at``; True once there (within ``near``). With ``via``, follow the
        group's flow field there while still far off, then find the way to ``at`` itself."""
        if math.dist(at, u.at) <= near:
            return True
        goal = (int(at[0]), int(at[1]))
        moves = u.kind.moves
        if not self.walkable(*goal, moves):
            open_ = self._nearest_open(*goal, moves=moves)
            if open_ is None:
                return True
            goal = open_
            at = (goal[0] + 0.5, goal[1] + 0.5)
        speed = (pace or u.kind.speed) * dt / self._slow.get(self.tile(*u.cell), 1.0)
        if via is not None and u.goal != goal and math.dist(u.at, (via[0] + 0.5, via[1] + 0.5)) > LEAVE:
            dx, dy = self.flow(via, moves).direction(*u.cell)
            if (dx, dy) != (0, 0):
                self._step_to(u, (u.cell[0] + dx + 0.5, u.cell[1] + dy + 0.5), speed, snap=False)
                return False
        left = math.dist(at, u.at)
        if left < u.best - 0.05:
            u.best, u.since = left, self.time
        elif left < 1.5 and 2.0 < self.time - u.since < 5.0:
            return True                                   # near enough, and the way's crowded: done
        elif self.time - u.since >= 5.0:
            u.best, u.since = left, self.time             # (and then, now and then, try again)
        if u.goal != goal or (not u.path and u.cell != goal):
            route = astar(self.grid_for(moves), u.cell, goal, limit=4000) if self.walkable(*u.cell, moves) else [goal]
            u.goal = goal
            u.path = (route or [goal])[1:]
        target = (u.path[0][0] + 0.5, u.path[0][1] + 0.5) if u.path else at
        if self._step_to(u, target, speed) and u.path:
            u.path.pop(0)
        return not u.path and math.dist(at, u.at) <= near

    def _step_to(self, u: Unit, target: tuple[float, float], pace: float, snap: bool = True) -> bool:
        """Move ``pace`` towards ``target``, steering round anyone standing in the way; True if
        it got there."""
        dx, dy = target[0] - u.x, target[1] - u.y
        d = math.hypot(dx, dy)
        if d < 1e-9:
            return True
        ux, uy = dx / d, dy / d
        if d <= pace:
            if snap:
                u.x, u.y = target
                return True
            steer = None
        else:
            steer = self._avoid(u, ux, uy)
        if steer is not None:
            ux, uy = steer
        step = min(pace, d) if steer is None else pace
        nx, ny = u.x + ux * step, u.y + uy * step
        if not self.walkable(int(nx), int(ny), u.kind.moves):
            nx, ny = u.x + dx / d * min(pace, d), u.y + dy / d * min(pace, d)
            if not self.walkable(int(nx), int(ny), u.kind.moves) and self.walkable(*u.cell, u.kind.moves):
                return False                               # (never onto ground it can't be on)
        u.x, u.y = nx, ny
        u.facing = math.atan2(uy, ux)
        return d <= pace and steer is None

    def _avoid(self, u: Unit, ux: float, uy: float) -> tuple[float, float] | None:
        """A way round a unit standing just ahead (one that isn't going anywhere), or None."""
        cx, cy = u.cell
        for oy in (-1, 0, 1):
            for ox in (-1, 0, 1):
                for v in self._near.get((cx + ox, cy + oy), ()):
                    if v is u or not v.alive or (v.order is not None and v.order.kind not in ("hold", "guard")
                                                 and v.fighting is None and not v.kind.building):
                        continue
                    if v.team == u.team and v.order is None and v.fighting is None and not v.kind.building:
                        continue                                  # a friend with nothing to do gives way
                    rx, ry = v.x - u.x, v.y - u.y
                    ahead = rx * ux + ry * uy
                    across = ux * ry - uy * rx
                    if 0 < ahead < 0.95 and abs(across) < 0.6:
                        side = -1.0 if across > 0 else 1.0       # away from it
                        sx, sy = ux - uy * side * 1.1, uy + ux * side * 1.1
                        n = math.hypot(sx, sy)
                        return (sx / n, sy / n)
        return None

    def _spread(self, dt: float) -> None:
        """Units that stand on top of each other step a little apart."""
        movers = [u for u in self.units if u.alive and not u.kind.building]
        cells: dict[tuple[int, int], list[Unit]] = {}
        for u in movers:
            cells.setdefault(u.cell, []).append(u)
        for u in movers:
            cx, cy = u.cell
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for v in cells.get((cx + dx, cy + dy), ()):
                        if v.id <= u.id:
                            continue
                        d = math.hypot(v.x - u.x, v.y - u.y)
                        if d >= 0.7:
                            continue
                        if d < 1e-6:
                            a = (u.id * 2.399) % (2 * math.pi)
                            ux, uy, d = math.cos(a), math.sin(a), 1e-6
                        else:
                            ux, uy = (v.x - u.x) / d, (v.y - u.y) / d
                        push = min(0.35, (0.7 - d)) * 0.5 * min(1.0, dt * 8)
                        pair = ((u, -1), (v, 1))
                        if u.team == v.team and self._going(u) != self._going(v):
                            pair = tuple(p for p in pair if not self._going(p[0]))   # the idle one gives way
                            push *= 2
                        for w, sign in pair:
                            nx, ny = w.x + sign * ux * push, w.y + sign * uy * push
                            if self.walkable(int(nx), int(ny), w.kind.moves):
                                w.x, w.y = nx, ny

    @staticmethod
    def _going(u: Unit) -> bool:
        """Is it on its way somewhere (not standing, holding or fighting)?"""
        return u.fighting is None and u.order is not None and u.order.kind in ("move", "attack_move", "patrol")


class Selection:
    """The units a player has chosen, and their control groups.

    :param field: the field they're on
    :param team: the player's team (only its units can be chosen with a box)
    """

    def __init__(self, field: Field, team: int = 1):
        self.field = field
        self.team = team
        self.ids: list[int] = []
        self.groups: dict[str, list[int]] = {}
        self._last_recall: tuple[str, float] | None = None

    @property
    def units(self) -> list[Unit]:
        """The chosen units still alive, in the order chosen."""
        out = [self.field.by_id(i) for i in self.ids]
        alive = [u for u in out if u is not None]
        self.ids = [u.id for u in alive]
        return alive

    @property
    def ours(self) -> list[Unit]:
        """The chosen units the player can give orders to."""
        return [u for u in self.units if u.team == self.team]

    def __len__(self) -> int:
        return len(self.units)

    def __contains__(self, unit: Unit) -> bool:
        return unit.id in self.ids

    def set(self, units: Iterable[Unit]) -> None:
        self.ids = []
        self.add(units)

    def add(self, units: Iterable[Unit]) -> None:
        for u in units:
            if u.alive and u.id not in self.ids:
                self.ids.append(u.id)

    def toggle(self, unit: Unit) -> None:
        if unit.id in self.ids:
            self.ids.remove(unit.id)
        else:
            self.add([unit])

    def clear(self) -> None:
        self.ids = []

    def click(self, x: float, y: float, add: bool = False) -> Unit | None:
        """Choose the unit at a point (any team, to look at it); with ``add``, add or take it
        away. Nothing there clears the choice unless adding."""
        u = self.field.unit_at(x, y)
        if u is None:
            if not add:
                self.clear()
            return None
        if add:
            if u.team == self.team and all(v.team == self.team for v in self.units):
                self.toggle(u)
        else:
            self.set([u])
        return u

    def box(self, x0: float, y0: float, x1: float, y1: float, add: bool = False) -> list[Unit]:
        """Choose the player's units in a box. Units that move win over buildings: a box over
        both takes only the units."""
        found = self.field.in_box(x0, y0, x1, y1, self.team)
        movers = [u for u in found if not u.kind.building]
        found = movers or found
        if add and all(v.team == self.team for v in self.units):
            self.add(found)
        else:
            self.set(found)
        return found

    def same_kind(self, unit: Unit, within: tuple[float, float, float, float] | None = None) -> list[Unit]:
        """Choose every one of the player's units of ``unit``'s kind (inside ``within``, a box
        such as what's on screen, if given)."""
        same = [u for u in self.field.alive(self.team) if u.kind is unit.kind]
        if within is not None:
            x0, y0, x1, y1 = within
            same = [u for u in same if x0 <= u.x <= x1 and y0 <= u.y <= y1]
        self.set(same)
        return same

    def assign(self, group: str) -> int:
        """Make the chosen units of the player's control group ``group`` ("1" to "9")."""
        if group not in GROUPS:
            raise HearthValueError("control groups are 1 to 9", value=group)
        self.groups[group] = [u.id for u in self.ours]
        return len(self.groups[group])

    def recall(self, group: str, now: float | None = None, twice: float = 0.4) -> bool:
        """Choose control group ``group``; True when it's recalled twice within ``twice`` seconds
        (to look at it)."""
        ids = [i for i in self.groups.get(group, []) if self.field.by_id(i) is not None]
        self.groups[group] = ids
        if not ids:
            return False
        self.ids = list(ids)
        again = (now is not None and self._last_recall is not None and self._last_recall[0] == group
                 and now - self._last_recall[1] <= twice)
        self._last_recall = (group, now) if now is not None else None
        return again

    def middle(self) -> tuple[float, float] | None:
        units = self.units
        if not units:
            return None
        return (sum(u.x for u in units) / len(units), sum(u.y for u in units) / len(units))


SKIRMISH = [
    "####################################################################################",
    "#.......................................~~~~....****&&&............................#",
    "#.......TTTTT.............................~~~~..****&&&............................#",
    "#.....TTTTTTTTT..............,,,............~~~~****&&&.TTTTT......................#",
    "#.....TTTTTTTTT.............,,,,,............~~~~......TTTTTTT.....................#",
    "#.....TTTTTTTTT...#####......,,,.............~~~~......TTTTTTT.....................#",
    "#.......TTTTT....#######.....................~~~~......TTTTTTT..#####..............#",
    "#.................#####.....................~~~~........TTTTT..#######.............#",
    "#..........................................~~~~................#######.............#",
    "#.........................................~~~~.................#######.............#",
    "#....==========================================================================....#",
    "#....=...................................~~~~.................................=....#",
    "#....=...................................~~~~..........,,,....................=....#",
    "#....=...................................~~~~.........,,,,,...................=....#",
    "#....=...................................~~~~..........,,,....................=....#",
    "#....=...................................~~~~.................................=....#",
    "#....=...................................~~~~...............TTTTT.............=....#",
    "#....=...................................~~~~..............TTTTTTT............=....#",
    "#....=................TTTTT.............~~~~...............TTTTTTT.....,,,,,..=....#",
    "#....=...............TTTTTTT..........~~~~.................TTTTTTT....,,,,,,,.=....#",
    "#....=..,,,,,........TTTTTTT........~~~~....................TTTTT.....,,,,,,,.=....#",
    "#....=.,,,,,,,.......TTTTTTT......~~~~................................,,,,,,,.=....#",
    "#....=.,,,,,,,........TTTTT.....~~~~...............TTT.................,,,,,..=....#",
    "#....=.,,,,,,,................~~~~##..............TTTTT.......................=....#",
    "#....=..,,,,,...............~~~~###...............TTTTT.......................=....#",
    "#....=...........###........~~~~..................TTTTT.......................=....#",
    "#....=..........#####.......~~~~...................TTT........................=....#",
    "#....=...........###........~~~~..............................................=....#",
    "#....=........................~~~~............................................=....#",
    "#....==========================================================================....#",
    "#.......*********.................~~~~..........................*************......#",
    "#.......*********...................~~~~........................*************......#",
    "#.......*********....................~~~~.......#####...............TTTTT..........#",
    "#...........TTTTT............TTT......~~~~.....#######............TTTTTTTTT........#",
    "#.........TTTTTTTTT.........TTTTT......~~~~.....#####.............TTTTTTTTT........#",
    "#.........TTTTTTTTT..........TTT.......~~~~.......................TTTTTTTTT........#",
    "#.........TTTTTTTTT....................~~~~.........................TTTTT..........#",
    "#...........TTTTT......................~~~~........................................#",
    "#......................................~~~~........................................#",
    "####################################################################################",
]


_OCTANTS = ((1, 0, 0, 1), (0, 1, 1, 0), (0, -1, 1, 0), (-1, 0, 0, 1),
            (-1, 0, 0, -1), (0, -1, -1, 0), (0, 1, -1, 0), (1, 0, 0, -1))


def _shadowcast(rows: Sequence[str], x: int, y: int, radius: float, width: int, height: int,
                opaque=OPAQUE) -> set[tuple[int, int]]:
    """What's seen from ``(x, y)`` within ``radius``, by recursive shadow-casting in floating point:
    quicker than :func:`hearthglyph.term.fov.fov` (exact fractions, and symmetric), and close
    enough for fog of war. Opaque tiles are seen themselves and hide what's behind them."""
    seen = {(x, y)}
    reach = radius * (radius + 1)
    r = int(radius)

    def cast(row: int, start: float, end: float, xx: int, xy: int, yx: int, yy: int) -> None:
        if start < end:
            return
        for j in range(row, r + 1):
            blocked = False
            new_start = start
            dy = -j
            for dx in range(-j, 1):
                left, right = (dx - 0.5) / (dy + 0.5), (dx + 0.5) / (dy - 0.5)
                if start < right:
                    continue
                if end > left:
                    break
                cx, cy = x + dx * xx + dy * xy, y + dx * yx + dy * yy
                inside = 0 <= cx < width and 0 <= cy < height
                if inside and dx * dx + dy * dy <= reach:
                    seen.add((cx, cy))
                wall = not inside or rows[cy][cx] in opaque
                if blocked:
                    if wall:
                        new_start = right
                        continue
                    blocked = False
                    start = new_start
                elif wall and j < r:
                    blocked = True
                    cast(j + 1, start, left, xx, xy, yx, yy)
                    new_start = right
            if blocked:
                break

    for xx, xy, yx, yy in _OCTANTS:
        cast(1, 1.0, 0.0, xx, xy, yx, yy)
    return seen


@dataclass(frozen=True)
class Placed:
    """Something on a :class:`BattleMap` at the start: a unit in tile ``(x, y)``, or a building
    with its top left there; ``rally`` is where a building sends what it makes, and ``tag`` a
    name a mission knows it by."""
    kind: str
    team: int
    x: int
    y: int
    rally: tuple[float, float] | None = None
    tag: str = ""

    def to_data(self) -> dict:
        data = {"kind": self.kind, "team": self.team, "at": [self.x, self.y]}
        if self.rally is not None:
            data["rally"] = list(self.rally)
        if self.tag:
            data["tag"] = self.tag
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Placed":
        try:
            rally = data.get("rally")
            return cls(str(data["kind"]), int(data["team"]), int(data["at"][0]), int(data["at"][1]),
                       (float(rally[0]), float(rally[1])) if rally else None, str(data.get("tag", "")))
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise CorruptSaveError(f"something placed on the map doesn't make sense: {data!r}") from e


@dataclass
class BattleMap:
    """A map to fight on, as data: its tiles (see :data:`TILES`), what each side has at the start,
    and each side's money. :meth:`field` makes a :class:`Field` from it; :meth:`problems` says
    what would spoil a game on it; :meth:`mirrored` copies one side's half onto the other's.

    :param rows: one string a row; ragged rows are filled out with rock
    :param things: what's on it at the start, in the order it's put down
    :param money: each side's at the start (a side with things but no money here gets 0)
    """
    rows: list[str]
    things: list[Placed] = _field(default_factory=list)
    money: dict[int, int] = _field(default_factory=dict)
    title: str = ""
    about: str = ""

    def __post_init__(self):
        if not self.rows or not any(self.rows):
            raise HearthValueError("a map needs at least one row")
        width = max(len(r) for r in self.rows)
        self.rows = [r.ljust(width, "#") for r in self.rows]
        if any(c.isspace() for r in self.rows for c in r):
            raise HearthValueError("a map's tiles can't be spaces")

    @property
    def width(self) -> int:
        return len(self.rows[0])

    @property
    def height(self) -> int:
        return len(self.rows)

    @property
    def teams(self) -> list[int]:
        return sorted({t.team for t in self.things} | set(self.money))

    def field(self, kinds: dict[str, UnitKind] | None = None, versus: dict | None = None, seed: int = 1,
              on_event: Callable[[str, dict], None] | None = None, fog: bool = True,
              terrain: dict[str, Terrain] | None = None, resources: dict[str, Resource] | None = None) -> Field:
        """A field to play on: everything put down in order (a refinery's harvester comes with
        it, as when one's built), rally points set, and the money given."""
        f = Field(self.rows, kinds=kinds, seed=seed, on_event=on_event, fog=fog, versus=versus, terrain=terrain,
                  resources=resources)
        for team in self.teams:
            f.money[team] = self.money.get(team, 0)
        for t in self.things:
            u = f.add(t.kind, t.team, t.x, t.y)
            if u.kind.building and u.kind.gives:
                f._give(u)
            if t.rally is not None:
                u.rally = t.rally
            u.tag = t.tag
        return f

    def cells(self, thing: Placed, kinds: dict[str, UnitKind] | None = None) -> list[tuple[int, int]]:
        """The tiles a thing stands on."""
        k = (kinds or KINDS).get(thing.kind)
        w, h = k.size if k is not None and k.building else (1, 1)
        return [(thing.x + i, thing.y + j) for j in range(h) for i in range(w)]

    def at(self, x: int, y: int, kinds: dict[str, UnitKind] | None = None) -> Placed | None:
        """What's standing on tile ``(x, y)``, if anything."""
        for t in reversed(self.things):
            if (x, y) in self.cells(t, kinds):
                return t
        return None

    def problems(self, kinds: dict[str, UnitKind] | None = None,
                 terrain: dict[str, Terrain] | None = None) -> list[str]:
        """What would spoil a game here, in words ([] if nothing): ground or things the rules don't
        know, things off the map, on ground they can't stand on, or on top of each other; fewer than
        two sides; a side with no buildings; sides that can't reach each other; no ore."""
        kinds, terrain = kinds or KINDS, terrain or TERRAINS
        walls = {k for k, t in terrain.items() if not t.walk}
        wet = {k for k, t in terrain.items() if t.liquid == "water"}
        out, taken = [], {}
        odd = sorted({c for r in self.rows for c in r} - set(terrain))
        if odd:
            return [f"the rules have no ground {''.join(odd)}"]
        for t in self.things:
            k = kinds.get(t.kind)
            if k is None:
                out.append(f"the rules have no {t.kind}")
                continue
            for x, y in self.cells(t, kinds):
                if not (0 <= x < self.width and 0 <= y < self.height):
                    out.append(f"side {t.team}'s {t.kind} at {t.x},{t.y} is off the map")
                    break
                ground = terrain[self.rows[y][x]]
                stands = {"land": ground.walk, "water": ground.key in wet, "both": ground.walk or ground.key in wet}
                if not stands[k.moves] or (k.building and not ground.build):
                    out.append(f"side {t.team}'s {t.kind} at {t.x},{t.y} is on {ground.name}")
                    break
                if (x, y) in taken:
                    out.append(f"side {t.team}'s {t.kind} at {t.x},{t.y} is on top of a {taken[x, y].kind}")
                    break
            else:
                if k.building:
                    for c in self.cells(t, kinds):
                        taken[c] = t
                    if k.shore and not self._by_water(t, kinds, wet):
                        out.append(f"side {t.team}'s {t.kind} at {t.x},{t.y} must stand by water")
        teams = self.teams
        if len(teams) < 2:
            out.append("it needs two sides at least")
        homes = {}
        for team in teams:
            own = [t for t in self.things if t.team == team and t.kind in kinds]
            if not any(kinds[t.kind].building for t in own):
                out.append(f"side {team} has no buildings")
            homes[team] = own
        reach = self._reach(taken, walls)
        regions = {team: {reach.get(c) for t in own for c in self._around(t, kinds)} - {None}
                   for team, own in homes.items() if own}
        sailing = any(k.moves != "land" for k in kinds.values())
        by_sea = self._reach(taken, walls - wet) if sailing else {}
        seas = {team: {by_sea.get(c) for t in own for c in self._around(t, kinds)} - {None}
                for team, own in homes.items() if own}
        sides = list(regions)
        for i, a in enumerate(sides):
            for b in sides[i + 1:]:
                if regions[a] and regions[b] and not regions[a] & regions[b] and not seas[a] & seas[b]:
                    out.append(f"sides {a} and {b} can't reach each other")
        if not any(terrain[c].yields for r in self.rows for c in set(r) if c in terrain):
            out.append("there's nothing to harvest")
        return out

    def _by_water(self, t: Placed, kinds: dict, wet: set) -> bool:
        cells = set(self.cells(t, kinds))
        return any(0 <= x < self.width and 0 <= y < self.height and self.rows[y][x] in wet
                   for x, y in self._around(t, kinds) if (x, y) not in cells)

    def _around(self, t: Placed, kinds: dict) -> list[tuple[int, int]]:
        cells = self.cells(t, kinds)
        if not kinds[t.kind].building:
            return cells
        near = {(x + dx, y + dy) for x, y in cells for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
        return sorted(near - set(cells))

    def _reach(self, taken: dict, walls=WALLS) -> dict[tuple[int, int], int]:
        """Each open tile's region: tiles reachable from each other share a number."""
        region, n = {}, 0
        for y in range(self.height):
            for x in range(self.width):
                if (x, y) in region or self.rows[y][x] in walls or (x, y) in taken:
                    continue
                n += 1
                todo = [(x, y)]
                region[x, y] = n
                while todo:
                    cx, cy = todo.pop()
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < self.width and 0 <= ny < self.height and (nx, ny) not in region \
                                and self.rows[ny][nx] not in walls and (nx, ny) not in taken:
                            region[nx, ny] = n
                            todo.append((nx, ny))
        return region

    def _kept(self, how: str) -> Callable[[int, int], bool]:
        W, H = self.width, self.height

        def kept(x: int, y: int) -> bool:
            if how == "west":
                return x < (W + 1) // 2
            if how == "east":
                return x >= W // 2
            if how == "north":
                return y < (H + 1) // 2
            if how == "south":
                return y >= H // 2
            if how == "turn":
                return x < W // 2 or (W % 2 == 1 and x == W // 2 and y < (H + 1) // 2)
            return x < (W + 1) // 2 and y < (H + 1) // 2

        return kept

    def copied_side(self, how: str = "west", kinds: dict[str, UnitKind] | None = None) -> int:
        """The side :meth:`mirrored` copies when it isn't told: the one with most of its things in
        the part kept (side 1, or side 2 for east and south, when nobody's there)."""
        if how not in MIRRORS:
            raise HearthValueError(f"mirror {how}? one of {', '.join(MIRRORS)}", value=how)
        kept = self._kept(how)
        inside: dict[int, int] = {}
        for t in self.things:
            inside[t.team] = inside.get(t.team, 0) + sum(1 for c in self.cells(t, kinds) if kept(*c))
        best = max(inside.values(), default=0)
        return min(t for t, n in inside.items() if n == best) if best else (2 if how in ("east", "south") else 1)

    def mirrored(self, kinds: dict[str, UnitKind] | None = None, how: str = "west", team: int | None = None,
                 other: int | None = None) -> "BattleMap":
        """A fair map from part of this one (see :data:`MIRRORS`): ``how`` says which part is kept
        and copied, flipped, over the rest: ``"west"`` (the west half onto the east), ``"east"``,
        ``"north"`` (onto the south), ``"south"``, ``"turn"`` (the west half turned half round onto
        the east, so north and south swap too), or ``"corners"`` (the north-west quarter onto all
        four, for four sides). ``team``'s things and money are copied for ``other`` (for corners,
        for each other side of 1 to 4, clockwise from the north-east); their own are dropped.
        Without a ``team``, it's the side with most of its things in the kept part; ``other`` is
        the other of 1 and 2."""
        if how not in MIRRORS:
            raise HearthValueError(f"mirror {how}? one of {', '.join(MIRRORS)}", value=how)
        W, H = self.width, self.height

        kept = self._kept(how)
        if team is None:
            team = self.copied_side(how, kinds)
        if how == "corners":
            rest = [t for t in (1, 2, 3, 4) if t != team]
            copies = [(rest[0], True, False), (rest[2], True, True), (rest[1], False, True)]
        else:
            copies = [(other if other is not None else (1 if team == 2 else 2),
                       how in ("west", "east", "turn"), how in ("north", "south", "turn"))]

        def source(x: int, y: int) -> tuple[int, int]:
            if kept(x, y):
                return x, y
            if how in ("west", "east"):
                return W - 1 - x, y
            if how in ("north", "south"):
                return x, H - 1 - y
            if how == "turn":
                return W - 1 - x, H - 1 - y
            return (x if x < (W + 1) // 2 else W - 1 - x), (y if y < (H + 1) // 2 else H - 1 - y)
        rows = ["".join(self.rows[sy][sx] for sx, sy in (source(x, y) for x in range(W))) for y in range(H)]
        receivers = {c[0] for c in copies}
        things = [t for t in self.things if t.team not in receivers]
        money = {t: v for t, v in self.money.items() if t not in receivers}
        for side, fx, fy in copies:
            for t in self.things:
                if t.team != team:
                    continue
                cells = self.cells(t, kinds)
                w = max(x for x, _ in cells) - t.x + 1
                h = max(y for _, y in cells) - t.y + 1
                rally = (W - t.rally[0] if fx else t.rally[0], H - t.rally[1] if fy else t.rally[1]) \
                    if t.rally else None
                things.append(Placed(t.kind, side, W - t.x - w if fx else t.x, H - t.y - h if fy else t.y, rally))
            if team in self.money:
                money[side] = self.money[team]
        return BattleMap(rows, things, dict(sorted(money.items())), self.title, self.about)

    def to_data(self) -> dict:
        data = {"rows": list(self.rows), "things": [t.to_data() for t in self.things],
                "money": {str(k): v for k, v in sorted(self.money.items())}}
        if self.title:
            data["title"] = self.title
        if self.about:
            data["about"] = self.about
        return data

    @classmethod
    def from_data(cls, data: dict) -> "BattleMap":
        if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
            raise CorruptSaveError("a map needs its rows")
        try:
            money = {int(k): int(v) for k, v in (data.get("money") or {}).items()}
        except (TypeError, ValueError, AttributeError) as e:
            raise CorruptSaveError("a map's money doesn't make sense") from e
        try:
            return cls([str(r) for r in data["rows"]], [Placed.from_data(t) for t in data.get("things", [])],
                       money, str(data.get("title", "")), str(data.get("about", "")))
        except HearthValueError as e:
            raise CorruptSaveError(f"the map doesn't make sense: {e}") from e


MIRRORS = {"west": "the west half onto the east", "east": "the east half onto the west",
           "north": "the north half onto the south", "south": "the south half onto the north",
           "turn": "the west half turned half round onto the east",
           "corners": "the north-west quarter onto all four corners"}


def load_map(path) -> BattleMap:
    """A :class:`BattleMap` from a JSON file written by :func:`save_map`."""
    return BattleMap.from_data(_read_json(path))


def save_map(path, battle: BattleMap) -> None:
    import json
    from ..term.store import atomic_write
    atomic_write(path, json.dumps(battle.to_data(), indent=1) + "\n")


def _sample() -> BattleMap:
    things = []
    for team, (yard, plant, refinery, barracks, units, rally) in {
            1: ((7, 15), (11, 15), (10, 26), (7, 19), ((13, 17), (14, 17), (15, 17), (13, 19), (14, 19), (15, 18)),
                (16.5, 18.5)),
            2: ((74, 15), (70, 15), (70, 26), (74, 19), ((66, 12), (66, 14), (67, 13), (47, 28), (48, 30), (60, 24)),
                (68.5, 18.5))}.items():
        things += [Placed("yard", team, *yard), Placed("plant", team, *plant), Placed("refinery", team, *refinery),
                   Placed("barracks", team, *barracks, rally=rally)]
        things += [Placed(k, team, x, y) for (x, y), k in
                   zip(units, ("soldier", "soldier", "soldier", "ranger", "ranger", "scout"))]
    return BattleMap(list(SKIRMISH), things, {1: 1500, 2: 1500}, "The river crossing",
                     "Two bases either side of a winding river, with two road bridges, ore by each "
                     "base and more up in the north.")


SKIRMISH_MAP = _sample()


def skirmish(seed: int = 1, on_event: Callable[[str, dict], None] | None = None, fog: bool = True) -> Field:
    """The sample field (:data:`SKIRMISH_MAP`): two bases, each with a yard, a power plant, a
    refinery with its harvester, a barracks and a few units, and 1500 to spend; yours (team 1) on
    the west bank, the other side's (team 2) on the east, across a river with two road bridges.
    Ore lies by each base and up in the north."""
    return SKIRMISH_MAP.field(seed=seed, on_event=on_event, fog=fog)


__all__ = ["HACK_TIME", "BattleMap", "LIQUIDS", "MONEY", "RESOURCES", "Resource", "resources_from_data", "MIRRORS", "TERRAINS", "Terrain", "terrain_from_data", "Placed", "SKIRMISH_MAP", "load_map", "save_map", "ABOUT", "ELITE_HEAL", "RANKS", "RANK_DAMAGE", "ROLES", "TEAM_COLOURS", "about_from_data",
           "ARMOURS", "VERSUS", "Shot", "check_versus", "load_rules", "rules_from_data", "rules_to_data",
           "save_rules", "CHASE", "CROWD", "FORMATIONS", "GROUPS", "KINDS", "LEAVE", "LOOK_EVERY", "OPAQUE", "ORDERS", "SKIRMISH", "SLOW", "TILES", "WALLS", "Field", "Order",
           "Selection", "Unit", "UnitKind", "skirmish"]
