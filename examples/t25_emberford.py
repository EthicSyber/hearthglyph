"""Tutorial 25: real-time strategy, the bridge at Emberford.

Raiders are coming down from the north to take the one bridge over the Ember. Hold the south bank
for four minutes while they come in waves, and keep your yard standing; if you can, cross and burn
their camp. Your mortar, a unit of this tutorial's own, lobs shells over the river from well back.

    python examples/t25_emberford.py                 # the mission
    python examples/t25_emberford.py --skirmish 3    # the same map, a skirmish against level 3
    python examples/t25_emberford.py --save emberford    # the map, the rules and the mission as files
    python examples/t25_emberford.py --edit          # the map editor on emberford/map.json
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.engine import Stats
from hearthglyph.engine.mission import Mission, Objective, Trigger, save_mission
from hearthglyph.engine.rts import KINDS, VERSUS, BattleMap, Placed, UnitKind, rules_to_data, save_map, save_rules
from hearthglyph.term import App

TITLE = "The bridge at Emberford"
HERE = Path("emberford")

# ----------------------------------------------------------------------- the map, as text
MAP = [
    "################################################",
    "#****......TTTT.................,,,,,..........#",
    "#*****....TTTTTT...............,,,,,,,.........#",
    "#****......TTTT.................,,,,,..........#",
    "#..............................................#",
    "#......................==......................#",
    "#......................==..............TTT.....#",
    "#~~~~~~~~~~~~~~~~~~~~~~==~~~~~~~~~~~~~~~~~~~~~~#",
    "#~~~~~~~~~~~~~~~~~~~~~~==~~~~~~~~~~~~~~~~~~~~~~#",
    "#......................==......................#",
    "#....TTT...............==......................#",
    "#......................==..............****....#",
    "#.....................................******...#",
    "#......................................****....#",
    "#..............................................#",
    "#..............................................#",
    "################################################",
]


def battle() -> BattleMap:
    """The map, with your base on the south bank and their camp on the north."""
    things = [
        Placed("yard", 1, 8, 12, tag="yard"), Placed("plant", 1, 12, 12), Placed("barracks", 1, 16, 12, (23.5, 10.5)),
        Placed("refinery", 1, 33, 12), Placed("mortar", 1, 20, 14),
        *[Placed("soldier", 1, 21 + i, 10) for i in range(4)], Placed("ranger", 1, 21, 11), Placed("ranger", 1, 26, 11),
        Placed("barracks", 2, 30, 2, (24.5, 5.5), tag="camp"), Placed("turret", 2, 28, 4, tag="camp"),
        *[Placed("soldier", 2, 22 + i, 3) for i in range(3)],
    ]
    return BattleMap(MAP, things, {1: 1200, 2: 0}, "Emberford", "A river with one bridge, a base on each bank.")


# ----------------------------------------------------------------------- a unit of our own
MORTAR = UnitKind("mortar", "w", hp=90, speed=2.2, reach=9.0, damage=30, every=3.5, sight=6, cost=500, time=10,
                  needs=("factory",), weapon="shell", armour="light", shot_speed=10, splash=0.8, role="vehicle",
                  title="Mortar", about="Lobs shells a long way; slow, thin-skinned, no good up close.")


def kinds() -> dict[str, UnitKind]:
    """hearthglyph's own kinds, the mortar, and a factory that makes it."""
    found = dict(KINDS)
    found["mortar"] = MORTAR
    found["factory"] = replace(KINDS["factory"], builds=KINDS["factory"].builds + ("mortar",))
    return found


# ----------------------------------------------------------------------- the mission
def wave(n: int) -> dict:
    """``n`` raiders sent at the bridge."""
    return {"spawn": {"kind": "soldier", "team": 2, "at": [24, 1], "count": n, "attack": [24, 12]}}


def mission() -> Mission:
    return Mission(
        TITLE, battle(),
        [Objective("hold", "survive", "Hold the south bank for four minutes", amount=240),
         Objective("yard", "protect", "Keep your yard standing", tag="yard"),
         Objective("camp", "destroy", "Burn their camp on the north bank", tag="camp", optional=True)],
        [Trigger({"time": 2}, [{"say": "They'll come over the bridge. Your mortar outranges them: keep it back."}]),
         Trigger({"every": 45}, [{"say": "Here they come!"}, wave(6)], "waves"),
         Trigger({"time": 120}, [{"say": "Rangers with this lot!"},
                                 {"spawn": {"kind": "ranger", "team": 2, "at": [24, 1], "count": 4, "attack": [24, 12]}}]),
         Trigger({"time": 200}, [{"say": "Tanks on the north road!"},
                                 {"spawn": {"kind": "tank", "team": 2, "at": [24, 1], "count": 2, "attack": [10, 13]}}]),
         Trigger({"done": "camp"}, [{"say": "The camp's burning. The council sends money."},
                                    {"give": {"team": 1, "amount": 1000}}])],
        "Raiders are coming down to take the bridge at Emberford. Hold the south bank for four minutes, "
        "and keep your yard standing. If you can, cross and burn their camp.",
        1, {}, rules=rules_to_data(kinds(), VERSUS))


# ----------------------------------------------------------------------- playing
def play(records: Stats | None = None, sounds=None) -> RtsScene:
    """The mission, its best time kept."""
    records = records if records is not None else Stats("emberford")

    def over(result: str, seconds: float) -> None:
        if result == "won":
            records.best("time", round(seconds, 1), lower=True)
            records.save()
    return RtsScene(mission=mission(), lab=False, on_over=over, sounds=sounds, title=TITLE)


def skirmish(level: int = 2, sounds=None) -> RtsScene:
    """The same map as a skirmish: the computer builds up their side and comes for you."""
    found = kinds()
    camp = battle()
    camp.things += [Placed("yard", 2, 38, 2), Placed("refinery", 2, 6, 4)]
    camp.money[2] = 1200
    return RtsScene(make=lambda: camp.field(found, VERSUS), level=level, lab=False, sounds=sounds,
                    title=f"{TITLE} · skirmish")


def save(folder: Path = HERE) -> list[Path]:
    """The map, the rules and the mission as files the editors open."""
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / "map.json", folder / "rules.json", folder / "mission.json"]
    save_map(paths[0], battle())
    save_rules(paths[1], kinds(), VERSUS)
    save_mission(paths[2], mission())
    return paths


def main() -> None:
    from hearthglyph.engine import GameSettings
    if "--save" in sys.argv:
        at = sys.argv.index("--save")
        for path in save(Path(sys.argv[at + 1]) if len(sys.argv) > at + 1 else HERE):
            print(f"wrote {path}")
        return
    if "--edit" in sys.argv:
        from hearthglyph.bench.rtsmapedit import RtsMapEditor
        if not (HERE / "map.json").exists():
            save()
        App(RtsMapEditor(HERE / "map.json", HERE / "rules.json"), title=f"{TITLE} · map editor").run()
        return
    sounds = GameSettings().sounds
    if "--skirmish" in sys.argv:
        at = sys.argv.index("--skirmish")
        level = int(sys.argv[at + 1]) if len(sys.argv) > at + 1 and sys.argv[at + 1].isdigit() else 2
        App(skirmish(level, sounds), fps=30, title=TITLE).run()
        return
    App(play(sounds=sounds), fps=30, title=TITLE).run()


if __name__ == "__main__":
    main()
