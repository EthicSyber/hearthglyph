# __TITLE__

A shoot-'em-up, made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python game.py                  # play
pytest                          # the tests
```

## Playing

Fly with the arrows. Your ship fires by itself at first, as not every terminal says when a key is
let go; `f` switches that off, and then space fires. Drones come in waves, gunships hold the top
of the screen and fire back, rocks tumble through, and every few waves a warden ship comes,
firing aimed bursts, fans and rings in turn. Catch the sparks that fall from what you shoot: a
second and third laser, or a shield that takes one hit. Losing a ship costs a laser; lose them
all and it's over. The best score is kept.

## Making it yours

Everything is in `waves.json`:

- **`waves`** is the kinds of wave in the order they come round: any of `"sweep"` (a line
  sweeping across), `"dive"` (a V diving down), `"weave"` (pairs weaving down) and `"rocks"`.
- **`lives`** is how many ships (1 to 9); **`warden_every`** how many waves to each warden (`0`
  for none); **`gunships_from`** the first wave gunships join (`0` for never).
- **`ship`** colours yours: `hull`, `trim` and `lights` (the cockpit and the nose).
- **`laser`** is your lasers' colour; their core and tail are worked out from it.

The game is `game.py`, using the engine's public API: `hearthglyph.games.wing` (`WingGame` for the
game and `WingScene` for the screen). The tests in `test_game.py` check the waves come in order
with a warden, lasers kill, and the game plays to the end.
