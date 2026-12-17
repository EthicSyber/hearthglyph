"""How monsters fight: tactics (rules tried in order before a random choice), phases (what a
foe becomes as it's worn down) and reactions (counters, answers to being hit).

Tactics, on a monster or a phase::

    "tactics": [
      {"if": {"ally_hp_below": 0.3}, "use": "dark_mend", "on": "weakest_ally"},
      {"if": {"hero_weak_to": "ice"}, "use": "night_chill", "on": "weak_hero"},
      {"if": {"every": 3}, "use": "screech", "on": "random_hero", "chance": 0.7}
    ]

The first rule whose condition holds (and whose ``chance`` comes up, and whose ability it has
the MP for) is used; otherwise the monster picks as its ``ai`` says. Conditions (all must hold;
a list means all of them):

* ``{"hp_below": 0.5}``, ``{"hp_above": 0.5}``: its own HP, as a share
* ``{"ally_hp_below": 0.3}``: one of its side (itself included) is that hurt
* ``{"hero_hp_below": 0.3}``: one of the party is
* ``{"hero_weak_to": "fire"}``: one of the party is weak to that element or attack type
* ``{"allies_below": 2}``: fewer than that many of its side still stand
* ``{"heroes_below": 3}``: fewer than that many heroes do
* ``{"hero_lacks": "poison"}``: one of the party doesn't have that status yet
* ``{"self_lacks": "protect"}``, ``{"self_has": "haste"}``
* ``{"every": 3}``: every third turn of its own; ``{"turn_at_least": 4}``
* ``{"phase": 1}``: it has reached that phase (0 is before any)

Targets (``on``): ``random_hero``, ``weakest_hero`` (least HP), ``strongest_hero``,
``weak_hero`` (weak to what the ability hits with), ``all_heroes``, ``self``, ``weakest_ally``,
``all_allies``. Without ``on``, the ability's own targeting decides.

Phases::

    "phases": [
      {"at": 0.5, "say": "Ashmaw roars, and the magma answers!", "status": "haste", "stats": {"atk": 1.15},
       "abilities": ["attack", "ember_breath", "cinder_storm"], "tactics": [...], "summon": ["slime"]}
    ]

When its HP first falls to ``at`` (a share) or below, it says ``say``, gains ``status``,
multiplies its ``stats``, takes these ``abilities`` and ``tactics`` instead, and calls ``summon``
to its side (up to five in all). Phases come in order.

Reactions::

    "reactions": [
      {"when": "physical", "use": "attack", "on": "attacker", "chance": 0.3, "say": "It lashes back!"},
      {"when": "fire", "use": "ember_breath", "chance": 1.0}
    ]

``when`` is ``hit`` (any damage), ``physical``, ``magic``, an element or attack type (``fire``,
``blunt``…), or ``ally_down`` (one of its side falls). A reaction happens at once, outside its
turn, and never sets off another. ``on`` is ``attacker`` or any target above.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .rpg import ABILITIES, ELEMENTS, STATUSES

if TYPE_CHECKING:
    from .battle import Battle, BattleEvent, Command
    from .rpg import Combatant

__all__ = ["CONDITIONS", "TARGETS", "WHEN", "choose", "pick_targets", "tactics_problems", "phases_problems",
           "reactions_problems", "next_phase", "CLEVER"]

CONDITIONS = ("hp_below", "hp_above", "ally_hp_below", "hero_hp_below", "hero_weak_to", "allies_below",
              "heroes_below", "hero_lacks", "self_lacks", "self_has", "every", "turn_at_least", "phase")
TARGETS = ("random_hero", "weakest_hero", "strongest_hero", "weak_hero", "all_heroes", "self", "weakest_ally",
           "all_allies", "attacker")
TYPES = ("slash", "pierce", "blunt")
WHEN = ("hit", "physical", "magic", "ally_down") + tuple(e for e in ELEMENTS if e != "none") + TYPES
PHASE_FIELDS = {"at", "say", "status", "stats", "abilities", "tactics", "summon"}
REACTION_FIELDS = {"when", "use", "on", "chance", "say"}
RULE_FIELDS = {"if", "use", "on", "chance"}
MAX_SIDE = 5

#: The ``"clever"`` AI: heal a badly hurt ally, then hit a weakness, then as ``basic``.
CLEVER = [{"if": {"ally_hp_below": 0.3}, "use": "@heal", "on": "weakest_ally"},
          {"if": {"hero_weak_to": "@element"}, "use": "@element", "on": "weak_hero"}]


def _weak(hero: "Combatant", what: str) -> bool:
    from .rpg import WEAK
    return hero.affinities.get(what) == WEAK or hero.affinity(what) > 1


def _what(ab) -> str:
    return ab.element if ab.element != "none" else (ab.dtype or "")


# ------------------------------------------------------------------- choosing
def holds(battle: "Battle", e: "Combatant", cond: Any) -> bool:
    """Whether a tactics condition holds for ``e`` now."""
    if cond is None:
        return True
    if isinstance(cond, list):
        return all(holds(battle, e, c) for c in cond)
    heroes = battle.living_heroes
    allies = [x for x in battle.enemies if x.alive] if not e.is_hero else battle.living_heroes
    share = e.hp / max(1, e.max_hp)
    for k, v in cond.items():
        if k == "hp_below":
            ok = share < v
        elif k == "hp_above":
            ok = share > v
        elif k == "ally_hp_below":
            ok = any(a.hp / max(1, a.max_hp) < v for a in allies)
        elif k == "hero_hp_below":
            ok = any(h.hp / max(1, h.max_hp) < v for h in heroes)
        elif k == "hero_weak_to":
            ok = any(_weak(h, v) for h in heroes)
        elif k == "allies_below":
            ok = len(allies) < v
        elif k == "heroes_below":
            ok = len(heroes) < v
        elif k == "hero_lacks":
            ok = any(not h.has(v) for h in heroes)
        elif k == "self_lacks":
            ok = not e.has(v)
        elif k == "self_has":
            ok = e.has(v)
        elif k == "every":
            ok = v > 0 and (e.turns + 1) % v == 0
        elif k == "turn_at_least":
            ok = e.turns + 1 >= v
        elif k == "phase":
            ok = e.phase >= v
        else:
            ok = False
        if not ok:
            return False
    return True


def pick_targets(battle: "Battle", e: "Combatant", on: str | None, ab, attacker: "Combatant | None" = None
                 ) -> list["Combatant"]:
    """The targets ``on`` names, for ``e`` using ``ab`` (empty when there are none)."""
    heroes = battle.foes_of(e)
    heroes = [h for h in heroes if h.alive]
    allies = [a for a in battle.allies_of(e) if a.alive]
    if on in (None, ""):
        opts = battle.target_options(e, ab.target)
        return list(battle.rng.choice(opts)) if opts else []
    if on == "attacker":
        return [attacker] if attacker is not None and attacker.alive else []
    if on == "self":
        return [e]
    if on == "all_heroes":
        return heroes
    if on == "all_allies":
        return allies
    if on == "weakest_ally":
        return [min(allies, key=lambda a: a.hp / max(1, a.max_hp))] if allies else []
    if not heroes:
        return []
    if on == "weakest_hero":
        return [min(heroes, key=lambda h: h.hp)]
    if on == "strongest_hero":
        return [max(heroes, key=lambda h: h.hp)]
    if on == "weak_hero":
        weak = [h for h in heroes if _weak(h, _what(ab))]
        return [battle.rng.choice(weak)] if weak else []
    return [battle.rng.choice(heroes)]


def _resolve(e: "Combatant", rule: dict) -> list[dict]:
    """Expand the ``clever`` rules' placeholders into this monster's own abilities."""
    use = rule["use"]
    if use == "@heal":
        return [{**rule, "use": a} for a in e.abilities if ABILITIES[a].kind == "heal" and ABILITIES[a].power][:1]
    if use == "@element":
        out = []
        for a in e.abilities:
            ab = ABILITIES[a]
            if ab.kind in ("magic", "physical") and ab.element != "none":
                out.append({"if": {"hero_weak_to": ab.element}, "use": a, "on": "weak_hero"})
        return out
    return [rule]


def choose(battle: "Battle", e: "Combatant") -> "Command | None":
    """The command ``e``'s tactics choose now (None: no rule applies)."""
    from .battle import Command
    rules = list(e.tactics)
    if e.ai == "clever":
        rules += CLEVER
    for raw in rules:
        for rule in _resolve(e, raw):
            key = rule.get("use")
            if key not in ABILITIES or (key not in e.abilities and key != "attack"):
                continue
            ab = ABILITIES[key]
            if e.mp < ab.mp or not holds(battle, e, rule.get("if")):
                continue
            if "chance" in rule and battle.rng.random() >= rule["chance"]:
                continue
            targets = pick_targets(battle, e, rule.get("on"), ab)
            if not targets and ab.target not in ("enemies", "allies", "self"):
                continue
            if key == "attack":
                return Command("attack", e, targets[:1])
            return Command("ability", e, targets, key)
    return None


