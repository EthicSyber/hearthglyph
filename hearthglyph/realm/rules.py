"""The damage model: every number the battle engine's maths uses, in one place, and the named
damage scale abilities are described by.

How a hit works out
-------------------

**Physical** (attacks, Power Strike, a bite)::

    hit?    the target dodges with chance  evade_base + evade_speed × (its speed − the attacker's, if more)
            (+ blind_evade if the attacker is blind); an ability's accuracy scales the chance to hit
    damage  (atk × phys_attack − defense × phys_defense × (1 − pierce))      at least 1
            × (1 + level × phys_level) × power × a roll in 1 ± phys_spread
    crit    chance  crit_base + luck × crit_luck + the ability's crit;  × crit_multiplier
    rows    × back_out when the attacker stands in the back row, × back_in when the target does
            (not for ranged blows: a ranged ability, or a ranged weapon's plain attack)
    then    × protect if the target has Protect, × guard if it's guarding,
            × its affinity to the attack's type (slash, pierce or blunt) and to physical

**Magic** (Ember, Smite, a dragon's breath)::

    damage  (power + mag × mag_magic − res × mag_resist × (1 − pierce))      at least 1
            × (1 + level × mag_level) × a roll in 1 ± mag_spread
    then    × shell if the target has Shell, × guard if it's guarding, × its affinity to the element

**Spread** abilities hit the chosen foe in full and every other foe at ``spread_share``; **row**
abilities hit every foe in the chosen row.

**Limits**: a hero's charge gauge fills by ``limit_hurt`` for each percent of their HP they lose
and ``limit_hit`` for each blow or spell they land; at 100 their limit move is ready.

**Fixed and percentage damage** skip the formula: ``fixed`` is that much, ``percent`` that
share of the target's current HP; affinities, guard, Protect and Shell still apply.

Affinities: weak, resist, immune and absorb. Weak and resist mean ``weak``/``resist`` for
elements and the gentler ``type_weak``/``type_resist`` for attack types, as is usual.

An adventure can change any of these with ``"rules"`` in its ``adventure.json``
(``{"crit_multiplier": 2.0, "type_weak": 2.0}``); :func:`rules_problems` checks them.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any

__all__ = ["Rules", "DEFAULT", "ATTACK_TYPES", "JOB_ATTACK", "SCALE", "MAGIC_SCALE", "scale_name", "scale_power",
           "rules_problems", "describe_ability"]

#: The kinds of physical attack, beside the elements.
ATTACK_TYPES = ("slash", "pierce", "blunt")
#: What a hero hits with when their weapon doesn't say (fists count as blunt).
JOB_ATTACK = {"warrior": "slash", "rogue": "pierce", "mage": "blunt", "cleric": "blunt"}

#: The named damage scale: a physical ability's ``power`` (a multiplier of a plain hit) ...
SCALE = {"light": 0.75, "medium": 1.0, "heavy": 1.5, "severe": 2.0, "massive": 3.0}
#: ... and a magic one's (added before the caster's magic).
MAGIC_SCALE = {"light": 10, "medium": 15, "heavy": 22, "severe": 30, "massive": 45}


@dataclass(frozen=True)
class Rules:
    """The numbers in the battle maths (see the module docs for where each one goes)."""
    phys_attack: float = 1.6
    phys_defense: float = 0.7
    phys_level: float = 0.04
    phys_spread: float = 0.1
    mag_magic: float = 1.2
    mag_resist: float = 0.6
    mag_level: float = 0.05
    mag_spread: float = 0.08
    crit_base: float = 0.03
    crit_luck: float = 0.004
    crit_multiplier: float = 1.6
    evade_base: float = 0.04
    evade_speed: float = 0.006
    blind_evade: float = 0.5
    protect: float = 0.67
    shell: float = 0.67
    guard: float = 0.5
    weak: float = 2.0
    resist: float = 0.5
    type_weak: float = 1.5
    type_resist: float = 0.75
    back_out: float = 0.5
    back_in: float = 0.5
    spread_share: float = 0.5
    limit_hurt: float = 0.6
    limit_hit: float = 1.5

    @classmethod
    def from_dict(cls, data: "dict[str, Any] | None") -> "Rules":
        """Rules with ``data``'s numbers changed (the rest as usual)."""
        if not data:
            return DEFAULT
        return replace(DEFAULT, **{k: float(v) for k, v in data.items()})

    def to_dict(self) -> dict[str, float]:
        """Only what differs from the usual rules."""
        return {f.name: getattr(self, f.name) for f in fields(self) if getattr(self, f.name) != f.default}


