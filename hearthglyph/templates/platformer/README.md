# __TITLE__

A platformer made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s game engine.

```sh
pip install -r requirements.txt
python game.py                          # play
python game.py --dev                    # with the developer tools (below)
python game.py --edit                   # the level editor
python game.py --replay replays/last.replay   # watch your last finished run
pytest                                  # the tests
```

Run with ← →, jump with ↑ (hold it for higher), swing the sword with X, drop through a ledge
with ↓, and Esc for the menu (settings, controls, achievements). Reach the flag; the faster you
are, the better your ghost.

## Making it yours

- **The level** is `level.txt`: `#` ground, `=` a ledge you can jump up through, `@` where you
  start, `$` a coin, `e` a walker, `^` spikes, `M` a lift, `C` a checkpoint and `G` the flag.
  The hero jumps about 3 cells high and 6 across. Edit it in any text editor, or in the level
  editor with `python game.py --edit`: number keys choose what to paint, space paints, the mouse
  draws, `r` and `f` draw rectangles and fill, Ctrl+Z undoes, F5 plays the level and F6 plays it
  from the cursor (the menu's "Back to the editor" comes back), and Ctrl+S saves. A new kind of
  thing needs a `Brush` in the `editor` function so the editor offers it.
- **Sounds** play through `self.settings.play("coin")` at the player's volume. Make new ones by
  ear with `hearthglyph sounds` (it copies the Python), and `self.settings.sounds.add("boing",
  Sound(...))` makes them playable by name.
- **The hero** is `art/hero.json`: open it with `hearthglyph spriteedit art/hero.json`. Its 12
  frames are idle (0-1), running (2-5), jumping (6), falling (7), the sword swing (8-10) and
  getting hurt (11).
- **The game** is `game.py`: `RUN_SPEED` and `JUMP_SPEED` at the top, the things in the level in
  `build`, what touching them does in `touch`, and the controls in `CONTROLS`.

With `python game.py --dev`, saving `level.txt` or `art/hero.json` changes the running game, F3
shows the frame rate and what the game is doing, F4 outlines every box, and F5 to F9 pause, step
and slow down time (on a Mac, hold fn for the F-keys).

The engine's guide is [docs/ENGINE.md](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md).
