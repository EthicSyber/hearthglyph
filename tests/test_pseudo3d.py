"""Mode 7 floors (hearthglyph.term.mode7), pseudo-3D roads (hearthglyph.term.road), scaled
blits, and the pseudo-3D gallery."""
import math
import random

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, PixelCanvas
from hearthglyph.term.mode7 import Billboard, Mode7, Texture, checker
from hearthglyph.term.road import Road, RoadCar, RoadView, Sprite

RED, BLUE = "#ff0000", "#0000ff"


def test_textures():
    t = Texture(["ab", "c."], {"a": RED, "b": BLUE, "c": "#00ff00"}, scale=2)
    assert t.size == (4, 4) and t.sample(0.5, 0.5) == RED and t.sample(2.5, 0) == BLUE
    assert t.sample(2.5, 2.5) is None and t.sample(4.5, 0.5) == RED              # see-through; repeats
    edge = Texture(["a"], {"a": RED}, wrap=False, void=BLUE)
    assert edge.sample(0.5, 0.5) == RED and edge.sample(-1, 0) == BLUE
    for bad in ((["az"], {"a": RED}), ([], {}), ([""], {})):
        with pytest.raises(HearthValueError):
            Texture(*bad)
    with pytest.raises(HearthValueError):
        Texture(["a"], {"a": RED}, scale=0)


