"""The computer's side in a strategy game: a :class:`Commander` plays one team on a
:class:`~hearthglyph.engine.rts.Field`.

It plays by the same rules as a player, through the same calls (``produce``, ``place``,
``command``), sees only what its units see and pays for everything. Every so often it thinks:

- **builds**: works down its build order (power plants first when power's low), placing each
  building near its base with room to walk round;
- **earns**: keeps its harvesters at work, and makes more when it can;
- **musters**: keeps its barracks and factory making units from its mix, saving for buildings;
- **scouts**: sends a quick unit to look for the other side, and again now and then;
- **attacks**: once its army at the gathering point is as big as the next wave, sends it at
  the nearest enemy building it knows of (or where it guesses their base is), and makes the next
  wave bigger;
- **defends**: turns everyone at home on enemies who come near its buildings.

    field = skirmish()
    them = Commander(field, team=2, level=3)
    while ...:
        field.step(dt)
        them.update(dt)

:data:`LEVELS` sets how quickly it thinks and how hard it pushes, from 1 (gentle) to 5.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field as _field

from ..errors import HearthValueError
from .rts import Field, Unit
from ..term.words import translated

BUILD_ORDER = ("plant", "barracks", "refinery", "plant", "factory", "turret", "barracks", "plant",
               "turret", "refinery", "plant", "armory", "turret")
SUPERWEAPONS = ("spire",)           # built once its build order's done, if there's money to spare
MIX = (("soldier", 4), ("ranger", 3), ("tank", 3), ("lancer", 2), ("rocketeer", 2), ("scout", 1))
DANGER = 9.0                        # enemies this near one of its buildings mean defending


@dataclass(frozen=True)
class Level:
    """How a :class:`Commander` plays.

    :param think: seconds between its turns of thought
    :param first: seconds before its first attack, however big its army
    :param wave: units in its first wave; ``grow`` more each wave after
    :param harvesters: harvesters it keeps for each refinery
    :param reserve: money it keeps back for buildings before making units
    :param build: how far down its build order it goes (0 to 1)
    """
    think: float
    first: float
    wave: int
    grow: int
    harvesters: int
    reserve: int
    build: float


LEVELS = {
    1: Level(think=2.0, first=300.0, wave=4, grow=1, harvesters=1, reserve=600, build=0.5),
    2: Level(think=1.4, first=240.0, wave=5, grow=2, harvesters=1, reserve=500, build=0.65),
    3: Level(think=1.0, first=180.0, wave=6, grow=2, harvesters=2, reserve=400, build=0.8),
    4: Level(think=0.7, first=150.0, wave=7, grow=3, harvesters=2, reserve=300, build=1.0),
    5: Level(think=0.5, first=120.0, wave=8, grow=3, harvesters=3, reserve=200, build=1.0),
}


@dataclass
class Commander:
    """The computer playing ``team`` on ``field`` at ``level`` (1 to 5, or a :class:`Level`).

    :param order: buildings in the order it puts them up (a name twice means two of them)
    :param mix: kinds of unit it makes, with how often
    """
    field: Field
    team: int
    level: int | Level = 3
    order: tuple[str, ...] = BUILD_ORDER
    mix: tuple[tuple[str, int], ...] = MIX
    seed: int = 1
    waves: int = 0                                     # attacks sent
    known: dict[int, tuple[float, float, str]] = _field(default_factory=dict)   # enemy buildings seen
    log: list[str] = _field(default_factory=list)       # what it decided, newest last
    _clock: float = 0.0
    _scouted: float = -math.inf
    _wave_ids: set[int] = _field(default_factory=set)
    _defending: bool = False
    saving: int = 0

    def __post_init__(self):
        if isinstance(self.level, int):
            if self.level not in LEVELS:
                raise HearthValueError("levels go from 1 to 5", value=self.level)
            self.play = LEVELS[self.level]
        else:
            self.play = self.level
        for name in self.order:
            self.field.kind(name)
        for name, weight in self.mix:
            self.field.kind(name)
            if weight <= 0:
                raise HearthValueError("each kind in the mix needs a weight above 0", value=name)
        self.rng = random.Random(self.seed)

    # ----------------------------------------------------------------- looking
    def mine(self) -> list[Unit]:
        return self.field.alive(self.team)

    def buildings(self) -> list[Unit]:
        return [u for u in self.mine() if u.kind.building]

    def army(self) -> list[Unit]:
        """Its fighting units (not harvesters or buildings)."""
        return [u for u in self.mine() if not u.kind.building and not u.kind.carry and u.kind.damage > 0]

    def base(self) -> tuple[float, float] | None:
        """The middle of its buildings (its yard's, if it has one)."""
        yard = next((b for b in self.buildings() if b.kind.name == "yard"), None)
        if yard is not None:
            return yard.at
        bs = self.buildings()
        if not bs:
            units = self.mine()
            return units[0].at if units else None
        return (sum(b.x for b in bs) / len(bs), sum(b.y for b in bs) / len(bs))

    def guess(self) -> tuple[float, float]:
        """Where the other side's base probably is: across the map from its own."""
        f = self.field
        home = self.base() or (f.width / 2, f.height / 2)
        return (f.width - home[0], home[1])

    def target(self) -> tuple[float, float]:
        """What to attack: the nearest enemy building it knows of, or its guess."""
        home = self.base() or (0.0, 0.0)
        if self.known:
            x, y, _ = min(self.known.values(), key=lambda k: math.dist(home, (k[0], k[1])))
            return (x, y)
        return self.guess()

    def rally(self) -> tuple[float, float]:
        """Where it gathers its army: out from its base towards the other side."""
        home = self.base() or self.guess()
        there = self.target()
        d = math.dist(home, there) or 1.0
        step = min(8.0, d / 3)
        x, y = home[0] + (there[0] - home[0]) / d * step, home[1] + (there[1] - home[1]) / d * step
        spots = self.field.spots((x, y), 1)
        return spots[0] if spots else home

    def _say(self, text: str) -> None:
        self.log.append(f"{int(self.field.time) // 60}:{int(self.field.time) % 60:02d} {translated(text)}")
        del self.log[:-40]

    # ------------------------------------------------------------------ think
    def update(self, dt: float) -> None:
        """Call once a frame (or step) with the time gone by; it thinks every ``play.think``
        seconds."""
        self._clock += dt
        if self._clock < self.play.think:
            return
        self._clock = 0.0
        self.think()

    def think(self) -> None:
        """One turn of thought: remember, defend, build, earn, muster, scout, attack."""
        if not self.mine():
            return
        self.saving = 0                                  # for the next building or harvester
        self._remember()
        self._defend()
        self._build()
        self._earn()
        self._muster()
        self._scout()
        self._attack()
        self._strike()

    def _strike(self) -> None:
        """Fire any charged superweapon where it hurts them most and its own side least: at the
        thickest of their buildings it knows of and their units it can see."""
        f, team = self.field, self.team
        ready = [u for u in self.mine() if f.ready_to_strike(u)]
        if not ready:
            return
        theirs = [(x, y, 3.0) for x, y, _ in self.known.values()]
        theirs += [(u.x, u.y, 1.0) for u in f.alive() if u.team != team and not u.kind.building and f.sees(team, u)]
        ours = [(u.x, u.y) for u in f.alive(team)]
        for spire in ready:
            reach = spire.kind.blast + 1

            def worth(spot: tuple[float, float]) -> float:
                gain = sum(w for x, y, w in theirs if math.dist(spot, (x, y)) <= reach)
                loss = sum(2.0 for x, y in ours if math.dist(spot, (x, y)) <= reach)
                return gain - loss
            spots = [(x, y) for x, y, _ in theirs]
            if not spots:
                return
            best = max(spots, key=lambda p: (worth(p), -p[0], -p[1]))
            if worth(best) >= 3.0:
                f.strike(spire, best)
                self._say(f"struck at {best[0]:.0f},{best[1]:.0f}")

    def _remember(self) -> None:
        f = self.field
        alive = {u.id for u in f.alive()}
        for u in f.alive():
            if u.team != self.team and u.kind.building and f.sees(self.team, u):
                self.known[u.id] = (u.x, u.y, u.kind.name)
        for uid, (x, y, _) in list(self.known.items()):
            if uid not in alive and f.visible(self.team, x, y):
                del self.known[uid]

    def _threats(self) -> list[Unit]:
        f = self.field
        mine = self.buildings()
        return [u for u in f.alive() if u.team != self.team and not u.kind.building and f.sees(self.team, u)
                and any(u.distance(b) <= DANGER for b in mine)]

    def _defend(self) -> None:
        threats = self._threats()
        home = [u for u in self.army() if u.id not in self._wave_ids]
        if threats and home:
            mid = (sum(t.x for t in threats) / len(threats), sum(t.y for t in threats) / len(threats))
            idle = [u for u in home if u.order is None or u.order.kind in ("move", "guard")]
            if idle:
                self.field.command(idle, "attack_move", at=mid)
                if not self._defending:
                    self._say(f"defending against {len(threats)}")
            self._defending = True
        elif self._defending:
            self._defending = False
            back = [u for u in home if u.order is None]
            if back:
                self.field.command(back, "move", at=self.rally())

    # ----------------------------------------------------------------- build
    def wants(self) -> str | None:
        """The next building it means to put up, or None."""
        f, team = self.field, self.team
        if f.low_power(team) and "plant" in f.kinds and not self._making("plant"):
            return "plant"
        have: dict[str, int] = {}
        for b in self.buildings():
            have[b.kind.name] = have.get(b.kind.name, 0) + 1
        for name in f.ready.get(team, []):
            have[name] = have.get(name, 0) + 1
        for b in self.buildings():
            for name in b.queue:
                if f.kind(name).building:
                    have[name] = have.get(name, 0) + 1
        seen: dict[str, int] = {}
        upto = max(1, round(len(self.order) * self.play.build))
        for name in self.order[:upto]:
            seen[name] = seen.get(name, 0) + 1
            if have.get(name, 0) < seen[name]:
                return name
        return None

    def _making(self, name: str) -> bool:
        return name in self.field.ready.get(self.team, []) or any(name in b.queue for b in self.buildings())

    def _build(self) -> None:
        f, team = self.field, self.team
        for name in list(f.ready.get(team, [])):
            spot = self.site(name)
            if spot is not None:
                f.place(team, name, *spot)
                self._say(f"placed a {name}")
        name = self.wants()
        if name is None:
            self._luxury()
            return
        maker = next((b for b in self.buildings() if name in b.kind.builds and not b.queue), None)
        if maker is not None and not f.why_not(team, name, maker):
            f.produce(maker, name)
            self._say(f"building a {name}")
        elif maker is not None:
            self.saving += f.kind(name).cost

    def _luxury(self) -> None:
        """With its whole build order up (at the top levels), a superweapon, if it's rich."""
        f, team = self.field, self.team
        if self.play.build < 1.0:
            return
        for name in SUPERWEAPONS:
            if name not in f.kinds or self._making(name) or any(b.kind.name == name for b in self.buildings()):
                continue
            k = f.kind(name)
            maker = next((b for b in self.buildings() if name in b.kind.builds and not b.queue), None)
            if maker is not None and f.money.get(team, 0) - self.play.reserve >= k.cost + 1000 \
                    and not f.why_not(team, name, maker):
                f.produce(maker, name)
                self._say(f"building a {name}")
            return

    def site(self, name: str) -> tuple[int, int] | None:
        """Where to put a ready building: near its base, with a tile of room all round so units
        can still get about; turrets out towards the other side."""
        f, team = self.field, self.team
        k = f.kind(name)
        home = self.base()
        if home is None:
            return None
        aim = self.target() if k.damage > 0 and not k.charge else home
        best, far = None, math.inf
        hx, hy = int(home[0]), int(home[1])
        for r in range(2, 14):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    x, y = hx + dx, hy + dy
                    if f.can_place(team, name, x, y) or not self._roomy(x, y, k.size):
                        continue
                    mid = (x + k.size[0] / 2, y + k.size[1] / 2)
                    score = math.dist(mid, aim) + (0.0 if k.damage > 0 else 0.3 * math.dist(mid, home))
                    if score < far:
                        best, far = (x, y), score
            if best is not None and k.damage <= 0:
                return best
        return best

    def _roomy(self, x: int, y: int, size: tuple[int, int]) -> bool:
        f = self.field
        for j in range(-1, size[1] + 1):
            for i in range(-1, size[0] + 1):
                if (0 <= i < size[0] and 0 <= j < size[1]):
                    continue
                c = (x + i, y + j)
                if c in f.taken or f.tile(*c) == "*":
                    return False
        return True

    # ------------------------------------------------------------- economy
    def _earn(self) -> None:
        f, team = self.field, self.team
        harvesters = [u for u in self.mine() if u.kind.carry]
        for h in harvesters:
            if h.order is None:
                f.command([h], "harvest")
        refineries = sum(1 for b in self.buildings() if b.kind.refinery)
        want = refineries * self.play.harvesters
        coming = sum(1 for b in self.buildings() for n in b.queue if f.kind(n).carry)
        if len(harvesters) + coming >= want:
            return
        for b in self.buildings():
            name = next((n for n in b.kind.builds if f.kind(n).carry), None)
            if not name:
                continue
            if not b.queue and not f.why_not(team, name, b):
                f.produce(b, name)
                self._say("making a harvester")
            else:
                self.saving += f.kind(name).cost
            return

    def _muster(self) -> None:
        f, team = self.field, self.team
        spare = f.money.get(team, 0) - self.saving - self.play.reserve
        rally = self.rally()
        for b in self.buildings():
            if b.rally is None or math.dist(b.rally, rally) > 3:
                b.rally = rally
            if len(b.queue) >= 2:
                continue
            choices = [(n, w) for n, w in self.mix if n in b.kind.builds and not f.why_not(team, n, b)
                       and f.kind(n).cost <= spare]
            if not choices:
                continue
            name = self.rng.choices([n for n, _ in choices], [w for _, w in choices])[0]
            f.produce(b, name)
            spare -= f.kind(name).cost

    # ----------------------------------------------------------------- scout
    def _scout(self) -> None:
        f = self.field
        if f.time - self._scouted < (90.0 if self.known else 40.0):
            return
        quick = sorted((u for u in self.army() if u.order is None or u.order.kind == "move"),
                       key=lambda u: (-u.kind.speed, u.id))
        if not quick:
            return
        scout = quick[0]
        aim = self._unexplored() or self.guess()
        f.command([scout], "move", at=aim)
        self._scouted = f.time
        self._say(f"scouting with a {scout.kind.name}")

    def _unexplored(self) -> tuple[float, float] | None:
        """An open tile it hasn't seen, nearest its guess of the other base."""
        f = self.field
        guess = self.guess()
        best, far = None, math.inf
        for y in range(1, f.height - 1, 3):
            for x in range(1, f.width - 1, 3):
                if f.walkable(x, y) and not f.explored(self.team, x, y):
                    d = math.dist((x, y), guess)
                    if d < far:
                        best, far = (x + 0.5, y + 0.5), d
        return best

    # ---------------------------------------------------------------- attack
    def wave_size(self) -> int:
        return self.play.wave + self.play.grow * self.waves

    def _attack(self) -> None:
        f = self.field
        alive = {u.id for u in self.army()}
        self._wave_ids &= alive
        if self._wave_ids:                               # a wave is out: keep it going
            out = [f.by_id(i) for i in self._wave_ids]
            idle = [u for u in out if u is not None and u.order is None and u.fighting is None]
            if idle:
                f.command(idle, "attack_move", at=self.target())
            return
        if self._defending or f.time < self.play.first and self.waves == 0 and \
                len(self.army()) < self.wave_size() * 2:
            return
        home = [u for u in self.army() if u.order is None or u.order.kind == "move"]
        if len(home) < self.wave_size():
            return
        there = self.target()
        f.command(home, "attack_move", at=there, formation="box")
        self._wave_ids = {u.id for u in home}
        self.waves += 1
        self._say(f"wave {self.waves}: {len(home)} attacking")


__all__ = ["BUILD_ORDER", "DANGER", "LEVELS", "MIX", "Commander", "Level"]
