# __TITLE__

A fighting game made with [hearthglyph](https://github.com/EthicSyber/hearthglyph)'s game engine.

```sh
pip install -r requirements.txt
python game.py                                  # play
python game.py --host                           # play someone on another computer (below)
python game.py --edit fighters/1-ash.json       # a fighter
python game.py --moves fighters/1-ash.json      # its moves, frame by frame
python game.py --stage stages/1-the-yard.json   # a stage
pytest                                          # the tests
```

Move with the arrows, crouch with ↓, and attack with Z X C (V throws). Specials are motions
and a button: ↓↘→ Z, →↓↘ X, hold ← then → C, and with a full meter ↓↘→↓↘→ C. Esc pauses.
The menu has arcade, versus the computer (← → sets its level), two players on one keyboard, online play,
training, combo trials and saved replays (S once a fight is over), and turns sidesteps on (↑,
or ↓ twice).

## Playing someone on another computer

Choose **Play online** on the menu, or run `python game.py --host`. Your screen shows an address and a
key; the other player types them in, or runs `python game.py --join ADDRESS --key KEY`. You both choose a
fighter, and the host chooses the stage.

- You both need this game and the same version of hearthglyph. The fighters can differ: one the other
  side doesn't have is sent across and checked before it's used, so you can change yours and
  play without sending the file first.
- On the same network that's all. From further away the host's router has to pass UDP port 7341 on to their
  computer: [how to do that](https://github.com/EthicSyber/hearthglyph/blob/main/docs/ONLINE.md).
- To try it by yourself, host in one terminal window and join from another.

## Making it yours

The game is the files in this folder; `game.py` only opens them.

- **Fighters** are `fighters/*.json`, in the order of their names. `--edit` opens one in the
  fighter editor: its body and health, its colours and build, each pose's joints, which move
  each button makes, the commands (motions such as `236 z`), and costumes. `--moves` opens the
  move editor: each move frame by frame, its numbers (startup, active, recovery, damage, stun,
  pushback...), its hit boxes and its pictures; F5 tries it on a dummy. Copy a file for a new
  fighter (and give it a new name in the editor).
- **A boss**: a fighter file named `boss-*.json` waits at the top of the arcade ladder instead
  of joining the roster.
- **Stages** are `stages/*.json`; `--stage` opens the stage editor: the sky, the floor and the
  layers (a sun, stars, hills, bands, props) that scroll at their own depth.
- **Endings** are in `endings.json`, one for each fighter's name (`"*"` for anyone else), in
  hearthglyph's text-effect markup: `[wave]`, `[glow]`, `[shine]`, `[pause=0.5]`.
- **Combo trials** come from the engine and suit any fighter with the usual moves' names (`jab`,
  `kick`, `rush`, `rising`, `heavy`, `charge`, `inferno`); give your own to `FightGame`'s
  trials, or keep the names when you change the moves.
