import json

import pytest

from hearthglyph.bench.rts_ui import RtsScene, price
from hearthglyph.engine.rts import (KINDS, MONEY, RESOURCES, TERRAINS, Field, Resource, UnitKind, resources_from_data,
                                    rules_to_data, skirmish)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App

ROWS = ["##############",
        "#............#",
        "#.**......&&.#",
        "#.**......&&.#",
        "#............#",
        "#.....$$.....#",
        "##############"]


def run(f, seconds):
    for _ in range(int(seconds * 30)):
        f.step(1 / 30)


def test_resources_as_data():
    assert {r.store for r in RESOURCES.values()} == {MONEY, "crystal"} and RESOURCES["gold"].worth == 3
    for r in RESOURCES.values():
        assert Resource.from_data(json.loads(json.dumps(r.to_data()))) == r
    data = rules_to_data(KINDS, resources=RESOURCES)
    assert resources_from_data(data) == RESOURCES and resources_from_data({"kinds": []}) == RESOURCES
    with pytest.raises(HearthValueError):
        Resource("odd", worth=0)
    with pytest.raises(CorruptSaveError):
        resources_from_data({"resources": [{"name": "a"}, {"name": "a"}]})
    assert TERRAINS["&"].yields == "crystal" and TERRAINS["$"].yields == "gold" and TERRAINS["*"].yields == "ore"


def test_kinds_with_other_costs():
    lancer = KINDS["lancer"]
    assert lancer.price == {MONEY: 400, "crystal": 100} and lancer.to_data()["costs"] == {"crystal": 100}
    assert UnitKind.from_data(lancer.to_data()) == lancer
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", costs={"crystal": -5})
    with pytest.raises(HearthValueError):
        UnitKind("x", "x", costs={MONEY: 5})
    f = skirmish(fog=False)
    factory = f.add("factory", 1, 14, 22)
    assert f.why_not(1, "lancer", factory) == "needs 100 more crystal"
    f.give(1, "crystal", 150)
    assert f.stores(1) == {MONEY: 1500, "crystal": 150} and f.held(1, "crystal") == 150
    assert f.produce(factory, "lancer") == ""
    assert f.stores(1) == {MONEY: 1100, "crystal": 50}
    f.cancel(factory)
    assert f.stores(1) == {MONEY: 1500, "crystal": 150}


def test_harvesters_dig_what_they_find_and_bring_it_to_its_store():
    f = Field(ROWS, fog=False)
    assert f.deposits[2, 2] == 500 and f.deposits[10, 2] == 300 and f.deposits[6, 5] == 200
    assert f.yields(10, 2) == "crystal" and f.yields(1, 1) == ""
    f.add("refinery", 1, 6, 1)
    h = f.add("harvester", 1, 6, 4)
    f.command([h], "harvest")
    heard = []
    f.on_event = lambda name, data: heard.append(data) if name == "delivered" else None
    run(f, 20)
    assert heard and all(d["resource"] == "ore" for d in heard)      # money first
    assert f.money[1] == 100 * len(heard)
    f.command([h], "harvest", at=(10.5, 2.5))                     # sent to the crystal
    heard.clear()
    run(f, 25)
    assert heard and heard[-1]["resource"] == "crystal" and f.held(1, "crystal") >= 100
    f.command([h], "harvest", at=(6.5, 5.5))                      # and the gold: three a load
    heard.clear()
    run(f, 25)
    gold = [d for d in heard if d["resource"] == "gold"]
    assert gold and gold[0]["amount"] == 300 and gold[0]["store"] == MONEY


def test_harvesters_and_refineries_that_only_take_some():
    kinds = {**KINDS, "picker": UnitKind("picker", "p", hp=50, speed=3, damage=0, carry=50, gather=25,
                                         digs=("crystal",)),
             "silo": UnitKind("silo", "S", speed=0, damage=0, size=(2, 2), refinery=True, digs=("crystal",))}
    assert kinds["picker"].takes("crystal") and not kinds["picker"].takes("ore")
    f = Field(ROWS, kinds=kinds, fog=False)
    f.add("silo", 1, 6, 1)
    p = f.add("picker", 1, 3, 4)                                 # nearer the ore, but it won't dig ore
    f.command([p], "harvest")
    run(f, 25)
    assert f.held(1, "crystal") >= 50 and f.money.get(1, 0) == 0
    h = f.add("harvester", 1, 3, 4)
    f.command([h], "harvest")
    run(f, 12)
    assert h.load == h.kind.carry and h.carrying == "ore" and f.money.get(1, 0) == 0   # nowhere takes ore


def test_the_lab_shows_stores_prices_and_sends_harvesters():
    scene = RtsScene()
    app = App(scene, headless=(110, 32))
    f = scene.field
    assert price(f, KINDS["lancer"]) == "$400 ◆100"
    factory = f.add("factory", 1, 14, 22)
    scene.sel.clear()
    scene.sel.add([factory])
    app.step(dt=0)
    text = app.screen.front.text()
    assert "◆ 0 crystal" in text and "$400 ◆100" in text
    h = next(u for u in f.units if u.kind.name == "harvester" and u.team == 1)
    scene.sel.clear()
    scene.sel.add([h])
    scene.smart((52.5, 2.5))                                     # crystal up north
    assert h.order.kind == "harvest" and h.order.at == (52.5, 2.5)
    scene.smart((30.5, 20.5))                                    # plain ground: a move
    assert h.order.kind == "move"
    f.deposits[(10, 30)] = 0
    app.step(dt=0)
    assert f.yields(10, 30) == ""
