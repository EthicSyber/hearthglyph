"""Step 11a: the sector engine (hearthglyph.engine.sector) and its gallery."""
import math

import pytest

from hearthglyph.engine.sector import Camera, Level, Mover, SectorView
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App
from hearthglyph.term.pixels import PixelCanvas


def two_rooms(step=0.4, ceil2=3.0):
    lv = Level()
    a = lv.add_sector([(0, 0), (10, 0), (10, 10), (0, 10)], floor=0, ceil=3, wall="#806040",
                      floor_color="#404040", ceil_color="#202020", name="a")
    b = lv.add_sector([(10, 3), (14, 3), (14, 7), (10, 7)], floor=step, ceil=ceil2, wall="#406080", name="b")
    return lv, a, b


def test_making_a_level():
    lv, a, b = two_rooms()
    assert lv.link() == 2                                  # the long wall was split where b opens off it
    assert lv.neighbours(a) == [b] and lv.neighbours(b) == [a]
    assert lv.sector_at(5, 5) == a and lv.sector_at(12, 5) == b and lv.sector_at(12, 1) is None
    assert lv.sector_at(12, 5, near=a) == b
    walls = [lv.walls[w] for w in lv.sectors[a].walls]
    assert len(walls) == 6 and sum(w.portal is not None for w in walls) == 1
    back = Level()                                         # corners either way round end up clockwise
    back.add_sector([(0, 0), (0, 4), (4, 4), (4, 0)])
    cs = back.corners(0)
    assert sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(cs, cs[1:] + cs[:1])) > 0   # clockwise, y down
    with pytest.raises(HearthValueError):
        back.add_sector([(0, 0), (1, 0)])
    with pytest.raises(HearthValueError):
        back.add_sector([(0, 0), (1, 0), (1, 1)], floor=2, ceil=1)
    with pytest.raises(HearthValueError):
        back.add_sector([(0, 0), (1, 0), (1, 1)], wall="purple")
    lonely = Level()
    lonely.add_sector([(0, 0), (1, 0), (1, 1)])
    lonely.add_sector([(5, 5), (6, 5), (6, 6)], name="shed")
    assert lonely.check() == ["sector 0 has no way in", "sector 1 shed has no way in"]


def test_a_level_from_a_grid():
    rows = ["#####", "#..B#", "#.~.#", "#####"]
    legend = {"#": {"wall": "#111111"}, "B": {"wall": "#2222ff"}, ".": {"floor": 0, "ceil": 3},
              "~": {"floor": -0.5, "ceil": 3, "name": "pool"}}
    lv = Level.from_grid(rows, legend, cell=2)
    assert len(lv.sectors) == 5
    pool = lv.sector_at(5, 5)
    assert lv.sectors[pool].name == "pool" and lv.sectors[pool].floor == -0.5
    beside_b = lv.sector_at(5, 3)                          # the cell left of B
    east = [lv.walls[w] for w in lv.sectors[beside_b].walls
            if lv.vertices[lv.walls[w].a][0] == 6 and lv.vertices[lv.walls[w].b][0] == 6]
    assert east[0].color == "#2222ff" and east[0].portal is None
    with pytest.raises(HearthValueError):
        Level.from_grid(rows, legend, cell=0)


def test_walking_steps_walls_and_drops():
    lv, a, b = two_rooms(step=0.4)
    lv.link()
    you = Mover(lv, 5, 5, angle=90)
    for _ in range(40):
        you.walk(0.25)
        you.update(0.05)
    assert you.sector == b and you.z == pytest.approx(0.4) and you.x < 14 - you.radius + 1e-6
    you.angle = 0
    for _ in range(20):
        you.walk(0.25)                                     # into b's north wall: stopped
    assert you.y >= 3 + you.radius - 1e-6 and you.sector == b
    you.angle = 315                                        # north-west at the wall: slides along it
    x0 = you.x
    you.walk(0.5)
    assert you.x < x0 and you.y >= 3 + you.radius - 1e-6
    high, a2, b2 = two_rooms(step=1.0)
    high.link()
    me = Mover(high, 8, 5, angle=90)
    for _ in range(20):
        me.walk(0.25)
    assert me.sector == a2 and me.x <= 10 - me.radius + 1e-6        # too high to climb
    low, a3, b3 = two_rooms(step=0.0, ceil2=1.5)
    low.link()
    me = Mover(low, 8, 5, angle=90)
    for _ in range(20):
        me.walk(0.25)
    assert me.sector == a3                                  # too low to get under
    pit = Level()
    pit.add_sector([(0, 0), (4, 0), (4, 4), (0, 4)], floor=2, ceil=6)
    pit.add_sector([(4, 0), (8, 0), (8, 4), (4, 4)], floor=0, ceil=6)
    pit.link()
    me = Mover(pit, 2, 2, angle=90)
    for _ in range(10):
        me.walk(0.3)
    assert me.sector == 1 and me.z == 2
    for _ in range(30):
        me.update(0.05)
    assert me.z == 0                                        # fell
    me.look(80)
    assert me.pitch == 50 and me.camera.z == pytest.approx(1.6)
    with pytest.raises(HearthValueError):
        Mover(pit, 50, 50)


