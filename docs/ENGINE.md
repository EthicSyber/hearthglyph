# The game engine

`hearthglyph.engine` is for real-time games: platformers, fighters, strategy games and the like.
It grows a piece at a time; each part has its section here and its entry in the [API](API.md).

- [Start a game](#start-a-game): a platformer to play and change, made in one command
- [The game loop](#the-game-loop): logic in fixed steps, drawing between them
- [Entities and parts](#entities-and-parts): things made of parts, systems, prefabs, what's near
- [Collision and physics](#collision-and-physics): tiles, gravity and jumping, platforms, triggers, rays
- [Held keys](#held-keys): what's held, for how long, and what went down or up each step
- [Cameras](#cameras): following the hero, level bounds, parallax, pans, shake, split screen
- [Animation](#animation): clips chosen by rules, facing, frame events, equipment in layers
- [Developer tools](#developer-tools): the overlay (F3), entity boxes (F4), time controls (F5 to F9) and hot reload
- [Scripted sequences](#scripted-sequences): cutscenes and boss patterns, the event bus, timers
- [Replays and ghosts](#replays-and-ghosts): playing a game back exactly, and racing your best run
- [Settings, controls and achievements](#settings-controls-and-achievements): what every game shares
- [The level editor](#the-level-editor): paint a text level and play it where you are
- [Visual novels](#visual-novels): stories as plain text, read with portraits, backgrounds and choices,
  an editor that maps their branches, and translations into other languages
- [Deckbuilders](#deckbuilders): cards, battles with enemies who show their intent, and a run up a
  branching map
- [Metroidvanias](#metroidvanias): rooms joined at their edges, powers that open the way, foes,
  bosses, shrines and a map

To see it all in one game, play Ember Climb (`hearthglyph climb`): three levels and a boss, made
only with what this guide describes. Its code is in `hearthglyph/games/climb`, its levels are the
text files beside it, and its tests (`tests/test_climb.py`) finish every level from a replay.

To build one yourself, a piece at a time, follow
[tutorial 18, A platformer of your own](tutorials/18-platformer.md).

## Start a game

```sh
hearthglyph new my-game --template platformer
cd my-game
python game.py            # play: ←→ run, ↑ jump, X sword, Esc for the menu
python game.py --dev      # F3 numbers, F4 boxes, F5-F9 time, and edits reloaded as you save
python game.py --edit     # the level editor: paint level.txt, F5 plays it
pytest                    # its tests
```

That's a complete game built on everything in this guide: a level you edit as text
(`level.txt`: `#` ground, `=` ledges, `@` start, `$` coins, `e` walkers, `^` spikes, `M` a lift,
`C` a checkpoint, `G` the flag), a hero you edit in the sprite editor (`art/hero.json`), physics,
a following camera and parallax, animation with a sword, a pause menu with the shared settings and
controls players can rebind, achievements and stats, a replay of your last run
(`--replay replays/last.replay`) and a ghost of your best. `game.py` is a few hundred lines of
the engine's public API, meant to be read and changed.

```sh
hearthglyph new my-crawl --template dungeon
cd my-crawl
python game.py            # play: ↑↓ walk, ←→ turn, X swing, Z ember bolt, Space doors
python game.py --edit     # the dungeon editor: paint levels/1-gate.txt, F5 plays it
pytest                    # its tests
```

That one is a first-person crawl ([first person](#first-person-sectors) below): two dungeons
drawn as text in `levels/`, keys and locked doors, a lift up to a ledge, creatures including one
of its own (an imp, with its pictures, numbers, character and editor brush in `game.py`), best
times and achievements.

```sh
hearthglyph new my-fighter --template fighter
cd my-fighter
python game.py                                  # arcade, versus, two players, training, trials
python game.py --edit fighters/1-ash.json       # the fighter editor (--moves: the move editor)
python game.py --stage stages/1-the-yard.json   # the stage editor
pytest                                          # its tests
```

That one is a fighting game made of files ([fighting](#fighting-frame-data) below): two
fighters, a stage and their endings, which `FightGame` turns into a menu with every mode. Put
a `boss-*.json` among the fighters for the arcade's last fight.

```sh
hearthglyph new my-delve --template roguelike
cd my-delve
python game.py                 # play: arrows move and fight, g picks up, > < stairs, i your pack
python game.py --monsters      # the monster editor, with the odds of each fight
python game.py --loot          # the loot editor, rolling drops as you change things
pytest                         # its tests
```

That one is a roguelike made of files ([a roguelike](#a-roguelike) below): `game.json` (how deep,
the prize, what you set out with), `monsters.json` and `loot.json`, and new floors every game.

```sh
hearthglyph new my-shooter --template shooter
cd my-shooter
python game.py            # play: the mouse aims, its left button attacks, E opens, Enter goes on
python game.py --edit     # the 3D level editor on levels/1-the-yard.json, F5 plays it
python game.py --armoury  # the weapons and enemies, with an arena to try them in
pytest                    # its tests
```

That one is a first-person fight in [true 3D](#true-3d): a yard at dusk and the vault beneath it, with
an enemy and an axe of its own, their models, best times and achievements. Everything but the rules
is a file in `levels/`.

```sh
hearthglyph new my-war --template strategy
cd my-war
python game.py                          # the menu: a skirmish, the mission, the editors
python game.py --map 2 --level 3        # a skirmish on the second map, against level 3
python game.py --edit maps/1-meadow.json    # the map editor, g plays it
python game.py --units                  # the unit editor on rules.json
pytest                                  # its tests
```

That one is [real-time strategy](#real-time-strategy): two maps, a mission with a briefing,
objectives and triggers, and `rules.json` with every kind of unit and building, the weapons and the
ground, including a mortar of its own made at the factory. Skirmishes count wins and missions keep
best times.

```sh
hearthglyph new my-march --template tactics
cd my-march
python game.py                          # the menu: the battles in order, the editors
python game.py --battle 2               # straight into the second battle
python game.py --edit battles/2-the-mill.json    # the battle-map editor, g plays it
python game.py --jobs                   # the job editor on jobs.json
pytest                                  # its tests
```

That one is [grid tactics](#grid-tactics): two battles of the white knights against the black,
each opening when the one before is won, with the fewest turns kept, and `jobs.json` with every
job, including a ranger of its own whose longbow reaches four tiles.

```sh
hearthglyph new my-drums --template rhythm
cd my-drums
python game.py                          # the menu: the songs, how hard, the best scores
python game.py --song 2 --hard          # straight into the second song
python game.py --tracker 1              # write the first song in the tracker
python game.py --beat                   # a new beat in the step sequencer, saved in songs/
pytest                                  # its tests
```

That one is a rhythm game: two songs in `songs/`, charted into notes falling down four lanes (the
kick on the left, the snare on the right, the tune between), with best scores kept. A song written
in the tracker or the sequencer, or brought in from a MIDI file, is a song to play.

```sh
hearthglyph new my-bricks --template blocks
cd my-bricks
python game.py                          # play
python game.py --pieces                 # every piece drawn, to check them
pytest                                  # its tests

hearthglyph new my-gems --template match
cd my-gems
python game.py                          # play
pytest                                  # its tests

hearthglyph new my-race --template racer      # the course in course.json
hearthglyph new my-wing --template shmup      # the waves in waves.json
hearthglyph new my-tale --template novel      # a visual novel: the story in story.story
hearthglyph new my-deck --template deck       # a deckbuilder: the cards, arms and foes in deck.json
hearthglyph new my-mine --template vania      # a metroidvania: the rooms, powers and foes in world.json
```

Those two are puzzles whose pieces are a file, `pieces.json`. In the falling-block one each piece
is its cells on a small grid and a colour, the shapes coming in shuffled bags and the brands now
and then, with a chance of a cinder that blasts when its row burns; in the match-three one each
kind is a name, a symbol and a colour, from three kinds to eight. The racer's `course.json` holds
the road piece by piece (`["curve", 50, 3]`, `["hill", 60, 25]` and so on), the clock, the other
cars, the scenery and the colours; the shoot-'em-up's `waves.json` holds the kinds of wave in
turn, the wardens, the gunships, the ships and the colours of yours and its lasers.

The visual novel's story is `story.story`, the plain text the [visual novel engine](#visual-novels)
reads: a storm, a lighthouse with its lamp gone dark, two people and a choice, and two endings.
Each person's look is a sprite in `portraits/`, one file for each mood (`wren.json` for any mood,
`wren-glad.json` when glad), to draw in `hearthglyph spriteedit`; the backgrounds are functions in
`backgrounds.py`, drawn every frame so the rain falls and the lighthouse beam turns.
`python game.py --edit` opens it in the story editor, played with its own art, and its tests
read every path to check each ending can be reached and everything the story names is drawn.
`story.es.story` is the story in Spanish, to show how a translation is made
(`python game.py --lang es`).

The deckbuilder's `deck.json` is a whole [deck game](#deckbuilders): a warden with nine cards and
a lantern, a climb of ten floors through the Thorn Wood to the Briar King, the cards, the arms,
the foes and their moves, the fights, and how much tougher the foes get the deeper she goes.
Every card, arm and foe names its picture, a sprite in `pictures/` to draw in
`hearthglyph spriteedit`; the wood behind the fights is drawn in `backdrop.py`; and the words
around the climb (the start, the map, the places, the endings) are `WORDS` in `game.py`, which
plays it on the same screen as `hearthglyph moor` (`MoorScene` with the game's own cards,
pictures and words). `python game.py --check` names any mistake in the deck and any picture it
names that isn't there, and its tests play a whole climb through.

The metroidvania's `world.json` is a whole [metroidvania world](#metroidvanias): a miner's way
down an old mine in six rooms, each drawn as rows of tiles, the Spring Boots (a second jump) high
on a ledge, the Climbing Picks (wall climbing, and rubble that breaks when struck) where only the
boots reach, and the Coal Wyrm at the top of a chimney only the picks can climb. The hero, the
foes and the things are sprites in `pictures/` (`hero-run.json` for running, `power-climb.json`
for the picks' orb), the mine behind the rooms is drawn in `backdrop.py`, and the powers' names,
what's said when each is found, the tiles' colours and each area's song are near the top of
`game.py`. `python game.py --check` names any mistake, any room or thing that can't be reached and
any missing picture, and says the order the powers are found in; its tests check that each power
opens something and that the game can be finished.

### Sharing it as one file

When it's ready to give to someone, pack it:

```sh
hearthglyph pack .        # writes my-game.pyz: the game, its files and hearthglyph, in one file
python my-game.pyz        # runs anywhere with Python 3.10 or newer: nothing to install
```

The `.pyz` holds everything in the project's folder but its tests, caches and virtual
environments, and the hearthglyph it was made with, so whoever runs it plays what you played. On
its first run it unpacks itself once into a folder of its own in the cache folder (the game reads
its worlds and pictures from there, as it did from yours) and starts straight from there after
that. Anything after the file's name goes to the game (`python my-game.pyz --check`), and on macOS
and Linux it can be started as `./my-game.pyz`. A folder without a `game.py` names the file it
starts from with `--main`; a single `.py` file packs on its own; `--out` says where to write it.

## The game loop

A terminal app redraws when it can: 30 times a second on one computer, 12 on a slow link,
sometimes with a long pause while the terminal catches up. If a game moved things by "speed
× time since the last frame", it would jump differently each time, collisions would be missed
in long frames, and the same keys would not give the same game twice.

So a game's logic runs in **fixed steps**: always 1/60 of a second (or whatever `rate` you set),
as many steps as the time that has passed calls for. A frame 1/30 s long runs two steps; one
1/40 s long runs one, and keeps the half step left over for the next frame. The game plays the
same at any frame rate, and the same input on the same steps gives the same game, which is
what replays and online play need.

Drawing then sits between two steps. `alpha` says how far the next step has got (0 just after a
step, 0.5 halfway), and values made with `smooth` are drawn blended between where they were
before the last step and where they are now. Movement looks smooth even when the logic rate and
the frame rate don't line up.

### A falling ball

```python
from hearthglyph.engine import GameScene
from hearthglyph.term import App
from hearthglyph.term.keys import Key


class Ball(GameScene):
    rate = 60                                   # logic steps a second

    def __init__(self):
        self.pos = self.smooth(20.0, 1.0)       # saved before each step, blended when drawn
        self.vy = 0.0

    def handle(self, ev):
        if isinstance(ev, Key) and ev in ("left", "right", "space"):
            self.defer(ev)                      # used at the start of the next step
            return True
        if ev == "q":
            self.app.quit()
        return False

    def on_input(self, ev):
        if ev == "space":
            self.vy = -25.0
        else:
            self.pos.move(-2 if ev == "left" else 2, 0)

    def fixed_update(self, dt):                 # dt is always 1/60
        self.vy += 50 * dt
        x, y = self.pos.value
        y += self.vy * dt
        if y > 20:
            y, self.vy = 20.0, -self.vy * 0.7   # bounce
        self.pos.set(x, y)

    def draw(self, s):
        x, y = self.pos.at(self.alpha)          # between the last two steps
        s.text(round(x), round(y), "●")


App(Ball(), fps=30).run()
```

### What `GameScene` gives you

| | |
|---|---|
| `rate`, `max_steps` | class settings: steps a second (default 60), most steps for one frame (default 8) |
| `fixed_update(dt)` | your logic, once per step, `dt` always `1 / rate` |
| `draw(s)` | draw with `alpha` and `Smooth.at(alpha)` |
| `smooth(x, y)` | a `Smooth` value saved before every step; `forget(value)` stops that |
| `defer(event)`, `on_input(event)` | hold an event back and get it at the start of the next step |
| `tick`, `game_time` | steps run so far, and that in seconds |
| `paused`, `step_once()` | stop the steps (drawing carries on); run exactly one |
| `loop` | the `FixedStep` clock underneath (`dt`, `alpha`, `dropped`, `last_steps`) |

A `Smooth` holds one number or several. `set` and `move` change it during a step; `jump` sets it
with no blending, for teleports and respawns, so the drawing doesn't slide across the screen.
`value` is where it is now and `prev` where it was before the step.

### Speed, pauses and slow frames

`scene.time_scale = 0.25` runs a quarter as many steps a second: slow motion with exactly the
same logic, since the steps stay the same size. (`app.speed` does the same for the whole app.)
While `paused` is set no steps run, and `alpha` is 1, so drawing shows the latest step exactly;
`step_once()` runs one, for looking at a game a step at a time. The
[time controls](#time-controls) put these on keys.

If a frame takes very long (the computer slept, a debugger stopped the program), running every
missed step at once would make the next frame long too. At most `max_steps` steps run for one
frame; the rest is dropped and counted in `loop.dropped`, and the game slows down for a moment
instead of freezing.

### Input on steps

Keys arrive between steps. Passing them to `defer` puts them on the next step: `on_input` gets
them at its start, before `fixed_update`, with `tick` saying which step it is. A game handled this
way does the same thing every time it gets the same keys on the same steps, at any frame rate.

### Testing and recording

Headless apps step the loop like a live one: `app.step()` advances `1 / fps` seconds, and
`app.step(dt=...)` any amount. A test can run a game at several frame rates and check the
results are equal, not just close. Recordings made with `record_script` come out the same each
time.

### Without a scene

`FixedStep` is the clock on its own:

```python
from hearthglyph.engine import FixedStep

clock = FixedStep(rate=50)
for tick in clock.steps(seconds_since_last_frame):
    world.step(clock.dt)
draw(world, clock.alpha)
```

## Entities and parts

A game has many kinds of thing: the hero, goblins, bats, arrows, sparks, chests. Giving each its
own class soon tangles: a goblin that carries a lantern, an arrow that burns. Instead, an
**entity** is a number with **parts** attached, and the kind of thing is whatever parts it has.
A part is any object, usually a small dataclass; an entity has at most one of each class.
**Systems** are functions that run every step over the entities with the parts they need.

```python
from dataclasses import dataclass
from hearthglyph.engine import GameScene, World, Position, Velocity, Sprite, Health, Brain


@dataclass
class Gold:                                     # a part of your own
    amount: int = 0


def wander(e, world, dt):                       # a brain: shared by every goblin
    st = e[Brain].state                         # each goblin's own memory
    st["t"] = st.get("t", 0.0) + dt
    e[Velocity].dx = -3 if int(st["t"]) % 4 < 2 else 3


class Cave(GameScene):
    def __init__(self):
        self.world = World()
        self.world.prefab("goblin", Sprite("g", "#7fbf4f"), Velocity(), Health(5), Gold(3),
                          Brain(wander), tags=("enemy",))
        self.hero = self.world.spawn(Position(15, 5), Sprite("@", "bold #ffd27a", depth=1),
                                     Health(12), Gold(0), name="Kindle")
        for x in (20, 30, 40):
            self.world.make("goblin", x=x, y=5)
        self.world.add_system(self.loot)

    def loot(self, world, dt):                  # a system of your own
        for goblin in world.near(*self.hero[Position], 1, tag="enemy"):
            self.hero[Gold].amount += goblin[Gold].amount
            goblin.destroy()

    def fixed_update(self, dt):
        self.world.step(dt)

    def draw(self, s):
        self.world.draw(s, self.alpha)
```

### Entities

`world.spawn(*parts, tags=(), name="")` makes one; ids count up from 1 and are never reused.

| | |
|---|---|
| `e[Health]`, `e.get(Health)`, `Health in e` | a part (KeyError if none), a part or None, ask |
| `e.add(Gold(3))`, `e.remove(Gold)` | attach (replacing one of the same class), detach |
| `e.tag("lit")`, `e.untag(...)`, `e.tags`, `e.tagged(...)` | tags: words for grouping |
| `e.name`, `e.parts`, `e.alive`, `e.destroy()` | |

Destroying an entity during a step takes it out of queries at once and removes it when the step
ends, so systems can destroy things while looping.

### Asking the world

| | |
|---|---|
| `world.query(Position, Velocity, tag="enemy")` | `(entity, position, velocity)` rows, oldest first |
| `world.first(...)`, `world.tagged("enemy")`, `world.count("enemy")`, `world.named("Kindle")` | |
| `world.near(x, y, radius, Health, tag=...)` | within a distance, nearest first |
| `world.within(x, y, w, h, ...)` | overlapping a rectangle (drag-select, on screen) |
| `world.nearest(x, y, ..., radius=..., exclude=e)` | the closest one |
| `world.distance(a, b)`, `world.box_of(e)` | the gap between two entities; the space one takes up |

An entity with a `Position` takes one cell (`x` up to `x + 1`) unless it has a `Box(w, h, ox, oy)`.

### Systems

`world.step(dt)` saves every position (for blending), runs the systems in order, removes what
was destroyed and updates the spatial hash. A system is `fn(world, dt)`:

```python
world.add_system(gravity, order=-10)            # lower orders run first
@world.system(order=20)
def scoring(world, dt): ...
world.remove_system("scoring")
world.systems                                   # names, in the order they run
```

A new world has three: `brains` (order -100) runs each `Brain`'s `think(entity, world, dt)`,
`movement` (0) adds `Velocity` to `Position`, and `lifetimes` (100) destroys entities whose
`Lifetime` has run out. `World(systems=False)` starts with none.

### Prefabs

`world.prefab("goblin", *parts, tags=...)` remembers a kind of thing; `world.make("goblin",
x=..., y=..., *extra_parts)` makes one with fresh copies of the parts, so goblins don't share
their health. The name defaults to the prefab's.

### Drawing

`world.draw(s, alpha, origin=(0, 0), y_sort=False)` draws every visible `Sprite` at its position
blended by `alpha`. Higher `depth` draws on top; within a depth, newer entities are on top, or
with `y_sort=True` lower ones are (so a hero walking behind a tree is hidden by it). `origin` is
the world point at the top-left of `s`, the start of a camera. A sprite is a glyph with a style,
or pixel art (`pixels` and `palette`, two pixels a cell); `dx` and `dy` shift it from the position.

### Lots of things at once

The world keeps a spatial hash of everything with a position: space cut into buckets (`World(cell=8)`
units wide), each holding what's in it, so `near` and `within` look in a few buckets rather than at
every entity. A thousand moving units, with two hundred of them looking for their nearest enemy
every step, take a few milliseconds a step. The hash is brought up to date after every step; if
you move things outside a step and then ask what's near, call `world.reindex()` first.

`SpatialHash` works on its own too, with any keys:

```python
from hearthglyph.engine import SpatialHash

grid = SpatialHash(cell=8)
grid.insert("tower", 10, 4, 1, 1)
grid.insert("orc", 14.5, 6)                     # no size: a point
grid.near(10, 4, 6)                             # ['tower', 'orc'], nearest first
grid.pairs()                                    # every two that overlap, for collisions
```

## Collision and physics

`Physics` moves things as boxes that never overlap a wall. Each step a `Body` is pulled by
gravity, then moves across, then up or down, and stops exactly against the first solid tile or
`Solid` entity in its way. It can't pass through a wall however fast it goes. What it bumped
into is kept on the body, so the game can ask whether it's on the ground or against a wall.

```python
from hearthglyph.engine import (GameScene, World, Position, Velocity, Box, Sprite,
                                Physics, Tiles, Body, Solid, Patrol, Trigger)

LEVEL = [
    "                                        ",
    "                                        ",
    "                                        ",
    "                                        ",
    "                ======                  ",
    "                                        ",
    "#                            ###       #",
    "########################   #############",
]


class Level(GameScene):
    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(LEVEL), gravity=60, on_touch=self.touch).attach(self.world)
        self.hero = self.world.spawn(Position(2, 4), Box(1, 2), Body(), Velocity(),
                                     Sprite("@", "bold #ffd27a", depth=1, dy=1))   # drawn at his feet
        self.world.spawn(Position(24, 6), Box(3, 1), Solid(),            # a lift over the gap
                         Patrol([(24, 6), (24, 1)], speed=3, wait=0.5), Sprite("═══", "#c8a060"))
        self.world.spawn(Position(19, 3), Trigger(), Sprite("$", "bold #ffd24a"), tags=("coin",))

    def touch(self, body, other):
        if other.tagged("coin"):
            other.destroy()

    def fixed_update(self, dt):
        keys = self.keys                            # held, pressed and released this step
        self.hero[Velocity].dx = 8 * keys.axis("left", "right")
        if keys.tapped("up", "space"):
            self.physics.jump(self.hero, 22)
        if keys.let_go("up", "space"):
            self.physics.cut_jump(self.hero)        # let go early: a shorter jump
        if keys.tapped("down"):
            self.physics.drop(self.hero)
        self.world.step(dt)

    def draw(self, s):
        self.physics.tiles.draw(s)
        self.world.draw(s, self.alpha)
```

### Tiles

`Tiles(rows)` reads rows of text: `#` is solid, `=` is a one-way floor (jump up through it, land on
it, `drop` down through it), anything else is open. `legend=` changes the characters,
`size=(w, h)` the size of a tile in world units, and `outside="solid"` closes the edges.
`Tiles(ask=fn)` asks `fn(column, row)` instead, for worlds made on the fly, and
`Tiles.from_map(tilemap)` makes what can't be walked on in a realm map solid. `tiles.set(column,
row, "solid")` changes one (a door opening), `tiles.at(x, y)` says what's under a point, and
`tiles.draw(s, origin)` draws them.

### Bodies

| `Body(...)` | |
|---|---|
| `gravity` | how strongly gravity pulls (1 normal, 0 for top-down games and flying things) |
| `bounce` | speed kept on hitting something (0 stops dead) |
| `max_fall` | fastest fall (the Physics setting otherwise) |
| `solid` | False: a ghost that passes through everything |
| `coyote`, `buffer` | seconds for coyote time and jump buffering (0.1 each) |
| `on_ground`, `wall`, `on_ceiling`, `ground` | what it bumped into in the last step (`wall` is -1, 0 or 1; `ground` the id of the solid stood on) |
| `air_time`, `crushed` | seconds since last on the ground; pinned by a moving platform this step |

A body needs a `Position` (and usually a `Box`); physics adds a `Velocity` if it has none.
A sprite is drawn at its entity's position, the top-left of its box. For a hero two cells tall
drawn as one character, `Sprite("@", dy=1)` puts it at the feet, where it stands.

`physics.jump(e, speed)` jumps if the body is on the ground, or left it less than `coyote` seconds
ago without jumping. Otherwise it remembers the jump for `buffer` seconds and jumps on landing,
so a press a moment early isn't lost. `physics.cut_jump(e)` keeps half the upward speed: call it
when the jump key is let go, for short and long jumps. `physics.drop(e)` falls through one-way
floors.

`physics.move(e, dx, dy)` slides any entity with collisions and returns how far it went and what
stopped it; `physics.blocked(e, dx, dy)` asks without moving.

### Solids and moving platforms

An entity with `Solid()` is a wall to bodies; `Solid(one_way=True)` is a ledge. Give it a
`Velocity`, or a `Patrol(points, speed, loop=False, wait=0)` that walks it along points (back and
forth, or round with `loop`), and it becomes a moving platform: bodies standing on it go with it,
bodies in its way are pushed, and a body pushed into a wall has `crushed` set for that step.
Moving solids aren't stopped by tiles: they go where they're sent.

### Triggers and touches

An entity with `Trigger()` doesn't block anything but reports bodies that overlap it, every step
they do (or once ever, with `Trigger(once=True)`): coins, spikes, doors, checkpoints. Two bodies
that overlap touch too. After each step `physics.touches` holds the pairs (the body first), and
`physics.touching(e, tag=...)` the things one entity touched; `on_touch=fn` is called for each.

### Rays

`raycast(x, y, dx, dy, reach, tiles=..., world=...)` follows a ray and returns a `Hit` with the
point, the distance, the side struck (`normal`) and what it struck: a tile's column and row, or an
entity (by default one with a `Solid`; `kinds=` and `tag=` choose others, `ignore=` skips some).
One-way floors stop rays only with `one_way=True`, and only from above. `physics.raycast(...)`
uses the physics' tiles and world, and `physics.line_of_sight(a, b)` says whether two entities or
points can see each other: for guards, turrets and lights.

Three hundred bodies and twenty moving platforms take about 6 ms a step.

## Held keys

Games need to know which keys are *held*: run while right is down, charge while space is down,
jump higher the longer up is held. Terminals were made for typing. They send a key when it's
pressed and again as it repeats, and most never say when it's let go.

A `GameScene` asks the terminal for more when it opens. Terminals that speak the kitty keyboard
protocol (kitty, Ghostty, WezTerm, Alacritty, iTerm2, foot) then send a release for every key, and say
which presses are repeats; on Windows the console's own key-up records do the same. There, held
keys are exact, and several at once (up and right for a diagonal, shift to run) work.

Elsewhere (Apple Terminal, the Linux console, tmux) a key counts as held from its press until
its repeats stop: half a second after a press with no repeat yet (longer than the usual pause
before keys start repeating), or 0.15 s after the last repeat. So a quick tap counts as held for
half a second.

There's a second catch: only the last key pressed repeats. Hold right to run, press up to jump,
and right goes quiet though your finger is still on it. So a key that was repeating when another
key interrupted it is *latched*: it stays held while other keys keep coming, and for 0.75 s after
the last of them, or until it's pressed again. Running jumps work; letting go of right during the
jump isn't noticed until the latch runs out, and after landing, keep running by pressing right
again. Games that need exact control play best in a terminal with releases (on a Mac, Ghostty,
kitty, WezTerm or Alacritty; iTerm2 too, with its setting that lets apps change how keys are
reported); the rest work everywhere. The first real release turns timing out off for good.

With two opposite keys held, `axis` goes the way of the one pressed last, so turning round never
leaves the hero standing still. `HeldKeys(hold=0.5, gap=0.15, latch=0.75)` changes the timings.

Latching suits running and jumping, but in first person it means walking on while you turn after
letting go of up. A scene sets `key_latch = 0.4` (seconds) to let go of a latched key that soon
whatever else is still coming; the dungeons and `hearthglyph sectors` do. Walking then stops a
moment after you start turning, so press up again to walk on.

### Each step

At the start of every step a game scene takes `self.keys`, a `KeyFrame`:

| | |
|---|---|
| `"right" in self.keys`, `self.keys.down("left", "a")` | held now |
| `self.keys.tapped("space")` | went down since the step before |
| `self.keys.let_go("space")` | went up since the step before |
| `self.keys.axis("left", "right")` | -1, 0 or 1 (with both held, the one pressed last wins) |
| `self.keys.held_for("space")` | seconds it has been held |
| `self.keys.held`, `.pressed`, `.released` | the sets themselves |

A key pressed and let go between two steps is in both `pressed` and `released`, so a tap is never
lost however low the logic rate. In a game scene `held_for` counts steps (a key held for 30 steps
at 60 a second has been held 0.5 s), so it's the same live and in a [replay](#replays-and-ghosts).

Keys are named without Shift and without modifiers: `"a"` whether or not Shift is down, `"1"` for
the key that types `!` (where the terminal says which key it was), `"left"` for ctrl+left. With
releases, the modifier keys are keys too: `"left_shift"`, `"right_ctrl"`, `"left_alt"`, and
`"shift"`, `"ctrl"` and `"alt"` for either side. Without releases, modifiers count as held while a
key pressed with them is.

### Outside a game scene

Every `App` has `app.held` (a `HeldKeys`), up to date for any scene: `app.held.is_held("left")`,
`app.held.all_held("ctrl", "s")`, `app.held.axis("left", "right")`, `app.held.held_for("space")`,
and `app.held.frame(previous)` for a `KeyFrame` of your own. `app.held.releases` says whether real
releases have arrived. A scene of your own can ask for releases with `key_releases = True`, and
its `handle` then gets `KeyRelease` events too (other scenes don't, so menus and forms behave as
before); `App(..., key_releases=True)` asks from the start.

## Cameras

A level is usually bigger than the screen. A `Camera` decides which part shows: it is the world
point drawn at the view's top-left, and it follows a target (usually the hero) through the level.

It doesn't follow rigidly. The target can move about a **deadzone** in the middle of the view
without the camera moving, so small steps don't slide the whole screen; once it crosses the
deadzone's edge, the camera **eases** after it (`smoothing` is roughly how many seconds it takes),
**looks ahead** the way the target is moving (`lookahead` seconds of its velocity), and stays
inside the level's **bounds**, so the void beyond the edges never shows.

```python
from hearthglyph.engine import (GameScene, World, Position, Velocity, Box, Sprite, Physics, Tiles,
                                Body, Trigger, Camera, Layer, draw_layers)

GROUND = "#" * 40 + "    " + "#" * 60 + "   " + "#" * 97
LEVEL = [" " * 200] * 9 + ["#" + " " * 198 + "#", GROUND]

MOUNTAINS = Layer(["      /\\             ", "  /\\ /  \\    /\\       ", " /  \\    \\__/  \\  /\\  "],
                  style="#3a4a6a", factor=0.3, at=(0, 5))
CLOUDS = Layer(["   ~~~           ~~      "], style="#556677", factor=0.1, at=(0, 1))


class Scroller(GameScene):
    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(LEVEL), on_touch=self.touch).attach(self.world)
        self.hero = self.world.spawn(Position(3, 7), Box(1, 2), Body(), Velocity(),
                                     Sprite("@", "bold #ffd27a", depth=1, dy=1))
        self.world.spawn(Position(120, 8), Trigger(), Sprite("⚷", "bold #ffd24a"), tags=("key",))
        self.door = self.world.spawn(Position(190, 8), Box(1, 2), Sprite("▌", "#a06030", dy=1))
        self.camera = Camera(self.hero, deadzone=(10, 4), lookahead=0.25,
                             bounds=Camera.bounds_of(self.physics.tiles))

    def touch(self, body, other):
        if other.tagged("key"):
            other.destroy()
            self.camera.shake(0.3)
            self.camera.pan_to_entity(self.door, 2.0, then="follow")   # show where it opens

    def fixed_update(self, dt):
        keys = self.keys
        moving = not self.camera.panning                # hold still while the camera shows the door
        self.hero[Velocity].dx = 12 * keys.axis("left", "right") * moving
        if moving and keys.tapped("up", "space"):
            self.physics.jump(self.hero, 22)
        if keys.let_go("up", "space"):
            self.physics.cut_jump(self.hero)
        self.world.step(dt)
        self.camera.update(dt)                          # after things have moved

    def draw(self, s):
        origin = self.camera.origin(self.alpha, s)      # blended, shaken, whole cells
        draw_layers(s, [CLOUDS, MOUNTAINS], origin)     # far to near
        self.physics.tiles.draw(s, origin)
        self.world.draw(s, self.alpha, origin=origin)
```

Call `camera.update(dt)` every step after the world moves, and draw everything with the same
`camera.origin(alpha, s)`: passing the surface keeps the camera's idea of the view's size up to
date (so it works when the terminal is resized), and the origin is rounded to whole cells so tiles
and sprites stay lined up.

| `Camera(...)` | |
|---|---|
| `follow` | an entity (its box's centre), a `Position`, a function giving `(x, y)`, or None |
| `deadzone=(w, h)` | the free area in the middle of the view (0, 0: always centred) |
| `smoothing` | seconds to ease most of the way (0.15; 0 follows exactly) |
| `lookahead` | seconds of the target's velocity to look ahead by |
| `bounds=(left, top, right, bottom)` | what the camera may show; `Camera.bounds_of(tiles)` gives a level's |
| `offset=(x, y)` | where the target sits from the view's centre (`(0, 3)`: lower, showing more sky) |

`camera.follow(other, snap=True)` switches target (jumping straight there with `snap`);
`camera.snap()` jumps to the target, and `camera.look_at(x, y)` centres a point at once.
`camera.to_screen(x, y)` and `camera.to_world(column, row)` convert between the world and the view
(for mouse clicks), `camera.sees(x, y, w, h)` says whether a box is in view, and `camera.area` is
the world rectangle on screen.

### Pans and shake

`camera.pan_to(x, y, seconds, ease="in_out_sine", then="hold", on_done=None)` glides to a point,
for cutscenes: showing the door a lever opened, a boss arriving. With `then="hold"` it stays there
until `camera.release()` (or `follow`); with `then="follow"` it eases back to the target.
`camera.pan_to_entity(e, seconds)` glides to an entity. `camera.panning` is true meanwhile, so the
game can hold the hero still.

`camera.shake(amount)` shakes the view: 0.3 for a hit, 0.8 for an explosion; shakes add up and
die away, and reduced motion turns them off. It uses the same `Shake` as the rest of the toolkit.

### Parallax

A `Layer` is a background that moves slower than the world, which gives a sense of depth: hills
far away barely move as the hero runs past them. `factor` is its speed against the camera's (0
for a sky that never moves, 0.3 for far mountains, 1 for something on the world's own plane;
`(across, down)` for both directions), `rows` are lines of text whose spaces are see-through,
`style` colours them (one style, or a dict of character to style), `repeat` tiles them across
(`"both"` down as well), and `at` places them. Draw them before the world, far to near, with
`draw_layers(s, layers, origin)`.

### Split screen

`split(s, parts=2, across=True)` cuts a surface into views side by side (or stacked with
`across=False`), with a divider between them. Give each view a camera of its own:

```python
def draw(self, s):
    for view, camera in zip(split(s), (self.camera1, self.camera2)):
        origin = camera.origin(self.alpha, view)
        self.physics.tiles.draw(view, origin)
        self.world.draw(view, self.alpha, origin=origin)
```

## Animation

An `Animation` part decides what an entity looks like each step. It holds named **clips** (runs
of frames: idle, run, jump, attack, hurt) and **transitions**, rules that say when to change clip.
The rules read **parameters**: most fill themselves in from the entity (`vx`, `vy`, `speed`, and
from a `Body` `ground`, `wall`, `ceiling`, `air_time`), and the game adds its own with
`anim.set(charging=True)` or fires one-off **triggers** with `anim.trigger("hurt")`. Clips can
mark frames with **events**, such as `"hit"` on the frame a sword lands or `"step"` when a foot
touches the ground, for damage and sounds. The art faces the way the entity is moving.

Art comes in **layers**: a body, then a sword, then a helmet, each its own sheet of frames.
Frame 9 of a clip shows frame 9 of every layer, so the sword follows the body through the swing,
and taking the helmet off is one call. `hearthglyph.engine.sample.kindle()` is a ready-made
character to start from.

```python
from hearthglyph.engine import (GameScene, World, Position, Velocity, Box, Sprite, Physics, Tiles,
                                Body, Health, Animation, Transition)
from hearthglyph.engine.sample import kindle, helmet_look
from hearthglyph.term.motion import Clip

DUMMY = Animation(
    {"stand": Clip([" O \n/|\\\n/ \\"]),
     "hit": Clip([" O \n\\|/\n/ \\", "  O\n /|\n/ \\"], fps=8, loop=False, next="stand")},
    transitions=[Transition("hit", trigger="hurt", force=True)], flip=False)


class Training(GameScene):
    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(["        ", "        ", "        ", "        ", "#" * 40])).attach(self.world)
        self.hero = self.world.spawn(Position(4, 1), Box(4, 3), Body(), Velocity(),
                                     kindle(on_event=self.event))
        self.dummy = self.world.spawn(Position(16, 1), Box(3, 3), DUMMY, Health(5),
                                      Sprite(style="#c8a060"), tags=("dummy",))

    def event(self, hero, name):
        if name == "hit":                                   # the frame the blade lands
            x, y, w, h = self.world.box_of(hero)
            reach = x + w + 1 if hero[Animation].facing > 0 else x - 2
            for target in self.world.within(reach, y, 2, h, tag="dummy"):
                target[Health].damage(1)
                target[Animation].trigger("hurt")

    def fixed_update(self, dt):
        keys, anim = self.keys, self.hero[Animation]
        busy = anim.state == "attack"
        self.hero[Velocity].dx = 0 if busy else 8 * keys.axis("left", "right")
        if keys.tapped("up"):
            self.physics.jump(self.hero, 18)
        if keys.tapped("x"):
            anim.trigger("attack")
        if keys.tapped("h"):                                # helmet off and on again
            if anim.unequip("helmet") is None:
                anim.equip(helmet_look())
        self.world.step(dt)

    def draw(self, s):
        self.physics.tiles.draw(s)
        self.world.draw(s, self.alpha)
        s.text(0, 0, f"dummy {self.dummy[Health].hp:g}/5 · {self.hero[Animation].state}")
```

### Clips and rules

A clip is the toolkit's `Clip(frames, fps=8, loop=True, events={}, next=None, priority=0)`. One
that doesn't loop goes on to `next` when it ends, and while it plays only a clip of the same or
higher `priority` can interrupt it, so an attack plays out unless something more important, like
getting hurt, cuts in.

`Transition(to, when=None, source="*", trigger=None, after=False, force=False)` is one rule. The
rules are checked every step in order, and the first that applies wins, unless it can't interrupt
the clip playing; then the next rule is tried.

| | |
|---|---|
| `when` | conditions on parameters: `{"speed>": 0.5, "ground": True}` (`>`, `>=`, `<`, `<=`, `==`, `!=` after the name; none means equal), or a function `fn(anim) -> bool` |
| `source` | the clip it starts from: a name, a list of names, or `"*"` for any |
| `trigger` | only when this trigger was fired since the step before |
| `after` | only once the current one-off clip has finished (land, then stand) |
| `force` | interrupt a clip of higher priority |

Conditions are plain data, so a character can live in a file: `Transition.from_data({"to": "run",
"when": {"speed>": 0.5}, "from": "idle"})` reads one. A parameter that isn't set fails its
condition.

### The Animation part

`Animation(clips, layers=None, transitions=(), start=None, auto=True, flip=True, on_event=None)`.
`anim.state` is the clip playing and `anim.frame` the frame, `anim.finished` says a one-off clip
has ended, and `anim.events` holds what happened in the last step (`on_event(entity, name)` gets
each too, with `"end:attack"` when a one-off clip ends). `anim.play(name)` switches at once,
past the rules. `anim.facing` is 1 for right and -1 for left: it follows `vx` (with `flip`), or
`anim.face(-1)` sets it.

The `animations` system (part of every world, after movement and physics) steps each animation
and puts its frame on the entity's `Sprite`, making one if there's none.

### Layers

A `Look(sheet, palette, name="", dx=0, dy=0, visible=True)` is one layer: `sheet` is a list of
frames, each rows of palette characters (`.` and space are see-through), two pixels to a cell.
`dx` shifts it across in cells and `dy` down in pixels. Layers paint bottom first.

`anim.equip(look)` puts a layer on top (or in place of one with the same name, or `above="body"`),
`anim.unequip("sword")` takes it off, and `anim.layer("helmet")` finds one. After changing a
layer in place (its palette, or `visible`), call `anim.changed()`. `recolor(palette, {"#d8501c":
"#3050c0"})` makes palette swaps: a second player in blue, a hero tinted green by poison.

Frames are painted together once and remembered, so a crowd of the same character costs little.
Without layers, a clip's frames are the text to show, and multi-line text works (its spaces are
see-through); mirrored text turns `/`, `(`, `<` and the like round.

## Developer tools

### The overlay

`DevOverlay(world=..., camera=..., scene=...).attach(app)` puts a panel over the game, shown and
hidden with **F3**:

- frames a second (green when the app keeps up with its `fps`, yellow, then red) and how long a
  frame takes to draw
- how many cells the last frame redrew and how many bytes it sent: the terminal's real cost
- logic steps a second against the scene's `rate`, the step number, whether it's paused, and time
  dropped by slow frames
- the number of entities, the time a world step takes, and the slowest systems
- the camera's position, the keys held (and whether the terminal sends releases or they're timed)
- anything you add with `overlay.watch("hero", lambda: hero[Position])`

**F4** outlines every entity's box where it's drawn (boxes too thin to outline are tinted): the
quickest way to see why something collides or doesn't. Attaching an overlay turns on the world's
`profile`, so `world.timings` holds each system's milliseconds. `detach()` takes it away.

### Time controls

`TimeControls(scene).attach(app)` puts time on keys, for tuning a jump's arc, a fighter's frames
or a boss's pattern:

| | |
|---|---|
| **F5** | pause, and carry on |
| **F6** | one step (pausing first) |
| **F7**, **F8** | slower and faster: ×1/16, ×1/8, ×1/4, ×1/2, ×1, ×2, ×4 |
| **F9** | back to full speed, running |

While time isn't running normally a note in the top-left corner says so (`⏸ paused · tick 1204`,
`▶ ×1/4`), and the overlay's logic line shows the speed. Keys are chosen with
`TimeControls(scene, pause="p", step=".", slower="[", faster="]", normal="0")`; on a Mac the
F-keys usually need fn held. `controls.step(10)` runs ten steps from code.

### Hot reload

`HotReload().attach(app)` checks files twice a second on the app's clock and reloads those that
change, so you can edit a level or a sprite in another window and see it in the running game:

```python
reload = HotReload().attach(self.app)
reload.tiles(self.physics.tiles, "level.txt")       # rows of # and =, or JSON with a legend
reload.look(self.hero[Animation], "body", "kindle.json")   # a sprite file: the sprite editor's
reload.watch("enemies.json", lambda path: self.load_enemies(path))   # anything else
```

Tiles are changed in place, so physics and the camera carry on with them; a layer keeps its place
and offset. A file that fails to load, half-saved or with a mistake in it, leaves the game as it
was: the error is shown as a toast and kept in `reload.errors`, and the file is tried again when
it next changes.

`Tiles.load(path)` and `Tiles.read(path)` read level files: plain text, one row a line, or JSON
`{"rows": [...], "legend": {"#": "solid", "=": "one_way"}}`. `load_look(path, name)` reads a
sprite file into a `Look`, and `save_look(look, path)` writes one, so a layer can be opened in
the sprite editor.

### Editing Kindle while the game runs

```python
from hearthglyph.engine import save_look
from hearthglyph.engine.sample import kindle

save_look(kindle().layer("body"), "kindle.json", key="kindle")
```

Then run the game with `reload.look(hero[Animation], "body", "kindle.json")` in one window, and
`hearthglyph spriteedit kindle.json` in another. Each time you save in the editor, Kindle changes
in the game.

## Scripted sequences

Cutscenes and boss patterns are sequences: walk here, say this, wait, pan over there, fire eight
times, pause, again. Written as code that runs every step they become a tangle of timers and
flags. Written as a **script** they read top to bottom: a generator function where each `yield`
says what to wait for, and the script carries on from there when it's done.

A `Director` runs the scripts. Attach it to the world and it runs inside every world step, on the
game's own time: scripts pause when the game pauses, and play the same way at any frame rate.

```python
from hearthglyph.engine import (GameScene, World, Position, Velocity, Box, Sprite, Physics, Tiles, Body,
                                Solid, Trigger, Lifetime, Camera, Director, wait, walk_to, say, pan_to,
                                wait_for)
from hearthglyph.engine.sample import kindle

LEVEL = [" " * 60] * 6 + ["#" * 60]


class Gatehouse(GameScene):
    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(LEVEL), on_touch=self.touch).attach(self.world)
        self.director = Director().attach(self.world)
        self.hero = self.world.spawn(Position(2, 3), Box(4, 3), Body(), Velocity(), kindle())
        self.warden = self.world.spawn(Position(24, 4), Box(1, 2), Sprite("W", "bold #c8a060", dy=1))
        self.gate = self.world.spawn(Position(30, 2), Box(1, 4), Solid(), Sprite("█\n█\n█\n█", "#8a6a40"))
        self.turret = self.world.spawn(Position(50, 1), Sprite("◘", "#e07060"))
        self.camera = Camera(self.hero, bounds=Camera.bounds_of(self.physics.tiles))
        self.hits = 0
        self.director.events.on("gate_opens", self.gate.destroy)
        self.director.start(self.opening, name="cutscene")

    def opening(self, d):
        yield walk_to(self.hero, 16)                         # walks in, animated, under physics
        yield say("Halt! Who goes there?", who=self.warden)  # waits for a key
        yield say("Kindle, from the hearth.", who=self.hero)
        yield pan_to(self.camera, 31, 4, 1.2)                # show the gate
        d.events.emit("gate_opens")
        yield wait(0.6)
        yield pan_to(self.camera, 50, 4, 1.0)                # and what waits beyond it
        yield say("Mind the turret.", who=self.warden, seconds=1.5)
        self.camera.release()
        d.start(self.turret_pattern, name="turret")

    def turret_pattern(self, d):
        while True:                                          # until the turret is stopped
            for dx, dy in ((-8, 0), (-7, 3), (-6, 5), (-7, -3)):
                self.world.spawn(Position(50, 1), Velocity(dx, dy), Box(1, 1), Trigger(),
                                 Lifetime(4), Sprite("•", "#ffcf5a"), tags=("spark",))
                yield wait(0.15)
            yield wait(1.0)

    def touch(self, body, other):
        if body == self.hero and other.tagged("spark"):
            other.destroy()
            self.hits += 1
            self.camera.shake(0.3)

    def handle(self, ev):
        if ev in ("enter", "space") and self.director.advance():   # on with the speech
            return True
        return False

    def fixed_update(self, dt):
        if not self.director.running("cutscene"):            # the player has control again
            self.hero[Velocity].dx = 8 * self.keys.axis("left", "right")
            if self.keys.tapped("up"):
                self.physics.jump(self.hero, 18)
        self.world.step(dt)
        self.camera.update(dt)

    def draw(self, s):
        origin = self.camera.origin(self.alpha, s)
        self.physics.tiles.draw(s, origin)
        self.world.draw(s, self.alpha, origin=origin)
        self.director.draw_speech(s, origin)
```

### What a script can wait for

| | |
|---|---|
| `wait(seconds)`, or just `yield seconds` | game time |
| `yield None`, `next_step()` | the next step |
| `wait_until(test, timeout=None)` | until `test()` is true (its value comes back) |
| `wait_for("name", where=None, timeout=None)` | an event on the bus (its data comes back as a dict) |
| `walk_to(entity, x, speed=6)` | walk across under physics, animated; True on arrival, False if stuck against a wall |
| `move_to(entity, x, y, seconds= or speed=)` | glide straight there, through anything (flying things, cutscene props) |
| `say(text, who=None, seconds=None)` | a speech bubble over `who` (a caption without), until `director.advance()` or `seconds`; the text takes style and effect markup (`[shake]Halt![/]`, see `hearthglyph.term.textfx`) |
| `pan_to(camera, x, y, seconds)` | a camera pan, until it arrives (`then="hold"` keeps it there until `camera.release()`) |
| `play(entity, "clip", wait=True)` | an animation clip, to its end |
| `call(fn, ...)`, `emit("name", ...)` | do something and carry on at once |
| `together(a, b, ...)`, `race(a, b, ...)` | several at once: all of them, or the first (the rest are stopped) |
| a generator, or a `Task` | another script, to its end (its `return` value comes back) |

A command of your own is a `Command` with `start(director)`, `update(director, dt) -> done`,
`result`, and `stop(director)` for when it's cancelled.

When the entity of a `walk_to`, `move_to` or `play` is destroyed (a foe struck down in the middle
of its swoop), the command ends there and the script carries on; `walk_to` gives False.

### The director

`director.start(script, *args, name="")` starts a generator function (called with the director
first) or a generator, and returns its `Task`: `task.done`, `task.result`, `task.paused`,
`task.cancel()`. `director.running("cutscene")` says whether one is still going (handy for
taking control from the player), `director.stop("turret")` stops every task with a name, and
`director.stop_all()` stops everything. A script whose loop never waits is stopped with an error
rather than freezing the game.

**Timers** run on game time too: `director.after(2.0, fn)` and `director.every(0.5, fn, times=3)`
return tasks to cancel.

**Speech**: `director.advance()` finishes typing the newest line, then moves past it; bind it to a
key. `director.draw_speech(s, origin)` draws bubbles over the speakers (with the camera's origin)
and captions along the bottom.

### The event bus

`director.events` is a `Bus`: parts of a game that don't know each other talk through it.
`on("coin", fn)` calls `fn(**data)` for every `emit("coin", value=5)` and returns a function that
stops it; `once` is for one time only; `on("*", fn)` hears everything as `fn(name, data)`.
`post` queues an event until the director's next step, so whatever sent it finishes first.

## Replays and ghosts

### Replays

A game scene's logic runs in fixed steps, and each step starts from `self.keys`. So if the keys
of every step are kept, and the game's random numbers come from a known seed, the whole game can
be played again exactly: for watching a good run, sharing one, or finding a bug that happened
once. That's a `Replay`:

```python
replay = scene.record(meta={"level": 1})       # from the next step
...                                            # the player plays
scene.stop_recording().save("best.replay")

again = MyGame()                               # a fresh game, as at the start of the recording
again.play(Replay.load("best.replay"))
```

While a replay plays, the scene's keys and deferred events come from it, and the player's are
set aside; when it runs out, `on_replay_end()` is called and the player has the keys again
(`scene.stop_replay()` ends it early, `scene.replaying` says whether one is playing). It plays
back the same at any frame rate.

For a game to replay exactly, three things matter:

- take input from `self.keys` and `defer` (`on_input`), not straight from `handle`
- take random numbers from `self.rng` (seeded by `self.seed`), never from the `random` module
- start the replay on a fresh game, as the recording was

A replay stores only what changed, so a minute of play is a few kilobytes of JSON. It also keeps
`seed`, `rate`, `length` (in steps) and your `meta`.

**Checking it**: give the scene a `digest()` that sums up its state (the hero's position, the
score) as a short string. A recording keeps one every second, and playback compares them:
`scene.desync` is the first step where the game went its own way, usually a random number not
taken from `self.rng`, or input read outside `self.keys`.

### Ghosts

A ghost is lighter than a replay: just where a character was at each step and how it looked,
drawn faded beside the player: your best lap, a friend's run.

```python
track = GhostTrack.recording(world, hero)          # records after every world step
...
track.stop()
if keep_best(store, "ghost-level1", track):        # kept if it's faster than the one saved
    app.toast("A new best!")

best = GhostTrack.from_data(store.load("ghost-level1"))
spawn_ghost(world, best, layers=hero[Animation].layers)   # races alongside, faded
```

`spawn_ghost(world, track, layers=(), fade=0.6, style="#6a7480", loop=False)` makes an entity
that follows the track one step per world step. With the character's layers it shows the same
frames, facing the same way, in a palette faded toward the background (`fade_palette`); without,
text frames are drawn in `style`. `GhostTrack` saves and loads like a replay (`save`, `load`,
`to_data`, `from_data`), and `track.seconds` is how long the run took.

## Settings, controls and achievements

### Settings

`GameSettings()` holds what every game shares, kept with hearthglyph's other options so the
title screen's Options and each game's menu agree:

| | |
|---|---|
| `volume`, `effects_volume`, `music_volume` | 0 to 100; `settings.volume("effects")` is the share to play at, 0 to 1. `settings.play("jump")` plays a sound at that volume through `settings.sounds`, a `hearthglyph.term.sound.Player` (silent where the computer can't play sound) |
| `color_aid` | `off`, `protanopia` (red-blind), `deuteranopia` (green-blind), `tritanopia` (blue-blind), `high_contrast` |
| `shake` | `full`, `half` or `off`: `settings.shake_scale` |
| `flashes` | `on` or `off`: `settings.flashes` says whether full-screen flashes may be shown |
| `reduce_motion` | `off` or `on`: shared with the whole toolkit (no shakes or freezes, fades for slides) |
| `captions` | `off` or `on`: every sound played through `settings.sounds` is captioned in `settings.captions`; `settings.captions.attach(app)` draws them |
| `mono` | `off` or `on`: every sound in the middle, for one ear or one speaker |

`settings["volume"]` reads one; `settings.set("shake", "half")` changes, saves and applies it.
`settings.apply_to(camera=camera, animation=hero[Animation])` sets a camera's `shake_scale` and
aids an animation's layers.

**Colour aids.** About one man in twelve has trouble telling some colours apart, most often red
from green. With a colour aid on, `settings.palette(colors)` returns the palette with the colours
that sight confuses moved apart (lighter, darker, or shifted toward what that sight sees well),
checked so that no new pair becomes confusable, and the rest left alone. Pass the colours that must
be told apart together: a whole sprite's palette, or a game's `{"danger": ..., "safe": ...}`.
`settings.looks(layers)` aids a character's layers together; `settings.color(c)` and
`settings.style("bold #c84030")` aid single colours as well as they can on their own. The work is
done in `hearthglyph.term.chroma`: `aid_palette`, `daltonize`, `boost_contrast`, and `simulate` and
`confusable` to see a palette as others do.

### Controls

`Controls(game, {"jump": ["up", "space"], ...})` names a game's actions and their keys. Players
can change them (bindings are kept per game), and the game reads actions, not keys:

```python
controls = Controls("platformer", {"left": ["left", "a"], "right": ["right", "d"],
                                   "jump": ["up", "space", "w"], "attack": ["x", "j"]})

def fixed_update(self, dt):
    act = controls.read(self.keys)
    self.hero[Velocity].dx = 8 * act.axis("left", "right")
    if act.tapped("jump"):
        self.physics.jump(self.hero, 18)
    if act.let_go("jump"):
        self.physics.cut_jump(self.hero)
```

`act.down`, `tapped`, `let_go`, `axis` and `held_for` work as on `self.keys`, for any of an
action's keys; replays still work, as they come from the step's keys. `controls.bind("jump",
"k")` sets an action's keys (taking them from any other action that had them), `add_key` adds
one, `reset()` restores the defaults, and `controls.label("jump")` is `"Jump: ↑ / Space / W"`.

### The menu

`app.push(SettingsScene(settings, controls))` opens the settings menu, usually from a pause menu:
volume bars and choices change with ←→; choosing an action waits for its new key (Esc keeps the
old one, Backspace then a key adds a second); Reset puts everything back. Every change applies at
once and is saved.

### Stats and achievements

```python
stats = Stats("platformer")
stats.add("coins")                          # counts, kept between plays
stats.best("lap", 41.2, lower=True)         # records: True if it's a new best

trophies = Achievements("platformer", stats, [
    Achievement("first-coin", "Shiny", "Pick up a coin", stat="coins", goal=1),
    Achievement("hoard", "Hoarder", "Pick up 500 coins", stat="coins", goal=500),
    Achievement("well", "Down the well", "Find the well", hidden=True),
], app=app)
trophies.unlock("well")                     # from the game's own code
app.push(AchievementsScene(trophies))
```

An achievement with a `stat` unlocks when that stat reaches its `goal`, and shows its progress
until then; one without is unlocked from code. Hidden ones show as `???` until they're earned.
Unlocking shows a toast (`on_unlock=` for your own fanfare) and is kept; ones already earned by
saved stats unlock quietly when the game starts. Stats save as they change, at most every
couple of seconds (`stats.save()` writes at once, at the end of a level).

## Sound

`hearthglyph.term.sound` makes every sound from a `Sound`: a wave, a pitch, an envelope and what
shapes it. `render(sound)` gives the samples, `wav(sound)` the file, and a `Player` plays them.
The first settings are the wave (`"sine"`, `"square"`, `"triangle"`, `"saw"`, `"pulse"` with its
`duty`, `"noise"`), `freq`, `slide`, `jump`, `vibrato`, `attack`, `sustain`, `release`, `punch`,
`volume`, `lowpass`, `highpass` and `crush`. The later ones are off until you set them, so a
sound written before them sounds and saves exactly as it did:

| Setting | What it does |
|---|---|
| `wave="pink"`, `"brown"` | deeper noise: pink is softer than white, brown a rumble (wind, the sea, engines); `freq` doesn't matter |
| `fm=(ratio, depth)` | a second wave at `ratio` × the pitch bends the first by `depth` cycles: bells at 3.5, metal at odd ratios, growls low |
| `drop=(semitones, seconds)` | starts that many semitones higher and falls to the pitch: a kick at `(36, 0.08)`, a zap, a beam firing |
| `decay`, `level` | after the attack, falls over `decay` seconds to `level` (0 to 1) and holds it till the release |
| `tremolo=(depth, speed)` | the volume wavers `speed` times a second: hums, engines, a shimmer |
| `resonance` | 0 to 0.95: the filter rings at its cut-off, the edge of a synth bass or a plasma hum |
| `bandpass` | keeps a band around this many Hz: radios, wind through a gap, a hollow voice |
| `sweep` | the filter's cut-off moves from where it starts (the low-pass, else the band, else 200 Hz) to this many Hz over the sound: risers, wah, a door opening |
| `duty_slide` | the pulse width changes this much a second, 0.05 to 0.95: the classic chip "wow" |
| `osc2=(semitones, mix)`, `wave2` | a second oscillator that many semitones away, mixed in by `mix`; `wave2` is its wave (one of `TONES`; empty: the same) |
| `unison=(voices, cents)` | up to 7 copies of the wave spread that many cents either side: thick leads, shimmer, a crowd of engines |
| `chord` | semitones played together: `(0, 7, 12)` is a power chord, `(0, 4, 7)` a major one, up to 5 notes |
| `drive` | 0 to 1: pushes the sound into a soft clip, from warm to fuzz |
| `ring=(hz, mix)` | multiplies the sound by a tone at `hz`: metal, robots, an alien's voice |
| `echo=(seconds, feedback)` | repeats that far apart, each `feedback` (up to 0.9) as loud as the last; `length` grows by the `tail` |

```python
from hearthglyph.term.sound import Player, Sound

hum = Sound(wave="saw", freq=55, sustain=1.5, lowpass=400, resonance=0.7, tremolo=(0.3, 7))
bell = Sound(wave="sine", freq=660, fm=(3.5, 0.8), decay=0.8, level=0, sustain=0.8, release=0.4)
riser = Sound(wave="pink", sustain=1.2, release=0.1, lowpass=200, sweep=6000, resonance=0.4)
riff = Sound(wave="saw", freq=82, chord=(0, 7, 12), drive=0.6, sustain=0.4, lowpass=2500)
Player().play(bell)
```

The ready-made `SOUNDS` include ones made this way: `alien`, `beam` (beaming up), `plasma`,
`phase_in` and `phase_out`, `cloak`, `clash` (sword on sword) and `bolt`, a heavier laser.
`random_sound` makes aliens and beams as well as coins, lasers and the rest. Stacked sounds take
longer to make, about as long as they last for a power chord with unison, so play them through a
`Player`, which makes each one once and keeps it.

`hearthglyph sounds` has a slider for each of them (the panel scrolls), and the code for the
sound you've made shows under its wave.

### The mix

A `Player` sends each sound through a **bus**: `"effects"` unless `play(bus=...)` names another
(`"ui"`, `"voice"`, `"music"`, or any name of your own). Each bus has a volume, and can be ducked:

```python
player.set_bus("ui", 0.6)                        # menus a little quieter
player.duck("effects", by=0.3, seconds=1.5)      # everything else down while the boss roars
player.duck_under("voice", ("music", "effects"), by=0.35)   # speech always heard over the rest
player.limit("step", voices=2, gap=0.08)         # footsteps never pile up
player.play("step", vary=0.75)                   # a quarter-step pitch change at random, each time
player.play("charge", pitch=-5, fade_in=0.2)     # lower and slower, fading in
player.play("alarm", priority=10)                # stops the least important sound if voices are full
```

Each sound is its own file played by the computer's player, so its volume is settled as it
starts: a duck or a bus change is heard on sounds started after it. Music is the exception: a
`Music` that `follows` the player carries on from where it is at the new level (below).
`pitch` and `vary` change a sound as a tape would, faster and higher or slower and lower, and
each quarter step is made once and kept. `repitch(samples, semitones)` and
`faded(samples, fade_in, fade_out)` do the same to samples of your own.

### Sound in the world

`player.play_at(sound, at, listener, reach=30)` plays a sound from a place: quieter with distance
(gone past `reach`), panned to its side, and half as loud and more muffled through each wall.
Give `solid=lambda x, y: ...` and it counts the walls on the line between them; or say `walls=`.

```python
player.play_at("clash", (orc.x, orc.y), (hero.x, hero.y), reach=40, solid=level.blocked)
player.place = "cave"                      # every sound from now on rings in the cave
player.play("step", room=None)             # except this one
player.play("door", muffle=600)            # heard from the next room
```

`ROOMS` names places by their reverb, `(size, wet)`: `cell`, `room`, `hall`, `church`, `cave` and
`outside` (none). `hear(at, listener, reach)` gives the share and pan without playing anything,
`walls_between(a, b, solid)` the count, and `muffled(samples, cutoff)` and `reverb(samples, size,
wet)` work on samples of your own. Reverb makes a sound longer by its ring, up to three seconds.

**Ambience.** `hearthglyph.term.ambience` loops a bed of sound under a place, with little sounds
coming and going over it, each from a side:

```python
from hearthglyph.term.ambience import Ambience

self.ambience = Ambience(follows=self.settings.sounds)
self.ambience.play("rain", fade_in=2)       # returns at once
...
self.ambience.update()                      # each frame: loops it, plays the drips
```

`BEDS` has `wind`, `rain`, `fire` (with crackles), `cave` (drips, in the cave's reverb), `sea`
(gulls now and then), `night` (crickets) and `machine` (a hum and its clanks). A `Bed` of your own
is any `Sound` held for 1 to 9 seconds, blended at the end into its start so it goes round without
a seam (`seamless` does that to any samples), with `Extra` sounds at random times: `Extra(sound,
every=(2, 6), volume=1, spread=0.8, vary=0.5)`. Ambience plays on a player of its own, so it never
takes an effect's voice, and follows the `"ambience"` bus of the player it `follows`.

### Voices

`hearthglyph.term.voice` gives characters a voice, three ways:

```python
from hearthglyph.term.anim import typewriter
from hearthglyph.term.sound import Player
from hearthglyph.term.voice import Sample, Speech, Talker

player = Player()
talker = Talker(player, "elder")             # blips, a little tone a letter
shown = typewriter("Mind the step, child.", 0.4)
talker.typed(shown)                          # each frame, with the text shown so far
player.play(Speech("Halt! Who goes there?", "robot"))       # a made voice reads it aloud
```

`VOICES` has `hero`, `elder`, `child`, `beast`, `sprite`, `robot` and `ghost`; a `Voice` of your
own is a pitch in Hz, a speed, a size (above 1 small and bright, below 1 big and dark), how
robotic it is, and the wave its blips use. `blip(char, voice)` is one letter's tone (the same
letter always the same), and `Talker(every=2)` blips every second letter so it chatters rather
than buzzes. `speak(text, voice)` gives the speech's samples: each letter sounded from a buzz
through two resonances, as old speaking machines did, a sentence falling to its end and a
question rising. It's a made voice, clear enough for a robot, a spirit or a gruff guard rather
than a person.

A recording is a `Sample`: `Sample.load("line.wav")`, then `trimmed(start, end)`,
`trim_silence()`, `normalised()`, `louder(by)`, `pitched(semitones)`, `reversed()`,
`faded(in, out)`, `radio()`, `robot(amount)` and `in_room("hall")`, each giving a new sample,
and `save(path)`. It plays like any sound, through `player.play(sample, bus="voice")`.

`hearthglyph voices` is the voice lab: choose a speaker, hear the line said, or typed out in
blips. `hearthglyph voices line.wav` edits a recording: marks to trim between, and a key for each
edit, ctrl+z to undo and ctrl+s to save a new WAV.

### Sound you can see

`hearthglyph.term.soundview` draws sound and writes it down:

```python
from hearthglyph.term.sound import SOUNDS, Player
from hearthglyph.term.soundview import Captions, draw_spectrum, draw_wave, level, spectrum

samples = SOUNDS["explosion"].render()
loudness = level(samples, at=0.1)                 # 0 to 1, a tenth of a second in
bands = spectrum(samples, bands=24)               # low pitches to high, each 0 to 1
player = Player()
player.captions = Captions()                      # [explosion] ▶ on screen as it plays
player.play("explosion", pan=0.8)
```

`draw_wave(surface, samples, at=0.5)` fills a surface with the waveform (with a play head), and
`draw_spectrum(surface, bands)` with bars rising from the bottom. `peaks(samples, columns)` gives
the highs and lows to draw your own. The sound maker shows each sound's spectrum under its wave.

**Captions.** A player with `captions` writes each sound it plays as a caption, in brackets, for
a few seconds, with ◀ or ▶ when it came from a side; the same sound again soon counts up
(`[footsteps ×3]`) rather than filling the screen, and speech shows its words for as long as
they take to read. They're written even where there's no sound to hear. `CAPTIONS` names the
ready-made sounds (`clash` is "swords clash"); others are captioned by their own name, and
`captions.names[...]` changes one. `captions.attach(app)` draws them over every scene; a game's
`settings.captions` does when its Captions setting is on, and the title screen attaches it.
`player.mono = True` plays everything in the middle (the captions still say the side).

**Keeping time.** `music.beat()` and `music.bar()` say how far into the song it is, `pulse()` is
1 on each beat and falls away (for a light or a border that throbs with it), and `new_beats()`
says how many beats began since you last asked, to do something on each. `music.level()` and
`music.spectrum(bands)` are the song's loudness and pitches where it is now, for a visualiser.

## Music

`hearthglyph.term.music` gives a game songs on the same synth as its sounds. A `Song` is a few
channels (a lead, a harmony, a bass and drums to start with), patterns (rows down, a cell for each
channel) and an `order`, the patterns as they play. Every row lasts `60 / bpm / rows_per_beat`
seconds, and a cell is text: a note (`"C#4"`), a note on another instrument and how loud,
1 to 9 (`"C#4 bass 6"`), a drum on its own pitch (`"kick"`), `"off"`, or nothing, which lets the
note before go on.

```python
from hearthglyph.term.music import Music, Song

song = Song(title="Little march", bpm=132, patterns={"A": [
    ["C5", "E4", "C3", "kick"], ["", "", "", "hat"], ["G4", "", "", "snare"], ["", "", "", "hat"]]},
    order=["A", "A"])
self.music = Music(volume=self.settings.volume("music"))
self.music.play(song)                  # returns at once, and goes on under the game
...
self.music.update()                    # each frame: starts it again when it ends
self.music.stop()
```

Instruments are `Sound`s. One with `sustain=0` is held as long as its note, until the next note or
`off` on its channel; any other plays its own length, as a drum does. `INSTRUMENTS` has lead,
square, soft, bell, pluck, bass, power (a driven power chord), pad, kick, snare, hat and tom, and `Song(instruments={...})` adds
your own. `song.render()` is its samples one time through, exactly its length, so it loops without
a gap; `Music` makes them once, keeps the WAV, and plays it on a one-voice `Player` of its own, so
music never takes a voice from the sound effects. Playing the song already playing carries on
rather than starting over. `save_song` and `load_song` keep songs as JSON.

Music can move without starting over. `music.set_volume(0.4)` carries on from where it is,
`music.duck(0.4, seconds=3)` turns it down and back up, `music.fade_out(2)` fades away and stops,
and `music.play(song, fade_in=1.5)` fades in. `Music(follows=player)` follows that player's
`"music"` bus, its volume and its ducks, so `player.duck_under("voice")` lowers the music under
every line of speech; a game's `settings.music` already follows `settings.sounds`. These are
heard at the next `update()`, with a moment's break as the song carries on from its place.

**Following the game.** A song can have an `intro` (patterns played once, before the order
loops), `beats` to a bar (4 unless given) and named `layers`, each a set of its channels:

```python
song = Song(title="Siege", bpm=140, patterns={...}, intro=["I"], order=["A", "B"],
            layers={"explore": ["lead", "bass"], "fight": ["lead", "harmony", "bass", "drums"]})
music.play(song, layer="explore")          # the intro, then the loop, without the drums
music.layer("fight", on="bar")             # an enemy appears: the drums come in on the next bar
music.play(victory, on="end")              # the victory song once this time round ends
music.sting("coin", on="beat", duck=0.5)   # a short sound on the beat, the music under it
```

`on` is `"now"`, `"beat"`, `"bar"` or (for `play`) `"end"`, and `music.next(on)` says when that
is. A layer change carries on from where the song is; changes on the beat or bar happen at the
`update()` that reaches them, so call `update()` each frame for them to land in time.
`song.only(channels)` (or a layer's name) and `song.opening()` (the intro and the order once) are
the songs `Music` plays for these. The tracker keeps a song's intro and layers when it saves.

**The tracker.** `hearthglyph tracker [song.json]` writes them. The keyboard is a piano (`z s x d
c v g b h n j m` an octave from C, `q 2 w 3 e r 5 t 6 y 7 u` the one above): a key writes the note
under the cursor, sounds it and moves down. `1` writes `off`, backspace clears, `-` and `=` change
the octave, `9` and `0` choose the instrument, `k` makes it the channel's own, and `,` and `.`
change how loud the note is. Space plays the song with a play head running down the rows, enter
plays from the cursor. `o` goes to the order, where `←→` change the pattern a place plays, `i` adds
an empty pattern and `k` a copy, and `x` takes a place away. `p` sets the tempo, `l` a pattern's
length, `f` brings in a sound from the sound maker as an instrument, ctrl+e writes a WAV and ctrl+s
saves.

A cell can carry effects after its note: `/7` slides up 7 semitones over the note (`\7` down),
`~` adds vibrato (`~3` gentler, `~9` wider), and `+4,7` plays those semitones above it too, a
chord on one channel: `"C4 bass 6 /12"`, `"E4 ~ +3,7"`. In the tracker `;` sets them on the note
under the cursor. `M` marks a row, and the rows from the mark to the cursor are the block: `C`
copies it, `X` cuts it and `V` pastes at the cursor, every channel. `[` and `]` move the block's
notes (or, without a mark, the note under the cursor) a semitone, `{` and `}` an octave. `I`
opens the chosen instrument in the sound maker, and what you make there is kept in the song as
its own (shown with ✦). `transpose(text, semitones)` moves a cell's note in code.

**MIDI.** `W` in the tracker writes the song as a MIDI file any music program opens, `F` brings
one in in place of the song (ctrl+z takes it back), and `hearthglyph tracker tune.mid` opens one,
saving beside it as `tune.json`. In code, `hearthglyph.term.midi` has both ways:

```python
from pathlib import Path

from hearthglyph.term.midi import midi_to_song, song_to_midi
from hearthglyph.term.music import Song

song = Song(title="March", bpm=116, patterns={"A": [["C5", "E4", "C3", "kick"], ["", "", "", "hat"]]})
Path("march.mid").write_bytes(song_to_midi(song))       # a track a channel, drums on channel 10
back = midi_to_song(Path("march.mid").read_bytes(), rows_per_beat=4)
```

Written out, each channel is a track with its instrument as the nearest General MIDI one
(`GM_PROGRAMS`, `GM_DRUMS`), cell volumes as how hard notes are struck, and a chord's notes
written too; slides and vibrato stay behind. Read in, notes land on the nearest row, the drum
channel goes to the drums and the other parts to the lead, harmony and bass by how high they
sit (by name, for a file the tracker wrote). A part's notes struck together become its lowest
note with a chord above it, four bars make a pattern, and a pattern heard again is reused in
the order. Instruments come back as each channel's own.

`GameSettings().music` is a `Music` kept at the music volume (the volume times its Music share,
which Options sets), like `settings.sounds` for effects; `set_volume` starts a playing song again
at the new volume. hearthglyph's own games play theirs through `hearthglyph.games.options`:
`play_music(app, "march")` makes the song's sound off the app's thread the first time, keeps it
going round with a timer on the app, and stops it when the program ends. The songs are tracker
files in `hearthglyph/games/songs/` (`title`, `march`, `front`, `climb`, `crypt`, `cards`).

## The level editor

```sh
hearthglyph leveledit my-level.txt      # Ember Climb's editor (its levels to start from too)
hearthglyph climb my-level.txt          # play the level in Ember Climb
```

A text level is rows of characters under a few detail lines. `LevelFile` reads and writes it;
`Tiles.read` and the platformer template skip the details:

```text
; name: The Ember Mine
; par: 35
  @     $       e          G
#########   ###############
```

`LevelEditor` edits one, built on the toolkit's `GridEditor`, so every painting tool is there:
the number keys choose a brush (`[` and `]` step through them, `b` lists them all), space paints,
`x` erases, `r` `l` `c` draw rectangles, lines and ellipses, `f` fills, `m` mirrors, the mouse
draws, Ctrl+Z undoes. `p` edits the level's details. The sidebar checks the level as you paint
(a start, a flag, characters the game doesn't know). **F5 plays it, and F6 plays it from the
cursor**, which is the quick way to try one jump; the game's menu has "Back to the editor".

A game gives the editor its characters, its details and a way to play a level:

```python
from hearthglyph.engine import PLATFORMER_BRUSHES, Brush, LevelEditor, LevelFile, check_level
from hearthglyph.term import App, Scene

BRUSHES = PLATFORMER_BRUSHES + (Brush("h", "a heart", "♥", "bold #e05050"),)


class Playtest(Scene):                          # your game, given the level's text
    def __init__(self, text, back):
        self.level = LevelFile.parse(text)
        self.back = back                        # call it to go back to the editor

    def handle(self, ev):
        self.back()
        return True


editor = LevelEditor("level.txt", brushes=BRUSHES, playtest=Playtest,
                     fields=[("name", "Name"), ("sky", "Sky", ("night", "mine"))])
assert check_level(editor.level(), BRUSHES) == []      # a new level has a start and a flag
App(editor).run()
```

A `Brush` is one character: its name, how the editor shows it, and whether there's only one
(`unique`: painting it moves it) or a level must have one (`required`). `playtest(text, back)`
returns the scene to push; nothing it plays should be saved as a real run (Ember Climb's
playtests keep no times, ghosts or achievements). `starters={"The Hearth": text}` adds levels to
start from to the command palette (Ctrl+P), and `blank_level(width, height)` is a new level with
ground, a start and a flag.

## First person: sectors

`hearthglyph.engine.sector` draws levels the way Doom did: each room is a sector, a shape of
any number of corners with its own floor and ceiling heights, colours and light, and rooms
meet through openings. Steps are small sectors one above the other, a window is a sector whose
floor is too high to step onto, a courtyard has a sky for a ceiling. Looking up and down shears
the view, as Dark Forces did, so walls stay upright.

```python
from hearthglyph.engine.sector import Level, Mover, SectorView

level = Level()
hall = level.add_sector([(0, 0), (12, 0), (12, 8), (0, 8)], floor=0, ceil=4, name="hall")
for i in range(3):                                           # steps
    level.add_sector([(12 + i, 2), (13 + i, 2), (13 + i, 6), (12 + i, 6)], floor=0.5 * (i + 1), ceil=4)
level.add_sector([(15, -2), (26, -2), (26, 10), (15, 10)], floor=1.5, ceil=6, sky=True, name="yard")
level.link()
```

Corners go round either way; `link()` finds the edges two sectors share (splitting a long wall
where a small room opens off part of it) and makes them openings. `Level.from_grid` makes one
sector per open cell of a grid of characters, which is the raycaster's world drawn by the same
engine.

A `Mover` walks the level: walls stop it and it slides along them, it climbs steps up to `step`
(0.6) high, it won't pass where floor and ceiling are closer than its `height` (1.8), and it
falls off ledges (`update(dt)` does the climbing and falling). Its `camera` is at its eyes,
`eye` (1.6) above the floor. `SectorView(level, fog, fog_start, fog_end, sky)` draws a camera's
view onto a pixel canvas, fading into the fog with distance and dimming by each sector's light.

`hearthglyph sectors` walks round a keep (a hall with a window onto a garden, steps up to a
landing, a courtyard and pool open to the sky, a low passage and a dark crypt) and a grid
dungeon: ↑↓ walk, ←→ turn, a and d step aside, r and f look up and down, tab shows the map.

### Textures, things and lights

Walls, floors and ceilings take a `Texture` (from `hearthglyph.term.mode7`: rows of palette
letters, `scale` world units a letter): `wall_texture=`, `floor_texture=` and `ceil_texture=` on
`add_sector`, or `"texture"` beside a block's `"wall"` colour and `"floor_texture"` in a grid's
legend. Textures run on round a room's corners. `bricks()`, `flagstones()`, `planks()` and
`grass()` make some to start with, in colours of your choosing.

```python
from hearthglyph.engine.sector import Level, Mover, SectorView, Thing, bricks, flagstones
from hearthglyph.term.pixels import PixelCanvas

level = Level()
level.add_sector([(0, 0), (10, 0), (10, 8), (0, 8)], wall_texture=bricks(), floor_texture=flagstones(),
                 effect="flicker", light=0.9)
level.link()
flame = {"a": "#ffe080", "b": "#ff8a2a", "c": "#5a4030"}
torch = Thing(0.5, 4, frames=[[".a.", "aba", ".c.", ".c."], [".a.", "bab", ".c.", ".c."]], palette=flame,
              width=0.4, z=1.2, fps=6)
barrel = Thing(8, 2, [".aa.", "abba", "abba", ".aa."], {"a": "#6a4a2a", "b": "#8a6038"}, width=0.9)
you = Mover(level, 2, 4, angle=90)
canvas = PixelCanvas.for_cells(80, 24, "quadrant")
SectorView(level).draw(canvas, you.camera, things=[torch, barrel], t=1.5)
```

A `Thing` stands on the floor where it is (or `z` above it), always facing you, pixel art
`width` world units wide; walls, steps and ledges in front of it hide what they should. A
sector's `effect` makes its light `"flicker"`, `"pulse"` or `"strobe"` at its `speed`, which is
why `draw` takes the time.

### Doors, lifts and triggers

`Machines` holds a level's moving parts. A door is a sector whose ceiling comes down to its
floor; a lift is one whose floor rises to the floor beside it. Sectors are found by index, tag
or name (`level.tagged("gate")`).

```python
from hearthglyph.engine.sector import Level, Machines, Mover

level = Level()
level.add_sector([(0, 0), (6, 0), (6, 6), (0, 6)], name="hall")
level.add_sector([(6, 2), (6.5, 2), (6.5, 4), (6, 4)], ceil=2.5, tag="gate")
level.add_sector([(6.5, 0), (12, 0), (12, 6), (6.5, 6)], ceil=6, name="yard")
level.add_sector([(12, 2), (14, 2), (14, 4), (12, 4)], ceil=6, tag="lift")
level.add_sector([(14, 0), (18, 0), (18, 6), (14, 6)], floor=2.5, ceil=6, name="ledge")
level.link()

machines = Machines(level, on_change=lambda event, thing: None)   # "opening", "locked"...: sounds
machines.door("gate", wait=3.0)                    # key="iron" to lock it
machines.lift("lift", wait=2.0)                    # up to the ledge when someone steps on
machines.on_enter("ledge", lambda who, sector: print("The whole yard below."), once=True)
machines.on_use("hall", lambda who, wall: machines.start("gate"))   # a wall to press

you = Mover(level, 3, 3, angle=90)
machines.use(you)                                  # opens the door you face; "locked: ..." if keyed
machines.update(1 / 60, [you])                     # every step: move them, carry riders
```

A door waits `wait` seconds open, then closes, and opens again if someone is under it. A lift
waits a moment for you to step on properly, rises, waits at the top, and comes back down.
`you.facing(reach)` is the wall you're looking at, for your own switches. A tag shared by several
sectors makes one door or lift of them all, moving together.

### Dungeons drawn as text

`hearthglyph.engine.dungeon` builds a whole level from characters seen from above: `#` walls,
`.` floor, `~` water, `^` a dais, `,` a courtyard under the sky, `H` a ledge and `L` a lift up to
it, `D` doors, `d` locked doors and `K` their key, `t` torches and other things, `@` the start and
`E` the way out. `; key: value` lines on top hold its name, `light` (bright, dim, dark),
`ceiling` (low, normal, high) and an `intro`.

```python
from hearthglyph.engine.dungeon import DungeonWalk, build_dungeon, check_dungeon
from hearthglyph.engine.leveledit import LevelFile

TEXT = """; name: The Stair Cellar
; light: dim
##########
#@..t#..E#
#.~~.d...#
#..K.#####
##########
"""
print(check_dungeon(LevelFile.parse(TEXT)))      # [] — or what's missing or out of reach
cellar = build_dungeon(TEXT)                     # a sector Level, things, doors, the start
machines = cellar.machines()                     # its doors (the locked one needs "gold") and lifts
walk = DungeonWalk(cellar)                       # a scene: find the key, get out
```

`DungeonWalk(dungeon, back=, on_finish=fn(seconds), sounds=)` plays it: space opens doors, keys
are picked up by walking over them, and the way out stops the clock. Pass your own `legend` (a
dict like `DUNGEON_LEGEND`) to `build_dungeon` to change what the characters become.

### The dungeon editor

`hearthglyph dungeonedit cellar.txt` paints a dungeon with every tool the level editor has (the
mouse, rectangles, fills, undo), and beside the map shows the view from inside, from the cursor's
cell (`v` turns it), built again as you paint. It warns when the way out can't be reached, a
locked door has no key or a lift has nowhere to go. F5 plays it, F6 from the cursor, and you come
back when you leave or get out. `hearthglyph dungeon cellar.txt` plays it on its own, and
`hearthglyph dungeon` plays the Ember Cellar, which the editor also offers to start from.

### Creatures and fighting

`hearthglyph.engine.crawl` makes a dungeon a game. Creatures are characters like the rest: `r`
a rat, `g` a ghoul, `w` a wisp that keeps its distance and throws sparks, `W` the crypt warden;
`h` is a heart and `p` an ember flask. `Crawl` plays one dungeon or a run of them:

```python
from hearthglyph.engine.crawl import CREATURES, Crawl, Kind, can_see

PIT = """; name: The Pit
##########
#@...r..h#
#........#
#..w...gE#
##########
"""
done = []
crawl = Crawl([PIT, PIT.replace("The Pit", "The Deeper Pit")],
              on_finish=lambda seconds, stats: done.append(stats.beaten))
print(len(crawl.creatures), crawl.foes)          # 3 3 — the rat, the wisp, the ghoul
```

Creatures see you (`can_see(level, a, b)`, with walls, closed doors, floors and ceilings in the
way), come for you, and bite or throw when they're close enough; they lose you after a while out
of sight. You swing with `x` (`crawl.strike()`), cast an ember bolt with `z` (`crawl.bolt()`,
costing embers that come back slowly), and pick hearts and flasks up by walking over them (not
while you're full). If you fall, enter tries the dungeon again; out of each one, the next begins.
A `Kind(name, frames, palette, hp=, speed=, damage=, reach=, sight=, throws=, fly=)` is a creature
of your own: add it to a copy of `CREATURES` and pass `creatures=`, and give it a character in a
copy of `DUNGEON_LEGEND` (`{"thing": "imp", "data": {"creature": "imp"}}`, with its look in
`LOOKS`). The dungeon editor plays what you paint with all of this, and Ember Crypt
(`hearthglyph crypt`) is three dungeons of it. A door with `"shut": True` in the legend opens
only when the game says (`crawl.machines.start("gate 1")`), and `locked(key)` is what's said at
a locked or shut one. [Tutorial 21](tutorials/21-crawl.md) builds a crawl from these pieces.

## True 3D

The sectors above draw rooms seen from inside, quickly, by never letting walls lean. The 3D
renderer has no such limits: `hearthglyph.engine.render3d` draws meshes turned any way, seen
from anywhere. Here a crate and a ball spin while the camera circles them:

```python
from hearthglyph.engine import GameScene
from hearthglyph.engine.mesh3d import cube, sphere
from hearthglyph.engine.render3d import Camera3D, Object3D, Renderer3D
from hearthglyph.term import App
from hearthglyph.term.pixels import PixelCanvas, pixel_mode


class Spinning(GameScene):
    def on_enter(self):
        self.crate = Object3D(cube(1.6, "#b07a3a"), at=(-1.3, 0, 0))
        self.ball = Object3D(sphere(1.0, "#5a9ad0"), at=(1.3, 0, 0), smooth=True)
        self.camera = Camera3D(fov=60)
        self.renderer = Renderer3D(light=(-1, 2, 2))
        self.around = 0.0

    def fixed_update(self, dt):
        self.around += 30 * dt
        self.crate.turn = (self.around, self.around * 2, 0)

    def draw(self, s):
        self.camera.orbit((0, 0, 0), distance=6, yaw=self.around, pitch=20)
        canvas = PixelCanvas.for_cells(s.width, s.height, pixel_mode(), fill="#0c0a10")
        self.renderer.draw(canvas, self.camera, [self.crate, self.ball])
        canvas.draw(s)


app = App(Spinning(), headless=(60, 20))          # App(Spinning()).run() to watch it
app.step(1.0)
assert app.scene.renderer.drawn > 50
```

`x` runs right (east), `y` up and `z` towards you (south). A sector level's point `(x, y)` at
height `h` is `(x, h, y)` here, and a camera's `yaw` is the same compass direction: 0 is north, 90
is east. Angles are in degrees.

### The camera

`Camera3D(position, yaw, pitch, roll, fov, near, far)` is a plain object you can change. `move(forward,
right, up)` goes along its own directions, `turn(yaw, pitch)` looks about and stops at straight up
and straight down, `look_at(point)` faces something, and `orbit(target, distance, yaw, pitch)`
goes round it. `project(canvas, point)` says where a point in the world shows and how far
ahead it is, to put a label there. `fov` is how wide the view is across: a wider terminal
shows the same width, a taller one more above and below.

### Objects and meshes

An `Object3D` is a mesh put somewhere: `at`, `turn` (degrees about `x`, `y` and `z`), `scale`,
or a `matrix` of your own. Many objects can share one mesh. `mesh3d` has `box`, `cube`,
`tetrahedron`, `octahedron`, `dodecahedron`, `icosahedron`, `sphere`, `torus` and `cylinder`
(cones and tapers too), and a `Mesh` is
quick to write by hand:

```python
from hearthglyph.engine.math3d import Mat4
from hearthglyph.engine.mesh3d import Mesh, box

roof = Mesh([(-1, 0, 1), (1, 0, 1), (1, 0, -1), (-1, 0, -1), (0, 1, 0)],
            [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (3, 2, 1, 0)], "#a03a2a")
walls = box(1.7, 1.2, 1.7, "#c8b89a").transformed(Mat4.translation(0, -0.6, 0))
house = Mesh.join([walls, roof])
assert house.triangles == 18
```

List each face's corners anticlockwise as seen from outside. The renderer leaves out faces
whose backs you'd see (about half of any closed shape), so one listed the wrong way round is
missing from outside. For a sheet or an open shape, `Object3D(mesh, two_sided=True)` draws both
sides. Faces can have more than three corners if they're flat and don't bend inwards.

### Textures and land

Every ready-made shape takes a `texture`, and `Mesh(..., textures=...)` takes one for all its faces
or a list. They're the same `Texture`s the sectors and Mode 7 floors use:

```python
from hearthglyph.engine.mesh3d import cube, cylinder, heightfield, hills, sphere
from hearthglyph.engine.sector import bricks, flagstones, planks
from hearthglyph.term.mode7 import Texture

crate = cube(1.7, texture=planks(size=1.7))
tower = cylinder(1.0, 4.0, texture=bricks())                       # a whole number of times round
spire = cylinder(1.2, 2.0, "#7a3a2a", top=0)                       # a cone
floor = heightfield([[0] * 11] * 11, cell=2, texture=flagstones())  # 10 × 10 tiles
fence = cube(2, texture=Texture(["w.", "w."], {"w": "#8a6a48"}, scale=0.25))   # . is see-through
land = hills(size=40, cells=24, height=5, seed=11)                 # sea, sand, grass, rock and snow
assert len(floor.faces) == 200 and land.bounds[0].y == 0
```

A texture is measured in the mesh's own units and repeats. Unless you give `uvs` (for each face,
the point of the texture at each corner), it's laid flat along whichever axis the face looks
along most, by position, so tiles and walls side by side line up. `heightfield` makes ground
from rows of heights, the first row the northernmost; `colors` can be a function of the height.

### Shading

`Renderer3D(light, ambient, smooth)` lights everything from one direction, given as where the
light comes from; `ambient` is how bright the sides facing away stay, and `light=None` draws
colours as they are. Flat shading gives each face one brightness. Smooth (Gouraud) shading, for
the whole renderer or one object, works it out at the corners and blends between them. Faces
that meet at more than the mesh's `crease` (40 degrees unless you say) keep a sharp edge, so a
smooth cube still looks like a cube.

### Models

A `Model3D` is meshes in named parts that move. Each part has a `pivot` it turns about and may
have a `parent` that carries it; a `Clip3D` says how far parts turn, move and grow at some
moments and works out the rest. An `Actor3D` is a model in the world, playing its clips:

```python
from hearthglyph.engine.mesh3d import box
from hearthglyph.engine.model3d import Actor3D, Clip3D, Key3D, Model3D, Part, load_model

golem = Actor3D(load_model("golem"), at=(2, 0, -3))        # a sample: golem, chest or windmill
golem.play("walk")
golem.update(0.1)                                          # each step
golem.play("attack", fade=0.1)                             # eases out of the walk
objects = golem.objects()                                  # give these to the renderer

post = Part("post", box(0.2, 2, 0.2, "#7a5a3a"))
sign = Part("sign", box(0.8, 0.5, 0.1, "#c8a060"), pivot=(0, 0.25, 0), parent="post")
swing = Clip3D("swing", 2, {"sign": [Key3D(0, turn=(-12, 0, 0)), Key3D(1, turn=(12, 0, 0))]},
               loop=True, smooth=True)
signpost = Model3D([post, sign], [swing], name="signpost", names={"wood": "#7a5a3a"})
signpost.save("signpost.obj")
assert Model3D.load("signpost.obj").clips["swing"].length == 2
painted = signpost.recolored({"wood": "#3a6a3a"})
```

`actor.finished` is true when a clip that doesn't loop is over (and `on_end` is called with its
name); `actor.where("fist_r")` says where a part's pivot is in the world now. By custom models
stand on `y = 0` and face south, towards `+z`. For something that never moves, `model.mesh()` is
the whole of it as one mesh, which is quicker to draw.

**The file is an OBJ.** Points, faces and part names are OBJ's own lines, so other 3D programs
open it. What OBJ has no words for is in lines starting `#:`, which they skip as comments:

| Line | What it says |
|---|---|
| `#: model NAME` | the model's name |
| `#: color NAME #rrggbb` | a material's colour, for `usemtl NAME` |
| `#: texture NAME SCALE a=#rrggbb …` | a texture for that material, its rows in the `#: \| aab.` lines after it |
| `#: part parent=NAME pivot=X,Y,Z crease=40 glow two_sided` | about the `o` part it follows, each word optional |
| `#: clip NAME SECONDS loop smooth` | a clip |
| `#: key PART AT turn X Y Z move X Y Z scale K` | one of the last clip's keys |

A model from another program loads as it is: objects become parts, `s 1` makes one smooth, and
colours come from the `.mtl` beside it. Pictures it names aren't loaded. Add `#:` lines to it by
hand to give it joints and clips, but keep them somewhere safe: saving it again from the other
program drops them.

`hearthglyph models FILE.obj` shows a model on a turntable: tab for the next clip, `,` and `.`
to step through it, `p` to pick out each part. The file is read again whenever you save it, so
keep it open beside your editor.

### Lamps and fog

```python
from hearthglyph.engine.render3d import PointLight, Renderer3D, SunLight

lamp = PointLight((0, 2, 0), reach=8, strength=1.5)
night = Renderer3D(light=None, ambient=0.15, lights=[lamp, SunLight((1, 1, 0), 0.2)],
                   fog="#0c0a10", fog_start=5, fog_end=25)
lamp.at = (3, 2, 1)                                # move it any time
```

Lights add up, and white ones are the only kind. A lamp fades to nothing at its `reach`. A face
is lit from its middle, or from its corners when smooth, so a lamp needs a floor cut into tiles
to make a pool of light on it, and smooth shading to make the pool round. Light goes through
things: nothing casts a shadow. Draw the lamp itself with `Object3D(..., glow=True)`, which
ignores the light.

Fog fades everything towards one colour between `fog_start` and `fog_end` ahead. Fill the canvas
with the same colour and things come out of it rather than appearing at an edge. It doesn't make
drawing quicker by itself: set the camera's `far` to `fog_end` to leave out what it hides.

### Worlds to walk in

A `World3D` is made of solid blocks, and a `Mover3D` is someone with a body in it:

```python
from hearthglyph.engine.render3d import PointLight, Renderer3D
from hearthglyph.engine.sector import brickwork, flagstones
from hearthglyph.engine.world3d import Mover3D, World3D, block, ramp, stairs
from hearthglyph.term.pixels import PixelCanvas

world = World3D([
    block((-10, -1, -10), (10, 0, 10), "#6a6660", flagstones(), name="ground"),
    block((2, 0, -6), (6, 3, -2), "#9a5638", brickwork(), name="tower"),
    ramp((2, 0, -2), (6, 3, 4), "north"),                        # a slope up to it
    stairs((-8, 0, -4), (-6, 2, 0), "north", steps=5),
    block((-6, 2.7, -5), (2, 3, -3), name="bridge"),             # to walk over, or under
], lamps=[PointLight((0, 2, 0), reach=7)], sky=("#8aa8d8", "#1a2a6a"))

you = Mover3D(world, at=(4, 0, 8), yaw=0)                        # feet, and a compass direction
renderer = Renderer3D(skip_hidden=True)
for _ in range(150):                                             # two and a half seconds
    you.walk(forward=5 / 60)
    you.update(1 / 60)                                           # gravity
assert you.ground.name == "tower" and round(you.at.y) == 3

canvas = PixelCanvas.for_cells(100, 30, "quadrant")
world.draw(renderer, canvas, you.camera)
```

`walk(forward, right)` goes along the ground the way they face, sliding along walls, climbing
steps up to `step` high and slopes up to 45°, and keeping to the ground going down. `jump()` leaps
if they're standing, `update(dt)` makes them fall, and `landed` says how hard they came down.
`turn` and `look` move the view, and `camera` is the view from their eyes.

A `Block` is any closed mesh without dents; join several for anything else. Give
`solid=False` for things to walk through, `visible=False` for an unseen wall. `world.trace(start,
end, half)` moves a box and says what it hits, `ray(start, direction)` is a shot or a look, and
`sees(a, b)` is whether there's a clear line. Things that move, such as an actor's `objects()`, go
in `draw(..., things=...)`, and `Sprite3D` is pixel art that always faces you.

**Things to put in it.** `hearthglyph.engine.props3d` has trees, barrels, statues, torches, houses
and more, each with its own textures and the shape you bump into; `hearthglyph.engine.surfaces` has
the textures, for walls and models of your own; and `hearthglyph.engine.sky3d` the sky:

```python
from hearthglyph.engine.model3d import load_model
from hearthglyph.engine.props3d import barrel, house, oak, torch, tuft
from hearthglyph.engine.sky3d import SKIES, Sky
from hearthglyph.engine.surfaces import cobbles, stonework
from hearthglyph.engine.world3d import World3D, block

world = World3D([block((-20, -1, -20), (20, 0, 20), "#7a756c", cobbles()),
                 block((-4, 0, -9), (4, 3, -8), "#8a8478", stonework())], sky=SKIES["dusk"])
world.place(house(floors=2, lit=True), (8, 0, -6), turn=20)
world.place(oak(seed=3), (-7, 0, -4), scale=1.2)
world.place(barrel(), (2, 0, -7.4))
world.place(tuft(flowers=("#e0c040",)), (1, 0, -3))              # walk straight through it
flame = world.place(torch(), (0, 1.2, -7.8))                    # anything with clips comes back as an actor
golem = world.place(load_model("golem"), (3, 0, 0))
golem.play("walk")
world.update(0.1)                                               # plays them all
world.sky = Sky(("#a8c0d8", "#3a64ac"), clouds=0.6, sun=(-1, 2, 1))
assert len(world.actors) == 2 and len(world.lamps) == 2          # the torch and the lit house
```

`hearthglyph models oak` shows a prop on its own, and `n` goes through them all. The sun in a sky is
only a picture: point the renderer's `light` the same way.

**Levels you have already.** `World3D.from_level(level, things)` turns a first-person sector level
into one of these, and `World3D.from_dungeon(build_dungeon(TEXT))` a dungeon drawn as text, with
its torches lit and real barrels, trees and statues where the level has flat ones (`props={}` keeps
the pictures); `Mover3D.at_start(world, dungeon)` stands you at its start. A dungeon's doors, lifts,
keys and way out work as they do in first person. A plain sector level is as it stood at that moment.

**Doors and lifts.** Both are a `Machine3D`, a block that slides somewhere and back:

```python
from hearthglyph.engine.props3d import key
from hearthglyph.engine.world3d import Mover3D, World3D, block, door3d, lift3d

world = World3D([block((-10, -1, -10), (10, 0, 10)), block((-10, 0, -3), (-1, 3, -2)), block((1, 0, -3), (10, 3, -2))])
world.add(door3d((-1, 0, -3), (1, 3, -2), "up", name="gate", key="gold"))
world.add(lift3d((4, 0, 2), (6, 0.2, 4), rise=3))                # goes up when stood on
world.drop("key", key("#ffc030"), (0, 0, 0), key="gold")
you, keys = Mover3D(world, at=(0, 0, 0)), set()

for thing in world.take(you):                                    # whatever they're standing by
    keys.add(thing.data["key"])
assert world.use(you, keys) == "opening"                         # or "locked: ...", or None: nothing there
for _ in range(90):
    world.update(1 / 60, [you])                                  # those who ride, wait or get in the way
assert world.machines[0].state == "open"
```

A door closes again after `wait` seconds (None: never), and opens again rather than shut on
someone. `auto=True` opens for anyone who comes near. `world.start("gate")` works one from
anywhere, such as a switch, and `world.on_change(event, machine)` hears them open and close, for
sounds. `world.zones` are places with a name: `zone.holds(you.middle)` says if someone's in one.

**What can't be seen.** Faces are cut into tiles and gathered into pieces. With
`Renderer3D(skip_hidden=True)` the nearest pieces are drawn first, and any piece whose box is
wholly behind what's already there is left out. The picture is the same, and the rooms behind a
wall cost next to nothing. `renderer.shown` says how many things were drawn. It works for any
objects, not only worlds.

**Levels as files.** `hearthglyph.engine.level3d` keeps a level as a list of things in a JSON
file, made by hand, in code or with the editor:

```python
from hearthglyph.engine.level3d import Level3D, LevelWalk3D

level = Level3D("Two rooms", sky="dusk", start=(0, 0.4, 3, 0))   # where you begin, and the way you face
level.add("block", low=[-12, -1, -12], high=[12, 0, 12], surface="grass")
level.add("room", low=[-4, 0, -6], high=[4, 4, 6])
level.add("room", low=[4, 0, -6], high=[10, 4, 0], surface="brickwork", floor="planks")
level.add("door", low=[3.6, 0.4, -4], high=[4.4, 2.8, -2], opens="up", key="gold")
level.add("key", at=[-3, 0.4, -5], name="gold")
level.add("lamp", at=[0, 3, 0], reach=9)
level.add("exit", low=[7, 0.4, -5], high=[9, 2.4, -3])
world = level.build()                                            # a World3D
assert len(world.machines) == 1 and world.zones[0].name == "exit"
scene = LevelWalk3D(level)                                       # a scene to push, to play it
```

| kind | what it is |
|---|---|
| `block` | a solid box with a `surface` (`SURFACES` has them) and perhaps a `color` to tint it; `solid` false to walk through it |
| `room` | four walls, a `floor` and a `ceiling` (or `"none"`), each `thick` |
| `ramp`, `stairs` | a way up, towards `up`: north, south, east or west |
| `hole` | cut out of every block and room it touches: a window, a doorway, a pit |
| `door` | cuts its own doorway, and slides the way it `opens`; `key`, `auto`, `speed`, `wait` |
| `lift` | goes up by `rise` when stood on |
| `water` | to look at and wade through |
| `prop`, `lamp`, `key` | stand at a point, `at`: any prop by name, a light, a key by its name |
| `note` | says its `text` the first time someone walks in |
| `foe` | an enemy: `skeleton`, `golem` or `wisp`, facing `turn` |
| `weapon`, `supply` | something to pick up, with an `amount` if not the usual |
| `exit` | the way out |

Boxes have `low` and `high` corners, `[x, y, z]`: x goes east, y up and z south. `KINDS` lists what
each kind can say. A mistake is an error that names the item, and `level.save(path)` puts one item on
a line, so changes are easy to read.

**Something to fight.** `foe`, `weapon` and `supply` items turn a level into a game:

```python
from hearthglyph.engine.level3d import Level3D
from hearthglyph.engine.shoot3d import FOES, Shooter3D, Weapon3D
from dataclasses import replace

level = Level3D("Cellar", sky="none", start=(0, 0.4, 5, 0), light=0.5)
level.add("room", low=[-5, 0, -9], high=[5, 4, 7])
level.add("weapon", at=[0, 0.4, 3], weapon="crossbow")            # sword, crossbow or staff
level.add("supply", at=[2, 0.4, 3], supply="health")              # health, bolts or embers
level.add("foe", at=[0, 0.4, -6], foe="skeleton")                 # skeleton, golem or wisp

axe = Weapon3D("axe", "swing", "sword", damage=60, reach=2.2, every=0.9)
game = Shooter3D(level, weapons=("axe",), arms={"axe": axe},       # yours, beside the ones there are
                 kinds={"skeleton": replace(FOES["skeleton"], hp=120, speed=2)})
assert game.battle.left == 1 and game.battle.weapon is axe
```

A `Weapon3D` swings, shoots or sends a bolt flying, and says how hard, how far, how often, what it
uses up, when it needs reloading and whether it bursts. A `FoeKind3D` says how an enemy looks, sees,
moves and attacks; its model's clips `idle`, `walk`, `attack`, `hurt` and `fall` are played.
Enemies hear shots, open doors, and follow you up stairs and round corners. In a terminal it's hard to
aim finely, so shots go to an enemy near the middle of the view and the view eases that way:
`help="off"`, `"gentle"` or `"strong"`, and `h` changes it.

With the mouse, the crosshair goes where you point, the view turns as you near its edge, the left
button attacks, the right one opens and the wheel changes weapon. `o` opens the options: arrow keys
or WASD, any key for any action, what the mouse does and how fast it all turns. They're kept
between plays. A game can give its own `Controls` (which now take `layouts`) and `GameOptions` to the
scene, and `SettingsScene(controls=, options=)` shows both.

**Weapons and enemies as a file.** An `armoury.json` beside a level holds its own weapons and
enemies. They join the ones that come with hearthglyph, or take the place of any with the same name:

```python
from hearthglyph.engine.armoury3d import Armoury3D, hits, takes
from hearthglyph.engine.shoot3d import FOES, WEAPONS
from dataclasses import replace

axe = replace(WEAPONS["sword"], name="axe", damage=60, every=0.9)
brute = replace(FOES["skeleton"], name="brute", hp=150, scale=1.3)
Armoury3D([axe], [brute]).save("armoury.json")
assert hits(axe, brute) == 3 and round(takes(axe, brute), 1) == 1.8     # attacks, and seconds
```

Any level in that folder can now say `foe="brute"` or `weapon="axe"`, and the level editor lists both.
A `model` can be an OBJ file in the folder, from `hearthglyph modeledit` or anywhere else. Enemies
face `+z` and weapons point that way. `level.armoury` is what a level uses; set it to use another.

`hearthglyph armouryedit` edits the file, and so does Ctrl+E in the level editor. It shows each one's
model, how many hits and seconds it takes to beat or be beaten, and `g` tries the fight in an arena.

**Level after level.** `Campaign3D` plays a list of levels in a row. Your weapons, what they use and
your health come with you, and if you fall you try that level again with what you brought to it:

```python
from hearthglyph.engine.shoot3d import Campaign3D

def left(index, seconds, tally):
    print(f"level {index + 1} in {seconds:.0f} s, {tally.beaten} beaten so far")

game = Campaign3D(["bone-cellar", "lantern-keep"], on_level=left)     # files work too
assert game.index == 0 and not game.last
```

`WorldEditor(path, play_with=fn)` makes the level editor's F5 play in a scene of your own.

**Kinds of damage.** A weapon cuts, pierces, hits blunt or burns (`DAMAGE`): swings cut, shots
pierce and bolts burn unless it says `hits=`. An enemy can take more or less of each:

```python
from dataclasses import replace
from hearthglyph.engine.shoot3d import FOES, Weapon3D

stone = replace(FOES["golem"], takes=(("pierce", 0.1), ("blunt", 1.5)))
maul = Weapon3D("maul", "swing", "sword", damage=50, hits="blunt")
assert stone.taken("pierce") == 0.1 and maul.kind == "blunt"
```

**Summoning, and keys carried.** An enemy can call others to its side as it's hurt, and a level can
give one a key to drop when it's beaten:

```python
guard = replace(FOES["golem"], name="guard", summons="skeleton", summon_at=(0.66, 0.33))
```

That guard calls a skeleton when it's down to two thirds of its health, and another at a third. In a
level, `level.add("foe", at=[0, 0.4, -4], foe="guard", carries="gate")` makes it carry the gate key.

In an `armoury.json` that's `"hits": "blunt"` and `"takes": {"pierce": 0.1}`. The armoury editor has a
field for each, and its sums count them. When something hardly feels a hit, the player is told.

`Battle3D` is the fight without the screen, for games of your own: `fire()`, `reload()`, `choose(n)`,
`update(dt)` and `on_event`. `Trail3D` finds the way for anything that walks: `update(goal)` once a
frame, then `onward(at)` says where to go next. `play_level(level)` picks this scene or the plain one.
`hearthglyph shoot` is a level to fight through, and `hearthglyph worldedit bone-cellar` opens it.
[Tutorial 24](tutorials/24-smithy.md) builds a small fight in code: an enemy and a weapon with
models of their own, kinds of damage, and a boss that summons and carries a key.

**Things of your own.** A `Kit3D` is a model built from simple shapes, each filling a box:

```python
from hearthglyph.engine.kit3d import Kit3D
from hearthglyph.engine.world3d import World3D

stool = Kit3D("stool")
stool.add("cylinder", low=(-0.25, 0.4, -0.25), high=(0.25, 0.5, 0.25), surface="planks", grain=0.3)
for x in (-0.15, 0.15):
    for z in (-0.15, 0.15):
        stool.add("box", low=(x - 0.03, 0, z - 0.03), high=(x + 0.03, 0.4, z + 0.03), color="#6a4a2e")
world = World3D()
world.place(stool.prop(), (2, 0, -3), turn=30)
assert "stool" in stool.to_text() and Kit3D.from_text(stool.to_text()).to_data() == stool.to_data()
```

The shapes are `box`, `brick`, `wedge`, `roof`, `pyramid`, `cylinder` (with a `taper`), `cone`,
`ball`, `ring`, `arch` and `rock`, and a `light` to shine from it. Each can have a `surface`, a
`color`, `turn`, `lean` and `roll`, a `part` it belongs to, and `glow`; `grain` makes its texture
finer or coarser. `solid=False` is for what you walk through. `save("stool.obj")` writes an
ordinary model file that also remembers its pieces. Keep it in a level's folder and the level
can use it: `level.add("prop", at=[2, 0, -3], prop="stool.obj")`. Any other OBJ model works there too.

**Making them move.** Give pieces a `part`, and the part a movement:

```python
from hearthglyph.engine.kit3d import Kit3D
from hearthglyph.engine.world3d import Mover3D, World3D, block

box = Kit3D("box")
box.add("box", low=(-0.5, 0, -0.3), high=(0.5, 0.4, 0.3), surface="planks")
box.add("box", low=(-0.5, 0.4, -0.3), high=(0.5, 0.5, 0.3), surface="planks", part="lid")
box.animate("lid", "lift the lid")                               # ready-made: MOVEMENTS has them all
box.key("open", "lid", at=0.3, turn=(-20, 0, 0))                 # stick a little, then swing up

world = World3D([block((-9, -1, -9), (9, 0, 9))])
world.place(box.prop(), (0, 0, 0))
you = Mover3D(world, at=(0, 0, 1.5))
assert world.use(you) == "opening"                               # or world.start(name), for a lever or a trap
for _ in range(60):
    world.update(1 / 60, [you])
assert world.gadgets[0].state == "open"                          # use it again to shut it
```

A movement plays `"always"`, on `"use"` or when someone's `"near"`; a level plays a kit's first.
`joint(part, pivot=, parent=)` sets the point a part turns about and the part that carries it. What
waits to be used is a `Gadget3D`: solid where it stands, open or shut, and never closing on anyone.
Give it the same `name` as a door in a level, and using it opens the door too. A model from
elsewhere with a clip called `open` works the same way, such as `load_model("chest")`.

`hearthglyph modeledit [FILE.obj]` builds them with the same four views as the level editor.
Press `space` to lay a brick, and the cross moves on to where the next one goes. `r` turns what's
chosen, `m` makes a mirrored copy on the other side, `t` and `c` change its surface and colour, and `p`
walks round it, life size. `b` says which part a piece belongs to, and `a` goes to the movements:
`[` and `]` choose a part, `n` gives it a ready-made movement, `space` plays it, and `,` and `.` go to a
moment to set how far it has turned or moved by then. `cottage`, `table`, `lantern`, `trunk` and
`waterwheel` are there to start from.

**The level editor.** `hearthglyph worldedit [FILE.json]` shows a level from above, the front, the
side and in 3D at once. `tab` goes round the views; the arrows move the yellow cross in the one
you're in, and `,` and `.` move it away or nearer. Number keys choose what to put down (`n` lists it
all, with every prop and surface), and `space` puts it: once for a thing, twice for the corners of a
box. With the mouse, click something to choose it, drag it to move it, drag its corners to stretch it,
and drag anywhere else to draw a box. `g` and `z` move and stretch with the arrows, `enter` changes its
settings, and `h` takes the roofs off in 3D. `F5` plays the level from its start and `F6` from the
cross. `hearthglyph worldedit lantern-keep` opens the sample to take apart. The
models in the level's folder are in the `n` list with the other props.

`hearthglyph world` has a yard made this way, the sector gallery's keep and the Ember Cellar;
`hearthglyph world FILE.txt` plays a dungeon of yours, `world FILE.json` a level, and
`world lantern-keep` the sample: a barred keep with a key, a lift and a way out on the roof. `h` draws the hidden pieces too, to
compare.

### Depth and speed

Each pixel keeps how near the nearest thing drawn there is, so objects can be drawn in any
order and pass through each other. After a draw, `renderer.distance_at(x, y)` says how far off
the thing at a pixel is, and `draw(..., clear=False)` adds more objects among those already there.
Whole objects out of view are skipped. The cost is mostly per triangle and per pixel covered: a
few hundred triangles filling 100 × 30 cells of quadrants take about 10 ms with putting them on
the screen. Textures and thickening fog roughly double the cost of a pixel, and lamps add to that of
each corner they reach. So keep distant or small things simple (`sphere(around=8, down=6)`).

`hearthglyph 3d` shows all of it: the solids, flat and smooth shading side by side, shapes
through shapes, a field to fly in, textures, a hall lit by two lamps and hills in the haze. `t`
turns textures off and on, `g` the fog, `z` shows the depth buffer and `b` draws the back faces too.

## Pathfinding

`hearthglyph.engine.paths` finds ways round a grid. A `Grid` says which cells can be walked on,
what stepping onto each costs, and whether walkers go diagonally (never through a wall's
corner):

```python
from hearthglyph.engine.paths import DijkstraMap, FlowField, Grid, astar, flank

grid = Grid.from_rows(["##########",
                       "#....~~..#",
                       "#.##.##..#",
                       "#........#",
                       "##########"], costs={"~": 3})       # water is slow

way = astar(grid, (1, 1), (8, 3))                            # the cheapest path, both ends included
home = DijkstraMap(grid, [(8, 3)])                           # every cell's cost to get there
step = home.step(1, 1)                                       # one step downhill, towards it
away = home.flee()                                           # running from (8, 3), cleverly
crowd = FlowField(home)                                      # a direction for every cell
dx, dy = crowd.direction(1, 1)
hunters = flank(grid, (8, 3), [(1, 1), (1, 3)])              # a map each, from different sides
```

Use `astar` for one walker going one place. A `DijkstraMap` is better when many walkers want the
same place, or the nearest of several (its goals can be a list, or a dict of starting values: a
lower one pulls harder). `flee()` turns a map inside out, so walkers run round corners and out
of dead ends instead of into them. `DijkstraMap.combine((gold, 1), (guard_flee, 2))` weighs
wants against each other. `Grid.from_tiles(tiles)` takes a platformer's `Tiles`. A 60×30 map
takes about 3 ms; A* across it about 1 ms.

`hearthglyph paths` shows them all: hunters chasing you round a maze by A*, flankers, rabbits
running, and thirty walkers on one flow field, with the maps beneath them (`m`), their
directions (`f`), diagonal moves (`d`) and walls you add or knock down with a click.

## Procedural generation

`hearthglyph.engine.generate` makes maps from a seed: the same seed always makes the same map,
so a good one can be shared as a number. Each generator returns a `Map`, text rows (one character
a cell) with what it knows about them:

```python
from hearthglyph.engine.generate import caves, place, rooms, terrain, wfc

m = rooms(60, 22, seed=7, smallest=4, largest=12, doors=0.6, loops=0.1)
m.rooms, m.start, m.exit                                   # its rooms, and two ends far apart
place(m, {"r": 6, "$": 8})                                 # rats and gold, away from the start
print(m.text())

cave = caves(60, 22, seed=3, fill=0.45, keep="join")       # every cave tunnelled together
land = terrain(80, 30, seed=11, scale=18, island=0.8)      # ~ - : . T n ^ * by height and wet
more = wfc(["~~~~~~~~", "~~::::~~", "~:.TT.:~", "~:.TT.:~", "~~::::~~", "~~~~~~~~"], 48, 14, seed=2)
```

- `rooms` cuts the space in two again and again (a BSP tree), puts a room in each piece and joins
  each pair with a corridor, so every room can be reached; `loops` adds extra ways round.
- `caves` starts from random rock and smooths it by a cellular automaton (`birth` and `survive`
  neighbours); `keep="largest"` keeps one cave, `"join"` tunnels between them.
- `terrain` lays fractal noise for height and another for moisture over `BIOMES`; `island`
  sinks the edges.
- `wfc` (wave function collapse) learns every `n` × `n` window of an example (`learn`) and
  fills a map so every window is one it has seen: `n=2` follows it loosely, `n=3` closely. It
  starts again if it reaches a dead end, and suits small examples (a 48×16 map takes a moment).

All are plain text, so a map goes straight into `Grid.from_rows` for pathfinding, a platformer's
level, or the dungeon builder. `hearthglyph genlab` is a lab for them: each generator's
settings, the seed flipped with space (back with `b`), the walk from start to exit (`p`), ctrl+s
to save the map, and `c` to copy the line of Python that makes it.

## Minds: behaviour trees and utility AI

`hearthglyph.engine.minds` gives creatures something to think with. A behaviour tree is a plan:
each step it's ticked from the top, and every node answers `SUCCESS`, `FAILURE` or `RUNNING`
(still at it). A `Selector` tries its children until one doesn't fail; a `Sequence` runs them
until one doesn't succeed. Trees can be written as data and built with your own functions as
the leaves (a name ending in `?` is a check):

```python
from hearthglyph.engine.minds import RUNNING, SUCCESS, Blackboard, build

def hurt(bb):
    return bb["hp"] < 3

def flee(bb):
    bb["doing"] = "running away"
    return RUNNING

def sees_you(bb):
    return bb["distance"] < 8

def chase(bb):
    bb["distance"] -= 1
    return SUCCESS if bb["distance"] <= 1 else RUNNING

def patrol(bb):
    return RUNNING

tree = build(["selector",
                ["sequence", "hurt?", "flee"],
                ["sequence", {"memory": False}, "sees you?", "chase"],
                ["sequence", "patrol", ["wait", {"seconds": [1, 3]}]]],
             {"hurt?": hurt, "flee": flee, "sees you?": sees_you, "chase": chase, "patrol": patrol}, seed=1)
bb = Blackboard(hp=10, distance=5)
tree.tick(bb, dt=0.5)          # it's chasing
print(tree.doing())            # chase
print(tree.text())             # the tree, with ✓ ✗ ▶ for what each node answered
```

A selector asks its branches again every tick, so a higher one takes over as soon as it can and
the branch that was running is stopped (an `Action`'s `stop` is called). A sequence normally
carries on with its running child; `memory=False` re-checks the front each tick, so `sees you?`
failing stops the chase. Decorators change one child: `not`, `succeed`, `repeat`, `cooldown`,
`timeout`. One tree belongs to one creature: build one each.

Utility AI suits creatures with needs. Each `Choice` has `Consideration`s, each a number from
the world bent through a `Curve` into 0..1; they multiply (a 0 rules the choice out), and the
`Reasoner` picks the best, sticking a little with what it's doing so near ties don't flicker:

```python
from hearthglyph.engine.minds import Choice, Consideration, Curve, Reasoner

goblin = {"hunger": 0.8, "you near": 3, "hp": 0.4}
mind = Reasoner([
    Choice("eat", [Consideration("hunger", lambda g: g["hunger"], Curve("power", exponent=2))]),
    Choice("flee", [Consideration("you near", lambda g: g["you near"], Curve(invert=True), 0, 10),
                    Consideration("hurt", lambda g: g["hp"], Curve(invert=True))]),
    Choice("wander", [], weight=0.2),
])
print(mind.decide(goblin).name)                       # eat
print([(c.name, round(s, 2)) for c, s, _ in mind.scores])
```

`hearthglyph minds` shows both: guards patrolling, chasing, searching where they last saw you
and running off to heal, with the tree lit up as it runs; and goblins weighing hunger, greed and
fear, with every choice's score.

## Loot

`hearthglyph.engine.loot` decides what drops. A `Forge` holds the kinds of thing (`Base`), the
`Rarity`s and the `Affix`es; a `LootTable` says what a chest or a monster gives:

```python
from hearthglyph.engine.loot import AFFIXES, BASES, RARITIES, Base, Forge, Gold, LootTable

forge = Forge(BASES + (Base("lantern", "Lantern", "trinket", {"light": 3}, ("hand",), 1, 20, "*"),),
              AFFIXES, RARITIES)
chest = LootTable([("sword", 3), ("lantern", 2), (Gold(10, 30), 4), ("potion", 2, (1, 2)), (None, 1)],
                  rolls=(2, 3))
drops = chest.roll(forge, 7, level=6, luck=0.5)
for thing in drops:
    print(thing.name, thing.rarity.name, thing.stats)      # e.g. Flaming Sword of the Fox rare {...}
print(drops.gold, "gold")
print(forge.chances(level=6, luck=0.5))                    # each rarity's chance, rarest last
```

- A rarity has a weight, how many affixes it gets, a `power` that multiplies the base's stats,
  a `price` factor and the level it starts dropping at. Luck multiplies the weight of each rarity
  after common by `(1 + luck)` once more per step, so luck 1 doubles uncommon and makes legendary
  sixteen times as likely.
- An affix fits a base when one of its `tags` is the base's kind or one of its tags (no tags fits
  anything); one affix per `group`, at most two prefixes and two suffixes. Its numbers are rolled
  in its ranges, a little higher every three levels.
- A table entry is a base key, `Gold`, another table (shared tables such as "gear"), or `None`
  for nothing, with a weight, a count and a least level; `always` drops every time; a table's own
  `luck` adds to the roll's (a boss's table is luckier).
- `Forge.to_data` / `from_data`, `LootTable.to_data` / `from_data` (with named shared tables), and
  `Loot.to_data` / `Forge.load_loot` keep everything in a game's files and saves.

`hearthglyph loot` rolls the sample tables (a rat, a chest, a boss) at any level and luck,
shows each rarity's odds, and counts a thousand rolls.

## Places: names, overworlds and towns

`hearthglyph.engine.places` makes the world around a game: names that sound like they belong
together, an overworld with towns and roads, and each town's streets. All of it is seeded.

```python
from hearthglyph.engine.places import Names, overworld, town

print(Names.style("dwarves").many(5, 1))          # new names in the style of the examples
mine = Names(["Ashford", "Emberley", "Cinderford", "Kindlewick", "Ashcombe"], order=2)
print(mine.make(7))                                # your own style, from your own examples

world = overworld(64, 24, 3, towns=6)
print(world.map.text())                            # o towns, O the city, = roads, H bridges
for t in world.towns:
    print(t.name, t.kind, t.at)

place = town(world.towns[0].name, world.towns[0].seed, world.towns[0].size)
inn = place.find("inn")[0]
print(inn.name, "door at", inn.door)              # e.g. The Crooked Kettle door at (21, 6)
```

- `Names(examples, order)` remembers `order` letters (2: looser and stranger, 3: closer to the
  examples) and never hands back an example or one cut short of one.
- `overworld` puts towns on grass first, then sand, forest and hills, at least `spacing` apart,
  and joins each to the nearest already joined, so every town can be reached; roads avoid
  mountains (`ROAD_COSTS`) and only cross shallows, as bridges. A town on more than one road is
  a town, on one a village, and the best-joined is the city.
- `town(name, seed, size)` gives a `Town` with its `map` (``#`` walls, ``.`` floors, ``+`` doors,
  ``:`` streets, ``,`` the square, ``o`` the well, ``"`` grass), its `buildings` (kind, name,
  room, door), the `square` and the `gate` on the west edge. Trades go to the buildings nearest
  the square; every door has a path to a street.

### Townsfolk and their days

`hearthglyph.engine.townlife` fills a town with people who keep to a day:

```python
from hearthglyph.engine.places import town
from hearthglyph.engine.townlife import Schedule, TownLife

place = town("Emberley", 4, 2)
life = TownLife(place, seed=4, folk=2)        # two to a house: a worker and a child or an elder
life.advance(60 * 4)                          # it starts at 6 am; now it's 10
for p in life.people[:4]:
    print(life.clock, p.name, p.job, p.doing, life.where(p))

night_owl = Schedule.of(("0:00", "inn", "drinking"), ("4:00", "home", "sleeping"),
                        ("14:00", "wander", "strolling"))
life = TownLife(place, seed=4, schedules={"farmer": night_owl})
```

Each job works at its trade (`JOBS`: the inn's innkeeper, the smithy's smith…); people left over
are farmers. A schedule's places are `home`, `work`, `square`, `inn`, `temple` (any building
kind), `wander` (stroll the streets) and `fields` (the grass). People walk one cell every `pace`
minutes by pathfinding, through doors and along streets, and set off early enough to arrive
when the next activity starts.

### Quests

`hearthglyph.engine.questgen` makes quests from templates, filled from what your world has:

```python
from hearthglyph.engine.loot import sample_forge, sample_tables
from hearthglyph.engine.questgen import Ingredients, Progress, make_quest

world = Ingredients(people=["Wren", "Hollis", "Pip"], places=["the Old Mill", "Ashen Deep"],
                    monsters=["ember slime"], things=["candles"], home="Emberley")
quest = make_quest(world, 5, kind="hunt", level=3, loot=sample_tables()["rat"], forge=sample_forge())
print(quest.title, "·", quest.giver, "says:", quest.offer)

done = Progress()
quest.accept(done)
done.reach(quest.place)                       # tell the progress what happens in the game...
print(quest.update(done))                     # ...and the quest moves on: ['Done: Go to the Old Mill']
for _ in range(quest.current.count):
    done.beat("ember slime")
print(quest.update(done))                     # ['Done: Beat 4 ember slimes', 'Go back to Pip.']
print(quest.turn_in())
```

A stage's goal is `have` (things carried), `beat` (monsters), `reach` (a place), `talk` (to
someone) or `bring` (someone following you to a place); everything but things carried counts
from when the stage began, so old kills don't finish a new hunt. `TEMPLATES` holds fetch,
deliver, hunt, find and escort; make your own `Template` with its titles, offers and stages.
`QuestBoard` pins up several, from different people where it can. `Quest.to_data` /
`from_data` keep them in saves.

`hearthglyph atlas` shows all of this: names by style, a world you can flip through, the
streets of whichever town you walk into, its people's day with the clock running, and its
notice board to take quests on and play them through.

## A roguelike

`hearthglyph.engine.rogue` puts the pieces above together as a turn-based roguelike. A `Run`
is the rules without drawing, so a test or a bot can play it; a `RogueScene` shows one:

```python
from hearthglyph.engine.rogue import KINDS, Kind, RogueScene, Run

newt = Kind("newt", "fire newt", "n", "#ff8a4a", hp=6, attack=3, depths=(1, 3), weight=2, loot="rat", xp=2)
run = Run(7, KINDS + (newt,), depth=4)        # four floors; the prize waits on the last
print(run.floor.map.text())                   # floor 1: < where you stand, > the way down
run.act("move", 1, 0)                         # walk (or hit whatever's there); monsters then act
run.act("wait")
print(run.log[-3:], run.hero.hp)

scene = RogueScene(lambda seed: Run(seed, KINDS + (newt,), depth=4), seed=7, title="Newt Hollow")
```

- Floors are made as you reach them, from the run's seed: rooms on odd floors, caves on even
  ones, with `>` and `<` far apart, monsters chosen by depth (`Kind.depths`, `weight`, `pack`),
  and things to find from the `chest` table. Monsters are tougher deeper down (`Actor.max_hp`,
  `attack`, `defence`). The last floor holds the `boss` kind and the prize; carrying the prize up
  out of the first floor (into the town, if there is one) wins.
- Each monster thinks with `MONSTER_TREE`: flee when hurt (`Kind.brave`), fight what it sees
  (hit when next to you, else chase by a Dijkstra map shared by all of them), hunt where it last
  saw you, and otherwise sleep or wander. Speed gives some two actions a turn and others one
  every other turn.
- The hero wears one `weapon`, `armour` and `trinket` (`SLOTS`); their stats add up (`attack`,
  `defence`, `crit`, `leech`, `health`, fire/ice/shock damage, `light` for sight). Potions heal
  and stack. Levels come with experience.
- `act` takes `move`, `wait`, `get`, `down`, `up`, `use`, `drop`; `on_event(name, data)` hears
  `hit`, `hurt`, `beaten`, `gold`, `pickup`, `drink`, `level`, `floor`, `won`, `dead`, for sounds and
  achievements. A game subclasses `Run` to add a town (`town=` makes floor 0; `bump` and
  `stepped` hooks) and `RogueScene` to draw more (`draw_more`, `extra_key`, `hints`).

Ember Delve (`hearthglyph delve`, in `hearthglyph/games/delve/`) is the whole of it, with a town
whose people keep their day and give jobs. ([Tutorial 23](tutorials/23-roguelike.md) builds a
small roguelike in code, step by step.)

### A roguelike made of files

`load_game(folder)` reads `game.json`, `monsters.json` and `loot.json` into a `RogueGame`, whose
`run(seed)` starts a game and `scene(seed)` shows one; `hearthglyph new NAME --template roguelike`
makes such a folder. `run(seed, rules=MyRun, hero=MyHero())` plays the data by rules of your own,
a `Run` subclass. `Kind.to_data` / `from_data`, `save_monsters` and `save_loot` (with
`tables_to_data` / `tables_from_data` in the loot module, which keep shared tables shared) write
them back.

```python
from hearthglyph.engine.rogue import KINDS, fight_odds

goblin = next(k for k in KINDS if k.key == "goblin")
for floor in (2, 4, 6):
    print(floor, fight_odds(goblin, floor))   # {'won': 1.0, 'blows': 1.0, 'hurt': 0.0}: alone, a pushover
```

`fight_odds` plays a monster toe to toe against `typical_hero(floor)` (a hero about as strong as
one reaching that floor) many times over: the share won, the blows it takes, the health it costs.
The monster editor (`hearthglyph monsteredit [monsters.json]`) shows it for each floor the monster
lives on as you change it, and `g` tries the monster in a real fight on its floor. The loot editor
(`hearthglyph lootedit [loot.json]`) edits the bases, affixes and rarities, shows the chosen base
made at every rarity (or what an affix fits, or each rarity's chances), and rolls a table's drops
as you go. Both refuse a change that would break the files, undo with ctrl+z, and save with ctrl+s.

## Fighting: frame data

`hearthglyph.engine.fight` is the heart of a fighting game: everything counts in frames, 60 a
second. A `Move` has `startup` frames before it can hit, `active` frames when its hit boxes are
out, and `recovery` frames before you can act again. A hit puts the other fighter in hitstun,
pushes them back and takes `damage`; a block puts them in blockstun and takes only `chip`; either
way both freeze for `hitstop` frames so it lands with weight. Who can act first afterwards has
the advantage, which the move works out (`on_hit()`, `on_block()`) and the fight plays out.

```python
from hearthglyph.engine.fight import TRAINEE, Box, Fight, Fighter, Intent, Move, with_moves

palm = Move("palm", startup=6, active=3, recovery=12, damage=50, chip=4, hitstun=16, blockstun=11,
            guard="mid", hit=(Box(6, 24, 22, 10),))       # boxes facing right, from the feet
print(palm.on_hit(), palm.on_block())                       # +2 -3
me = with_moves(TRAINEE, palm=palm)

fight = Fight(Fighter(me, 100), Fighter(TRAINEE, 130), width=320)
fight.step(Intent(attack="palm"), Intent(dx=1))             # P2 holds back: a block
for _ in range(30):
    for kind, *rest in fight.step(Intent(), Intent(dx=1)):
        if kind in ("hit", "block"):
            print(kind, rest[0].advantage)                  # block -3
```

A `Box` is `(x, y, w, h)` from the fighter's feet, facing right; it turns round with them. A
`Character` has hurt boxes standing and crouching, a push box (fighters can't walk through each
other's), walking speeds and its moves. Each frame a fighter gets an `Intent`: `dx` along the
stage, `crouch`, and an attack to start. Holding back guards: `mid` attacks are blocked
standing or crouching, `low` ones only crouching, `overhead` ones only standing, `unblockable`
ones not at all. Holding back walks you away, unless an attack is coming, when you hold your
ground and guard. Moves can step forward (`advance`), knock down (`knockdown`: down for `DOWN`
frames, and nothing can hit you there), and crouch (`crouching`, with the crouching hurt boxes).
Pushed into a wall, the attacker slides back instead. Two hits on the same frame trade. Hits on
someone still in hitstun count up a `combo`. `fight.events` says what happened each frame.

`hearthglyph frames` is a lab for it: attack a dummy that stands, crouches or guards, watch each
fighter's frames in a strip (startup, active, recovery, stun, the hit-stop freeze), the boxes,
and the advantage played out beside the move's own numbers. `.` steps a frame at a time while
paused.

### Buttons, motions and combos

Players press buttons and directions, and the character decides what comes out. Directions are
read in numpad notation from the fighter's side: 6 forward, 4 back, 2 down, 3 down-forward, 5
nothing. A `Command` is a motion and a button: `"236"` then `z` is a quarter circle forward,
`"623"` a dragon punch, `"[4]6"` back held for `CHARGE` frames then forward, `"66"` (no button) a
dash, `"6"` with a button a forward-and-button move.

```python
from hearthglyph.engine.fight import TRAINEE, Fight, Fighter, Intent

print([c.label for c in TRAINEE.commands])     # ['↓↘→ z', '→↓↘ x', '←…→ c', '→ c', '→→', '←←']
fight = Fight(Fighter(TRAINEE, 100), Fighter(TRAINEE, 128))
for it in [Intent(button="z")] + [Intent()] * 7 + [Intent(button="x")] + [Intent()] * 14 + \
          [Intent(crouch=True), Intent(dx=1, crouch=True), Intent(dx=1, button="z")] + [Intent()] * 40:
    for kind, *rest in fight.step(it):
        if kind == "hit":
            print(rest[0].move.name, rest[0].combo, rest[0].damage)   # jab 1 30, kick 2 60, rush 3 72
```

A `Character` maps buttons to moves (`normals`, and `crouch_normals` for down and a button),
lists its `commands`, and names its `throw_button`. Each fighter keeps an `InputLog`, so a
button pressed up to `BUFFER` frames before you can act still comes out, and motions can be
made over `WINDOW` frames (the last diagonal is enough: `"23"` makes `"236"`; and a down in
the middle can be made on the diagonal after it, so forward, down-forward makes `"623"`, as
terminals without key releases rarely show the down alone). Inputs pressed
during hit-stop count too.

Combos come from **cancels**: a move that has connected can be cancelled at once into the moves
in its `cancels` (`"specials"` for every command move). Hits in a row while the other fighter
is still in hitstun count up the `combo`, and each one does a little less (`SCALING`). A move
with `launch` knocks them into the air, where every hit keeps them up a little longer, until
`JUGGLES` hits, when they fall out of reach; landing puts them down. A move with `invuln` has
no hurt boxes for its first frames (a reversal). A `throw` move can't be blocked and only
catches someone standing about (not someone in stun, in the air or down, or mid-attack); the
one caught can break it by pressing the throw button within `BREAK` frames (or throwing at the
same moment), and both are pushed apart.

In `hearthglyph frames` you play the sample fighter with z, x, c and v and the arrows: the
side panel lists every move's input and numbers, your inputs appear as you make them, combos
are counted, and `t` makes the dummy break throws.

### Fighters as files, with pictures

A whole fighter is data: `character.save("fighter.json")` writes its body, moves, buttons,
commands and pictures, and `Character.load` reads it back (`hearthglyph frames fighter.json`
puts it in the lab). Pictures come from `hearthglyph.engine.fightart`: a `Pose` is a handful of
angles (how far the body leans, where each arm and leg points), and `draw_pose` draws a jointed
figure from them as rows of palette letters, one pixel a stage pixel, feet at the bottom middle.

```python
from dataclasses import replace

from hearthglyph.engine.fight import TRAINEE
from hearthglyph.engine.fightart import POSES, Look, Pose, draw_pose, sample_art

ember = Look(gi="#c84a2a", gi_shade="#8a2a1a", belt="#202020", hair="#e8c040")
rows = draw_pose(Pose(lean=30, f_arm=95, f_fore=95), ember)       # a lunging punch
art = sample_art(ember)                                            # every sample pose, in red
art.frames["palm"] = rows
art.moves["jab"]["active"] = ["palm"]                              # the jab's active frames show it
kindle = replace(TRAINEE, name="Kindle", art=art)
```

An `Art` holds the frames by name and a palette; `states` gives the pictures for standing,
walking, crouching, blocking, being hit, in the air and down (cycled `fps` a second), and
`moves` the pictures for each move's startup, active and recovery, spread over those frames.
The rows are ordinary sprites, so they can be drawn by hand in the sprite editor too.

### The move editor

`hearthglyph moveedit fighter.json` (the sample fighter, without a file) edits a fighter's moves
frame by frame. Choose a move, and step through it with `,` and `.` (or play it with space): it
shows the picture for each frame, the hit boxes on the active frames, the hurt boxes, a strip of
every frame, the advantage on hit and on block, and whether the hit boxes reach a dummy standing
in front. Tab moves between the moves, the numbers and the boxes:

- **numbers**: ↑↓ choose one, ←→ change it (shift for five at a time): startup, active,
  recovery, damage, chip, hitstun, blockstun, hit-stop, pushback, advance, launch, how long
  it's untouchable, the guard, knockdown, crouching, throw and what it cancels into;
- **boxes**: arrows move the chosen hit box, `[` `]` make it narrower or wider, `-` `=` shorter or
  taller, `b` chooses the next, `n` adds one and `x` removes one;
- `p` changes the picture shown for that part of the phase.

A change that would make a move impossible (no active frames, damage with no hit box) is refused
and the reason shown; ctrl+z undoes. F5 plays the fighter in the frame lab, doing the move, and
Esc comes back; ctrl+s saves the whole fighter. Renaming a move (from the Move menu) points its
button, command, cancels and pictures at the new name.

### Versus

`hearthglyph versus` fights the computer (`--level 1` to `8`, default 3); `--two` puts two
players on one keyboard, and `--watch-cpu` lets the computer play both sides. Give fighter files
to fight with them: `hearthglyph versus me.json rival.json`. In a game:

```python
from hearthglyph.engine.fight import Intent
from hearthglyph.engine.versus import Cpu, Match, VersusScene

match = Match(rounds=2, seconds=99)                 # the sample fighter on both sides
cpu = Cpu(me=1, level=6)
while not match.over:
    on = match.phase == "fight"
    for event in match.step(Intent(), cpu.intent(match.fight) if on else Intent()):
        if event[0] == "round_won":
            print("round to", event[1])

scene = VersusScene(level=6, back=lambda winner: print("won by", winner))   # on screen
```

A `Match` plays rounds until one side has won `rounds` of them: the calls first (`"intro"`,
nobody moves), then `"fight"`, then `"ko"` or `"time"` while the round plays out; the round goes
to whoever has more health, and a draw gives both a round. Meter carries over between rounds.
Each step returns the fight's events and the match's own: `("round", n)`, `("fight",)`,
`("time",)`, `("perfect", who)` for a round won unhurt, `("round_won", who)` and
`("match", who)` (`None` for a draw).

Moves can cost **meter** (`Move(..., meter=100)`): a fighter builds it by landing hits (its
damage ÷ `METER_GAIN`, half that when blocked) and by being hit, up to `METER`, and can't start
a move it can't pay for (a command whose move costs too much is skipped, so the button does
what it would without the motion). The sample fighter's super is `236236 c`.

The computer (`Cpu`) sees what you do a few frames late (24 at level 1, 8 at level 8), blocks what
it sees coming and guesses high or low, punishes what it blocked, keeps to the range of its
moves (`reach(move)`), combos off a hit, throws someone who keeps blocking, breaks throws and
spends a full meter. After starting an attack of its own it rests a while (50 frames at level
1, 15 at level 8) so there's room to act; `LEVELS` holds the numbers for each level.

With `--lanes` (`Match(lanes=True)`, `VersusScene(lanes=True)`) the fight is 3D-style: up
sidesteps into the screen and down twice out of it (`Intent(side=1)` / `side=-1`). A step takes
`SIDE_FRAMES` frames; an attack is aimed where the other fighter was as it started, so a slow,
straight one misses someone who stepped away (more than `LANE` out of line), while a move with
`tracks=True` (a sweeping swing) catches them. Fighters square up again when they're not
attacking. A quick jab is too fast to step away from once it's coming.

With `--two`, the left player uses `a` `d` to move, `s` to crouch and `f` `g` `h` `t` as z, x, c
and v; the right one the arrows and `j` `k` `l` `i` (with lanes, `w` and up sidestep). Two people holding keys at once needs a
terminal that says when keys are let go (Ghostty, kitty, WezTerm, iTerm2 with its setting):
Apple Terminal only repeats the last key pressed.

### Character select

`hearthglyph fight` opens a character select over the sample roster (add fighter files to it:
`hearthglyph fight me.json`): choose your fighter, then who you face, then a stage, and fight;
when it's over you're back to choose again. `c` changes costume, `v` picks at random, `x` takes
a choice back. With `--two` each player chooses with their own keys (`a d w s` and `f g h t`;
the arrows and `j k l i`).

```python
from hearthglyph.engine.roster import ROSTER, portrait
from hearthglyph.engine.select import SelectScene

scene = SelectScene(ROSTER, level=5, start=lambda p1, p2, stage: print(p1.name, "v", p2.name, "at", stage.name))
rows = portrait(ROSTER[1])                    # Swift's head and shoulders, 18 × 18
```

Without `start`, choosing the stage starts a `VersusScene`. The fighters handed over are
already in their costumes (`art.costume(name)`).

### Arcade mode

`hearthglyph arcade` is a ladder: choose your fighter, then fight the rest of the roster one
after another, the computer better each time, and the boss at the top; beat it for your
fighter's ending. Each win scores 1000, up to 1000 more for the health you kept, 20 a second
left on the timer and 5000 for a perfect; after a loss you can carry on for half your score.

```python
from hearthglyph.engine.arcade import ArcadeScene, ladder
from hearthglyph.engine.roster import BOSS, ROSTER

plan = ladder(ROSTER[1], ROSTER, boss=BOSS, start=1, top=5, endings={"Swift": "Swift runs on."})
scene = ArcadeScene(ROSTER[1], plan, back=lambda total: print("scored", total))
```

A `Ladder` is a list of `Rung`s (opponent, stage, level, boss or not) and endings by fighter
name (`"*"` for anyone else), in the text-effect markup. `arcade(roster)` gives the whole thing:
a `SelectScene(solo=True)` that starts an `ArcadeScene` and comes back to it.

### Combo trials

`hearthglyph trials`: choose a fighter, then land each combo on the dummy. The moves on the
right light up as each lands as the next hit of one combo; drop it and it starts again; land it
all and the trial is cleared (enter goes on; `[` `]` move between trials). Cleared trials are
remembered.

```python
from hearthglyph.engine.trials import Trial, TrialsScene

mine = [Trial("Up and over", ("kick", "rising"), "Kick, then →↓↘ x as it hits.")]
scene = TrialsScene(trials=mine, on_clear=lambda i: print("cleared", i))
```

A `TrialsScene` is training mode, so every training key works there too.

### Replays of fights

A fight plays out the same way every time from what each side did each frame, so that's all a
`FightReplay` keeps (with both fighters, the stage and the rules). When a match is over, `s`
saves one; `hearthglyph replay FILE.json` watches it (`f` for four times as fast, enter from the
start).

```python
from hearthglyph.engine.versus import FightReplay, VersusScene

scene = VersusScene(level=6, replays="replays")       # s saves into replays/ once it's over


def watch(path):                                      # ... and later, to watch one again
    return VersusScene(replay=FightReplay.load(path))
```

### Going back in a fight

`match.snapshot()` keeps a match as it stands, between any two frames, and `match.restore(saved)`
goes back to it. The same intents from there play out exactly the same, across rounds too. A `Fight` and a
`Fighter` have the same two. It's what online play needs, going back a few frames when the other
side turns out to have pressed something else, and it's handy for a "try that again" key:

```python
from hearthglyph.engine.fight import Intent
from hearthglyph.engine.versus import Match

match = Match()
for _ in range(150):                                  # the calls, then half a second of the round
    match.step(Intent(dx=1), Intent())
saved, was = match.snapshot(), match.checksum()
for _ in range(20):
    match.step(Intent(attack="jab"), Intent())
assert match.checksum() != was
match.restore(saved)                                  # as if those 20 frames never happened
assert match.checksum() == was
```

A snapshot is plain values that nothing changes later, so keep as many as you like. It fits the
match it came from, or another between the same fighters with the same rules. It leaves out
`events`, which belong to the step that made them. `checksum()` is one number for the whole
state, the same on every computer, so two of them can check they still have the same fight
without sending it.

### Two players, two computers: rollback

What the other player presses takes a while to arrive. `hearthglyph.engine.rollback` doesn't wait
for it: `Rollback` guesses (they're still holding what they held), plays on, and when a guess turns
out wrong it takes the game back to that frame and plays it again as it really went, before the
next frame is drawn. Your own keys always answer at once. It works for any game of two players
with `step(first, second)`, `snapshot()` and `restore(saved)`, as a `Match` has, that plays
out the same every time from the same inputs (so its random numbers come from a seed kept in the
snapshot).

There's no network in it. Each frame, send the other side `message()` and give whatever arrives
to `hear()`. Messages can be lost, come twice or come out of order. `BadLine` is a pretend line
that does all that, so a game can be tried on a bad one without a second computer:

```python
from hearthglyph.engine.fight import Intent
from hearthglyph.engine.rollback import BadLine, Rollback
from hearthglyph.engine.versus import INTRO, Match


def side(me):
    return Rollback(Match(), me, idle=Intent(), guess=Intent.held,       # guess: the arrows held, no presses
                    encode=Intent.to_data, decode=Intent.from_data, same=lambda event: event[0])


a, b = side(0), side(1)
there, back = BadLine(delay=4, jitter=2, loss=0.1, seed=1), BadLine(delay=4, jitter=2, loss=0.1, seed=2)
for n in range(INTRO + 200):
    for msg in back.arrived():
        a.hear(msg)
    for msg in there.arrived():
        b.hear(msg)
    turn = a.advance(Intent(dx=1))                                       # walks in
    b.advance(Intent(dx=-1, button="z" if n % 40 == 0 else None))        # walks in too, jabbing
    there.send(a.message())
    back.send(b.message())

known = min(a.known, b.known)
assert a.inputs()[:known] == b.inputs()[:known] and a.desync is None
print(a.backs, "times back, at most", a.furthest, "frames")
```

`advance` returns a `Turn`:

| | |
|---|---|
| `stepped` | a frame was played. False: this side waited, because it was `ahead` frames (8) past what it knows, or to let a slower computer catch up |
| `events` | what to show and sound now. A frame played again doesn't give its events twice, by `same`; a guess may turn out never to have happened |
| `sure` | the events of frames both sides' inputs are known for, each exactly once, in order: for the score, the end of a round, anything that can't be taken back |
| `back` | how many frames were played again |

Your keys count `delay` frames after they're pressed (2), which hides much of the guessing. Pass
`advance` a function instead of an input and it's only called when a frame is played, so a key
pressed during a wait isn't lost. `waited` counts the frames in a row spent waiting, for a
"waiting for the other player" sign. Every `CHECK` frames the two sides compare checksums, and
`desync` is the frame by which the games had come apart, if they ever do. `inputs()` is every
certain frame, which is all a `FightReplay` needs. `hear()` never raises: a message that makes
no sense changes nothing and returns False.

To play for real, put a `Link` where the pretend lines are. `hearthglyph.term.link` sends small
messages over UDP, where one that's lost doesn't hold up the rest. One side hosts, which makes up a
key such as `k7mq-2xwd-p4tn-9hvc` for that game, and the other joins with it:

```python
from hearthglyph.engine.fight import Intent
from hearthglyph.engine.rollback import Rollback
from hearthglyph.engine.versus import Match
from hearthglyph.term.link import Link

host = Link.host(port=0)                                                 # 0: any free port
guest = Link.join("127.0.0.1", host.key, port=host.port)                 # on the other computer, its address


def side(me):
    return Rollback(Match(), me, idle=Intent(), guess=Intent.held, encode=Intent.to_data, decode=Intent.from_data)


def frame(link, rollback, mine):                                         # 60 times a second, on each side
    for msg in link.poll():                                              # call it while waiting, too
        rollback.hear(msg)
    if link.state == "open":
        turn = rollback.advance(mine)
        link.send(rollback.message())


ours, theirs = side(0), side(1)
for n in range(10):
    frame(host, ours, Intent(dx=1))
    frame(guest, theirs, Intent())
guest.close()
host.close()
```

`link.state` is `"waiting"`, `"open"` or `"closed"`, and `link.reason` says why it closed: the other
side left, nothing came for `timeout` seconds (10), nobody answered, or their version differs.
`ping` (milliseconds there and back), `loss` (0 to 1) and `quiet` (seconds since anything came) are
for a sign on screen. `link.spoil(delay=80, jitter=20, loss=0.05)` makes what it sends late and
patchy on purpose, to feel a bad line on a good network.

Every packet is signed with the key, so one that a stranger made up, changed on the way, or
recorded and sent again is ignored. The key itself is never sent: say it, or pass it on in a private
message. Nothing is encrypted, though, so anyone on the way can read what's sent, or hold it up, and
whoever has the key can join. A word of your own works as a key (`Link.host(key=...)`), but someone who
recorded a game could guess it, which the made-up ones are too long for.

Across the internet, the host's router must
pass the port (UDP) on to the host's computer ([how](ONLINE.md#across-the-internet)); the one joining needs
nothing. [Tutorial 28](tutorials/28-volley.md) builds a small game this way from the start.

`OnlineVersus` puts all of it on screen: a `VersusScene` whose other side is at the end of an open link.
Both computers make it with the same fighters, stage and rules, and their own `me` (0 is the
left fighter):

```python
from hearthglyph.engine.netversus import OnlineVersus
from hearthglyph.term.link import Link

link = Link.host(port=0)                              # wait until link.state is "open", as above, then:
scene = OnlineVersus(link, me=0, names=("Ada", "Sam"), rounds=2, replays="replays",
                     back=lambda winner: print("won by", winner))
link.close()
```

Each player has their own keyboard, so both use the arrows and z x c v. The ping is at the top. Blows
spark and sound as soon as they seem to land; the calls (the round, K.O., who won) wait until they're
certain. Nobody can pause: `esc` asks whether to leave, and the fight goes on behind it. A sign
says when it's waiting for the other player, and `scene.trouble` says why a match had to stop: they left,
nothing came for ten seconds, or the two sides had different fighters or rules. After a match `enter`
asks for a rematch, which begins when both players have, and `s` saves the replay, an
ordinary one. Give it `choose=` and `f` takes both players back to choosing, the link still open.

### Hosting, joining and choosing together

`OnlineFight` is everything before the fight, and every `FightGame` has it on its menu as **Play
online**. In Ember Duel:

```sh
hearthglyph duel --host                               # shows an address and a key to pass on
hearthglyph duel --join 192.168.1.20 --key k7mq-2xwd-p4tn-9hvc      # on the other computer
hearthglyph duel my-fighter.json --host               # with a fighter of your own (files go first)
hearthglyph duel --host --lag 80                      # hold up what you send by 80 ms, to try a slow line
```

To try it on one computer, use two Terminal windows. Each player chooses a fighter from their own
roster, the host (on the left) chooses the stage, and after the fight `enter` is a rematch and `f` goes
back to choosing. The key is never sent, so tell it to the other player yourself. The address shown works
on your own network; from further away the other player needs your public address, and your router has to pass
UDP port 7341 on to your computer (`--port` for another): [how to set that up](ONLINE.md#across-the-internet).

```python
from hearthglyph.engine.online import OnlineFight, check_fighter
from hearthglyph.engine.roster import ROSTER
from hearthglyph.engine.stage import STAGES

scene = OnlineFight(ROSTER, list(STAGES.values()), name="Ada", saved={}, back=lambda: print("left"))
wick = check_fighter(ROSTER[0].to_data(compact=True))         # every value checked, or CorruptSaveError
```

The rosters needn't match. A fighter or stage the other side doesn't have is sent across when it's chosen,
as data and never as code, and `check_fighter` and `check_stage` go through all of it before it's used: numbers in
range, colours that are colours, text that can be shown, pictures of a sensible size. They don't judge
whether a fighter is fair: that's for the players. Both computers need the same version of
hearthglyph, and it says so if they differ.

With a link of your own already open, `OnlineSelect(link, me)` is the choosing by itself. `Parcels` is
how things too big for one message cross a quick link: the side that wants something asks for the pieces it's
missing, so a lost one is asked for again.

### A whole game from files

([Tutorial 22](tutorials/22-fighter.md) builds a small fighting game in code, step by step.)

`FightGame(folder, title=...)` is a fighting game's menu over a folder: `fighters/*.json` (a
`boss-*.json` there is the arcade's boss), `stages/*.json` and `endings.json`. It offers arcade,
versus the computer (its level on ← →), two players, playing online, training, combo trials and saved
replays, and turns sidesteps on. `extra=` adds fighters to the roster. Ember Duel (`hearthglyph duel`) is one; the fighter template is another.
`fighters()`, `boss()`, `stages()` and `endings()` read a folder's files.

Fighter files can be saved compact (`character.save(path, compact=True)`): the pictures drawn
from poses are left out and drawn again when the file is read, a tenth of the size.

### Training mode

`hearthglyph training` (a fighter file to train with it; `--stage`, `--lanes`) is a fight with
nothing at stake against a dummy you set up:

| key | what |
|-----|------|
| `1` | what the dummy does: stand, crouch, block, block low, block after a hit, block now and then, fight back |
| `2` | whether it breaks throws |
| `3` | whether health comes back once a combo's over |
| `4` | whether your meter stays full |
| `b` | hit and hurt boxes over the pictures |
| `7` | drive the dummy yourself and record it; `7` again stops |
| `8` | play the recording back, over and over; `8` again stops |
| `r`, `R` | back to the middle; into the corner |

It shows what your last move did once both can act again (`kick hit: +1`, with the book's
number too if they differ), your combo and its damage, and your inputs, newest first, with the
frames each was held. Nobody is knocked out. `TrainingScene` is a `VersusScene`, so a game can
put it on its menu: `TrainingScene(p1, p2, stage="shrine", back=...)`.

### Stages

A fight happens on a `Stage`: a sky, a floor and layers drawn back to front, each scrolling at
its own `depth` (1 moves with the fighters, 0 stays put). `hearthglyph versus --stage shrine`
picks a built-in one (`dusk`, `shrine`, `harbour`, `peak`, `village`), or give a stage file.

```python
from hearthglyph.engine.stage import Layer, Stage

cave = Stage("Ember Cave", sky=("#0a0608", "#2a1410", "#5a2a18"), floor="#3a2a24", pattern="stone",
             layers=[Layer("hills", 0.2, "#1a0c0c", size=50, seed=4),           # far rock
                     Layer("band", 0.7, "#4a2a1a", y=0, size=12, style="bricks"),  # a wall
                     Layer("prop", 0.9, prop="lantern", x=40, y=46, size=24, gap=90)])
cave.save("ember-cave.json")
```

Layers: `sun` (a disc at `x`, `y`, radius `size`), `stars` (`count` of them), `hills`
(`size` tall, `seed` for their shape), `band` (from `y` up, `size` tall, `style` plain, waves,
planks, paper or bricks) and `prop` (a picture from `PROPS` at `x`, `y`, `size` ÷ 20 times its
size, again every `gap`). Positions are in the fighters' pixels, the floor at `y = 0`.

`hearthglyph stageedit shrine` edits a stage: the list on the right is the stage (name, width,
sky colours, floor) and its layers back to front; tab goes to the chosen one's settings, ←→
change them (colours turn, shift lighter or darker, enter types one), `,` and `.` scroll the
view, `n` adds a layer, `x` removes it, `[` `]` move it back or forward, F5 fights the computer
there, ctrl+s saves.

### The fighter editor

`hearthglyph fighteredit fighter.json` edits the rest of a fighter, in five tabs (1–5 or tab):

- **body**: name, health, walking speeds forward and back, and how fast the standing pictures
  cycle; the hurt and push boxes are drawn over the picture;
- **look**: the colours (←→ turn the hue, shift ←→ lighter or darker, enter types one) and the
  build, the length of each limb, with every picture drawn again as you change it;
- **poses**: `[` `]` choose a pose, ↑↓ a joint and ←→ turn it (shift for 15°): lean, head, each
  arm and forearm, thigh and shin, how low it crouches and how far off the floor it is;
- **buttons**: ←→ choose the move each button makes standing and crouching, and each command's
  move; enter types a command's motion and button (`236 z`, `[4]6 c`); `n` adds a command and
  `x` removes one; the throw button;
- **costumes**: other colours for the same pictures; ctrl+n makes one, enter wears it, and the
  look tab then colours the costume you wear.

F5 tries the fighter, in the costume worn, in the frame lab; `m` opens its moves in the move
editor and q or Esc there comes back with them. Pictures drawn from poses keep their poses and
look in the file (`Art.poses`, `Art.look`), so they can be drawn again; pictures drawn by hand
can be recoloured but not rebuilt. In a game, `art.costume("costume 1")` gives the pictures in a
costume's colours.

## Real-time strategy

`hearthglyph.engine.rts` is the battlefield of a strategy game, without a screen: a map of tiles,
the units on it and the orders they carry out, moved on a fixed step at a time. A scene draws it
and turns clicks into orders; `hearthglyph rts` is such a scene, the strategy lab.

```python
from hearthglyph.engine.rts import Field, Selection

MAP = ["#" * 24] + ["#" + "." * 22 + "#" for _ in range(8)] + ["#" * 24]
field = Field(MAP)
ours = [field.add("soldier", 1, x, 2) for x in (2, 3, 4)]
theirs = field.add("ranger", 2, 18, 6)
field.command(ours, "attack_move", at=(20.5, 6.5))    # go there, fighting whatever's on the way
for _ in range(30 * 20):                               # twenty seconds, thirty steps a second
    field.step(1 / 30)
assert not theirs.alive and all(u.alive for u in ours)

choice = Selection(field, team=1)
choice.box(0, 0, 24, 10)                               # a box round them
choice.assign("1")                                     # control group 1
```

Positions are in tiles, and `(x + 0.5, y + 0.5)` is the middle of tile `(x, y)`; `add` with
whole numbers puts a unit in the middle of that tile. In the map, `#` rock, `~` deep water and
`T` woods can't be walked on, `,` dirt is slower, and `.` grass and `=` road are open; the rest
of the ground there is to paint with is under "Kinds of ground", below.

### Orders

`field.command(units, kind, at=, target=, queue=)` gives an order; it returns how many took it.

| order | what the units do |
|---|---|
| `move` | go there, ignoring enemies on the way |
| `attack` | go after `target` and hit it until it's beaten |
| `attack_move` | go there, taking on every enemy they meet |
| `patrol` | to and fro between where they are and `at` (or `points=`), fighting |
| `guard` | stay by a spot, or by a `target` of their own side as it moves, seeing off whoever comes |
| `hold` | never move, but hit whatever comes within reach |
| `stop` | drop every order |

With `queue=True` the order goes after the ones they have, so a run of them are waypoints; a
patrol queued after a move starts from that move's end. A group sent to one place spreads out
round it, each to its own tile. Units with nothing to do still take on enemies who come in sight
and go back to where they stood; anyone hit hits back.

### Moving as a crowd

`command` takes a `formation` (`FORMATIONS`): `loose` (rings round the place, the default),
`line` (abreast, ten to a rank), `column` (two abreast), `box` or `wedge` (a point in front,
each rank wider). It faces the way the group came, shorter reach goes in front (soldiers
before rangers), and each place goes to the nearest unit left; places on rock or water move to
the nearest open tile. `field.formation(at, n, kind, facing)` gives the places by themselves.

A group of `CROWD` (4) or more shares one flow field to the place (`field.flow`, kept for the
last `FLOWS`), so a hundred units cost hardly more than one; within `LEAVE` tiles of it each
finds the way to its own place. With `together=True` they keep to the slowest one's pace.

On the way, a unit steers round anyone standing in its path; friends with nothing to do give
way and step back afterwards, so a crowd passes through those who got there first. A unit near
its place that can't get closer for two seconds counts as there, and shuffles in once there's
room. A hundred and twenty soldiers crossing the sample map's bridge take about 1.5 ms a step.

```python
from hearthglyph.engine.rts import Field

MAP = ["#" * 30] + ["#" + "." * 28 + "#" for _ in range(14)] + ["#" * 30]
field = Field(MAP)
crowd = [field.add("soldier", 1, x, y) for x in range(2, 6) for y in range(2, 7)]
field.command(crowd, "move", at=(22.5, 7.5), formation="wedge")
for _ in range(30 * 15):
    field.step(1 / 30)
assert not any(u.orders for u in crowd)
```

In the lab, `o` picks the formation (and the chosen units take it up at once), `j` keeps groups
together and `x` brings twenty more soldiers to try a crowd with.

### Fog of war

A field has fog of war unless made with `fog=False` (or `field.fog` is set off). Every
`LOOK_EVERY` seconds each side works out what its units see, each as far as its kind's sight,
with rock and woods (`OPAQUE`) hiding what's behind them; water doesn't.

- `field.visible(team, x, y)`: can that side see the tile now?
- `field.explored(team, x, y)`: has it ever seen it?
- `field.sees(team, unit)`: can it see that unit? (A side always sees its own.)
- `field.vision[team]` is that side's `Vision` (from the field-of-view module), and
  `field.view(x, y, radius)` what's seen from one tile.

Units only take on enemies their side can see, and only hit back at those they can see; an
`attack` order on an enemy keeps going after it. `on_event` hears `"spotted"` when an enemy
comes into a side's view. What a tile sees is worked out once and kept, as the map doesn't
change: open ground is a plain disc, and elsewhere a quick shadow-cast close to the
field-of-view module's (which is exact and symmetric, but slower).

The lab draws what's never been seen as dark, what's been seen before but not now dimmed, and
enemy buildings where they were last seen. The minimap in the corner shows the whole field, with
a frame round what's on screen: click it (or drag) to look there, right-click it to send what's
chosen. `v` turns fog off and on, `tab` the minimap.

A unit kind (`UnitKind`) has health, speed, reach, damage, time between hits and sight; `KINDS`
has a soldier, a ranger (who shoots from five tiles), a quick scout and a barracks. A building
has no speed, and one with `makes` makes a unit every `build` seconds (up to `limit` at once)
and sends it to its rally point: `move` given to a building sets the rally point, `stop`
clears it. `field.on_event(name, data)` hears `"made"`, `"hit"`, `"died"` and `"arrived"`.

### Choosing units

`Selection(field, team)` is what a player has chosen: `click(x, y, add=)` (any unit, to look
at it; with `add`, one more of yours or one fewer), `box(x0, y0, x1, y1, add=)` (yours inside;
units win over buildings, so a box over both takes the units), `same_kind(unit, within=)` (every
one of its kind, on screen if given a box) and the control groups: `assign("1")` and
`recall("1", now=)`, which is True when called twice within 0.4 s, so a scene can look at the
group. `ours` is what can take orders; the dead drop out by themselves.

In the lab, a click or a dragged box chooses, shift (or `+`) adds, a double click takes every
one of that kind on screen, and a right-click gives the usual order: attack an enemy, guard one
of yours, otherwise move (or set the rally point of a chosen building). `a`, `m`, `p` and `g`
wait for a click for attack-move, move, patrol and guard; `h` holds, `s` stops, `w` turns
waypoints on, `c` and a number (or ctrl and a number, where the terminal sends it) make a
control group and the number chooses it.

### Money, harvesters and bases

Each side has `field.money[team]` and power: `field.power(team)` is `(made, used)` by its
buildings (a kind's `power`, more than 0 to make it, less to use it), and with
`field.low_power(team)` everything it makes takes twice as long (`LOW_POWER`).

A building takes its kind's `size` in tiles; `add` puts its top left on the tile given, and
nothing can walk through it. A building's kind `builds` other kinds, one after another in its
`queue`:

- `field.produce(building, name)` pays the cost now and adds it to the queue; it returns ""
  if it went in, or why not ("needs a refinery", "needs 250 more").
- `field.cancel(building, index=-1)` takes one out and gives back what wasn't spent on it.
- `field.why_not(team, name, by=None)` says what's in the way without trying.
- Units come out by the building and go to its rally point (harvesters start harvesting); a
  building made waits in `field.ready[team]`, and `field.place(team, name, x, y)` puts it down
  on open ground (not ore), clear of units and within `NEAR_BASE` tiles of the side's other
  buildings. `field.can_place` says why not.

A kind's `needs` are buildings a side must have before it can make it, which makes the tech
tree: in `KINDS`, a refinery and a barracks need a power plant, a factory needs a refinery, and
rangers need a refinery and tanks a factory.

Ore is `*` on the map (500 in each tile, in `field.deposits`). A harvester (a kind with
`carry` and `gather`) given `harvest` digs the nearest ore, takes it to the nearest refinery
when full and goes back, over and over; the money arrives with it. A refinery comes with a free
harvester (`gives`). Events: `"made"`, `"ready"`, `"placed"`, `"delivered"` and `"low power"`.
There's more to dig than ore: see "Resources and stores", below.

Kinds of unit are plain data, so a game can keep them in a file:

```python
from hearthglyph.engine.rts import KINDS, Field, kinds_from_data, kinds_to_data

data = kinds_to_data(KINDS)                    # a list of dicts, only what isn't a default
data.append({"name": "hut", "glyph": "H", "speed": 0, "size": [2, 2], "cost": 150,
             "builds": ["soldier"], "power": -5})
kinds = kinds_from_data(data)                  # checks what they need and build exists
field = Field(["#" * 12] + ["#" + "." * 10 + "#" for _ in range(6)] + ["#" * 12], kinds=kinds)
field.money[1] = 500
hut = field.add("hut", 1, 2, 2)
assert field.produce(hut, "soldier") == "" and field.money[1] == 400
```

`load_kinds(path)` and `save_kinds(path, kinds)` read and write such a list as JSON.

The lab's sidebar shows your money and power, the minimap, and what the chosen building (or
your yard) makes, with the cost, how far along, or why not: click to make one, right-click for
one fewer. A building made shows as ready; click it, then the ground (green where it can go,
red where it can't). `b` goes through your buildings that make things, and `[`, `]`, enter and
backspace do the list from the keyboard.

### Resources and stores

What harvesters dig is a `Resource`, and `RESOURCES` holds hearthglyph's: **ore** (`*` on the
map), brought in as money; **gold** (`$`), rarer veins brought in as money at three times the
worth; and **crystal** (`&`), kept as crystal. A kind of ground `yields` a resource; there's
`amount` of it in each tile to begin with; `into` names the store it fills (`MONEY`, or its own
name if "") and `worth` how much of the store each unit dug makes.

A side's stores are `field.money[team]` and `field.stock[team]` for the rest; `field.stores(team)`
gives them all (money first), `field.held(team, store)` one, and `field.give(team, store, n)`
adds (or takes). A kind's `cost` is money; its `costs` take from the other stores
(`UnitKind(..., costs={"crystal": 100})`), `kind.price` gives the lot, and `produce`, `cancel`
and `why_not` ("needs 100 more crystal") go by all of it. In `KINDS`, the factory's **lancer**
costs 400 money and 100 crystal.

A harvester digs whatever its kind `digs` (anything, if it names nothing), and a refinery takes
what its `digs` names (anything, if nothing). Given `harvest` with no place, a harvester goes for
whatever fills money first; given a place (`at`), it digs what's there, bringing back any part
load of something else first, and keeps to that resource when the tile runs out. `field.yields(x,
y)` says what a tile has left to dig, and `"delivered"` says the `resource`, the `store` and the
`amount`. In the strategy lab, a right-click with harvesters chosen on gold or crystal sends them
to dig it; the sidebar shows crystal beside your money, and each kind's price in full.

`Field(..., resources=...)` plays with resources of your own, and the rules file keeps them
(`rules_to_data(..., resources=...)`, `save_rules`, `resources_from_data`); the unit editor has a
list for them, and its units have **also costs** (typed `crystal 100, spice 20`) and **digs**.

### Fighting

Every kind has a `weapon` and an `armour`, and a hit does `damage` scaled by
`VERSUS[weapon][armour]` (at least 1, unless the share is 0); `field.harm(unit, damage, weapon)`
works it out, and `field.versus` can be set to a table of your own.

| weapon | none | light | heavy | building |
|---|---|---|---|---|
| `blade` (soldiers, scouts) | 1 | 0.8 | 0.35 | 0.4 |
| `arrow` (rangers) | 1 | 0.7 | 0.25 | 0.15 |
| `shell` (tanks) | 0.5 | 0.9 | 1 | 1.2 |
| `bolt` (turrets) | 1 | 1 | 0.6 | 0.5 |

So soldiers die to tanks, tanks shrug off arrows, and shells knock buildings down. A kind with
a `shot_speed` fires shots (`field.shots`, each a `Shot`) that fly at that speed and follow
their target, landing when they reach it (on nothing, if it's died meanwhile); with `splash`,
enemies within that many tiles of where it lands take half its damage. Reach is measured to a
unit's middle, or to the nearest edge of a building.

A building with `damage` is a turret: it shoots the nearest enemy in reach, units first, and
falls quiet while its side is low on power. In `KINDS` the yard builds turrets once there's a
barracks. Events: `"shot"` when one's fired, then `"hit"` (with the damage that got through)
when it lands.

The lab draws shots as they fly: arrows `·`, shells `●`, bolts `•`.

Weapons and armours are names, so a game can have its own: give the field a table with them,
`Field(rows, kinds=kinds, versus=versus)`. `check_versus(versus, kinds)` makes sure every weapon
says what it does to every armour (a share of 0 or more) and that every kind's weapon and
armour are in it. A side's kinds and its table can live in one file:

```python
from hearthglyph.engine.rts import KINDS, VERSUS, Field, UnitKind, rules_from_data, rules_to_data

versus = {w: {**row, "magic": 0.5} for w, row in VERSUS.items()}       # a new armour for every weapon
versus["flame"] = {"none": 1.5, "light": 1.2, "heavy": 0.5, "building": 0.8, "magic": 0.1}
kinds = {**KINDS, "pyro": UnitKind("pyro", "p", weapon="flame", reach=2.0, damage=10),
         "wizard": UnitKind("wizard", "w", armour="magic")}
data = rules_to_data(kinds, versus)                 # {"versus": ..., "kinds": [...]}
kinds, versus = rules_from_data(data)
field = Field(["#" * 10] + ["#" + "." * 8 + "#" for _ in range(4)] + ["#" * 10], kinds=kinds, versus=versus)
assert field.harm(field.add("wizard", 2, 3, 3), 10, "flame") == 1
```

`save_rules(path, kinds, versus)` and `load_rules(path)` write and read such a file;
`load_kinds` takes the kinds from either kind of file.

### Words, colours and ranks

A kind can say what it is: `title` (its name to show; `label` gives the title, or the name with
a capital), `about` (a sentence or two) and `role`, one of `ROLES` (infantry, vehicle, harvester,
structure, defence). `ABOUT` says in words what each weapon and armour is;
`rules_to_data(kinds, versus, about)` keeps such words in the rules file, and
`about_from_data(data)` reads them back. `TEAM_COLOURS` gives each side a main, a dark and a
light colour, for a game to draw with.

Units that finish enemies off rise in rank (`RANKS`): a veteran after 3, elite after 7.
`unit.kills`, `unit.rank` (0 to 2) and `unit.rank_name` say where one stands; each rank adds a
fifth to its damage (`unit.damage`, `RANK_DAMAGE`), elite units slowly heal (`ELITE_HEAL` a
second), and `on_event` hears `"promoted"`. Buildings don't rise.

The lab shows a veteran with `'` and an elite with `"` beside it, says a chosen unit's rank, how
many it's beaten and what it is; `z` lets the computer play your side too, with the fog off, to
watch the two of them.

### The computer's side

`hearthglyph.engine.commander` has `Commander(field, team, level)`, which plays one side. It
plays by the same rules as you, through the same calls (`produce`, `place`, `command`): it sees
only what its units see and pays for everything. Call `update(dt)` along with `field.step(dt)`;
every `Level.think` seconds it:

- **builds** down its `order` (`BUILD_ORDER`: a plant, a barracks, a refinery and so on; a plant
  first whenever power's low), placing each building near its base with a tile of room all round
  so units can still get about, and turrets out towards the other side;
- **earns**: keeps its harvesters digging, and makes more (so many for each refinery) when it can;
- **musters**: has its barracks and factory make units from its `mix`, out of what's left once
  it's put money by for the next building or harvester, and sends them to a gathering point out
  from its base;
- **scouts** with its quickest idle unit, towards ground it hasn't seen nearest where it guesses
  your base is (across the map from its own), and again now and then;
- **attacks**: once its army at home is as big as the next wave (and, the first time, after a
  wait), it sends it at the nearest of your buildings it knows of, or its guess, and makes the
  next wave bigger;
- **defends**: turns everyone at home on enemies who come within `DANGER` tiles of its buildings.

```python
from hearthglyph.engine.commander import Commander
from hearthglyph.engine.rts import skirmish

field = skirmish()
strong, gentle = Commander(field, 1, level=5), Commander(field, 2, level=1)
for _ in range(30 * 60):                          # a minute
    field.step(1 / 30)
    strong.update(1 / 30)
    gentle.update(1 / 30)
assert strong.log                                  # what it decided, with the time
```

`LEVELS` 1 to 5 set how often it thinks, when it first attacks, how big its waves are and how
fast they grow, how many harvesters it keeps, what it holds back and how far down its build
order it goes; a `Level` of your own does the same. It doesn't cheat at any level. On the sample
map, level 5 knocks down level 1's last building in about eight minutes from either side.

`commander.waves` counts the attacks it's sent, `known` the enemy buildings it's seen,
`target()` what it means to attack next and `log` what it's decided.

The strategy lab gives the computer the other side at level 2; `l` changes the level (0 for none).
It tells you when a wave is coming, and when one side's lost its last building.

### Kinds of ground

Each kind of ground is a `Terrain`, and `TERRAINS` holds hearthglyph's, keyed by the character
that stands for it in a map:

| key | ground | | key | ground |
|---|---|---|---|---|
| `.` | grass | | `"` | swamp: twice as slow, no building |
| `,` | dirt: a little slower | | `%` | lava: burns 12 a second |
| `=` | road | | `^` | volcanic rock: impassable, hides |
| `#` | rock: impassable, hides | | `:` | ash: a little slower |
| `~` | deep water: impassable | | `'` | snow: slower |
| `-` | shallows: slow, wadeable | | `_` | ice: quicker, no building |
| `T` | woods: impassable, hides | | `;` | sand: a little slower |
| `*` | ore: no building | | `\|` | cliff: impassable, but seen over |
| `$` | gold: no building | | `&` | crystal: no building |

A `Terrain(key, name, walk, slow, build, sight, harm, liquid, look, about)` says whether units
can walk on it, how many times as long it takes to cross (`slow`), whether buildings can stand on
it, whether it blocks sight, how much it burns a unit standing on it each second (`harm`; no
armour helps, and `on_event` hears `"burned"`), whether it's a liquid (`"water"`, which ships
will sail; `"lava"`; `"mud"`), what resource it `yields`, and its `look`: two characters, a colour and a ground colour.
Paths keep off ground that burns unless there's no other way (`cost`).

`Field(rows, terrain=...)` plays on kinds of ground of your own; `field.ground(x, y)` says
what's on a tile. They go in the rules file with the rest: `rules_to_data(..., terrain=...)` and
`save_rules(..., terrain=...)` keep them, `terrain_from_data(data)` reads them back (`TERRAINS`
if the file doesn't say). One kind at least must be impassable, for a map's edge. `WALLS`,
`OPAQUE`, `SLOW` and `TILES` say the same of hearthglyph's own, as before.

The unit editor has a list, **ground**, for all of it, with a swatch of each; the map
editor's palette comes from the rules file it's given.

### Up close: sprites and effects

In the strategy lab, `=` comes in closer and `-` goes back out (`ZOOMS`: 1 to 4). At 2× a tile is
4 cells across and 2 down, 8×4 quadrant pixels; at 3× 12×6; at 4× 16×8; and there every unit
is a pixel sprite in plated energy armour, grey plates with its side's colour as trim, a
glowing visor and energy cells, and a shadow on the ground; and every building has a drawing of
its own (below). Clicks, boxes, orders and placing work the
same at any zoom.

`hearthglyph.bench.rtslooks` holds the looks. A `Look` is a shape (`SHAPES`: soldier, archer,
runner, tank, skimmer, digger, boat, hover, building, tower) and its colours (`armour`, `glow`,
`flash`, `edge`, `trim`). Each shape is drawn by hand in `ART` at 16×8 from three sides, east,
north and south (west is east turned round), with letters for the outline, the plates in light
and shadow, the side's colour, the glow, the gun and the treads; `FLASH` says where its muzzle
flash goes. `side(facing)` says which drawing a unit shows (going diagonally, it's seen from the
side). `drawn` makes a state's frame from the drawing (`move` strides the legs, runs the treads
or skirts, fires the thrusters or leaves a wake; `attack` puts the flash on; a shadow goes
under), and the smaller sizes are shrunk from it keeping the telling details first (`KEEP`:
flashes, glows and the side's colour before the plates). `sprite(look, state, frame, facing,
size, team_colour, dying)` gives the colours in one of `STATES` (`idle`, `move`, `attack`, and
`die`, sinking and going dark over `DIE_SECONDS`). `LOOKS` gives hearthglyph's own units theirs
and `look_for(kind)` works one out for any other kind from what it is. `building_sprite` draws a
building over its tiles (see "Buildings up close"). A `Layer` gathers a frame's sprites and puts them on the screen
together, so two sharing a cell share it properly; a `SHADOW` pixel darkens the ground under it
and never covers what's drawn.

Shots have a look too (`SHOT_LOOKS`: rifle rounds a cyan streak, shells fat and glowing with a
smoky tail, bolts white-hot with a long blue trail; `shot_pixels`), and `Effects` plays the
particles of a fight at every zoom: a cyan flash where a shot leaves (orange for a shell), sparks
or a burst of debris where it lands, debris and smoke where a machine or building dies, dust for
a soldier, and a ring where a superweapon strikes.

#### Buildings up close

Each building is drawn by hand in `BUILDING_ART`, at 16×8 quadrant pixels a tile, so a 3×2
factory is 48×16, in the letters of `ART` and four of its own (`Y` hazard yellow, `R` a red lamp,
`U` water and `u` its foam):

- the yard is a command post under a glowing dome, with a radar mast, a vent and wide doors;
- the plant is a glowing sphere held in struts over a base, with a cooling stack each side;
- the refinery is a hall with an intake for harvesters, two tall tanks and the pipes between;
- the barracks is a hall behind a fenced yard, with the side's flag flying;
- the factory has a saw-tooth roof over a bay with a robot arm at work;
- the armory is a low bunker with racks of rounds and a red lamp over its door;
- the shipyard is a shed and a slipway, a hull half built under a yellow gantry crane, on water;
- the storm spire tapers up through glowing coils to its orb;
- the turret is a stepped tower with a twin-barrelled gun head, turned round to fire west;
- in tower defence, the workshop, the watchtower on its legs, the squat cannon and the
  boltcaster with its charged coil.

`building_sprite(name, size, tiles, team_colour, chosen, turret, hurt, frame, facing)` gives the
colours: the drawing worked out at the zoom's size, or stretched over other tiles if a kind from
the rules file is made bigger. A kind with no drawing of its own looks a turret if it has a gun,
or else a plain block of plates and windows. Chosen, its plates are lit. Hurt past half its
health it's grimed over and scorched; past three quarters it burns, the flames flickering and
smoke going up, though its lights and colours stay on.

The tank is drawn as a siege tank, a long barrel over road wheels, and the harvester as a glass
tank full of ore on treads with a drill out in front.

### Medics, snipers, rocketeers, hackers and carriers

Some kinds do more than shoot:

- a kind with `heal` (the **medic**: 3 health a second) heals the most hurt of its side's
  soldiers within its reach, and, with no orders, goes to one it can see; it never heals machines
  or buildings (`field.can_heal(unit)`), and `unit.healing` says who it's healing;
- a kind with `hacks` (the **hacker**) sent to `attack` a machine (a vehicle, ship, harvester or
  turret: `field.can_hack(unit)`), or idle beside one, works on it for `HACK_TIME` (3 seconds)
  and then takes it over for `hacks` seconds (45 for the hacker): it fights for your side until
  it goes back (`"hacked"`, `"released"`; `unit.taken_until`). Taken back by its own side, it's
  theirs for good again. `field.take_over(unit, team, seconds)` does it directly;
- a kind with `holds` (the **APC**: six) carries soldiers. The `board` order sends them to it
  and in (`field.can_board`, `field.board`); while aboard they're off the field, in
  `carrier.cargo`. `unload` (with a place: go there first) or `field.unload(carrier)` lets them
  out round it; if the carrier's destroyed they scramble out with half their health.

Two weapons go with them: the sniper's **rail** (deadly to the unarmoured, little use against
plate or walls) and the rocketeer's **rocket** (for tanks and buildings, wasted on soldiers).
The **sniper**, **rocketeer** and **hacker** need an **armory**, which the yard builds once
there's a barracks; the factory makes the **APC** and the **buggy**, quick and light, with a
radar dish that sees 13 tiles. The computer builds an armory late in its build order and puts
rocketeers in its mix.

In the strategy lab, a right-click on one of your APCs with soldiers chosen puts them aboard, and
`d` lets out everyone in the chosen APCs; a right-click on an enemy machine with a hacker chosen
sends it to take it over. Medics glow green over who they heal and hackers spark over what
they're working on.

### The sounds of battle

`hearthglyph.bench.rtssounds` gives a strategy game its sounds, all made by the synth
(`hearthglyph.term.sound`), so there are no sound files. `RTS_SOUNDS` holds each one as plain
data, a `Sound` or a `Tune`:

- `fire.<weapon>` for each weapon firing: the energy rifle's crack (`arrow`), the tank gun's
  boom (`shell`), a zap (`bolt`), a swish (`blade`), the rail rifle's ringing crack (`rail`) and
  a rocket's whoosh (`rocket`);
- `hit.<armour>` for what a shot lands on: a thwack on a soldier, a rattle on light plate, a
  clang on heavy plate, a thud on a building;
- `die.soldier`, `die.vehicle`, `die.ship` (a blast and a splash) and `die.building` (a long,
  low explosion);
- the clicks of `choose`, `ack.move` and `ack.attack` when orders are taken, `cant` when they
  can't be, and `place` as a building goes down;
- `made` and `built` (short chimes), `deliver` (money in), `promote`, `heal`, `hack`, `board`,
  `charged`, and `strike`, a superweapon's thunder, heard all over the field;
- warnings: `warn.attack` (under attack off the screen), `warn.power`, `warn.charged` (theirs is
  ready), `warn.wave` (a wave coming), `warn.through` (one got past, in tower defence), and
  `won` and `lost`.

`sound_for(name, data, team)` says which sound a field's event makes for a side: a shot fires
the shooter's weapon, a hit sounds on the armour hit, a death by what died; a side only hears
its own units made, its own money in and its own power going down. A weapon or armour of your
own sounds like the rifle or light plate (`STAND_IN`) until `fire.<name>` or `hit.<name>` is
added.

A `Soundboard(player, field, team)` hears the events (`hear(name, data)`, or as the field's
`on_event`), and `flush(view)`, once a frame with the tiles on the screen, plays them: the most
important first (`PRIORITY`: warnings, then a superweapon, deaths, the screen's own clicks, and
hits before shots), no more than `per_frame` at once or `per_second` in a second, and never the
same sound again inside `gap`. A battle of a hundred guns is a few sounds a frame, not a hundred.
How loud each is goes by how far it is from what's on the screen (`level`): full on it, quieter
just off it, softer further, nothing far away; and it comes from the left or right as it is on
the screen. Nothing is heard from the fog, and the small sounds (`ON_SCREEN`: money in, healing,
boarding) only from the screen. When one of yours is hit off the screen, `warn.attack` sounds,
and no warning comes again inside `WARNING_GAP` seconds. `ui(name)` plays one of the screen's
own, and `played` keeps what played, for tests.

A medic starting on a new soldier is the field's `"healing"` event.

The strategy lab, missions and tower defence play these through the games' sound player at the
effects volume; `n` turns them off and on.

### Superweapons

A building with a `charge` is a superweapon: it charges for that many seconds (half as fast on
low power; `unit.charged` says how far it's got, and `on_event` hears `"charged"` when it's
done), then `field.strike(unit, at)` hits everything within its `blast` of anywhere on the map,
yours as well, for its `damage` through each one's armour (`"strike"`), and it starts again.
`field.ready_to_strike(unit)` says whether it can. It doesn't shoot like a turret.

In `KINDS`, the yard builds a **storm spire** (`Z`, needs a factory): 2000 money and 200
crystal, uses 60 power, and every three minutes strikes for 300 with shells within 3½ tiles.
The computer, at the top levels, puts one up once its build order's done and it has money to
spare, and fires it at the thickest of your buildings and units it knows of, where it won't
hurt its own. In the strategy lab, choose your spire and press `u`, then click where; you're
warned when theirs is charged, and shown where it strikes.

### Ships and water

A kind `moves` one of three ways (`MOVES`): `"land"` (the ground units walk on), `"water"` (a
ship: ground whose `liquid` is water, deep water and shallows), or `"both"` (amphibious). Each
way has its own grid for paths (`field.grid_for(moves)`), and `field.walkable(x, y, moves)` says
where one can be; flow fields, formations and the places a group stands go by it too, so a
mixed group sent somewhere splits up by how it gets about. Nothing ever moves onto ground it
can't be on: a ship sent inland stops at the nearest water, a soldier sent out to sea at the
shore.

A building with `shore` must stand by water (`field.on_shore(x, y, size)`; `can_place` says "it
must stand by water"), and ships it makes come out on the water beside it. In `KINDS`, the yard
builds a **shipyard** (`D`, needs a refinery), which launches the **gunboat** (`g`: sails, shells
the shore from five tiles out) and the **hover** (`v`: quick, light, over land and water alike).

On a map, ships start on water, and sides that can only reach each other by water are fine as
long as the rules have something that sails (or skims); a shore building not by water is a
problem.

### Maps of your own

A `BattleMap` is a map to fight on as data: its `rows` of tiles, the `things` each side starts
with (each a `Placed(kind, team, x, y, rally)`: a unit's tile, or a building's top left, and where
a building sends what it makes), each side's `money`, and a `title` and `about`. `field(kinds,
versus, seed, fog=...)` makes a field from it, putting everything down in order; a refinery's
harvester comes with it, as when one's built. `SKIRMISH_MAP` is the sample map, and `skirmish()`
is `SKIRMISH_MAP.field()`.

```python
from hearthglyph.engine.rts import BattleMap, Placed, load_map, save_map

rows = ["############",
        "#..........#",
        "#...*..*...#",
        "#..........#",
        "############"]
battle = BattleMap(rows, [Placed("plant", 1, 1, 1), Placed("soldier", 1, 3, 3)], {1: 500}, "A field")
fair = battle.mirrored()                          # side 1's start copied for side 2
assert fair.problems() == []
field = fair.field()
assert field.money == {1: 500, 2: 500}
```

`problems(kinds, terrain)` says in words what would spoil a game: ground or things the rules
don't know, things off the map, on ground they can't stand on (or, for buildings, build on), or
on top of each other; fewer than two sides; a side with no
buildings; sides that can't reach each other on foot; no ore.

`mirrored(how=...)` makes a map fair by copying part of it, flipped, over the rest (`MIRRORS`
says each in words): `"west"` (the west half onto the east, the default), `"east"`, `"north"`
(onto the south), `"south"`, `"turn"` (the west half turned half round onto the east, so a base
in the north-west faces one in the south-east), or `"corners"` (the north-west quarter onto all
four, for four sides). One side's things and money are copied for the other, whose own are
dropped; for corners, for each of the other three sides, clockwise from the north-east. Which
side is copied is `copied_side(how)`, the one with most in the part kept, unless you give
`team` (and `other`).
`at(x, y)` says what stands on a tile. `to_data` and `BattleMap.from_data`, `save_map` and
`load_map` keep one in a JSON file.

### The skirmish map editor

`hearthglyph rtsmap [map.json [rules.json]]` paints a map and sets out each side's start; without
a map it starts from a copy of the sample, and a rules file gives it your own kinds to put down.
It has two modes (`tab`):

- **ground**: a kind of ground's key chooses it (the sidebar lists every one, with what it
  does), or `[` and `]` go through them; a click, a drag or enter paints it (`b` for a 3 or 5
  wide brush, `f` to fill the patch under the cursor), and a right-click picks up the ground
  there. Ground whose key is one of the editor's own (a letter it uses) is chosen with `[` `]`;
- **things**: `k` and `K` choose the kind, `t` the side; a click or enter puts one down (green
  where it fits, red where it doesn't), a right-click or `x` takes it away, `r` on a building
  then a place sets its rally point, and `l` gives what's under the cursor a tag for a mission.

Arrows move the cursor (shift for five), `>` and `<` change the side's money, `m` then `w`, `e`,
`n`, `s`, `t` or `c` makes the map fair that way (the sidebar lists them; esc thinks better of
it), `n` and `a` give it a name and a description, ctrl+z undoes and ctrl+s saves. The sidebar
lists the map's problems as you go; once there are none, `g` plays it in the strategy lab
against the computer, and `q` comes back.

### Missions

`hearthglyph.engine.mission` makes a game of a map: a `Mission` has a `title`, a `battle` (a
`BattleMap`), a `briefing` to read first, the `player`'s side, the sides the `computer` plays
(side → level, 0 for its units only), `objectives`, `triggers`, and, if it likes, its own
`rules` (a rules file's data: kinds, weapons, ground, resources). Things on its map can carry a
`tag` (`Placed(..., tag="their-yard")`; `l` in the map editor) for objectives and triggers to
name.

An `Objective(id, kind, text, ...)` is one of:

| kind | done when | with |
|---|---|---|
| `destroy` | everything tagged is gone, or every building of a side | `tag`, or `team` (and `what`) |
| `protect` | (fails when what's tagged is lost) | `tag` |
| `survive` | so many seconds have gone | `amount` |
| `reach` | one of the side's units is within the area | `area=(x, y, radius)`, `team`, `what` |
| `gather` | the side holds that much of a store | `what` (a store), `amount` |
| `build` | the side has that many of a kind | `what`, `amount` |
| `hold` | (fails when `amount` enemies have got within the area) | `area`, `amount` |

One can be `optional` (not needed to win) or `hidden` (not shown, nor needed, until a trigger
reveals it). The mission's won when every needed objective is done (what's protected only has to
last till then); it's lost when a needed one fails, or the player has nothing left.

A `Trigger(when, then)` fires once when everything in `when` holds: `time` (seconds gone),
`every` (so many seconds, over and over), `enters` (`{"area": [x, y, r], "team": 1, "kind":
...}`), `destroyed` (a tag gone), `done` or `failed` (an objective), `fewer` (`{"team": 2,
"than": 5, "kind": ...}`). Then it does each of `then`, in order: `say` (words for the player),
`spawn` (`{"kind", "team", "at": [x, y], "count", "tag", "attack": [x, y]}`, or `"move"`; with
`"gap"`, one at a time, so many seconds apart, each sent on by itself), `give`
(`{"team", "store", "amount"}`), `reveal`, `complete` or `fail` (an objective), `level`
(`{"team", "level"}`), `win` or `lose` (words).

```python
from hearthglyph.engine.mission import Mission, MissionRun, Objective, Trigger
from hearthglyph.engine.rts import BattleMap, Placed

rows = ["#" * 20] + ["#" + "." * 18 + "#" for _ in range(4)] + ["#" * 20]
rows[2] = "#.*" + "." * 16 + "#"
battle = BattleMap(rows, [Placed("plant", 1, 1, 1), Placed("soldier", 1, 4, 2, tag="hero"),
                          Placed("plant", 2, 16, 1, tag="theirs")])
mission = Mission("Get across", battle,
                  [Objective("go", "reach", "Get the hero to the east", area=(14, 2, 2)),
                   Objective("keep", "protect", "Keep the hero alive", tag="hero")],
                  [Trigger({"time": 1}, [{"say": "Go east!"}])], "A short walk.")
run = MissionRun(mission, on_say=print)
hero = next(u for u in run.field.units if u.tag == "hero")
run.field.command([hero], "move", at=(14.5, 2.5))
while not run.result:
    run.step(1 / 30)
assert run.result == "won"
```

A mission can also pay a `bounty` (a share of what each beaten enemy cost, in money), let the
player build `anywhere` rather than only near their buildings, forbid building on some ground
(`no_build="="`: the road; `field.no_build` holds the tiles), and turn `fog` off.

`MissionRun(mission, seed, on_event, on_say)` plays one: `step(dt)` moves the field and the
computer's sides on and looks at the triggers and objectives four times a second; `result` is
`"won"` or `"lost"` (and `why`), `said` what's been said, `objectives()` the ones shown with how
each stands. `Mission.to_data`, `from_data`, `save_mission` and `load_mission` keep one in a
JSON file.

`hearthglyph mission [mission.json]` plays one in the strategy lab (`RtsScene(mission=...)`):
the briefing first, paused (`i` shows it again), the objectives at the foot of the sidebar, and
what triggers say along the bottom. Without a file it plays `sample_mission()`, "Hold the
crossing": knock down their yard while keeping yours, with a raid at 1:40, crystal to find in
the north and a tank column for bringing it in. `save_mission("crossing.json",
sample_mission())` gives a file to start your own from.

The same scene plays a game's battles. `RtsScene(make=lambda: battle.field(), level=3, team=2,
lab=False, on_over=fn, back=fn, sounds=player)` is a skirmish on a `BattleMap`: `team` is your side,
`level` the computer's on the other, `lab=False` turns off the lab's own tools (free soldiers,
watching, fog and level keys), and `on_over(result, seconds)` is told once when it's won or lost,
to keep records. Ember Front (`hearthglyph front`) is a campaign of missions and skirmishes built
this way.

### Tower defence

Tower defence is a mission: enemies trickle down a road (`spawn` with a `gap` and a `move` to
the gate), and a `hold` objective counts those that get within the gate's area, taking them off
the field; it fails when too many have. Towers are buildings with guns, built anywhere off the
road (`anywhere`, `no_build`), paid for by a `bounty` and what triggers `give`. `run.note(o)`
says how a hold's going (`"3/10 through"`), and `on_event` hears `"through"`.

`hearthglyph defence` plays `sample_defence()`, "The long road": a road that winds three times
through rock to your gate, six waves (soldiers, scouts, rangers, lancers, tanks, hovercraft), and
ten may get through. Each wave pays 250 and each kill a quarter of what it cost. Its rules
(`defence_rules()`) are hearthglyph's own kinds plus `TOWERS`: a **workshop** that builds towers
in seconds, the cheap **watchtower** (arrows), the **cannon** (shells that splash) and the
long-reaching **boltcaster**.

### The unit editor

`hearthglyph unitedit [rules.json]` edits a whole rules file: without one it starts from
hearthglyph's own, and ctrl+s saves (asking where if it has nowhere yet). `tab` goes through six
lists:

- **units**: what it's called and what it is, health, reach, damage and how often, sight, weapon
  and armour, shot speed and splash, speed, what a harvester carries and digs, how it gets about
  (land, water or both), cost and other costs, build time and what it needs;
- **buildings**: the same words, health, armour, cost and needs, then size, power (made, or used
  if below 0), what it makes, whether harvesters bring ore to it and what comes free with it,
  whether it stands by water, a turret's gun, and a superweapon's charge time and blast;
- **weapons**: each one's share of damage against every armour, and what it is;
- **armours**: what each is. A new one starts at full damage from every weapon; removing one takes
  it out of every weapon's row;
- **ground**: each kind of ground (see "Kinds of ground"), with a swatch of how it looks; a new
  one gets a key nothing else has;
- **resources**: each resource (see "Resources and stores"), with where it's found and what needs
  it. A cost from a store no resource fills is refused.

`n` copies the chosen one and `x` removes it. Renaming a kind changes it everywhere it's needed
or made, and renaming a weapon or armour changes every kind that carries it. A change that would
break the rules (a name taken twice, a unit with no speed, something needed that doesn't exist)
is refused with a note, and ctrl+z undoes.

On the right, a unit shows who beats whom: for every other unit, how long one of it takes to beat
one of them standing still, and how long the other way (green where it wins). A building shows
its place in the tech tree: what makes it, what it needs, what it makes and what it lets you
make. A weapon shows a bar for each armour and who carries it; an armour, what each weapon does to
it and who wears it.

`g` tries the chosen unit in the strategy lab: four of yours against four of another kind on a
small open field (shallows, if either sails), both sides attack-moving (`v` chooses the other
kind first); `q` comes back.
`UnitEditor(path, back=...)` can be opened from a game of your own, and so can
`RtsScene(make, level=0, back=..., title=...)`.

## Grid tactics

`hearthglyph.engine.tactics` is turn-based tactics on a grid of tiles with height, in the manner
of Fire Emblem and Final Fantasy Tactics. `hearthglyph tactics` is the lab to play it in.

A `Board` is rows of ground (`GROUNDS`) and, if you like, rows of heights `0` to `9`:

| | ground | move cost | cover | armour | |
|---|---|---|---|---|---|
| `.` | grass | 1 | | | |
| `,` `=` | road, bridge | 1 | | | |
| `T` | forest | 2 | 20 | 1 | a cavalier pays 1 more |
| `^` | hill | 2 | 10 | 1 | |
| `"` | marsh | 3 | −10 | | |
| `_` | sand | 2 | −5 | | |
| `F` | fort | 1 | 20 | 2 | heals a fifth of its health each turn |
| `~` | water | | | | only fliers |
| `#` | rock | | | | nothing |

Cover comes off the chance to hit whoever stands there, armour off the damage they take.

A `Job` is what a unit is: health, attack, defence, magic, resistance, speed, skill, move, jump
(the most height it can climb or drop in one step), its weapon, its reach (nearest and furthest
tile), and how its stats grow. `JOBS` has nine: the knight (heavy, slow, poor at climbing), the
soldier and fighter (lance and axe), the swordsman (quick, often strikes twice), the archer (two
or three tiles), the mage (fire at one or two, against resistance), the cleric (heals, can't
fight), the thief (quick, climbs anything, deadly from behind), the cavalier (fast on the flat)
and the flier (over water and cliffs, brought down by arrows).

```python
from hearthglyph.engine.tactics import Battle, Board, Unit

board = Board(["..T...", "..~...", "......"], ["000300", "000000", "000000"])
battle = Battle(board, [Unit("knight", 1, 0, 0, leader=True), Unit("fighter", 2, 5, 2, "w")], goal="leader")
knight, fighter = battle.units
battle.reach(knight)               # every tile it can end its move on, and what it costs
battle.move(knight, (1, 0))
battle.forecast(knight, fighter)   # damage, hit, crit, times, side, height, and the answer
battle.end_phase()                 # side 2's phase; battle.play_ai() plays it for the computer
```

The sides take turns by phases: in a side's phase each of its units may move once and act once
(attack, heal or wait), and the phase ends when `end_phase` is called. A unit can pass its
friends but not stop on them, and can't pass its enemies.

What a strike does (`forecast`, then `attack`) depends on:

- **height**: from higher it hits harder (a tenth more for each level, up to three tenths), from
  lower softer; bows and tomes reach a tile further from two or more higher, and a blow can't
  reach up or down further than the striker could jump;
- **facing**: each unit faces a way, the way it last went or struck; a blow from the side hits a
  quarter harder and surer, from behind half harder, surer still, more often critical, and isn't
  answered; whoever's struck turns to face whoever struck them, so getting behind takes doing;
- **ground**: cover and armour, as above;
- **weapons**: swords beat axes, axes beat lances, lances beat swords (`TRIANGLE`: more damage and
  surer for the winner); bows hit fliers twice as hard; magic goes against resistance;
- **answers and speed**: a unit struck from the front or side strikes back if it can reach; one
  four or more faster than the other strikes twice.

Units gain experience (more for a kill) and go up a level each hundred, each stat growing by its
job's chance. `outcome()` is `"won"` or `"lost"` for the player's side: by routing the other side
(`goal="rout"`), or by beating their leader (`goal="leader"`, where losing yours loses).

`plan(unit)` is the computer's choice for a unit: it weighs every tile the unit could reach and
everyone it could strike from there (the damage it would likely do, a kill, striking from the
side or behind, the answer it would take, cover and height), or else closes in on the nearest
foe; healers look after the most hurt. `play(unit)` carries it out, and `play_ai()` plays a whole
phase.

A battle is data as a `TacticsMap` (rows, heights, placed units with their facing, name and
leader, the goal, and its own jobs if it has any): `save_tactics` and `load_tactics` keep it as
JSON, and `hearthglyph tactics battle.json` plays one. Two things in it are only for the eyes:
`factions` dresses each side as a faction (`{1: "white", 2: "black"}`), and a placed unit's
`look` picks a special sprite in its faction (`"hero"`); neither changes a strike. `SAMPLE` is a
ford held by raiders, with archers on a hill: the white knights led by their hero, Hale, against
the black knights, with their own hero, Mordane, among them.

### The tactics lab

`hearthglyph tactics` plays a battle up close: the board is an isometric map
(`hearthglyph.term.iso`), so hills and ledges stand up as they are, with trees in the forest and
the water rippling. Each unit is a pixel sprite of its job in its side's colours, seen from the
front or the back and turned the way it faces, with a health bar over it and a gold mark over a
leader; one that has acted this phase is greyed. `t` and `T` turn the map a quarter either way
and `+` and `-` zoom; the camera follows the cursor, and the arrows move along the board's edges
as you see them (up goes up and to the right), so they stay the same whichever way it's turned.
`v` switches to the view from above: each tile four cells across and two down, in its ground's
colour, lighter the higher it stands, with its height in its corner; each unit its job's letter
with an arrow for its facing, and a star on a leader.

The arrows move the cursor (or click a tile); `enter` on one of your units shows where it can go in
blue and whom it could strike from there in red; `enter` on a tile moves it there; then `a`
attacks, `h` heals or `w` waits. Choosing a target goes through who's in reach, with the forecast
in the side panel (damage, hit, critical, how many times, from which side, and the answer); then
the arrows choose which way it faces. `esc` goes back a step, and takes a move back until the unit
acts. `n` finds the next of your units still to act, `e` ends your phase, and the computer plays
the other side a unit at a time.

A game plays its battles in the same scene: `TacticsScene(battle, back=fn, on_over=fn,
prepare=fn, again=False)`. `on_over(result, turns)` is told once when it's won or lost,
`prepare(battle)` runs each time the battle starts, before the first phase (a campaign gives its
units their levels there), and `again=False` turns off `r`, so a won battle can't be fought twice
for twice the experience. Ember Banners (`hearthglyph banners`) is a campaign built this way: its
`Campaign` keeps the next battle, each unit's level, experience and gains, and who has fallen.

The looks are in `hearthglyph.bench.tactics_looks`, for a game of your own: `SPRITES` holds a
front and a back for each job (nine pixels across, fourteen down, `T` and `t` for the side's
colour), `sprite_for(job, facing)` picks one for a facing on screen, `palette_for(colour)` fills
in a side's colour, `iso_map(board)` turns a `Board` into an `IsoMap`, `trees(board, map)` puts a
tree in each forest, and `Figure` is a unit standing on the map, ready for `IsoMap.draw`.

The factions are in `hearthglyph.bench.tactics_factions`. `FACTIONS["white"]` and
`FACTIONS["black"]` each have a palette and a front and a back for every job, twelve pixels
across and eighteen down (sixteen across on horseback or wings), built from parts: a great helm
with a plume, a horned or winged helm, a hood or a cowl; plate, a robe or leather; a cloak; a
sword, greatsword, spear, halberd, axe, bow, staff, fire or daggers; a kite, round or tower shield;
a horse. The white knights are bright steel with blue plumes and gold trim, their healers in
cream; the black knights are dark iron with red plumes and red-lined cloaks, their scouts hooded.
Each has a `"hero"` look: the white knight in gold with a blue cape and a cross on his shield,
and the black knight, his match, in gilded dark iron with a visor that glows violet. The white
knights also have winged riders as looks: `"pegasus"`, `"griffon"` (an eagle's head and talons,
a lion's back) and `"sentinel"` (an archer on a great hawk). A unit a tile tall drawn smaller
than its art goes through `shrink`, which keeps the commonest colour of each block, so plumes
and visors last. In the lab, `f` swaps between the factions and the plain sprites in the sides'
colours.

### The battle-map editor

`hearthglyph tacticsmap [battle.json]` makes a tactics battle, starting from the ford without a
file. It has three modes, with `tab` to change. **Ground** paints a ground by its key (`.` grass,
`,` road, `=` bridge, `T` forest, `^` hill, `"` marsh, `_` sand, `F` fort, `~` water, `#` rock;
`[` and `]` go through them), with a click, a drag or `enter`, and `f` fills a patch.
**Height** paints a height chosen by digit, and `+` and `-` raise and lower the tile under the
cursor. **Units** puts down units of a job (`j`) and side (`t`), facing the way `o` chooses; on a
unit, `o` turns it, `l` makes it its side's only leader, `N` names it and `k` goes through the
special looks its side's faction has, and `F` dresses the chosen side as the white knights, the
black knights or neither. A right-click picks up the ground or height under it, or takes a unit
away. `v` shows the board up close as the lab draws it, sprites and all (`r` turns it), `G`
switches the goal between a rout and felling the leader, `s` resizes the board, `n` and `a` name
and describe it, `g` plays it in the lab, ctrl+z undoes and ctrl+s saves.

The sidebar lists what would spoil the battle, from `TacticsMap.problems(factions)`: fewer than
two sides, units off the board, on one another or on ground they can't stand on (fliers cross
water), jobs that don't exist, a side with no leader when the goal is the leader, and factions
that don't exist. `g` won't play a battle with problems.

### The job editor

`hearthglyph jobedit [battle.json | jobs.json]` edits the jobs a battle fights with. They're kept in its file
(a battle without its own uses the ten in `JOBS`), and saving writes them back into it with the
board and units untouched. Each job has its letter, title and what it is, its seven stats, move
and jump, weapon and reach (typed as `1-1`, or `2-3` for a bow; `←` and `→` move the far end),
the strength of its healing (0 for a fighter), whether it flies, and the chance in 100 of each
stat growing at a level (`grows str` and so on). Beside it, the job in plain colours and as the
white and black knights, and how it fares against every job face to face on open ground: the
damage it does with its chance to hit (×2 when it strikes twice), and the answer it gets back,
from `fare(jobs, mine, theirs)`. `n` copies a job and `x` takes one away, but not while a unit in
the battle is one; a new name follows into the battle's units. `g` plays the battle with these
jobs in the tactics lab.

A game whose battles share their jobs keeps them in a file of their own: `save_jobs(path, jobs)`
and `load_jobs(path)`. The job editor opens one of those too (`JobEditor(path, battle=b)`, where
`g` plays `b` with them), the battle-map editor takes them for battles without their own
(`TacticsMapEditor(path, jobs=...)`, which checks and plays with them but doesn't save them in),
and `TacticsMap.problems(factions, jobs)` counts them.

## Visual novels

`hearthglyph.engine.novel` reads stories written as plain text, with portraits, backgrounds and
choices that change what comes next. A story is a file anyone can write in an editor:

```text
title: The Lantern
cast keeper = The Keeper, #ffd27a, elder
cast wren = Wren, #8ad0ff, child

== door
bg hall
music crypt
show keeper calm left
The lamp in the hall gutters.
keeper: You came back. I thought the dark had you.
show wren worried right
wren (worried): It nearly did.
set courage += 1
? What does Wren do?
* Tell the truth -> truth {set honest}
* Say nothing -> quiet
* Show the key -> key [if found_key]

== truth
keeper: Then sit by the fire, {courage} brave step and all.
end warm By the fire

== quiet
wren: ...
end cold The cold hall

== key
-> truth
```

Scenes start with `==`. In them, `name: words` is someone in the cast speaking (`name (mood):
words` changes their face as they do), and any other line is narration. A handful of short words
set the stage: `bg`, `music` (or `music stop`), `sound`, `show name [mood] [left|centre|right]`,
`hide name` (or `hide all`), `wait 1.5`, `shake` and `flash #ffffff`. `set flag`, `set flag = 3`,
`set flag += 1` and `clear flag` keep track of what's happened; `-> scene` goes on to another
scene and `if condition -> scene` does when the condition holds (`flag`, `not flag`, `flag >= 2`,
joined with `and` and `or`). A `?` line asks a question and the `*` lines after it are the
choices, each going to a scene, perhaps only `[if ...]` something holds and perhaps setting
flags `{set ...; clear ...}`. `end name A title` ends the story at one of its endings. `{flag}` in
any line shows the flag's value.

```python
from pathlib import Path

from hearthglyph.engine.novel import NovelArt, NovelScene, check_story, load_story
from hearthglyph.term import App

Path("hello.story").write_text("""cast wren = Wren, #8ad0ff, child
== hall
bg hall
show wren left
wren: Hello! Shall we light the lamp?
end lit The lamp is lit
""", encoding="utf-8")
story = load_story("hello.story")             # a mistake raises StoryError, naming its line
print(check_story(Path("hello.story").read_text("utf-8")))   # [] when all's well

WREN = ["..aa..", ".aaaa.", "..aa..", "aaaaaa", "aaaaaa", "aaaaaa"]
art = NovelArt(backgrounds={"hall": lambda canvas, t: canvas.fill("#2a1a14")},
               portraits={("wren", ""): (WREN, {"a": "#8ad0ff"})})
App(NovelScene(story, art)).run()
```

`Reading` walks a story without a screen: `next()` gives the next `Line`, `Choice` or `Ending`,
carrying out the stage lines on the way; `choose(i)` answers a choice; `flags`, `stage` (the
background, the music, who's shown where and how), `backlog` and `save()` / `load()` are kept as
it goes, so a game can test every path of its story. `NovelScene` reads it on screen: the
background (drawn by its function each frame, so lights can flicker), whoever is on stage (the
one speaking bright, the rest dimmed; someone without a portrait drawn as a plain shape in their
colour), and the words typing themselves out along the bottom in the speaker's voice. enter goes
on, the arrows and enter choose, `b` reads back, `a` reads on by itself, tab skips to the next
choice, `h` hides the words, and with a `Store`, `s` saves, `l` loads and the endings reached are
kept. A portrait can also be a list of frames, played in turn at `NovelArt(fps=8)` (a flickering
blade, a blink). Portraits are drawn with square pixels on screen whatever the pixel mode (in the
quadrant and sextant modes a canvas's pixels are taller than they are wide), and `m` draws the
pictures in the next pixel mode, for terminals that draw one
mode's characters more cleanly than another's. `hearthglyph novel STORY.story` reads any story file.

### Writing one in the story editor

`hearthglyph storyedit my.story` opens a story (or a short one to start from, if the file isn't
there yet) with its text on the left and a map on the right: every scene, where each one goes
(its jumps, its conditions and its choices) and the endings, redrawn as you type. The scene your
cursor is in is lit, with the endings that can still be reached from it, and a jump to a scene
that isn't written yet shows in red. Mistakes are listed underneath as you make them; `ctrl+g`
goes to the line, and the map keeps showing the last story that could be read until it's fixed.
`ctrl+o` follows the jump or choice on your line to its scene. `ctrl+t` plays the story in the
reader from the start, and `ctrl+p` from the scene you're in: it reads the story up to that scene
quietly, taking the choices that lead there, so the flags, the background and who's on stage are
as they would be (`read_to(story, scene)` gives that place as save data). esc in the reader comes
back to the text. `ctrl+s` keeps it. `hearthglyph storyedit talos` puts a copy of
Lady Talos's script in this folder and opens it, played with her art.

The map is built from plain functions, for tools of your own:

```python
from hearthglyph.engine.novel import parse_story
from hearthglyph.engine.storyedit import STARTER, StoryEditor, endings_from, read_to, scene_lines, story_map
from hearthglyph.term import App

story = parse_story(STARTER)                  # the story the editor starts from
print(story_map(story)["opening"])            # its ways out: [Exit('choice', 'where', ...), ...]
print(endings_from(story, "opening"))         # ['alone', 'together']
print(scene_lines(STARTER))                   # where each scene starts: {'opening': 6, ...}
print(read_to(story, "trusted")["flags"])     # read up to a scene, choosing the way: {'trust': 1}

kept = []                                     # what ctrl+s keeps (or give path= for a file)
App(StoryEditor(STARTER, on_save=kept.append)).run()
```

### Reading one in other languages

A story is written once, in its own language, and translated into others by a file beside it
named with the language's code: `tale.story` and `tale.es.story`. The translation holds every line
a reader sees (the title, the cast's names, narration, what each person says, the questions, the
choices and the endings' titles), each followed by `= ` and its translation:

```
language: es
title: A new story
= Una historia nueva

== opening
guide: You're awake. Good. We haven't much time.
= Ya despiertas. Bien. No tenemos mucho tiempo.
? What do you do?
= ¿Qué haces?
* Ask where you are
= Preguntar dónde estás
```

Only the words change: the scenes, choices, flags and endings stay the story's own, so a save
made in one language loads in another, and a line left as a bare `=` is shown as the story has
it. `hearthglyph translate tale.story es` writes the file with every line ready to fill in; run
it again when the story changes and it brings the translation up to date, keeping what's done,
leaving new and changed lines to translate, and keeping lines the story no longer has at the
end as comments. `hearthglyph storyedit tale.es.story` edits it in the story editor: the side
shows how many lines each scene still has to translate, `ctrl+g` goes to the next one, and
`ctrl+t` plays the story in that language. `hearthglyph novel tale.story --lang es` reads it.
Lady Talos comes with a Spanish translation, `hearthglyph/games/stories/talos.es.story`, read with
`hearthglyph talos --lang es`; for another language, `hearthglyph translate talos fr` starts
`talos.fr.story` in this folder, and `--lang fr` finds it there. The visual novel template comes
with its story in Spanish too (`python game.py --lang es`, and `python game.py --edit es` to
work on it).

```python
from hearthglyph.engine.novel import Reading, parse_story
from hearthglyph.engine.storyedit import STARTER
from hearthglyph.engine.translation import (check_translation, parse_translation, progress, translate,
                                            translation_text)

story = parse_story(STARTER)
text = translation_text(story, "fr")           # every line, each with a bare "=" to fill in
text = text.replace("title: A new story\n=\n", "title: A new story\n= Une nouvelle histoire\n")
fr = parse_translation(text)
print(progress(story, fr))                     # (1, 11): one line of eleven translated
print(check_translation(story, fr)[-1])        # 10 of 11 lines aren't translated yet
print(translate(story, fr).title)              # Une nouvelle histoire
```

`check_translation` also finds a `{flag}` that a translation dropped or added, and lines the
story no longer has; `translations_for(path)` lists the translations beside a story and
`load_translated(path, "fr")` reads a story in a language.

## Deckbuilders

`hearthglyph.engine.deck` plays deckbuilding battles and the run they're part of, with no
screen: a deck, a hand of cards each turn, energy to play them, enemies who show what they'll do
next, and a climb up a branching map, adding cards as you go.

A deck game is data: its cards, its foes, the starting deck and the fights, read by
`load_catalog` from a dict (a JSON file's contents). A card's effects and a foe's moves are
lists of small steps: `damage` (`n`, `times`, `to` an enemy, `all` or `random`), `block`,
`draw`, `energy`, `heal`, `lose` and `status`. The statuses are `charge` (+1 damage a hit),
`exposed` (takes half as much again), `drained` (deals a quarter less), `burn` (loses health at
the end of its turn) and `spikes` (hurts whoever hits it). A card can be an attack, a skill or a
power (played once a battle, it stays), can exhaust (gone for the rest of the battle), and says
what changes when it's upgraded. A card can be upgraded twice (`Slash`, `Slash+`, `Slash++`):
the second upgrade is `upgrade2` if it has one, or else its numbers grow again by as much as the
first upgrade added.

Arms are carried into every fight: each acts at the start of each `fight`, of each `turn`, or
after each `win` (healing, or gold), and has up to three `tiers`, each stronger than the last.

```json
{"key": "wall", "name": "Honeycomb Emitter", "when": "fight",
 "tiers": [[{"do": "block", "n": 7}], [{"do": "block", "n": 11}], [{"do": "block", "n": 15}]]}
```

A catalog lists them under `arms`, with those carried from the start under `starter_arms`, and
`deeper` makes the foes tougher with every floor climbed (0.06 adds six hundredths of their
health a floor; the boss is as written).

```python
from hearthglyph.engine.deck import Battle, CardInst, Run, load_catalog

catalog = load_catalog({
    "cards": [
        {"key": "slash", "name": "Slash", "cost": 1, "rarity": "starter",
         "effects": [{"do": "damage", "n": 6}], "upgrade": {"effects": [{"do": "damage", "n": 9}]}},
        {"key": "guard", "name": "Guard", "cost": 1, "kind": "skill", "rarity": "starter",
         "effects": [{"do": "block", "n": 5}]},
        {"key": "sweep", "name": "Sweep", "cost": 1, "effects": [{"do": "damage", "n": 4, "to": "all"}]},
    ],
    "foes": [{"key": "shade", "name": "Shade", "hp": [18, 22], "moves": [
        {"name": "Claw", "effects": [{"do": "damage", "n": 6}]},
        {"name": "Fade", "effects": [{"do": "block", "n": 5}, {"do": "status", "status": "charge", "n": 1}]}]}],
    "starter": ["slash"] * 5 + ["guard"] * 4,
    "encounters": {"battle": [["shade"]], "elite": [["shade", "shade"]], "boss": [["shade", "shade", "shade"]]},
})

deck = [CardInst(catalog.cards[k]) for k in catalog.starter]
battle = Battle(deck, [catalog.foes["shade"]], hp=70, max_hp=70, seed=1)
print(battle.intent(battle.foes[0]))       # ('attack', '6'): what the shade will do next
battle.play(0, target=0)                   # play the first card in the hand at the first foe
battle.end_turn()                          # the shade moves, and a new hand is drawn

run = Run(catalog, seed=7, floors=10)      # a climb: battles, elites, rests, shops, shrines, a boss
print([n.kind for n in run.choices()])     # ['battle', 'battle', 'battle']
```

A `Battle` keeps the draw pile, hand, discards and exhausted cards; `play` and `end_turn` move it
on, `intent(foe)` says what a foe means to do (with its damage worked out), and `events` lists what
happened for the screen to show (two foes of a kind are told apart by a letter: "Shade A",
"Shade B"). A `Run` makes the map, starts each fight with `go`, collects it
with `finish` (a `Reward` of gold and three cards to choose one of, taken with `take`), and has
`rest` (heal or upgrade a card), `buy`, `buy_arm` and `remove` at shops, `shrine` (a free
upgrade or removal) and `forge` (upgrade a card or temper an arm for gold, as often as you can
pay). An elite's reward has two arms to choose from as well as the cards (`take(card, arm=...)`).
`Run.save()` and `Run.load()` keep it between places.

A card's text is made from its effects ("Deal 6 damage. Gain 5 block.") out of whole phrases that
a [words file](COOKBOOK.md#your-program-in-other-languages) can translate, and
`hearthglyph translate words` finds the names in a deck game's JSON catalog (cards, foes and
their moves) along with the rest of a program's words. `hearthglyph moor` is a whole game made
this way: its cards and foes are `hearthglyph/games/decks/moor.json`, and
`hearthglyph.games.moor.MoorScene` takes another catalog and other pictures (a `DeckArt`).

## Metroidvanias

`hearthglyph.engine.vania` plays metroidvanias, with no screen: a world of rooms joined at their
edges, a hero who runs, jumps and strikes, powers found along the way that open the places she
couldn't reach before, foes, bosses, save shrines and a map of the rooms found.

A world is data, read by `load_world` from a dict (a JSON file's contents). Its rooms sit on a
grid of screens (`"screen": [32, 18]` tiles each): a room `"at": [2, 1]` with `"size": [2, 1]`
takes two screens side by side, and walking off its edge takes you into whichever room lies there.
The tiles are `#` wall, `.` air, `=` a ledge to jump up through and stand on, `^` spikes, `>` and
`<` traps that shoot, `B` walls that stand while the room's boss lives, and gates, letters named
in `"gates"` that only someone with a power can strike down (`{"C": "edge"}`). The powers the
engine knows are `double` (a second jump), `dash`, `climb` (cling to walls and kick off them),
`shield` (held up, it stops bolts and blows from in front), `light` (dark rooms can be seen) and
`map` (the whole of an area shows once you've been in it); a gate can ask for any other name.
A room's `things` are powers, hearts, shrines (rest, and the game is kept), foes and bosses.

```python
from hearthglyph.engine.vania import Controls, Vania, check_world, load_world

wall, air = "#" * 16, "#" + "." * 14 + "#"
world = load_world({
    "title": "A small deep", "screen": [16, 10], "start": {"room": "cave", "x": 3, "y": 8},
    "gates": {"C": "edge"},
    "rooms": {"cave": {"area": "caves", "at": [0, 0],
                       "tiles": [wall] + [air] * 7 + ["#" + "." * 10 + "C...#", wall],
                       "things": [{"kind": "power", "power": "edge", "x": 6, "y": 8},
                                  {"kind": "foe", "foe": "slime", "x": 9, "y": 8}]}},
    "foes": {"slime": {"hp": 2, "move": "walk", "speed": 2}},
})
print(check_world(world))                  # [] - nothing looks wrong

game = Vania(world)
for _ in range(30):                        # run right for a moment (and find the power)
    game.step(0.02, Controls(right=True))
print(game.powers)                         # ['edge']
game.step(0.02, Controls(strike=True))     # strike: foes take a blow, gates the power opens break
```

`Vania.step(dt, controls)` moves the game on with what's held (`Controls`: the arrows, `jump`
held and `jumped` this frame, `strike`, `dash`, `shield`), and `events` says what happened for
the screen and its sounds: `("power", "dash")`, `("hurt", 1)`, `("room", key)`, `("break", x, y)`,
`("boss", id)`, `("won",)` and so on. Fall and you're back at the last shrine. `save()` and
`Vania.load()` keep the game, and `map_rooms()` gives the rooms to show on the map. A world can
name its `final` foe, whose fall ends it (otherwise every boss must fall). A room can carry a
`hint`, `{"power": "dash", "text": "Too wide to jump"}`, said when the hero comes in without that
power, so a gap that can't be crossed yet doesn't look like the controls failing.

`VaniaScene` plays it on screen: the room in pixels following the hero, hearts and powers along
the top, the map on `tab`, dark rooms dark until the light is found, and the game kept at every
shrine; opening a kept game asks whether to carry on or start over, and asks again before
anything is lost (`start_over()` does it from code, and `on_new_game()` is called whenever a game
starts from the beginning, for its opening words). Give it a `VaniaArt` to draw the hero, the foes, the tiles and what's behind each area,
`sound` and `music` callbacks, and a `Store`; its `hero_tiles` says how tall the hero is drawn
and `zoom` how close the camera starts (`+` and `-` change it while playing). In a terminal that
can't say when a key is let go, a jump carries on the way it was jumped until the hero lands or
the other arrow is pressed, so a running jump goes forward. `hearthglyph vania WORLD.json` plays
a world file as it is.

`route(world)` works out, roughly, the way through: from the start, which rooms and things can be
reached with the powers held, then again with the powers found there, until nothing more opens.
It gives the order the powers are found in and anything that can't be reached, so a world can be
checked as it's built (take a power out and see which rooms close). It's a planner's check, not
the game: it takes a jump as five tiles up and six across, a double jump as eight up, a dash as
ten across, and climbing as going up any wall. `hearthglyph deep` is a whole game made this way:
its world is `hearthglyph/games/deep/world.json`.
