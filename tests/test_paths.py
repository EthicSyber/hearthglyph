"""Pathfinding: A*, Dijkstra maps, fleeing, flow fields, flanking, and the gallery."""
from __future__ import annotations

import random

import pytest

from hearthglyph.bench.paths_ui import PAGES, PathsScene
from hearthglyph.engine.paths import UNREACHED, DijkstraMap, FlowField, Grid, astar, chase_step, flank, path_cost
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key, Mouse

ROOM = ["#########",
        "#.......#",
        "#.###.#.#",
        "#...#.#.#",
        "#.#.#...#",
        "#########"]


def random_grid(seed: int, diagonal: bool) -> Grid:
    rng = random.Random(seed)
    rows = ["#" * 30] + ["#" + "".join("#" if rng.random() < 0.28 else rng.choice("..~") for _ in range(28)) + "#"
                         for _ in range(14)] + ["#" * 30]
    return Grid.from_rows(rows, costs={"~": 3}, diagonal=diagonal)


@pytest.mark.parametrize("diagonal", [False, True])
def test_astar_finds_the_cheapest_way(diagonal):
    """On random maps with slow cells, A*'s path costs exactly what a Dijkstra map says."""
    for seed in range(4):
        g = random_grid(seed, diagonal)
        cells = list(g.cells())
        rng = random.Random(seed)
        goal = rng.choice(cells)
        dmap = DijkstraMap(g, [goal])
        for _ in range(25):
            start = rng.choice(cells)
            path = astar(g, start, goal)
            if dmap.at(*start) == UNREACHED:
                assert path is None
                continue
            assert path[0] == start and path[-1] == goal
            for (ax, ay), (bx, by) in zip(path, path[1:]):
                assert max(abs(ax - bx), abs(ay - by)) == 1 and g.walkable(bx, by)
                if not diagonal:
                    assert abs(ax - bx) + abs(ay - by) == 1
                else:                                     # never through a wall's corner
                    assert g.walkable(bx, ay) and g.walkable(ax, by)
            assert path_cost(g, path) == pytest.approx(dmap.at(*start))
            down = dmap.path(*start)
            assert down[-1] == goal and path_cost(g, down) == pytest.approx(dmap.at(*start))


def test_grids_and_the_odd_cases():
    g = Grid.from_rows(ROOM)
    assert g.width == 9 and g.height == 6 and not g.walkable(0, 0) and g.walkable(1, 1)
    assert astar(g, (1, 1), (1, 1)) == [(1, 1)]
    assert astar(g, (1, 1), (0, 0)) is None                       # a wall
    assert astar(g, (1, 1), (3, 3)) is not None
    g.set(1, 2, False)
    assert astar(g, (1, 1), (1, 3)) is None                        # walled in
    g.set(1, 2, True)
    assert astar(g, (1, 1), (1, 3)) == [(1, 1), (1, 2), (1, 3)]
    assert astar(g, (1, 1), (5, 1), blocked={(3, 1)}) is None      # (the only way, blocked)
    assert astar(g, (1, 1), (7, 4), limit=3) is None
    assert chase_step(g, (1, 1), (5, 1)) == (2, 1)
    with pytest.raises(HearthValueError):
        Grid(0, 3, lambda x, y: True)
    with pytest.raises(HearthValueError):
        DijkstraMap(g, [(1, 1)]).flee(0)

    class Tiles:                                                   # anything with solid_at and a size
        width, rows = 4, ["....", ".##.", "...."]

        def solid_at(self, x, y):
            return self.rows[y][x] == "#"
    t = Grid.from_tiles(Tiles())
    assert not t.walkable(1, 1) and astar(t, (0, 1), (3, 1)) is not None


def test_fleeing_goes_round_and_out_of_dead_ends():
    rows = ["###########",
            "#.........#",
            "#.#######.#",
            "#.#.....#.#",
            "#.#.###.#.#",
            "#...#...#.#",
            "#####.###.#",
            "#.........#",
            "###########"]
    g = Grid.from_rows(rows)
    hunter = (3, 5)
    toward = DijkstraMap(g, [hunter])
    away = toward.flee()
    here = (4, 3)                                                  # in the pocket beside the hunter
    for _ in range(30):
        nxt = away.step(*here, blocked={hunter})
        if nxt is None:
            break
        here = nxt
    assert toward.at(*here) >= 12                                  # far round the loop, not stuck in the pocket
    both = DijkstraMap.combine((toward, 1.0), (DijkstraMap(g, [(9, 7)]), 2.0))
    assert both.at(9, 7) == toward.at(9, 7)


def test_flow_fields_and_flanking():
    g = Grid.from_rows(["###########",
                        "#.........#",
                        "#.###.###.#",
                        "#.#.....#.#",
                        "#.###.###.#",
                        "#.........#",
                        "###########"])
    field = FlowField(g, [(5, 3)])
    assert field.direction(5, 3) == (0, 0)
    x, y = 1, 1
    for _ in range(20):                                            # follow the arrows home
        dx, dy = field.direction(x, y)
        x, y = x + dx, y + dy
    assert (x, y) == (5, 3) and field.towards(1.5, 1.5) != (0.0, 0.0)
    maps = flank(g, (5, 3), [(1, 1), (1, 1)])
    first = maps[0].path(1, 1)
    second = maps[1].path(1, 1)
    assert first[-1] == second[-1] == (5, 3) and first[1:4] != second[1:4]   # different ways round


def test_the_gallery():
    scene = PathsScene()
    app = App(scene, headless=(100, 24))
    app.step(dt=0)
    for page in range(len(PAGES)):
        app.feed(Key(str(page + 1)))
        app.step(dt=0)
        assert scene.page == page and app.screen.front.text().count(f"{page + 1} {PAGES[page]}") == 1
        for k in ("left", "left", "up", ".", "."):
            app.feed(Key(k))
            app.step(dt=0)
        assert scene.turns == 5
    app.feed(Key("1"))
    app.step(dt=0)
    before = [len(r) for r in scene.routes]
    for _ in range(3):
        scene.turn()
    assert sum(len(r) for r in scene.routes) < sum(before)         # the hunters close in
    for k in ("m", "f", "d", "t"):
        app.feed(Key(k))
    app.step(dt=0)
    turns = scene.turns
    for _ in range(5):
        app.step(dt=0.1)
    assert scene.diagonal and scene.shown_flow is not None and scene.turns >= turns + 2
    x, y = scene._ox + 2 * 2, scene._oy + 1
    app.feed(Mouse(x, y, "left", "press"))
    app.step(dt=0)
    assert not scene.g.walkable(2, 1)
    from hearthglyph.__main__ import _scene, build_parser
    got, _ = _scene("paths", build_parser().parse_args(["paths"]))
    assert isinstance(got, PathsScene)
