# __TITLE__

A match-three puzzle, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python game.py                  # play
pytest                          # the tests
```

## Playing

Move with the arrows, press enter to pick a piece up and an arrow to swap it with its neighbour.
A swap that makes a line of three or more burns the line away; the pieces above tumble down, and
any new lines they make burn too, a chain worth more each time. A swap that makes nothing slides
back and costs no move. Four in a line leaves a brand that burns its whole row or column; an L or
a T leaves a firepot that bursts three by three; five leaves a blaze that, swapped with any
piece, burns every piece of that kind. Each burnt piece fills the meter beside the board: fill it
before the moves run out and the next level starts. `h` shows a move; the best score is kept.

## Making it yours

- **The pieces** are in `pieces.json`: each kind has a `name`, a `symbol` (one character, drawn
  twice on its tile) and a `colour`. There can be from three to eight kinds: fewer kinds make
  lines easier, more make them harder.

The game is `game.py`, using the engine's public API: `hearthglyph.games.hearth` (`HearthGame` for
the rules, `HearthScene` for the screen). The tests in `test_game.py` check the pieces load, a move
burns a line, and the game plays.
