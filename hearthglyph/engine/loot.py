"""Loot: tables of what drops, rarities, and random affixes that make each find its own.

- a :class:`Base` is a kind of thing (a sword, a ring, a potion) with its stats;
- a :class:`Rarity` (common … legendary) says how often it turns up, how many affixes it gets
  and how much stronger its numbers are;
- an :class:`Affix` is a prefix or suffix (*Flaming* sword *of the Fox*) with stat ranges, the
  kinds of thing it fits, and the level it starts appearing at;
- a :class:`Forge` puts them together: :meth:`Forge.make` turns a base into a :class:`Loot`,
  a single found thing with its rolled stats and name;
- a :class:`LootTable` says what a chest or a monster drops: weighted entries of bases, gold,
  nothing, or other tables, rolled some number of times, plus things that always drop.

Everything takes a seed or a ``random.Random``, so the same seed always finds the same things.
Luck tilts the rarity roll towards the rare end. Forges and tables read from and write to plain
data, so they can live in a game's files.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..errors import CorruptSaveError, HearthValueError

PREFIX, SUFFIX = "prefix", "suffix"


@dataclass(frozen=True)
class Rarity:
    """How rare something is: ``weight`` among the rarities, ``affixes`` as (fewest, most),
    ``power`` multiplies the base's stats, ``price`` its price; ``level`` is the least level it
    drops at."""
    name: str
    weight: float
    color: str = "#c8c0b0"
    affixes: tuple[int, int] = (0, 0)
    power: float = 1.0
    price: float = 1.0
    level: int = 1

    def __post_init__(self):
        if self.weight < 0 or self.affixes[0] < 0 or self.affixes[1] < self.affixes[0]:
            raise HearthValueError(f"rarity {self.name!r}: weight ≥ 0 and 0 ≤ fewest ≤ most affixes")


#: The usual five, rarest last.
RARITIES = (
    Rarity("common", 60, "#c8c0b0"),
    Rarity("uncommon", 25, "#6ad06a", (1, 1), 1.1, 2.0),
    Rarity("rare", 10, "#5a9aff", (1, 2), 1.25, 5.0, 3),
    Rarity("epic", 4, "#c070ff", (2, 3), 1.45, 12.0, 6),
    Rarity("legendary", 1, "#ffa040", (3, 4), 1.7, 30.0, 10),
)


@dataclass(frozen=True)
class Base:
    """A kind of thing that can drop. ``tags`` say which affixes fit it (``weapon``, ``blade``,
    ``armour``…); ``kind`` is its own tag too. ``stack`` > 1 means it drops in a pile, never with
    affixes or rarity (potions, arrows)."""
    key: str
    name: str
    kind: str
    stats: dict[str, int] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    level: int = 1
    price: int = 0
    glyph: str = "?"
    stack: int = 1

    def fits(self, affix: "Affix") -> bool:
        return not affix.tags or bool(set(affix.tags) & ({self.kind} | set(self.tags)))

    def __hash__(self):
        return hash(self.key)


@dataclass(frozen=True)
class Affix:
    """A prefix or suffix: ``stats`` as ``{"fire": (2, 6)}`` ranges rolled when it's made.
    ``group`` keeps two of a kind off one thing (one element, say); ``weight`` how often it's
    picked; ``level`` the least level it appears at."""
    key: str
    name: str
    kind: str
    stats: dict[str, tuple[int, int]] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    weight: float = 1.0
    level: int = 1
    group: str = ""

    def __post_init__(self):
        if self.kind not in (PREFIX, SUFFIX):
            raise HearthValueError(f"affix {self.key!r} is a prefix or a suffix", value=self.kind)
        for k, (lo, hi) in self.stats.items():
            if lo > hi:
                raise HearthValueError(f"affix {self.key!r}: {k} runs from low to high", value=(lo, hi))

    def __hash__(self):
        return hash(self.key)


@dataclass
class Loot:
    """One thing found: its base, rarity, affixes with their rolled numbers, and how many."""
    base: Base
    rarity: Rarity
    affixes: list[tuple[Affix, dict[str, int]]] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    count: int = 1
    level: int = 1

    @property
    def name(self) -> str:
        """The base named by its first prefix and first suffix (*Keen Sword of the Fox*); the
        rest show in its stats."""
        pre = [a.name for a, _ in self.affixes if a.kind == PREFIX][:1]
        suf = [a.name for a, _ in self.affixes if a.kind == SUFFIX][:1]
        name = " ".join(pre + [self.base.name] + suf)
        return f"{name} ×{self.count}" if self.count > 1 else name

    @property
    def price(self) -> int:
        extra = sum(sum(v for v in rolled.values()) for _, rolled in self.affixes)
        return int(round((self.base.price + extra * 3) * self.rarity.price)) * self.count

    def lines(self) -> list[str]:
        """A description: name, rarity, stats."""
        out = [self.name, f"{self.rarity.name} {self.base.kind} · level {self.level}"]
        out += [f"{k} {'+' if v > 0 else ''}{v}" for k, v in sorted(self.stats.items())]
        if self.price:
            out.append(f"worth {self.price}")
        return out

    def to_data(self) -> dict:
        d: dict[str, Any] = {"base": self.base.key, "rarity": self.rarity.name, "level": self.level}
        if self.affixes:
            d["affixes"] = [[a.key, dict(rolled)] for a, rolled in self.affixes]
        if self.count != 1:
            d["count"] = self.count
        return d


@dataclass
class Gold:
    """An entry of gold: between ``low`` and ``high``, times the level's ``gold`` factor."""
    low: int
    high: int

    def __post_init__(self):
        if not 0 <= self.low <= self.high:
            raise HearthValueError("gold runs from low to high, from 0", value=(self.low, self.high))


