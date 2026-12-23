"""Missions for real-time strategy: a map, a briefing, objectives and triggers, as data.

A :class:`Mission` says what to play on (a :class:`~hearthglyph.engine.rts.BattleMap`, whose
things can carry tags), which side is the player's, which sides the computer plays and how well,
what to tell the player first (the briefing), what they must do (objectives) and what happens
along the way (triggers). :class:`MissionRun` plays one: it steps the field and the computer's
sides, checks the triggers and objectives, and says when it's won or lost.

Objectives (``kind``):

- ``destroy``: everything with ``tag`` gone, or every building of side ``team`` (of ``kind``, if
  named);
- ``protect``: whatever has ``tag`` must live (lost, the objective fails);
- ``survive``: last ``seconds``;
- ``reach``: one of side ``team``'s units (of ``kind``, if named) gets within ``area`` (``[x, y,
  radius]``);
- ``gather``: side ``team`` holds ``amount`` of ``store``;
- ``build``: side ``team`` has ``count`` of ``kind``.

An objective can be ``optional`` (the mission's won without it) and ``hidden`` (not shown, nor
needed, until a trigger reveals it). The mission's won when every needed objective is done (what
must be protected only needs to last till then), and lost when a needed one fails or the player
has nothing left.

A trigger fires once ``when`` all holds (``time``: seconds gone; ``every``: so many seconds, over
and over; ``enters``: ``{"area": [x, y, r], "team": 1, "kind": ...}``; ``destroyed``: a tag
gone; ``done`` or ``failed``: an objective's id; ``fewer``: ``{"team": 2, "than": 5, "kind":
...}``), then does each of ``then``: ``say`` (words for the player), ``spawn`` (``{"kind",
"team", "at": [x, y], "count", "tag", "attack": [x, y]}`` or ``"move"``), ``give`` (``{"team",
"store", "amount"}``), ``reveal``, ``complete`` or ``fail`` (an objective's id), ``level``
(``{"team", "level"}``: how well the computer plays it), ``win`` or ``lose`` (words).
"""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field as _field
from pathlib import Path

from ..errors import CorruptSaveError, HearthValueError, StorageError
from .commander import Commander
from .rts import (MONEY, SKIRMISH_MAP, BattleMap, Field, Placed, about_from_data, resources_from_data,
                  rules_from_data, terrain_from_data)

OBJECTIVES = ("destroy", "protect", "survive", "reach", "gather", "build")
CONDITIONS = ("time", "every", "enters", "destroyed", "done", "failed", "fewer")
ACTIONS = ("say", "spawn", "give", "reveal", "complete", "fail", "level", "win", "lose")
CHECK_EVERY = 0.25                  # seconds between looking at triggers and objectives


@dataclass
class Objective:
    """Something the player must (or may) do; see the module's notes for each ``kind``."""
    id: str
    kind: str
    text: str
    team: int = 0
    tag: str = ""
    what: str = ""                  # a kind of unit (destroy, reach, build) or a store (gather)
    amount: float = 0               # seconds (survive), how much (gather), how many (build)
    area: tuple[float, float, float] | None = None
    optional: bool = False
    hidden: bool = False

    def __post_init__(self):
        if self.kind not in OBJECTIVES:
            raise HearthValueError(f"no such objective {self.kind!r}", hint=", ".join(OBJECTIVES))
        need = {"destroy": self.tag or self.team, "protect": self.tag, "survive": self.amount > 0,
                "reach": self.area is not None, "gather": self.amount > 0, "build": self.what and self.amount > 0}
        if not need[self.kind]:
            raise HearthValueError(f"the objective {self.id!r} is missing what it's about",
                                   hint={"destroy": "a tag or a team", "protect": "a tag", "survive": "seconds",
                                         "reach": "an area", "gather": "an amount",
                                         "build": "a kind and a count"}[self.kind])
        if self.area is not None:
            if len(self.area) != 3:
                raise HearthValueError("an area is [x, y, radius]", value=self.area)
            self.area = tuple(float(v) for v in self.area)

    def to_data(self) -> dict:
        data: dict = {"id": self.id, "kind": self.kind, "text": self.text}
        for f, default in (("team", 0), ("tag", ""), ("what", ""), ("amount", 0), ("optional", False),
                           ("hidden", False)):
            if getattr(self, f) != default:
                data[f] = getattr(self, f)
        if self.area is not None:
            data["area"] = list(self.area)
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Objective":
        try:
            known = {"id", "kind", "text", "team", "tag", "what", "amount", "area", "optional", "hidden"}
            odd = set(data) - known
            if odd:
                raise CorruptSaveError(f"an objective has fields it doesn't know: {', '.join(sorted(odd))}")
            return cls(**{k: tuple(v) if k == "area" else v for k, v in data.items()})
        except (TypeError, HearthValueError) as e:
            raise CorruptSaveError(f"objective {data.get('id')!r}: {e}") from None


