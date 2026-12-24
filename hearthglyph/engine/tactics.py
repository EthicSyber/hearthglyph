"""Grid tactics: units of different jobs taking turns on a board of tiles with height.

A :class:`Board` is rows of ground (:data:`GROUNDS`: grass, road, forest, hills, marsh, sand, a
fort, water, rock) and, if you like, rows of heights ``0``-``9``. A :class:`Battle` puts units on
it, each of a :class:`Job` (:data:`JOBS`: knight, soldier, fighter, archer, mage, cleric, thief,
cavalier and flier) with its own stats, move, jump and reach, and its weapon. The sides take
turns by phases: in a side's phase each of its units may move once and act once (attack, heal or
wait), then face a way; then the next side's phase begins.

    battle = Battle(Board(ROWS, HEIGHTS), [Unit("knight", 1, 2, 5), Unit("fighter", 2, 9, 5)])
    knight = battle.units[0]
    battle.move(knight, (6, 5))
    print(battle.forecast(knight, battle.units[1]))
    battle.attack(knight, battle.units[1])
    battle.end_phase()                      # or battle.play_ai(2) for the computer's side

What makes a fight more than its numbers:

* **height**: a unit can only climb or drop as far as its ``jump``; striking down from higher
  ground hits harder (and from lower, softer), and archers and mages on high ground reach
  further;
* **facing**: each unit faces a way; a strike from the side hits harder and more surely, from
  behind harder still, and isn't answered; a unit struck turns to face whoever struck it;
* **ground**: forests, hills and forts cost more to cross but give cover (harder to hit) and
  armour; a fort heals whoever stands in it each turn; water and rock stop all but fliers;
* **weapons**: swords beat axes, axes beat lances, lances beat swords (:data:`TRIANGLE`); bows
  hit fliers hard; magic goes against resistance, not defence;
* **answering**: a unit struck from the front or side strikes back if it can reach; a much faster
  unit strikes twice.

Every number goes through :meth:`Battle.forecast`, so a screen can show the odds before a
choice. :meth:`Battle.plan` is a computer opponent: for each unit it weighs every tile it could
reach and everyone it could strike from there. Jobs, grounds and battles are plain data
(:func:`jobs_to_data`, :class:`TacticsMap`, :func:`save_tactics`, :func:`load_tactics`).
"""
from __future__ import annotations

import heapq
import json
import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field as _field

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError

Cell = tuple[int, int]
FACINGS = {"n": (0, -1), "e": (1, 0), "s": (0, 1), "w": (-1, 0)}
WEAPONS = ("sword", "lance", "axe", "bow", "tome", "staff")
TRIANGLE = {"sword": "axe", "axe": "lance", "lance": "sword"}   # each beats the one it names
GOALS = ("rout", "leader")


@dataclass(frozen=True)
class Ground:
    """A kind of tile.

    :param cost: move points to step onto it (fliers always pay 1)
    :param cover: taken off the chance to hit whoever stands on it
    :param armour: taken off the damage they take
    :param walk: can units on foot stand on it (fliers can, unless ``wall``)
    :param wall: nothing goes on it, not even fliers
    :param heal: share of full health got back by whoever starts their side's phase on it
    :param look: (foreground, background) colours for a screen
    """
    name: str
    cost: int = 1
    cover: int = 0
    armour: int = 0
    walk: bool = True
    wall: bool = False
    heal: float = 0.0
    look: tuple[str, str] = ("#88aa66", "#4a6a38")


GROUNDS: dict[str, Ground] = {
    ".": Ground("grass", look=("#7ea860", "#46663a")),
    ",": Ground("road", look=("#c8b48c", "#7a6a50")),
    "=": Ground("bridge", look=("#b89060", "#6a4a2a")),
    "T": Ground("forest", 2, cover=20, armour=1, look=("#3e7a3a", "#244a22")),
    "^": Ground("hill", 2, cover=10, armour=1, look=("#a8946a", "#6a5a3e")),
    '"': Ground("marsh", 3, cover=-10, look=("#6a8a6a", "#3a4e3c")),
    "_": Ground("sand", 2, cover=-5, look=("#d8c690", "#8a7a50")),
    "F": Ground("fort", 1, cover=20, armour=2, heal=0.2, look=("#b0a8a0", "#5a5450")),
    "~": Ground("water", walk=False, look=("#5a8ad0", "#24447a")),
    "#": Ground("rock", walk=False, wall=True, look=("#8a8a90", "#3e3e44")),
}


@dataclass(frozen=True)
class Job:
    """What a unit is: its stats, how it moves, and what it fights with.

    :param move: move points a turn
    :param jump: the most height it can climb or drop in one step
    :param reach: (nearest, furthest) tiles it can strike at
    :param heals: strength of its healing (0: it fights instead)
    :param flying: crosses water and any height, pays 1 for any ground, but bows hit it hard
    :param growth: the chance in 100 of each stat going up a point at each level
    """
    name: str
    glyph: str
    hp: int
    atk: int
    defence: int
    magic: int
    res: int
    speed: int
    skill: int
    move: int
    jump: int
    weapon: str
    reach: tuple[int, int] = (1, 1)
    heals: int = 0
    flying: bool = False
    title: str = ""
    about: str = ""
    growth: dict[str, int] = _field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.weapon not in WEAPONS:
            raise HearthValueError(f"a job's weapon must be one of {', '.join(WEAPONS)}", context={"job": self.name})
        if not (0 < self.reach[0] <= self.reach[1]):
            raise HearthValueError("a job's reach is (nearest, furthest), both at least 1", context={"job": self.name})
        if self.hp < 1 or self.move < 0 or self.jump < 0:
            raise HearthValueError("a job needs health, and move and jump of 0 or more", context={"job": self.name})

    @property
    def magical(self) -> bool:
        return self.weapon in ("tome", "staff")