def test_mode7_sees_the_floor_in_perspective():
    m = Mode7(checker(RED, BLUE, 2), x=10, y=10, angle=30, height=5, fog="#ffffff", sky=("#000010", "#000020"))
    c = PixelCanvas.for_cells(60, 20, "quadrant")
    rnd = random.Random(1)
    for _ in range(100):                                     # floor pixel → world → back
        px, py = rnd.uniform(0, c.width), rnd.uniform(c.height * 0.4, c.height)
        w = m.unproject(c, px - 0.5, py - 0.5)
        sx, sy, _ = m.project(c, *w)
        assert (sx, sy) == pytest.approx((px, py), abs=1e-6)
    assert m.unproject(c, 10, 2) is None                     # above the horizon
    fx, fy = m.facing
    assert m.project(c, m.x - fx * 5, m.y - fy * 5) is None  # behind
    near, far = m.project(c, m.x + fx * 5, m.y + fy * 5), m.project(c, m.x + fx * 50, m.y + fy * 50)
    assert near[1] > far[1] > m.horizon * c.height and near[2] > far[2]           # further: higher, smaller
    m.draw(c)
    assert c.get(5, 0) == "#000010"                          # the sky
    bottom, top_floor = c.get(c.width // 2, c.height - 1), c.get(c.width // 2, int(m.horizon * c.height) + 1)
    assert bottom in (RED, BLUE) and top_floor not in (RED, BLUE)                # fog towards the horizon


def test_mode7_moves_turns_and_stands_things_up():
    m = Mode7(checker(), x=0, y=0, angle=0)
    m.move(10)
    assert (m.x, m.y) == pytest.approx((0, -10))             # angle 0 faces up the texture
    m.turn(90)
    m.move(5, right=2)
    assert (m.x, m.y) == pytest.approx((5, -8)) and m.angle == 90
    m.turn(-450)
    assert m.angle == 0
    with pytest.raises(HearthValueError):
        Mode7(checker(), fov=0)
    c = PixelCanvas.for_cells(60, 20, "octant")
    cam = Mode7(lambda x, y: "#202020", x=0, y=0, angle=0)
    pole = ["a"] * 4
    cam.draw(c)
    cam.billboards(c, [Billboard(0, -40, pole, {"a": BLUE}, width=1), Billboard(0, -10, pole, {"a": RED}, width=1)])
    reds, blues = c.px.count(RED), c.px.count(BLUE)
    assert reds > blues > 0                                  # nearer looks bigger
    c2 = PixelCanvas.for_cells(60, 20, "octant")
    cam.billboards(c2, [Billboard(0, -10, pole, {"a": RED}, width=1)], far=5)
    assert RED not in c2.px


def build():
    r = Road(segment_length=100, width=1000, lanes=2)
    r.straight(10).curve(30, 3).hill(30, 10).curve(30, -3, hill=-4).level(12)
    return r


def test_building_a_road():
    r = build()
    assert len(r.segments) == 10 + 30 + 30 + 30 + 12 and r.length == len(r.segments) * 100
    for a, b in zip(r.segments, r.segments[1:]):
        assert a.y2 == b.y1 and abs(a.curve - b.curve) < 1.6    # heights join; bends ease in and out
    assert max(s.curve for s in r.segments) == pytest.approx(3) and min(s.curve for s in r.segments) < 0
    top = max(s.y2 for s in r.segments)
    assert top == pytest.approx(10 * 100, rel=0.05) and r.segments[-1].y2 == pytest.approx(0, abs=1e-6)
    assert r.segment_at(r.length + 250) is r.segments[2]
    seg = r.segments[45]
    assert r.height_at(seg.z + 50) == pytest.approx((seg.y1 + seg.y2) / 2)
    r.scenery(["a"], {"a": RED}, every=10, side=-1.5, both=True, name="post")
    assert sum(len(s.sprites) for s in r.segments) == 2 * math.ceil(len(r.segments) / 10)
    for bad in ((0, 0, 0), (-1, 2, 2)):
        with pytest.raises(HearthValueError):
            r.add(*bad)
    with pytest.raises(HearthValueError):
        r.scenery(["a"], {}, every=0)
    with pytest.raises(HearthValueError):
        Road().segment_at(0)
    with pytest.raises(HearthValueError):
        Road(width=0)


def test_seeing_the_road():
    r = Road(segment_length=100, width=1000)
    r.straight(80)
    view = RoadView(r, height=600, distance=60, colours={"sky": ("#000010", "#000010")})
    c = PixelCanvas.for_cells(60, 20, "octant")
    view.draw(c, 0)
    assert c.get(c.width // 2, 0) == "#000010"
    assert c.get(c.width // 2, c.height - 1) in view.colours["road"] + view.colours["lane"]
    assert c.get(0, int(c.height * 0.7)) in view.colours["grass"]                # beside the road, further up
    left = PixelCanvas.for_cells(60, 20, "octant")
    view.draw(left, 0, x=-0.8)                               # over on the left: the road's middle moves right
    row = [left.get(x, left.height - 3) for x in range(left.width)]
    road_xs = [x for x, v in enumerate(row) if v in view.colours["road"]]
    assert sum(road_xs) / len(road_xs) > left.width / 2
    bend = Road(segment_length=100, width=1000)
    bend.straight(5).add(0, 80, 0, curve=4)
    bc = PixelCanvas.for_cells(60, 20, "octant")
    RoadView(bend, height=600, distance=60).draw(bc, 0)
    far_row = [bc.get(x, int(bc.height * 0.6)) for x in range(bc.width)]
    far_xs = [x for x, v in enumerate(far_row) if v in COLOURS_ROAD]
    assert far_xs and sum(far_xs) / len(far_xs) > bc.width / 2   # bends right


COLOURS_ROAD = ("#6a6a72", "#646470")


def test_scenery_traffic_and_hills_hiding_things():
    r = Road(segment_length=100, width=1000)
    r.straight(40)
    r.segments[12].sprites.append(Sprite(-1.5, ["aa", "aa"], {"a": RED}, width=400))
    view = RoadView(r, height=600, distance=40)
    c = PixelCanvas.for_cells(60, 20, "octant")
    view.draw(c, 0, traffic=[(800, Sprite(0.3, ["bb"], {"b": BLUE}, width=500))])
    assert RED in c.px and BLUE in c.px
    assert view.sprite_at(-1.5, 1250) is not None and view.sprite_at(1.5, 1250) is None
    hilly = Road(segment_length=100, width=1000)
    hilly.straight(5).hill(30, 12).straight(30)
    hilly.segments[45].sprites.append(Sprite(0, ["aa", "aa"], {"a": RED}, width=600))
    hc = PixelCanvas.for_cells(60, 20, "octant")
    RoadView(hilly, height=600, distance=60).draw(hc, 0)
    assert RED not in hc.px                                  # behind the hill


def run(car, seconds, **drive):
    events = []
    for _ in range(round(seconds * 30)):
        events += car.update(1 / 30, **drive)
    return events


def test_cars_crash_spin_out_and_get_going_again():
    r = Road(segment_length=100, width=1000)
    r.straight(100)
    r.scenery(["aa"], {"a": RED}, every=1, side=-1.6, width=600, name="tree")
    car = RoadCar(r, x=-1.6, spin=1.0)
    car.speed = car.max_speed
    events = car.update(1 / 30, gas=True)
    assert events == ["crash"] and car.crashed and car.speed == 0
    angles = []
    for _ in range(29):
        car.update(1 / 30, steer=-1, gas=True)               # no driving while it spins
        angles.append(car.angle)
    assert max(abs(a) for a in angles) > 360 and car.x == pytest.approx(-0.8, abs=0.05)
    car.update(1 / 30, gas=True)
    assert car.state == "recovering" and car.angle == 0 and not car.off_road
    z = car.z
    assert "crash" not in run(car, 2.0, gas=True) and car.state == "driving" and car.z > z + 1000
    assert car.speed > 0                                      # going again, not stuck


def test_cars_steer_bump_feel_the_grass_and_count_laps():
    r = Road(segment_length=100, width=1000)
    r.straight(50)
    car = RoadCar(r)
    run(car, 0.5, steer=1)                                    # crawling, it still steers
    assert car.x > 0.3
    car.x = 0.9
    car.speed = car.max_speed
    events = run(car, 0.3, steer=1, gas=True)
    assert "grass" in events and car.off_road and car.rumble in (-1, 1)
    slow = car.speed
    assert slow < car.max_speed
    assert "road" in run(car, 1.0, steer=-1, gas=True) and car.rumble == 0
    ahead = RoadCar(r, z=car.z + 50, x=car.x, max_speed=4000)
    ahead.speed = 4000
    car.speed = car.max_speed
    events = car.update(1 / 30, gas=True, traffic=[ahead, car])
    assert events == ["bump"] and car.speed == pytest.approx(2800) and abs(car.x - ahead.x) > 0.1
    car.update(1 / 30)
    assert car.angle != 0                                      # a wobble
    lap = RoadCar(r, z=r.length - 10)
    lap.speed = lap.max_speed
    assert "lap" in lap.update(1 / 30, gas=True) and lap.lap == 2 and lap.best is not None
    bend = Road(segment_length=100, width=1000)
    bend.add(0, 60, 0, curve=5)
    drift = RoadCar(bend)
    drift.speed = drift.max_speed
    run(drift, 0.5, gas=True)
    assert drift.x < -0.2                                     # a right bend pushes it left
    keeps = RoadCar(bend, centrifugal=0.0)
    keeps.speed = keeps.max_speed
    run(keeps, 0.5, gas=True)
    assert keeps.x == 0.0
    assert RoadCar(Road()).update(0.1) == []


def test_scaled_blits():
    c = PixelCanvas(20, 20)
    c.blit_scaled(2, 3, ["ab", "c."], {"a": RED, "b": BLUE, "c": "#00ff00"}, 6, 4)
    assert c.get(2, 3) == RED and c.get(7, 3) == BLUE and c.get(2, 6) == "#00ff00" and c.get(7, 6) is None
    assert c.get(8, 3) is None and c.get(2, 7) is None
    cut = PixelCanvas(20, 20)
    cut.blit_scaled(0, 0, ["a"] * 4, {"a": RED}, 2, 10, bottom=4)
    assert cut.get(0, 3) == RED and cut.get(0, 4) is None
    off = PixelCanvas(10, 10)
    off.blit_scaled(-1000, -1000, ["a"], {"a": RED}, 1010, 1005)       # huge, mostly off the canvas
    assert off.get(9, 4) == RED and off.get(0, 5) is None
    off.blit_scaled(0, 0, ["a"], {"a": RED}, 0, 5)                      # nothing to draw
    off.blit_scaled(0, 0, [], {}, 5, 5)


def test_the_gallery():
    scene, _ = _scene("road", build_parser().parse_args(["road"]))
    from hearthglyph.bench.road_ui import PAGES, RoadScene, kart_texture, track, world_texture
    assert isinstance(scene, RoadScene)
    assert track().segments[-1].y2 == pytest.approx(0, abs=1e-6)               # loops back to level
    assert kart_texture().sample(48 * 1.5, 48 * 1.5) in ("#4a8a3a", "#42803a")  # grass in the middle
    assert world_texture().sample(-5, -5) == "#2e66a6"                          # sea all round
    played = []

    class Sounds:
        def play(self, name, volume=1.0):
            played.append(name)
    sc = RoadScene(mode="quadrant", sounds=Sounds())
    app = App(sc, headless=(80, 24))
    app.step(dt=1 / 15, frames=30)
    car = sc.car
    assert car.speed > 0 and car.z > 0                        # the throttle is on by itself
    x0 = car.x
    app.feed("right")
    app.step(dt=1 / 15, frames=3)
    assert car.x > x0                                         # steered
    car.z = sc.road.length - 50
    app.step(dt=1 / 15, frames=2)
    assert car.lap == 2 and car.best is not None and "coin" in played
    car.x, car.state = -1.7, "driving"
    while car.hit() is None:
        car.z += 50
    app.step(dt=1 / 15, frames=2)
    assert car.crashed and "thud" in played and sc.shake > 0
    app.feed("2")
    app.step(dt=1 / 15, frames=20)
    k = sc.kart
    assert sc.kart_speed > 0 and k.floor.sample(k.x, k.y) in ("#5a5a64", "#f0f0f0", "#d02a2a")   # on the track
    app.feed("3")
    h = sc.fly.height
    app.feed("up")
    app.step(dt=1 / 15, frames=5)
    assert sc.fly.height > h
    app.feed("a", "m", "space")
    app.step(dt=0)
    assert not sc.auto and sc.paused and sc.mode != "quadrant" and len(PAGES) == 3
    app.feed("q")
    app.step(dt=0)
    assert not app.running
