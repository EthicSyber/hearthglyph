"""A turn-based roguelike, built from 0.14's pieces: generated floors, field of view, monsters
with behaviour trees that chase and flee by pathfinding, loot with rarities and affixes, and a
town on top with its people and quests.

The game is a :class:`Run` (all the rules, no drawing: easy to test and to drive from a bot)
shown by a :class:`RogueScene`. A run is made from data: monster :class:`Kind` s, a loot
:class:`~hearthglyph.engine.loot.Forge` and tables, and how deep it goes. Each turn the hero acts
(move, which hits whatever is in the way; wait; pick up; take the stairs; use or wear what
they carry), then every monster with enough energy thinks with its tree and acts.

    hearthglyph delve            # Ember Delve, the game made with this
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import CorruptSaveError, HearthValueError, StorageError
from ..term import Key, Scene, Surface, key_hints
from ..term.fov import Vision
from .generate import Map, caves, rooms
from .loot import Base, Forge, Loot, LootTable, sample_forge, sample_tables, tables_from_data, tables_to_data
from .minds import FAILURE, RUNNING, SUCCESS, Blackboard, Tree, build
from .paths import DijkstraMap, Grid
from ..term.words import translated

FLOOR_CHARS = ".,+<>"
SIGHT = 8


@dataclass(frozen=True)
class Kind:
    """A kind of monster: how it looks and fights, which depths it lives at, and what it
    drops (a loot table's name).

    :param speed: actions a turn on average (2 moves twice; 0.5 every other turn)
    :param brave: flees when its health is below this share (0 never)
    :param pack: how many come together
    """
    key: str
    name: str
    glyph: str
    color: str
    hp: int
    attack: int
    defence: int = 0
    speed: float = 1.0
    sight: int = SIGHT
    depths: tuple[int, int] = (1, 99)
    weight: float = 1.0
    loot: str = ""
    xp: int = 1
    brave: float = 0.0
    pack: int = 1
    boss: bool = False

    def __post_init__(self):
        if not self.key or len(self.glyph) != 1:
            raise HearthValueError("a monster needs a key and a one-character glyph", value=(self.key, self.glyph))
        if self.hp < 1 or self.attack < 0 or self.defence < 0 or self.speed <= 0 or self.sight < 1:
            raise HearthValueError(f"{self.name}: hp ≥ 1, attack and defence ≥ 0, speed above 0, sight ≥ 1")
        if self.depths[0] > self.depths[1] or self.pack < 1 or not 0 <= self.brave < 1 or self.weight < 0:
            raise HearthValueError(f"{self.name}: depths low to high, pack ≥ 1, brave from 0 to under 1, weight ≥ 0")

    def to_data(self) -> dict:
        d = {"key": self.key, "name": self.name, "glyph": self.glyph, "color": self.color, "hp": self.hp,
             "attack": self.attack}
        for k, default in _KIND_DEFAULTS.items():
            v = getattr(self, k)
            if v != default:
                d[k] = list(v) if isinstance(v, tuple) else v
        return d

    @classmethod
    def from_data(cls, d: dict) -> "Kind":
        try:
            kw = {k: d[k] for k in ("key", "name", "glyph", "color", "hp", "attack")}
            for k, default in _KIND_DEFAULTS.items():
                if k in d:
                    kw[k] = tuple(int(x) for x in d[k]) if isinstance(default, tuple) else type(default)(d[k])
            return cls(**kw)
        except (KeyError, TypeError, ValueError) as e:
            raise CorruptSaveError(f"not a monster: {e}") from None


_KIND_DEFAULTS = {"defence": 0, "speed": 1.0, "sight": SIGHT, "depths": (1, 99), "weight": 1.0, "loot": "", "xp": 1,
                  "brave": 0.0, "pack": 1, "boss": False}


#: The sample bestiary (Ember Delve's).
KINDS = (
    Kind("rat", "rat", "r", "#b09070", 4, 2, 0, 1.0, 6, (1, 3), 3.0, "rat", 1, 0.4),
    Kind("bat", "cave bat", "b", "#8a7aa0", 3, 2, 0, 2.0, 7, (1, 4), 2.0, "", 1),
    Kind("slime", "ember slime", "s", "#ff8a4a", 10, 3, 1, 0.5, 5, (1, 5), 2.0, "rat", 2),
    Kind("goblin", "goblin", "g", "#7ab04a", 8, 4, 1, 1.0, 8, (2, 6), 2.0, "chest", 3, 0.3, 3),
    Kind("skeleton", "skeleton", "z", "#e0dcc8", 14, 5, 2, 1.0, 8, (3, 6), 1.5, "chest", 5),
    Kind("wisp", "cinder wisp", "w", "#ffd27a", 9, 6, 0, 1.5, 9, (4, 6), 1.0, "rat", 6, 0.5),
    Kind("warden", "the Cinder Warden", "W", "#ff5a3a", 120, 17, 6, 1.0, 10, (99, 99), 0.0, "boss", 50, 0.0, 1, True),
)

#: The things the hero can wear, by the forge's kinds.
SLOTS = {"weapon": "weapon", "armour": "armour", "trinket": "trinket"}


@dataclass
class Actor:
    """A monster on a floor."""
    kind: Kind
    at: tuple[int, int]
    hp: int
    energy: float = 0.0
    tree: Tree | None = None
    bb: Blackboard = field(default_factory=Blackboard)
    seen: tuple[int, int] | None = None
    awake: bool = False
    depth: int = 1

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def max_hp(self) -> int:
        """Its health when whole: tougher on deeper floors (a third more each floor down)."""
        return self.kind.hp if self.kind.boss else round(self.kind.hp * (1 + 0.35 * (self.depth - 1)))

    @property
    def attack(self) -> int:
        return self.kind.attack + (0 if self.kind.boss else self.depth - 1)

    @property
    def defence(self) -> int:
        return self.kind.defence + (0 if self.kind.boss else (self.depth - 1) // 3)


@dataclass
class Floor:
    """One level of the dungeon (or the town on top, depth 0)."""
    depth: int
    map: Map
    actors: list[Actor] = field(default_factory=list)
    items: dict[tuple[int, int], list[Loot]] = field(default_factory=dict)
    gold: dict[tuple[int, int], int] = field(default_factory=dict)
    up: tuple[int, int] | None = None
    down: tuple[int, int] | None = None
    vision: Vision | None = None
    lit: bool = False
    special: dict[tuple[int, int], str] = field(default_factory=dict)

    def __post_init__(self):
        self.grid = Grid.from_rows(self.map.rows, walls="#")
        if self.vision is None:
            self.vision = Vision(self.map.width, self.map.height)

    def walkable(self, x: int, y: int) -> bool:
        return self.grid.walkable(x, y)

    def actor_at(self, x: int, y: int) -> Actor | None:
        for a in self.actors:
            if a.alive and a.at == (x, y):
                return a
        return None

    def opaque(self, x: int, y: int) -> bool:
        return self.map.at(x, y) == "#"


@dataclass
class Hero:
    """The player: health, what they carry and wear, gold and experience."""
    name: str = "Kindle"
    hp: int = 20
    max_hp: int = 20
    base_attack: int = 3
    base_defence: int = 0
    pack: list[Loot] = field(default_factory=list)
    worn: dict[str, Loot] = field(default_factory=dict)
    gold: int = 0
    xp: int = 0
    level: int = 1
    at: tuple[int, int] = (0, 0)

    def stat(self, name: str) -> int:
        return sum(item.stats.get(name, 0) for item in self.worn.values())

    @property
    def attack(self) -> int:
        return self.base_attack + self.stat("attack") + self.stat("fire") + self.stat("ice") + self.stat("shock")

    @property
    def defence(self) -> int:
        return self.base_defence + self.stat("defence")

    @property
    def sight(self) -> int:
        return SIGHT + min(3, self.stat("light"))

    def next_level(self) -> int:
        """Experience needed for the next level (it starts again from 0 each level)."""
        return 8 * self.level


class Run:
    """A game, from the first step in town to the end.

    :param depth: how many floors below the town (the last holds the boss and the prize)
    :param prize: what the boss guards: carry it back up to the town to win
    :param town: a function ``(run) -> Floor`` making the town (none: you start on floor 1)
    :param on_event: called with ``(name, data)`` for sounds and achievements
    """

    def __init__(self, seed: int = 0, kinds: tuple[Kind, ...] = KINDS, forge: Forge | None = None,
                 tables: dict[str, LootTable] | None = None, depth: int = 6, prize: str = "the Ember Heart",
                 town: "Callable[[Run], Floor] | None" = None, width: int = 60, height: int = 22,
                 on_event: "Callable[[str, Any], None] | None" = None, hero: Hero | None = None):
        if depth < 1:
            raise HearthValueError("a delve goes at least one floor down", value=depth)
        self.seed, self.kinds, self.deepest, self.prize = seed, kinds, depth, prize
        forge = forge or sample_forge()
        if "prize" not in forge.bases:                      # (a copy: the forge given stays as it was)
            forge = Forge(list(forge.bases.values()) + [Base("prize", prize[:1].upper() + prize[1:], "prize", {}, (),
                                                             1, 0, "*")], forge.affixes.values(), forge.rarities)
        self.forge = forge
        self.tables = tables if tables is not None else sample_tables()
        self.width, self.height = width, height
        self.on_event = on_event or (lambda name, data: None)
        self.rng = random.Random(seed)
        self.hero = hero or Hero()
        self.floors: dict[int, Floor] = {}
        self.log: list[str] = []
        self.turn = 0
        self.beaten: dict[str, int] = {}
        self.over: str = ""                # "", "dead", "won"
        self.make_town = town
        self.depth = 0 if town else 1
        self.enter(self.depth, "start")

    # ------------------------------------------------------------------ floors
    @property
    def floor(self) -> Floor:
        return self.floors[self.depth]

    def make_floor(self, depth: int) -> Floor:
        """A new floor: rooms on odd depths, caves on even ones, monsters by depth, things."""
        rng = random.Random(f"{self.seed}:{depth}")
        if depth % 2:
            m = rooms(self.width, self.height, rng.randrange(1 << 30), largest=10, loops=0.15, doors=0.3)
        else:
            m = caves(self.width, self.height, rng.randrange(1 << 30), keep="join")
        m.rows = [r.replace(",", ".") for r in m.rows]
        f = Floor(depth, m, up=m.start, down=m.exit)
        f.special[m.start] = "<"
        last = depth == self.deepest
        if not last:
            f.special[m.exit] = ">"
        far_from_start = DijkstraMap(f.grid, [m.start])
        free = [c for c in f.grid.cells() if far_from_start.at(*c) > 6 and c != m.exit]
        rng.shuffle(free)
        pool = [k for k in self.kinds if k.depths[0] <= depth <= k.depths[1] and k.weight > 0 and not k.boss]
        n = 4 + depth * 3
        while pool and free and n > 0:
            k = rng.choices(pool, [p.weight for p in pool])[0]
            centre = free.pop()
            group = [centre] + [c for c in free if abs(c[0] - centre[0]) + abs(c[1] - centre[1]) <= 3][:k.pack - 1]
            for c in group:
                if c in free:
                    free.remove(c)
                self.spawn(f, k, c)
                n -= 1
        if last:
            boss = next((k for k in self.kinds if k.boss), None)
            if boss is not None:
                beside = [n[:2] for n in f.grid.neighbours(*m.exit)]
                self.spawn(f, boss, beside[0] if beside else m.exit)
            f.items[m.exit] = [self.forge.make("prize", rng)]
        for _ in range(2 + depth // 2):                     # things lying about
            if not free:
                break
            spot = free.pop()
            drops = self.tables["chest"].roll(self.forge, rng, depth) if "chest" in self.tables else None
            if drops is not None:
                if drops.things:
                    f.items.setdefault(spot, []).extend(drops.things)
                if drops.gold:
                    f.gold[spot] = f.gold.get(spot, 0) + drops.gold
        return f

    def spawn(self, f: Floor, kind: Kind, at: tuple[int, int]) -> Actor:
        a = Actor(kind, at, kind.hp, random.Random(f"{at}").random(), depth=max(1, f.depth))
        a.hp = a.max_hp
        a.tree = build(MONSTER_TREE, self.leaves(a), seed=hash(at) & 0xFFFF)
        f.actors.append(a)
        return a

    def enter(self, depth: int, how: str) -> None:
        if depth not in self.floors:
            self.floors[depth] = self.make_town(self) if depth == 0 and self.make_town else self.make_floor(depth)
        self.depth = depth
        f = self.floor
        self.hero.at = (f.down if how == "up" else f.up) or f.map.start or (1, 1)
        if how == "up" and f.down is None:
            self.hero.at = f.up or f.map.start
        self.look()
        if how != "start":
            self.say("You climb back up to the town." if depth == 0 else f"Floor {depth}.")
        self.on_event("floor", depth)

    def look(self) -> None:
        f = self.floor
        if f.lit:
            f.vision.reveal_all()
            f.vision.visible = set(f.grid.cells()) | {(x, y) for y in range(f.map.height) for x in range(f.map.width)}
        else:
            f.vision.look(*self.hero.at, self.hero.sight, f.opaque)

    def say(self, text: str) -> None:
        self.log.append(translated(text))
        del self.log[:-50]

    # --------------------------------------------------------------- the hero
    def act(self, command: str, *args) -> bool:
        """The hero does ``command`` (``move dx dy``, ``wait``, ``get``, ``down``, ``up``,
        ``use i``, ``drop i``); then the monsters take their turns. Returns False if it took no
        time (bumping a wall, nothing to pick up)."""
        if self.over:
            return False
        took = getattr(self, "do_" + command)(*args)
        if took:
            self.turn += 1
            self.monsters()
            self.look()
            self.on_event("turn", self.turn)
        return took

    def do_move(self, dx: int, dy: int) -> bool:
        x, y = self.hero.at[0] + dx, self.hero.at[1] + dy
        f = self.floor
        foe = f.actor_at(x, y)
        if foe is not None:
            self.hit(foe)
            return True
        if not f.walkable(x, y):
            return self.bump(x, y)
        self.hero.at = (x, y)
        here = []
        if (x, y) in f.gold:
            gold = f.gold.pop((x, y))
            self.hero.gold += gold
            here.append(f"{gold} gold")
            self.on_event("gold", gold)
        if f.items.get((x, y)):
            names = [i.name for i in f.items[(x, y)]]
            self.say(f"You see {', '.join(names[:3])}{' and more' if len(names) > 3 else ''} here. (g to pick up)")
        if here:
            self.say(f"You pick up {here[0]}.")
        if f.special.get((x, y)) in ("<", ">"):
            self.say("There are stairs here (" + ("> to go down" if f.special[(x, y)] == ">" else "< to go up") + ").")
        self.stepped((x, y))
        return True

    def bump(self, x: int, y: int) -> bool:
        """Walking into something that isn't a monster or open floor (the town uses this)."""
        return False

    def stepped(self, at: tuple[int, int]) -> None:
        """Called after the hero steps somewhere (the town uses this)."""

    def do_wait(self) -> bool:
        if self.hero.hp < self.hero.max_hp and self.turn % 3 == 0:
            self.hero.hp += 1
        return True

    def do_get(self) -> bool:
        stuff = self.floor.items.get(self.hero.at)
        if not stuff:
            self.say("There's nothing here to pick up.")
            return False
        stacks = stuff[0].base.stack > 1 and any(i.base.key == stuff[0].base.key for i in self.hero.pack)
        if len(self.hero.pack) >= 20 and not stacks:
            self.say("Your pack is full.")
            return False
        thing = stuff.pop(0)
        if not stuff:
            del self.floor.items[self.hero.at]
        pile = next((i for i in self.hero.pack if thing.base.stack > 1 and i.base.key == thing.base.key), None)
        if pile is not None:                                # potions and the like stack up
            pile.count += thing.count
        else:
            self.hero.pack.append(thing)
        self.say(f"You pick up {thing.name}.")
        self.on_event("pickup", thing)
        if thing.base.key == "prize":
            self.say(f"You hold {self.prize}. Now get it back up to the town!")
        return True

    def do_down(self) -> bool:
        if self.floor.special.get(self.hero.at) != ">":
            self.say("There are no stairs down here.")
            return False
        self.enter(self.depth + 1, "down")
        return True

    def do_up(self) -> bool:
        if self.floor.special.get(self.hero.at) != "<":
            self.say("There are no stairs up here.")
            return False
        if self.depth == 1 and not self.make_town:
            if self.carrying_prize():                       # out into the daylight with it: won
                self.win()
                return True
            self.say(f"Not without {self.prize}.")
            return False
        self.enter(self.depth - 1, "up")
        if self.depth == 0 and self.carrying_prize():
            self.win()
        return True

    def carrying_prize(self) -> bool:
        return any(i.base.key == "prize" for i in self.hero.pack)

    def do_use(self, index: int) -> bool:
        """Drink a potion, or wear (or take off) a weapon, armour or trinket."""
        h = self.hero
        if not 0 <= index < len(h.pack):
            return False
        thing = h.pack[index]
        kind = thing.base.kind
        if kind == "potion":
            heal = thing.stats.get("heal", 10)
            h.hp = min(h.max_hp, h.hp + heal)
            thing.count -= 1
            if thing.count <= 0:
                h.pack.pop(index)
            self.say(f"You drink a potion and feel better ({h.hp}/{h.max_hp}).")
            self.on_event("drink", thing)
            return True
        slot = SLOTS.get(kind)
        if slot is None:
            self.say(f"You can't use {thing.name}.")
            return False
        if h.worn.get(slot) is thing:
            del h.worn[slot]
            self.say(f"You take off {thing.name}.")
        else:
            h.worn[slot] = thing
            h.max_hp = 20 + (h.level - 1) * 5 + h.stat("health")
            self.say(f"You {'wield' if slot == 'weapon' else 'put on'} {thing.name}.")
        h.max_hp = 20 + (h.level - 1) * 5 + h.stat("health")
        h.hp = min(h.hp, h.max_hp)
        return True

    def do_drop(self, index: int) -> bool:
        h = self.hero
        if not 0 <= index < len(h.pack):
            return False
        thing = h.pack.pop(index)
        for slot, worn in list(h.worn.items()):
            if worn is thing:
                del h.worn[slot]
        self.floor.items.setdefault(h.at, []).append(thing)
        self.say(f"You drop {thing.name}.")
        return True

    def hit(self, foe: Actor) -> None:
        roll = self.rng.randint(0, 2)
        crit = self.rng.random() * 100 < self.hero.stat("crit")
        damage = max(1, self.hero.attack + roll - foe.defence) * (2 if crit else 1)
        foe.hp -= damage
        foe.awake = True
        foe.seen = self.hero.at
        leech = self.hero.stat("leech")
        if leech:
            self.hero.hp = min(self.hero.max_hp, self.hero.hp + max(1, damage * leech // 20))
        self.on_event("hit", foe)
        if foe.alive:
            self.say(f"You {'strike hard at' if crit else 'hit'} {_the(foe.kind.name)} ({damage}).")
            return
        self.say(f"You beat {_the(foe.kind.name)}.")
        self.beaten[foe.kind.key] = self.beaten.get(foe.kind.key, 0) + 1
        self.on_event("beaten", foe)
        self.gain(foe.kind.xp)
        table = self.tables.get(foe.kind.loot)
        if table is not None:
            drops = table.roll(self.forge, self.rng, self.depth)
            if drops.things:
                self.floor.items.setdefault(foe.at, []).extend(drops.things)
            if drops.gold:
                self.floor.gold[foe.at] = self.floor.gold.get(foe.at, 0) + drops.gold

    def gain(self, xp: int) -> None:
        h = self.hero
        h.xp += xp
        while h.xp >= h.next_level():
            h.xp -= h.next_level()
            h.level += 1
            h.base_attack += 1
            h.base_defence += h.level % 2
            h.max_hp = 20 + (h.level - 1) * 5 + h.stat("health")
            h.hp = h.max_hp
            self.say(f"You feel stronger: level {h.level}.")
            self.on_event("level", h.level)

    def hurt(self, foe: Actor) -> None:
        h = self.hero
        damage = max(0, foe.attack + self.rng.randint(-1, 1) - h.defence)
        if damage == 0:
            self.say(f"{_the(foe.kind.name, True)} misses.")
            return
        h.hp -= damage
        self.say(f"{_the(foe.kind.name, True)} hits you ({damage}).")
        self.on_event("hurt", damage)
        if h.hp <= 0:
            h.hp = 0
            self.over = "dead"
            self.say(f"You fall on floor {self.depth}. (enter to try again)")
            self.on_event("dead", self.depth)

    def win(self) -> None:
        self.over = "won"
        self.say(f"You bring {self.prize} home{'. The hearths burn bright again' if self.make_town else ''}."
                 " (enter to play again)")
        self.on_event("won", self.turn)

    # ---------------------------------------------------------------- monsters
    def monsters(self) -> None:
        f = self.floor
        self.toward = DijkstraMap(f.grid, [self.hero.at])
        self.away = None
        for a in list(f.actors):
            if not a.alive or self.over:
                continue
            a.energy += a.kind.speed
            while a.energy >= 1 and a.alive and not self.over:
                a.energy -= 1
                a.tree.tick(a.bb, 1.0)
        f.actors = [a for a in f.actors if a.alive]

    def sees(self, a: Actor) -> bool:
        x, y = a.at
        hx, hy = self.hero.at
        return (max(abs(x - hx), abs(y - hy)) <= a.kind.sight and self.floor.vision.is_visible(x, y))

    def leaves(self, a: Actor) -> dict:
        def hurt(_):
            return a.kind.brave > 0 and a.hp < a.max_hp * a.kind.brave

        def flee(_):
            if self.away is None:
                self.away = self.toward.flee()
            return RUNNING if self.step(a, self.away.step(*a.at, blocked=self.taken())) else FAILURE

        def sees(_):
            if self.sees(a):
                a.awake, a.seen = True, self.hero.at
                return True
            return False

        def next_to(_):
            return abs(a.at[0] - self.hero.at[0]) + abs(a.at[1] - self.hero.at[1]) == 1

        def hit(_):
            self.hurt(a)
            return SUCCESS

        def chase(_):
            return RUNNING if self.step(a, self.toward.step(*a.at, blocked=self.taken())) else FAILURE

        def remembers(_):
            return a.seen is not None

        def go_seen(_):
            if a.at == a.seen:
                a.seen = None
                return SUCCESS
            way = DijkstraMap(self.floor.grid, [a.seen]).step(*a.at, blocked=self.taken())
            if not self.step(a, way):
                a.seen = None
                return FAILURE
            return RUNNING

        def wander(_):
            if not a.awake and a.kind.speed < 2:
                return SUCCESS                                     # asleep until it sees you
            x, y = a.at
            opts = [(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
            opts = [c for c in opts if self.floor.walkable(*c) and c not in self.taken()]
            if opts:
                self.step(a, self.rng.choice(opts))
            return SUCCESS

        return {"hurt?": hurt, "flee": flee, "sees you?": sees, "next to you?": next_to, "hit": hit,
                "chase": chase, "remembers you?": remembers, "go where seen": go_seen, "wander": wander}

    def taken(self) -> set:
        return {b.at for b in self.floor.actors if b.alive} | {self.hero.at}

    def step(self, a: Actor, to: tuple[int, int] | None) -> bool:
        if to is None or to in self.taken():
            return False
        a.at = to
        return True


def typical_hero(depth: int) -> Hero:
    """A hero as they might be on reaching ``depth``: a level or so per floor, and gear about as
    good as that floor's (for :func:`fight_odds` and the monster editor)."""
    level = max(1, depth + 1)
    h = Hero(level=level, base_attack=3 + level - 1 + 2 * depth + 4, base_defence=level // 2 + depth)
    h.max_hp = h.hp = 20 + (level - 1) * 5
    return h


def fight_odds(kind: Kind, depth: int, hero: Hero | None = None, fights: int = 200, seed: int = 0) -> dict:
    """How a fight with one ``kind`` on floor ``depth`` tends to go, toe to toe: the share the
    hero wins, how many blows it takes, and how much health it costs (an average over
    ``fights``)."""
    rng = random.Random(seed)
    hero = hero or typical_hero(depth)
    won = blows = lost = 0
    for _ in range(fights):
        foe = Actor(kind, (0, 0), 1, depth=max(1, depth))
        hp, foe.hp, n = hero.hp, foe.max_hp, 0
        while hp > 0 and foe.hp > 0 and n < 500:
            n += 1
            foe.hp -= max(1, hero.attack + rng.randint(0, 2) - foe.defence)
            if foe.hp <= 0:
                break
            hits = int(kind.speed) + (1 if rng.random() < kind.speed % 1 else 0)
            for _ in range(hits):
                hp -= max(0, foe.attack + rng.randint(-1, 1) - hero.defence)
        won += hp > 0
        blows += n
        lost += hero.hp - max(0, hp)
    return {"won": won / fights, "blows": blows / fights, "hurt": lost / fights / hero.max_hp}


# ------------------------------------------------------------- games as folders
@dataclass
class RogueGame:
    """A roguelike made of files: ``game.json`` (name, depth, prize, what you start with),
    ``monsters.json`` (the :class:`Kind` s) and ``loot.json`` (the forge's bases, affixes and
    rarities, and the loot tables). :func:`load_game` reads a folder; :meth:`run` starts a game."""
    name: str
    kinds: tuple[Kind, ...]
    forge: Forge
    tables: dict[str, LootTable]
    depth: int = 6
    prize: str = "the Ember Heart"
    start: list = field(default_factory=list)
    story: str = ""

    def run(self, seed: int = 0, rules: "type[Run] | None" = None, **kw) -> Run:
        """A new game from this data. ``rules`` is the :class:`Run` class to play by (a subclass
        with rules of its own); other keywords go to it (``hero=``, ``on_event=``...)."""
        r = (rules or Run)(seed, self.kinds, self.forge, self.tables, self.depth, self.prize, **kw)
        for entry in self.start:                         # ["dagger", "common"] or ["potion", 2]
            key, extra = entry[0], entry[1] if len(entry) > 1 else None
            if isinstance(extra, int):
                r.hero.pack.append(r.forge.make(key, r.rng, count=extra))
            else:
                thing = r.forge.make(key, r.rng, rarity=extra)
                r.hero.pack.append(thing)
                slot = SLOTS.get(thing.base.kind)
                if slot and slot not in r.hero.worn:
                    r.hero.worn[slot] = thing
        return r

    def scene(self, seed: int = 0, back: Any = None, **kw) -> "RogueScene":
        """A :class:`RogueScene` playing this game; keywords go to :meth:`run` for each new game."""
        return RogueScene(lambda s: self.run(s, **kw), seed, self.name, back)


def load_game(folder: Any) -> RogueGame:
    """A :class:`RogueGame` from a folder's ``game.json``, ``monsters.json`` and ``loot.json``.

    :raises StorageError: a file is missing or unreadable
    :raises CorruptSaveError: a file isn't what it should be
    """
    import json
    from pathlib import Path
    base = Path(folder)
    data = {}
    for name in ("game", "monsters", "loot"):
        path = base / f"{name}.json"
        try:
            data[name] = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"{path.name} couldn't be read", cause=e) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't JSON: {e}") from None
    kinds = tuple(Kind.from_data(k) for k in data["monsters"].get("monsters", []))
    if not kinds:
        raise CorruptSaveError("monsters.json has no monsters")
    forge = Forge.from_data(data["loot"])
    tables = tables_from_data(data["loot"].get("tables", {}))
    g = data["game"]
    return RogueGame(g.get("name", base.name), kinds, forge, tables, int(g.get("depth", 6)),
                     g.get("prize", "the Ember Heart"), list(g.get("start", [])), g.get("story", ""))


def save_monsters(path: Any, kinds: "list[Kind] | tuple[Kind, ...]") -> None:
    import json
    from ..term.store import atomic_write
    atomic_write(path, json.dumps({"monsters": [k.to_data() for k in kinds]}, indent=1, ensure_ascii=False) + "\n")


def save_loot(path: Any, forge: Forge, tables: dict[str, LootTable]) -> None:
    """Write a forge and its tables (shared tables by name where one table holds another)."""
    import json
    from ..term.store import atomic_write
    data = forge.to_data()
    data["tables"] = tables_to_data(tables)
    atomic_write(path, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


#: What monsters think with.
MONSTER_TREE = ["selector",
                ["sequence", {"name": "wounded"}, "hurt?", "flee"],
                ["sequence", {"name": "fight", "memory": False}, "sees you?",
                 ["selector", ["sequence", "next to you?", "hit"], "chase"]],
                ["sequence", {"name": "hunt", "memory": False}, "remembers you?", "go where seen"],
                "wander"]


def _the(name: str, capital: bool = False) -> str:
    out = name if name.lower().startswith("the ") else f"the {name}"
    return out[:1].upper() + out[1:] if capital else out


# ------------------------------------------------------------------- the scene
TILES = {"#": ("#", "#5a5068", "#2a2434"), ".": ("·", "#5a5048", "#16121a"), "+": ("+", "#c08a40", "#16121a"),
         '"': (" ", "#4a7a3a", "#2a4a22"), ":": (" ", "#8a7a60", "#5a5040"), ",": (" ", "#9a8a70", "#6a5e4a"),
         "o": ("o", "#5a8ac0", "#6a5e4a")}
MOVES = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1), "h": (-1, 0), "l": (1, 0),
         "k": (0, -1), "j": (0, 1)}


class RogueScene(Scene):
    """Plays a :class:`Run`: arrows (or h j k l) move and fight, ``.`` waits, ``g`` picks up,
    ``>`` and ``<`` take the stairs, ``i`` opens your pack, ``q`` leaves.

    :param make: ``seed -> Run``, used to start again after the end
    """

    def __init__(self, make: "Callable[[int], Run]", seed: int = 0, title: str = "Delve", back: Any = None):
        self.make, self.seed, self.title, self.back = make, seed, title, back
        self.run = make(seed)
        self.pack_open = False
        self.chosen = 0

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k, run = str(ev), self.run
        if run.over:
            if k == "enter":
                self.seed += 1
                self.run = self.make(self.seed)
            elif k in ("q", "escape"):
                self.leave()
            return True
        if self.pack_open:
            return self.pack_key(k)
        if k in MOVES:
            run.act("move", *MOVES[k])
        elif k in (".", "space", "5"):
            run.act("wait")
        elif k in ("g", ","):
            run.act("get")
        elif k == ">":
            run.act("down")
        elif k == "<":
            run.act("up")
        elif k == "i":
            self.pack_open, self.chosen = True, 0
        elif k in ("q", "escape"):
            self.leave()
        else:
            return self.extra_key(k)
        return True

    def extra_key(self, k: str) -> bool:
        """Keys a game adds (the town's)."""
        return False

    def pack_key(self, k: str) -> bool:
        pack = self.run.hero.pack
        if k in ("i", "escape", "q"):
            self.pack_open = False
        elif k in ("up", "down", "k", "j") and pack:
            self.chosen = (self.chosen + (-1 if k in ("up", "k") else 1)) % len(pack)
        elif k == "enter" and pack:
            self.run.act("use", self.chosen)
            self.chosen = min(self.chosen, max(0, len(pack) - 1))
        elif k == "d" and pack:
            self.run.act("drop", self.chosen)
            self.chosen = min(self.chosen, max(0, len(pack) - 1))
        return True

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        elif self.app is not None:
            self.app.quit()

    # -------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        run, f = self.run, self.run.floor
        s.text(0, 0, " " * W, "on #10141c")
        where = "the town" if run.depth == 0 else f"floor {run.depth} of {run.deepest}"
        s.text(1, 0, f"{self.title} · {where} · turn {run.turn}"[:W - 2], "#c8c0b0 on #10141c")
        mw, mh = min(f.map.width, W - 32), min(f.map.height, H - 8)
        hx, hy = run.hero.at
        ox = max(0, min(hx - mw // 2, f.map.width - mw))
        oy = max(0, min(hy - mh // 2, f.map.height - mh))
        vis = f.vision
        for y in range(mh):
            for x in range(mw):
                mx, my = ox + x, oy + y
                state = vis.state(mx, my)
                if state == 0:
                    continue
                ch = f.map.at(mx, my)
                glyph, fg, bg = TILES.get(ch, (ch, "#c8c0b0", "#16121a"))
                if (mx, my) in f.special:
                    glyph, fg = f.special[(mx, my)], "bold #ffffff"
                if state == 2:
                    if (mx, my) in f.gold:
                        glyph, fg = "$", "bold #ffd27a"
                    elif f.items.get((mx, my)):
                        thing = f.items[(mx, my)][-1]
                        glyph, fg = thing.base.glyph, "bold " + thing.rarity.color
                    s.text(1 + x, 1 + y, glyph, f"{fg} on {bg}")
                else:
                    s.text(1 + x, 1 + y, glyph, "#3a3440 on #0e0c12")
        for a in f.actors:
            x, y = a.at[0] - ox, a.at[1] - oy
            if 0 <= x < mw and 0 <= y < mh and vis.is_visible(*a.at):
                s.text(1 + x, 1 + y, a.kind.glyph, f"bold {a.kind.color}")
        self.draw_more(s, ox, oy, mw, mh)
        s.text(1 + hx - ox, 1 + hy - oy, "@", "bold #ffffff")
        self.draw_side(s, W - 30, 1, 29, H - 3)
        for i, line in enumerate(run.log[-(H - mh - 3):]):
            s.text(1, 2 + mh + i, line[:W - 33], "#c8c0b0" if i == len(run.log[-(H - mh - 3):]) - 1 else "#7a7468")
        if self.pack_open:
            self.draw_pack(s, W, H)
        hints = [("arrows", "move"), (".", "wait"), ("g", "get"), ("><", "stairs"), ("i", "pack"), ("q", "quit")]
        if run.over:
            hints = [("enter", "play again"), ("q", "quit")]
        key_hints(s, H - 1, self.hints(hints), 1)

    def hints(self, hints: list) -> list:
        return hints

    def draw_more(self, s: Surface, ox: int, oy: int, mw: int, mh: int) -> None:
        """Draw what a game adds on the map (the town's people)."""

    def draw_side(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        h, run = self.run.hero, self.run
        s.text(x, y, h.name, "bold #ffd27a")
        bar = int(10 * h.hp / max(1, h.max_hp))
        s.text(x, y + 1, f"♥ {'█' * bar}{'░' * (10 - bar)} {h.hp}/{h.max_hp}",
               "#ff6a5a" if h.hp * 3 < h.max_hp else "#c8c0b0")
        s.text(x, y + 2, f"level {h.level} · {h.xp}/{h.next_level()} xp", "#a8a090")
        s.text(x, y + 3, f"attack {h.attack} · defence {h.defence}", "#a8a090")
        s.text(x, y + 4, f"$ {h.gold}", "#ffd27a")
        r = y + 6
        for slot in SLOTS.values():
            item = h.worn.get(slot)
            s.text(x, r, f"{slot:<8}{item.name if item else '—'}"[:width], item.rarity.color if item else "#5a5450")
            r += 1
        if run.carrying_prize():
            s.text(x, r, f"✦ {run.prize}"[:width], "bold #ffa040")
            r += 1
        r += 1
        near = [a for a in run.floor.actors if run.floor.vision.is_visible(*a.at)]
        near.sort(key=lambda a: abs(a.at[0] - h.at[0]) + abs(a.at[1] - h.at[1]))
        for a in near[:max(0, height - (r - y) - 1)]:
            hp = max(0, min(6, int(6 * a.hp / a.max_hp)))
            s.text(x, r, f"{a.kind.glyph} {a.kind.name[:14]:<14} {'■' * hp}{'·' * (6 - hp)}"[:width], a.kind.color)
            r += 1

    def draw_pack(self, s: Surface, W: int, H: int) -> None:
        pack = self.run.hero.pack
        w, h = min(60, W - 4), min(len(pack) + 4, H - 4)
        x0, y0 = (W - w) // 2, 2
        for yy in range(h):
            s.text(x0, y0 + yy, " " * w, "on #1c1824")
        s.text(x0 + 1, y0, "Your pack · enter use or wear · d drop · i close", "bold #ffd27a on #1c1824")
        if not pack:
            s.text(x0 + 2, y0 + 2, "empty", "#7a7468 on #1c1824")
        worn = {id(v) for v in self.run.hero.worn.values()}
        for i, thing in enumerate(pack[:h - 3]):
            on = i == self.chosen
            mark = "›" if on else " "
            tag = " (worn)" if id(thing) in worn else ""
            stats = " ".join(f"{k} {v:+d}" for k, v in thing.stats.items() if k != "heal")
            line = f"{mark} {thing.base.glyph} {thing.name}{tag}  {stats}"
            s.text(x0 + 1, y0 + 2 + i, line[:w - 2], ("bold " if on else "") + thing.rarity.color + " on #1c1824")


__all__ = ["Actor", "Floor", "Hero", "KINDS", "Kind", "MONSTER_TREE", "RogueGame", "RogueScene", "Run", "SLOTS",
           "fight_odds", "load_game", "save_loot", "save_monsters", "typical_hero"]
