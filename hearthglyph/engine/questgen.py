"""Quests made from templates and filled from the world: who asks, what for, where, and what
they pay.

A :class:`Quest` is a list of :class:`Stage` s, each with a goal (``have`` some things,
``beat`` some monsters, ``reach`` a place, ``talk`` to someone, ``bring`` someone along), done in
order. Progress is checked against a :class:`Progress` you keep up to date as the game goes on
(things carried, monsters beaten, places reached, people talked to). A quest moves through
``new`` → ``active`` → ``ready`` (every stage done: go back to the giver, and
:meth:`Quest.turn_in`) → ``done``.

:func:`make_quest` fills a template from what your world has (:class:`Ingredients`: people,
places, monsters, things) and writes the giver's words; :data:`TEMPLATES` has fetch, deliver,
hunt, find and escort. Rewards come from a loot table if you give one. Everything is seeded,
and quests save to data and back.
"""
from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..errors import CorruptSaveError, HearthValueError

GOALS = ("have", "beat", "reach", "talk", "bring")
STATES = ("new", "active", "ready", "done", "failed")


@dataclass
class Stage:
    """One step: ``goal`` from :data:`GOALS`, ``target`` (a thing, monster, place or person) and
    ``count``; ``text`` says it in words."""
    goal: str
    target: str
    count: int = 1
    text: str = ""

    def __post_init__(self):
        if self.goal not in GOALS:
            raise HearthValueError(f"no goal {self.goal!r}", hint="goals: " + ", ".join(GOALS))
        if self.count < 1:
            raise HearthValueError("a stage counts 1 or more", value=self.count)


@dataclass
class Progress:
    """What the player has done, for quests to check: things carried, and how many times each
    monster was beaten, each place reached and each person talked to; and who's following.
    Call :meth:`got`, :meth:`beat`, :meth:`reach`, :meth:`talk` and :meth:`follow` as things
    happen, then each quest's :meth:`Quest.update`."""
    things: Counter = field(default_factory=Counter)
    beaten: Counter = field(default_factory=Counter)
    reached: Counter = field(default_factory=Counter)
    talked: Counter = field(default_factory=Counter)
    following: set = field(default_factory=set)

    def got(self, thing: str, n: int = 1) -> None:
        """Gained (or, below 0, lost) ``n`` of ``thing``."""
        self.things[thing] = max(0, self.things[thing] + n)

    def beat(self, monster: str, n: int = 1) -> None:
        self.beaten[monster] += n

    def reach(self, place: str) -> None:
        """Arrived at ``place`` (with anyone following, which an escort quest checks)."""
        self.reached[place] += 1
        for person in self.following:
            self.reached[f"{person}@{place}"] += 1

    def talk(self, person: str) -> None:
        self.talked[person] += 1

    def follow(self, person: str, on: bool = True) -> None:
        (self.following.add if on else self.following.discard)(person)

    def score(self, stage: Stage, since: "Progress | None" = None) -> int:
        """How far along ``stage`` is (0 to its count). Everything but things carried counts
        from ``since`` (when the stage began), so old kills, visits and talks don't count."""
        def new(counter: str) -> int:
            got = getattr(self, counter)[stage.target]
            return got - (getattr(since, counter)[stage.target] if since else 0)
        if stage.goal == "have":
            return min(stage.count, self.things[stage.target])
        if stage.goal == "beat":
            return max(0, min(stage.count, new("beaten")))
        if stage.goal == "talk":
            return int(new("talked") > 0)
        if stage.goal == "reach":
            return int(new("reached") > 0)
        person = stage.target.partition("@")[0]              # bring: "person@place"
        return int(person in self.following and new("reached") > 0)

    def copy(self) -> "Progress":
        return Progress(Counter(self.things), Counter(self.beaten), Counter(self.reached), Counter(self.talked),
                        set(self.following))


