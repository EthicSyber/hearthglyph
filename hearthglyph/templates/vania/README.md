# __TITLE__

A metroidvania made with [hearthglyph](https://github.com/EthicSyber/hearthglyph). A miner goes
down into an old mine where something has woken: run, jump and swing the pick through six rooms,
find the Spring Boots and the Climbing Picks, and climb the old chimney to the Coal Wyrm.

```sh
python game.py              # play
python game.py --check      # what's wrong with world.json or the pictures, and whether it can be finished
pytest                      # the tests: the world, each power, the pictures, the first steps and the last fight
```

Keys: ←→ run, space jumps (again in the air, once you have the boots), `x` swings the pick, ↓
with space drops through a wooden ledge, `tab` shows the map, `+` and `-` bring the camera closer
or further, `m` changes how pictures are drawn, esc leaves. The game is kept at every lamp; when
you come back it asks whether to carry on or start over.

## How it's put together

- `world.json`: the whole world (the rooms, what's in them, the foes, and which power opens
  which way).
- `pictures/`: the hero, the foes and the things, as sprites.
- `backdrop.py`: the rock, props and lanterns behind every room, drawn in code.
- `game.py`: puts them together. Near the top are the powers' names (`TITLES`), what's said when
  each is found (`HOW`), the opening words (`INTRO`), the tiles' colours (`TILES`, and
  `AREA_TILES` for an area's own) and each area's song (`MUSIC`).

## The world: world.json

- `title`, `hearts` to start with, `screen` (how many tiles wide and tall one screen is), and
  `start` (the room and the tile she starts on).
- `areas`: each area's name, shown along the top.
- `gates`: letters for tiles that stay solid until struck with a power (`"R": "climb"`: rubble
  that the picks break).
- `final`: the foe whose fall wins the game.
- `foes`: each has `hp`, how it `move`s (`walk`, `fly`, `turret`, `jump` or `boss`), `speed`,
  `size` in tiles, `damage` (hearts a touch costs, 1 if left out) and `art` (its picture).
- `rooms`: each has its `area`, its place `at` on the grid of screens (`[1, 0]` is just right of
  `[0, 0]`; `[0, 1]` is just below it), a `size` in screens (`[1, 2]` is one wide and two tall),
  a `name`, its `tiles`, and its `things`.

A room's tiles are rows of letters, exactly as many as its size in screens:

| tile | what it is |
|------|------------|
| `#` | rock |
| `.` | air |
| `=` | a wooden ledge: jump up through it, stand on it, ↓ and space to drop through |
| `^` | spikes: they hurt, and put her back where she last stood safely |
| `<` `>` | a trap that shoots bolts that way |
| `B` | a wall that stands until the room's boss falls |
| a gate's letter | solid until struck with its power |

Leave a gap in a room's outer wall where it joins the next room, in the same rows (or columns)
on both sides; walking out through it goes into that room.

A room's things are where she finds them, by tile: `{"kind": "power", "power": "double", "x": 13,
"y": 8}`, `{"kind": "heart", ...}` (one more heart), `{"kind": "shrine", ...}` (a lamp: rest and
keep the game), `{"kind": "foe", "foe": "bat", ...}` and `{"kind": "boss", "foe": "wyrm", ...}`.
A room can also carry a `hint`, `{"power": "climb", "text": "..."}`, said when she comes in
without that power, so a way she can't take yet doesn't look like the controls failing.

The powers the engine knows: `double` (a second jump), `climb` (cling to walls and climb them),
`dash` (`c`), `shield` (hold `s`), `light` (dark rooms can be seen) and `map` (`tab` shows all of
an area once she's been in it). A gate can ask for any power name, these or your own.

After a change, run `python game.py --check`. It names any mistake and where it is, any room or
thing that can't be reached, and the order the powers are found in. Its idea of a jump is five
tiles up and six across (eight up with the boots), a little less than she can really do, so a
way it calls open usually is; play it through to be sure.

## The pictures: pictures/

The hero is `hero-stand.json`, with `hero-run.json` (two frames), `hero-jump.json`,
`hero-fall.json`, `hero-cling.json`, `hero-strike.json` and `hero-hurt.json`; any she doesn't
have falls back to standing. A foe's picture is its `art`, a power's orb is `power-NAME.json`, and
`heart.json` and `shrine.json` are the heart and the lamp. They all face right. Draw or change
one in the sprite editor:

```sh
hearthglyph spriteedit pictures/hero-stand.json
```

## Making it yours

Give her another power: add it to a room's things, give its orb a picture, name it in `TITLES`
and `HOW`, and put a way that needs it in a room. A gate's letter makes a wall it breaks, and a
gap she can only cross with it makes it needed. Then add rooms beyond, and run `--check` to see
that they can still be reached, and in what order.
