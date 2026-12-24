# 25. Real-time strategy of your own

**You'll build** the bridge at Emberford. Raiders are coming down from the north to take the one
bridge over the Ember. You hold the south bank for four minutes while they come in waves, keep your
yard standing, and, if you can, cross and burn their camp. Your mortar, a unit of this tutorial's
own, lobs shells over the river from well back. Along the way, you use:
- a map written as text, with each side's buildings and units put on it;
- a kind of unit of your own, and a factory that makes it;
- a mission: a briefing, objectives (survive, protect, destroy) and triggers that send waves;
- the strategy lab's scene playing it, with a best time kept;
- the same map as a skirmish against the computer;
- the files the map editor, the unit editor and the mission format use.

The finished program is [`examples/t25_emberford.py`](../../examples/t25_emberford.py).

```sh
python examples/t25_emberford.py
python examples/t25_emberford.py --skirmish 3
python examples/t25_emberford.py --save emberford
python examples/t25_emberford.py --edit
```

Everything here comes from `hearthglyph.engine.rts` and `hearthglyph.engine.mission`:
[Real-time strategy](../ENGINE.md#real-time-strategy) in the engine's guide covers it in more depth.
For a whole game to start from, `hearthglyph new my-game --template strategy` makes one with two
maps, a mission and the editors, and Ember Front (`hearthglyph front`) is a bigger one, with a
campaign of four missions and skirmishes. This tutorial builds a smaller game from the pieces, so
you can see what each one does.

## Playing

Click a unit to choose it, drag a box round several, and right-click to send them: on an enemy they
attack it, anywhere else they go there. `a` then a click attack-moves (they fight whatever they
meet on the way), `h` holds them where they are, and `s` stops them. The sidebar shows your money,
your power and what your buildings make: click a kind to make one. `=` and `-` zoom in and out (up
close every unit is a pixel sprite), `n` turns the sounds off and on, and space pauses. The
objectives are at the foot of the sidebar, and `i` shows the briefing again.

## The map, as text

A map is rows of text, a character a tile, as the map editor paints them: `.` grass, `~` deep
water, `=` road, `T` woods, `*` ore, `#` rock round the edge, and the rest in `TERRAINS`.

```python
MAP = [
    "################################################",
    "#****......TTTT.................,,,,,..........#",
    ...
    "#~~~~~~~~~~~~~~~~~~~~~~==~~~~~~~~~~~~~~~~~~~~~~#",
    ...
]
```

The river runs right across, with the road over it as the only bridge. A `BattleMap` is the rows,
what's on them at the start, and each side's money. `Placed(kind, team, x, y)` puts something
down, its top left on that tile; a building can have a rally point for the units it makes, and a
`tag` for a mission to name it by.

```python
things = [
    Placed("yard", 1, 8, 12, tag="yard"), Placed("plant", 1, 12, 12), Placed("barracks", 1, 16, 12, (23.5, 10.5)),
    Placed("refinery", 1, 33, 12), Placed("mortar", 1, 20, 14),
    ...
    Placed("barracks", 2, 30, 2, (24.5, 5.5), tag="camp"), Placed("turret", 2, 28, 4, tag="camp"),
]
return BattleMap(MAP, things, {1: 1200, 2: 0}, "Emberford", "A river with one bridge, a base on each bank.")
```

A refinery comes with its harvester, which goes to the nearest ore by itself. `battle.problems(kinds)`
lists what would spoil a game on a map (something on rock, a side with no buildings, sides that
can't reach each other); for Emberford it's empty.

## A unit of your own

A `UnitKind` is plain data: health, speed, reach, damage and how often, sight, cost and build time,
what it needs built first, its weapon and its armour.

```python
MORTAR = UnitKind("mortar", "w", hp=90, speed=2.2, reach=9.0, damage=30, every=3.5, sight=6, cost=500, time=10,
                  needs=("factory",), weapon="shell", armour="light", shot_speed=10, splash=0.8, role="vehicle",
                  title="Mortar", about="Lobs shells a long way; slow, thin-skinned, no good up close.")
```

Its shells fly at `shot_speed` (you see them go) and hurt everything within `splash` of where they
land. `VERSUS` says how much of each weapon gets through each armour: shells do well against
buildings and light plate, badly against soldiers in the open. A reach of 9 is more than a turret's,
so a mortar can knock one down from where it can't shoot back; but its sight is only 6, so it needs
someone further forward to see for it.

To make it, a factory has to list it among what it `builds`. The kinds are a dict, so a copy with
the mortar and a changed factory is this game's rules:

```python
def kinds() -> dict[str, UnitKind]:
    found = dict(KINDS)
    found["mortar"] = MORTAR
    found["factory"] = replace(KINDS["factory"], builds=KINDS["factory"].builds + ("mortar",))
    return found
```

It looks like a tank up close (`look_for` works a look out from what a kind is: a vehicle with a
gun) and it sounds like one when it fires, since its weapon is a shell.

## The mission

A `Mission` is a map, objectives, triggers and a briefing, all plain data.

```python
[Objective("hold", "survive", "Hold the south bank for four minutes", amount=240),
 Objective("yard", "protect", "Keep your yard standing", tag="yard"),
 Objective("camp", "destroy", "Burn their camp on the north bank", tag="camp", optional=True)]
```

A `survive` objective is done when its seconds have gone by; a `protect` one fails if what's tagged
is lost, and so does the mission; a `destroy` one is done when everything tagged is gone. An
`optional` objective doesn't have to be done to win. The mission is won when every objective that
isn't optional is done.

A trigger waits for something (`when`) and then does something (`then`). `{"every": 45}` fires every
45 seconds, so the raiders come in waves:

```python
def wave(n: int) -> dict:
    return {"spawn": {"kind": "soldier", "team": 2, "at": [24, 1], "count": n, "attack": [24, 12]}}

[Trigger({"time": 2}, [{"say": "They'll come over the bridge. Your mortar outranges them: keep it back."}]),
 Trigger({"every": 45}, [{"say": "Here they come!"}, wave(6)], "waves"),
 Trigger({"time": 200}, [{"say": "Tanks on the north road!"},
                         {"spawn": {"kind": "tank", "team": 2, "at": [24, 1], "count": 2, "attack": [10, 13]}}]),
 Trigger({"done": "camp"}, [{"say": "The camp's burning. The council sends money."},
                            {"give": {"team": 1, "amount": 1000}}])]
```

A spawned group attack-moves to where it's sent, so it fights its way to the bridge. Other triggers
wait for a unit to enter an area, something tagged to be destroyed, an objective done or failed, or
a side to have fewer than so many units; and they can reveal hidden objectives, complete or fail
them, or win or lose outright.

The mission carries its rules, so the mortar is in it wherever it's played:

```python
Mission(TITLE, battle(), objectives, triggers, briefing, 1, {}, rules=rules_to_data(kinds(), VERSUS))
```

The `1` is the player's side and `{}` the computer's sides and levels: none here, since the waves
come from the triggers. Ember Front's third mission gives the computer a side at level 2 instead,
and it builds and attacks as you do.

## Playing it

The strategy lab's scene plays a mission. `lab=False` turns off the lab's own tools (free soldiers,
watching the computer play, fog off), and `on_over` is told once when it's won or lost:

```python
def play(records: Stats | None = None, sounds=None) -> RtsScene:
    records = records if records is not None else Stats("emberford")

    def over(result: str, seconds: float) -> None:
        if result == "won":
            records.best("time", round(seconds, 1), lower=True)
            records.save()
    return RtsScene(mission=mission(), lab=False, on_over=over, sounds=sounds, title=TITLE)
```

It opens on the briefing, paused; enter starts it. `GameSettings().sounds` is the player for the
battle's sounds at the saved effects volume: every shot, hit and death has one, made by the synth.

## A skirmish on the same map

A skirmish is a map with the computer playing the other side. Give their side a yard and a refinery
(they'll build the rest) and some money, and the scene's `level` says how well it plays, 1 to 5:

```python
def skirmish(level: int = 2, sounds=None) -> RtsScene:
    found = kinds()
    camp = battle()
    camp.things += [Placed("yard", 2, 38, 2), Placed("refinery", 2, 6, 4)]
    camp.money[2] = 1200
    return RtsScene(make=lambda: camp.field(found, VERSUS), level=level, lab=False, sounds=sounds,
                    title=f"{TITLE} · skirmish")
```

`make` is called for a new field each time the battle starts (and again when `r` starts it over).
You win when their last building falls.

## Files for the editors

`--save` writes the map, the rules and the mission:

```python
save_map(folder / "map.json", battle())
save_rules(folder / "rules.json", kinds(), VERSUS)
save_mission(folder / "mission.json", mission())
```

`hearthglyph rtsmap emberford/map.json emberford/rules.json` opens the map in the map editor with
the mortar to put down, and `g` plays it. `hearthglyph unitedit emberford/rules.json` opens the
rules: change the mortar's reach and it works out again who beats whom. `hearthglyph mission
emberford/mission.json` plays the mission.

## Testing it

A test can let the computer play your side and check the mission can be won, and that it's lost if
you do nothing:

```python
run = MissionRun(m, seed=2)
you = Commander(run.field, 1, 3, seed=3)
while not run.result and run.field.time < 400:
    run.step(1 / 30)
    you.update(1 / 30)
assert run.result == "won"
```

`MissionRun` is the mission without a screen: `step` moves it on, and `result` is `"won"` or
`"lost"` with `why`. The tutorial's test in `tests/test_examples.py` does both, and plays the scene
headless to check the best time is kept.
