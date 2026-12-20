"""Town life: townsfolk with daily rounds, walking the streets of a :func:`~hearthglyph.engine.places.town`.

Everyone has a home and a job, and a :class:`Schedule` of what they do through the day: sleep
at home, work at their trade, wander the square, have a drink at the inn. A :class:`TownLife`
moves a clock forward and walks each person (by pathfinding, through doors and along streets)
to wherever their schedule says, a few minutes early so they arrive on time::

    life = TownLife(town("Emberley", 4, 2), seed=4)
    life.advance(60 * 9)                  # to nine in the morning
    for p in life.people:
        print(p.name, p.job, p.doing, life.where(p))
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Iterable

from ..errors import HearthValueError
from .paths import Grid, astar
from .places import Building, Town

DAY = 24 * 60


@dataclass(frozen=True)
class Activity:
    """From ``start`` (minutes after midnight) until the next activity: be at ``place``
    (``"home"``, ``"work"``, ``"square"``, ``"inn"``, ``"temple"``, a building kind, or
    ``"wander"`` to stroll the streets) doing ``doing``."""
    start: int
    place: str
    doing: str


class Schedule:
    """A day of :class:`Activity` s, in order of start time; the last one runs over midnight."""

    def __init__(self, activities: Iterable[Activity]):
        self.activities = sorted(activities, key=lambda a: a.start)
        if not self.activities:
            raise HearthValueError("a schedule needs something to do")
        for a in self.activities:
            if not 0 <= a.start < DAY:
                raise HearthValueError("activities start between 0:00 and 23:59", value=a.start)

    def at(self, minute: float) -> Activity:
        m = minute % DAY
        now = self.activities[-1]
        for a in self.activities:
            if a.start <= m:
                now = a
        return now

    def next_after(self, minute: float) -> tuple[Activity, float]:
        """The next activity and how many minutes until it starts."""
        m = minute % DAY
        for a in self.activities:
            if a.start > m:
                return a, a.start - m
        first = self.activities[0]
        return first, first.start + DAY - m

    @classmethod
    def of(cls, *spec: tuple[str, str, str]) -> "Schedule":
        """A schedule from ``("7:00", "work", "working")`` lines."""
        return cls(Activity(clock_minutes(t), place, doing) for t, place, doing in spec)


def clock_minutes(text: str) -> int:
    h, _, m = text.partition(":")
    return int(h) * 60 + int(m or 0)


def clock_text(minute: float) -> str:
    m = int(minute) % DAY
    return f"{m // 60:02d}:{m % 60:02d}"


#: Which trade each job works at, and what they call it.
JOBS = {"inn": "innkeeper", "smithy": "smith", "shop": "shopkeeper", "temple": "priest", "bakery": "baker",
        "stables": "groom", "guild": "guildmaster"}

#: A day for each job (``home`` folk who work in town take a trade's helper's day).
SCHEDULES = {
    "innkeeper": Schedule.of(("0:00", "home", "sleeping"), ("6:30", "work", "sweeping up"),
                             ("11:00", "work", "serving"), ("23:30", "home", "sleeping")),
    "smith": Schedule.of(("0:00", "home", "sleeping"), ("6:00", "home", "eating"), ("7:00", "work", "at the anvil"),
                         ("12:00", "square", "eating lunch"), ("13:00", "work", "at the anvil"),
                         ("18:30", "inn", "drinking"), ("21:30", "home", "sleeping")),
    "shopkeeper": Schedule.of(("0:00", "home", "sleeping"), ("7:30", "work", "minding the shop"),
                              ("18:00", "square", "chatting"), ("19:30", "home", "eating"),
                              ("22:00", "home", "sleeping")),
    "priest": Schedule.of(("0:00", "home", "sleeping"), ("5:30", "work", "at prayers"),
                          ("10:00", "wander", "visiting folk"), ("14:00", "work", "tending the temple"),
                          ("20:00", "home", "reading"), ("22:00", "home", "sleeping")),
    "baker": Schedule.of(("0:00", "home", "sleeping"), ("4:00", "work", "baking"), ("11:00", "square", "selling bread"),
                         ("15:00", "home", "resting"), ("20:00", "home", "sleeping")),
    "groom": Schedule.of(("0:00", "home", "sleeping"), ("6:00", "work", "feeding the horses"),
                         ("12:30", "inn", "eating"), ("13:30", "work", "mucking out"), ("19:00", "inn", "drinking"),
                         ("22:30", "home", "sleeping")),
    "guildmaster": Schedule.of(("0:00", "home", "sleeping"), ("8:00", "work", "at the ledgers"),
                               ("13:00", "inn", "lunching"), ("14:30", "work", "meeting members"),
                               ("19:00", "home", "eating"), ("23:00", "home", "sleeping")),
    "farmer": Schedule.of(("0:00", "home", "sleeping"), ("5:30", "fields", "in the fields"),
                          ("12:00", "home", "eating"), ("13:00", "fields", "in the fields"), ("19:00", "inn", "drinking"),
                          ("21:00", "home", "sleeping")),
    "child": Schedule.of(("0:00", "home", "sleeping"), ("7:30", "home", "eating"), ("8:30", "temple", "at lessons"),
                         ("12:00", "wander", "playing"), ("17:00", "home", "eating"), ("19:30", "home", "sleeping")),
    "elder": Schedule.of(("0:00", "home", "sleeping"), ("8:00", "home", "eating"), ("10:00", "square", "sitting by the well"),
                         ("13:00", "home", "napping"), ("16:00", "temple", "visiting"), ("18:00", "home", "sleeping")),
}


@dataclass
class Townsperson:
    """Someone who lives in the town: where they live and work, what they do when, and where
    they are."""
    name: str
    job: str
    home: Building
    work: Building | None
    schedule: Schedule
    at: tuple[int, int]
    doing: str = ""
    goal: tuple[int, int] | None = None
    route: list[tuple[int, int]] = field(default_factory=list)
    seed: int = 0
    walked: float = 0.0
    plan: tuple | None = None
    wander_until: float = 0.0

    @property
    def walking(self) -> bool:
        return bool(self.route)


class TownLife:
    """The people of ``town`` going about their day.

    :param minute: the time to start at (minutes after midnight; 6 am by default)
    :param pace: minutes a person takes to walk one cell
    :param folk: how many live in each home (1 or more; a second is a child or an elder)
    """

    def __init__(self, town: Town, seed: int = 0, minute: float = 6 * 60, pace: float = 0.5, folk: int = 1,
                 schedules: dict[str, Schedule] | None = None):
        if pace <= 0:
            raise HearthValueError("pace is above 0", value=pace)
        self.town, self.pace, self.minute = town, pace, minute
        self.schedules = dict(SCHEDULES)
        self.schedules.update(schedules or {})
        self.rng = random.Random(seed)
        self.grid = Grid.from_rows(town.map.rows, walls="#")
        self.people: list[Townsperson] = []
        homes = town.find("home")
        trades = [b for b in town.buildings if b.kind in JOBS]
        if not homes:
            raise HearthValueError("a town with no homes has nobody to live in it")
        workers = list(trades)
        for i, home in enumerate(homes):
            owner = home.name.removesuffix("'s house")
            work = workers.pop(0) if workers else None
            job = JOBS[work.kind] if work else "farmer"
            self._add(owner, job, home, work, seed * 1000 + i)
            for extra in range(1, folk):
                self._add(f"{owner}'s {'child' if extra % 2 else 'elder'}", "child" if extra % 2 else "elder", home,
                          None, seed * 1000 + i + 100 * extra)
        self.advance(0)
        for p in self.people:                       # start where they're meant to be
            if p.goal is not None:
                p.at, p.route = p.goal, []

    def _add(self, name: str, job: str, home: Building, work: Building | None, seed: int) -> None:
        sched = self.schedules.get(job, self.schedules["farmer"])
        start = self.rng.choice(home.inside) if home.inside else home.door
        self.people.append(Townsperson(name, job, home, work, sched, start, seed=seed))

    # ------------------------------------------------------------------ places
    def place_cells(self, p: Townsperson, place: str) -> list[tuple[int, int]]:
        """The cells ``p`` might stand on for ``place``."""
        t = self.town
        if place == "home":
            return p.home.inside or [p.home.door]
        if place == "work" and p.work is not None:
            return p.work.inside or [p.work.door]
        if place == "square":
            return [c for c in t.square.cells() if t.map.at(*c) == ","] or t.square.cells()
        if place in ("wander", "fields"):
            want = ":" if place == "wander" else '"'
            return [(x, y) for y, row in enumerate(t.map.rows) for x, ch in enumerate(row) if ch == want]
        found = t.find(place)
        if found:
            return found[0].inside or [found[0].door]
        return p.home.inside or [p.home.door]

    def _spot(self, p: Townsperson, a: Activity) -> tuple[int, int]:
        cells = self.place_cells(p, a.place)
        day = int(self.minute // DAY)
        return random.Random(f"{p.seed}:{day}:{a.start}").choice(cells)

    def where(self, p: Townsperson) -> str:
        """Where ``p`` is, in words."""
        for b in self.town.buildings:
            if b.room.contains(*p.at):
                return "at home" if b is p.home else f"in {b.name}"
        if p.walking:
            return "walking"
        sq = self.town.square
        return "in the square" if sq.contains(*p.at) else "outside"

    def at_building(self, b: Building) -> list[Townsperson]:
        return [p for p in self.people if b.room.contains(*p.at)]

    # ------------------------------------------------------------------- time
    @property
    def clock(self) -> str:
        return clock_text(self.minute)

    def advance(self, minutes: float) -> None:
        """Move time on by ``minutes``, walking everyone."""
        left = minutes
        while True:
            step = min(left, self.pace)
            self.minute += step
            left -= step
            for p in self.people:
                self._think(p)
                if step and p.route:
                    p.walked += step
                    while p.route and p.walked >= self.pace:
                        p.walked -= self.pace
                        p.at = p.route.pop(0)
                    if not p.route:
                        p.walked = 0.0
            if left <= 1e-9:
                break

    def _think(self, p: Townsperson) -> None:
        now = p.schedule.at(self.minute)
        nxt, until = p.schedule.next_after(self.minute)
        route_len = len(p.route) or (abs(p.at[0] - (p.goal or p.at)[0]) + abs(p.at[1] - (p.goal or p.at)[1]))
        plan = nxt if until <= route_len * self.pace + 5 and nxt.place != now.place else now   # leave in time
        key = (plan.start, int(self.minute // DAY) if plan is now else int((self.minute + until) // DAY))
        if p.plan != key:
            p.plan = key
            p.doing = plan.doing if plan is now else f"off {_going(plan.place)}"
            goal = self._spot(p, plan)
            if plan.place == "wander":
                p.wander_until = self.minute + 40
            p.goal = goal
            p.route = (astar(self.grid, p.at, goal) or [p.at])[1:]
        elif plan.place == "wander" and not p.route and self.minute >= p.wander_until:
            p.wander_until = self.minute + 40
            p.goal = self.rng.choice(self.place_cells(p, "wander"))
            p.route = (astar(self.grid, p.at, p.goal) or [p.at])[1:]
        if not p.route and plan is now:
            p.doing = now.doing


def _going(place: str) -> str:
    return {"home": "home", "work": "to work", "square": "to the square", "inn": "to the inn",
            "wander": "for a walk", "fields": "to the fields"}.get(place, f"to the {place}")


__all__ = ["Activity", "DAY", "JOBS", "SCHEDULES", "Schedule", "TownLife", "Townsperson", "clock_minutes",
           "clock_text"]