STATS = ("hp", "atk", "defence", "magic", "res", "speed", "skill")

JOBS: dict[str, Job] = {j.name: j for j in (
    Job("knight", "K", 26, 9, 11, 0, 2, 3, 6, 4, 1, "lance", title="Knight",
        about="Heavy armour and a lance: hard to hurt, slow to move, poor at climbing.",
        growth={"hp": 80, "atk": 45, "defence": 60, "res": 15, "speed": 20, "skill": 35}),
    Job("soldier", "S", 22, 8, 7, 0, 3, 6, 7, 5, 2, "lance", title="Soldier",
        about="A lance and a shield: steady, and good against swords.",
        growth={"hp": 75, "atk": 45, "defence": 40, "res": 20, "speed": 35, "skill": 45}),
    Job("fighter", "F", 25, 11, 5, 0, 1, 7, 5, 5, 2, "axe", title="Fighter",
        about="An axe: hits hard, misses more, and good against lances.",
        growth={"hp": 85, "atk": 60, "defence": 30, "res": 10, "speed": 35, "skill": 30}),
    Job("swordsman", "W", 21, 8, 5, 0, 3, 11, 11, 5, 2, "sword", title="Swordsman",
        about="A sword: fast and sure, often striking twice, and good against axes.",
        growth={"hp": 65, "atk": 40, "defence": 25, "res": 25, "speed": 60, "skill": 60}),
    Job("archer", "A", 19, 8, 4, 0, 3, 7, 10, 5, 2, "bow", (2, 3), title="Archer",
        about="A bow, at two or three tiles (further from high ground): deadly to fliers, helpless up close.",
        growth={"hp": 60, "atk": 45, "defence": 25, "res": 20, "speed": 40, "skill": 60}),
    Job("mage", "M", 17, 0, 2, 10, 7, 7, 8, 5, 2, "tome", (1, 2), title="Mage",
        about="Fire from a tome, at one or two tiles, against resistance: it burns through armour.",
        growth={"hp": 55, "magic": 60, "defence": 15, "res": 45, "speed": 40, "skill": 40}),
    Job("cleric", "C", 17, 0, 2, 7, 9, 6, 6, 5, 2, "staff", (1, 1), heals=10, title="Cleric",
        about="A staff that heals a friend beside them; can't fight at all.",
        growth={"hp": 55, "magic": 50, "defence": 15, "res": 55, "speed": 35, "skill": 35}),
    Job("thief", "T", 18, 6, 3, 0, 2, 12, 10, 6, 3, "sword", title="Thief",
        about="Quick and light, climbs anything: weak alone, deadly from behind.",
        growth={"hp": 55, "atk": 35, "defence": 20, "res": 20, "speed": 70, "skill": 55}),
    Job("cavalier", "V", 24, 9, 7, 0, 2, 8, 7, 7, 1, "sword", title="Cavalier",
        about="On horseback: covers ground fast on the flat, but the horse won't climb or take to forest well.",
        growth={"hp": 75, "atk": 45, "defence": 35, "res": 20, "speed": 45, "skill": 40}),
    Job("flier", "P", 19, 7, 4, 0, 7, 10, 9, 7, 9, "lance", flying=True, title="Flier",
        about="On wings: over water, walls of cliff and anything else; arrows bring it down.",
        growth={"hp": 60, "atk": 40, "defence": 20, "res": 50, "speed": 55, "skill": 45}),
)}


# ----------------------------------------------------------------------------------- the board
class Board:
    """Tiles of ground with heights.

    :param rows: one character a tile (keys of ``grounds``); ragged rows are filled with rock
    :param heights: one digit a tile, the same size (missing: all 0)
    """

    def __init__(self, rows: list[str], heights: list[str] | None = None, grounds: dict[str, Ground] | None = None):
        if not rows:
            raise HearthValueError("a board needs at least one row")
        self.grounds = grounds or GROUNDS
        self.width = max(len(r) for r in rows)
        self.height = len(rows)
        self.rows = [r.ljust(self.width, "#") for r in rows]
        for r in self.rows:
            for ch in r:
                if ch not in self.grounds:
                    raise HearthValueError(f"there's no ground {ch!r}", hint="see GROUNDS")
        heights = heights or []
        self.heights = []
        for y in range(self.height):
            line = heights[y] if y < len(heights) else ""
            row = []
            for x in range(self.width):
                ch = line[x] if x < len(line) else "0"
                if not ch.isdigit():
                    raise HearthValueError(f"heights are digits 0 to 9, not {ch!r}", context={"at": (x, y)})
                row.append(int(ch))
            self.heights.append(row)

    def inside(self, c: Cell) -> bool:
        return 0 <= c[0] < self.width and 0 <= c[1] < self.height

    def ground(self, c: Cell) -> Ground:
        return self.grounds[self.rows[c[1]][c[0]]]

    def h(self, c: Cell) -> int:
        return self.heights[c[1]][c[0]]

    def neighbours(self, c: Cell) -> list[Cell]:
        x, y = c
        return [n for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if self.inside(n)]