@dataclass
class Quest:
    """A task: who gives it, its stages, and what it pays (``gold``, ``reward`` things)."""
    key: str
    title: str
    giver: str
    stages: list[Stage]
    offer: str = ""
    thanks: str = ""
    gold: int = 0
    reward: list[str] = field(default_factory=list)
    kind: str = ""
    state: str = "new"
    stage: int = 0
    began: Progress | None = None
    log: list[str] = field(default_factory=list)
    place: str = ""

    def __post_init__(self):
        if not self.stages:
            raise HearthValueError(f"quest {self.key!r} has no stages")
        if self.state not in STATES:
            raise HearthValueError(f"no quest state {self.state!r}")

    @property
    def current(self) -> Stage | None:
        return self.stages[self.stage] if self.stage < len(self.stages) else None

    def accept(self, progress: Progress) -> None:
        if self.state != "new":
            raise HearthValueError(f"{self.title} has already been taken on")
        self.state, self.stage, self.began = "active", 0, progress.copy()
        self.log.append(f"Took on {self.title} for {self.giver}.")
        self.update(progress)

    def update(self, progress: Progress) -> list[str]:
        """Move on through every stage that's now done; returns new log lines."""
        new: list[str] = []
        while self.state == "active" and self.current is not None:
            s = self.current
            if progress.score(s, self.began) < s.count:
                break
            new.append(f"Done: {s.text}")
            self.stage += 1
            self.began = progress.copy()
            if self.current is None:
                self.state = "ready"
                new.append(f"Go back to {self.giver}.")
        self.log += new
        return new

    def done_so_far(self, progress: Progress) -> tuple[int, int]:
        s = self.current
        return (progress.score(s, self.began), s.count) if s else (0, 0)

    def turn_in(self) -> list[str]:
        if self.state != "ready":
            raise HearthValueError(f"{self.title} isn't finished yet")
        self.state = "done"
        got = [f"{self.gold} gold"] if self.gold else []
        got += self.reward
        line = f"{self.giver} thanks you" + (f" and gives you {', '.join(got)}." if got else ".")
        self.log.append(line)
        return [line]

    def fail(self, why: str = "") -> None:
        self.state = "failed"
        self.log.append(f"Failed: {self.title}" + (f" ({why})" if why else "") + ".")

    def to_data(self) -> dict:
        d = {"key": self.key, "title": self.title, "giver": self.giver, "kind": self.kind,
             "stages": [[s.goal, s.target, s.count, s.text] for s in self.stages], "offer": self.offer,
             "thanks": self.thanks, "gold": self.gold, "reward": list(self.reward), "state": self.state,
             "stage": self.stage, "log": list(self.log), "place": self.place}
        if self.began is not None:
            d["began"] = {k: dict(getattr(self.began, k)) for k in ("things", "beaten", "reached", "talked")}
        return d

    @classmethod
    def from_data(cls, d: dict) -> "Quest":
        try:
            q = cls(d["key"], d["title"], d["giver"], [Stage(g, t, int(c), x) for g, t, c, x in d["stages"]],
                    d.get("offer", ""), d.get("thanks", ""), int(d.get("gold", 0)), list(d.get("reward", [])),
                    d.get("kind", ""), d.get("state", "new"), int(d.get("stage", 0)), None, list(d.get("log", [])),
                    d.get("place", ""))
            if "began" in d:
                q.began = Progress(*(Counter(d["began"].get(k, {})) for k in ("things", "beaten", "reached", "talked")))
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a saved quest: {e}") from None
        return q


@dataclass
class Ingredients:
    """What a world offers quests: ``people`` who might ask (and be escorted or visited),
    ``places`` to go, ``monsters`` to beat, ``things`` to fetch, ``lost`` things to find (kept
    apart so a quest can put one somewhere), and the ``home`` the asking happens in."""
    people: list[str]
    places: list[str]
    monsters: list[str] = field(default_factory=list)
    things: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=lambda: ["locket", "ledger", "old key", "music box", "letter"])
    home: str = "town"


@dataclass(frozen=True)
class Template:
    """A kind of quest: what it needs from :class:`Ingredients`, its title, offer and stages
    (with ``{giver}``, ``{other}``, ``{place}``, ``{monster}``, ``{thing}``, ``{lost}``,
    ``{count}`` and ``{home}`` filled in), and how generous it is."""
    kind: str
    needs: tuple[str, ...]
    titles: tuple[str, ...]
    offers: tuple[str, ...]
    stages: tuple[tuple[str, str, str, str], ...]          # goal, target slot, count slot, text
    thanks: str = "You've done me a good turn."
    gold: tuple[int, int] = (10, 30)
    count: tuple[int, int] = (1, 1)


