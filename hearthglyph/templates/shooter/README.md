# __TITLE__

A first-person fighting game in true 3D, made with
[hearthglyph](https://github.com/EthicSyber/hearthglyph)'s game engine.

```sh
pip install -r requirements.txt
python game.py                          # play
python game.py --level 2                # start in the second level
python game.py --edit                   # the level editor
python game.py --armoury                # the weapons and enemies
pytest                                  # the tests
```

Point with the mouse to aim and turn, hold the left button to attack, open doors with the right one,
and change weapon with the wheel. Or use the keys: ↑ ↓ walk, ← → turn, A and D step aside, Space
attacks, W jumps, E opens, T reloads and 1 to 9 choose a weapon. O changes any of them, or all of them to WASD.
In each level, find the way out; Enter goes on to the next. 0 shows the achievements, and Esc leaves.

## Making it yours

- **The levels** are the `.json` files in `levels/`, played in the order of their names. The level
  editor (`python game.py --edit levels/2-the-vault.json`) shows one from above, the front, the side
  and in 3D: number keys choose what to put down, `n` lists everything there is, Space puts it
  down, F5 plays the level in this game and F6 plays it from the cross. `?` explains the rest. A new
  level is a new file in `levels/`.
- **The weapons and enemies** are in `levels/armoury.json`: the crawler and the axe are this game's
  own, beside the ones that come with hearthglyph. `python game.py --armoury` edits them, works out
  how long each fight takes, and tries it in an arena when you press `g`. `n` copies one to start a
  new one from.
- **The models** are ordinary OBJ files in `levels/models/`. `python game.py --model
  levels/models/crawler.obj` opens one in the model editor. An enemy's movements are called `idle`,
  `walk`, `attack`, `hurt` and `fall`; enemies face the way weapons point, towards `+z`.
- **What you set out with** is `WEAPONS` and `AMMO` at the top of `game.py`, and `rest` on `Game` is
  the health you get back between levels.

The engine's guide is [docs/ENGINE.md](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md),
and its part on 3D starts at "True 3D".