@dataclass
class Trigger:
    """When ``when`` all holds, do ``then`` (once, unless it has ``every``)."""
    when: dict
    then: list
    name: str = ""

    def __post_init__(self):
        if not isinstance(self.when, dict) or not isinstance(self.then, list) or not self.then:
            raise HearthValueError("a trigger is {\"when\": {...}, \"then\": [...]}")
        odd = set(self.when) - set(CONDITIONS)
        if odd:
            raise HearthValueError(f"a trigger can't wait for {', '.join(sorted(odd))}", hint=", ".join(CONDITIONS))
        for action in self.then:
            if not isinstance(action, dict) or len(action) != 1 or next(iter(action)) not in ACTIONS:
                raise HearthValueError(f"a trigger can't {action!r}", hint=", ".join(ACTIONS))

    def to_data(self) -> dict:
        data = {"when": self.when, "then": self.then}
        if self.name:
            data["name"] = self.name
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Trigger":
        try:
            return cls(data["when"], data["then"], str(data.get("name", "")))
        except (KeyError, TypeError, HearthValueError) as e:
            raise CorruptSaveError(f"a trigger doesn't make sense: {e}") from None


@dataclass
class Mission:
    """A mission to play (see the module's notes).

    :param computer: side → how well the computer plays it (1 to 5; 0 for its units only)
    :param rules: a rules file's data (kinds, weapons, ground, resources), or None for
        hearthglyph's own
    """
    title: str
    battle: BattleMap
    objectives: list[Objective]
    triggers: list[Trigger] = _field(default_factory=list)
    briefing: str = ""
    player: int = 1
    computer: dict[int, int] = _field(default_factory=dict)
    rules: dict | None = None

    def __post_init__(self):
        ids = [o.id for o in self.objectives]
        if len(set(ids)) != len(ids):
            raise HearthValueError("two objectives share an id")
        if not any(not o.optional and o.kind != "protect" for o in self.objectives):
            raise HearthValueError("a mission needs an objective to win by: one that isn't optional, nor only "
                                   "something to protect")
        for t in self.triggers:
            for action in t.then:
                (verb, arg), = action.items()
                if verb in ("reveal", "complete", "fail") and arg not in ids:
                    raise HearthValueError(f"a trigger names an objective there isn't: {arg!r}")
            for key in ("done", "failed"):
                if key in t.when and t.when[key] not in ids:
                    raise HearthValueError(f"a trigger waits for an objective there isn't: {t.when[key]!r}")

    def to_data(self) -> dict:
        data = {"title": self.title, "briefing": self.briefing, "player": self.player,
                "computer": {str(k): v for k, v in sorted(self.computer.items())},
                "map": self.battle.to_data(), "objectives": [o.to_data() for o in self.objectives],
                "triggers": [t.to_data() for t in self.triggers]}
        if self.rules is not None:
            data["rules"] = self.rules
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Mission":
        if not isinstance(data, dict) or "map" not in data or "objectives" not in data:
            raise CorruptSaveError("a mission needs a map and objectives")
        try:
            return cls(str(data.get("title", "A mission")), BattleMap.from_data(data["map"]),
                       [Objective.from_data(o) for o in data["objectives"]],
                       [Trigger.from_data(t) for t in data.get("triggers", [])], str(data.get("briefing", "")),
                       int(data.get("player", 1)), {int(k): int(v) for k, v in (data.get("computer") or {}).items()},
                       data.get("rules"))
        except (TypeError, ValueError, AttributeError) as e:
            raise CorruptSaveError(f"the mission doesn't make sense: {e}") from None


def load_mission(path) -> Mission:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path}: {e}") from None
    try:
        return Mission.from_data(json.loads(text))
    except json.JSONDecodeError as e:
        raise CorruptSaveError(f"{path} isn't JSON: {e}") from None


def save_mission(path, mission: Mission) -> None:
    from ..term.store import atomic_write
    atomic_write(path, json.dumps(mission.to_data(), indent=1) + "\n")


