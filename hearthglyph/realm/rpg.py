"""RPG data model: elements, statuses, abilities, items, jobs, combatants and the party.

Everything here is plain data plus a few formulas, so it can be saved, tested,
balanced in a script, or driven by a different UI.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ..errors import HearthValueError, Registry

# ------------------------------------------------------------------ elements
ELEMENTS = ("none", "fire", "ice", "bolt", "holy", "poison")
ELEMENT_GLYPH = {"fire": "🜂", "ice": "❄", "bolt": "ϟ", "holy": "✦", "poison": "☠", "none": ""}
ELEMENT_COLOR = {"fire": "#ff8c42", "ice": "#8fd8ff", "bolt": "#ffe14a", "holy": "#fff2b0",
                 "poison": "#9be07a", "none": "#e8e0d4"}

# affinity multipliers: weak 2x, resist 0.5x, immune 0, absorb heals
WEAK, RESIST, IMMUNE, ABSORB = 2.0, 0.5, 0.0, -1.0

# ------------------------------------------------------------------ statuses
STATUSES = {
    "poison": ("Poison", "#9be07a", "Loses 1/12 max HP each turn."),
    "regen": ("Regen", "#7ccf6b", "Recovers 1/12 max HP each turn."),
    "sleep": ("Sleep", "#b98cff", "Cannot act. Wakes when hit."),
    "haste": ("Haste", "#ffe14a", "ATB fills 50% faster."),
    "slow": ("Slow", "#8a8178", "ATB fills 50% slower."),
    "protect": ("Protect", "#ffcf5a", "Physical damage taken -33%."),
    "shell": ("Shell", "#6fb8ff", "Magic damage taken -33%."),
    "blind": ("Blind", "#8a8178", "Physical attacks miss half the time."),
    "defend": ("Guard", "#e8e0d4", "Halves damage until the next turn."),
}


@dataclass
class StatusEffect:
    """What a status does, for statuses written as data (an adventure's own): the game's
    built-in ones are worked by the battle itself.

    ``hp`` and ``mp`` are shares of the maximum gained each turn (negative to lose them),
    ``stats`` multiplies stats (``{"atk": 1.3}``), ``speed`` multiplies how fast the time gauge
    fills (and, turn by turn, where they come in the order), ``skip`` loses them their turns
    (``wake``: until they're hit), ``taken`` multiplies the damage they take
    (``{"physical": 0.5, "magic": 1.5}``), and ``harmful`` says it's bad for them (it's
    "afflicted with" rather than "gains", and bosses shrug off ones that ``skip``)."""
    hp: float = 0.0
    mp: float = 0.0
    stats: dict[str, float] = field(default_factory=dict)
    speed: float = 1.0
    skip: bool = False
    wake: bool = False
    taken: dict[str, float] = field(default_factory=dict)
    harmful: bool = True


#: What the statuses written as data do (an adventure's own, by key; see :class:`StatusEffect`).
STATUS_EFFECTS: dict[str, StatusEffect] = {}
#: The built-in statuses that are bad for whoever has them.
HARMFUL = ("poison", "blind", "slow", "sleep")


def status(key: str, name: str, color: str = "#c8a0ff", description: str = "", **effect: Any) -> StatusEffect:
    """Define a status of your own, by what it does (the fields of :class:`StatusEffect`)::

        status("hexed", "Hexed", "#b070ff", "Takes more damage.", taken={"physical": 1.3, "magic": 1.3})

    Abilities and items then give it by its key, like the game's own."""
    eff = StatusEffect(**effect)
    STATUSES[key] = (name, color, description)
    STATUS_EFFECTS[key] = eff
    return eff


def status_effects(statuses: dict[str, int]) -> "list[tuple[str, StatusEffect]]":
    """The data statuses among active ``statuses``."""
    return [(k, STATUS_EFFECTS[k]) for k, n in statuses.items() if n > 0 and k in STATUS_EFFECTS]


def is_harmful(status: str) -> bool:
    """True for a status that is bad for whoever has it."""
    eff = STATUS_EFFECTS.get(status)
    return eff.harmful if eff is not None else status in HARMFUL


@dataclass(frozen=True)
class Ability:
    key: str
    name: str
    kind: str            # physical | magic | heal | revive | status | steal | drain
    target: str          # enemy | enemies | ally | allies | self | ally_dead
    power: float = 0
    mp: int = 0
    element: str = "none"
    status: str | None = None
    status_turns: int = 3
    chance: float = 1.0
    cures: tuple[str, ...] = ()
    description: str = ""
    level: int = 1       # job level at which it is learned
    dtype: str = ""      # slash | pierce | blunt for physical ones ("" = the attacker's weapon or kind)
    scale: str = ""      # a tier of the damage scale (light … massive); sets power when given
    accuracy: float = 1.0  # times the usual chance to hit
    crit: float = 0.0    # added to the chance of a critical hit
    hits: int = 1        # strikes in one go
    pierce: float = 0.0  # share of the target's defense (or resistance, for magic) ignored
    fixed: int = 0       # this much damage, whatever the stats
    percent: float = 0.0  # this share of the target's current HP instead
    ranged: bool = False  # a physical blow that reaches the back row at full strength
    limit: bool = False  # a limit move: used when the charge gauge is full, not learned

    def __post_init__(self) -> None:
        if self.scale:
            from .rules import scale_power
            object.__setattr__(self, "power", scale_power(self.scale, self.kind == "magic"))


ABILITIES: Registry = Registry("ability")


def ability(*args, **kw) -> Ability:
    a = Ability(*args, **kw)
    ABILITIES[a.key] = a
    return a


ability("attack", "Attack", "physical", "enemy", 1.0, description="A basic weapon strike.")
# warrior
ability("power_strike", "Power Strike", "physical", "enemy", 1.7, 4, description="A heavy blow: 170% damage.")
ability("cleave", "Cleave", "physical", "enemies", 0.75, 6, level=3, description="Sweep every foe for 75% damage.", dtype="slash")
ability("rally", "Rally", "status", "allies", 0, 8, status="protect", status_turns=4, level=5,
        description="Inspire the party: Protect on all allies.")
# mage
ability("ember", "Ember", "magic", "enemy", 14, 3, "fire", description="A lick of flame.")
ability("frost", "Frost", "magic", "enemy", 14, 3, "ice", description="A shard of ice.")
ability("spark", "Spark", "magic", "enemy", 14, 3, "bolt", description="A crack of lightning.")
ability("drowse", "Drowse", "status", "enemy", 0, 4, status="sleep", status_turns=3, chance=0.7, level=2,
        description="Lull one foe to sleep (70%).")
ability("inferno", "Inferno", "magic", "enemies", 22, 10, "fire", level=4, description="Fire engulfs every foe.")
ability("tempest", "Tempest", "magic", "enemies", 22, 10, "bolt", level=6, description="Lightning on every foe.")
# cleric
ability("mend", "Mend", "heal", "ally", 30, 4, description="Restore HP to one ally.")
ability("purify", "Purify", "heal", "ally", 0, 3, cures=("poison", "blind", "sleep", "slow"), level=2,
        description="Cure poison, blindness, sleep and slow.")
ability("mend_all", "Mend All", "heal", "allies", 22, 9, level=4, description="Restore HP to the whole party.")
ability("kindle", "Kindle", "revive", "ally_dead", 0.3, 12, level=3,
        description="Rekindle a fallen ally with 30% HP.")
ability("smite", "Smite", "magic", "enemy", 18, 5, "holy", level=2, description="Holy light. Undead hate it.")
ability("aegis", "Aegis", "status", "ally", 0, 5, status="shell", status_turns=4, level=5,
        description="Shell on one ally.")
# rogue
ability("swipe", "Swipe", "steal", "enemy", 0, 0, description="Try to steal an item or money.")
ability("venom_edge", "Venom Edge", "physical", "enemy", 0.9, 3, status="poison", status_turns=4, chance=0.8,
        description="A poisoned cut.", dtype="pierce")
ability("quickstep", "Quickstep", "status", "self", 0, 4, status="haste", status_turns=4, level=2,
        description="Haste yourself.")
ability("flurry", "Flurry", "physical", "enemy", 2.2, 8, level=4, description="A whirl of blades: 220% damage.", dtype="slash")
# monster-only
ability("bite", "Bite", "physical", "enemy", 1.1, dtype="pierce")
ability("spores", "Spores", "status", "enemies", 0, 0, status="poison", status_turns=4, chance=0.6)
ability("screech", "Screech", "status", "enemy", 0, 0, status="blind", status_turns=3, chance=0.7)
ability("ember_breath", "Ember Breath", "magic", "enemies", 20, 0, "fire")
ability("cinder_storm", "Cinder Storm", "magic", "enemies", 30, 0, "fire")
ability("tail_sweep", "Tail Sweep", "physical", "enemies", 0.8, dtype="blunt")
ability("bone_rattle", "Bone Rattle", "status", "enemy", 0, 0, status="slow", status_turns=3, chance=0.6)
ability("wisp_flare", "Will-o'-flare", "magic", "enemy", 16, 0, "bolt")
ability("dark_mend", "Dark Mend", "heal", "ally", 25, 0)
ability("night_chill", "Night Chill", "magic", "enemy", 15, 0, "ice")
ability("maul", "Maul", "physical", "enemy", 1.5, dtype="blunt")
ability("dread_wail", "Dread Wail", "status", "enemies", 0, 0, status="slow", status_turns=3, chance=0.45)
ability("wing_gale", "Wing Gale", "status", "enemies", 0, 0, status="slow", status_turns=3, chance=0.5)


# ------------------------------------------------------------- limit moves
# Used when a hero's charge gauge is full (it fills as they're hurt, and as they hit).
ability("hearthfire", "Hearthfire", "physical", "enemies", 2.2, element="none", dtype="slash", limit=True, crit=0.15,
        description="Kindle's flame runs the length of her blade and sweeps every foe.")
ability("starfall", "Starfall", "magic", "enemies", 45, element="holy", limit=True,
        description="Stars fall on every foe.")
ability("sanctuary", "Sanctuary", "heal", "allies", 70, limit=True,
        cures=("poison", "blind", "sleep", "slow"), description="Heals and cleanses the whole party.")
ability("thousand_cuts", "Thousand Cuts", "physical", "enemy", 0.7, dtype="pierce", hits=6, limit=True,
        pierce=0.3, description="Six cuts too fast to see.")
ability("twin_flame", "Twin Flame", "magic", "enemies", 70, element="fire", limit=True,
        description="Two flames, one fire: a combo for a warrior and a mage.")

#: The limit move of each job.
LIMITS = {"warrior": "hearthfire", "mage": "starfall", "cleric": "sanctuary", "rogue": "thousand_cuts"}
#: Combos: two jobs, both charged, and the move they make together.
COMBOS = {frozenset({"warrior", "mage"}): "twin_flame"}
#: The game's own abilities (anything added later is someone else's).
GAME_ABILITIES = frozenset(ABILITIES)


# ------------------------------------------------------------------ currency
@dataclass(frozen=True)
class Currency:
    """What a game calls its money: ``Currency("cinders", "cinder", "✦", "#ffa45c")``.

    A :class:`Party` carries one, and every message about money (rewards, prices,
    the side panel) is written with it."""
    name: str = "gold"              # the word after an amount: "40 gold", "40 cinders"
    one: str | None = None          # the word after 1, if it differs: "1 cinder"
    symbol: str = "●"
    color: str = "#ffd24a"

    def amount(self, n: int) -> str:
        """``40 cinders`` (``1 cinder``)."""
        return f"{n} {self.one if n == 1 and self.one else self.name}"

    def markup(self, n: int) -> str:
        """The amount with its coloured symbol, as markup: ``[#ffa45c]✦ 40[/] cinders``."""
        return f"[{self.color}]{self.symbol} {n}[/] {self.one if n == 1 and self.one else self.name}"

    @property
    def title(self) -> str:
        """The name capitalised, for labels: ``Cinders``."""
        return self.name[:1].upper() + self.name[1:]


GOLD = Currency()
CINDERS = Currency("cinders", "cinder", "✦", "#ffa45c")


# --------------------------------------------------------------------- items
@dataclass(frozen=True)
class Item:
    key: str
    name: str
    kind: str                # consumable | weapon | armor | accessory | key
    description: str = ""
    target: str = "ally"     # ally | allies | enemy | enemies | ally_dead
    heal: int = 0
    mp: int = 0
    revive: float = 0.0
    cures: tuple[str, ...] = ()
    damage: int = 0
    element: str = "none"
    status: str | None = None
    stats: dict[str, int] = field(default_factory=dict)
    slot: str = ""
    dtype: str = ""          # a weapon's attack type: slash, pierce or blunt
    ranged: bool = False     # a weapon that reaches the back row at full strength (a bow)
    price: int = 0           # what a shop asks; it buys back for less, and 0 means it won't
    glyph: str = "!"

    def __hash__(self) -> int:
        return hash(self.key)

    @property
    def is_gear(self) -> bool:
        """True for things a hero wears: weapons, armour and accessories."""
        return self.kind in ("weapon", "armor", "accessory")


ITEMS: Registry = Registry("item")


def item(*args, **kw) -> Item:
    it = Item(*args, **kw)
    ITEMS[it.key] = it
    return it


item("potion", "Potion", "consumable", "Restores 50 HP.", heal=50, price=30)
item("hi_potion", "Hi-Potion", "consumable", "Restores 150 HP.", heal=150, price=90)
item("ether", "Ether", "consumable", "Restores 25 MP.", mp=25, price=120)
item("antidote", "Antidote", "consumable", "Cures poison.", cures=("poison",), price=15)
item("eye_drops", "Eye Drops", "consumable", "Cures blindness.", cures=("blind",), price=15)
item("phoenix_ash", "Phoenix Ash", "consumable", "Revives a fallen ally with 25% HP.", target="ally_dead",
     revive=0.25, price=200)
item("tonic", "Hearth Tonic", "consumable", "Restores 60 HP to the whole party.", target="allies", heal=60,
     price=180)
item("smelling_salts", "Smelling Salts", "consumable", "Cures poison and blindness.", cures=("poison", "blind"),
     price=40)
item("fire_flask", "Fire Flask", "consumable", "Hurls flame at one foe (40 fire damage).", target="enemy",
     damage=40, element="fire", price=60)
item("frost_flask", "Frost Flask", "consumable", "Shatters ice over all foes (30 ice damage).",
     target="enemies", damage=30, element="ice", price=110)
# equipment
item("bronze_sword", "Bronze Sword", "weapon", "+3 ATK", stats={"atk": 3}, slot="weapon", glyph="/", price=70, dtype="slash")
item("iron_sword", "Iron Sword", "weapon", "+5 ATK", stats={"atk": 5}, slot="weapon", glyph="/", price=160, dtype="slash")
item("steel_sword", "Steel Sword", "weapon", "+8 ATK", stats={"atk": 8}, slot="weapon", glyph="/", price=420, dtype="slash")
item("flame_blade", "Flame Blade", "weapon", "+10 ATK", stats={"atk": 10}, slot="weapon", glyph="/", price=900, dtype="slash")
item("ash_wand", "Ash Wand", "weapon", "+3 MAG", stats={"mag": 3}, slot="weapon", glyph="/", price=70, dtype="blunt")
item("oak_staff", "Oak Staff", "weapon", "+5 MAG", stats={"mag": 5}, slot="weapon", glyph="/", price=160, dtype="blunt")
item("ember_rod", "Ember Rod", "weapon", "+8 MAG", stats={"mag": 8}, slot="weapon", glyph="/", price=420, dtype="blunt")
item("leather_vest", "Leather Vest", "armor", "+3 DEF", stats={"defense": 3}, slot="armor", glyph="[", price=60)
item("chain_mail", "Chain Mail", "armor", "+6 DEF", stats={"defense": 6}, slot="armor", glyph="[", price=220)
item("ember_robe", "Ember Robe", "armor", "+3 DEF, +4 RES", stats={"defense": 3, "res": 4}, slot="armor",
     glyph="[", price=200)
item("slagplate", "Slagplate", "armor", "+8 DEF, +2 RES", stats={"defense": 8, "res": 2}, slot="armor",
     glyph="[", price=560)
item("swift_boots", "Swift Boots", "accessory", "+4 SPD", stats={"spd": 4}, slot="accessory", glyph="\"",
     price=240)
item("hearth_ring", "Hearth Ring", "accessory", "+3 DEF, +3 RES", stats={"defense": 3, "res": 3},
     slot="accessory", glyph="o", price=260)
item("delvers_band", "Delver's Band", "accessory", "+3 ATK, +3 DEF, +2 SPD",
     stats={"atk": 3, "defense": 3, "spd": 2}, slot="accessory", glyph="o", price=520)
item("ember_charm", "Ember Charm", "accessory", "+4 SPD, +4 MAG", stats={"spd": 4, "mag": 4}, slot="accessory",
     glyph="\"", price=500)
# key items (overworld / dungeon progression)
item("dawn_charm", "Dawn Charm", "accessory", "+6 RES, +3 MAG", stats={"res": 6, "mag": 3}, slot="accessory",
     glyph="☼", price=600)
item("ranger_cloak", "Ranger's Cloak", "armor", "+5 DEF, +3 SPD", stats={"defense": 5, "spd": 3}, slot="armor",
     glyph="[", price=400)
item("guards_crest", "Guard's Crest", "accessory", "+5 DEF, +3 ATK", stats={"defense": 5, "atk": 3},
     slot="accessory", glyph="◈", price=450)
item("dragonhide", "Dragonhide Mail", "armor", "+11 DEF, +4 RES", stats={"defense": 11, "res": 4}, slot="armor",
     glyph="[", price=1200)
item("small_key", "Small Key", "key", "Opens one locked door or seal.", glyph="⚷")
item("lantern", "Lantern", "key", "Lights the dungeon: you see much farther in the dark.", glyph="☼")
item("heart_vessel", "Heart Vessel", "key", "Permanently raises every hero's max HP by 20.", glyph="♥")
item("ember_crown", "Ember Crown", "key", "The relic of the Ashen Deep. You won!", glyph="♛")


# ---------------------------------------------------------------------- jobs
@dataclass(frozen=True)
class Job:
    key: str
    name: str
    glyph: str
    base: dict[str, int]
    growth: dict[str, float]
    abilities: tuple[str, ...]
    description: str = ""


JOBS = Registry("job", {
    "warrior": Job("warrior", "Warrior", "⚔", dict(hp=110, mp=12, atk=16, defense=12, mag=4, res=6, spd=9, luck=5),
                   dict(hp=16, mp=2, atk=2.4, defense=1.8, mag=0.4, res=1.0, spd=0.8, luck=0.4),
                   ("power_strike", "cleave", "rally"), "Front-line fighter. Big HP, big hits."),
    "mage": Job("mage", "Mage", "✶", dict(hp=70, mp=40, atk=7, defense=6, mag=17, res=12, spd=10, luck=6),
                dict(hp=9, mp=6, atk=0.6, defense=0.8, mag=2.6, res=1.6, spd=1.0, luck=0.5),
                ("ember", "frost", "spark", "drowse", "inferno", "tempest"), "Elemental magic that exploits weaknesses."),
    "cleric": Job("cleric", "Cleric", "✚", dict(hp=85, mp=34, atk=9, defense=9, mag=13, res=14, spd=9, luck=7),
                  dict(hp=11, mp=5, atk=1.0, defense=1.2, mag=2.0, res=2.0, spd=0.8, luck=0.5),
                  ("mend", "purify", "smite", "kindle", "mend_all", "aegis"), "Healing, revival and holy light."),
    "rogue": Job("rogue", "Rogue", "✧", dict(hp=85, mp=20, atk=13, defense=8, mag=6, res=8, spd=15, luck=12),
                 dict(hp=11, mp=3, atk=1.9, defense=1.0, mag=0.6, res=1.0, spd=1.6, luck=1.2),
                 ("swipe", "venom_edge", "quickstep", "flurry"), "Fast. Steals, poisons and strikes twice."),
})

STAT_KEYS = ("hp", "mp", "atk", "defense", "mag", "res", "spd", "luck")


def exp_to_next(level: int) -> int:
    return int(24 * level ** 1.5)


# ----------------------------------------------------------------- combatant
@dataclass
class Combatant:
    name: str
    level: int = 1
    max_hp: int = 50
    hp: int = 50
    max_mp: int = 0
    mp: int = 0
    atk: int = 10
    defense: int = 8
    mag: int = 8
    res: int = 8
    spd: int = 10
    luck: int = 5
    affinities: dict[str, float] = field(default_factory=dict)
    statuses: dict[str, int] = field(default_factory=dict)
    abilities: list[str] = field(default_factory=lambda: ["attack"])
    is_hero: bool = False
    job: str | None = None
    exp: int = 0
    equipment: dict[str, str] = field(default_factory=dict)
    # monsters
    exp_reward: int = 0
    money_reward: int = 0
    drops: list[tuple[str, float]] = field(default_factory=list)
    steal: str | None = None
    art: tuple[str, ...] = ()
    sprite: str = ""              # key into realm.art.SPRITES (pixel art)
    color: str = "#e8e0d4"
    ai: str = "basic"
    boss: bool = False
    dtype: str = ""               # what a plain attack hits with when no weapon says (see attack_type)
    tactics: list = field(default_factory=list)     # rules tried before a random choice (realm.tactics)
    phases: list = field(default_factory=list)      # what it becomes as it's worn down
    reactions: list = field(default_factory=list)   # counters and answers to being hit
    phase: int = 0                # phases reached so far
    turns: int = 0                # turns it has taken this battle
    row: str = "front"            # front | back: the back row hits and is hit half as hard by blows
    charge: float = 0.0           # the limit gauge, 0 to 100 (heroes; it fills in a battle)
    # battle runtime
    atb: float = 0.0
    key: str = ""

    @property
    def alive(self) -> bool:
        """True while HP > 0."""
        return self.hp > 0

    def stat(self, name: str) -> int:
        """A stat including equipment bonuses."""
        bonus = sum(ITEMS[k].stats.get(name, 0) for k in self.equipment.values() if k in ITEMS)
        value = getattr(self, name) + bonus
        mult = 1.0
        for _k, eff in status_effects(self.statuses) if STATUS_EFFECTS else ():
            mult *= eff.stats.get(name, 1.0)
        return value if mult == 1.0 else max(1, round(value * mult))

    def cannot_act(self) -> bool:
        """True while a status (sleep, or one of an adventure's that ``skip``) costs them turns."""
        return self.has("sleep") or any(eff.skip for _k, eff in status_effects(self.statuses))

    def speed_factor(self) -> float:
        """How much faster than usual their time comes round (haste, slow and data statuses)."""
        mult = 1.5 if self.has("haste") else (0.5 if self.has("slow") else 1.0)
        for _k, eff in status_effects(self.statuses):
            mult *= eff.speed
        return mult

    def attack_type(self, ability: "Ability | None" = None) -> str:
        """What ``ability`` (a plain attack by default) hits with: the ability's own type, else
        the weapon's, else the combatant's, else its job's (slash, pierce or blunt)."""
        from .rules import JOB_ATTACK
        if ability is not None and ability.dtype:
            return ability.dtype
        weapon = ITEMS.get(self.equipment.get("weapon", ""))
        if weapon is not None and weapon.dtype:
            return weapon.dtype
        return self.dtype or JOB_ATTACK.get(self.job or "", "blunt")

    def affinity(self, element: str) -> float:
        """Damage multiplier for an element (2 weak, 0.5 resist, 0 immune, -1 absorb)."""
        return self.affinities.get(element, 1.0)

    def has(self, status: str) -> bool:
        """True if the status is active."""
        return self.statuses.get(status, 0) > 0

    def heal(self, amount: int) -> int:
        """Restore HP (capped); returns the amount healed."""
        before = self.hp
        self.hp = min(self.max_hp, self.hp + max(0, amount))
        return self.hp - before

    def hurt(self, amount: int) -> int:
        """Lose HP; returns the damage taken (statuses clear on KO)."""
        before = self.hp
        self.hp = max(0, self.hp - max(0, amount))
        if self.hp == 0:
            self.statuses.clear()
            self.atb = 0
        return before - self.hp

    @property
    def ranged(self) -> bool:
        """True when its plain attack reaches the back row (a ranged weapon)."""
        weapon = ITEMS.get(self.equipment.get("weapon", ""))
        return bool(weapon is not None and weapon.ranged)

    def known_abilities(self) -> list[Ability]:
        """Abilities other than Attack."""
        return [ABILITIES[a] for a in self.abilities if a != "attack" and a in ABILITIES]

    def to_dict(self) -> dict[str, Any]:
        """All fields as a dict (for saving)."""
        from dataclasses import asdict
        return asdict(self)


def make_hero(name: str, job_key: str, level: int = 1) -> Combatant:
    """Create a hero of a job at a level."""
    job = JOBS[job_key]
    c = Combatant(name=name, job=job_key, is_hero=True, level=1, **{k: 0 for k in ()})
    for k in STAT_KEYS:
        v = job.base[k]
        if k == "hp":
            c.max_hp = c.hp = v
        elif k == "mp":
            c.max_mp = c.mp = v
        else:
            setattr(c, k, v)
    c.abilities = ["attack"] + [a for a in job.abilities if ABILITIES[a].level <= 1]
    from .art import HERO_SPRITE, SPRITES
    c.sprite = name.lower() if name.lower() in SPRITES else HERO_SPRITE.get(job_key, "")
    for _ in range(level - 1):
        level_up(c)
    c.hp, c.mp = c.max_hp, c.max_mp
    return c


def level_up(c: Combatant) -> list[str]:
    """Raise a hero one level; returns messages (stat gains, new abilities)."""
    job = JOBS[c.job] if c.job else None
    c.level += 1
    msgs = [f"{c.name} reached level {c.level}!"]
    if not job:
        return msgs
    frac = (c.level * 0.37) % 1  # deterministic jitter so growth isn't perfectly flat
    for k in STAT_KEYS:
        g = job.growth[k]
        gain = int(g + (1 if frac < g % 1 else 0))
        if k == "hp":
            c.max_hp += gain
            c.hp += gain
        elif k == "mp":
            c.max_mp += gain
            c.mp += gain
        else:
            setattr(c, k, getattr(c, k) + gain)
    for a in job.abilities:
        if ABILITIES[a].level == c.level and a not in c.abilities:
            c.abilities.append(a)
            msgs.append(f"{c.name} learned {ABILITIES[a].name}!")
    return msgs


def gain_exp(c: Combatant, amount: int) -> list[str]:
    msgs = []
    c.exp += amount
    while c.exp >= exp_to_next(c.level):
        c.exp -= exp_to_next(c.level)
        msgs += level_up(c)
    return msgs


# --------------------------------------------------------------------- party
@dataclass
class Party:
    members: list[Combatant]
    inventory: Counter = field(default_factory=Counter)
    money: int = 0
    key_items: Counter = field(default_factory=Counter)
    currency: Currency = field(default=GOLD, compare=False)

    @property
    def gold(self) -> int:
        """The old name for :attr:`money` (kept so older code still works)."""
        return self.money

    @gold.setter
    def gold(self, value: int) -> None:
        self.money = value

    def earn(self, n: int) -> str:
        """Add money; returns a line like ``+40 cinders``."""
        self.money += max(0, int(n))
        return "+" + self.currency.amount(max(0, int(n)))

    def spend(self, n: int) -> bool:
        """Pay ``n`` if the party can afford it; False (and nothing paid) if not."""
        if n < 0 or n > self.money:
            return False
        self.money -= n
        return True

    @property
    def alive(self) -> list[Combatant]:
        """Members still standing."""
        return [m for m in self.members if m.alive]

    @property
    def wiped(self) -> bool:
        """True when nobody is standing."""
        return not self.alive

    def add(self, key: str, n: int = 1) -> str:
        """Add an item (key items, auto-equipped gear, or inventory). Returns a message."""
        it = ITEMS[key]
        if it.kind == "key":
            self.key_items[key] += n
            if key == "heart_vessel":
                for m in self.members:
                    m.max_hp += 20
                    m.hp += 20
        elif it.kind in ("weapon", "armor", "accessory"):
            return self.equip_best(key)
        else:
            self.inventory[key] += n
        return f"Got {it.name}{f' ×{n}' if n > 1 else ''}."

    def has_key(self, key: str) -> bool:
        """True if the party holds the key item."""
        return self.key_items[key] > 0

    def use_key(self, key: str) -> bool:
        """Spend one key item; False if there was none."""
        if self.key_items[key] > 0:
            self.key_items[key] -= 1
            return True
        return False

    def equip_best(self, key: str) -> str:
        """Give a piece of equipment to whoever benefits most."""
        it = ITEMS[key]
        stat = next(iter(it.stats))
        prefer = {"atk": ("warrior", "rogue"), "mag": ("mage", "cleric"), "defense": ("warrior", "cleric", "rogue")}
        order = sorted(self.members, key=lambda m: (m.job not in prefer.get(stat, ()), -m.stat(stat)))
        for m in order:
            cur = m.equipment.get(it.slot)
            cur_val = ITEMS[cur].stats.get(stat, 0) if cur else 0
            if it.stats[stat] > cur_val:
                if cur:
                    self.inventory[cur] += 1
                m.equipment[it.slot] = key
                return f"{m.name} equips the {it.name} ({it.description})."
        self.inventory[key] += 1
        return f"Got {it.name}."

    def equip(self, member: Combatant, key: str) -> str:
        """Put a piece of gear from the pack on ``member``; what they wore goes back in the pack."""
        it = ITEMS[key]
        if not it.is_gear:
            raise HearthValueError(f"{it.name} isn't something a hero can wear", value=key)
        if self.inventory[key] <= 0:
            raise HearthValueError(f"there's no {it.name} in the pack", value=key)
        if member not in self.members:
            raise HearthValueError(f"{member.name} isn't in the party", value=member.name)
        self.inventory[key] -= 1
        if self.inventory[key] <= 0:
            del self.inventory[key]
        old = member.equipment.get(it.slot)
        if old:
            self.inventory[old] += 1
        member.equipment[it.slot] = key
        return f"{member.name} equips the {it.name}" + (f" (the {ITEMS[old].name} goes in the pack)." if old else ".")

    def gear_change(self, member: Combatant, key: str) -> dict[str, int]:
        """How ``member``'s stats would change wearing ``key``: ``{"atk": +3, "res": -1}``."""
        it = ITEMS[key]
        old = member.equipment.get(it.slot)
        before = ITEMS[old].stats if old and old in ITEMS else {}
        keys = set(before) | set(it.stats)
        return {k: it.stats.get(k, 0) - before.get(k, 0) for k in sorted(keys, key=STAT_KEYS.index)
                if it.stats.get(k, 0) != before.get(k, 0)}

    def rest(self) -> None:
        """Fully restore HP and MP and clear statuses."""
        for m in self.members:
            m.hp, m.mp = m.max_hp, m.max_mp
            m.statuses.clear()

    @property
    def average_level(self) -> float:
        """Mean level of the members."""
        return sum(m.level for m in self.members) / len(self.members)


def default_party() -> Party:
    """Ashen Deep's starting party: Kindle (warrior), Wren (mage) and Sera (cleric), with a few
    supplies and 60 cinders."""
    p = Party([make_hero("Kindle", "warrior"), make_hero("Wren", "mage"), make_hero("Sera", "cleric")],
              currency=CINDERS)
    p.inventory.update(potion=4, ether=1, antidote=2, phoenix_ash=1)
    p.money = 60
    return p
