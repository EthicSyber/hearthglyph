# How battles work out: the damage model

Every number the battle engine's maths uses is in one place, `hearthglyph.realm.rules.Rules`,
and an adventure can change any of them. This page explains what each one does, so you can tell
what a monster or an ability will do before you try it.

## A physical hit

Attacks, Power Strike, a goblin's slash or a bat's bite.

1. **Does it land?** The target dodges with a chance of
   `evade_base + evade_speed × (its speed − the attacker's speed, when it's faster)`, plus
   `blind_evade` when the attacker is blind. An ability's `accuracy` scales the chance to hit:
   `2` halves misses, `0.5` doubles them.
2. **How hard?**
   `(attack × phys_attack − defense × phys_defense × (1 − pierce))`, at least 1,
   `× (1 + level × phys_level) × power ×` a roll between `1 − phys_spread` and `1 + phys_spread`.
3. **A critical?** With a chance of `crit_base + luck × crit_luck +` the ability's `crit`, the
   damage is `× crit_multiplier`.
4. **Then** `× protect` if the target has Protect, `× guard` if it's guarding, and × how it
   takes the attack's **type** and physical blows in general (below).

An ability with `hits` strikes that many times, each one rolled on its own, and stops once the
target falls.

## A spell

Ember, Smite, a dragon's breath.

`(power + magic × mag_magic − resistance × mag_resist × (1 − pierce))`, at least 1,
`× (1 + level × mag_level) ×` a roll between `1 − mag_spread` and `1 + mag_spread`; then
`× shell` with Shell, `× guard` when guarding, and × how the target takes the **element**. A spell
on every foe uses its power ÷ 1.4 on each.

## Fixed and percentage damage

An ability with `fixed` does that much; one with `percent` that share of the target's current
HP (`0.5` halves it). They skip the formula, but weaknesses, guarding, Protect and Shell still
count.

## Types, elements and affinities

