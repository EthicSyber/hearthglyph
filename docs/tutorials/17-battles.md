# 17. Your own battles

**You'll build** a pit fight. Two fighters of your own face the Pit Wyrm, using:
- abilities and statuses you define;
- rules tuned for the pit;
- a screen you draw yourself.

The wyrm bellows every fourth turn, finishes off whoever is weakest, flushes red at 40% HP, and
sometimes snaps back when struck. The finished program is
[`examples/t17_arena.py`](../../examples/t17_arena.py).

```sh
python examples/t17_arena.py
python examples/t17_arena.py --turns
```

Everything here comes from `hearthglyph.realm`, the same battle engine Ashen Deep uses. None of
Ashen Deep's screens, heroes or monsters are needed. How the damage itself is worked out is in
[How battles work out](../DAMAGE.md).

## Statuses of your own

A status is a name and what it does. `status()` defines one, and anything can then give it by
its key:

```python
from hearthglyph.realm import status

status("dazed", "Dazed", "#c8c8ff", "Loses turns until something hits them.", skip=True, wake=True)
status("hexed", "Hexed", "#b070ff", "Takes a third more damage, and guards worse.",
       taken={"physical": 1.3, "magic": 1.3}, stats={"defense": 0.8})
status("braced", "Braced", "#ffcf5a", "Takes half damage from blows.", taken={"physical": 0.5}, harmful=False)
```

| Field | What it does |
|---|---|
| `hp`, `mp` | a share of the maximum gained each turn, negative to lose it (`hp=-0.1` burns a tenth) |
| `stats` | multiplies stats (`atk`, `defense`, `mag`, `res`, `spd`, `luck`) |
| `speed` | multiplies how soon their turn comes round |
| `skip`, `wake` | they lose their turns; with `wake`, until something hits them |
| `taken` | multiplies the `physical` and `magic` damage they take |
| `harmful` | `False` for a good one: it's "gained", not "afflicted with" |

The game's own statuses (poison, sleep, haste and the rest) work alongside yours.

## Abilities

