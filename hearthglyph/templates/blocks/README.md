# __TITLE__

A falling-block puzzle that burns, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python game.py                  # play
python game.py --pieces         # draw every piece, to check them as you change them
pytest                          # the tests
```

## Playing

Pieces fall into a pit ten wide. `←→` move them, `↑` or `z` turns them, `↓` drops them faster and
space drops them at once; `c` holds one for later. Fill a whole row and it catches fire and burns
away. Some pieces carry a cinder: when its row burns, the cinder blasts the cells around it, and
what's left settles into the gaps and can burn again in a chain worth more. The level rises
every ten rows and the pieces fall faster; the best score is kept.

## Making it yours

- **The pieces** are in `pieces.json`. Each has a name, its `cells` as `[x, y]` on a grid `size`
  cells across (from 1 to 5), and a `colour`. `shapes` come in shuffled bags, every one in each
  bag; `brands` come one in every other bag (leave it empty for none).
- **Cinders** is the chance a piece carries one: `0` for none, `1` for every piece.
- `python game.py --pieces` draws them all, so you can check a new one before you play it.

The game is `game.py`, using the engine's public API: `hearthglyph.games.fall` (`FallGame` for the
rules, `FallScene` for the screen). The tests in `test_game.py` check every piece comes up, a row
burns, and the game plays.
