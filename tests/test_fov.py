"""Field of view (symmetric shadowcasting), line of sight, and Vision's memory of what was seen."""
import random

import pytest

from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import PixelCanvas
from hearthglyph.term.fov import REMEMBERED, UNKNOWN, VISIBLE, Vision, fov, line_of_sight
from hearthglyph.term.light import LightMap, Light, shadowcast

ROOMS = ["#####################",
         "#.........#.........#",
         "#..##.....#....#....#",
         "#..##...........#...#",
         "#.........#.........#",
         "#####.#######.#######",
         "#...................#",
         "#####################"]


def walls(rows):
    return lambda x, y: rows[y][x] == "#"


def picture(seen, rows, me):
    return ["".join("@" if (x, y) == me else (c if (x, y) in seen else " ") for x, c in enumerate(r))
            for y, r in enumerate(rows)]


def test_shadows_behind_pillars_and_through_doors():
    seen = fov(7, 3, 12, walls(ROOMS), len(ROOMS[0]), len(ROOMS))
    assert picture(seen, ROOMS, (7, 3)) == [
        "  #########          ",
        "   .......#          ",
        "    #.....#  ..#     ",
        "    #..@........#    ",
        "#.........#  ....... ",
        "#####.#####      ### ",
        "    .                ",
        "  ###                "]


def test_it_is_symmetric():
    rng = random.Random(4)
    for _ in range(12):
        w, h = 22, 16
        blocked = {(x, y) for x in range(w) for y in range(h) if rng.random() < 0.3}
        opaque = lambda x, y: (x, y) in blocked                                         # noqa: E731
        floors = [(x, y) for x in range(w) for y in range(h) if (x, y) not in blocked]
        a = rng.choice(floors)
        sees = fov(*a, 30, opaque, w, h)
        for b in floors:
            assert (b in sees) == (a in fov(*b, 30, opaque, w, h))


def test_radius_shapes_cones_and_bounds():
    open_ = lambda x, y: False                                                          # noqa: E731
    assert len(fov(5, 5, 0, open_)) == 1
    assert fov(5, 5, 2, open_, shape="square") == {(x, y) for x in range(3, 8) for y in range(3, 8)}
    assert fov(5, 5, 2, open_, shape="diamond") == {(x, y) for x in range(3, 8) for y in range(3, 8)
                                                     if abs(x - 5) + abs(y - 5) <= 2}
    circle = fov(10, 10, 6, open_)
    assert (16, 10) in circle and (10, 4) in circle and (15, 15) not in circle and len(circle) > 100
    east = fov(10, 10, 6, open_, cone=(0, 90))
    assert (16, 10) in east and (13, 12) in east and (4, 10) not in east and (10, 14) not in east
    south = fov(10, 10, 6, open_, cone=(90, 40))                                        # 90°: down the screen
    assert (10, 16) in south and (10, 4) not in south and (10, 10) in south
    edge = fov(0, 0, 5, open_, 3, 3)
    assert edge == {(x, y) for x in range(3) for y in range(3)}                         # nothing off the grid
    assert fov(-1, 0, 2, open_, 3, 3) == {(0, 0), (1, 0), (0, 1), (1, 1), (0, 2)}       # looking in from outside
    with pytest.raises(HearthValueError):
        fov(0, 0, 3, open_, shape="hex")
    with pytest.raises(HearthValueError):
        fov(0, 0, -1, open_)


def test_line_of_sight_is_the_same_both_ways():
    opaque = walls(ROOMS)
    assert line_of_sight((7, 3), (14, 4), opaque) and line_of_sight((14, 4), (7, 3), opaque)
    assert not line_of_sight((3, 1), (3, 4), opaque) and not line_of_sight((3, 4), (3, 1), opaque)  # a pillar
    assert line_of_sight((5, 4), (5, 6), opaque)                                        # through the door
    assert not line_of_sight((1, 4), (1, 6), opaque)
    assert line_of_sight((3, 3), (3, 3), opaque) and line_of_sight((3, 3), (4, 4), opaque)


def test_vision_remembers_what_it_saw(tmp_path):
    v = Vision(len(ROOMS[0]), len(ROOMS))
    opaque = walls(ROOMS)
    v.look(2, 1, 5, opaque)
    assert v.state(2, 1) == VISIBLE and v.state(18, 1) == UNKNOWN and v.is_seen(1, 1)
    v.remember_visible(lambda x, y: ROOMS[y][x])
    first = set(v.visible)
    v.look(17, 6, 5, opaque)
    assert v.state(2, 1) == REMEMBERED and v.state(17, 6) == VISIBLE and v.recall(2, 1) == "."
    assert v.count() == len(first | v.visible)
    v.look(5, 6, 3, opaque, add=True)                                                   # a second viewer
    assert v.is_visible(17, 6) and v.is_visible(5, 6)
    assert v.tint("#c8b090", 17, 6) == "#c8b090" and v.tint("#c8b090", 19, 1) is None
    faded = v.tint("#c8b090", 2, 1)
    assert faded not in (None, "#c8b090")
    back = Vision.from_data(v.to_data())
    assert set(back.seen()) == set(v.seen()) and back.recall(2, 1) == "." and back.visible == set()
    v.forget([(2, 1)])
    assert v.state(2, 1) == UNKNOWN and v.recall(2, 1) is None
    v.reveal_all()
    assert v.count() == len(ROOMS) * len(ROOMS[0])
    v.forget()
    assert v.count() == 0 and not v.visible
    with pytest.raises(CorruptSaveError):
        Vision.from_data({"width": 2, "height": 2, "seen": "nope"})
    with pytest.raises(CorruptSaveError):
        Vision.from_data({"width": 9, "height": 9, "seen": Vision(2, 2).to_data()["seen"]})


def test_vision_shades_a_pixel_canvas():
    v = Vision(3, 1)
    v.reveal([(1, 0)])
    v.visible = {(0, 0)}
    c = PixelCanvas(6, 2, fill="#c8b090")
    v.shade(c, cell=2, fog="#000000")
    assert c.get(0, 0) == "#c8b090" and c.get(1, 1) == "#c8b090"                         # in view
    assert c.get(2, 0) not in ("#c8b090", "#000000") and c.get(3, 1) == c.get(2, 0)      # remembered
    assert c.get(4, 0) == "#000000" and c.get(5, 1) == "#000000"                         # never seen


def test_it_works_with_the_engines_tiles():
    from hearthglyph.engine import Tiles
    tiles = Tiles(["#######", "#.....#", "#.#...#", "#######"])
    seen = fov(1, 1, 6, tiles.solid_at, tiles.width, tiles.height)
    assert (5, 2) in seen and (1, 2) in seen and (3, 2) in seen and (3, 3) not in seen   # the wall behind the post


def test_lights_cast_the_same_shadows():
    opaque = walls(ROOMS)
    assert shadowcast(7, 3, 8, opaque, len(ROOMS[0]), len(ROOMS)) == fov(7, 3, 8, opaque, len(ROOMS[0]), len(ROOMS))
    lm = LightMap(len(ROOMS[0]), len(ROOMS))
    lm.add(Light(7, 3, 9, "#ffffff"), opaque=opaque)
    assert lm.level(8, 3) > 0.5 and lm.level(2, 3) == 0                                  # behind the pillar