DEFAULT = Rules()


def rules_problems(data: Any) -> list[str]:
    """What's wrong with an adventure's ``"rules"`` (unknown names, numbers that can't be)."""
    if not isinstance(data, dict):
        return ['"rules" maps names to numbers, like {"crit_multiplier": 2.0}']
    names = {f.name for f in fields(Rules)}
    out = []
    for k, v in data.items():
        if k not in names:
            import difflib
            close = difflib.get_close_matches(k, names, 1)
            out.append(f"unknown rule {k!r}" + (f" (did you mean {close[0]!r}?)" if close else ""))
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            out.append(f"rule {k!r} must be a number, 0 or more")
        elif k in ("evade_base", "blind_evade", "crit_base") and v > 1:
            out.append(f"rule {k!r} is a chance, from 0 to 1")
    return out


def scale_name(power: float, magic: bool = False) -> str:
    """The tier on the damage scale nearest to ``power`` (``"heavy"``)."""
    table = MAGIC_SCALE if magic else SCALE
    return min(table, key=lambda k: (abs(table[k] - power), table[k]))


def scale_power(name: str, magic: bool = False) -> float:
    """The power a tier stands for."""
    return (MAGIC_SCALE if magic else SCALE)[name]


TARGET_WORDS = {"enemy_row": "a row of foes", "enemy_spread": "one foe, splashing the rest",
                "enemy": "one foe", "enemies": "all foes", "ally": "one ally", "allies": "the party",
                "self": "self", "ally_dead": "a fallen ally"}


def describe_ability(ab: Any, attack_type: str = "") -> str:
    """A short line saying what an ability does: ``Fire · heavy · all foes``,
    ``Slash · heavy ×2 · one foe · pierces 50%``, ``Heal 30 · one ally``."""
    parts: list[str] = []
    if ab.kind in ("physical", "drain", "magic"):
        what = (ab.element if ab.element != "none" else (getattr(ab, "dtype", "") or attack_type or "physical"))
        parts.append(what.capitalize())
        if getattr(ab, "fixed", 0):
            size = f"{ab.fixed} damage"
        elif getattr(ab, "percent", 0):
            size = f"{round(ab.percent * 100)}% of HP"
        else:
            size = scale_name(ab.power, ab.kind == "magic")
        hits = getattr(ab, "hits", 1)
        parts.append(size + (f" ×{hits}" if hits > 1 else ""))
    elif ab.kind == "heal":
        parts.append(f"Heal {int(ab.power)}" if ab.power else "Cure")
    elif ab.kind == "revive":
        parts.append("Revive")
    elif ab.kind == "status" and ab.status:
        parts.append(ab.status.capitalize())
    elif ab.kind == "steal":
        parts.append("Steal")
    parts.append(TARGET_WORDS.get(ab.target, ab.target))
    if getattr(ab, "pierce", 0):
        parts.append(f"pierces {round(ab.pierce * 100)}%")
    if getattr(ab, "accuracy", 1.0) < 1:
        parts.append(f"{round(ab.accuracy * 100)}% to hit")
    if getattr(ab, "crit", 0):
        parts.append(f"+{round(ab.crit * 100)}% crit")
    if ab.status and ab.kind != "status":
        parts.append(f"{ab.status} {round(ab.chance * 100)}%")
    return " · ".join(parts)
