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
- ``build``: side ``team`` has ``count`` of ``kind``;
- ``hold``: (tower defence) enemies that get within ``area`` are gone, and counted; the
  objective fails when ``amount`` of them have got through. It's never done by itself: a trigger
  completes it, or the mission's won by another objective or a ``win``.

An objective can be ``optional`` (the mission's won without it) and ``hidden`` (not shown, nor
needed, until a trigger reveals it). The mission's won when every needed objective is done (what
must be protected only needs to last till then), and lost when a needed one fails or the player
has nothing left.

A trigger fires once ``when`` all holds (``time``: seconds gone; ``every``: so many seconds, over
and over; ``enters``: ``{"area": [x, y, r], "team": 1, "kind": ...}``; ``destroyed``: a tag
gone; ``done`` or ``failed``: an objective's id; ``fewer``: ``{"team": 2, "than": 5, "kind":
...}``), then does each of ``then``: ``say`` (words for the player), ``spawn`` (``{"kind",
"team", "at": [x, y], "count", "tag", "attack": [x, y]}`` or ``"move"``, and ``"gap"``: seconds
between each, for a wave that trickles in), ``give`` (``{"team",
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
from .rts import (ABOUT, KINDS, MONEY, SKIRMISH_MAP, VERSUS, BattleMap, Field, Placed, UnitKind, about_from_data,
                  resources_from_data, rules_from_data, rules_to_data, terrain_from_data)
from ..term.words import translated

OBJECTIVES = ("destroy", "protect", "survive", "reach", "gather", "build", "hold")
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
                "reach": self.area is not None, "gather": self.amount > 0, "build": self.what and self.amount > 0,
                "hold": self.area is not None and self.amount > 0}
        if not need[self.kind]:
            raise HearthValueError(f"the objective {self.id!r} is missing what it's about",
                                   hint={"destroy": "a tag or a team", "protect": "a tag", "survive": "seconds",
                                         "reach": "an area", "gather": "an amount",
                                         "build": "a kind and a count", "hold": "an area and lives"}[self.kind])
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
    :param bounty: the share of what a beaten enemy cost (in money) the player's paid for it
    :param anywhere: the player can build anywhere, not only near their buildings
    :param no_build: kinds of ground (their keys) nothing may be built on (``"="``: the road)
    :param fog: whether there's fog of war
    """
    title: str
    battle: BattleMap
    objectives: list[Objective]
    triggers: list[Trigger] = _field(default_factory=list)
    briefing: str = ""
    player: int = 1
    computer: dict[int, int] = _field(default_factory=dict)
    rules: dict | None = None
    bounty: float = 0.0
    anywhere: bool = False
    no_build: str = ""
    fog: bool = True

    def __post_init__(self):
        if self.bounty < 0:
            raise HearthValueError("a bounty is a share of 0 or more", value=self.bounty)
        ids = [o.id for o in self.objectives]
        if len(set(ids)) != len(ids):
            raise HearthValueError("two objectives share an id")
        if not any(not o.optional and o.kind not in ("protect", "hold") for o in self.objectives) and \
                not any("win" in a for t in self.triggers for a in t.then):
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
        for key, default in (("bounty", 0.0), ("anywhere", False), ("no_build", ""), ("fog", True)):
            if getattr(self, key) != default:
                data[key] = getattr(self, key)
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
                       data.get("rules"), float(data.get("bounty", 0.0)), bool(data.get("anywhere", False)),
                       str(data.get("no_build", "")), bool(data.get("fog", True)))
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
    :param fog: fog of war or not (the mission's say, if None)
    """

    def __init__(self, mission: Mission, seed: int = 1, on_event: Callable[[str, dict], None] | None = None,
                 on_say: Callable[[str], None] | None = None, fog: bool | None = None):
        self.mission = mission
        rules = mission.rules
        kinds = versus = terrain = resources = None
        self.about = {}
        if rules is not None:
            kinds, versus = rules_from_data(rules)
            terrain, resources, self.about = terrain_from_data(rules), resources_from_data(rules), about_from_data(rules)
        self.on_event = on_event
        fog = mission.fog if fog is None else fog
        self.field: Field = mission.battle.field(kinds, versus, seed=seed, on_event=self._heard, fog=fog,
                                                 terrain=terrain, resources=resources)
        f = self.field
        if mission.anywhere:
            f.near_base = None
        f.no_build = {(x, y) for y, row in enumerate(f.rows) for x, c in enumerate(row) if c in mission.no_build}
        self.leaked = {o.id: 0 for o in mission.objectives if o.kind == "hold"}
        self.pending: list[tuple[float, dict]] = []             # units still to come in, and when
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

    def _heard(self, name: str, data: dict) -> None:
        if name == "died" and self.mission.bounty:
            by, u = data.get("by"), data["unit"]
            if by is not None and by.team == self.player and u.team != self.player and u.kind.cost:
                self.field.give(self.player, MONEY, int(u.kind.cost * self.mission.bounty))
        if self.on_event is not None:
            self.on_event(name, data)

    def note(self, o: Objective) -> str:
        """A few words on how an objective's going (``"3/10 through"`` for a hold), or ""."""
        if o.kind == "hold":
            return f"{self.leaked[o.id]}/{int(o.amount)} through"
        return ""

    def step(self, dt: float) -> None:
        f = self.field
        while self.pending and self.pending[0][0] <= f.time:
            self._put(self.pending.pop(0)[1])
        f.step(dt)
        for o in self.mission.objectives:
            if o.kind == "hold" and not self.status[o.id]:
                x, y, r = o.area
                for u in f.alive():
                    if u.team != self.player and not u.kind.building and (u.x - x) ** 2 + (u.y - y) ** 2 <= r * r:
                        u.hp = 0
                        self.leaked[o.id] += 1
                        if self.on_event is not None:
                            self.on_event("through", {"unit": u, "objective": o.id, "count": self.leaked[o.id]})
        for c in self.commanders.values():
            c.update(dt)
        if not self.result and f.time - self._looked >= CHECK_EVERY:
            self._looked = f.time
            self.check()

    def say(self, text: str) -> None:
        text = translated(text)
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
        elif needed and all(self.status[o.id] == "done" for o in needed if o.kind not in ("protect", "hold")) \
                and any(o.kind not in ("protect", "hold") for o in needed):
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
        if o.kind == "hold":
            return "failed" if self.leaked[o.id] >= o.amount else ""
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
        """Units put down by a trigger, round ``at``, and sent on if it says where; with a ``gap``,
        one at a time, that many seconds apart, each sent on by itself."""
        gap = float(arg.get("gap", 0))
        if gap > 0:
            one = {**arg, "count": 1, "gap": 0}
            for i in range(int(arg.get("count", 1))):
                self.pending.append((self.field.time + i * gap, one))
            self.pending.sort(key=lambda p: p[0])
            return []
        return self._put(arg)

    def _put(self, arg: dict) -> list:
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


TOWERS = {k.name: k for k in (
    UnitKind("workshop", "W", hp=1500, speed=0, reach=1.0, damage=0, sight=7, size=(2, 2), cost=0, time=1,
             builds=("watchtower", "cannon", "boltcaster"), armour="building", title="Workshop",
             role="structure", about="Builds towers, quickly."),
    UnitKind("watchtower", "i", hp=200, speed=0, reach=5.0, damage=7, every=0.6, sight=6, cost=150, time=2,
             weapon="arrow", armour="building", shot_speed=16, title="Watchtower", role="defence",
             about="Cheap and quick: arrows at anything on foot."),
    UnitKind("cannon", "o", hp=300, speed=0, reach=4.5, damage=34, every=2.2, sight=6, cost=350, time=3,
             weapon="shell", armour="building", shot_speed=10, splash=1.2, title="Cannon", role="defence",
             about="Shells that break up a crowd on the road."),
    UnitKind("boltcaster", "q", hp=300, speed=0, reach=6.5, damage=60, every=2.5, sight=7, cost=550, time=4,
             weapon="bolt", armour="building", shot_speed=20, title="Boltcaster", role="defence",
             about="Long-reaching bolts that go through armour."),
)}


PAY = 250                           # what the sample defence pays at each wave, besides bounties


def defence_rules() -> dict:
    """Rules for tower defence: hearthglyph's own kinds, with a workshop that builds towers fast."""
    return rules_to_data({**KINDS, **TOWERS}, VERSUS, ABOUT)


def _long_road() -> tuple[list[str], tuple[int, int], tuple[int, int]]:
    """The long road: a road winding east to west three times through rock, with ground to
    build on beside it; where the enemy comes in, and the gate."""
    W, H = 70, 25
    grid = [["#"] * W for _ in range(H)]
    legs = ((3, 1, 68), (12, 4, 65), (21, 1, 65))          # row, from x, to x
    for row, x0, x1 in legs:
        for y in range(max(1, row - 3), min(H - 1, row + 4)):
            for x in range(x0, x1 + 1):
                grid[y][x] = "."
    road = [(x, 3) for x in range(68, 3, -1)] + [(4, y) for y in range(3, 12)] + \
        [(x, 12) for x in range(4, 66)] + [(65, y) for y in range(12, 21)] + [(x, 21) for x in range(65, 0, -1)]
    for x, y in road:
        grid[y][x] = "="
    return ["".join(r) for r in grid], (68, 3), (1, 21)


def sample_defence() -> Mission:
    """The sample tower defence, "The long road": six waves down a winding road to your gate,
    and ten may get through."""
    rows, start, gate = _long_road()
    battle = BattleMap(rows, [Placed("workshop", 1, 3, 22, tag="workshop")], {1: 500, 2: 0}, "The long road",
                       "A road that winds three times through the rocks to your gate.")
    go = list(gate)

    def wave(t: float, words: str, *groups: tuple[str, int, float]) -> Trigger:
        return Trigger({"time": t}, [{"say": words}, {"give": {"team": 1, "amount": PAY}}] + [
            {"spawn": {"kind": kind, "team": 2, "at": list(start), "count": n, "gap": gap, "move": go}}
            for kind, n, gap in groups], f"wave at {t:g}")
    waves = [wave(12, "First wave: soldiers on the road.", ("soldier", 8, 1.2)),
             wave(45, "Second wave: soldiers, with scouts running ahead.", ("scout", 4, 0.8), ("soldier", 10, 1.0)),
             wave(80, "Third wave: rangers among them.", ("soldier", 10, 1.0), ("ranger", 6, 1.4)),
             wave(115, "Fourth wave: lancers, quick and hard to stop.", ("lancer", 6, 1.5)),
             wave(150, "Fifth wave: tanks!", ("tank", 4, 2.5), ("soldier", 12, 0.8)),
             wave(190, "The last wave: everything they have left.", ("tank", 6, 2.0), ("lancer", 6, 1.5),
                  ("hover", 6, 1.0))]
    return Mission(
        "The long road", battle,
        [Objective("gate", "hold", "Let no more than ten through the gate", area=(gate[0] + 0.5, gate[1] + 0.5, 1.6),
                   amount=10)],
        waves + [Trigger({"time": 4}, [{"say": "Choose the workshop (b), pick a tower, and put it beside the road."}]),
                 Trigger({"time": 220, "fewer": {"team": 2, "than": 1}}, [{"win": "The road is quiet. You held it."}],
                         "won")],
        "They're coming down the long road in six waves. Your workshop builds towers fast: put "
        "them on the ground beside the road (not on it), and they'll shoot what passes. Each wave "
        "pays you 250, and every enemy beaten a quarter of what it cost; let more than ten through "
        "the gate and it's lost.",
        1, {}, defence_rules(), bounty=0.25, anywhere=True, no_build="=", fog=False)


__all__ = ["ACTIONS", "CHECK_EVERY", "CONDITIONS", "OBJECTIVES", "Mission", "MissionRun", "Objective", "Trigger",
           "TOWERS", "defence_rules", "load_mission", "sample_defence", "sample_mission", "save_mission"]
