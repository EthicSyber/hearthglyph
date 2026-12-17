"""Physics: tiles, falling and landing, walls and ceilings, one-way floors, coyote time and jump
buffering, solids, moving platforms that carry, push and crush, triggers, raycasts, and the same
game at any frame rate."""
from __future__ import annotations

import math

import pytest

from hearthglyph.engine import Box, GameScene, Position, Sprite, Velocity, World
from hearthglyph.engine.physics import (Body, Hit, Patrol, Physics, Solid, Tiles, Trigger, line_of_sight,
                                        raycast)
from hearthglyph.errors import HearthValueError, StateError
from hearthglyph.term import App, Scene

DT = 1 / 60

LEVEL = [
    "                              ",   # 0
    "                              ",   # 1
    "          =====               ",   # 2  a one-way ledge
    "                              ",   # 3
    "                              ",   # 4
    "#                    ##       ",   # 5
    "##############   #############",   # 6  a gap at 14..16
]


def setup(level=LEVEL, **kw):
    w = World()
    ph = Physics(Tiles(level), **kw).attach(w)
    return w, ph


def hero_at(w, x, y, **body):
    return w.spawn(Position(x, y), Box(1, 2), Body(**body), Velocity())


def run(w, seconds, each=None):
    for _ in range(round(seconds / DT)):
        if each:
            each()
        w.step(DT)


# ------------------------------------------------------------------------------------ tiles
def test_tiles_from_rows_and_changes():
    t = Tiles(["#=.", " #"], size=(2, 1))
    assert (t.width, t.height) == (3, 2)
    assert t.get(0, 0) == "solid" and t.get(1, 0) == "one_way" and t.get(2, 0) is None and t.get(2, 1) is None
    assert t.get(-1, 0) is None and t.at(3.9, 1) == "solid" and t.solid_at(0.5, 0)
    t.set(5, 3, "solid")                                     # grows to fit
    assert (t.width, t.height) == (6, 4) and t.get(5, 3) == "solid"
    t.set(0, 0, None)
    assert t.get(0, 0) is None
    walled = Tiles(["  "], outside="solid")
    assert walled.get(-1, 0) == "solid" and walled.get(0, 5) == "solid"
    assert "3×2" in repr(Tiles(["#=.", " #"]))
    for bad in (lambda: Tiles(size=(0, 1)), lambda: Tiles(outside="lava"), lambda: Tiles(legend={"x": "lava"}),
                lambda: t.set(0, 0, "lava"), lambda: t.set(-1, 0, None)):
        with pytest.raises(HearthValueError):
            bad()


def test_tiles_from_a_function_and_from_a_realm_map():
    t = Tiles(ask=lambda x, y: "solid" if y >= 4 else None)
    assert t.get(1000, 4) == "solid" and t.get(-5, 3) is None
    with pytest.raises(StateError):
        t.set(0, 0, None)
    from hearthglyph.realm import TileMap
    tm = TileMap(4, 3, fill="floor")
    tm[1, 1] = "wall"
    rt = Tiles.from_map(tm)
    assert rt.get(1, 1) == "solid" and rt.get(0, 0) is None and rt.get(-1, 0) == "solid"


def test_tiles_draw():
    t = Tiles(["#=", "  "])

    class View(Scene):
        def draw(self, s):
            t.draw(s, origin=(-1, 0))
    assert App(View(), headless=(4, 2)).step().splitlines()[0] == " █▔"


# ----------------------------------------------------------------------------- moving bodies
def test_falling_lands_exactly_on_the_floor():
    w, ph = setup()
    hero = hero_at(w, 3, -4)
    run(w, 1.0)
    b = hero[Body]
    assert hero[Position].y == 4.0 and b.on_ground and b.ground is None and b.air_time == 0
    assert hero[Velocity].dy == 0
    run(w, 0.5)
    assert hero[Position].y == 4.0 and b.on_ground                   # stays put


def test_walls_ceilings_and_no_tunnelling():
    w, ph = setup()
    hero = hero_at(w, 3, 4)
    hero[Velocity].dx = 5000                                        # 83 units in one step
    w.step(DT)
    assert hero[Position].x == 20.0 and hero[Body].wall == 1 and hero[Velocity].dx == 0
    hero[Velocity].dx = -5000
    w.step(DT)
    assert hero[Position].x == 1.0 and hero[Body].wall == -1
    w2, _ = setup(["#####", "     ", "     ", "#####"])
    head = hero_at(w2, 2, 1.5)
    head[Velocity].dy = -50
    w2.step(DT)
    assert head[Position].y == 1.0 and head[Body].on_ceiling and head[Velocity].dy == 0


