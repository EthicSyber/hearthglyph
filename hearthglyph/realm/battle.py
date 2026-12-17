"""Active-Time Battle engine (Final Fantasy style), UI-agnostic.

Each combatant has an ATB gauge that fills with speed (Haste/Slow modify it).
Enemies act the moment their gauge fills; heroes join the ``ready`` queue and
wait for a :class:`Command`. In *wait* mode gauges pause while the player is in a
sub-menu (``battle.paused = True``); in *active* mode time never stops.

In *turn* mode there are no gauges: the fight goes in rounds, everyone acting once in order of
speed (the hasted twice, the slowed every other round), and the battle waits for each hero's
command. ``speed`` makes time run faster or slower in every mode (in *turn* mode, the pause
between one fighter's turn and the next, :data:`TURN_GAP` seconds at speed 1).

Every action returns :class:`BattleEvent` s describing what happened, which the
UI turns into log lines, damage pop-ups and flashes.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field

from .rpg import (ABILITIES, ABSORB, ITEMS, RESIST, STATUS_EFFECTS, STATUSES, WEAK, Ability, Combatant, Item, Party,
                  gain_exp, is_harmful, status_effects)
from .rules import DEFAULT as DEFAULT_RULES
from .rules import Rules

ATB_FULL = 100.0
#: Battle modes: gauges that keep filling, gauges that wait while you choose, and turns in rounds.
MODES = ("active", "wait", "turn")
#: Seconds (at speed 1) between one fighter's turn and the next in *turn* mode.
TURN_GAP = 0.7


@dataclass
class BattleEvent:
    kind: str                     # damage heal miss status cure ko revive info steal victory defeat fled mp
    text: str
    target: Combatant | None = None
    amount: int = 0
    element: str = "none"
    actor: Combatant | None = None
    cause: str = ""               # what did it: "attack", "ability:ember", "item:potion", "defend" ("" for ticks)


@dataclass
class Command:
    kind: str                     # attack | ability | item | defend | flee
    actor: Combatant
    targets: list[Combatant] = field(default_factory=list)
    ability: str | None = None
    item: str | None = None


@dataclass
class Rewards:
    exp: int = 0
    money: int = 0
    items: list[str] = field(default_factory=list)

    @property
    def gold(self) -> int:
        """The old name for :attr:`money`."""
        return self.money
    messages: list[str] = field(default_factory=list)


class Battle:
    """One fight between the party and a group of enemies (see the module docs for the flow)."""
    def __init__(self, party: Party, enemies: list[Combatant], rng: random.Random | None = None,
                 mode: str = "wait", can_flee: bool = True, speed: float = 1.0, rules: "Rules | None" = None):
        self.rules = rules or DEFAULT_RULES     # every number in the damage maths (see realm.rules)
        self.party = party
        self.heroes = party.members
        self.enemies = enemies
        self.rng = rng or random.Random()
        if mode not in MODES:
            raise ValueError(f"battle mode {mode!r}: one of {', '.join(MODES)}")
        self.mode = mode
        self.round = 0                           # turn mode: the round under way, and who's still to act
        self.order: deque[Combatant] = deque()
        self._gap = 0.0
        self.can_flee = can_flee and not any(e.boss for e in enemies)
        self.speed = speed
        self.ready: deque[Combatant] = deque()
        self.paused = False
        self.outcome: str | None = None  # victory | defeat | fled
        self.turns = 0
        self.rewards: Rewards | None = None
        self.stolen: set[int] = set()
        for c in self.heroes + self.enemies:
            # a head start proportional to speed, with some luck
            c.atb = 0 if not c.alive else min(ATB_FULL * 0.9, c.stat("spd") * 2.5 + self.rng.uniform(0, 30))
            c.statuses.pop("defend", None)
            c.charge = 0.0                                # limit gauges fill afresh in each fight
        self._spending = False

    # ------------------------------------------------------------- queries
    @property
    def living_heroes(self) -> list[Combatant]:
        """Heroes still standing."""
        return [h for h in self.heroes if h.alive]

    @property
    def living_enemies(self) -> list[Combatant]:
        """Enemies still standing."""
        return [e for e in self.enemies if e.alive]

    @property
    def over(self) -> bool:
        """True once there's an outcome."""
        return self.outcome is not None

    def allies_of(self, c: Combatant) -> list[Combatant]:
        """The side ``c`` fights on."""
        return self.heroes if c.is_hero else self.enemies

    def foes_of(self, c: Combatant) -> list[Combatant]:
        """The other side."""
        return self.enemies if c.is_hero else self.heroes

    def target_options(self, actor: Combatant, target_type: str) -> list[list[Combatant]]:
        """Each option is a list of targets (one entry per choice the player can make)."""
        foes = [f for f in self.foes_of(actor) if f.alive]
        allies = self.allies_of(actor)
        if target_type == "enemy":
            return [[f] for f in foes]
        if target_type == "enemies":
            return [foes] if foes else []
        if target_type == "enemy_row":
            rows = [[f for f in foes if f.row == r] for r in ("front", "back")]
            return [r for r in rows if r]
        if target_type == "enemy_spread":
            return [[f] for f in foes]
        if target_type == "ally":
            return [[a] for a in allies if a.alive]
        if target_type == "allies":
            return [[a for a in allies if a.alive]]
        if target_type == "ally_dead":
            return [[a] for a in allies if not a.alive]
        if target_type == "self":
            return [[actor]]
        return []

    # ---------------------------------------------------------- limits
    def limit_for(self, hero: Combatant) -> Ability | None:
        """The hero's limit move, when their gauge is full."""
        from .rpg import LIMITS
        key = LIMITS.get(hero.job or "")
        return ABILITIES[key] if key and hero.is_hero and hero.charge >= 100 and hero.alive else None

    def combo_for(self, hero: Combatant) -> tuple[Ability, Combatant] | None:
        """A combo the hero can make with another charged hero now: the move and the partner."""
        from .rpg import COMBOS
        if not hero.is_hero or hero.charge < 100 or not hero.alive:
            return None
        for other in self.heroes:
            if other is not hero and other.alive and other.charge >= 100 and not other.cannot_act():
                key = COMBOS.get(frozenset({hero.job, other.job}))
                if key:
                    return ABILITIES[key], other
        return None

    def _charge(self, c: Combatant, amount: float) -> None:
        if c.is_hero and c.alive:
            c.charge = min(100.0, c.charge + amount)

    def can_use(self, actor: Combatant, ab: Ability) -> bool:
        """True if ``actor`` has the MP and a valid target for ``ab``."""
        return actor.mp >= ab.mp and bool(self.target_options(actor, ab.target))

    def usable_items(self) -> list[tuple[Item, int]]:
        """``(Item, count)`` for consumables in the inventory."""
        return [(ITEMS[k], n) for k, n in sorted(self.party.inventory.items()) if n > 0
                and ITEMS[k].kind == "consumable"]

    # ---------------------------------------------------------------- time
    def tick(self, dt: float) -> list[BattleEvent]:
        """Advance time. Enemies whose gauge fills act immediately."""
        if self.over or (self.paused and self.mode == "wait"):
            return []
        if self.mode == "turn":
            return self._turn_tick(dt)
        events: list[BattleEvent] = []
        rate = 25.0 * self.speed  # gauge points per second at spd 10
        for c in self.heroes + self.enemies:
            if not c.alive or c.atb >= ATB_FULL:
                continue
            c.atb = min(ATB_FULL, c.atb + dt * rate * (0.5 + c.stat("spd") / 20) * c.speed_factor())
            if c.atb >= ATB_FULL:
                if c.cannot_act():
                    c.atb = 0
                    events += self._lose_turn(c)
                elif c.is_hero:
                    if c not in self.ready:
                        self.ready.append(c)
                else:
                    events += self._enemy_turn(c)
                if self.over:
                    break
        return events

    def _lose_turn(self, c: Combatant) -> list[BattleEvent]:
        """A turn lost to sleep (or a status that ``skip`` s turns)."""
        why = "is fast asleep" if c.has("sleep") else "can't move"
        return self._end_turn_statuses(c) + [BattleEvent("info", f"{c.name} {why}.", c)]

    def _turn_tick(self, dt: float) -> list[BattleEvent]:
        """Turn mode: the next fighter in the round takes their turn (heroes wait for a command)."""
        if self.ready:
            return []
        self._gap -= dt * self.speed
        if self._gap > 0:
            return []
        c = None
        for _ in range(3):
            while self.order and not self.order[0].alive:
                self.order.popleft()
            if self.order:
                c = self.order.popleft()
                break
            self._new_round()
        if c is None:
            return []
        self._gap = TURN_GAP
        if c.cannot_act():
            return self._lose_turn(c)
        if c.is_hero:
            c.atb = ATB_FULL
            self.ready.append(c)
            return []
        return self._enemy_turn(c)

    def _new_round(self) -> None:
        """Turn mode: who acts this round, fastest first (a little luck in it). The hasted come
        round again at the end; the slowed act only every other round."""
        self.round += 1
        fighters = [c for c in self.heroes + self.enemies if c.alive]
        if self.round % 2 == 0:
            fighters = [c for c in fighters if not c.has("slow")]
        def pace(c: Combatant) -> float:
            data = 1.0
            for _k, eff in status_effects(c.statuses):
                data *= eff.speed
            return c.stat("spd") * data * self.rng.uniform(0.9, 1.1)
        order = sorted(fighters, key=pace, reverse=True)
        self.order = deque(order + [c for c in order if c.has("haste")])

    def next_ready(self) -> Combatant | None:
        """The next hero waiting for a command (or None)."""
        while self.ready and (not self.ready[0].alive or self.ready[0].cannot_act()):
            self.ready.popleft()
        return self.ready[0] if self.ready else None

    def skip(self, hero: Combatant) -> None:
        """Rotate a ready hero to the back of the queue (pick another hero first)."""
        if hero in self.ready and len(self.ready) > 1:
            self.ready.remove(hero)
            self.ready.append(hero)

    # ------------------------------------------------------------- actions
    def execute(self, cmd: Command) -> list[BattleEvent]:
        """Carry out a command; returns the events."""
        actor = cmd.actor
        if self.over or not actor.alive:
            return []
        if actor in self.ready:
            self.ready.remove(actor)
        actor.atb = 0
        if self.mode == "turn":
            self._gap = TURN_GAP
        actor.statuses.pop("defend", None)
        self.turns += 1
        ev: list[BattleEvent] = []
        targets = [t for t in cmd.targets if t.alive or cmd.kind in ("item", "ability")]
        if cmd.kind == "attack":
            for t in targets[:1] or self._retarget(actor):
                ev += self._physical(actor, t, ABILITIES["attack"])
        elif cmd.kind == "ability":
            ab = ABILITIES[cmd.ability]  # type: ignore[index]
            if actor.mp < ab.mp:
                ev.append(BattleEvent("info", f"{actor.name} doesn't have enough MP!", actor))
            else:
                actor.mp -= ab.mp
                ev.append(BattleEvent("info", f"{actor.name} uses {ab.name}!", actor, actor=actor))
                ev += self._ability(actor, ab, targets)
        elif cmd.kind == "item":
            ev += self._item(actor, ITEMS[cmd.item], targets)  # type: ignore[index]
        elif cmd.kind == "defend":
            actor.statuses["defend"] = 1
            ev.append(BattleEvent("status", f"{actor.name} braces for impact.", actor))
        elif cmd.kind == "flee":
            ev += self._flee(actor)
        elif cmd.kind == "row":
            actor.row = "back" if actor.row == "front" else "front"
            ev.append(BattleEvent("status", f"{actor.name} steps to the {actor.row} row.", actor))
        elif cmd.kind in ("limit", "combo"):
            ab = ABILITIES[cmd.ability]  # type: ignore[index]
            partner = None
            if cmd.kind == "combo":
                got = self.combo_for(actor)
                partner = got[1] if got and got[0].key == ab.key else None
                if partner is None:
                    return [BattleEvent("info", f"{actor.name} can't make that combo now.", actor)]
            elif self.limit_for(actor) is None or self.limit_for(actor).key != ab.key:
                return [BattleEvent("info", f"{actor.name}'s limit isn't ready.", actor)]
            actor.charge = 0.0
            who = actor.name
            if partner is not None:
                partner.charge = 0.0
                partner.atb = 0
                if partner in self.ready:
                    self.ready.remove(partner)
                who = f"{actor.name} and {partner.name}"
            ev.append(BattleEvent("limit", f"{who}: {ab.name}!", actor, actor=actor))
            self._spending = True                          # a limit's own blows don't refill the gauge
            try:
                ev += self._ability(actor, ab, targets)
            finally:
                self._spending = False
        cause = {"attack": "attack", "ability": f"ability:{cmd.ability}", "item": f"item:{cmd.item}",
                 "defend": "defend", "limit": f"ability:{cmd.ability}",
                 "combo": f"ability:{cmd.ability}"}.get(cmd.kind, "")
        for e in ev:
            e.cause = cause
            if e.actor is None and e.kind != "ko":
                e.actor = actor
        ev += self._aftermath(ev)
        if not self.over:
            ev += self._end_turn_statuses(actor)
            ev += self._aftermath([])                    # poison can wear a foe into its next phase
        self._check_end(ev)
        return ev

    # ------------------------------------------------- phases and reactions
    def _aftermath(self, ev: list[BattleEvent]) -> list[BattleEvent]:
        """What an action sets off: foes reaching a new phase, and reactions to being hit (which
        never set off reactions of their own)."""
        from .tactics import next_phase, reaction_matches
        out: list[BattleEvent] = []
        for c in list(self.enemies) + list(self.heroes):
            ph = next_phase(c)
            while ph is not None:
                out += self._enter_phase(c, ph)
                ph = next_phase(c)
        reacted: set[int] = set()
        for e in ev:
            t = e.target
            if e.kind == "damage" and t is not None and t.alive and t.reactions and id(t) not in reacted \
                    and e.actor is not None and e.actor is not t and t.is_hero != e.actor.is_hero:
                kind, _, key = e.cause.partition(":")
                ab = ABILITIES.get(key) if kind == "ability" else None
                for r in t.reactions:
                    if r.get("when") != "ally_down" and reaction_matches(r["when"], e, ab):
                        if self.rng.random() < r.get("chance", 1.0):
                            reacted.add(id(t))
                            out += self._react(t, r, e.actor)
                        break
            elif e.kind == "ko" and t is not None:
                for a in self.allies_of(t):
                    if a.alive and a is not t and id(a) not in reacted:
                        r = next((r for r in a.reactions if r.get("when") == "ally_down"), None)
                        if r is not None and self.rng.random() < r.get("chance", 1.0):
                            reacted.add(id(a))
                            killer = next((x.actor for x in reversed(ev) if x.kind == "damage" and x.target is t),
                                          e.actor)
                            out += self._react(a, r, killer)
        if out:
            for c in list(self.enemies) + list(self.heroes):  # a counter can wear one down too
                ph = next_phase(c)
                while ph is not None:
                    out += self._enter_phase(c, ph)
                    ph = next_phase(c)
        return out

    def _react(self, c: Combatant, r: dict, attacker: Combatant | None) -> list[BattleEvent]:
        """``c`` answers at once with ``r``'s ability, outside its turn and for no MP."""
        from .tactics import pick_targets
        if self.over:
            return []
        ab = ABILITIES[r["use"]]
        on = r.get("on") or ("attacker" if ab.target == "enemy" else None)
        targets = pick_targets(self, c, on, ab, attacker)
        if not targets and ab.target not in ("enemies", "allies", "self"):
            return []
        ev = [BattleEvent("info", r.get("say") or f"{c.name} counters with {ab.name}!", c, actor=c)]
        if ab.key == "attack":
            ev += self._physical(c, targets[0], ab)
        else:
            ev += self._ability(c, ab, targets)
        for e in ev:
            e.cause = f"ability:{ab.key}" if ab.key != "attack" else "attack"
            if e.actor is None and e.kind != "ko":
                e.actor = c
        return ev

    def _enter_phase(self, c: Combatant, ph: dict) -> list[BattleEvent]:
        """``c`` reaches its next phase: says so, and changes as it says."""
        from .bestiary import BESTIARY, spawn
        c.phase += 1
        ev = [BattleEvent("phase", ph.get("say") or f"{c.name} changes!", c, actor=c)]
        for k, m in (ph.get("stats") or {}).items():
            setattr(c, k, max(1, int(round(getattr(c, k) * m))))
        if ph.get("abilities"):
            c.abilities = list(ph["abilities"])
        if "tactics" in ph:
            c.tactics = list(ph["tactics"])
        if ph.get("status"):
            ev += self._inflict(c, ph["status"], 4)
        for key in ph.get("summon") or []:
            if len([e for e in self.enemies if e.alive]) >= 5 or key not in BESTIARY:
                break
            name = BESTIARY[key].name
            same = sum(1 for e in self.enemies if e.key == key)
            new = spawn(key, suffix=f" {chr(65 + same)}" if same else "")
            new.atb = 0
            self.enemies.append(new)
            ev.append(BattleEvent("info", f"{name} joins the fight!", new, actor=c))
        return ev

    def _retarget(self, actor: Combatant) -> list[Combatant]:
        foes = [f for f in self.foes_of(actor) if f.alive]
        return [self.rng.choice(foes)] if foes else []

    def _physical(self, actor: Combatant, target: Combatant, ab: Ability, scale: float = 1.0) -> list[BattleEvent]:
        """A weapon blow (or claws, or a bite): see :mod:`.rules` for the maths."""
        if not target.alive:
            alt = self._retarget(actor)
            if not alt:
                return []
            target = alt[0]
        r = self.rules
        dtype = actor.attack_type(ab)
        events: list[BattleEvent] = []
        landed = False
        for _ in range(max(1, ab.hits)):
            if not target.alive:
                break
            evade = r.evade_base + max(0, target.stat("spd") - actor.stat("spd")) * r.evade_speed
            if actor.has("blind"):
                evade += r.blind_evade
            if ab.accuracy != 1.0:
                evade = 1 - (1 - min(1.0, evade)) * ab.accuracy
            if self.rng.random() < evade:
                events.append(BattleEvent("miss", f"{actor.name} misses {target.name}.", target, actor=actor))
                continue
            crit = False
            if ab.fixed or ab.percent:
                base = float(ab.fixed) if ab.fixed else target.hp * ab.percent
            else:
                defense = target.stat("defense") * (1 - ab.pierce)
                base = actor.stat("atk") * r.phys_attack - defense * r.phys_defense
                base = (max(1.0, base) * (1 + actor.level * r.phys_level) * ab.power
                        * self.rng.uniform(1 - r.phys_spread, 1 + r.phys_spread))
                crit = self.rng.random() < r.crit_base + actor.stat("luck") * r.crit_luck + ab.crit
                if crit:
                    base *= r.crit_multiplier
            if not (ab.ranged or (ab.key == "attack" and actor.ranged)):
                if actor.row == "back":
                    base *= r.back_out
                if target.row == "back":
                    base *= r.back_in
            base *= scale
            if target.has("protect"):
                base *= r.protect
            base *= self._taken(target, "physical")
            if target.has("defend"):
                base *= r.guard
            dmg = max(1, int(base))
            landed = True
            events += self._apply_damage(actor, target, dmg, "none", crit=crit, dtype=dtype)
        if landed and ab.status and target.alive and self.rng.random() < ab.chance:
            events += self._inflict(target, ab.status, ab.status_turns)
        return events

    def _magic_damage(self, actor: Combatant, target: Combatant, power: float, element: str,
                      ab: Ability | None = None, scale: float = 1.0) -> list[BattleEvent]:
        """A spell's damage: see :mod:`.rules` for the maths."""
        r = self.rules
        if ab is not None and (ab.fixed or ab.percent):
            base = float(ab.fixed) if ab.fixed else target.hp * ab.percent
        else:
            res = target.stat("res") * (1 - (ab.pierce if ab is not None else 0.0))
            base = power + actor.stat("mag") * r.mag_magic - res * r.mag_resist
            base = max(1.0, base) * (1 + actor.level * r.mag_level) * self.rng.uniform(1 - r.mag_spread, 1 + r.mag_spread)
        base *= scale
        if target.has("shell"):
            base *= r.shell
        base *= self._taken(target, "magic")
        if target.has("defend"):
            base *= r.guard
        return self._apply_damage(actor, target, max(1, int(base)), element)

    @staticmethod
    def _taken(target: Combatant, kind: str) -> float:
        """What an adventure's statuses do to the damage ``target`` takes (physical or magic)."""
        mult = 1.0
        for _k, eff in status_effects(target.statuses) if STATUS_EFFECTS else ():
            mult *= eff.taken.get(kind, 1.0)
        return mult

    def affinity(self, target: Combatant, element: str, dtype: str = "") -> float:
        """How ``target`` takes ``element`` (or, for ``"none"``, a physical blow of ``dtype``):
        a multiplier, 0 for immune, or :data:`ABSORB`. Weak and resist mean what the rules say."""
        r = self.rules

        def scaled(v: float, typed: bool) -> float:
            if v == WEAK:
                return r.type_weak if typed else r.weak
            if v == RESIST:
                return r.type_resist if typed else r.resist
            return v
        if element != "none":
            return scaled(target.affinity(element), False)
        parts = [scaled(target.affinities.get("physical", 1.0), False)]
        if dtype:
            parts.append(scaled(target.affinities.get(dtype, 1.0), True))
        if ABSORB in parts:
            return ABSORB
        out = 1.0
        for v in parts:
            out *= v
        return out

    def _apply_damage(self, actor, target: Combatant, dmg: int, element: str, crit: bool = False,
                      dtype: str = "") -> list[BattleEvent]:
        aff = self.affinity(target, element, dtype)
        what = element if element != "none" else (dtype or "blow")
        if aff == ABSORB:
            healed = target.heal(dmg)
            return [BattleEvent("heal", f"{target.name} absorbs the {what} and recovers {healed} HP!",
                                target, healed, element, actor)]
        if aff == 0:
            return [BattleEvent("miss", f"{target.name} is immune to {what}.", target, 0, element, actor)]
        dmg = int(dmg * aff)
        dealt = target.hurt(dmg)
        if dealt > 0 and self.rules.limit_hurt:
            self._charge(target, dealt / max(1, target.max_hp) * 100 * self.rules.limit_hurt)
        if dealt > 0 and actor is not None and actor is not target and not self._spending:
            self._charge(actor, self.rules.limit_hit)
        note = " Critical!" if crit else (" It's super effective!" if aff > 1 else (" It resists." if aff < 1 else ""))
        events = [BattleEvent("damage", f"{target.name} takes {dealt} damage.{note}", target, dealt, element, actor)]
        if target.has("sleep") and target.alive:
            target.statuses.pop("sleep")
            events.append(BattleEvent("cure", f"{target.name} wakes up!", target))
        for k, eff in status_effects(target.statuses) if target.alive else ():
            if eff.wake:
                target.statuses.pop(k)
                events.append(BattleEvent("cure", f"{target.name} shakes off {STATUSES[k][0]}!", target))
        if not target.alive:
            events.append(BattleEvent("ko", f"{target.name} {'falls' if target.is_hero else 'is defeated'}!", target))
            if target in self.ready:
                self.ready.remove(target)
        return events

    def _inflict(self, target: Combatant, status: str, turns: int) -> list[BattleEvent]:
        if status == "poison" and target.affinity("poison") == 0:
            return [BattleEvent("miss", f"{target.name} is immune to poison.", target)]
        eff = STATUS_EFFECTS.get(status)
        if target.boss and (status in ("sleep", "slow") or (eff is not None and eff.skip and eff.harmful)):
            return [BattleEvent("miss", f"{target.name} shrugs it off.", target)]
        fresh = not target.has(status)
        target.statuses[status] = max(turns, target.statuses.get(status, 0))
        name = STATUSES[status][0]
        verb = "is afflicted with" if is_harmful(status) else "gains"
        return [BattleEvent("status", f"{target.name} {verb} {name}." if fresh else f"{target.name}'s {name} is renewed.",
                            target)]

    def _ability(self, actor: Combatant, ab: Ability, targets: list[Combatant]) -> list[BattleEvent]:
        ev: list[BattleEvent] = []
        if ab.target in ("enemies", "allies"):
            targets = [t for t in self.target_options(actor, ab.target)[0]] if self.target_options(actor, ab.target) else []
        scales = {id(t): 1.0 for t in targets}
        if ab.target == "enemy_spread" and targets:       # the one chosen, and a splash on the rest
            first = targets[0]
            targets = [first] + [f for f in self.foes_of(actor) if f.alive and f is not first]
            scales = {id(t): (1.0 if t is first else self.rules.spread_share) for t in targets}
        many = len(targets) > 1 and ab.target != "enemy_spread"
        for t in targets:
            if ab.kind == "physical":
                ev += self._physical(actor, t, ab, scales[id(t)])
            elif ab.kind == "magic":
                if t.alive:
                    ev += self._magic_damage(actor, t, ab.power / (1.4 if many else 1), ab.element, ab, scales[id(t)])
            elif ab.kind == "heal":
                if ab.power and t.alive:
                    amt = int((ab.power + actor.stat("mag") * 1.2) * self.rng.uniform(0.95, 1.05))
                    healed = t.heal(amt)
                    ev.append(BattleEvent("heal", f"{t.name} recovers {healed} HP.", t, healed, actor=actor))
                for s in ab.cures:
                    if t.statuses.pop(s, None):
                        ev.append(BattleEvent("cure", f"{t.name} is cured of {STATUSES[s][0]}.", t))
            elif ab.kind == "revive":
                if not t.alive:
                    t.hp = max(1, int(t.max_hp * ab.power))
                    t.atb = 0
                    ev.append(BattleEvent("revive", f"{t.name} is rekindled!", t, t.hp, actor=actor))
            elif ab.kind == "status":
                if t.alive and (self.rng.random() < ab.chance or not (t.is_hero ^ actor.is_hero)):
                    ev += self._inflict(t, ab.status, ab.status_turns)  # type: ignore[arg-type]
                else:
                    ev.append(BattleEvent("miss", f"{t.name} resists.", t))
            elif ab.kind == "steal":
                ev += self._steal(actor, t)
        return ev

    def _steal(self, actor: Combatant, t: Combatant) -> list[BattleEvent]:
        if id(t) in self.stolen or not t.steal:
            loot = self.rng.randint(1, 5) + t.money_reward // 4
            if id(t) in self.stolen:
                return [BattleEvent("miss", f"{t.name} has nothing left to steal.", t)]
            self.stolen.add(id(t))
            self.party.money += loot
            return [BattleEvent("steal", f"{actor.name} lifts {self.party.currency.amount(loot)}!", t, loot)]
        if self.rng.random() < 0.45 + (actor.stat("luck") - t.stat("luck")) * 0.02:
            self.stolen.add(id(t))
            self.party.inventory[t.steal] += 1
            return [BattleEvent("steal", f"{actor.name} steals a {ITEMS[t.steal].name}!", t)]
        return [BattleEvent("miss", f"{actor.name} couldn't steal anything.", t)]

    def _item(self, actor: Combatant, it: Item, targets: list[Combatant]) -> list[BattleEvent]:
        if self.party.inventory[it.key] <= 0:
            return [BattleEvent("info", f"No {it.name} left!", actor)]
        self.party.inventory[it.key] -= 1
        if self.party.inventory[it.key] <= 0:
            del self.party.inventory[it.key]
        ev = [BattleEvent("info", f"{actor.name} uses a {it.name}.", actor, actor=actor)]
        if it.target in ("allies", "enemies"):
            opts = self.target_options(actor, it.target)
            targets = opts[0] if opts else []
        ev += apply_item(it, targets)
        if it.damage:
            for t in targets:
                if t.alive:
                    ev += self._apply_damage(actor, t, it.damage, it.element)
        return ev

    def _flee(self, actor: Combatant) -> list[BattleEvent]:
        if not self.can_flee:
            return [BattleEvent("info", "There's no escape!", actor)]
        party_spd = sum(h.stat("spd") for h in self.living_heroes) / max(1, len(self.living_heroes))
        foe_spd = sum(e.stat("spd") for e in self.living_enemies) / max(1, len(self.living_enemies))
        chance = max(0.25, min(0.9, 0.55 + (party_spd - foe_spd) * 0.04))
        if self.rng.random() < chance:
            self.outcome = "fled"
            return [BattleEvent("fled", "The party escapes!")]
        return [BattleEvent("miss", "Couldn't get away!", actor)]

    def _end_turn_statuses(self, c: Combatant) -> list[BattleEvent]:
        ev: list[BattleEvent] = []
        if not c.alive:
            return ev
        if c.has("poison"):
            dmg = max(1, c.max_hp // 12)
            dealt = c.hurt(dmg)
            ev.append(BattleEvent("damage", f"{c.name} takes {dealt} poison damage.", c, dealt, "poison"))
            if not c.alive:
                ev.append(BattleEvent("ko", f"{c.name} succumbs to poison!", c))
        if c.has("regen") and c.alive:
            healed = c.heal(max(1, c.max_hp // 12))
            ev.append(BattleEvent("heal", f"{c.name} regenerates {healed} HP.", c, healed))
        for k, eff in status_effects(c.statuses):
            name = STATUSES[k][0]
            if eff.hp < 0 and c.alive:
                dealt = c.hurt(max(1, round(c.max_hp * -eff.hp)))
                ev.append(BattleEvent("damage", f"{c.name} takes {dealt} damage from {name}.", c, dealt, "none"))
                if not c.alive:
                    ev.append(BattleEvent("ko", f"{c.name} succumbs to {name}!", c))
            elif eff.hp > 0 and c.alive:
                healed = c.heal(max(1, round(c.max_hp * eff.hp)))
                ev.append(BattleEvent("heal", f"{c.name} recovers {healed} HP from {name}.", c, healed))
            if eff.mp and c.alive and c.max_mp:
                c.mp = max(0, min(c.max_mp, c.mp + round(c.max_mp * eff.mp) or (1 if eff.mp > 0 else -1)))
        for s in list(c.statuses):
            if s == "defend":
                continue
            c.statuses[s] -= 1
            if c.statuses[s] <= 0:
                del c.statuses[s]
                if c.alive:
                    ev.append(BattleEvent("cure", f"{c.name}'s {STATUSES[s][0]} wears off.", c))
        return ev

    # ------------------------------------------------------------- enemy AI
    def _enemy_turn(self, e: Combatant) -> list[BattleEvent]:
        heroes = self.living_heroes
        if not heroes:
            return []
        from .tactics import choose
        cmd = choose(self, e) if (e.tactics or e.ai == "clever") else None
        e.turns += 1
        if cmd is not None:
            return self.execute(cmd)
        return self._default_turn(e, heroes)

    def _default_turn(self, e: Combatant, heroes: list[Combatant]) -> list[BattleEvent]:
        abilities = [ABILITIES[a] for a in e.abilities]
        allies = [x for x in self.enemies if x.alive]
        if e.ai == "healer":
            hurt = [a for a in allies if a.hp < a.max_hp * 0.5]
            heal = next((a for a in abilities if a.kind == "heal"), None)
            if hurt and heal and self.rng.random() < 0.45:
                return self.execute(Command("ability", e, [min(hurt, key=lambda a: a.hp / a.max_hp)], heal.key))
            abilities = [a for a in abilities if a.kind != "heal"]
        if e.ai == "boss" and e.hp < e.max_hp * 0.4:
            big = next((a for a in abilities if a.key == "cinder_storm"), None)
            if big and self.rng.random() < 0.4:
                return self.execute(Command("ability", e, heroes, big.key))
        ab = self.rng.choice(abilities)
        if ab.key == "attack" or ab.kind == "physical" and ab.target == "enemy":
            # prefer weakened heroes sometimes - monsters are opportunists
            target = min(heroes, key=lambda h: h.hp) if self.rng.random() < 0.3 else self.rng.choice(heroes)
            if ab.key == "attack":
                return self.execute(Command("attack", e, [target]))
            return self.execute(Command("ability", e, [target], ab.key))
        if ab.target in ("enemies", "allies"):
            return self.execute(Command("ability", e, [], ab.key))
        if ab.target == "ally":
            return self.execute(Command("ability", e, [min(allies, key=lambda a: a.hp / a.max_hp)], ab.key))
        return self.execute(Command("ability", e, [self.rng.choice(heroes)], ab.key))

    # ---------------------------------------------------------------- end
    def _check_end(self, ev: list[BattleEvent]) -> None:
        if self.over:
            return
        if not self.living_enemies:
            self.outcome = "victory"
            self.rewards = self._rewards()
            ev.append(BattleEvent("victory", "Victory!"))
        elif not self.living_heroes:
            self.outcome = "defeat"
            ev.append(BattleEvent("defeat", "The party has fallen…"))

    def _rewards(self) -> Rewards:
        r = Rewards()
        for e in self.enemies:
            r.exp += e.exp_reward
            r.money += e.money_reward
            for key, chance in e.drops:
                if self.rng.random() < chance:
                    r.items.append(key)
        self.party.money += r.money
        share = max(1, r.exp // max(1, len(self.living_heroes)))
        for h in self.living_heroes:
            r.messages += gain_exp(h, share)
        for k in r.items:
            r.messages.append(self.party.add(k))
        for h in self.heroes:
            h.statuses.pop("defend", None)
            for s in ("haste", "slow", "protect", "shell", "sleep", "regen", *STATUS_EFFECTS):
                h.statuses.pop(s, None)
        return r


def apply_item(it: Item, targets: list[Combatant]) -> list[BattleEvent]:
    """Effects of a consumable on targets (also usable outside battle)."""
    ev: list[BattleEvent] = []
    for t in targets:
        if it.revive:
            if not t.alive:
                t.hp = max(1, int(t.max_hp * it.revive))
                ev.append(BattleEvent("revive", f"{t.name} is revived!", t, t.hp))
            continue
        if not t.alive:
            continue
        if it.heal:
            healed = t.heal(it.heal)
            ev.append(BattleEvent("heal", f"{t.name} recovers {healed} HP.", t, healed))
        if it.mp:
            before = t.mp
            t.mp = min(t.max_mp, t.mp + it.mp)
            ev.append(BattleEvent("mp", f"{t.name} recovers {t.mp - before} MP.", t, t.mp - before))
        for s in it.cures:
            if t.statuses.pop(s, None):
                ev.append(BattleEvent("cure", f"{t.name} is cured of {STATUSES[s][0]}.", t))
    return ev


def auto_command(battle: Battle, hero: Combatant) -> Command:
    """A sensible AI for a hero (used by auto-battle and tests): a combo or limit when one's ready,
    raising the fallen, healing the badly hurt, then the strongest attack it can afford. Abilities
    of your own are used by what they do: heals and revives, spells, and blows that cost MP."""
    from .rpg import GAME_ABILITIES
    rng = battle.rng
    allies = battle.living_heroes
    dead = [h for h in battle.heroes if not h.alive]
    combo = battle.combo_for(hero)
    if combo is not None:
        return Command("combo", hero, battle.living_enemies, combo[0].key)
    limit = battle.limit_for(hero)
    if limit is not None:
        if limit.kind == "heal":
            if any(a.hp < a.max_hp * 0.6 for a in allies):
                return Command("limit", hero, allies, limit.key)
        else:
            foes = battle.living_enemies
            return Command("limit", hero, foes if limit.target == "enemies" else [min(foes, key=lambda f: f.hp)],
                           limit.key)
    abil = {a.key: a for a in hero.known_abilities() if battle.can_use(hero, a)}
    own = [a for a in abil.values() if a.key not in GAME_ABILITIES]
    if dead and "kindle" in abil:
        return Command("ability", hero, [dead[0]], "kindle")
    revive = next((a for a in own if a.kind == "revive"), None)
    if dead and revive is not None:
        return Command("ability", hero, [dead[0]], revive.key)
    if dead and battle.party.inventory.get("phoenix_ash") and rng.random() < 0.5:
        return Command("item", hero, [dead[0]], item="phoenix_ash")
    low = [a for a in allies if a.hp < a.max_hp * 0.4]
    if low:
        if "mend_all" in abil and len(low) > 1:
            return Command("ability", hero, allies, "mend_all")
        if "mend" in abil:
            return Command("ability", hero, [min(low, key=lambda a: a.hp)], "mend")
        heals = [a for a in own if a.kind == "heal" and a.power > 0]
        group = next((a for a in heals if a.target == "allies"), None)
        if group is not None and len(low) > 1:
            return Command("ability", hero, allies, group.key)
        one = next((a for a in heals if a.target in ("ally", "self")), None)
        if one is not None and (one.target == "ally" or hero in low):
            return Command("ability", hero, [hero if one.target == "self" else min(low, key=lambda a: a.hp)], one.key)
        if battle.party.inventory.get("potion") and hero in low:
            return Command("item", hero, [hero], item="potion")
    foes = battle.living_enemies
    target = min(foes, key=lambda f: f.hp)
    best, best_val = None, 0.0
    for a in abil.values():
        if a.kind == "magic":
            val = a.power * max(0.0, target.affinity(a.element)) * (1.5 if a.target == "enemies" and len(foes) > 1 else 1)
            if val > best_val and hero.mp - a.mp >= hero.max_mp * 0.2:
                best, best_val = a, val
        elif a.kind == "physical" and (a.key in ("power_strike", "flurry", "cleave") or a.key not in GAME_ABILITIES) \
                and a.mp and hero.mp - a.mp >= hero.max_mp * 0.3:
            val = 15 * a.power * a.hits * (len(foes) if a.target == "enemies" else 1)
            if val > best_val:
                best, best_val = a, val
    if best is not None:
        if best.target == "enemies":
            return Command("ability", hero, foes, best.key)
        if best.target == "enemy_row":
            rows = battle.target_options(hero, "enemy_row")
            return Command("ability", hero, next((r for r in rows if target in r), rows[0]), best.key)
        return Command("ability", hero, [target], best.key)
    return Command("attack", hero, [target])