`ability()` adds an ability by its key. Its fields are described in
[what an ability can say](../DAMAGE.md#what-an-ability-can-say). `scale` names how hard it hits
(light, medium, heavy, severe, massive), so you don't need to pick a raw number:

```python
from hearthglyph.realm import ability

ability("shield_bash", "Shield Bash", "physical", "enemy", mp=4, scale="medium", dtype="blunt",
        status="dazed", chance=0.35, status_turns=2, description="May leave them seeing stars.")
ability("quickshot", "Quickshot", "physical", "enemy", mp=3, scale="light", hits=2, dtype="pierce",
        ranged=True, description="Two arrows, from anywhere.")
ability("field_dressing", "Field Dressing", "heal", "ally", 40, mp=6, description="Close a wound.")
ability("tail_lash", "Tail Lash", "physical", "enemy_row", scale="medium", dtype="blunt")
ability("acid_spit", "Acid Spit", "magic", "enemy_spread", scale="heavy", element="poison")
```

A target is one of:
- `enemy` or `enemies`;
- `enemy_row`: everyone in the front row, or everyone in the back;
- `enemy_spread`: one foe takes the full blow, and the others are splashed for half;
- `ally`, `allies`, `self` or `ally_dead`.

Targets are seen from whoever acts, so the wyrm's `enemy_row` is a row of your fighters.

`describe_ability(ab)` sums an ability up in a line, like `Pierce · light ×2 · one foe`. The
menu shows these lines.

## Fighters

A fighter is a `Combatant`, and a hero is one with `is_hero=True`. The party is a `Party` of them:

```python
brannoc = Combatant("Brannoc", max_hp=150, hp=150, max_mp=16, mp=16, atk=19, defense=14, mag=4, res=7,
                    spd=10, luck=5, is_hero=True, dtype="blunt",
                    abilities=["attack", "shield_bash", "brace"])
ilsa = Combatant("Ilsa", max_hp=100, hp=100, max_mp=30, mp=30, atk=14, defense=9, mag=15, res=12, spd=14,
                 luck=8, is_hero=True, dtype="pierce", row="back",
                 abilities=["attack", "quickshot", "hex", "field_dressing"])
party = Party([brannoc, ilsa])
```

`dtype` is how a fighter's plain attack hits.

Ilsa stands in the back row. There, blows hurt her half as much, and her own blows do half too.
Quickshot says `ranged=True`, so it hits at full strength from the back row.

## A foe that thinks

On its turn, a foe picks one of its abilities at random unless its **tactics** say otherwise.
Tactics are rules tried in order. **Phases** change a foe as it's worn down. **Reactions** let it
answer being hit. All three are plain lists of dicts, the same ones an adventure file uses
([How monsters fight](../ADVENTURES.md#how-monsters-fight)):

```python
Combatant(
    "The Pit Wyrm", max_hp=420, hp=420, atk=21, defense=12, mag=16, res=10, spd=9, luck=4,
    abilities=["attack", "tail_lash", "acid_spit"], exp_reward=100, money_reward=50,
    affinities={"pierce": 1.25},
    tactics=[{"if": {"every": 4}, "use": "bellow", "on": "all_heroes"},
             {"if": {"hero_hp_below": 0.3}, "use": "attack", "on": "weakest_hero"}],
    phases=[{"at": 0.4, "say": "The wyrm coils, hissing; its scales flush red!", "stats": {"atk": 1.2},
             "abilities": ["attack", "tail_lash", "acid_spit", "bellow"]}],
    reactions=[{"when": "physical", "use": "attack", "on": "attacker", "chance": 0.2,
                "say": "The wyrm snaps back!"}])
```

A foe made with `boss=True` can't be run from, and shrugs off harmful statuses that cost turns
(sleep, slow, and ones like Dazed). The wyrm isn't one, so Shield Bash can daze it, though the
next blow wakes it.

## The rules

Every number in the damage maths lives in a `Rules`. Change the ones you want:

```python
RULES = Rules(crit_multiplier=2.0)            # criticals hurt more in the pit
```

The rest keep the game's values. [The rules table](../DAMAGE.md#changing-the-rules-in-an-adventure)
lists them all, from how much defense counts to how fast limit gauges fill.

## The loop

A `Battle` needs no screen. Each frame you:
1. Call `tick(dt)` to let time pass.
2. Ask `next_ready()` whether a hero is waiting for a command.
3. Hand the hero's command to `execute()`.

Both `tick()` and `execute()` return `BattleEvent`s, which say what happened (`kind`, `text`,
`target`, `amount`):

```python
self.battle = Battle(fighters(), [wyrm()], self.rng, mode=self.mode, rules=RULES)

def update(self, dt):
    b = self.battle
    if b.over:
        return
    self.show(b.tick(dt))                       # foes act inside tick when their turn comes
    if self.hero is None:
        hero = b.next_ready()
        if hero is not None and self.auto:
            self.show(b.execute(auto_command(b, hero)))
        elif hero is not None:
            self.choose_for(hero)

def show(self, events):
    for e in events:
        color = COLORS.get(e.kind, "")
        self.log.add(f"[{color}]{e.text}[/]" if color else e.text)
```

`mode` decides how time works:
- `"wait"` (the default): time stops while you choose, if you set `battle.paused = True` as the
  example's `choose_for` does.
- `"active"`: time never stops.
- `"turn"`: there are no gauges. Everyone acts once a round, fastest first, and the battle waits
  for each hero. `battle.round` says which round it is.

`speed=` makes any mode faster or slower. Press `m` in the example to switch mode; it starts a
new fight.

`auto_command(battle, hero)` picks a sensible command for a hero. In order, it:
1. uses a combo or limit move when one is ready;
2. raises the fallen;
3. heals anyone badly hurt;
4. uses the strongest spell or costly blow it can afford, or else attacks.

It goes by what an ability does, so it uses yours too. `tab` in the example hands the fight
over to it.

## Commands and targets

A command is a kind, who does it, and at whom:

```python
Command("attack", hero, [foe])
Command("ability", hero, [ally], ability="field_dressing")
Command("defend", hero)
Command("row", hero)                            # to the other row
```

The other kinds are `"item"` (`item=`), `"flee"`, and `"limit"` and `"combo"` (`ability=`).

`target_options(actor, target_type)` lists who an ability could be aimed at, as groups. A group
is one fighter, a whole row, or everyone. When there's only one group, the example doesn't ask:

```python
options = self.battle.target_options(cmd.actor, kind)
if len(options) == 1:
    cmd.targets = options[0]
    self.run(cmd)
else:
    self.pending = cmd
    self.menu.set_items([MenuItem(" and ".join(c.name for c in group), group) for group in options])
```

`can_use(hero, ability)` says whether the hero has the MP and something to aim at. The menu
greys out what they can't do.

## Balancing it

Battles are plain objects, so you can fight hundreds of them in a second. Here's how often
`auto_command` beats the wyrm:

```python
def fight(seed, mode):
    b = Battle(fighters(), [wyrm()], random.Random(seed), mode=mode, rules=RULES)
    while not b.over:
        b.tick(0.1)
        hero = b.next_ready()
        if hero is not None and not b.over:
            b.execute(auto_command(b, hero))
    return b.outcome == "victory"

print(sum(fight(s, "wait") for s in range(300)) / 300)      # about half
```

You can do better than auto by hand: hex it first, brace Brannoc, and keep Ilsa shooting from the
back row. Trying the same fights turn by turn is a quick way to see how much the mode changes a
fight's balance.

## Where next

- `hearthglyph.realm.ui.BattleScene` is Ashen Deep's battle screen, with sprites, effects and
  pop-ups. It takes an `Adventure` and a list of foes.
- An adventure can define statuses, abilities and monsters in `adventure.json` instead of Python
  ([Your own items, monsters, quests and shops](../ADVENTURES.md#your-own-items-monsters-quests-and-shops)).
- Tutorial 10 covers testing a screen like this one headless. The example's own test is in
  `tests/test_examples.py`.
