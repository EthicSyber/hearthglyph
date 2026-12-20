# __TITLE__

A roguelike made with [hearthglyph](https://github.com/EthicSyber/hearthglyph): the Kobold
King has stolen the village's crown; go down four floors (new every game) and bring it back up.

```sh
python game.py                 # play: arrows move and fight, g picks up, > < stairs, i your pack
python game.py --monsters      # the monster editor
python game.py --loot          # the loot editor
pytest
```

The game is made of three files:

- `game.json`: the name, how many floors (`depth`), the `prize` the boss guards, a `story` shown
  at the start, and what you `start` with (`["club", "common"]` is worn, `["potion", 2]` a pile).
- `monsters.json`: each monster's look, health, attack, defence, speed, the floors it lives on
  (`depths`), how often it turns up, its pack size, when it runs away (`brave`), what it drops
  (a loot table's name) and whether it's the `boss` (it guards the prize on the last floor).
- `loot.json`: the things that can drop (`bases`), the `affixes` that make each find its own
  (*Sharp Spear of the Fox*), the `rarities`, and the `tables` monsters and floors drop from.

The monster editor shows how a fight with each monster tends to go on each floor and lets you
try one (`g`); the loot editor rolls drops as you change things. The engine's guide has the
rest: https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md#a-roguelike