class MissionRun:
    """A mission being played. Call :meth:`step` with each step of time; :attr:`result` is ""
    until it's ``"won"`` or ``"lost"``, :attr:`said` holds what triggers have said (and
    ``on_say`` hears each as it comes), :attr:`status` each objective's ``""``, ``"done"`` or
    ``"failed"``.

    :param on_event: passed to the field, as for any :class:`~hearthglyph.engine.rts.Field`
    """

    def __init__(self, mission: Mission, seed: int = 1, on_event: Callable[[str, dict], None] | None = None,
                 on_say: Callable[[str], None] | None = None, fog: bool = True):
        self.mission = mission
        rules = mission.rules
        kinds = versus = terrain = resources = None
        self.about = {}
        if rules is not None:
            kinds, versus = rules_from_data(rules)
            terrain, resources, self.about = terrain_from_data(rules), resources_from_data(rules), about_from_data(rules)
        self.field: Field = mission.battle.field(kinds, versus, seed=seed, on_event=on_event, fog=fog,
                                                 terrain=terrain, resources=resources)
        self.commanders = {team: Commander(self.field, team, level, seed=seed + team)
                           for team, level in mission.computer.items() if level > 0}
        self.status = {o.id: "" for o in mission.objectives}
        self.shown = {o.id for o in mission.objectives if not o.hidden}
        self.fired: set[int] = set()
        self.last: dict[int, float] = {}
        self.said: list[tuple[float, str]] = []
        self.on_say = on_say
        self.result = ""
        self.why = ""
        self._looked = -CHECK_EVERY
        self.tagged = {u.tag for u in self.field.units if u.tag}

    @property
    def player(self) -> int:
        return self.mission.player

    def objectives(self) -> list[tuple[Objective, str]]:
        """The objectives shown so far, with how each stands."""
        return [(o, self.status[o.id]) for o in self.mission.objectives if o.id in self.shown]

    def step(self, dt: float) -> None:
        f = self.field
        f.step(dt)
        for c in self.commanders.values():
            c.update(dt)
        if not self.result and f.time - self._looked >= CHECK_EVERY:
            self._looked = f.time
            self.check()

    def say(self, text: str) -> None:
        self.said.append((self.field.time, text))
        if self.on_say is not None:
            self.on_say(text)

    # ------------------------------------------------------------- checking
    def check(self) -> None:
        for i, t in enumerate(self.mission.triggers):
            every = t.when.get("every")
            if i in self.fired and not every:
                continue
            if every and self.field.time - self.last.get(i, 0.0) < every:
                continue
            if self.holds(t.when):
                self.fired.add(i)
                self.last[i] = self.field.time
                for action in t.then:
                    self.do(action)
                if self.result:
                    return
        for o in self.mission.objectives:
            if not self.status[o.id]:
                self.status[o.id] = self.progress(o)
                if self.status[o.id] and o.id in self.shown:
                    self.say(f"{'Done' if self.status[o.id] == 'done' else 'Failed'}: {o.text}")
        needed = [o for o in self.mission.objectives if not o.optional and o.id in self.shown]
        failed = next((o for o in needed if self.status[o.id] == "failed"), None)
        if failed is not None:
            self.end("lost", f"Failed: {failed.text}")
        elif needed and all(self.status[o.id] == "done" for o in needed if o.kind != "protect") \
                and any(o.kind != "protect" for o in needed):
            self.end("won", "Every objective done.")
        elif not self.field.alive(self.player):
            self.end("lost", "Nothing of yours is left.")

    def holds(self, when: dict) -> bool:
        f = self.field
        if "time" in when and f.time < when["time"]:
            return False
        if "enters" in when:
            e = when["enters"]
            if not self._within(e.get("area"), e.get("team", self.player), e.get("kind", "")):
                return False
        if "destroyed" in when and self._tagged_alive(when["destroyed"]):
            return False
        if "done" in when and self.status.get(when["done"]) != "done":
            return False
        if "failed" in when and self.status.get(when["failed"]) != "failed":
            return False
        if "fewer" in when:
            w = when["fewer"]
            n = sum(1 for u in f.alive(w.get("team", 0) or None)
                    if not w.get("kind") or u.kind.name == w["kind"])
            if n >= w.get("than", 1):
                return False
        return True

    def progress(self, o: Objective) -> str:
        f = self.field
        if o.kind == "destroy":
            if o.tag:
                return "done" if not self._tagged_alive(o.tag) else ""
            left = [u for u in f.alive(o.team) if u.kind.building and (not o.what or u.kind.name == o.what)]
            return "" if left else "done"
        if o.kind == "protect":
            return "failed" if not self._tagged_alive(o.tag) else ""
        if o.kind == "survive":
            return "done" if f.time >= o.amount else ""
        if o.kind == "reach":
            return "done" if self._within(o.area, o.team or self.player, o.what) else ""
        if o.kind == "gather":
            return "done" if f.held(o.team or self.player, o.what or MONEY) >= o.amount else ""
        count = sum(1 for u in f.alive(o.team or self.player) if u.kind.name == o.what)
        return "done" if count >= o.amount else ""

    def _tagged_alive(self, tag: str) -> bool:
        return any(u.tag == tag for u in self.field.alive())

    def _within(self, area, team: int, kind: str = "") -> bool:
        if not area:
            return False
        x, y, r = area
        return any((u.x - x) ** 2 + (u.y - y) ** 2 <= r * r for u in self.field.alive(team)
                   if not u.kind.building and (not kind or u.kind.name == kind))

    # -------------------------------------------------------------- actions
    def do(self, action: dict) -> None:
        (verb, arg), = action.items()
        f = self.field
        if verb == "say":
            self.say(str(arg))
        elif verb == "spawn":
            self.spawn(arg)
        elif verb == "give":
            f.give(int(arg.get("team", self.player)), arg.get("store", MONEY), int(arg.get("amount", 0)))
        elif verb == "reveal":
            if arg not in self.shown:
                self.shown.add(arg)
                o = next(o for o in self.mission.objectives if o.id == arg)
                self.say(f"New objective: {o.text}")
        elif verb in ("complete", "fail"):
            self.status[arg] = "done" if verb == "complete" else "failed"
        elif verb == "level":
            team, level = int(arg["team"]), int(arg["level"])
            if level > 0:
                self.commanders[team] = Commander(f, team, level)
            else:
                self.commanders.pop(team, None)
        elif verb in ("win", "lose"):
            self.end("won" if verb == "win" else "lost", str(arg))

    def spawn(self, arg: dict) -> list:
        """Units put down by a trigger, round ``at``, and sent on if it says where."""
        f = self.field
        n = int(arg.get("count", 1))
        kind = f.kind(arg["kind"])
        at = (float(arg["at"][0]) + 0.5, float(arg["at"][1]) + 0.5)
        made = []
        for spot in f.spots(at, n, kind.moves):
            u = f.add(kind, int(arg.get("team", 2)), *spot)
            u.tag = str(arg.get("tag", ""))
            made.append(u)
        for verb, order in (("attack", "attack_move"), ("move", "move")):
            if verb in arg and made:
                f.command(made, order, at=(float(arg[verb][0]) + 0.5, float(arg[verb][1]) + 0.5))
        return made

    def end(self, result: str, why: str) -> None:
        if not self.result:
            self.result, self.why = result, why
            self.say(why)


