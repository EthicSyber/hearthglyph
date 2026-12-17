"""Monster templates, sprites and encounter tables.

Each monster has pixel art (``sprite``, a key into :data:`realm.art.SPRITES`) for battles, and
a block-character ``art`` fallback.
"""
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
    money: int
    drops: tuple[tuple[str, float], ...] = ()
    steal: str | None = None
    art: tuple[str, ...] = ()
    boss: bool = False
    ai: str = "basic"
    sprite: str = ""
    dtype: str = "blunt"          # what its plain attack hits with
    row: str = "front"            # front | back
    tactics: tuple = ()           # see realm.tactics
    phases: tuple = ()
    reactions: tuple = ()


BESTIARY: Registry = Registry("monster")


def monster(key: str, **kw) -> Template:
    """Register a monster template (its sprite defaults to its key)."""
    kw.setdefault("sprite", key)
    t = Template(**kw)
    BESTIARY[key] = t
    return t


monster("slime", name="Ember Slime", glyph="o", color="#ff9a5a",
        stats=dict(hp=34, atk=9, defense=5, mag=6, res=4, spd=7, luck=2),
        abilities=("attack", "attack", "bite"), affinities={"ice": WEAK, "fire": ABSORB, "pierce": RESIST},
        exp=6, money=5, drops=(("potion", 0.25),), steal="potion",
        art=("  ▄▄▄  ", " ▟▀▀▀▙ ", " █•.•█ ", "▝▀▀▀▀▀▘"))
monster("bat", name="Cinder Bat", glyph="w", color="#c08aff",
        stats=dict(hp=26, atk=10, defense=4, mag=4, res=6, spd=17, luck=10),
        abilities=("attack", "bite", "screech"), affinities={"bolt": WEAK, "pierce": WEAK}, dtype="pierce",
        exp=7, money=6, drops=(("eye_drops", 0.2),), steal="eye_drops",
        art=("╲▁  ▁╱", " ╲▚▞╱ ", "  ▝▘  "))
monster("goblin", name="Goblin", glyph="g", color="#8fd06a",
        stats=dict(hp=48, atk=13, defense=8, mag=4, res=5, spd=11, luck=8),
        abilities=("attack", "attack", "attack"), affinities={}, dtype="slash",
        exp=10, money=14, drops=(("potion", 0.3), ("antidote", 0.2)), steal="potion",
        art=(" ▗▄▖ ", "▐o o▌", " ▝▀▘ ", "▗▛█▜▖", " ▌ ▐ "))
monster("fungus", name="Spore Cap", glyph="f", color="#d0a0ff",
        stats=dict(hp=40, atk=8, defense=7, mag=10, res=8, spd=6, luck=3),
        abilities=("attack", "spores"), affinities={"fire": WEAK, "poison": IMMUNE},
        exp=9, money=8, drops=(("antidote", 0.4),), steal="antidote",
        art=(" ▄▄█▄▄ ", "▀▀███▀▀", "  ▐█▌  ", "  ▟█▙  "))
monster("skeleton", name="Ash Skeleton", glyph="z", color="#e8e0d4",
        stats=dict(hp=62, atk=16, defense=10, mag=4, res=6, spd=9, luck=4),
        abilities=("attack", "attack", "bone_rattle"), affinities={"holy": WEAK, "fire": WEAK, "ice": RESIST,
                                                                   "poison": IMMUNE, "blunt": WEAK,
                                                                   "pierce": RESIST}, dtype="slash",
        exp=15, money=18, drops=(("hi_potion", 0.15),), steal="ether",
        art=(" ▄▀▀▄ ", " █▪▪█ ", "  ▀▀  ", " ═╬═  ", "  ╨╨  "))
monster("wisp", name="Will-o'-Wisp", glyph="*", color="#ffe14a",
        stats=dict(hp=44, atk=6, defense=12, mag=16, res=16, spd=14, luck=8),
        abilities=("wisp_flare", "wisp_flare", "attack"), affinities={"bolt": ABSORB, "ice": WEAK},
        exp=16, money=12, drops=(("ether", 0.25),), steal="ether",
        art=("  ░▒░  ", " ▒▓█▓▒ ", "  ▒▓▒  ", "   ░   "))