Physical blows have a **type**: `slash`, `pierce` or `blunt`. An ability can name its own
(Maul is blunt, Bite pierces); otherwise it's the attacker's weapon's (swords slash; wands,
staffs and rods are blunt), and with no weapon, the hero's job's (warriors slash, rogues pierce,
mages and clerics hit with whatever they're holding: blunt). Monsters have their own.

Spells have an **element**: fire, ice, bolt, holy or poison.

A fighter can be **weak** to, **resist**, be **immune** to or **absorb** (be healed by) any type
or element, or physical blows in general. Weak and resist mean `weak` (×2) and `resist` (×½)
for elements and physical blows, and the gentler `type_weak` (×1.5) and `type_resist` (×0.75) for
attack types. A type and "physical" both count: a Shade, which resists physical blows, takes a
blunt blow at ×½ whatever its type.

| Monster | Weak to | Resists | Immune to | Absorbs |
|---|---|---|---|---|
| Ember Slime | ice | pierce | | fire |
| Cinder Bat | bolt, pierce | | | |
| Spore Cap | fire | | poison | |
| Ash Skeleton | holy, fire, blunt | ice, pierce | poison | |
| Will-o'-Wisp | ice | | | bolt |
| Cave Ogre | bolt | | | |
| Shade | holy, fire | physical | poison | |
| Wraith | holy, fire | physical, ice | poison | |
| Abomination | fire | | poison | |
| Slag Golem | ice, blunt | | poison | fire |
| Ashmaw | ice | poison | | fire |

## The damage scale

An ability's `power` sits on a named scale, and ability lists show the name:
"Fire · heavy · all foes". Give an ability a `scale` instead of a `power` and it gets the tier's.

| Tier | Physical power (× a plain hit) | Magic power (added before magic) |
|---|---|---|
| light | 0.75 | 10 |
| medium | 1.0 | 15 |
| heavy | 1.5 | 22 |
| severe | 2.0 | 30 |
| massive | 3.0 | 45 |

## What an ability can say

```python
from hearthglyph.realm.rpg import ability

ability("hammerfall", "Hammerfall", "physical", "enemy", mp=6, scale="severe", dtype="blunt",
        accuracy=0.85, crit=0.1, description="Slow, and it lands like a building.")
ability("needles", "Needles", "physical", "enemy", mp=4, scale="light", dtype="pierce", hits=3,
        pierce=0.5)
ability("gravity", "Gravity", "magic", "enemy", mp=10, percent=0.25)
```

| Field | What it does |
|---|---|
| `power` or `scale` | how hard (see the scale) |
| `dtype` | a physical ability's type: `slash`, `pierce` or `blunt` |
| `element` | a spell's element |
| `accuracy` | × the chance to hit (default 1) |
| `crit` | added to the chance of a critical (default 0) |
| `hits` | strikes in one go (default 1) |
| `pierce` | the share of defense (or resistance, for spells) it ignores, 0 to 1 |
| `fixed`, `percent` | that much damage, or that share of the target's HP |
| `status`, `chance`, `status_turns` | a status it may cause, how likely, for how long |
| `ranged` | a blow that reaches the back row at full strength |
| `limit` | a limit move, used only from a full gauge (see below) |

Besides `enemy`, `enemies`, `ally` and the rest, an ability can target `enemy_row`, a whole row of
foes, front or back, or `enemy_spread`, one foe at full strength with the others splashed at
`spread_share` of it.

## Rows

Each fighter stands in the front row or the back. Physical blows from the back row do
`back_out` of their damage (half, by default), and blows at someone in the back row do
`back_in` of theirs, unless the blow is ranged: an ability that says `ranged`, or a plain
attack with a ranged weapon (a bow). Spells don't care about rows. In battle, **Row** moves a hero
to the other row, which takes their turn; heroes keep their rows between fights, and the save
keeps them. A monster can start in the back row with `"row": "back"`.

## Limits and combos

Every hero has a limit gauge, empty at the start of each fight. Being hurt fills it, by
`limit_hurt` × the share of their HP lost (so losing a third of it fills a third of the gauge,
at 1.0), and each blow they land adds `limit_hit`. A limit move's own blows add nothing. When it
is full, the battle menu offers their **Limit**:

| Job | Limit | What it does |
| --- | --- | --- |
| warrior | Hearthfire | a great slash through every foe |
| mage | Starfall | holy light on every foe |
| cleric | Sanctuary | a big heal on everyone, curing poison, blindness, sleep and slowness |
| rogue | Thousand Cuts | six quick stabs at one foe that partly ignore its defense |

When two heroes whose jobs make a **combo** both have full gauges, either can use it, spending
both gauges and the partner's turn: a warrior and a mage make **Twin Flame**, fire on every
foe. `LIMITS` and `COMBOS` in `hearthglyph.realm.rpg` say which job has which, and can be added
to.

## Turn by turn, and battle speed

`Battle(mode=...)` is `"wait"` (the gauges stop while a hero's command is chosen; the default),
`"active"` (time never stops) or `"turn"`: no gauges, but rounds in which everyone acts once,
fastest first with a little luck in it, the hasted twice and the slowed every other round, the
battle waiting for each hero's command. `speed` makes the gauges fill faster or slower, and in
turn mode shortens or lengthens the pause between turns (`TURN_GAP`, 0.7 seconds at speed 1).
In Ashen Deep and adventures, the pause menu's **Battles** and **Battle speed** set them (slow
0.6, normal 1, fast 1.5, fastest 2.2).

## Changing the rules in an adventure

In `adventure.json`:

```json
"rules": {"crit_multiplier": 2.0, "type_weak": 2.0, "guard": 0.3}
```

Only what you name changes. The adventure is checked as it loads, and a name that isn't a rule
is pointed out (with the nearest one, if you were close).

| Rule | Usually | What it is |
|---|---|---|
| `phys_attack`, `phys_defense` | 1.6, 0.7 | how much attack and defense count in a blow |
| `phys_level` | 0.04 | how much each level adds to a blow |
| `phys_spread` | 0.1 | how much a blow varies, either way |
| `mag_magic`, `mag_resist` | 1.2, 0.6 | how much magic and resistance count in a spell |
| `mag_level`, `mag_spread` | 0.05, 0.08 | as for blows |
| `crit_base`, `crit_luck` | 0.03, 0.004 | the chance of a critical, and what each point of luck adds |
| `crit_multiplier` | 1.6 | what a critical does to damage |
| `evade_base`, `evade_speed` | 0.04, 0.006 | the chance to dodge, and what each point of speed over the attacker adds |
| `blind_evade` | 0.5 | added to dodging a blind attacker |
| `protect`, `shell`, `guard` | 0.67, 0.67, 0.5 | damage taken with Protect, Shell, and while guarding |
| `weak`, `resist` | 2.0, 0.5 | weakness and resistance to elements and physical blows |
| `type_weak`, `type_resist` | 1.5, 0.75 | weakness and resistance to attack types |
| `back_out`, `back_in` | 0.5, 0.5 | physical damage done from, and taken in, the back row |
| `spread_share` | 0.5 | what a spread ability does to the foes around its target |
| `limit_hurt`, `limit_hit` | 0.6, 1.5 | how fast the limit gauge fills from being hurt and from landing blows (0 for no limits) |
