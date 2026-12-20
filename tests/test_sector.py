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
    assert sc.levels[0].walls[0].texture is not None
    app.feed("t")
    app.step(dt=0)
    assert sc.levels[0].walls[0].texture is None and sc.levels[1].sectors[0].floor_texture is None
    app.feed("t")
    app.step(dt=0)
    assert sc.levels[0].walls[0].texture is not None
    app.feed("1")
    app.step(dt=0)
    you = sc.you
    you.x, you.y, you.angle, you.sector = 6, 9.5, 180, sc.levels[0].sector_at(6, 9.5)
    app.feed("space")
    app.step(frames=20)
    door = next(iter(sc.machines[0].doors.values()))
    assert door.state in ("opening", "open")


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


def test_textures_and_lights():
    from hearthglyph.engine.sector import Sector, bricks, flagstones, grass, planks
    from hearthglyph.term.mode7 import Texture
    for make in (bricks, flagstones, grass, planks):
        tex = make(size=2.0)
        assert isinstance(tex, Texture) and tex.size == (2.0, 2.0)
    stripes = Texture(["ab"], {"a": "#ff0000", "b": "#0000ff"}, scale=0.5)
    lv = Level()
    lv.add_sector([(0, 0), (8, 0), (8, 8), (0, 8)], floor=0, ceil=3, wall_texture=stripes,
                  floor_texture=Texture(["g"], {"g": "#00ff00"}), ceil_texture=Texture(["w"], {"w": "#ffffff"}))
    view = SectorView(lv, fog=None)
    c = PixelCanvas(80, 40, fill="#000000", mode="half")
    view.draw(c, Camera(4, 6, 1.5, angle=0, sector=0))
    row = [c.get(x, 20) for x in range(30, 50)]
    assert set(row) == {"#ff0000", "#0000ff"} and row.count("#ff0000") > 3    # stripes along the wall
    assert c.get(40, 39) == "#00ff00" and c.get(40, 0) == "#ffffff"
    with pytest.raises(HearthValueError):
        lv.add_sector([(20, 0), (21, 0), (21, 1)], effect="disco")
    steady = Sector([], light=0.8)
    assert steady.light_at(3.3) == 0.8
    pulse = Sector([], light=1.0, effect="pulse")
    seen = {round(pulse.light_at(t / 10), 2) for t in range(60)}
    assert min(seen) >= 0.35 and max(seen) <= 1.0 and len(seen) > 10
    strobe = Sector([], light=1.0, effect="strobe")
    assert {strobe.light_at(t / 20) for t in range(40)} == {1.0, 0.35}
    flicker = Sector([], light=1.0, effect="flicker")
    levels = [flicker.light_at(t / 30) for t in range(300)]
    assert min(levels) < 0.9 and max(levels) <= 1.0 and min(levels) >= 0.55
    assert flicker.light_at(1.234) == flicker.light_at(1.234)                    # the same at the same time


def test_things_stand_about_and_hide_behind_walls_and_ledges():
    from hearthglyph.engine.sector import Thing
    lv = Level()
    lv.add_sector([(0, 0), (8, 0), (8, 8), (0, 8)], floor=0, ceil=4)
    lv.add_sector([(8, 2), (10, 2), (10, 6), (8, 6)], floor=0, ceil=4)
    lv.add_sector([(10, 0), (20, 0), (20, 8), (10, 8)], floor=0, ceil=4)
    lv.link()
    view = SectorView(lv, fog=None)
    c = PixelCanvas(80, 40, fill="#000000", mode="half")
    post = Thing(15, 4, ["a", "a"], {"a": "#ff00ff"}, width=0.5)
    blink = Thing(15, 4, frames=[["b"], ["c"]], palette={"b": "#00ffff", "c": "#ffff00"}, fps=1, width=0.5)
    view.draw(c, Camera(2, 4, 1.6, angle=90, sector=0), [post])
    assert "#ff00ff" in c.px                                       # seen through the opening
    hidden = Thing(11, 0.5, ["a"], {"a": "#ff00ff"}, width=0.5)    # behind the wall beside the opening
    view.draw(c, Camera(2, 4, 1.6, angle=90, sector=0), [hidden])
    assert "#ff00ff" not in c.px
    view.draw(c, Camera(2, 4, 1.6, angle=90, sector=0), [blink], t=0.2)
    assert "#00ffff" in c.px and "#ffff00" not in c.px
    view.draw(c, Camera(2, 4, 1.6, angle=90, sector=0), [blink], t=1.2)
    assert "#ffff00" in c.px
    assert view.draw_things(c, Camera(2, 4, 1.6, angle=270, sector=0), [post]) == 0   # behind you
    ledge = Level()                                                # a thing on the far side of a ledge
    ledge.add_sector([(0, 0), (8, 0), (8, 8), (0, 8)], floor=1.2, ceil=5)
    ledge.add_sector([(8, 0), (20, 0), (20, 8), (8, 8)], floor=0, ceil=5)
    ledge.link()
    view = SectorView(ledge, fog=None)
    low = Thing(10, 4, ["a"] * 4, {"a": "#ff00ff"}, width=0.25)
    view.draw(c, Camera(2, 4, 2.8, angle=90, sector=0), [low])
    rows = [y for y in range(40) if "#ff00ff" in [c.get(x, y) for x in range(80)]]
    view.draw(c, Camera(2, 4, 2.8, angle=90, sector=0), [Thing(10, 4, ["a"] * 4, {"a": "#ff00ff"}, width=0.25, z=1.3)])
    rows_up = [y for y in range(40) if "#ff00ff" in [c.get(x, y) for x in range(80)]]
    assert len(rows) < len(rows_up)                                # the ledge hides its lower part


