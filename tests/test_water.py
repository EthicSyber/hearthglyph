import json

import pytest

from hearthglyph.bench.rtsmapedit import RtsMapEditor
from hearthglyph.bench.unitedit import UnitEditor
from hearthglyph.engine.rts import KINDS, MOVES, BattleMap, Field, Placed, UnitKind
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key

SEA = ["####################",
       "#.........~~~~.....#",
       "#.........~~~~.....#",
       "#.........~~~~.....#",
       "#.........~~~~.....#",
       "#.........--~~.....#",
       "####################"]


def run(f, seconds):
    for _ in range(int(seconds * 30)):
        f.step(1 / 30)


def harbour():
    f = Field(SEA, fog=False)
    f.money[1] = 5000
    f.add("yard", 1, 1, 1)
    f.add("plant", 1, 1, 4)
    f.add("refinery", 1, 4, 1)
    return f


def test_ways_of_moving():
    assert MOVES == ("land", "water", "both")
    assert KINDS["gunboat"].moves == "water" and KINDS["hover"].moves == "both" and KINDS["soldier"].moves == "land"
    assert KINDS["shipyard"].shore and "shipyard" in KINDS["yard"].builds
    assert UnitKind.from_data(KINDS["gunboat"].to_data()) == KINDS["gunboat"]
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", moves="air")
    f = Field(SEA, fog=False)
    assert f.walkable(10, 1, "water") and not f.walkable(10, 1) and not f.walkable(3, 1, "water")
    assert f.walkable(10, 5) and f.walkable(10, 5, "water")      # shallows: both
    assert f.walkable(3, 1, "both") and f.walkable(12, 1, "both")
    with pytest.raises(HearthValueError):
        f.add("gunboat", 1, 3, 1)
    with pytest.raises(HearthValueError):
        f.add("soldier", 1, 12, 1)


def test_shipyards_by_the_water_launch_ships():
    f = harbour()
    f.ready[1] = ["shipyard", "shipyard"]
    assert f.can_place(1, "shipyard", 4, 4) == "it must stand by water"
    yard = f.place(1, "shipyard", 7, 3)
    assert f.on_shore(7, 3, (3, 2))
    assert f.produce(yard, "gunboat") == "" and f.produce(yard, "hover") == ""
    run(f, 20)
    boat = next(u for u in f.units if u.kind.name == "gunboat")
    hover = next(u for u in f.units if u.kind.name == "hover")
    assert f.walkable(*boat.cell, "water") and not f.walkable(*boat.cell)
    f.command([boat, hover], "move", at=(16.5, 3.5))              # the far shore
    run(f, 10)
    assert hover.cell == (16, 3)                                   # over the water and up the bank
    assert boat.cell[0] == 13 and f.walkable(*boat.cell, "water")  # as near as the water goes


def test_ships_shell_the_shore_and_soldiers_cannot_follow():
    f = Field(SEA, fog=False)
    boat = f.add("gunboat", 1, 12, 2)
    s = f.add("soldier", 2, 15, 2)
    f.command([boat], "attack", target=s)
    f.command([s], "attack", target=boat)
    run(f, 12)
    assert not s.alive and boat.hp == boat.kind.hp
    walker = f.add("soldier", 2, 3, 2)
    f.command([walker], "move", at=(12.5, 2.5))
    run(f, 6)
    assert walker.cell[0] <= 9                                    # stops at the water's edge


def test_maps_with_water_between():
    m = BattleMap(SEA, [Placed("plant", 1, 1, 1), Placed("plant", 2, 16, 1)])
    m.rows = [r.replace("-", "~") for r in m.rows]
    assert "sides 1 and 2 can't reach each other" not in m.problems()        # ships could
    land_only = {k: v for k, v in KINDS.items() if v.moves == "land"}
    assert "sides 1 and 2 can't reach each other" in m.problems(land_only)
    m.things += [Placed("shipyard", 1, 4, 3), Placed("gunboat", 1, 10, 2), Placed("gunboat", 2, 3, 3)]
    assert m.problems()[-3:-1] == ["side 1's shipyard at 4,3 must stand by water", "side 2's gunboat at 3,3 is on grass"]
    m.things[2] = Placed("shipyard", 1, 7, 3)
    m.things.pop()
    assert m.problems() == ["there's nothing to harvest"]


def test_editors_know_about_water(tmp_path):
    path = tmp_path / "rules.json"
    ed = UnitEditor(path)
    app = App(ed, headless=(120, 34))
    ed.row = [u["name"] for u in ed.items].index("gunboat")
    press_keys = ["right"]
    for k in press_keys:
        app.feed(Key.parse(k))
    app.step(dt=0)
    moves = next(f for f in ed.fields("units") if f.key == "moves")
    assert ed.value(moves) == "water"
    assert ed.set_value(moves, "both") and ed.rules()[0]["gunboat"].moves == "both"
    ed.which, ed.row = 1, [b["name"] for b in ed.lists["buildings"]].index("shipyard")
    shore = next(f for f in ed.fields("buildings") if f.key == "shore")
    assert ed.value(shore) is True
    ed.save()
    assert json.loads(path.read_text(encoding="utf-8"))["kinds"][
        [k["name"] for k in json.loads(path.read_text(encoding="utf-8"))["kinds"]].index("gunboat")]["moves"] == "both"
    ed.which, ed.row = 0, [u["name"] for u in ed.lists["units"]].index("gunboat")
    assert ed.set_value(moves, "water")
    trial = ed.trial()                                              # on shallows, so both can be there
    assert {t for row in trial.new_field().rows[1:-1] for t in row[1:-1]} == {"-"}
    m = RtsMapEditor()
    assert m.fits("gunboat", 43, 2) and not m.fits("gunboat", 30, 5)
    assert m.fits("hover", 43, 2) and m.fits("hover", 30, 5) and not m.fits("soldier", 43, 2)