def sample_mission() -> Mission:
    """The sample mission on the river crossing: knock down their yard while keeping yours, with
    a raid, a crystal find and reinforcements along the way."""
    things = []
    for t in SKIRMISH_MAP.things:
        tag = {(1, "yard"): "your-yard", (2, "yard"): "their-yard"}.get((t.team, t.kind), "")
        things.append(Placed(t.kind, t.team, t.x, t.y, t.rally, tag))
    battle = BattleMap(list(SKIRMISH_MAP.rows), things, {1: 2000, 2: 1500}, "The river crossing",
                       SKIRMISH_MAP.about)
    return Mission(
        "Hold the crossing", battle,
        [Objective("yard", "destroy", "Knock down their yard, across the river", tag="their-yard"),
         Objective("keep", "protect", "Keep your yard standing", tag="your-yard"),
         Objective("crystal", "gather", "Bring in 300 crystal from the north", what="crystal", amount=300,
                   optional=True, hidden=True)],
        [Trigger({"time": 3}, [{"say": "Build up first: a refinery, then a barracks' worth of soldiers."}]),
         Trigger({"time": 100}, [{"say": "Scouts report a raiding party coming down the north road!"},
                                 {"spawn": {"kind": "soldier", "team": 2, "at": [60, 3], "count": 5,
                                            "attack": [12, 17]}},
                                 {"spawn": {"kind": "ranger", "team": 2, "at": [62, 4], "count": 2,
                                            "attack": [12, 17]}}], "raid"),
         Trigger({"enters": {"area": [53, 2, 5], "team": 1}}, [{"reveal": "crystal"}], "found"),
         Trigger({"done": "crystal"}, [{"say": "The crystal's in: the council sends a tank column."},
                                       {"spawn": {"kind": "tank", "team": 1, "at": [3, 22], "count": 3,
                                                  "move": [16, 20]}}], "reward"),
         Trigger({"fewer": {"team": 2, "than": 6}, "time": 240},
                 [{"say": "They're weakening. Strike now!"}], "weak")],
        "Their base sits across the river, behind the two road bridges. Build up, beat off what "
        "they send, and knock down their yard. Keep yours standing: lose it and it's over. There's "
        "word of crystal in the north, too.",
        1, {2: 2})


__all__ = ["ACTIONS", "CHECK_EVERY", "CONDITIONS", "OBJECTIVES", "Mission", "MissionRun", "Objective", "Trigger",
           "load_mission", "sample_mission", "save_mission"]
