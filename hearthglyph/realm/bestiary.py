"""Monster templates, ASCII sprites and encounter tables."""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass

from ..errors import Registry
from .rpg import ABSORB, IMMUNE, RESIST, WEAK, Combatant


@dataclass
class Template:
    name: str
    glyph: str
    color: str
    stats: dict
    abilities: tuple[str, ...]
    affinities: dict
    exp: int
    gold: int
    drops: tuple[tuple[str, float], ...] = ()
    steal: str | None = None
    art: tuple[str, ...] = ()
    boss: bool = False
    ai: str = "basic"


BESTIARY: Registry = Registry("monster")


def monster(key: str, **kw) -> Template:
    t = Template(**kw)
    BESTIARY[key] = t
    return t


monster("slime", name="Ember Slime", glyph="o", color="#ff9a5a",
        stats=dict(hp=34, atk=9, defense=5, mag=6, res=4, spd=7, luck=2),
        abilities=("attack", "attack", "bite"), affinities={"ice": WEAK, "fire": ABSORB},
        exp=6, gold=5, drops=(("potion", 0.25),), steal="potion",
        art=("  ▄▄▄  ", " ▟▀▀▀▙ ", " █•.•█ ", "▝▀▀▀▀▀▘"))
monster("bat", name="Cinder Bat", glyph="w", color="#c08aff",
        stats=dict(hp=26, atk=10, defense=4, mag=4, res=6, spd=17, luck=10),
        abilities=("attack", "bite", "screech"), affinities={"bolt": WEAK},
        exp=7, gold=6, drops=(("eye_drops", 0.2),), steal="eye_drops",
        art=("╲▁  ▁╱", " ╲▚▞╱ ", "  ▝▘  "))
monster("goblin", name="Goblin", glyph="g", color="#8fd06a",
        stats=dict(hp=48, atk=13, defense=8, mag=4, res=5, spd=11, luck=8),
        abilities=("attack", "attack", "attack"), affinities={},
        exp=10, gold=14, drops=(("potion", 0.3), ("antidote", 0.2)), steal="potion",
        art=(" ▗▄▖ ", "▐o o▌", " ▝▀▘ ", "▗▛█▜▖", " ▌ ▐ "))
monster("fungus", name="Spore Cap", glyph="f", color="#d0a0ff",
        stats=dict(hp=40, atk=8, defense=7, mag=10, res=8, spd=6, luck=3),
        abilities=("attack", "spores"), affinities={"fire": WEAK, "poison": IMMUNE},
        exp=9, gold=8, drops=(("antidote", 0.4),), steal="antidote",
        art=(" ▄▄█▄▄ ", "▀▀███▀▀", "  ▐█▌  ", "  ▟█▙  "))
monster("skeleton", name="Ash Skeleton", glyph="z", color="#e8e0d4",
        stats=dict(hp=62, atk=16, defense=10, mag=4, res=6, spd=9, luck=4),
        abilities=("attack", "attack", "bone_rattle"), affinities={"holy": WEAK, "fire": WEAK, "ice": RESIST,
                                                                   "poison": IMMUNE},
        exp=15, gold=18, drops=(("hi_potion", 0.15),), steal="ether",
        art=(" ▄▀▀▄ ", " █▪▪█ ", "  ▀▀  ", " ═╬═  ", "  ╨╨  "))
monster("wisp", name="Will-o'-Wisp", glyph="*", color="#ffe14a",
        stats=dict(hp=44, atk=6, defense=12, mag=16, res=16, spd=14, luck=8),
        abilities=("wisp_flare", "wisp_flare", "attack"), affinities={"bolt": ABSORB, "ice": WEAK},
        exp=16, gold=12, drops=(("ether", 0.25),), steal="ether",
        art=("  ░▒░  ", " ▒▓█▓▒ ", "  ▒▓▒  ", "   ░   "))
monster("ogre", name="Cave Ogre", glyph="O", color="#c08a4a",
        stats=dict(hp=120, atk=22, defense=12, mag=4, res=6, spd=7, luck=4),
        abilities=("attack", "attack", "tail_sweep"), affinities={"bolt": WEAK},
        exp=32, gold=40, drops=(("hi_potion", 0.4),), steal="hi_potion",
        art=("  ▄███▄  ", " █ ▀ ▀ █ ", " █▄▀▀▀▄█ ", "▟███████▙", " ██   ██ "))