monster("ogre", name="Cave Ogre", glyph="O", color="#c08a4a",
        stats=dict(hp=120, atk=22, defense=12, mag=4, res=6, spd=7, luck=4),
        abilities=("attack", "attack", "tail_sweep"), affinities={"bolt": WEAK},
        exp=32, money=40, drops=(("hi_potion", 0.4),), steal="hi_potion",
        art=("  ▄███▄  ", " █ ▀ ▀ █ ", " █▄▀▀▀▄█ ", "▟███████▙", " ██   ██ "))
monster("shaman", name="Goblin Shaman", glyph="G", color="#6fd0b0",
        stats=dict(hp=52, atk=9, defense=8, mag=14, res=12, spd=12, luck=8),
        abilities=("attack", "wisp_flare", "dark_mend"), affinities={},
        exp=18, money=22, drops=(("ether", 0.3),), steal="ether", ai="healer",
        art=(" ▄▲▄ ", "▐o o▌", " ▝▀▘ ", "▗▛█▜▖╿", " ▌ ▐ ╿"))
monster("shade", name="Shade", glyph="S", color="#9a88e8",
        stats=dict(hp=62, atk=13, defense=8, mag=17, res=10, spd=14, luck=10),
        abilities=("attack", "night_chill", "night_chill", "screech"),
        affinities={"physical": RESIST, "holy": WEAK, "fire": WEAK, "poison": IMMUNE},
        exp=15, money=10, drops=(("ether", 0.2),), steal="ether",
        art=(" ▄▀▀▄ ", "▐ ●● ▌", "▐    ▌", " ▚▞▚▞ "))
monster("wraith", name="Wraith", glyph="W", color="#7a6ab0",
        stats=dict(hp=96, atk=15, defense=10, mag=21, res=14, spd=12, luck=8),
        abilities=("attack", "night_chill", "night_chill", "dread_wail"),
        affinities={"physical": RESIST, "holy": WEAK, "fire": WEAK, "ice": RESIST, "poison": IMMUNE},
        exp=32, money=26, drops=(("ether", 0.35),), steal="ether",
        art=(" ▄██▄ ", "▐▌●●▐▌", "▐████▌", " ▚▞▚▞ "))
monster("abomination", name="Abomination", glyph="A", color="#a8c070",
        stats=dict(hp=150, atk=19, defense=10, mag=6, res=6, spd=6, luck=2),
        abilities=("attack", "maul", "spores"), affinities={"fire": WEAK, "poison": IMMUNE},
        exp=42, money=36, drops=(("hi_potion", 0.5),), steal="hi_potion",
        art=(" ▄████▄ ", "█◉▀◉▀◉█", "█▄▀▀▀▄█", " █▌  ▐█ "))
monster("golem", name="Slag Golem", glyph="Q", color="#8a7e74",
        stats=dict(hp=110, atk=18, defense=16, mag=4, res=6, spd=5, luck=2),
        abilities=("attack", "attack", "maul"), affinities={"fire": ABSORB, "ice": WEAK, "poison": IMMUNE,
                                                           "blunt": WEAK},
        exp=28, money=30, drops=(("hi_potion", 0.3), ("frost_flask", 0.15)), steal="frost_flask",
        art=(" ▄██▄ ", "█▀◉◉▀█", "▐█▓▓█▌", " █  █ "))
monster("dragon", name="Ashmaw", glyph="D", color="#ff5a2a", boss=True, ai="boss",
        stats=dict(hp=1250, atk=40, defense=16, mag=34, res=14, spd=12, luck=10),
        abilities=("attack", "ember_breath", "tail_sweep", "cinder_storm", "wing_gale"),
        affinities={"fire": ABSORB, "ice": WEAK, "poison": RESIST}, dtype="slash",
        phases=({"at": 0.6, "say": "Ashmaw roars, and the magma answers. Its scales glow white-hot!",
                 "stats": {"mag": 1.05}},
                {"at": 0.3, "say": "Ashmaw rears up, wings beating a storm of cinders!",
                 "tactics": [{"if": {"every": 4}, "use": "cinder_storm"}]}),
        reactions=({"when": "ice", "use": "attack", "on": "attacker", "chance": 0.1,
                    "say": "Steam hisses from Ashmaw's wounds, and it snaps at whoever froze it!"},),
        exp=300, money=400, drops=(("ember_crown", 1.0),),
        art=("   ▄▄▄▄▄   ", " ▄█◣ ◢█▄▄ ", " █▀▀▀▀▀▀█ ", "  ▀▀ ▀▀   "))