def next_phase(e: "Combatant") -> dict | None:
    """The phase ``e`` has just reached (its HP at or below the next one's ``at``), if any."""
    if e.phase < len(e.phases) and e.alive and e.hp / max(1, e.max_hp) <= e.phases[e.phase].get("at", 0):
        return e.phases[e.phase]
    return None


def reaction_matches(when: str, ev: "BattleEvent", ab) -> bool:
    """Whether a damage event (from ability ``ab``, or a plain attack when None) sets off a
    reaction waiting for ``when``."""
    if when == "hit":
        return True
    kind = "physical" if ab is None or ab.kind in ("physical", "drain") else ab.kind
    if when in ("physical", "magic"):
        return kind == when
    if when in TYPES:
        return kind == "physical" and ev.actor is not None and ev.actor.attack_type(ab) == when
    return ev.element == when


# ------------------------------------------------------------------- checking
def tactics_problems(rules: Any, where: str, abilities: "list[str] | None" = None) -> list[str]:
    """What's wrong with a list of tactics."""
    out: list[str] = []
    if not isinstance(rules, list):
        return [f'{where}: "tactics" is a list of rules, like [{{"if": {{"hp_below": 0.5}}, "use": "maul"}}]']
    for i, r in enumerate(rules, 1):
        w = f"{where}, tactic {i}"
        if not isinstance(r, dict):
            out.append(f'{w} is {{"if": ..., "use": ...}}')
            continue
        out += [f"{w}: unknown field {k!r}" for k in sorted(set(r) - RULE_FIELDS)]
        if r.get("use") not in ABILITIES:
            out.append(f"{w} uses an unknown ability {r.get('use')!r}")
        elif abilities is not None and r["use"] not in abilities and r["use"] != "attack":
            out.append(f"{w} uses {r['use']!r}, which isn't one of its abilities")
        if r.get("on") is not None and r["on"] not in TARGETS[:-1]:
            out.append(f"{w}: \"on\" is one of {', '.join(TARGETS[:-1])}")
        if "chance" in r and not (isinstance(r["chance"], (int, float)) and 0 <= r["chance"] <= 1):
            out.append(f'{w}: "chance" is from 0 to 1')
        out += _cond_problems(r.get("if"), w)
    return out


