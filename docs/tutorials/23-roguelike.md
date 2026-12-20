# 23. A roguelike of your own

**You'll build** the Candle Warrens. Pell the chandler goes down into the warrens under the
chandlery, after the Last Candle, which the Wax King keeps three floors down. The floors are new
each game. Pell's candle burns down a little every turn, and the less wax there is, the less
Pell sees. Along the way, you use:
- monsters, things and loot tables as data;
- a game of your own (`RogueGame`) played by the engine's rules;
- rules of your own, added by subclassing those rules: the candle;
- the screen, with something of your own in the side panel and a key for it;
- `fight_odds`, to see how hard each fight is before you play;
- the game saved as files, for the monster and loot editors.

The finished program is [`examples/t23_warrens.py`](../../examples/t23_warrens.py).

```sh
python examples/t23_warrens.py                    # play (--seed N plays the same floors again)
python examples/t23_warrens.py --odds             # how each fight tends to go
python examples/t23_warrens.py --save warrens     # the game as files
python examples/t23_warrens.py --folder warrens   # play from those files
```

Everything here comes from `hearthglyph.engine`, and [A roguelike](../ENGINE.md#a-roguelike)
in the engine's guide covers it in more depth. For a game to start from, `hearthglyph new
my-delve --template roguelike` makes one from files, and Ember Delve (`hearthglyph delve`) is a
bigger one, with a town on top. This tutorial builds a smaller game in code, so you can see what
each piece does.

## Keys

Arrows (or h j k l) move. Walking into a monster hits it. `.` waits, `g` picks up, `>` and `<`
take the stairs, and `i` opens the pack, where Enter uses or wears a thing and `d` drops it. `w`
lights a candle stub. When a game ends, Enter starts a new one.

## Monsters are data

```python
KINDS = (
    Kind("moth", "dusk moth", "m", "#c8b8e0", 3, 2, 0, 2.0, 9, (1, 3), 3.0, "", 1),
    Kind("tallow", "tallow slime", "t", "#e8d8a0", 9, 3, 1, 0.5, 5, (1, 3), 2.0, "pockets", 2),
    Kind("thief", "candle thief", "c", "#a07a5a", 7, 4, 0, 1.0, 8, (2, 3), 2.0, "pockets", 3, 0.4, 2),
    Kind("king", "the Wax King", "K", "#fff0b0", 50, 8, 2, 1.0, 9, (99, 99), 0.0, "king", 25, boss=True),
)
```

A `Kind` gives a monster's key, name, letter and colour, then:
- health, attack and defence;
- speed: moths act twice a turn, and slimes every other turn;
- how far it sees;
- the floors it lives on and how often it turns up there (its weight);
- the loot table it drops from, and the experience it's worth;
- the share of its health below which it runs away. Thieves are `brave` 0.4: hurt one badly
  and it flees;
- how many come together. Thieves come in pairs (`pack` 2).

The `boss` waits beside the way down on the last floor, with the prize. The King's floors, 99
to 99, keep it out of the ordinary mix, and so does its weight of 0.

Each monster thinks with a behaviour tree, `MONSTER_TREE`. It runs if it's hurt (and brave
enough to), fights you if it sees you, hunts where it last saw you, and otherwise sleeps or
wanders. They chase you along a Dijkstra map, so they come round corners and through other
rooms. Deeper down, the same monster is tougher.

## Things and where they drop

```python
BASES = (
    Base("snuffer", "Snuffer", "weapon", {"attack": 4}, ("melee",), 1, 15, "/"),
    Base("lantern", "Lantern", "trinket", {"light": 2}, ("light",), 1, 30, '"'),
    Base("cake", "Honey Cake", "potion", {"heal": 15}, (), 1, 8, "%", stack=5),
    Base("stub", "Candle Stub", "wax", {}, (), 1, 2, "i", stack=9),
    ...
)
```

A `Base` is a kind of thing: its key, name, kind, stats, tags, the least level it drops at, its
price and its letter. What the hero can do with a thing depends on its kind:
- weapons, armour and trinkets are worn, one of each, and their stats add up;
- potions are drunk, and cakes count as potions;
- the `wax` kind is new, and the candle rules below give it a use.

A `stack` of more than 1 means it comes in piles. Stats with a meaning are `attack`, `defence`,
`crit`, `leech`, `health`, `fire`, `ice` and `shock`, and `light`, which lets the hero see
further. The lantern gives 2.

An `Affix` adds to a thing when it's made. "Bright" puts 1 to 2 more light on anything tagged
`light`, so a Bright Lantern is something to hope for. The forge mixes the bases and affixes
with the usual five rarities: the rarer a thing, the more affixes it has and the stronger it is.

```python
gear = LootTable([("snuffer", 2), ("knife", 2), ("poker", 2), ("apron", 3), ("lantern", 2)], name="gear")
"chest":   LootTable([(gear, 4), ("stub", 4), ("cake", 2, (1, 2)), (Gold(5, 20), 3)], rolls=(1, 3), name="chest"),
"pockets": LootTable([(None, 4), (Gold(1, 6), 3), ("stub", 2)], name="pockets"),
"king":    LootTable([(gear, 1)], rolls=2, always=[(Gold(40, 80), 1)], name="king", luck=1.5),
```

Each entry has a thing and a weight, and sometimes how many. `None` means nothing at all, so
four times in nine a slime's pockets are empty. A table can hold another table: the chest rolls
on `gear`. Things lying about on each floor come from the `chest` table, and each monster drops
from its own `loot` table. The King's table is luckier, so its gear is rarer.

## The game

```python
def game() -> RogueGame:
    return RogueGame(TITLE, KINDS, forge(), tables(), depth=3, prize=PRIZE,
                     start=[["snuffer", "common"], ["cake", 2], ["stub", 1]], story=STORY)
```

A `RogueGame` holds the data: monsters, forge, tables, how many floors, the prize, and what the
hero sets out with. A plain `game().run(seed)` plays it by the engine's own rules (`Run`). The
same seed gives the same floors, the same monsters and the same drops. Floors are made as you
reach them: rooms on odd floors, caves on even ones.

## Rules of your own

```python
@dataclass
class Chandler(Hero):
    wax: int = WAX

    @property
    def sight(self) -> int:
        return 2 + min(6, self.wax // 20) + min(3, self.stat("light"))
```

The hero is a `Hero`. Pell is one with a candle. How far Pell sees now depends on the wax:
eight squares with a full candle, two once it's out. The lantern's light still adds to that.

```python
class CandleRun(Run):
    def act(self, command, *args):
        took = super().act(command, *args)
        if took and not self.over:
            self.burn()
        return took
```

A `Run` is all the rules, with no drawing. `act` is one turn: the hero does something, then the
monsters do. `CandleRun` burns a little wax after every turn that took time (bumping a wall
takes none), and calls `look()` so that the sight shrinks at once.

`do_use` is what happens when the hero uses something in the pack. `CandleRun` handles `wax`
itself, lighting a stub to add 40, and leaves everything else to `Run`:

```python
    def do_use(self, index):
        h = self.hero
        if 0 <= index < len(h.pack) and h.pack[index].base.kind == "wax":
            ...
        return super().do_use(index)         # cakes, and the things you wear
```

To play by these rules, pass them to the game:

```python
run = game().run(seed, rules=CandleRun, hero=Chandler("Pell"))
```

Other hooks work the same way: `bump` (walking into a wall), `stepped` (after each step), `hit`
and `hurt`, and `on_event(name, data)` for sounds and achievements. Ember Delve's town is a
`Run` subclass too.

The darkness works both ways. A monster only sees Pell when Pell can see it, so with the candle
out, Pell can slip past things, but can't see what's waiting either.

## The screen

```python
class CandleScene(RogueScene):
    def __init__(self, seed=0, g=None, back=None):
        super().__init__(lambda s: new_run(s, g), seed, TITLE, back)
```

`RogueScene` draws a run and takes the keys. It's given a function that makes a run from a
seed, so that Enter after the end can start a new game. `CandleScene` adds three things:
- `extra_key` takes `w` to light a stub;
- `hints` adds it to the keys along the bottom;
- `draw_side` puts the wax under the usual panel, turning red when the candle is low.

## How hard is it?

```sh
python examples/t23_warrens.py --odds
```

```
floor 1 tallow slime   won 100% · 2.0 blows · costs   7% of Pell's health
floor 3 candle thief   won 100% · 2.0 blows · costs  16% of Pell's health
floor 3 the Wax King   won   0% · 4.8 blows · costs 100% of Pell's health
```

`fight_odds(kind, floor, hero)` fights a monster toe to toe many times over and averages the
result. Here the hero is Pell with what Pell sets out with, a level up for each floor down
(`Run.gain`). The King can't be beaten with a snuffer, and that's the plan: the game is about
the gear, cakes and levels you collect on the way down.

`--odds` shows each fight alone. In the warrens, moths come in clouds and thieves in pairs. The
example's test also has a bot play a whole game, so you know it can be won.

## The game as files

```sh
python examples/t23_warrens.py --save warrens
hearthglyph monsteredit warrens/monsters.json    # the odds update as you change a monster
hearthglyph lootedit warrens/loot.json           # bases, affixes, rarities, and what tables drop
python examples/t23_warrens.py --folder warrens  # play what you changed
```

`save_monsters` and `save_loot` write the data, and `load_game(folder)` reads it back as a
`RogueGame`. The candle rules are code, so they stay in the program, and `--folder` plays the
files by them. In the monster editor, `g` puts you in a fight with the chosen monster on its
floor. In the loot editor, space rolls a table again.

## Testing it

[`tests/test_examples.py`](../../tests/test_examples.py) checks the Candle Warrens without a
terminal:
- every monster's loot table exists, and there's one boss;
- the candle burns down a turn at a time, and Pell's sight shrinks with it;
- stubs light it again, and lighting one when the candle is full is refused;
- a bot fetches the Last Candle and wins;
- the screen shows the wax and the `w` key;
- the files save, load and open in both editors.

A `Run` needs no screen, so a test can play thousands of turns in a second.
