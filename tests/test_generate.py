import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.genlab import EXAMPLES, KINDS, SETTINGS, GenLab
from hearthglyph.engine import generate as gen
from hearthglyph.engine.paths import Grid, astar
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key


def test_rooms_are_seeded_and_all_joined():
    a, b = gen.rooms(60, 22, seed=7), gen.rooms(60, 22, seed=7)
    assert a.rows == b.rows and a.rooms == b.rooms
    assert gen.rooms(60, 22, seed=8).rows != a.rows
    assert len(a.rooms) >= 4 and all(len(r) == 60 for r in a.rows) and len(a.rows) == 22
    assert len(gen.regions(a.rows)) == 1                       # every room can be reached
    for r in a.rooms:
        assert all(a.at(x, y) == gen.FLOOR for x, y in r.cells())
    assert a.start and a.exit and astar(Grid.from_rows(a.rows), a.start, a.exit)
    assert all(row[0] == "#" and row[-1] == "#" for row in a.rows)
    with pytest.raises(HearthValueError):
        gen.rooms(4, 4)


def test_caves_keep_one_or_join_them():
    one = gen.caves(60, 22, seed=3)
    assert len(gen.regions(one.rows)) == 1 and one.start != one.exit
    joined = gen.caves(60, 22, seed=3, keep="join")
    assert len(gen.regions(joined.rows)) == 1
    assert joined.count(".") >= one.count(".")
    many = gen.caves(60, 22, seed=3, keep="all")
    assert len(gen.regions(many.rows)) > 1
    assert gen.caves(40, 15, seed=1).rows == gen.caves(40, 15, seed=1).rows
    with pytest.raises(HearthValueError):
        gen.caves(40, 15, keep="some")


def test_terrain_and_noise():
    land = gen.terrain(60, 20, seed=11, island=0.9)
    assert land.rows == gen.terrain(60, 20, seed=11, island=0.9).rows
    edge = land.rows[0] + land.rows[-1]
    assert set(edge) <= set("~-")                              # an island: sea round the edge
    assert land.count(".T") > 0
    assert set("".join(land.rows)) <= {c for _, a, b in gen.BIOMES for c in (a, b)}
    for x, y in ((0.0, 0.0), (3.7, 1.2), (10.5, 9.9)):
        assert 0 <= gen.value_noise(x, y, 4) <= 1 and 0 <= gen.fractal(x, y, 4) <= 1
    assert abs(gen.value_noise(2.0, 2.0) - gen.value_noise(2.01, 2.0)) < 0.05


def test_wfc_follows_its_example():
    ex = EXAMPLES["islands"]
    rules = gen.learn(ex, 2)
    m = gen.wfc(rules, 30, 10, seed=2)
    assert m.rows == gen.wfc(ex, 30, 10, seed=2, n=2).rows
    seen = {tuple(p) for p in rules.patterns}
    for y in range(m.height - 1):                              # every 2×2 window was in the example
        for x in range(m.width - 1):
            assert (m.rows[y][x:x + 2], m.rows[y + 1][x:x + 2]) in seen
    assert set("".join(m.rows)) <= set("".join(ex))
    with pytest.raises(HearthValueError):
        gen.learn(["ab", "abc"])


def test_place_and_ends():
    m = gen.rooms(50, 20, seed=4)
    gen.place(m, {"r": 3, "$": 5})
    assert m.count("r") == 3 and m.count("$") == 5
    assert m.at(*m.start) not in "r$"
    sx, sy = m.start
    for y, row in enumerate(m.rows):
        for x, ch in enumerate(row):
            if ch in "r$":
                assert abs(x - sx) + abs(y - sy) >= 3


def test_genlab():
    lab = GenLab(seed=5)
    app = App(lab, headless=(100, 30))
    app.step(dt=0)
    assert lab.size == (73, 27) and "seed 5" in app.screen.front.text()
    assert lab.map is not None and lab.map.kind == "rooms"
    rows = list(lab.map.rows)
    app.feed(Key("space"))
    app.step(dt=0)
    assert lab.seed == 6 and lab.map.rows != rows
    app.feed(Key("b"))
    app.step(dt=0)
    assert lab.map.rows == rows
    app.feed(Key("right"))                                     # smallest 4 → 5
    app.step(dt=0)
    assert lab.values["rooms"]["smallest"] == 5 and "smallest=5" in lab.python()
    for i, kind in enumerate(KINDS):
        app.feed(Key(str(i + 1)))
        app.step(dt=0)
        assert lab.name == kind and lab.map is not None, lab.error
        for _ in range(len(SETTINGS[kind])):
            app.feed(Key("left"))
            app.feed(Key("down"))
        app.step(dt=0)
        assert lab.map is not None, lab.error
    app.feed(Key("p"))
    app.step(dt=0)
    code = lab.python()
    assert code.startswith("wfc(")
    got, _ = _scene("genlab", build_parser().parse_args(["genlab", "--seed", "3"]))
    assert isinstance(got, GenLab) and got.seed == 3


def test_genlab_python_makes_the_same_map():
    lab = GenLab(seed=9)
    lab.size = (50, 18)
    lab.kind = 1
    lab.values["caves"]["keep"] = "join"
    m = lab.make()
    assert eval(lab.python(), vars(gen)).rows == m.rows
