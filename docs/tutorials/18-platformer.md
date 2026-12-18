# 18. A platformer of your own

**You'll build** Lantern Run. Kindle runs and jumps through one level and lights three
lanterns. When the last one is lit, the camera swings to the gate, which grinds open, and the
flag is behind it. Along the way, you use:
- a level written as text;
- the fixed-step game loop;
- entities, physics and a following camera;
- controls players can rebind;
- a scripted moment;
- a best time with a ghost;
- the level editor, playing what you paint.

The finished program is [`examples/t18_lanterns.py`](../../examples/t18_lanterns.py).

```sh
python examples/t18_lanterns.py
python examples/t18_lanterns.py --edit
```

Everything here comes from `hearthglyph.engine`, the guide to which is
[The game engine](../ENGINE.md). For a whole game to start from, `hearthglyph new my-game
--template platformer` makes one with a pause menu, settings and achievements. Ember Climb
(`hearthglyph climb`) is a bigger one, with a boss. This tutorial builds a smaller game from
nothing, so you can see what each piece does.

## Held keys first

A platformer needs to know which keys are *held*, and for how long. The terminal tells
hearthglyph when a key goes up in kitty, Ghostty, WezTerm, Alacritty and iTerm2 (with
"Apps can change how keys are reported" on). Apple Terminal only repeats the last key pressed,
so hearthglyph works out what's held from the repeats. That works well for running and jumping
too, but a terminal with key releases feels better. [Held keys](../ENGINE.md#held-keys) says more.

## The level is text

```python
LEVEL = """\
; name: Lantern Run
                 L                      L
               =====                             $
  @     $ $                   e     M                   e    |           G
#######################   ##########         ###################     ######
"""
LEGEND = {"#": "solid", "=": "one_way"}            # every other character places a thing
```

(The real one is taller and longer.) Lines starting with `;` at the top are details, here the
level's name. `LevelFile.parse` splits them from the rows, and `Tiles` turns the rows into
collision: `#` is solid, and `=` is a ledge you can jump up through and drop down from. Every
other character is a *thing*: the game walks the rows and spawns what each one means.

```python
level = LevelFile.parse(text)
self.tiles = Tiles(level.rows, legend=LEGEND)
self.world = World()
self.physics = Physics(self.tiles, gravity=60, on_touch=self.touch).attach(self.world)
self.director = Director().attach(self.world)
for y, row in enumerate(level.rows):
    for x, ch in enumerate(row):
        if ch == "$":
            self.world.spawn(Position(x, y), Trigger(), Sprite("$", "bold #ffd24a"), tags=("coin",))
        elif ch == "|":
            self.gate.append(self.world.spawn(Position(x, y), Box(1, 1), Solid(), Sprite("▓", "#8a6a40")))
        ...
```

An entity is just parts:
- `Position` puts it somewhere.
- `Sprite` draws it.
- `Trigger` makes touching it call `on_touch`.
- `Solid` blocks bodies.
- `Body` gives it gravity and collisions.
- `Brain` makes it think every step.

Tags such as `"coin"` are how the game tells things apart later.

## A game scene

```python
class LanternRun(GameScene):
    rate = 60                                       # logic steps a second, whatever the frame rate

    def fixed_update(self, dt: float) -> None:
        ...
        self.world.step(dt)
        self.camera.update(dt)
```

`GameScene` runs `fixed_update` exactly 60 times a game-second, at any frame rate, and draws in
between with `self.alpha` so movement stays smooth. Steady steps make jumps the same height on
every computer, and they make replays possible.

## Kindle

```python
self.hero = self.world.spawn(Position(*start), Box(2, 3, ox=1), Body(), Velocity(), kindle(sword=False))
```

`kindle()` is the engine's sample character: an `Animation` with idle, run, jump, fall and hurt
clips, chosen by rules from how he's moving. He's drawn 4 cells wide, but his `Box` is 2 wide and
starts 1 cell in (`ox=1`), so he fits through gaps the way he looks like he should. Swap in your
own art with `load_look` and the sprite editor (`hearthglyph spriteedit`).

## Running and jumping

```python
CONTROLS = {"left": ["left", "a"], "right": ["right", "d"], "jump": ["up", "space", "w"], "drop": ["down", "s"]}

def fixed_update(self, dt):
    act = self.controls.read(self.keys)
    self.hero[Velocity].dx = RUN * act.axis("left", "right")
    if act.tapped("jump"):
        self.physics.jump(self.hero, JUMP)
    if act.let_go("jump"):
        self.physics.cut_jump(self.hero)          # a short tap is a short hop
    if act.tapped("drop"):
        self.physics.drop(self.hero)
```

`self.keys` is this step's keys, and `Controls` maps them to actions that players can rebind
(and the settings menu, `SettingsScene`, shows them). `physics.jump` has the forgiveness
platformers need built in:
- **coyote time**: you can still jump a moment after running off an edge;
- **jump buffering**: a press just before landing still jumps.

`cut_jump` on release makes the jump's height follow how long you hold.

## A walker

```python
def walker(e, world, dt):
    """Walk, and turn round at walls and edges."""
    st = e[Brain].state
    x, y, w, h = world.box_of(e)
    ahead = x + w + 0.05 if st["dir"] > 0 else x - 0.05
    if e[Body].wall or st["tiles"].at(ahead, y + h + 0.5) is None:
        st["dir"] = -st["dir"]
    e[Velocity].dx = 3 * st["dir"]
```

A brain is a plain function, shared by every walker; each keeps its own memory in
`Brain.state`. It looks one step ahead and down: no ground there, or a wall, and it turns. The
lift is even simpler. A `Patrol` moves a one-way `Solid` between points, and physics carries
whoever stands on it.

## Touching things

```python
def touch(self, body, other):
    if body != self.hero:
        return
    if other.tagged("coin"):
        other.destroy()
        self.stats.add("coins")
    elif other.tagged("lantern"):
        other[Sprite].style = "bold #ffcf5a"        # lit
        other.untag("lantern")
        if all(not e.tagged("lantern") for e in self.lanterns):
            self.director.start(self.open_gate, name="cutscene")
```

`Stats` keeps counts and records between plays. A lit lantern loses its tag, so the game can
count what's left.

## A scripted moment

```python
def open_gate(self, d):
    x, y = tuple(self.gate[-1][Position])
    yield pan_to(self.camera, x, y, seconds=0.8)
    yield say("The gate grinds open.", seconds=1.2)
    for block in self.gate:                     # top first, one block at a time
        yield wait(0.12)
        block.destroy()
        self.camera.shake(0.15)
    self.camera.release()
```

A script is a generator: each `yield` waits for something (game time, a camera pan, a line of
speech) and then the next line runs, all inside the game's steps. Scripts pause with the game and
replay exactly. While `director.running("cutscene")`, `fixed_update` takes the controls away.
Boss patterns are written the same way: Ember Climb's Cinder Warden is a loop of `move_to`,
`wait` and its own attacks.

## The camera

```python
self.camera = Camera(self.hero, deadzone=(10, 4), lookahead=0.2, bounds=Camera.bounds_of(self.tiles))
HILLS = Layer([...], style="#2e3a52", factor=0.3, at=(0, 3))

def draw(self, s):
    origin = self.camera.origin(self.alpha, s)
    draw_layers(s, [HILLS], origin)
    self.tiles.draw(s, origin, look={"solid": ("█", "#5a4c43"), "one_way": ("▔", "#c8a060")})
    self.world.draw(s, self.alpha, origin=origin)
    self.director.draw_speech(s, origin)
```

The camera follows Kindle once he leaves a box in the middle of the screen (the `deadzone`), looks
ahead the way he's running, and stays inside the level. The hills move at 0.3 of the camera's
speed, so they look far away.

## A best time and a ghost

```python
self.track = GhostTrack.recording(self.world, self.hero, self.rate)
best = self.store.load("ghost", default=None)
if best:
    spawn_ghost(self.world, GhostTrack.from_data(best), layers=list(kindle(sword=False).layers))

def finish(self):
    self.track.stop()
    new_best = self.stats.best("time", round(self.elapsed, 2), lower=True)
    keep_best(self.store, "ghost", self.track)
```

A `GhostTrack` records where Kindle was at each step and how he looked. `keep_best` saves it only
if it's faster than the one kept, and next time a faded Kindle runs your best line beside you.

## Editing the level

```python
BRUSHES = PLATFORMER_BRUSHES + (Brush("L", "a lantern", "ǒ", "#8a8a8a"),
                                Brush("|", "the gate", "▓", "#8a6a40"))

def editor(path="lantern-run.txt"):
    level = LevelFile.load(path) if Path(path).exists() else LevelFile.parse(LEVEL)
    return LevelEditor(path, brushes=BRUSHES, playtest=lambda text, back: LanternRun(text, back=back),
                       level=level)
```

`python examples/t18_lanterns.py --edit` opens the level editor on a copy of the level:
- The number keys choose what to paint, space paints and the mouse draws.
- **F5 plays the level and F6 plays it from the cursor.**
- Esc in the game comes back.
- Ctrl+S saves `lantern-run.txt`.

`PLATFORMER_BRUSHES` are the template's characters. A `Brush` for each of yours makes the editor
offer it.

`playtest(text, back)` builds the game from the level's text, and `back` is how the game returns
to the editor. Lantern Run calls it on Esc, and in a playtest it keeps no best time or ghost. (To
play your saved copy, pass its text to `LanternRun`: `LanternRun(Path("lantern-run.txt").read_text(encoding="utf-8"))`.)

## Testing it

```python
def test_t18_lanterns():
    g = LanternRun()
    app = App(g, headless=(80, 16), fps=60)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")      # key releases on; hold right
    app.step(frames=40)
    assert g.hero[Position].x > 6
```

A game runs headless like any app. Feeding the kitty sequences for a held key drives it the way
a terminal would, and `app.step(frames=...)` moves time on. Ember Climb's tests go further: they
check that every level can be finished by playing back replays of runs found by a search. That's
in `tests/test_climb.py`.

## Where next

- Give Kindle his sword back (`kindle()`), trigger `"attack"` on a key, and see off walkers in
  the `"hit"` frame event, as the template does.
- Add hearts and a checkpoint (`C` in `PLATFORMER_BRUSHES`).
- Record runs with `self.record()` and watch them with `self.play(replay)`.
- Press F3, F4 and F5 to F9 with `DevOverlay` and `TimeControls` attached, to see the numbers,
  the boxes, and time slowed down.