def test_falling_into_a_gap_and_max_fall():
    w, ph = setup(max_fall=20)
    hero = hero_at(w, 14.5, 4)
    run(w, 2.0)
    assert hero[Position].y > 30 and hero[Velocity].dy == 20 and not hero[Body].on_ground
    slow = hero_at(w, 15, -50, max_fall=3)
    run(w, 1.0)
    assert slow[Velocity].dy == 3


def test_one_way_floors_jump_through_land_and_drop():
    w, ph = setup()
    hero = hero_at(w, 11, 4)
    run(w, 0.1)
    assert ph.jump(hero, 25)                                        # up through the ledge at row 2
    run(w, 1.5)
    assert hero[Position].y == 0.0 and hero[Body].on_ground           # standing on it (feet at 2)
    ph.drop(hero)
    run(w, 1.0)
    assert hero[Position].y == 4.0                                  # through it to the floor


def test_coyote_time_and_jump_buffering():
    w, ph = setup()
    hero = hero_at(w, 12.5, 4)
    run(w, 0.1)
    hero[Velocity].dx = 6
    run(w, 0.3)                                                     # walks off the edge at 14
    assert not hero[Body].on_ground and hero[Body].air_time < 0.1
    assert ph.jump(hero, 20)                                        # just off the edge: still jumps
    assert not ph.jump(hero, 20)                                    # but not twice

    w, ph = setup()
    late = hero_at(w, 13.9, 4)
    run(w, 0.1)
    late[Velocity].dx = 6
    run(w, 0.4)
    assert late[Body].air_time > 0.15 and not ph.jump(late, 20)     # too late

    w, ph = setup()
    hero = hero_at(w, 3, 0)
    run(w, 0.5, lambda: None)
    hero[Position].jump(3, 3.6)                                     # just above the floor, falling
    hero[Velocity].dy = 10
    hero[Body].on_ground = False
    hero[Body].air_time = 1.0
    assert not ph.jump(hero, 20)                                    # remembered...
    run(w, 0.1)
    assert hero[Velocity].dy < 0 and hero[Position].y < 4           # ...and done on landing


def test_cut_jump_makes_a_shorter_hop_and_bounce():
    peaks = []
    for cut in (False, True):
        w, ph = setup()
        hero = hero_at(w, 3, 4)
        run(w, 0.1)
        ph.jump(hero, 25)
        ys = []
        for i in range(60):
            if cut and i == 5:
                ph.cut_jump(hero)
            w.step(DT)
            ys.append(hero[Position].y)
        peaks.append(min(ys))
    assert peaks[1] > peaks[0] + 1                                  # lower peak (y is down)
    w, ph = setup()
    ball = w.spawn(Position(3, -2), Body(bounce=0.8), Velocity())
    run(w, 0.6)
    assert ball[Velocity].dy < 0                                    # on its way back up


def test_ghost_bodies_and_top_down_sliding():
    w, ph = setup()
    ghost = hero_at(w, 3, 4, solid=False, gravity=0)
    ghost[Velocity].dy = 60
    w.step(DT)
    assert ghost[Position].y == 5.0                                 # into the wall: it's a ghost
    w2, ph2 = setup(["#####", "#   #", "#   #", "#####"], gravity=0)
    walker = w2.spawn(Position(1, 1), Body(), Velocity(30, 30))     # diagonally into a corner
    for _ in range(6):
        walker[Velocity].dx = walker[Velocity].dy = 30              # held, as a game would
        w2.step(DT)
    assert walker[Position] == Position(3, 2) and walker[Body].wall == 1


def test_move_and_blocked_work_for_any_entity():
    w, ph = setup()
    box = w.spawn(Position(3, 5))                                  # on the floor, wall to the left
    assert ph.blocked(box, 0, 0.5) and not ph.blocked(box, 0, -0.5) and ph.blocked(box, -2.5, 0)
    assert ph.move(box, -5, 0)[:3] == (-2.0, 0.0, (0, "tile"))
    assert box[Position].x == 1.0
    loose = Physics(Tiles(["#"]))
    with pytest.raises(StateError):
        loose.move(box, 1, 0)
    with pytest.raises(StateError):
        loose.attach(w).attach(World())


