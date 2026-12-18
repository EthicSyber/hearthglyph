"""Entities, parts, systems and prefabs; the spatial hash; drawing by depth; and a game on the
fixed-timestep loop with a world inside."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass

import pytest

from hearthglyph.engine import (Box, Brain, Entity, GameScene, Health, Lifetime, Position, SpatialHash, Sprite,
                                Velocity, World)
from hearthglyph.engine.spatial import box_distance, overlaps
from hearthglyph.errors import HearthValueError, RegistryError, StateError
from hearthglyph.term import App, Scene


# ----------------------------------------------------------------------------- spatial hash
def test_points_and_boxes_found_by_area_and_distance():
    g = SpatialHash(cell=4)
    g.insert("a", 1, 1)                                   # a point
    g.insert("b", 6, 1, 3, 3)                             # covers x 6..9, y 1..4
    g.insert("c", 30, 30)
    assert g.query(0, 0, 5, 5) == ["a"]
    assert g.query(8.5, 3.5) == ["b"]                     # a point inside b
    assert g.query(9, 1) == []                            # right edge isn't inside
    assert g.near(5, 2, 10) == ["b", "a"]                 # nearest first: b is 1 away, a 4
    assert g.near(5, 2, 3.9) == ["b"]
    assert g.nearest(28, 28) == "c"
    assert g.nearest(28, 28, radius=2) is None
    assert g.nearest(0, 0, where=lambda k: k != "a") == "b"
    assert len(g) == 3 and "a" in g and g.box("b") == (6.0, 1.0, 3.0, 3.0)


def test_moving_and_removing_keep_the_buckets_right():
    g = SpatialHash(cell=4)
    g.insert("a", 1, 1, 10, 1)                            # spans three buckets
    assert g.buckets == 3
    g.update("a", 1.5, 1, 10, 1)                          # same buckets: just the box changes
    assert g.buckets == 3 and g.box("a")[0] == 1.5
    g.update("a", 40, 40)
    assert g.buckets == 1 and g.query(0, 0, 20, 20) == [] and g.query(40, 40) == ["a"]
    assert g.remove("a") and not g.remove("a")
    assert g.buckets == 0 and len(g) == 0
    g.insert("x", -3, -3)                                 # negative coordinates work
    assert g.near(0, 0, 5) == ["x"]
    g.clear()
    assert list(g) == [] and "0 things" in repr(g)


def test_pairs_finds_each_overlap_once():
    g = SpatialHash(cell=2)
    g.insert("big", 0, 0, 5, 5)                           # in nine buckets
    g.insert("in", 3, 3, 1, 1)
    g.insert("edge", 5, 0, 1, 1)                          # touches big's edge: not overlapping
    g.insert("far", 20, 20, 1, 1)
    g.insert("far2", 20.5, 20.5, 1, 1)
    assert g.pairs() == [("big", "in"), ("far", "far2")]


def test_hash_matches_brute_force():
    rnd = random.Random(7)
    g = SpatialHash(cell=5)
    boxes = {}
    for i in range(300):
        b = (rnd.uniform(-50, 50), rnd.uniform(-50, 50), rnd.choice([0, 0.5, 2, 9]), rnd.choice([0, 1, 3]))
        boxes[i] = b
        g.insert(i, *b)
    for _ in range(50):
        q = (rnd.uniform(-60, 60), rnd.uniform(-60, 60), rnd.uniform(0, 30), rnd.uniform(0, 30))
        assert sorted(g.query(*q)) == sorted(k for k, b in boxes.items() if overlaps(b, q))
        x, y, r = rnd.uniform(-60, 60), rnd.uniform(-60, 60), rnd.uniform(0, 20)
        assert set(g.near(x, y, r)) == {k for k, b in boxes.items() if box_distance(b, x, y) <= r}
        best = min(boxes, key=lambda k: box_distance(boxes[k], x, y))
        assert box_distance(boxes[g.nearest(x, y)], x, y) == box_distance(boxes[best], x, y)
    assert g.query(-1000, -1000, 2000, 2000) == g.query(-1000, -1000, 2000, 2000)   # a fixed order


@pytest.mark.parametrize("call", [lambda g: SpatialHash(0), lambda g: g.insert("a", "x", 1),
                                  lambda g: g.insert("a", 1, 1, -1, 1), lambda g: g.near(0, 0, -1),
                                  lambda g: g.query(math.nan, 0)])
def test_spatial_hash_refuses_bad_values(call):
    with pytest.raises(HearthValueError):
        call(SpatialHash())


# --------------------------------------------------------------------------------- entities
@dataclass
class Gold:
    amount: int = 0


def test_entities_are_ids_with_parts_tags_and_names():
    w = World()
    e = w.spawn(Position(1, 2), Health(5), tags=("hero",), name="Kindle")
    assert isinstance(e, Entity) and e.id == 1 and e.name == "Kindle" and e.alive
    assert e[Position] == Position(1, 2) and e.get(Velocity) is None and Health in e
    with pytest.raises(KeyError):
        e[Velocity]
    e.add(Gold(3), Health(9))                             # a part of one's own; Health replaced
    assert e[Health].hp == 9 and e[Gold].amount == 3 and e.has(Position, Gold)
    assert [type(p).__name__ for p in e.parts] == ["Position", "Health", "Gold"]
    assert e.remove(Gold).amount == 3 and Gold not in e and e.remove(Gold) is None
    e.tag("lit").untag("hero")
    assert e.tags == {"lit"} and e.tagged("lit")
    assert w.get(1) == e and w.named("Kindle") == e and e in w and len(w) == 1
    e.name = "Ember"
    assert "Ember" in repr(e)
    other = w.spawn()
    assert other.id == 2 and other.parts == [] and w.entities == [e, other]
    e.destroy()
    assert not e.alive and w.get(1) is None and "(gone)" in repr(e) and w.spawn().id == 3   # never reused
    with pytest.raises(StateError):
        e.add(Gold())


def test_queries_and_tags():
    w = World()
    a = w.spawn(Position(0, 0), Velocity(1, 0), tags=("red",))
    w.spawn(Position(5, 0))
    c = w.spawn(Velocity(0, 1), Position(9, 9), tags=("red", "boss"))
    rows = w.query(Position, Velocity)
    assert [r[0] for r in rows] == [a, c] and rows[0][2] == Velocity(1, 0)
    assert [r[0] for r in w.query(Position, tag="boss")] == [c]
    assert w.query(Gold) == [] and w.first(Velocity)[0] == a
    assert w.tagged("red") == [a, c] and w.count("red") == 2 and w.count() == 3
    with pytest.raises(HearthValueError):
        w.query()
    with pytest.raises(HearthValueError):
        w.spawn(Position)                                 # the class, not a part
    with pytest.raises(HearthValueError):
        w.spawn(tags=("",))


def test_prefabs_make_fresh_copies():
    w = World()
    w.prefab("goblin", Sprite("g", "#7fbf4f"), Health(5), tags=("enemy",))
    a = w.make("goblin", x=3, y=4)
    b = w.make("goblin", Velocity(1, 0), x=6, tags=("leader",), name="Grub")
    a[Health].damage(2)
    assert b[Health].hp == 5                              # not shared
    assert a.name == "goblin" and b.name == "Grub" and b.tags == {"enemy", "leader"}
    assert a[Position] == Position(3, 4) and b[Position] == Position(6, 0) and Velocity in b
    w.prefab("post", Position(1, 1))
    assert w.make("post", y=7)[Position] == Position(1, 7)
    assert w.prefabs == ["goblin", "post"]
    with pytest.raises(RegistryError):
        w.make("dragon")
    with pytest.raises(HearthValueError):
        w.prefab("")


def test_health():
    h = Health(10)
    assert h.max == 10 and h.damage(4) == 4 and h.heal(9) == 4 and h.hp == 10
    assert h.damage(30) == 10 and h.dead and h.fraction == 0
    assert Health(3, 6).fraction == 0.5


# ---------------------------------------------------------------------------------- systems
def test_systems_run_in_order_and_destroying_waits_for_the_end_of_the_step():
    w = World()
    ran = []
    e = w.spawn(Position(0, 0), Velocity(10, 0))
    spark = w.spawn(Position(0, 0), Lifetime(0.05))

    @w.system(order=50)
    def late(world, dt):
        ran.append("late")
        if world.steps == 2:
            assert not e.alive and world.query(Velocity) == []     # gone from queries at once
            assert e.id in world._alive                            # removed when the step ends

    @w.system(order=-200)
    def early(world, dt):
        ran.append("early")
        if world.steps == 2:
            e.destroy()

    assert w.systems == ["early", "brains", "movement", "late", "animations", "lifetimes"]
    w.step(0.1)
    assert e[Position].x == 1.0 and not spark.alive and ran == ["early", "late"]
    w.step(0.1)
    assert e[Position].x == 2.0
    w.step(0.1)                                           # early destroys it; movement skips it
    assert not e.alive and len(w) == 0 and w.steps == 3 and w.time == pytest.approx(0.3)
    assert w.remove_system("late") and w.remove_system(early) and not w.remove_system("late")
    with pytest.raises(HearthValueError):
        w.add_system("nope")


def test_brains_share_a_function_and_keep_their_own_state():
    def pace(e, world, dt):
        st = e[Brain].state
        st["t"] = st.get("t", 0) + dt
        e[Velocity].dx = 1 if int(st["t"]) % 2 == 0 else -1

    w = World()
    a = w.spawn(Position(0, 0), Velocity(), Brain(pace))
    b = w.spawn(Position(0, 0), Velocity(), Brain(pace))
    for _ in range(15):
        w.step(0.1)
    assert a[Position].x == pytest.approx(b[Position].x) and a[Brain].state is not b[Brain].state
    assert a[Velocity].dx == -1


def test_step_inside_a_step_is_refused_and_world_without_systems():
    w = World(systems=False)
    assert w.systems == []
    w.add_system(lambda world, dt: world.step(dt), name="again")
    with pytest.raises(StateError):
        w.step(0.1)
    assert not w.stepping


# ---------------------------------------------------------------------------- space in a world
def test_near_within_nearest_follow_movement():
    w = World(cell=4)
    hero = w.spawn(Position(0, 0), tags=("hero",))
    orc = w.spawn(Position(10, 0), Velocity(-20, 0), tags=("enemy",))
    rock = w.spawn(Position(2, 2), Box(2, 2))
    assert w.near(0, 0, 3) == [hero, rock]
    assert w.nearest(0, 0, tag="enemy") == orc
    assert w.nearest(0.5, 0.5, exclude=hero) == rock
    assert w.nearest(0, 0, Velocity, radius=3) is None
    w.step(0.25)                                          # orc moves 5 left; the hash follows
    assert w.near(5, 0, 0.5, tag="enemy") == [orc]
    assert w.within(-1, -1, 4, 4) == [hero, rock]
    assert w.distance(hero, rock) == pytest.approx(math.hypot(1, 1))
    rock.remove(Box)
    assert w.box_of(rock) == (2.0, 2.0, 1.0, 1.0)
    rock[Position].jump(50, 50)
    assert w.within(49, 49, 3, 3) == []                   # moved outside a step: not yet known
    w.reindex()
    assert w.within(49, 49, 3, 3) == [rock]
    rock.remove(Position)
    assert rock.id not in w.grid and w.box_of(rock) is None
    orc.destroy()
    assert w.near(5, 0, 2) == []
    with pytest.raises(StateError):
        w.distance(hero, rock)
    w.clear()
    assert len(w) == 0 and len(w.grid) == 0


def test_many_units_stay_quick_and_the_hash_agrees():
    rnd = random.Random(3)
    w = World()
    for i in range(800):
        w.spawn(Position(rnd.uniform(0, 300), rnd.uniform(0, 200)), Velocity(rnd.uniform(-5, 5), rnd.uniform(-5, 5)),
                tags=("red" if i % 2 else "blue",))
    for _ in range(10):
        w.step(1 / 60)
    x, y, r = 150.0, 100.0, 15.0
    brute = {e for e, pos in w.query(Position) if box_distance(w.box_of(e), x, y) <= r}
    assert set(w.near(x, y, r)) == brute and 0 < len(brute) < 100
    looked = list(w.grid._candidates(x - r, y - r, 2 * r, 2 * r))
    assert len(looked) < 200                              # a few buckets, not all 800


# --------------------------------------------------------------------------------- drawing
def _screen(world: World, alpha: float = 1.0, **kw) -> str:
    class View(Scene):
        def draw(self, s):
            world.draw(s, alpha, **kw)
    return App(View(), headless=(12, 6)).step()


def test_drawing_by_depth_blending_and_camera():
    w = World()
    w.spawn(Position(2, 1), Sprite("A", depth=1))
    w.spawn(Position(2, 1), Sprite("B"))                  # newer, but lower depth: under A
    w.spawn(Position(5, 2), Sprite("hid", visible=False))
    mover = w.spawn(Position(0, 3), Velocity(8, 0), Sprite("m"))
    w.spawn(Position(-1, 0), Sprite("cut"))               # half off the left edge
    w.spawn(Position(30, 30), Sprite("off"))
    assert _screen(w).splitlines()[1][2] == "A"
    assert _screen(w).splitlines()[0].startswith("ut")
    w.step(0.5)                                           # mover from x 0 to 4
    assert _screen(w, 0.5).splitlines()[3][2] == "m"
    assert _screen(w, 1.0).splitlines()[3][4] == "m"
    assert _screen(w, origin=(2, 1)).splitlines()[0][0] == "A"
    assert "hid" not in _screen(w)
    mover.remove(Velocity)


def test_y_sort_puts_lower_things_in_front_and_pixel_sprites_draw():
    w = World()
    w.spawn(Position(1, 2), Sprite("TT", dy=-1))          # a tree whose top is drawn above it
    w.spawn(Position(2, 1), Sprite("h"))                  # a hero standing behind it
    assert _screen(w).splitlines()[1][1:3] == "Th"        # newest on top without y_sort
    assert _screen(w, y_sort=True).splitlines()[1][1:3] == "TT"
    px = World()
    px.spawn(Position(1, 1), Sprite(pixels=["ab", "ba"], palette={"a": "#ff0000", "b": "#00ff00"}))
    assert _screen(px).splitlines()[1][1:3] == "▀▀"


# ------------------------------------------------------------------------- with the game loop
class Swarm(GameScene):
    """Bats that flutter towards the hero; lanterns burn out."""

    def __init__(self, seed: int = 1):
        self.world = World()
        rnd = random.Random(seed)
        self.hero = self.world.spawn(Position(20, 6), Sprite("@", depth=2), Health(20), tags=("hero",))
        self.world.prefab("bat", Sprite("v"), Velocity(), Health(2), tags=("bat",))
        for _ in range(30):
            self.world.make("bat", x=rnd.uniform(0, 40), y=rnd.uniform(0, 12))
        self.world.spawn(Position(1, 1), Sprite("*"), Lifetime(0.5))
        self.world.add_system(self.chase)

    def chase(self, world, dt):
        hx, hy = self.hero[Position]
        for bat, pos, vel in world.query(Position, Velocity, tag="bat"):
            d = max(pos.distance((hx, hy)), 0.001)
            vel.dx, vel.dy = (hx - pos.x) / d * 6, (hy - pos.y) / d * 6
        for bat in world.near(hx, hy, 0.5, tag="bat"):
            self.hero[Health].damage(1)
            bat.destroy()

    def fixed_update(self, dt):
        self.world.step(dt)

    def draw(self, s):
        self.world.draw(s, self.alpha)


def test_a_world_in_a_game_scene_is_the_same_at_any_frame_rate():
    results = []
    for fps in (15, 30, 60):
        scene = Swarm()
        app = App(scene, headless=(42, 14), fps=fps)
        for _ in range(fps * 3):
            app.step()
        results.append((scene.world.count("bat"), scene.hero[Health].hp,
                        sorted((round(p.x, 9), round(p.y, 9)) for _, p in scene.world.query(Position))))
        assert scene.world.steps == 180
    assert results[0] == results[1] == results[2]
    assert results[0][0] < 30 and results[0][1] < 20                # some bats reached the hero
    assert "*" not in app.snapshot() and "@" in app.snapshot()