def corridor():
    """A room, a door, a room; and a lift up to a ledge from the second."""
    lv = Level()
    lv.add_sector([(0, 0), (6, 0), (6, 6), (0, 6)], floor=0, ceil=3, name="hall")
    lv.add_sector([(6, 2), (6.5, 2), (6.5, 4), (6, 4)], floor=0, ceil=2.5, tag="gate")
    lv.add_sector([(6.5, 0), (12, 0), (12, 6), (6.5, 6)], floor=0, ceil=6, name="yard")
    lv.add_sector([(12, 2), (14, 2), (14, 4), (12, 4)], floor=0, ceil=6, tag="lift")
    lv.add_sector([(14, 0), (18, 0), (18, 6), (14, 6)], floor=2.5, ceil=6, name="ledge")
    lv.link()
    return lv


def test_doors():
    from hearthglyph.engine.sector import Machines
    lv = corridor()
    heard = []
    m = Machines(lv, on_change=lambda event, thing: heard.append(event))
    door = m.door("gate", wait=1.0)
    assert lv.sectors[door.sector].ceil == 0 and door.open_to == pytest.approx(2.95)
    you = Mover(lv, 3, 3, angle=90)
    for _ in range(30):
        you.walk(0.2)
    assert you.sector == 0 and you.x <= 6 - you.radius + 1e-6        # shut
    assert you.facing() == (lv.sectors[0].walls[[lv.walls[w].portal for w in lv.sectors[0].walls].index(1)], 0)
    assert m.use(you) == "opening" and heard == ["opening"]
    for _ in range(40):
        m.update(0.05, [you])
    assert door.state == "open" and lv.sectors[1].ceil == pytest.approx(2.95)
    for _ in range(40):
        you.walk(0.1)
        m.update(0.05, [you])
    assert you.sector == 2                                            # through
    for _ in range(100):
        m.update(0.05, [you])
        if door.state == "closing":
            break
    assert door.state == "closing" and "closing" in heard
    blocker = Mover(lv, 6.25, 3)                                      # someone under it: it opens again
    m.update(0.05, [blocker])
    assert door.state == "opening"
    locked = Machines(corridor())
    locked.door("gate", key="iron")
    me = Mover(locked.level, 5, 3, angle=90)
    assert locked.use(me) == "locked: needs the iron key" and locked.doors[1].state == "closed"
    assert locked.use(me, keys={"iron"}) == "opening"
    with pytest.raises(HearthValueError):
        Machines(corridor()).door("nowhere")
    with pytest.raises(HearthValueError):
        Machines(corridor()).door("gate", open_to=-1)


def test_lifts_triggers_and_switches():
    from hearthglyph.engine.sector import Machines
    lv = corridor()
    m = Machines(lv)
    lift = m.lift("lift", wait=1.0)
    assert (lift.low, lift.high) == (0.0, 2.5)
    said, used = [], []
    m.on_enter("ledge", lambda who, s: said.append("ledge"), once=True)
    m.on_enter("yard", lambda who, s: said.append("yard"))
    m.on_use("hall", lambda who, wall: used.append(wall))
    you = Mover(lv, 10, 3, angle=90)
    m.update(0.05, [you])
    while you.sector != 3:
        you.walk(0.1)
        m.update(0.05, [you])
    for _ in range(80):
        m.update(0.05, [you])
        you.update(0.05)
        if lift.state == "up":
            break
    assert lift.state == "up" and you.z == pytest.approx(2.5)        # carried up
    for _ in range(20):
        you.walk(0.15)
        m.update(0.05, [you])
    assert lv.sectors[you.sector].name == "ledge" and said == ["ledge"]
    for _ in range(80):
        m.update(0.05, [you])
    assert lift.state == "down" and lv.sectors[3].floor == 0.0
    m.start("lift")
    assert lift.state == "rising"
    walker = Mover(lv, 1, 3, angle=270)                               # facing the hall's west wall
    assert m.use(walker) == "used" and len(used) == 1
    away = Mover(lv, 3, 3, angle=90)
    assert m.use(away) is None                                        # nothing within reach
    with pytest.raises(HearthValueError):
        Machines(corridor()).lift("lift", high=-2)
    assert lv.tagged("lift") == [3] and lv.tagged("hall") == [0] and lv.tagged("nothing") == []