# --------------------------------------------------------------------------- solids, platforms
def test_solid_entities_block_and_one_way_solids_hold_from_above():
    w, ph = setup()
    w.spawn(Position(8, 3), Box(1, 2), Solid())                     # a crate on the floor
    hero = hero_at(w, 3, 4)
    run(w, 0.5, lambda: setattr(hero[Velocity], "dx", 30))         # running right, into the crate
    assert hero[Position].x == 7.0 and hero[Body].wall == 1
    shelf = w.spawn(Position(2, 0), Box(3, 1), Solid(one_way=True))
    hero[Position].jump(3, 1.5)                                     # below the shelf
    hero[Velocity].dx = 0
    ph.jump(hero, 30)
    hero[Body].on_ground = True
    ph.jump(hero, 30)
    run(w, 1.2)
    assert hero[Position].y == -2.0 and hero[Body].ground == shelf.id


def test_platforms_carry_their_riders_across_and_up():
    w, ph = setup()
    lift = w.spawn(Position(4, 2), Box(3, 1), Solid(), Velocity(2, 0), Sprite("==="))
    rider = hero_at(w, 5, -1)
    run(w, 0.5)
    assert rider[Body].ground == lift.id and rider[Position].y == 0.0
    x0, lx0 = rider[Position].x, lift[Position].x
    run(w, 1.0)
    assert rider[Position].x - x0 == pytest.approx(lift[Position].x - lx0) == pytest.approx(2.0)
    lift[Velocity].dx, lift[Velocity].dy = 0, -3
    run(w, 0.5)
    assert rider[Position].y == pytest.approx(lift[Position].y - 2) and rider[Body].on_ground


def test_patrols_back_and_forth_round_and_resting():
    w, ph = setup()
    plat = w.spawn(Position(0, 0), Solid(), Patrol([(0, 0), (4, 0)], speed=4))
    xs = []
    run(w, 3.0, lambda: xs.append(plat[Position].x))
    assert max(xs) == pytest.approx(4.0) and min(xs[30:]) == pytest.approx(0.0, abs=1e-9)
    assert 4.0 in [round(x, 9) for x in xs]                         # lands exactly on the point
    loop = w.spawn(Position(0, 0), Patrol([(0, 0), (2, 0), (2, 2)], speed=10, loop=True, wait=0.5))
    seen = []
    run(w, 2.0, lambda: seen.append(tuple(round(v, 6) for v in loop[Position])))
    assert (2.0, 2.0) in seen and seen.count((2.0, 0.0)) > 20       # rests at each point
    for bad in (lambda: Patrol([(0, 0)]), lambda: Patrol([(0, 0), (1, 1)], speed=0)):
        with pytest.raises(HearthValueError):
            bad()


def test_platforms_push_and_crush():
    w, ph = setup()
    pusher = w.spawn(Position(6, 3), Box(1, 2), Solid(), Velocity(-4, 0))
    hero = hero_at(w, 4, 4)
    run(w, 0.5)
    assert hero[Position].x == pytest.approx(pusher[Position].x - 1) and not hero[Body].crushed
    run(w, 0.6)                                                     # pinned against the wall at x 1
    assert hero[Position].x == 1.0 and hero[Body].crushed           # the game decides what that does
    pusher[Velocity].dx = 0
    w.step(DT)
    assert not hero[Body].crushed                                   # cleared each step


# ------------------------------------------------------------------------------- triggers
def test_triggers_and_touches():
    got = []
    w, ph = setup(on_touch=lambda a, b: got.append((a.name, b.name)))
    hero = w.spawn(Position(2, 4), Box(1, 2), Body(), Velocity(8, 0), name="hero")
    w.spawn(Position(5, 4), Trigger(), tags=("coin",), name="coin")
    w.spawn(Position(7, 4), Trigger(once=True), name="checkpoint")
    friend = w.spawn(Position(9, 4), Box(1, 2), Body(), name="friend")
    run(w, 0.8)                                                     # hero passes the coin, the checkpoint
    assert hero[Position].x == pytest.approx(8.4)                   # bodies don't block each other
    assert got.count(("hero", "coin")) > 1                          # every step it overlaps
    assert got.count(("hero", "checkpoint")) == 1                   # once only
    assert ("hero", "friend") in got
    assert ph.touching(hero) == [friend] and ph.touching(friend) == [hero]
    assert ph.touching(hero, tag="coin") == []
    hero[Position].jump(7, 4)                                       # back on the checkpoint
    w.step(DT)
    assert got.count(("hero", "checkpoint")) == 1 and ph.touching(hero) == []