def test_drawing():
    lv, a, b = two_rooms(ceil2=5)
    lv.add_sector([(14, 3), (20, 3), (20, 7), (14, 7)], floor=0, ceil=4, sky=True, name="yard")
    lv.link()
    view = SectorView(lv, fog=None, sky=("#0000ff",))
    c = PixelCanvas(80, 40, fill="#000000", mode="half")
    cam = Camera(5, 6, 1.6, angle=0, sector=a)              # facing the north wall, 6 away
    view.draw(c, cam)
    assert c.get(40, 20) == "#806040" and view.drawn == 1    # the wall, unfogged and fully lit
    assert view.depth[40] == pytest.approx(6.0, abs=0.05)
    assert c.get(40, 0) == "#202020" and c.get(40, 39) == "#404040"
    cam = Camera(2, 5, 1.6, angle=90, pitch=10, sector=a)   # east, looking up: through b to the sky
    view.draw(c, cam)
    assert view.drawn == 3
    assert "#0000ff" in [c.get(40, y) for y in range(40)]
    got = view.project(c, Camera(0, 0, 1.0, angle=90), 5, 0, 1.0)
    assert got[0] == pytest.approx(40) and got[1] == pytest.approx(20) and got[2] == pytest.approx(5)
    assert view.project(c, Camera(0, 0, 1.0, angle=90), -5, 0, 1.0) is None
    view.draw(c, Camera(100, 100, 1.6, sector=-1))        # outside the level: just sky
    assert c.get(5, 5) == "#0000ff" and view.drawn == 0
    fogged = SectorView(lv, fog="#ffffff", fog_start=1, fog_end=2)
    assert fogged.shade("#000000", 10) == "#ffffff" and fogged.shade("#ffffff", 0, light=0) == "#000000"
    with pytest.raises(HearthValueError):
        SectorView(lv, fog_start=5, fog_end=5)


def test_the_gallery():
    from hearthglyph.bench.sectors_ui import SectorsScene, dungeon, keep
    assert keep().check() == [] and len(dungeon().sectors) > 100
    sc = SectorsScene(mode="half")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    assert "hall" in app.snapshot()
    x0 = sc.you.x
    app.feed("up")
    app.step(frames=10)
    assert sc.you.x > x0                                    # held: walking east
    app.feed("tab", "2")
    app.step(dt=0)
    assert sc.page == 1 and sc.map and "sectors drawn" in app.snapshot()
    a0 = sc.you.angle
    app.feed("right")
    app.step(frames=5)
    assert sc.you.angle != a0
    app.feed("r")
    app.step(frames=5)
    assert sc.you.pitch > 0
    app.feed("c")
    app.step(dt=0)
    assert sc.you.pitch == 0 and math.isfinite(sc.you.x)


def test_nothing_is_left_undrawn_on_a_line_or_in_a_doorway():
    """Standing exactly on the line between two cells (seen on a Mac: half the screen black), or
    passing through an opening, every column still gets drawn."""
    from hearthglyph.bench.sectors_ui import dungeon
    lv = dungeon()
    view = SectorView(lv, fog="#06060a")
    c = PixelCanvas(120, 48, fill="#000000", mode="quadrant")
    s = lv.sector_at(6.5, 17)
    for x, y in ((6.0, 17.0), (6.0, 16.0), (6.02, 17.0), (5.99, 17.0), (6.0, 17.0001)):
        for angle in range(0, 360, 15):
            view.draw(c, Camera(x, y, 1.6, angle, 0, 75, s))
            assert "#000000" not in c.px, (x, y, angle)
    lonely = Level()
    lonely.add_sector([(0, 0), (4, 0), (4, 4), (0, 4)], wall="#806040")
    view = SectorView(lonely, fog=None)
    view.draw(c, Camera(2, 0.01, 1.6, 0, 0, 75, 0))         # nose to the wall
    assert set(c.px) == {"#806040"} and view.depth[60] == pytest.approx(0.05)