#: The usual quests.
TEMPLATES = (
    Template("fetch", ("things",), ("{count} {thing} for {giver}", "{giver}'s {thing}"),
             ("I'm short of {thing}. Could you bring me {count}?",
              "Bring me {count} {thing} and I'll make it worth your while."),
             (("have", "thing", "count", "Gather {count} {thing}"),),
             "Just what I needed.", (10, 25), (2, 5)),
    Template("deliver", ("people",), ("A parcel for {other}", "{giver}'s errand"),
             ("Would you take this to {other}? I can't leave just now.",
              "This needs to reach {other}, and soon."),
             (("talk", "other", "", "Take the parcel to {other}"),),
             "Thank you, that's a weight off.", (5, 15)),
    Template("hunt", ("monsters", "places"), ("Trouble at {place}", "The {monster} problem"),
             ("{monster}s have been coming out of {place}. Thin them out, would you? {count} should do.",
              "We've lost sheep to {monster}s near {place}. Beat {count} of them."),
             (("reach", "place", "", "Go to {place}"), ("beat", "monster", "count", "Beat {count} {monster}s")),
             "That'll keep them away a while.", (25, 60), (3, 6)),
    Template("find", ("places",), ("{giver}'s lost {lost}", "The {lost}"),
             ("I lost my {lost} out by {place}. It means the world to me.",
              "My {lost} went missing near {place}. Could you look?"),
             (("reach", "place", "", "Search {place}"), ("have", "lost", "", "Find the {lost}")),
             "You found it! I'd given it up for lost.", (15, 35)),
    Template("escort", ("people", "places"), ("See {other} safely to {place}", "The road to {place}"),
             ("{other} needs to get to {place}, but the road isn't safe alone.",
              "Would you walk {other} to {place}? I'd go, but my knees."),
             (("talk", "other", "", "Meet {other}"), ("bring", "other", "", "Bring {other} to {place}")),
             "Safe and sound. Thank you.", (20, 45)),
)


def make_quest(ingredients: Ingredients, seed: "random.Random | int | None" = None, kind: str | None = None,
               templates: Iterable[Template] = TEMPLATES, level: int = 1, loot: Any = None, forge: Any = None,
               key: str | None = None) -> Quest:
    """A quest filled from ``ingredients``: a template is picked (of ``kind``, or any the
    ingredients allow), a giver from the people, and the rest to fit. Gold grows with
    ``level``; ``loot`` (a :class:`~hearthglyph.engine.loot.LootTable`) and ``forge`` add a
    found thing to the reward.

    :raises HearthValueError: nothing fits what the ingredients have
    """
    rng = seed if isinstance(seed, random.Random) else random.Random(seed)
    ing = ingredients
    if not ing.people:
        raise HearthValueError("quests need someone to ask")
    have = {"people": len(ing.people) >= 2, "places": bool(ing.places), "monsters": bool(ing.monsters),
            "things": bool(ing.things)}
    pool = [t for t in templates if (kind is None or t.kind == kind) and all(have[n] for n in t.needs)]
    if not pool:
        raise HearthValueError(f"no quest template fits{f' a {kind} quest' if kind else ''}",
                               hint="give the ingredients people, places, monsters and things")
    t = rng.choice(pool)
    giver = rng.choice(ing.people)
    fill = {"giver": giver, "other": rng.choice([p for p in ing.people if p != giver] or [giver]),
            "place": rng.choice(ing.places) if ing.places else ing.home,
            "monster": rng.choice(ing.monsters) if ing.monsters else "rat",
            "thing": rng.choice(ing.things) if ing.things else "firewood",
            "lost": rng.choice(ing.lost), "count": rng.randint(*t.count), "home": ing.home}

    def say(text: str) -> str:
        out = text.format(**fill)
        return out[:1].upper() + out[1:]
    stages = []
    for goal, slot, count, text in t.stages:
        target = str(fill[slot])
        if goal == "bring":
            target = f"{target}@{fill['place']}"
        stages.append(Stage(goal, target, fill["count"] if count == "count" else 1, say(text)))
    gold = round(rng.randint(*t.gold) * (1 + 0.25 * (level - 1)))
    reward = []
    if loot is not None and forge is not None:
        found = loot.roll(forge, rng, level)
        reward = [x.name for x in found]
        gold += found.gold
    return Quest(key or f"{t.kind}-{rng.randrange(1 << 24):06x}", say(rng.choice(t.titles)), giver, stages,
                 say(rng.choice(t.offers)), t.thanks, gold, reward, t.kind, place=fill["place"])


class QuestBoard:
    """A town's notices: ``n`` different quests (different givers where it can) from
    :func:`make_quest`."""

    def __init__(self, ingredients: Ingredients, n: int = 4, seed: int = 0, level: int = 1, loot: Any = None,
                 forge: Any = None, templates: Iterable[Template] = TEMPLATES):
        templates = tuple(templates)
        rng = random.Random(seed)
        self.quests: list[Quest] = []
        givers: set[str] = set()
        for _ in range(n * 10):
            if len(self.quests) >= n:
                break
            q = make_quest(ingredients, rng, templates=templates, level=level, loot=loot, forge=forge)
            if q.giver in givers and len(givers) < len(ingredients.people):
                continue
            givers.add(q.giver)
            self.quests.append(q)

    def __iter__(self):
        return iter(self.quests)

    def __len__(self):
        return len(self.quests)

    def update(self, progress: Progress) -> list[str]:
        out: list[str] = []
        for q in self.quests:
            out += q.update(progress)
        return out


__all__ = ["GOALS", "Ingredients", "Progress", "Quest", "QuestBoard", "STATES", "Stage", "TEMPLATES", "Template",
           "make_quest"]