# -------------------------------------------------------------------------------- raycasts
def test_raycasts_against_tiles():
    t = Tiles(LEVEL)
    hit = raycast(3.5, 5.5, 1, 0, tiles=t)                           # along row 5 to the step at 21
    assert isinstance(hit, Hit) and hit.tile == (21, 5) and hit.normal == (-1, 0) and hit.x == 21.0
    assert hit.distance == pytest.approx(17.5)
    assert raycast(3.5, 4.5, 1, 0, tiles=t, reach=50) is None        # row 4 is open
    down = raycast(3.5, 0.5, 0, 1, tiles=t)
    assert down.tile == (3, 6) and down.normal == (0, -1) and down.y == 6.0
    assert raycast(11.5, 0.5, 0, 1, tiles=t).tile == (11, 6)          # one-way floors don't stop rays...
    assert raycast(11.5, 0.5, 0, 1, tiles=t, one_way=True).tile == (11, 2)   # ...unless asked
    assert raycast(11.5, 4.5, 0, -1, tiles=t, one_way=True, reach=20) is None  # and never from below
    diag = raycast(1.2, 4.5, 1, 1, tiles=t)
    assert diag.tile == (2, 6) and diag.normal == (0, -1) and diag.x == pytest.approx(2.7)
    up_left = raycast(3.5, 5.5, -1, 0, tiles=t)
    assert up_left.tile == (0, 5) and up_left.normal == (1, 0) and up_left.x == 1.0
    assert raycast(0.5, 5.5, 1, 0, tiles=t).distance == 0             # starts in a wall
    assert raycast(3.5, 5.5, 1, 0, 5, tiles=t) is None                # out of reach
    for bad in (lambda: raycast(0, 0, 0, 0, tiles=t), lambda: raycast(0, 0, 1, 0, -1, tiles=t),
                lambda: raycast(0, 0, 1, 0, math.inf, tiles=t)):
        with pytest.raises(HearthValueError):
            bad()


def test_raycasts_against_entities_and_line_of_sight():
    w, ph = setup()
    crate = w.spawn(Position(10, 4), Box(2, 2), Solid())
    hero = hero_at(w, 3, 4)
    guard = w.spawn(Position(16, 5), tags=("guard",))
    hit = ph.raycast(4, 5.5, 1, 0)
    assert hit.entity == crate and hit.tile is None and hit.x == 10.0 and hit.normal == (-1, 0)
    assert ph.raycast(4, 5.5, 1, 0, ignore=crate).tile == (21, 5)
    assert ph.raycast(4, 5.5, 1, 0, kinds=(), tag="guard", ignore=[crate]).entity == guard
    assert ph.raycast(11, 5, 1, 0).distance == 0                     # starts inside the crate
    assert not ph.line_of_sight(hero, guard)
    crate.destroy()
    assert ph.line_of_sight(hero, guard) and ph.line_of_sight((1, 1), (1, 1))
    assert not line_of_sight(3, 5.5, 25, 5.5, tiles=ph.tiles)


# ----------------------------------------------------------------------- with the game loop
class Hopper(GameScene):
    """A hero who runs right, jumping at set steps, over a gap and onto a moving lift."""

    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(LEVEL)).attach(self.world)
        self.hero = self.world.spawn(Position(2, 4), Box(1, 2), Body(), Velocity(), Sprite("@"))
        self.world.spawn(Position(24, 2), Box(3, 1), Solid(), Patrol([(24, 2), (26, 2)], speed=2, wait=0.3),
                         Sprite("═══"))

    def fixed_update(self, dt):
        self.hero[Velocity].dx = 5
        if self.tick in (30, 95, 140, 200):
            self.physics.jump(self.hero, 18)
        if self.tick == 100:
            self.physics.cut_jump(self.hero)
        self.world.step(dt)

    def draw(self, s):
        self.physics.tiles.draw(s)
        self.world.draw(s, self.alpha)


def test_the_same_platforming_at_any_frame_rate():
    ends = []
    for fps in (12, 30, 60, 90):
        scene = Hopper()
        app = App(scene, headless=(30, 8), fps=fps)
        for _ in range(fps * 4):
            app.step()
        ends.append((scene.hero[Position].x, scene.hero[Position].y, scene.hero[Body].on_ground))
    assert len(set(ends)) == 1
    assert "@" in app.snapshot() and "█" in app.snapshot()
