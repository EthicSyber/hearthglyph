# 24. A fight in true 3D

**You'll build** the Cold Smithy. The smith's forge has gone out, and ember beetles have come up
through the cracks to feed on what heat is left. You cross the yard in first person, take the
smith's hammer from the anvil, and put down the bellows golem, which carries the key to the back
gate and calls beetles to help it as it's hurt. Bolts glance off a beetle's shell; the hammer
cracks it. Along the way, you use:
- models built from pieces in code, one with joints and movements;
- an enemy of your own that wears it;
- a weapon that does a kind of damage, and an enemy that takes some kinds better than others;
- a boss that summons, and a key it drops;
- a level written in code;
- a best time kept between plays;
- the files the level, armoury and model editors open.

The finished program is [`examples/t24_smithy.py`](../../examples/t24_smithy.py).

```sh
python examples/t24_smithy.py
python examples/t24_smithy.py --save smithy
python examples/t24_smithy.py --edit
```

Everything here comes from `hearthglyph.engine`: [Worlds to walk in](../ENGINE.md#worlds-to-walk-in)
in the engine's guide covers it in more depth. For a whole game to start from,
`hearthglyph new my-game --template shooter` makes one with two levels, an enemy and a weapon, and
Ember Hold (`hearthglyph hold`) is a bigger one, with three levels and four bosses. This tutorial
builds a smaller game from the pieces, so you can see what each one does.

## Keys in first person

You walk with ↑ ↓, turn with ← →, step aside with `a` `d` and jump with `w`. Space attacks, `t`
reloads, `e` opens doors, and number keys or Tab change weapon. Click to attack where you click;
the mouse near the edge of the window turns you, and looks up and down. `o` opens the options,
where you can choose `w` `a` `s` `d` instead, or keys of your own.

Apple Terminal only repeats the last key held, so walking and turning at once works a little
differently there: [tutorial 21](21-crawl.md#keys-in-first-person) explains.

## A beetle made of pieces

A `Kit3D` is a model as a list of pieces: boxes, balls, cylinders, wedges and the rest, each with
its corners, a colour and the part of the body it belongs to.

```python
k = Kit3D("ember beetle")
k.add("ball", low=(-0.28, 0.12, -0.36), high=(0.28, 0.42, 0.3), color="#5a1a12", part="body")
for x, z in ((-0.12, -0.12), (0.12, -0.12), (-0.1, 0.1), (0.1, 0.1)):
    k.add("ball", low=(x - 0.05, 0.36, z - 0.05), high=(x + 0.05, 0.43, z + 0.05),
          color="#ff8a2a", glow=True, part="body")
k.add("box", low=(-0.12, 0.14, 0.26), high=(0.12, 0.3, 0.44), color="#2a0e0a", part="head")
```

Models face south (+z), with their feet at y 0, so the head is at the +z end. `glow=True` ignores
the light, so the spots on the shell shine in the dark. Six legs follow, each a thin box of its own
part, `leg_l0` to `leg_r2`.

Parts move about their joints. A joint is a point, and the part it belongs to moves with its
parent:

```python
k.joint("body", (0, 0.25, 0))
k.joint("head", (0, 0.24, 0.28), "body")
k.joint("leg_l0", (-0.22, 0.22, -0.18), "body")
```

## Movements

A movement (a clip) says how parts turn and move over time. An enemy plays five: `idle`, `walk`,
`attack`, `hurt` and `fall`. Each key gives a part, a time, a turn in degrees about x, y and z,
and a move:

```python
k.clips.append({"name": "attack", "length": 0.5, "loop": False, "smooth": True, "when": "always",
                "keys": [
                    {"part": "body", "at": 0, "turn": [0, 0, 0], "move": [0, 0, 0]},
                    {"part": "body", "at": 0.2, "turn": [-20, 0, 0], "move": [0, 0.08, -0.1]},
                    {"part": "body", "at": 0.32, "turn": [10, 0, 0], "move": [0, 0, 0.25]},
                    {"part": "body", "at": 0.5, "turn": [0, 0, 0], "move": [0, 0, 0]}]})
```

The beetle rears back, then lunges. The program writes its clips with a small helper, `movement`,
so the walk is one line that swings each leg the other way to its neighbour. `k.check()` raises an
error that names the mistake if a part has no joint or a key names a part that isn't there.

`hearthglyph models smithy/beetle.obj` shows the result once it's saved, playing each movement in
turn, and `hearthglyph modeledit smithy/beetle.obj` changes it.

## Weapons and enemies

The hammer is a model too, with no joints, pointing towards +z as it's held:

```python
k = Kit3D("smith's hammer")
k.add("box", low=(-0.02, -0.02, -0.2), high=(0.02, 0.02, 0.6), surface="planks", color="#6a4428")
k.add("box", low=(-0.05, -0.16, 0.5), high=(0.05, 0.06, 0.64), color="#4a4e56")
k.add("box", low=(-0.06, -0.19, 0.49), high=(0.06, -0.16, 0.65), color="#8a909a")   # the face
k.add("wedge", low=(-0.04, 0.06, 0.52), high=(0.04, 0.14, 0.62), color="#4a4e56")   # the peen
```

A `Weapon3D` is something to hold. The hammer is swung, so it reaches a little way in front of
you, and it hits blunt:

```python
smith = Weapon3D("smith's hammer", "swing", "hammer.obj", damage=40, reach=2.2, every=0.8, push=6,
                 hits="blunt", sound="thud", held=(0.31, -0.2, 0.4, 0.75))
```

The third value is the model it's drawn with: a file, or one of the weapons there are, such as
`"sword"`. `held` says where it sits: right of your eyes, up, ahead, and its size. Weapons swing, shoot or throw bolts, and every hit is one of the kinds in `DAMAGE`: cut,
pierce, blunt or fire. Swings cut and shots pierce unless `hits` says otherwise.

A `FoeKind3D` is a kind of enemy. `takes` says how much of each kind of damage it really feels:

```python
shell = (("pierce", 0.3), ("blunt", 1.5))
ember = FoeKind3D("ember beetle", "beetle.obj", hp=30, speed=3.8, damage=7, reach=1.3, every=1.0,
                  windup=0.3, height=0.5, radius=0.4, scale=1.3, flinch=0.5, sound="hiss",
                  takes=shell)
```

A crossbow bolt does 30% of its damage to a beetle, so it takes four; the hammer does half as
much again, so one blow does it. `windup` is how long it gets ready before it bites, which is
your moment to step back. When a hit hardly hurts, the game says the beetle "hardly feels that",
so the player learns to change weapons.

## A boss that summons

The bellows golem starts from the golem there is already, with changes:

```python
golem = replace(FOES["golem"], name="bellows golem", hp=240,
                summons="ember beetle", summon_at=(0.66, 0.33),
                takes=(("pierce", 0.5), ("blunt", 1.3)))
```

Each time its health falls to one of the `summon_at` shares (two thirds, then one third), a beetle
appears beside it. Bolts still work, slowly, but the hammer is the way.

Weapons and enemies of your own go in an `Armoury3D`. The model file it names is looked for in the
armoury's folder:

```python
Armoury3D([smith], [ember, golem], folder)
```

## The level

A `Level3D` is a list of things, each with a kind and a box:

```python
lv = Level3D(TITLE, sky="dusk", start=(0, 0, 14, 0), fog=40,
             intro="The forge is cold. Find the hammer on the anvil.")
lv.armoury = armoury(folder)
lv.add("block", low=[-12, -1, -16], high=[12, 0, 18], surface="cobbles", name="the yard")
lv.add("room", low=[-8, 0, -12], high=[8, 4.5, -2], name="the smithy", surface="brickwork",
       floor="flagstones")
lv.add("hole", low=[-1.2, 0.4, -2.4], high=[1.2, 2.9, -1.6])
```

x goes east, y up and z south, and `start` is where you stand and which way you face (0 is north).
A `room` is a floor, four walls and a ceiling; a `hole` cuts a doorway through whatever it
touches, so it reaches through the wall from one side to the other.

The anvil is a block with the hammer on it, and the back gate is a door that needs a key:

```python
lv.add("block", low=[-1, 0.4, -8], high=[1, 1.1, -7], surface="iron", name="the anvil")
lv.add("weapon", at=[0, 1.1, -7.2], weapon="smith's hammer")
lv.add("door", low=[-1.2, 0, -16], high=[1.2, 3, -15], surface="iron", key="back gate",
       name="the back gate")
lv.add("foe", at=[0, 0.4, -10], foe="bellows golem", turn=180, carries="back gate",
       name="the bellows golem")
```

`carries` gives the golem the key: when it falls, it drops the key, and the key is yours.
The beetles, a crossbow by the yard wall, bolts, a health pack, torches, a well and a lamp over the
forge finish it.

## The game

`Shooter3D` plays a level: it draws it, moves you, runs the fight and shows your health and
weapons. A subclass adds what's yours:

```python
class Smithy(Shooter3D):
    def __init__(self, lv=None, records=None, **more):
        self.records = records if records is not None else Stats("cold-smithy")
        super().__init__(lv or level(), weapons=("sword",), on_finish=self.out, **more)

    def out(self, seconds):
        if self.records.best("time", round(seconds, 2), lower=True):
            self.say(f"A new best: out in {seconds:.1f} s.")
```

You start with a sword. `on_finish` is called with the time taken when you reach the `exit`, and
`Stats.best` keeps the lowest.

For more than one level, `Campaign3D` plays a list of them in a row, carrying your weapons, what
they use and your health from one to the next. Ember Hold is one.

## The files

The models have to be files for the game to load them, so the first play writes four:

```python
def save(folder=HERE):
    folder.mkdir(parents=True, exist_ok=True)
    lv = level(folder)
    return [beetle().save(folder / "beetle.obj"), hammer().save(folder / "hammer.obj"),
            lv.armoury.save(folder / ARMOURY), lv.save(folder / "the-cold-smithy.json")]
```

`python examples/t24_smithy.py --save smithy` writes them where you choose. Each has its editor:
- `hearthglyph worldedit smithy/the-cold-smithy.json` changes the yard, from above, the front, the
  side and in 3D, and F5 fights in it;
- `hearthglyph armouryedit smithy/armoury.json` changes the hammer, the beetle and the golem,
  shows the sums of each fight (how many hits, how long you'd last), and has an arena to try them;
- `hearthglyph modeledit smithy/beetle.obj` changes the beetle, and `smithy/hammer.obj` the hammer.

`python examples/t24_smithy.py --edit` opens the level editor with F5 playing the level in
`Smithy`, so your best time counts. Try moving the hammer somewhere harder to reach, or giving the
golem a third `summon_at`.

## Testing it

The tests in `tests/test_examples.py` play the smithy without a screen. A small bot walks to the
hammer, fights what it sees with it, picks up the key, opens the gate and gets out:

```python
g = Smithy(Level3D.load(path), Stats("cold-smithy", save=False), mode="quadrant", seed=1)
app = App(g, headless=(40, 12), fps=30)
...
assert hits(hammer, beetle) == 1 and hits(crossbow, beetle) == 4
assert golem.summoned == 2 and "back gate" in g.keys
assert g.world.use(g.you, g.keys) == "opening"
```

`hits` from `hearthglyph.engine.armoury3d` is the same sum the armoury editor shows. Ember Hold's
own tests play each level with a bot that has slow turns and slow reactions, in
`tests/test_hold.py`.