# ----------------------------------------------------------------------------------- units
@dataclass(eq=False)
class Unit:
    """Someone on the board. ``hp`` starts full; ``leader`` matters when the goal is the leader."""
    job: str
    team: int
    x: int
    y: int
    facing: str = "e"
    name: str = ""
    leader: bool = False
    level: int = 1
    xp: int = 0
    hp: int = -1
    moved: bool = False
    acted: bool = False
    gains: dict[str, int] = _field(default_factory=dict)      # stat points got from levels
    id: int = 0
    look: str = ""                    # how a screen draws it, past its job ("hero", say); no effect on fighting

    @property
    def at(self) -> Cell:
        return (self.x, self.y)

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def done(self) -> bool:
        return self.acted


@dataclass(frozen=True)
class Forecast:
    """What a strike would do: ``damage`` a hit (doubled on a critical), the chances in 100 to hit
    and to strike a critical, how many ``times`` it strikes, from which ``side`` (front, side or
    back), and the answer it would get (another Forecast, or None)."""
    damage: int
    hit: int
    crit: int
    times: int
    side: str
    height: int
    heal: int = 0
    answer: "Forecast | None" = None


@dataclass(frozen=True)
class Strike:
    """One blow struck in an exchange."""
    by: Unit
    at: Unit
    hit: bool
    crit: bool
    damage: int
    killed: bool


def _dir(a: Cell, b: Cell) -> str:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) >= abs(dy) and dx:
        return "e" if dx > 0 else "w"
    return "s" if dy > 0 else "n"


def side_struck(attacker: Cell, defender: Cell, facing: str) -> str:
    """``front``, ``side`` or ``back``: where a blow from ``attacker`` lands on a unit at
    ``defender`` facing ``facing``."""
    fx, fy = FACINGS[facing]
    dx, dy = attacker[0] - defender[0], attacker[1] - defender[1]
    dot = dx * fx + dy * fy
    if dot > 0 and abs(dot) >= abs(dx * fy - dy * fx):
        return "front"
    if dot < 0 and abs(dot) >= abs(dx * fy - dy * fx):
        return "back"
    return "side"


