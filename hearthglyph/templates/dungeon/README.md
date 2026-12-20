# __TITLE__

A first-person dungeon crawl made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s
game engine.

```sh
pip install -r requirements.txt
python game.py                          # play
python game.py --level 2                # start in the second dungeon
python game.py --edit                   # the dungeon editor
pytest                                  # the tests
```

Walk with ↑ ↓, turn with ← →, step aside with A and D, look up and down with R and F. Swing
with X when something's close, cast an ember bolt with Z (it costs embers, which come back
slowly), open doors with Space, and Tab shows the map. In each dungeon, find the key, open the
locked door and get out. T shows the achievements, and Esc leaves.

## Making it yours

- **The dungeons** are the text files in `levels/`, played in the order of their names. Each
  character is a square seen from above: `#` wall (`B` `b` `m` other walls), `.` floor (`=`
  planks), `~` water, `^` a dais, `,` a courtyard under the sky, `H` a ledge and `L` a lift up
  to it, `D` a door, `d` a locked door and `K` its key, `@` the start and `E` the way out; `t`
  a torch and `o` `s` `T` `x` other things; `r` a rat, `g` a ghoul, `w` a wisp, `i` an imp and
  `W` the crypt warden; `h` a heart and `p` an ember flask. The lines starting `;` are the
  dungeon's name, its `light` (bright, dim, dark), its `ceiling` (low, normal, high) and the
  `intro` shown as it starts.
- **The dungeon editor** (`python game.py --edit`, or `--edit levels/2-vault.txt`) paints them
  with a view from inside beside the map: number keys choose what to paint, space paints, the
  mouse draws, `r` and `f` draw rectangles and fill, `v` turns the view, Ctrl+Z undoes, F5 plays
  the dungeon and F6 plays it from the cursor, and Ctrl+S saves. A new dungeon is a new file in
  `levels/`.
- **The imp** is this game's own creature, at the top of `game.py`: its pictures, its `Kind`
  (hit points, speed, damage, reach, how far it sees), its character in `LEGEND` and its
  `Brush` for the editor. Copy it for more; a creature that throws sparks has `throws=` (their
  speed) and `keep_away=`, and one that floats has `fly=`.
- **The fight** is tuned on `Game`: `hp_max`, `bolt_damage`, `swing_damage`, `bolt_cost`,
  `embers_max` and `embers_back`.

The engine's guide is [docs/ENGINE.md](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ENGINE.md),
and its first-person part starts at "First person: sectors".