@dataclass
class Drops:
    """What a roll gave: the things and the gold."""
    things: list[Loot] = field(default_factory=list)
    gold: int = 0

    def __iter__(self):
        return iter(self.things)

    def __len__(self):
        return len(self.things)


class Forge:
    """Makes :class:`Loot` from bases, affixes and rarities."""

    def __init__(self, bases: Iterable[Base], affixes: Iterable[Affix] = (), rarities: Iterable[Rarity] = RARITIES):
        self.bases = {b.key: b for b in bases}
        self.affixes = {a.key: a for a in affixes}
        self.rarities = list(rarities)
        if not self.rarities:
            raise HearthValueError("a forge needs a rarity")

    def base(self, key: str) -> Base:
        try:
            return self.bases[key]
        except KeyError:
            raise HearthValueError(f"no base {key!r}", hint="known: " + ", ".join(sorted(self.bases))) from None

    def rarity(self, name: str) -> Rarity:
        for r in self.rarities:
            if r.name == name:
                return r
        raise HearthValueError(f"no rarity {name!r}", hint="known: " + ", ".join(r.name for r in self.rarities))

    def chances(self, level: int = 1, luck: float = 0.0) -> dict[str, float]:
        """Each rarity's chance (0..1) at ``level`` with ``luck``: luck 1 doubles the weight of
        the rarity after common, quadruples the next and so on."""
        w = {r.name: r.weight * (1 + max(luck, -0.99)) ** i
             for i, r in enumerate(self.rarities) if level >= r.level}
        total = sum(w.values()) or 1.0
        return {k: v / total for k, v in w.items()}

    def roll_rarity(self, rng: random.Random, level: int = 1, luck: float = 0.0) -> Rarity:
        ch = self.chances(level, luck)
        names = list(ch)
        if not names:
            return self.rarities[0]
        return self.rarity(rng.choices(names, [ch[n] for n in names])[0])

    def make(self, base: "Base | str", rng: "random.Random | int | None" = None, level: int = 1,
             rarity: "Rarity | str | None" = None, luck: float = 0.0, count: int = 1) -> Loot:
        """One thing made from ``base``: a rarity rolled (or given), its affixes picked to fit
        (one per group, prefixes and suffixes balanced), numbers rolled, stats added up."""
        rng = rng if isinstance(rng, random.Random) else random.Random(rng)
        b = self.base(base) if isinstance(base, str) else base
        if b.stack > 1:
            return Loot(b, self.rarities[0], [], dict(b.stats), max(1, count), level)
        r = self.rarity(rarity) if isinstance(rarity, str) else rarity or self.roll_rarity(rng, level, luck)
        n = rng.randint(*r.affixes)
        pool = [a for a in self.affixes.values() if b.fits(a) and a.level <= level]
        chosen: list[Affix] = []
        while len(chosen) < n and pool:
            pre = sum(a.kind == PREFIX for a in chosen)
            suf = len(chosen) - pre
            ok = [a for a in pool if (a.kind == PREFIX and pre < 2) or (a.kind == SUFFIX and suf < 2)]
            if not ok:
                break
            a = rng.choices(ok, [x.weight for x in ok])[0]
            chosen.append(a)
            pool = [x for x in pool if x is not a and not (a.group and x.group == a.group)]
        chosen.sort(key=lambda a: (a.kind != PREFIX, list(self.affixes).index(a.key)))
        stats = {k: max(1, round(v * r.power)) if v > 0 else v for k, v in b.stats.items()}
        rolled = []
        for a in chosen:
            nums = {k: rng.randint(lo, hi) + (level - 1) // 3 * (1 if hi > 0 else 0) for k, (lo, hi) in a.stats.items()}
            rolled.append((a, nums))
            for k, v in nums.items():
                stats[k] = stats.get(k, 0) + v
        return Loot(b, r, rolled, stats, 1, level)

    def load_loot(self, data: dict) -> Loot:
        """A :class:`Loot` back from :meth:`Loot.to_data`."""
        try:
            b = self.base(data["base"])
            r = self.rarity(data.get("rarity", self.rarities[0].name))
            level = int(data.get("level", 1))
            affixes = [(self.affixes[k], {s: int(v) for s, v in nums.items()}) for k, nums in data.get("affixes", [])]
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a saved find: {e}") from None
        stats = {k: max(1, round(v * r.power)) if v > 0 else v for k, v in b.stats.items()}
        if b.stack > 1:
            stats = dict(b.stats)
        for _, nums in affixes:
            for k, v in nums.items():
                stats[k] = stats.get(k, 0) + v
        return Loot(b, r, affixes, stats, int(data.get("count", 1)), level)

    # ------------------------------------------------------------------ data
    def to_data(self) -> dict:
        def base(b: Base) -> dict:
            d = {"key": b.key, "name": b.name, "kind": b.kind}
            for k in ("stats", "tags", "level", "price", "glyph", "stack"):
                v, default = getattr(b, k), getattr(Base("", "", ""), k)
                if v != default:
                    d[k] = list(v) if isinstance(v, tuple) else v
            return d

        def affix(a: Affix) -> dict:
            d = {"key": a.key, "name": a.name, "kind": a.kind, "stats": {k: list(v) for k, v in a.stats.items()}}
            for k in ("tags", "weight", "level", "group"):
                v, default = getattr(a, k), getattr(Affix("", "", PREFIX), k)
                if v != default:
                    d[k] = list(v) if isinstance(v, tuple) else v
            return d
        return {"bases": [base(b) for b in self.bases.values()], "affixes": [affix(a) for a in self.affixes.values()],
                "rarities": [{"name": r.name, "weight": r.weight, "color": r.color, "affixes": list(r.affixes),
                              "power": r.power, "price": r.price, "level": r.level} for r in self.rarities]}

    @classmethod
    def from_data(cls, data: dict) -> "Forge":
        try:
            bases = [Base(d["key"], d["name"], d["kind"], dict(d.get("stats", {})), tuple(d.get("tags", ())),
                          int(d.get("level", 1)), int(d.get("price", 0)), d.get("glyph", "?"), int(d.get("stack", 1)))
                     for d in data["bases"]]
            affixes = [Affix(d["key"], d["name"], d["kind"], {k: (int(v[0]), int(v[1])) for k, v in d["stats"].items()},
                             tuple(d.get("tags", ())), float(d.get("weight", 1)), int(d.get("level", 1)),
                             d.get("group", "")) for d in data.get("affixes", [])]
            rarities = [Rarity(d["name"], float(d["weight"]), d.get("color", "#c8c0b0"), tuple(d.get("affixes", (0, 0))),
                               float(d.get("power", 1)), float(d.get("price", 1)), int(d.get("level", 1)))
                        for d in data["rarities"]] if "rarities" in data else list(RARITIES)
        except (KeyError, TypeError, ValueError, IndexError, HearthValueError) as e:
            raise CorruptSaveError(f"not a forge: {e}") from None
        return cls(bases, affixes, rarities)


@dataclass
class Entry:
    """One line of a :class:`LootTable`: ``thing`` is a base key, a :class:`Gold`, another
    table, or None (nothing). ``count`` is how many (a number or (fewest, most)); ``level`` the
    least level it can drop at."""
    thing: "str | Gold | LootTable | None"
    weight: float = 1.0
    count: "int | tuple[int, int]" = 1
    level: int = 1


class LootTable:
    """What drops: ``rolls`` picks from the weighted ``entries`` (a number, or (fewest, most)),
    plus everything in ``always``. A table may hold other tables (a monster's table can roll on
    a shared "gems" table).

    :param luck: added to the luck it's rolled with (a boss's table is luckier)
    :param gold: multiplies gold by ``1 + gold × (level − 1)``
    """

    def __init__(self, entries: Iterable["Entry | tuple"], rolls: "int | tuple[int, int]" = 1,
                 always: Iterable["Entry | tuple | str"] = (), name: str = "", luck: float = 0.0, gold: float = 0.15):
        self.entries = [_entry(e) for e in entries]
        self.always = [_entry(e) for e in always]
        if not self.entries and not self.always:
            raise HearthValueError("a loot table needs an entry")
        if any(e.weight < 0 for e in self.entries):
            raise HearthValueError("entry weights are 0 or more")
        self.rolls, self.name, self.luck, self.gold = rolls, name, luck, gold

    def roll(self, forge: Forge, rng: "random.Random | int | None" = None, level: int = 1, luck: float = 0.0,
             _depth: int = 0) -> Drops:
        """Roll the table: :class:`Drops` with the things and gold."""
        if _depth > 8:
            raise HearthValueError("loot tables nested more than 8 deep (a table inside itself?)")
        rng = rng if isinstance(rng, random.Random) else random.Random(rng)
        luck += self.luck
        out = Drops()
        picks = list(self.always)
        n = rng.randint(*self.rolls) if isinstance(self.rolls, tuple) else self.rolls
        ok = [e for e in self.entries if e.level <= level and e.weight > 0]
        for _ in range(n):
            if ok:
                picks.append(rng.choices(ok, [e.weight for e in ok])[0])
        for e in picks:
            count = rng.randint(*e.count) if isinstance(e.count, tuple) else e.count
            t = e.thing
            if t is None:
                continue
            if isinstance(t, Gold):
                out.gold += round(rng.randint(t.low, t.high) * (1 + self.gold * (level - 1))) * count
            elif isinstance(t, LootTable):
                for _ in range(count):
                    more = t.roll(forge, rng, level, luck, _depth + 1)
                    out.things += more.things
                    out.gold += more.gold
            else:
                b = forge.base(t)
                if b.stack > 1:
                    out.things.append(forge.make(b, rng, level, count=count))
                else:
                    out.things += [forge.make(b, rng, level, luck=luck) for _ in range(count)]
        return out

    def chances(self, level: int = 1) -> dict[str, float]:
        """Each direct entry's chance per roll (0..1), named by base key, ``gold``, ``nothing``
        or the inner table's name."""
        ok = [e for e in self.entries if e.level <= level and e.weight > 0]
        total = sum(e.weight for e in ok) or 1.0
        out: dict[str, float] = {}
        for e in ok:
            name = ("nothing" if e.thing is None else "gold" if isinstance(e.thing, Gold)
                    else (e.thing.name or "table") if isinstance(e.thing, LootTable) else e.thing)
            out[name] = out.get(name, 0) + e.weight / total
        return out

    def to_data(self) -> dict:
        def thing(t):
            if t is None:
                return None
            if isinstance(t, Gold):
                return {"gold": [t.low, t.high]}
            if isinstance(t, LootTable):
                return {"table": t.to_data()}
            return t

        def entry(e: Entry) -> list:
            return [thing(e.thing), e.weight, list(e.count) if isinstance(e.count, tuple) else e.count, e.level]
        d: dict[str, Any] = {"entries": [entry(e) for e in self.entries]}
        if self.always:
            d["always"] = [entry(e) for e in self.always]
        if self.rolls != 1:
            d["rolls"] = list(self.rolls) if isinstance(self.rolls, tuple) else self.rolls
        for k, default in (("name", ""), ("luck", 0.0), ("gold", 0.15)):
            if getattr(self, k) != default:
                d[k] = getattr(self, k)
        return d

    @classmethod
    def from_data(cls, data: dict, tables: "dict[str, LootTable] | None" = None) -> "LootTable":
        """A table from data; an entry's thing may be ``{"table": {...}}`` or ``{"table": "name"}``
        looked up in ``tables``."""
        tables = tables or {}

        def thing(t):
            if t is None or isinstance(t, str):
                return t
            if "gold" in t:
                return Gold(int(t["gold"][0]), int(t["gold"][1]))
            inner = t["table"]
            if isinstance(inner, str):
                return tables[inner]
            return cls.from_data(inner, tables)

        def entry(e) -> Entry:
            count = e[2] if len(e) > 2 else 1
            return Entry(thing(e[0]), float(e[1]) if len(e) > 1 else 1.0,
                         tuple(count) if isinstance(count, list) else int(count), int(e[3]) if len(e) > 3 else 1)
        try:
            rolls = data.get("rolls", 1)
            return cls([entry(e) for e in data.get("entries", [])], tuple(rolls) if isinstance(rolls, list) else rolls,
                       [entry(e) for e in data.get("always", [])], data.get("name", ""), float(data.get("luck", 0)),
                       float(data.get("gold", 0.15)))
        except (KeyError, TypeError, ValueError, IndexError) as e:
            raise CorruptSaveError(f"not a loot table: {e}") from None


def tables_to_data(tables: dict[str, "LootTable"]) -> dict:
    """Named tables as data; a table inside another that's also named is written by its name
    (``{"table": "gear"}``), so shared tables stay shared."""
    names = {id(t): n for n, t in tables.items()}
    out = {}
    for name, t in tables.items():
        d = t.to_data()
        for e, spec in zip(t.entries, d["entries"]):
            if isinstance(e.thing, LootTable) and id(e.thing) in names and e.thing is not t:
                spec[0] = {"table": names[id(e.thing)]}
        out[name] = d
    return out


def tables_from_data(data: dict) -> dict[str, "LootTable"]:
    """Named tables back from :func:`tables_to_data` (a shared table must come before the tables
    that use it)."""
    tables: dict[str, LootTable] = {}
    for name, spec in data.items():
        try:
            tables[name] = LootTable.from_data(spec, tables)
        except KeyError as e:
            raise CorruptSaveError(f"the {name} table uses a table not named before it: {e}") from None
    return tables


def _entry(e) -> Entry:
    if isinstance(e, Entry):
        return e
    if isinstance(e, (str, Gold, LootTable)) or e is None:
        return Entry(e)
    return Entry(*e)


# ------------------------------------------------------------------ a sample
#: Sample bases: weapons, armour, trinkets and potions.
BASES = (
    Base("sword", "Sword", "weapon", {"attack": 8}, ("blade", "melee"), 1, 40, "/"),
    Base("axe", "Axe", "weapon", {"attack": 11, "speed": -1}, ("melee",), 2, 55, "P"),
    Base("dagger", "Dagger", "weapon", {"attack": 5, "speed": 2}, ("blade", "melee"), 1, 25, "-"),
    Base("bow", "Bow", "weapon", {"attack": 7}, ("ranged",), 2, 50, "}"),
    Base("staff", "Staff", "weapon", {"attack": 3, "magic": 6}, ("magic",), 1, 45, "|"),
    Base("cap", "Leather Cap", "armour", {"defence": 2}, ("head",), 1, 15, "^"),
    Base("mail", "Chain Mail", "armour", {"defence": 7, "speed": -1}, ("body",), 3, 80, "["),
    Base("cloak", "Cloak", "armour", {"defence": 3}, ("body",), 1, 30, "("),
    Base("ring", "Ring", "trinket", {}, ("finger",), 2, 60, "="),
    Base("amulet", "Amulet", "trinket", {"magic": 1}, ("neck",), 3, 90, '"'),
    Base("potion", "Healing Potion", "potion", {"heal": 25}, (), 1, 12, "!", stack=5),
    Base("arrows", "Arrows", "ammo", {}, (), 1, 1, "{", stack=20),
)

#: Sample affixes.
AFFIXES = (
    Affix("flaming", "Flaming", PREFIX, {"fire": (2, 6)}, ("weapon",), 1.0, 1, "element"),
    Affix("frozen", "Frozen", PREFIX, {"ice": (2, 6)}, ("weapon",), 1.0, 1, "element"),
    Affix("crackling", "Crackling", PREFIX, {"shock": (1, 9)}, ("weapon",), 0.8, 3, "element"),
    Affix("keen", "Keen", PREFIX, {"crit": (3, 8)}, ("blade", "ranged"), 1.0, 1),
    Affix("heavy", "Heavy", PREFIX, {"attack": (2, 5), "speed": (-1, -1)}, ("melee",), 0.8),
    Affix("sturdy", "Sturdy", PREFIX, {"defence": (1, 4)}, ("armour",), 1.2),
    Affix("gleaming", "Gleaming", PREFIX, {"magic": (2, 5)}, ("magic", "trinket", "armour"), 0.9),
    Affix("vampiric", "Vampiric", PREFIX, {"leech": (2, 5)}, ("weapon",), 0.4, 5),
    Affix("fox", "of the Fox", SUFFIX, {"speed": (1, 3)}, (), 1.0),
    Affix("bear", "of the Bear", SUFFIX, {"health": (5, 15)}, (), 1.0),
    Affix("owl", "of the Owl", SUFFIX, {"magic": (1, 4)}, (), 0.9),
    Affix("embers", "of Embers", SUFFIX, {"fire_resist": (5, 20)}, ("armour", "trinket"), 0.8, 1, "resist"),
    Affix("frost", "of the Frost", SUFFIX, {"ice_resist": (5, 20)}, ("armour", "trinket"), 0.8, 1, "resist"),
    Affix("luck", "of Fortune", SUFFIX, {"luck": (1, 3)}, ("trinket",), 0.6, 2),
    Affix("slaying", "of Slaying", SUFFIX, {"attack": (3, 7)}, ("weapon",), 0.5, 4),
    Affix("ages", "of the Ages", SUFFIX, {"health": (10, 25), "defence": (2, 5)}, (), 0.25, 8),
)


def sample_forge() -> Forge:
    """A forge with :data:`BASES`, :data:`AFFIXES` and :data:`RARITIES`."""
    return Forge(BASES, AFFIXES, RARITIES)


def sample_tables() -> dict[str, LootTable]:
    """A few tables to try: ``rat``, ``chest``, ``boss`` (with a shared ``gear`` table)."""
    gear = LootTable([("sword", 3), ("axe", 2), ("dagger", 3), ("bow", 2), ("staff", 2), ("cap", 3), ("mail", 2),
                      ("cloak", 3), ("ring", 1), ("amulet", 1, 1, 3)], name="gear")
    return {
        "gear": gear,
        "rat": LootTable([(None, 6), (Gold(1, 4), 3), ("potion", 1)], name="rat"),
        "chest": LootTable([(gear, 5), (Gold(10, 30), 4), ("potion", 2, (1, 2)), ("arrows", 1, (8, 16))],
                           rolls=(2, 4), name="chest"),
        "boss": LootTable([(gear, 1)], rolls=(2, 3), always=[(Gold(80, 150), 1)], name="boss", luck=1.5),
    }


__all__ = ["AFFIXES", "Affix", "BASES", "Base", "Drops", "Entry", "Forge", "Gold", "Loot", "LootTable", "PREFIX",
           "RARITIES", "Rarity", "SUFFIX", "sample_forge", "sample_tables", "tables_from_data", "tables_to_data"]
