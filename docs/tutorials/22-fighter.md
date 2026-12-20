# 22. A fighting game of your own

**You'll build** the Lantern Yard. Wick the lamplighter fights in the yard behind the lamp office:
Soot first, then the Smith, for Wick's ending. Wick is the sample fighter with a new look, a
costume, and a move of Wick's own, the Lamp Swing. Along the way, you use:
- a fighter as data: its look, its moves and its buttons;
- a move of your own: frame data, a hit box, a picture, and a command to do it;
- a stage built from layers;
- a match against the computer, training, and combo trials;
- an arcade ladder with a boss and an ending;
- a fighter saved as a file, for the fighter and move editors.

The finished program is [`examples/t22_yard.py`](../../examples/t22_yard.py).

```sh
python examples/t22_yard.py               # the ladder: Soot, then the Smith
python examples/t22_yard.py --versus      # one match (--level 1 to 8)
python examples/t22_yard.py --trials      # Wick's combo trials
```

Everything here comes from `hearthglyph.engine`, and
[Fighting](../ENGINE.md#fighting-frame-data) in the engine's guide covers it in more depth. For
a whole game to start from, `hearthglyph new my-fighter --template fighter` makes one from
files, and Ember Duel (`hearthglyph duel`) is a bigger one. This tutorial builds a smaller game
in code, so you can see what each piece does.

## Keys

Move with ← →, crouch with ↓, and attack with z x c (v throws). Specials are a motion and then a
button. Wick's Lamp Swing is ↓↙← x, a quarter circle back. Esc pauses.

Apple Terminal only repeats the last key held, so a motion is the keys one after another, not
held together. hearthglyph lets each step take as long as a person takes. [Held
keys](../ENGINE.md#held-keys) says more.

## A move is frame data

```python
SWING = Move("lamp swing", startup=11, active=4, recovery=20, damage=95, chip=12,
             hitstun=20, blockstun=12, pushback=12, knockdown=True, tracks=True,
             hit=(Box(4, 18, 34, 18),))
```

A move is counted in frames, 60 to a second:
- `startup` frames before it can hit;
- `active` frames when it can;
- `recovery` frames before Wick can act again.

`hitstun` and `blockstun` are how long the one hit can't act. The difference between them and
the recovery left is the move's advantage: `SWING.on_hit()` and `SWING.on_block()` work it out.
This one knocks down (`knockdown=True`): on hit, Wick is up and ready 17 frames before Soot is.
Blocked, it's −11, so Soot gets a free hit.

The hit box is measured from Wick's feet, facing right: 4 pixels in front, 18 up, 34 wide and 18
tall. That's a long reach at waist height. `tracks=True` matters in a fight with sidesteps: a
sweeping swing catches someone who has stepped aside.

## The fighter is data too

```python
def wick() -> Character:
    look = Look(gi="#2a3458", gi_shade="#1a2038", belt="#f0c060", hair="#d8d0c0")
    art = sample_art(look)
    art.poses["swing"] = replace(POSES["heavy"], lean=18, f_arm=100, f_fore=95)
    art.redraw(["swing"])
    art.moves["lamp swing"] = {"startup": ["heavy_ready"], "active": ["swing"], "recovery": ["heavy", "idle"]}
    art.costumes["ember"] = {"b": "#8a2a24", "c": "#5a1a18", "d": "#f0c060"}
    return replace(TRAINEE, name="Wick", hp=950,
                   moves={**TRAINEE.moves, "lamp swing": SWING},
                   commands=(*TRAINEE.commands, Command("214", "x", "lamp swing")),
                   art=art)
```

`sample_art(look)` draws every pose of the sample fighter in Wick's colours. A pose is a set of
joint angles. The swing is the heavy blow's pose, leaning further in with the front arm out.
`redraw` draws it. `art.moves` says which pictures to show in each part of the move. A costume
is a few colours changed: `b` and `c` are the clothes and their shade, `d` the belt.

`TRAINEE` already has moves, buttons and commands. `replace` keeps them and adds the swing on
`214 x`, in numpad notation (2 down, 1 down-back, 4 back).

Because the swing comes from a command, it's a special, and the jab and kick can be cancelled
into it once they connect (`cancels=("specials", ...)`). Jab, then ↓↙← x as the jab lands, is a
combo.

## A stage

```python
YARD = Stage("Lantern Yard", sky=("#10142a", "#2a2a50", "#6a4a60", "#d08a60"),
             floor="#4a3a2a", edge="#7a6448", lines="#2a2018", pattern="boards",
             layers=[Layer("stars", 0.05, "#f0e8d0", count=40, seed=3),
                     Layer("hills", 0.2, "#24203a", size=36, seed=6),
                     Layer("prop", 0.5, prop="house", x=90, y=0, size=34, gap=150),
                     Layer("band", 0.85, "#5a4030", y=0, size=10, style="planks"),
                     Layer("prop", 0.9, prop="lantern", x=30, y=44, size=24, gap=80)])
```

The sky fades from the first colour to the last. Layers are drawn back to front, and each moves
at its own `depth` as the fighters move:
- the stars hardly move at all (0.05);
- the fence, at 0.85, moves almost with the fighters.

That difference is what makes the yard look deep. A prop repeats every `gap` pixels.
`hearthglyph stageedit` edits stages like this one and shows the depth as you scroll.

## Fighting

```python
VersusScene(wick(), soot(), level=args.level, stage=YARD)
```

That's a whole match: rounds, a timer, health and meter, calls from the announcer, sparks,
shakes and sounds, and the computer at `level` 1 to 8. When a match is over, Enter plays again.
`TrainingScene(wick(), stage=YARD)` puts Wick in front of a dummy instead:
- `1` sets what the dummy does;
- `b` shows the boxes;
- `7` records the dummy and `8` plays the recording back.

## Combo trials

```python
TRIALS = [Trial("Into the swing", ("jab", "lamp swing"), "Jab, then ↓↙← x as it connects."),
          Trial("Kick, swing", ("kick", "lamp swing"), "Kick, then ↓↙← x as it hits.")]
```

`TrialsScene(wick(), trials=TRIALS)` shows them down the side. Each move lights up as it lands
as the next hit of one combo, and a dropped combo starts again.

## A ladder with a boss

```python
def climb() -> ArcadeScene:
    plan = ladder(wick(), [soot()], boss=smith(), stages=[YARD], start=2, top=3, endings=ENDINGS, seed=1)
    return ArcadeScene(wick(), plan)
```

`ladder` puts the others in order, raises the computer's level from `start` to `top`, and puts
the boss at the top, one level higher. The Smith is `TRAINEE` again, bigger and slower, with
every blow 30% harder:

```python
heavier = {name: replace(m, damage=round(m.damage * 1.3)) for name, m in TRAINEE.moves.items()}
```

`ArcadeScene` plays the ladder:
- a face-off before each fight;
- points for each win;
- after a loss, a continue for half your score.

At the top comes Wick's ending from `ENDINGS`. It's written in the text-effect markup, so
`[glow]` glows and `[pause=0.4]` waits.

## Wick as a file

```sh
python examples/t22_yard.py --save wick.json
hearthglyph fighteredit wick.json        # colours, build, poses, buttons, costumes
hearthglyph moveedit wick.json           # the Lamp Swing, frame by frame
```

`save(..., compact=True)` writes the fighter as JSON. The pictures drawn from poses are left out
and drawn again when the file is read. In the move editor, step through the swing frame by
frame, move its hit box with the arrows, and change its numbers with ← →. F5 tries it on a
dummy. A game can load the file back with `Character.load("wick.json")`. The fighter template
is a game made of such files.

## Testing it

[`tests/test_examples.py`](../../tests/test_examples.py) checks the Lantern Yard without a
terminal:
- the swing's advantage is what the book says;
- ↓↙← x comes out as the swing;
- both trials can be landed by playing them move by move;
- the ladder ends with the Smith;
- Wick saves and loads.