monster("shaman", name="Goblin Shaman", glyph="G", color="#6fd0b0",
        stats=dict(hp=52, atk=9, defense=8, mag=14, res=12, spd=12, luck=8),
        abilities=("attack", "wisp_flare", "dark_mend"), affinities={},
        exp=18, gold=22, drops=(("ether", 0.3),), steal="ether", ai="healer",
        art=(" ▄▲▄ ", "▐o o▌", " ▝▀▘ ", "▗▛█▜▖╿", " ▌ ▐ ╿"))
monster("wyrm", name="Cinder Wyrm", glyph="W", color="#ff5a2a", boss=True, ai="boss",
        stats=dict(hp=1200, atk=40, defense=16, mag=34, res=14, spd=12, luck=10),
        abilities=("attack", "ember_breath", "tail_sweep", "cinder_storm"),
        affinities={"fire": ABSORB, "ice": WEAK, "poison": RESIST},
        exp=300, gold=400, drops=(("ember_crown", 1.0),),
        art=("      ▄▄▄▄▄          ",
             "   ▄█▀▀ ▀▀█▄   ▄▄    ",
             "  █▀ ◣   ◢ ▀█▄█▀▀█▄  ",
             "  █  ▀▀▀▀▀   ▀    ▀█ ",
             "   ▀█▄▄▄▄▄▄▄▄▄▄▄▄█▀  ",
             "     ▀▀▀ ▀▀ ▀▀ ▀▀▀   "))


def spawn(key: str, level_scale: float = 1.0, suffix: str = "") -> Combatant:
    """Create a monster from the bestiary, scaled."""
    t = BESTIARY[key]
    boost = {} if t.boss else {"hp": 1.7, "atk": 1.5, "mag": 1.1}
    s = {k: max(1, int(v * level_scale * boost.get(k, 1.0))) for k, v in t.stats.items()}
    return Combatant(
        name=t.name + suffix, key=key, max_hp=s["hp"], hp=s["hp"], atk=s["atk"], defense=s["defense"],
        mag=s["mag"], res=s["res"], spd=s["spd"], luck=s["luck"], affinities=dict(t.affinities),
        abilities=list(t.abilities), exp_reward=int(t.exp * level_scale), gold_reward=int(t.gold * level_scale),
        drops=list(t.drops), steal=t.steal, art=t.art, color=t.color, ai=t.ai, boss=t.boss,
    )


#: encounter tables: tier -> list of (weight, [monster keys])
ENCOUNTERS = Registry("encounter table", {
    "meadow": [(4, ["slime"]), (3, ["slime", "slime"]), (3, ["goblin"]), (2, ["bat", "bat"]), (1, ["goblin", "slime"])],
    "forest": [(3, ["goblin", "bat"]), (3, ["fungus", "fungus"]), (2, ["goblin", "goblin"]), (1, ["shaman", "goblin"])],
    "deep1": [(3, ["skeleton"]), (3, ["bat", "bat", "bat"]), (2, ["wisp", "fungus"]), (2, ["skeleton", "bat"]),
              (1, ["ogre"])],
    "deep2": [(3, ["skeleton", "skeleton"]), (2, ["wisp", "wisp"]), (2, ["ogre"]), (2, ["shaman", "skeleton"])],
    "boss": [(1, ["wyrm"])],
})


TIER_SCALE = {"meadow": 1.0, "forest": 1.15, "deep1": 1.35, "deep2": 1.6, "boss": 1.0}


def roll_encounter(tier: str, rng: random.Random, scale: float = 1.0) -> list[Combatant]:
    """A random group of monsters from an encounter table."""
    scale *= TIER_SCALE.get(tier, 1.0)
    table = ENCOUNTERS[tier]
    total = sum(w for w, _ in table)
    r = rng.uniform(0, total)
    for w, group in table:
        r -= w
        if r <= 0:
            break
    counts: dict[str, int] = {}
    out = []
    for k in group:
        counts[k] = counts.get(k, 0) + 1
    seen: dict[str, int] = {}
    for k in group:
        seen[k] = seen.get(k, 0) + 1
        suffix = f" {'ABCD'[seen[k] - 1]}" if counts[k] > 1 else ""
        out.append(spawn(k, scale, suffix))
    return out


def clone(c: Combatant) -> Combatant:
    return copy.deepcopy(c)