def spawn(key: str, level_scale: float = 1.0, suffix: str = "") -> Combatant:
    """Create a monster from the bestiary, scaled."""
    t = BESTIARY[key]
    boost = {} if t.boss else {"hp": 1.7, "atk": 1.5, "mag": 1.1}
    s = {k: max(1, int(v * level_scale * boost.get(k, 1.0))) for k, v in t.stats.items()}
    return Combatant(
        name=t.name + suffix, key=key, max_hp=s["hp"], hp=s["hp"], atk=s["atk"], defense=s["defense"],
        mag=s["mag"], res=s["res"], spd=s["spd"], luck=s["luck"], affinities=dict(t.affinities),
        abilities=list(t.abilities), exp_reward=int(t.exp * level_scale), money_reward=int(t.money * level_scale),
        drops=list(t.drops), steal=t.steal, art=t.art, sprite=t.sprite, color=t.color, ai=t.ai, boss=t.boss,
        dtype=t.dtype, row=t.row, tactics=copy.deepcopy(list(t.tactics)), phases=copy.deepcopy(list(t.phases)),
        reactions=copy.deepcopy(list(t.reactions)),
    )


#: encounter tables: tier -> list of (weight, [monster keys])
ENCOUNTERS = Registry("encounter table", {
    "meadow": [(4, ["slime"]), (3, ["slime", "slime"]), (3, ["goblin"]), (2, ["bat", "bat"]), (1, ["goblin", "slime"])],
    "forest": [(3, ["goblin", "bat"]), (3, ["fungus", "fungus"]), (2, ["goblin", "goblin"]), (1, ["shaman", "goblin"])],
    "fields": [(5, ["slime"]), (4, ["slime", "slime"]), (1, ["bat", "bat"])],
    "graves": [(4, ["shade"]), (2, ["shade", "shade"]), (2, ["skeleton"]), (1, ["skeleton", "shade"]),
               (1, ["wraith"])],
    "marsh": [(3, ["slime", "slime"]), (3, ["fungus"]), (2, ["bat", "bat"]), (1, ["fungus", "slime"])],
    "deep1": [(3, ["skeleton"]), (3, ["bat", "bat", "bat"]), (2, ["wisp", "fungus"]), (2, ["skeleton", "bat"]),
              (2, ["shade", "wisp"]), (1, ["ogre"]), (1, ["wraith"])],
    "deep2": [(3, ["skeleton", "skeleton"]), (2, ["wisp", "wisp"]), (2, ["ogre"]), (2, ["shaman", "skeleton"]),
              (2, ["abomination"]), (2, ["shade", "shade"]), (2, ["wraith", "shade"])],
    "mine": [(3, ["goblin", "goblin"]), (3, ["bat", "bat"]), (2, ["golem"]), (2, ["shaman", "goblin"]),
             (1, ["golem", "bat"]), (1, ["ogre"])],
    "boss": [(1, ["dragon"])],
})


TIER_SCALE = {"meadow": 1.0, "fields": 1.0, "marsh": 1.05, "forest": 1.15, "graves": 1.1, "mine": 1.25,
              "deep1": 1.35, "deep2": 1.6, "boss": 1.0}


def spawn_group(keys: list[str], scale: float = 1.0) -> list[Combatant]:
    """Monsters for a fixed list of keys, lettered when a key repeats ("Goblin A", "Goblin B")."""
    counts: dict[str, int] = {}
    for k in keys:
        counts[k] = counts.get(k, 0) + 1
    seen: dict[str, int] = {}
    out = []
    for k in keys:
        seen[k] = seen.get(k, 0) + 1
        out.append(spawn(k, scale, f" {'ABCD'[seen[k] - 1]}" if counts[k] > 1 else ""))
    return out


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
    return spawn_group(group, scale)


def clone(c: Combatant) -> Combatant:
    """A deep copy of a combatant."""
    return copy.deepcopy(c)
