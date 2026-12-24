# 26. Grid tactics of your own

**You'll build** the Greyfen causeway. Black knights hold the old causeway over a fen, with archers
in the watchtower at its far end. You lead the white knights across, one unit at a time: fell their
captain and keep yours alive. Your halberdier, a job of this tutorial's own, strikes from one or two
tiles away, so it can reach over a friend's shoulder. Along the way, you use:
- a board written as text, with a height for every tile;
- a job of your own;
- units put on the board with their facing, names, a leader and a special look, and each side
  dressed as a faction;
- the forecast of a strike, worked out before it's made;
- the tactics lab's scene playing it, with a best number of turns kept and a harder setting;
- the files the battle-map editor and the job editor use.

The finished program is [`examples/t26_causeway.py`](../../examples/t26_causeway.py).

```sh
python examples/t26_causeway.py
python examples/t26_causeway.py --hard 2
python examples/t26_causeway.py --save causeway
python examples/t26_causeway.py --edit
```

Everything here comes from `hearthglyph.engine.tactics`: [Grid tactics](../ENGINE.md#grid-tactics)
in the engine's guide covers it in more depth. For a whole game to start from,
`hearthglyph new my-game --template tactics` makes one with two battles, jobs of its own and the
editors, and Ember Banners (`hearthglyph banners`) is a bigger one, a campaign of four battles where
your units keep their levels. This tutorial builds a smaller game from the pieces, so you can see
what each one does.

## Playing

Choose one of your units with `enter` or a click: blue tiles show where it can go, red ones whom it
could strike from there. Choose where it goes, then what it does (strike, heal or wait), and last
which way it faces, since a strike from the side or behind does more and gets no answer from behind.
Higher ground helps too. `n` finds the next unit still to act, `e` ends your phase, and then the
computer plays its side. Up close, `t` turns the board, `+` and `-` zoom, and `v` shows it from
above. `q` leaves.

## The board, as text

A board is rows of text, a character a tile: `.` grass, `,` road, `"` marsh, `~` water, `T`
forest, `^` hill, `F` fort, `#` rock, and the rest in `GROUNDS`. Each ground has a cost to cross,
cover that makes it harder to hit, and armour; marsh is slow and leaves you open, a fort heals.

```python
ROWS = [
    '""""""""....##F##.""',
    '"~~~""""....#F.F#.""',
    ...
    '..TT""""",,,,,,.....',
    '.TTT"""".........^^.',
]
HEIGHTS = [
    "00000000000022222000",
    ...
]
```

`HEIGHTS` is a digit for every tile. A unit climbs or drops its job's `jump` in a step, and a strike
from higher up does more (a tenth more a level, up to three tenths); from two levels up, anything
that strikes from afar (a bow, a tome) reaches a tile further.
The causeway is a raised road, a level above the marsh, and the watchtower stands two levels up.

## A job of your own

A `Job` is what a unit is: its health and six stats, how far it moves and climbs, its weapon and how
far it reaches, and how likely each stat is to grow at a level.

```python
HALBERDIER = Job("halberdier", "H", 24, 8, 8, 0, 2, 4, 7, 4, 1, "lance", (1, 2), title="Halberdier",
                 about="A long blade on a pole: it strikes from one or two tiles away, over a friend.",
                 growth={"hp": 70, "atk": 45, "defence": 40, "res": 15, "speed": 25, "skill": 40})


def jobs() -> dict[str, Job]:
    return {**JOBS, "halberdier": HALBERDIER}
```

The numbers after the letter are health, strength, defence, magic, resistance, speed and skill, then
move and jump. Its weapon is a lance, so it beats swords and loses to axes in the weapon triangle;
its reach `(1, 2)` is the nearest and furthest tiles it strikes at. A bow is `(2, 3)`: it can't
strike next to it, and nobody next to it can be answered.

## Who stands where

`Placed(job, team, x, y, facing, name)` puts a unit down. One on each side is the `leader`, and
the goal `"leader"` means the battle is won when theirs falls and lost when yours does.

```python
units = [
    Placed("knight", 1, 2, 9, "n", "Aldric", leader=True, look="hero"),
    Placed("halberdier", 1, 3, 8, "n", "Garrow"),
    ...
    Placed("fighter", 2, 14, 1, "s", "Harrow", leader=True),
    ...
]
return TacticsMap(ROWS, HEIGHTS, units, goal="leader", title=TITLE,
                  about="Cross the causeway and fell Harrow, by the watchtower.",
                  jobs=jobs_to_data(jobs()), factions={1: "white", 2: "black"})
```

`jobs` carries the battle's own jobs, so it fights with the halberdier. `factions` dresses each side
as the white or black knights, sprites and all, and `look="hero"` gives Aldric the white knights'
hero; neither changes a strike. The halberdier has no sprite of its own, so it's drawn as a soldier.

## The forecast

`Battle.forecast(u, v, frm)` works out what `u` striking `v` from `frm` would do, without doing it:
the damage, the chances to hit and to strike a critical, how many times (twice when it's four speed
faster), from which side, and the answer it would get.

```python
fight = battle().battle(seed=1)
garrow = next(u for u in fight.units if u.name == "Garrow")
thief = next(u for u in fight.units if u.job == "thief")
f = fight.forecast(garrow, thief, (thief.x - 2, thief.y))
print(f.damage, f.hit, f.times, f.answer)          # two tiles off: the thief can't answer
```

The lab shows it in the side panel before you strike, and the computer's side plans with it,
weighing each move by what it would do and what it would cost.

## Playing it

The tactics lab's scene plays the battle. `on_over` is told once when it's won or lost, and
`prepare` runs each time the battle starts, before the first phase:

```python
def harder(levels: int):
    def prepare(b: Battle) -> None:
        for u in b.units:
            if u.team != 1 and levels:
                u.level += levels
                u.gains = {s: levels for s in STATS}
                u.hp = b.stat(u, "hp")
    return prepare


def play(records: Stats | None = None, levels: int = 0) -> TacticsScene:
    records = records if records is not None else Stats("causeway")

    def over(result: str, turns: int) -> None:
        if result == "won":
            records.best("turns", turns, lower=True)
            records.save()
    return TacticsScene(battle(), title=TITLE, on_over=over, prepare=harder(levels))
```

`--hard 2` gives the other side two levels' worth of every stat. A campaign uses `prepare` the other
way round, giving your units the levels they earned before; Ember Banners does that, with
`again=False` so a won battle can't be fought twice for twice the experience.

## Files for the editors

`--save` writes the battle and the jobs:

```python
save_tactics(folder / "battle.json", battle())
save_jobs(folder / "jobs.json", jobs())
```

`hearthglyph tacticsmap causeway/battle.json` opens the battle in the battle-map editor: paint the
ground and the heights, move the units, and `g` plays it. `hearthglyph jobedit causeway/battle.json`
edits the jobs it carries, with a table of how each fares against the rest, and `hearthglyph jobedit
causeway/jobs.json` the file of jobs on its own, as a game whose battles share their jobs keeps them.
`--edit` opens the editor from the program, with the halberdier ready to put down.

## Testing it

A test can let the computer play both sides and check the battle can be won:

```python
fight = battle().battle(seed=seed)
while fight.outcome() is None and fight.turn < 40:
    fight.play_ai()
assert fight.outcome() == "won"
```

`play_ai()` plays the side whose phase it is, a unit at a time, and ends the phase; `outcome()` is
`"won"` or `"lost"` for side 1, or None while it goes on. The tutorial's test in
`tests/test_examples.py` checks that, that the harder setting is harder, that the forecast is right
and the files load, and plays the scene headless to check the best number of turns is kept.