def _cond_problems(cond: Any, where: str) -> list[str]:
    if cond is None:
        return []
    if isinstance(cond, list):
        return [p for c in cond for p in _cond_problems(c, where)]
    if not isinstance(cond, dict):
        return [f'{where}: a condition is like {{"hp_below": 0.5}}']
    out = []
    for k, v in cond.items():
        if k not in CONDITIONS:
            import difflib
            close = difflib.get_close_matches(k, CONDITIONS, 1)
            out.append(f"{where}: unknown condition {k!r}" + (f" (did you mean {close[0]!r}?)" if close else ""))
        elif k in ("hp_below", "hp_above", "ally_hp_below", "hero_hp_below"):
            if not (isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1):
                out.append(f"{where}: {k!r} is a share, from 0 to 1")
        elif k == "hero_weak_to":
            if v not in ELEMENTS and v not in TYPES:
                out.append(f"{where}: {k!r} is an element or attack type")
        elif k in ("hero_lacks", "self_lacks", "self_has"):
            if v not in STATUSES:
                out.append(f"{where}: unknown status {v!r}")
        elif not (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
            out.append(f"{where}: {k!r} is a whole number")
    return out


def phases_problems(phases: Any, where: str, known_monsters: "set[str] | None" = None) -> list[str]:
    """What's wrong with a list of phases."""
    if not isinstance(phases, list):
        return [f'{where}: "phases" is a list, like [{{"at": 0.5, "say": "It roars!"}}]']
    out: list[str] = []
    last = 1.0
    for i, ph in enumerate(phases, 1):
        w = f"{where}, phase {i}"
        if not isinstance(ph, dict):
            out.append(f'{w} is {{"at": 0.5, ...}}')
            continue
        out += [f"{w}: unknown field {k!r}" for k in sorted(set(ph) - PHASE_FIELDS)]
        at = ph.get("at")
        if not (isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at < 1):
            out.append(f'{w}: "at" is a share of HP, between 0 and 1')
        elif at >= last:
            out.append(f"{w} comes at {at}, which isn't below the phase before ({last})")
        else:
            last = at
        if "say" in ph and not isinstance(ph["say"], str):
            out.append(f'{w}: "say" is some text')
        if ph.get("status") is not None and ph["status"] not in STATUSES:
            out.append(f"{w}: unknown status {ph['status']!r}")
        stats = ph.get("stats") or {}
        if not isinstance(stats, dict) or any(k not in ("atk", "defense", "mag", "res", "spd", "luck") or
                                              not isinstance(v, (int, float)) or v <= 0 for k, v in stats.items()):
            out.append(f'{w}: "stats" multiplies atk, defense, mag, res, spd or luck, like {{"atk": 1.2}}')
        abil = ph.get("abilities")
        if abil is not None:
            if not isinstance(abil, list) or not abil:
                out.append(f'{w}: "abilities" is a list')
            else:
                out += [f"{w} has an unknown ability {a!r}" for a in abil if a not in ABILITIES]
        if "tactics" in ph:
            out += tactics_problems(ph["tactics"], w, abil)
        for m in ph.get("summon") or []:
            if known_monsters is not None and m not in known_monsters:
                out.append(f"{w} summons an unknown monster {m!r}")
    return out


def reactions_problems(reactions: Any, where: str) -> list[str]:
    """What's wrong with a list of reactions."""
    if not isinstance(reactions, list):
        return [f'{where}: "reactions" is a list, like [{{"when": "physical", "use": "attack"}}]']
    out: list[str] = []
    for i, r in enumerate(reactions, 1):
        w = f"{where}, reaction {i}"
        if not isinstance(r, dict):
            out.append(f'{w} is {{"when": ..., "use": ...}}')
            continue
        out += [f"{w}: unknown field {k!r}" for k in sorted(set(r) - REACTION_FIELDS)]
        if r.get("when") not in WHEN:
            out.append(f'{w}: "when" is one of {", ".join(WHEN)}')
        if r.get("use") not in ABILITIES:
            out.append(f"{w} uses an unknown ability {r.get('use')!r}")
        if r.get("on") is not None and r["on"] not in TARGETS:
            out.append(f"{w}: \"on\" is one of {', '.join(TARGETS)}")
        if "chance" in r and not (isinstance(r["chance"], (int, float)) and 0 <= r["chance"] <= 1):
            out.append(f'{w}: "chance" is from 0 to 1')
        if "say" in r and not isinstance(r["say"], str):
            out.append(f'{w}: "say" is some text')
    return out
