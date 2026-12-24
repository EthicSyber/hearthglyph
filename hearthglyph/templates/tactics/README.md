# __TITLE__

A grid tactics game, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s tactics
engine.

```sh
pip install -r requirements.txt
python game.py                          # the menu: the battles, the editors
python game.py --battle 2               # straight into the second battle
python game.py --edit                   # the battle-map editor
python game.py --jobs                   # the job editor
pytest                                  # the tests
```

## Playing

The battles open one after another: win one and the next is ready. In each, fell the other side's
captain and keep yours alive. Choose one of your units with `enter` or a click (blue tiles show
where it can go, red ones whom it could strike from there), choose where it goes, then what it
does: strike (the side panel forecasts the damage, the chance to hit and the answer it would get),
heal, or wait, and last which way it faces. A strike from the side or behind does more, and higher
ground helps. `n` finds the next unit still to act, `e` ends your phase, and the computer plays its
side. Up close, `t` turns the board, `+` and `-` zoom, `f` swaps the knights' looks for plain
colours and `v` shows it from above. `q` leaves.

## Making it yours

- **The battles** are the `.json` files in `battles/`. The battle-map editor (`python game.py
  --edit battles/2-the-mill.json`) paints the ground and the heights, puts each side's units down
  with their leader, names and looks, and dresses each side as the white or black knights; `g`
  plays it with this game's jobs. A new battle is a new file in `battles/`.
- **The jobs** are `jobs.json`: every job's stats, move and jump, weapon and reach, healing,
  flying and growth. The ranger is this game's own, with a longbow that reaches four tiles.
  `python game.py --jobs` edits them and shows how each fares against the rest; `g` plays the
  first battle with them. A battle can carry jobs of its own instead.

The engine's guide is [docs/ENGINE.md](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md),
and its part on tactics starts at "Grid tactics".