# ----------------------------------------------------------------------------------- the battle
class Battle:
    """A tactics battle without a screen.

    :param board: where it's fought
    :param units: who's on it (their ``hp`` is filled to full, ``id`` numbered)
    :param jobs: the kinds of unit (:data:`JOBS` unless given)
    :param goal: ``rout`` (beat every one of theirs) or ``leader`` (beat their leader; lose if yours falls)
    :param player: whose side wins and loses
    :param seed: for the dice
    """

    def __init__(self, board: Board, units: Iterable[Unit], jobs: dict[str, Job] | None = None, goal: str = "rout",
                 player: int = 1, seed: int = 0):
        if goal not in GOALS:
            raise HearthValueError(f"a goal is one of {', '.join(GOALS)}")
        self.board, self.jobs, self.goal, self.player = board, jobs or JOBS, goal, player
        self.units: list[Unit] = []
        self.rng = random.Random(seed)
        self.turn = 1
        self.on_event: Callable[[str, dict], None] | None = None
        for u in units:
            self.add(u)
        teams = self.teams
        self.phase = player if player in teams else (teams[0] if teams else player)

    # ------------------------------------------------------------ who and where
    def add(self, u: Unit) -> Unit:
        if u.job not in self.jobs:
            raise HearthValueError(f"there's no job {u.job!r}")
        if not self.board.inside(u.at) or not self.can_stand(u, u.at):
            raise HearthValueError(f"a {u.job} can't stand at {u.at}")
        if self.unit_at(u.at) is not None:
            raise HearthValueError(f"{u.at} is taken")
        if u.facing not in FACINGS:
            raise HearthValueError("facing is n, e, s or w")
        u.id = len(self.units) + 1
        if u.hp < 0:
            u.hp = self.stat(u, "hp")
        self.units.append(u)
        return u

    @property
    def teams(self) -> list[int]:
        return sorted({u.team for u in self.units})

    def alive(self, team: int | None = None) -> list[Unit]:
        return [u for u in self.units if u.alive and (team is None or u.team == team)]

    def unit_at(self, c: Cell) -> Unit | None:
        return next((u for u in self.units if u.alive and u.at == c), None)

    def job(self, u: Unit) -> Job:
        return self.jobs[u.job]

    def stat(self, u: Unit, name: str) -> int:
        return getattr(self.job(u), name) + u.gains.get(name, 0)

    def can_stand(self, u: Unit, c: Cell) -> bool:
        g = self.board.ground(c)
        return not g.wall and (g.walk or self.job(u).flying)

    def _emit(self, name: str, **data) -> None:
        if self.on_event is not None:
            self.on_event(name, data)

    # ------------------------------------------------------------ moving
    def step_cost(self, u: Unit, a: Cell, b: Cell) -> int | None:
        """Move points to step from ``a`` to ``b`` (None: it can't)."""
        if not self.can_stand(u, b):
            return None
        j = self.job(u)
        if j.flying:
            return 1
        if abs(self.board.h(b) - self.board.h(a)) > j.jump:
            return None
        cost = self.board.ground(b).cost
        if j.name == "cavalier" and self.board.ground(b).name == "forest":
            cost += 1
        return cost

    def reach(self, u: Unit) -> dict[Cell, int]:
        """Every tile ``u`` can end its move on, with what it costs (its own tile at 0); it can
        pass its friends but not stop on them, and can't pass its enemies."""
        if u.moved:
            return {u.at: 0}
        budget = self.stat(u, "move")
        best = {u.at: 0}
        heap = [(0, u.at)]
        while heap:
            cost, c = heapq.heappop(heap)
            if cost > best.get(c, 1 << 30):
                continue
            for n in self.board.neighbours(c):
                other = self.unit_at(n)
                if other is not None and other.team != u.team:
                    continue
                step = self.step_cost(u, c, n)
                if step is None or cost + step > budget:
                    continue
                if cost + step < best.get(n, 1 << 30):
                    best[n] = cost + step
                    heapq.heappush(heap, (cost + step, n))
        return {c: v for c, v in best.items() if c == u.at or self.unit_at(c) is None}

    def path(self, u: Unit, to: Cell) -> list[Cell]:
        """The tiles ``u`` walks through to get to ``to`` (from its own, both included); [] if it can't."""
        if to == u.at:
            return [u.at]
        prev: dict[Cell, Cell] = {}
        best = {u.at: 0}
        heap = [(0, u.at)]
        budget = self.stat(u, "move")
        while heap:
            cost, c = heapq.heappop(heap)
            if c == to:
                break
            if cost > best.get(c, 1 << 30):
                continue
            for n in self.board.neighbours(c):
                other = self.unit_at(n)
                if other is not None and other.team != u.team:
                    continue
                step = self.step_cost(u, c, n)
                if step is None or cost + step > budget or cost + step >= best.get(n, 1 << 30):
                    continue
                best[n], prev[n] = cost + step, c
                heapq.heappush(heap, (cost + step, n))
        if to not in prev:
            return []
        out = [to]
        while out[-1] != u.at:
            out.append(prev[out[-1]])
        return out[::-1]

    def move(self, u: Unit, to: Cell) -> list[Cell]:
        """Move ``u`` to ``to`` (it must be in :meth:`reach`); it ends up facing the way it went.
        Returns the path."""
        self._check_turn(u)
        if u.moved and to != u.at:
            raise HearthValueError(f"the {u.job} has moved already")
        if to not in self.reach(u):
            raise HearthValueError(f"the {u.job} can't get to {to}")
        way = self.path(u, to)
        if len(way) > 1:
            u.facing = _dir(way[-2], way[-1])
        u.x, u.y = to
        u.moved = True
        self._emit("moved", unit=u, path=way)
        return way

    # ------------------------------------------------------------ striking
    def in_reach(self, u: Unit, target: Cell, frm: Cell | None = None) -> bool:
        """Can ``u``, standing at ``frm`` (where it is unless given), strike or heal at ``target``?
        Bows and tomes reach a tile further from two or more higher."""
        frm = frm or u.at
        near, far = self.job(u).reach
        if far > 1 and self.board.h(frm) - self.board.h(target) >= 2:
            far += 1
        d = abs(frm[0] - target[0]) + abs(frm[1] - target[1])
        if not near <= d <= far:
            return False
        if far == 1 and abs(self.board.h(frm) - self.board.h(target)) > max(2, self.job(u).jump):
            return False                                          # too high to strike up or down at
        return True

    def targets(self, u: Unit, frm: Cell | None = None) -> list[Unit]:
        """Who ``u`` could strike (or, a healer, heal) from ``frm``."""
        heal = self.job(u).heals > 0
        return [v for v in self.alive() if v is not u and (v.team == u.team) == heal
                and (not heal or v.hp < self.stat(v, "hp")) and self.in_reach(u, v.at, frm)]

    def forecast(self, u: Unit, v: Unit, frm: Cell | None = None, answer: bool = True) -> Forecast:
        """What ``u`` striking (or healing) ``v`` from ``frm`` would do, with ``v``'s answer."""
        frm = frm or u.at
        ju, jv = self.job(u), self.job(v)
        dh = self.board.h(frm) - self.board.h(v.at)
        if ju.heals:
            amount = min(ju.heals + self.stat(u, "magic") // 2, self.stat(v, "hp") - v.hp)
            return Forecast(0, 100, 0, 1, "front", dh, heal=amount)
        side = side_struck(frm, v.at, v.facing)
        g = self.board.ground(v.at)
        if ju.magical:
            power, guard = self.stat(u, "magic"), self.stat(v, "res")
        else:
            power, guard = self.stat(u, "atk"), self.stat(v, "defence") + g.armour
        mult = 1.0 + max(-0.3, min(0.3, 0.1 * dh))
        mult += {"front": 0.0, "side": 0.25, "back": 0.5}[side]
        hit = 75 + 2 * self.stat(u, "skill") - 2 * self.stat(v, "speed") + 2 * self.stat(v, "skill") // 4 - g.cover
        if TRIANGLE.get(ju.weapon) == jv.weapon:
            mult += 0.15
            hit += 15
        elif TRIANGLE.get(jv.weapon) == ju.weapon:
            mult -= 0.15
            hit -= 15
        if ju.weapon == "bow" and jv.flying:
            mult += 1.0
        hit += {"front": 0, "side": 10, "back": 25}[side]
        if ju.name == "thief" and side == "back":
            mult += 0.5
        damage = max(0, round((power - guard) * mult))
        crit = max(0, self.stat(u, "skill") // 3 - self.stat(v, "skill") // 5 + (15 if side == "back" else 0))
        times = 2 if self.stat(u, "speed") >= self.stat(v, "speed") + 4 else 1
        back = None
        if answer and side != "back" and not jv.heals and v.alive:
            if self.in_reach(v, frm, v.at):
                back = self._answer(v, u, frm)
        return Forecast(damage, max(5, min(100, hit)), min(100, crit), times, side, dh, answer=back)

    def _answer(self, v: Unit, u: Unit, frm: Cell) -> Forecast:
        # v answering u, who stands at frm; v turns to face u first
        saved, (ux, uy), face = v.facing, u.at, u.facing
        v.facing = _dir(v.at, frm)
        u.x, u.y = frm
        u.facing = _dir(frm, v.at)
        try:
            return self.forecast(v, u, v.at, answer=False)
        finally:
            v.facing, (u.x, u.y), u.facing = saved, (ux, uy), face

    def attack(self, u: Unit, v: Unit) -> list[Strike]:
        """``u`` strikes ``v`` (and ``v`` answers, as :meth:`forecast` says); ``u`` turns to face
        ``v`` and has acted, and ``v``, if it stands, turns to face ``u``."""
        self._check_turn(u)
        if u.acted:
            raise HearthValueError(f"the {u.job} has acted already")
        if self.job(u).heals:
            raise HearthValueError("a healer heals: use heal()")
        if v not in self.targets(u):
            raise HearthValueError(f"the {u.job} can't strike that")
        f = self.forecast(u, v)
        u.facing = _dir(u.at, v.at)
        blows: list[tuple[Unit, Unit, Forecast]] = [(u, v, f)]
        if f.answer is not None:
            blows.append((v, u, f.answer))
        if f.times > 1:
            blows.append((u, v, f))
        if f.answer is not None and f.answer.times > 1:
            blows.append((v, u, f.answer))
        out: list[Strike] = []
        for by, at, fc in blows:
            if not by.alive or not at.alive:
                continue
            hit = self.rng.randrange(100) < fc.hit
            crit = hit and self.rng.randrange(100) < fc.crit
            dmg = (fc.damage * (2 if crit else 1)) if hit else 0
            at.hp = max(0, at.hp - dmg)
            s = Strike(by, at, hit, crit, dmg, not at.alive)
            out.append(s)
            self._emit("strike", strike=s)
            if s.killed:
                self._emit("died", unit=at, by=by)
            self._gain(by, (30 if s.killed else 10) if hit else 1)
        if v.alive:
            v.facing = _dir(v.at, u.at)
        u.acted = u.moved = True
        return out

    def heal(self, u: Unit, v: Unit) -> int:
        """``u`` heals ``v``; returns how much."""
        self._check_turn(u)
        if u.acted or not self.job(u).heals or v not in self.targets(u):
            raise HearthValueError(f"the {u.job} can't heal that")
        amount = self.forecast(u, v).heal
        v.hp += amount
        u.facing = _dir(u.at, v.at)
        u.acted = u.moved = True
        self._emit("healed", unit=u, target=v, amount=amount)
        self._gain(u, 15)
        return amount

    def wait(self, u: Unit, facing: str | None = None) -> None:
        """``u`` is done for this phase, facing ``facing`` if given."""
        self._check_turn(u)
        if facing is not None:
            if facing not in FACINGS:
                raise HearthValueError("facing is n, e, s or w")
            u.facing = facing
        u.acted = u.moved = True
        self._emit("waited", unit=u)

    def face(self, u: Unit, facing: str) -> None:
        """Turn ``u`` (it costs nothing; a unit done for the phase still chooses its facing)."""
        if facing not in FACINGS:
            raise HearthValueError("facing is n, e, s or w")
        u.facing = facing

    def _gain(self, u: Unit, xp: int) -> None:
        u.xp += xp
        while u.xp >= 100:
            u.xp -= 100
            u.level += 1
            grown = [s for s, chance in self.job(u).growth.items() if self.rng.randrange(100) < chance]
            for s in grown:
                u.gains[s] = u.gains.get(s, 0) + 1
                if s == "hp":
                    u.hp += 1
            self._emit("level", unit=u, level=u.level, grown=grown)

    def _check_turn(self, u: Unit) -> None:
        if not u.alive:
            raise HearthValueError(f"the {u.job} has fallen")
        if u.team != self.phase:
            raise HearthValueError(f"it's side {self.phase}'s phase, not side {u.team}'s")

    # ------------------------------------------------------------ phases
    def end_phase(self) -> int:
        """End this side's phase and start the next side's: its units can move and act again,
        and those in forts heal. Returns whose phase it is."""
        teams = [t for t in self.teams if self.alive(t)]
        if not teams:
            return self.phase
        later = [t for t in teams if t > self.phase]
        self.phase = later[0] if later else teams[0]
        if not later:
            self.turn += 1
        for u in self.alive(self.phase):
            u.moved = u.acted = False
            heal = self.board.ground(u.at).heal
            if heal and u.hp < self.stat(u, "hp"):
                got = min(self.stat(u, "hp") - u.hp, max(1, round(self.stat(u, "hp") * heal)))
                u.hp += got
                self._emit("healed", unit=u, target=u, amount=got)
        self._emit("phase", team=self.phase, turn=self.turn)
        return self.phase

    def outcome(self) -> str | None:
        """``"won"`` or ``"lost"`` for :attr:`player`, or None while it goes on."""
        mine = self.alive(self.player)
        theirs = [u for u in self.alive() if u.team != self.player]
        if self.goal == "leader":
            if any(u.leader and not u.alive and u.team == self.player for u in self.units) or not mine:
                return "lost"
            if any(u.leader and not u.alive and u.team != self.player for u in self.units) or not theirs:
                return "won"
            return None
        if not mine:
            return "lost"
        if not theirs:
            return "won"
        return None

    # ------------------------------------------------------------ the computer's side
    def plan(self, u: Unit) -> tuple[Cell, Unit | None, str]:
        """What ``u`` should do: where to move, whom to strike or heal (None: no one), and which
        way to face. It weighs each tile it can reach and each target from there: damage it would
        likely do, a kill, the answer it would take, cover and height."""
        foes = [v for v in self.alive() if v.team != u.team]
        healer = self.job(u).heals > 0
        best: tuple[float, Cell, Unit | None] = (-1e9, u.at, None)
        for c, cost in self.reach(u).items():
            g = self.board.ground(c)
            spot = g.cover * 0.15 + g.armour * 1.5 + self.board.h(c) * 0.5 + g.heal * 20 - cost * 0.05
            for v in self.targets(u, c):
                f = self.forecast(u, v, c)
                if healer:
                    score = f.heal * 3 + 5
                else:
                    likely = f.damage * f.hit / 100 * f.times
                    score = likely + (40 if f.damage * f.times >= v.hp and f.hit >= 50 else 0)
                    score += {"front": 0, "side": 4, "back": 10}[f.side]
                    if f.answer is not None:
                        score -= f.answer.damage * f.answer.hit / 100 * f.answer.times * 0.7
                score += spot
                if score > best[0]:
                    best = (score, c, v)
        if best[2] is not None:
            target = best[2]
            return best[1], target, _dir(best[1], target.at)
        # no one to strike: close in on the nearest foe (or a hurt friend, for a healer), staying in cover
        goal = [v.at for v in (self.alive(u.team) if healer else foes) if v is not u]
        if not goal:
            return u.at, None, u.facing
        dist = self._distances(u, goal)
        reach = self.reach(u)
        here = min(reach, key=lambda c: (dist.get(c, 1 << 20), -self.board.ground(c).cover, c))
        near = min(goal, key=lambda g: abs(g[0] - here[0]) + abs(g[1] - here[1]))
        return here, None, _dir(here, near)

    def _distances(self, u: Unit, goals: list[Cell]) -> dict[Cell, int]:
        """Move cost to the nearest of ``goals`` from every tile, for ``u`` (ignoring units)."""
        best = {g: 0 for g in goals}
        heap = [(0, g) for g in goals]
        while heap:
            cost, c = heapq.heappop(heap)
            if cost > best.get(c, 1 << 30):
                continue
            for n in self.board.neighbours(c):
                step = self.step_cost(u, n, c)
                if step is None or not self.can_stand(u, n):
                    continue
                if cost + step < best.get(n, 1 << 30):
                    best[n] = cost + step
                    heapq.heappush(heap, (cost + step, n))
        return best

    def play(self, u: Unit) -> list[Strike]:
        """Carry out :meth:`plan` for ``u``: move, strike or heal (or wait), and face."""
        to, target, facing = self.plan(u)
        if to != u.at:
            self.move(u, to)
        strikes: list[Strike] = []
        if target is not None and target.alive:
            if self.job(u).heals:
                self.heal(u, target)
            else:
                strikes = self.attack(u, target)
        if u.alive:
            if not u.acted:
                self.wait(u, facing)
        return strikes

    def play_ai(self, team: int | None = None) -> None:
        """Play the whole phase of ``team`` (the side whose phase it is unless given), unit by
        unit, then end it."""
        team = self.phase if team is None else team
        if team != self.phase:
            raise HearthValueError(f"it's side {self.phase}'s phase")
        for u in sorted(self.alive(team), key=lambda u: (-self.job(u).reach[1], self.stat(u, "speed"), u.id)):
            if u.alive and not u.acted and self.outcome() is None:
                self.play(u)
        self.end_phase()


# ----------------------------------------------------------------------------------- as data
def job_to_data(j: Job) -> dict:
    data = {"name": j.name, "glyph": j.glyph, **{s: getattr(j, s) for s in STATS}, "move": j.move, "jump": j.jump,
            "weapon": j.weapon, "reach": list(j.reach)}
    for key in ("heals", "flying", "title", "about"):
        if getattr(j, key):
            data[key] = getattr(j, key)
    if j.growth:
        data["growth"] = dict(j.growth)
    return data


def job_from_data(data: dict) -> Job:
    try:
        return Job(str(data["name"]), str(data["glyph"]), *(int(data[s]) for s in STATS), int(data["move"]),
                   int(data["jump"]), str(data["weapon"]), (int(data["reach"][0]), int(data["reach"][1])),
                   int(data.get("heals", 0)), bool(data.get("flying", False)), str(data.get("title", "")),
                   str(data.get("about", "")), {str(k): int(v) for k, v in data.get("growth", {}).items()})
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise CorruptSaveError(f"a job isn't right: {e}", cause=e) from e


def jobs_to_data(jobs: dict[str, Job]) -> list[dict]:
    """Every job as plain data, for a JSON file."""
    return [job_to_data(j) for j in jobs.values()]


def jobs_from_data(data: list) -> dict[str, Job]:
    return {j.name: j for j in (job_from_data(d) for d in data)}


@dataclass
class Placed:
    """A unit on a :class:`TacticsMap` at the start. ``look`` picks a special sprite in its
    side's faction (a hero, or a griffon rider), and changes nothing else."""
    job: str
    team: int
    x: int
    y: int
    facing: str = "e"
    name: str = ""
    leader: bool = False
    look: str = ""

    def to_data(self) -> dict:
        data = {"job": self.job, "team": self.team, "at": [self.x, self.y], "facing": self.facing}
        if self.name:
            data["name"] = self.name
        if self.leader:
            data["leader"] = True
        if self.look:
            data["look"] = self.look
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Placed":
        try:
            return cls(str(data["job"]), int(data["team"]), int(data["at"][0]), int(data["at"][1]),
                       str(data.get("facing", "e")), str(data.get("name", "")), bool(data.get("leader", False)),
                       str(data.get("look", "")))
        except (KeyError, IndexError, TypeError, ValueError) as e:
            raise CorruptSaveError(f"a placed unit isn't right: {e}", cause=e) from e


@dataclass
class TacticsMap:
    """A battle as data: the board's rows and heights, who stands where, the goal, the battle's
    own jobs if it has any (else :data:`JOBS`), and how each side looks: ``factions`` maps a side
    to a faction's name (``"white"``, ``"black"``; see :mod:`hearthglyph.bench.tactics_factions`),
    for a screen to draw it in, and doesn't change the fighting."""
    rows: list[str]
    heights: list[str] = _field(default_factory=list)
    units: list[Placed] = _field(default_factory=list)
    goal: str = "rout"
    title: str = ""
    about: str = ""
    jobs: list[dict] | None = None
    factions: dict[int, str] = _field(default_factory=dict)

    def board(self) -> Board:
        return Board(self.rows, self.heights)

    def battle(self, seed: int = 0, player: int = 1) -> Battle:
        """A :class:`Battle` from this map."""
        jobs = jobs_from_data(self.jobs) if self.jobs else None
        return Battle(self.board(), [Unit(p.job, p.team, p.x, p.y, p.facing, p.name, p.leader, look=p.look)
                                     for p in self.units],
                      jobs, self.goal, player, seed)

    def problems(self, factions: "set[str] | None" = None, jobs: "dict[str, Job] | None" = None) -> list[str]:
        """What would spoil the battle, in words (empty when it's ready to play): fewer than two
        sides, units off the board, on top of each other or on ground they can't stand on, jobs
        that don't exist, a side with no leader when the goal is the leader, and factions not in
        ``factions`` (when given). Its own jobs count first, then ``jobs`` (a game's shared ones),
        then :data:`JOBS`."""
        out: list[str] = []
        try:
            board = self.board()
            jobs = jobs_from_data(self.jobs) if self.jobs else (jobs or JOBS)
        except HearthglyphException as e:
            return [str(e)]
        if self.goal not in GOALS:
            out.append(f"there's no goal {self.goal!r}")
        teams = sorted({p.team for p in self.units})
        if len(teams) < 2:
            out.append("it needs units on at least two sides")
        seen: set[tuple[int, int]] = set()
        for p in self.units:
            who = p.name or f"side {p.team}'s {p.job}"
            if p.job not in jobs:
                out.append(f"{who}: there's no job {p.job!r}")
                continue
            if not board.inside((p.x, p.y)):
                out.append(f"{who} is off the board")
                continue
            if (p.x, p.y) in seen:
                out.append(f"two units at {p.x},{p.y}")
            seen.add((p.x, p.y))
            g = board.ground((p.x, p.y))
            if g.wall or not (g.walk or jobs[p.job].flying):
                out.append(f"{who} can't stand on {g.name} at {p.x},{p.y}")
        if self.goal == "leader":
            for team in teams:
                if not any(p.leader for p in self.units if p.team == team):
                    out.append(f"side {team} has no leader")
        if factions is not None:
            for team, name in sorted(self.factions.items()):
                if name not in factions:
                    out.append(f"side {team}: there's no faction {name!r}")
        return out

    def to_data(self) -> dict:
        data = {"format": "hearthglyph-tactics", "version": 1, "title": self.title, "about": self.about,
                "goal": self.goal, "rows": list(self.rows), "heights": list(self.heights),
                "units": [p.to_data() for p in self.units]}
        if self.jobs:
            data["jobs"] = self.jobs
        if self.factions:
            data["factions"] = {str(team): name for team, name in sorted(self.factions.items())}
        return data

    @classmethod
    def from_data(cls, data: dict) -> "TacticsMap":
        if not isinstance(data, dict) or data.get("format") != "hearthglyph-tactics":
            raise CorruptSaveError("that isn't a tactics battle", hint="it should say format: hearthglyph-tactics")
        try:
            return cls([str(r) for r in data["rows"]], [str(r) for r in data.get("heights", [])],
                       [Placed.from_data(p) for p in data.get("units", [])], str(data.get("goal", "rout")),
                       str(data.get("title", "")), str(data.get("about", "")), data.get("jobs"),
                       {int(team): str(name) for team, name in (data.get("factions") or {}).items()})
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise CorruptSaveError(f"a tactics battle isn't right: {e}", cause=e) from e


def save_tactics(path, battle: TacticsMap) -> None:
    from ..term.store import atomic_write
    atomic_write(path, json.dumps(battle.to_data(), indent=1) + "\n")


def save_jobs(path, jobs: dict[str, Job]) -> None:
    """Keep ``jobs`` as a JSON file of their own, for a game whose battles share them (the job
    editor opens it)."""
    from ..term.store import atomic_write
    atomic_write(path, json.dumps({"format": "hearthglyph-jobs", "version": 1, "jobs": jobs_to_data(jobs)},
                                  indent=1) + "\n")


def load_jobs(path) -> dict[str, Job]:
    """Jobs from a file written by :func:`save_jobs`."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise StorageError(f"can't read {path}: {e.strerror or e}", cause=e) from e
    except json.JSONDecodeError as e:
        raise CorruptSaveError(f"{path} isn't JSON: {e}", cause=e) from e
    if not isinstance(data, dict) or data.get("format") != "hearthglyph-jobs" or not isinstance(data.get("jobs"), list):
        raise CorruptSaveError(f"{path} isn't a file of jobs")
    return jobs_from_data(data["jobs"])


def load_tactics(path) -> TacticsMap:
    """A :class:`TacticsMap` from a JSON file written by :func:`save_tactics`."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise StorageError(f"can't read {path}: {e.strerror or e}", cause=e) from e
    except json.JSONDecodeError as e:
        raise CorruptSaveError(f"{path} isn't JSON: {e}", cause=e) from e
    return TacticsMap.from_data(data)


SAMPLE = TacticsMap(
    rows=[
        "TTT.....,,......^^^.",
        "TT......,,.....^^^^.",
        "T.......,,......^^..",
        '..""....,,..........',
        '..""....==....TT....',
        "~~~~~~~~==~~~~~~~~~~",
        "........,,....F.....",
        "..TT....,,..........",
        ".TTT....,,.....^^...",
        "..T.....,,....^^^^..",
    ],
    heights=[
        "00000000000000012210",
        "00000000000000123210",
        "00000000000000012100",
        "00000000000000000000",
        "00000000000000000000",
        "00000000000000000000",
        "00000000000000000000",
        "00000000000000000000",
        "00000000000000012000",
        "00000000000000122100",
    ],
    units=[Placed("knight", 1, 3, 8, "n", "Hale", leader=True, look="hero"), Placed("swordsman", 1, 5, 8, "n", "Rook"),
           Placed("archer", 1, 6, 9, "n", "Wren"), Placed("cleric", 1, 4, 9, "n", "Ama"),
           Placed("cavalier", 1, 7, 7, "n", "Dace"), Placed("flier", 1, 2, 7, "n", "Kite"),
           Placed("fighter", 2, 9, 1, "s", "Brag", leader=True), Placed("soldier", 2, 10, 2, "s"),
           Placed("swordsman", 2, 7, 2, "s", "Mordane", look="hero"), Placed("archer", 2, 16, 1, "s"), Placed("mage", 2, 13, 3, "s"),
           Placed("thief", 2, 3, 2, "s")],
    goal="rout", title="The ford",
    about="Raiders hold the far bank of a river crossed by one bridge, with archers on the hill.",
    factions={1: "white", 2: "black"})

__all__ = ["Battle", "Board", "Forecast", "Ground", "GROUNDS", "Job", "JOBS", "Placed", "Strike", "TacticsMap",
           "Unit", "FACINGS", "GOALS", "STATS", "TRIANGLE", "WEAPONS", "SAMPLE", "side_struck", "job_to_data",
           "job_from_data", "jobs_to_data", "jobs_from_data", "save_jobs", "load_jobs", "save_tactics", "load_tactics"]
