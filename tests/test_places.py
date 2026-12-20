import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.atlas_ui import AtlasScene
from hearthglyph.engine.paths import DijkstraMap, Grid
from hearthglyph.engine.places import (BRIDGE, CITY, NAME_STYLES, ROAD, TOWN, TRADES, Names, overworld,
                                       sign_name, town)
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key


def test_names():
    for style, examples in NAME_STYLES.items():
        names = Names.style(style)
        got = names.many(15, 4)
        assert got == names.many(15, 4) and len(set(got)) == len(got)
        known = {e.lower() for e in examples}
        for n in got:
            assert n[0].isupper() and 4 <= len(n) <= 12 and n.lower() not in known
            assert not any(k.startswith(n.lower()) and len(k) - len(n) <= 2 for k in known)
    loose = Names.style("towns", order=2).many(30, 1)
    assert len(loose) == 30
    with pytest.raises(HearthValueError):
        Names(["Ab", "Cd"])
    with pytest.raises(HearthValueError):
        Names.style("robots")
    assert sign_name(3).startswith("The ") and sign_name(3) == sign_name(3)


def test_overworlds():
    w = overworld(70, 26, 5, towns=6)
    assert w.map.rows == overworld(70, 26, 5, towns=6).map.rows
    assert 2 <= len(w.towns) <= 6 and len({t.name for t in w.towns}) == len(w.towns)
    assert sum(t.size == 3 for t in w.towns) == (1 if len(w.towns) > 2 else 0)
    for t in w.towns:
        assert w.map.at(*t.at) == (CITY if t.size == 3 else TOWN) and w.town_at(*t.at) is t
    for a in w.towns:
        for b in w.towns:
            if a is not b:
                assert abs(a.at[0] - b.at[0]) + abs(a.at[1] - b.at[1]) >= 8
    # every town can be reached from the first along roads and bridges alone
    on_road = Grid.from_rows([("".join(c if c in ROAD + BRIDGE + TOWN + CITY else "#" for c in r)) for r in w.map.rows])
    reach = DijkstraMap(on_road, [w.towns[0].at])
    assert all(reach.at(*t.at) < float("inf") for t in w.towns)
    assert len(w.roads) == len(w.towns) - 1
    assert overworld(40, 15, 1, towns=0).towns == []


def test_towns():
    for size in (1, 2, 3):
        t = town("Emberley", 7, size)
        assert t.map.rows == town("Emberley", 7, size).map.rows and t.name == "Emberley"
        kinds = [b.kind for b in t.buildings]
        assert kinds[0] == "inn" and "home" in kinds
        assert [k for k in kinds if k != "home"] == list(TRADES[:len([k for k in kinds if k != "home"])])
        assert len({b.name for b in t.buildings}) == len(t.buildings)
        cells = set()
        for b in t.buildings:
            mine = set(b.room.cells())
            assert not mine & cells                          # buildings don't overlap
            cells |= mine
            assert t.map.at(*b.door) == "+"
            assert all(t.map.at(x, y) == "." for x, y in b.inside)
        walk = DijkstraMap(Grid.from_rows(t.map.rows, walls='#"'), [t.gate])
        for b in t.buildings:                                # every door reached by street
            assert walk.at(*b.door) < float("inf"), b
        assert t.find("inn") and not t.find("castle")
    assert len(town(seed=1, size=3).buildings) > len(town(seed=1, size=1).buildings)
    with pytest.raises(HearthValueError):
        town(size=4)


def test_the_atlas():
    scene = AtlasScene()
    app = App(scene, headless=(100, 28))
    app.step(dt=0)
    first = list(scene.names)
    assert first[0] in app.screen.front.text()
    for k in ("space", "right", "o"):
        app.feed(Key(k))
    app.step(dt=0)
    assert scene.names != first and scene.style == 1 and scene.order == 2
    assert scene.python() == f"Names.style('people', order=2).many(24, {scene.batch})"
    app.feed(Key("2"))
    app.feed(Key("down"))
    app.step(dt=0)
    t = scene.world.towns[1]
    assert t.name in app.screen.front.text() and scene.town.name == t.name
    app.feed(Key("enter"))
    app.feed(Key("down"))
    app.step(dt=0)
    assert scene.page == 2 and scene.building == 1 and scene.town.buildings[1].name in app.screen.front.text()
    assert scene.town.map.height <= 22                      # all of it on screen
    app.feed(Key("escape"))
    app.step(dt=0)
    assert scene.page == 1
    got, _ = _scene("atlas", build_parser().parse_args(["atlas"]))
    assert isinstance(got, AtlasScene)
