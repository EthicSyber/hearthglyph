"""Ember Drive: the road racer at night."""
from hearthglyph.games.drive import (BOOST_TIME, LAP_TIME, MAX_SPEED, START_TIME, DriveGame, DriveScene,
                                     course)
from hearthglyph.term import App, Key


def race(seed: int = 1, rivals: int = 0) -> DriveGame:
    g = DriveGame(seed, rivals=rivals)
    events = []
    while g.state == "countdown":
        events += g.update(0.1)
    assert "go" in events and g.state == "racing"
    return g


def test_the_countdown_holds_the_car_then_it_goes():
    g = DriveGame(2)
    g.update(0.5, gas=True)
    assert g.state == "countdown" and g.car.speed == 0 and g.time == START_TIME
    g = race(2)
    for _ in range(50):
        g.update(0.1, gas=True)
    assert g.car.speed > MAX_SPEED * 0.6 and g.km > 0 and g.kmh > 100 and g.time < START_TIME


def test_a_lap_puts_time_back():
    g = race(3)
    g.car.z = g.road.length - 50
    g.car.speed = MAX_SPEED
    before = g.time
    events = g.update(0.05, gas=True)
    assert "lap" in events and g.time > before + LAP_TIME - 1 and g.car.lap == 2
    assert 0 < g.distance < 1000                              # the wrap counts as the short way round


def test_passing_stokes_the_kindle_and_a_boost_burns_it():
    g = race(4, rivals=1)
    rival = g.rivals[0]
    rival.z, rival.x, rival.speed, rival.max_speed = g.car.z + 300, 0.55, 2000, 2000
    g.car.x, g.car.speed = -0.55, MAX_SPEED
    g._gaps[id(rival)] = g._gap(rival)
    events = []
    for _ in range(10):
        events += g.update(0.05, gas=True)
    assert "pass" in events and g.passed == 1 and g.kindle >= 0.2
    assert not g.burn()                                       # not full yet
    g.kindle = 0.99
    g.update(0.0)
    g.kindle = 1.0
    assert g.burn() and g.boost == BOOST_TIME and g.kindle == 0
    for _ in range(10):
        g.update(0.05)                                        # the boost holds the throttle down
    assert g.car.speed > MAX_SPEED
    events = []
    for _ in range(60):
        events += g.update(0.05, gas=True)
    assert "boost-out" in events and g.car.max_speed == MAX_SPEED and g.boost == 0


def test_flat_out_fills_the_kindle_and_says_so():
    g = race(5)
    g.car.speed = MAX_SPEED
    g.kindle = 0.995
    assert "kindled" in g.update(0.1, gas=True)


def test_the_scenery_spins_you_out():
    g = race(6)
    g.car.x, g.car.speed = -1.5, MAX_SPEED                    # among the braziers on the left
    events = []
    for _ in range(40):
        events += g.update(0.05, steer=-1, gas=True)
        if "crash" in events:
            break
    assert "crash" in events and g.car.crashed and g.boost == 0


def test_the_clock_runs_out():
    g = race(7)
    g.time = 10.05
    events = []
    for _ in range(110):
        events += g.update(0.1, gas=True)
        if "over" in events:
            break
    assert "warning" in events and "over" in events and g.state == "over" and g.time == 0
    for _ in range(60):
        g.update(0.1, gas=True)
    assert g.car.speed == 0                                   # it brakes to a stop
    assert course().length > 0


def test_the_scene_draws_burns_and_keeps_the_best(tmp_path):
    scene = DriveScene(seed=3, folder=tmp_path, music=False)
    app = App(scene, headless=(90, 26))
    app.step(dt=0)
    assert "3" in app.snapshot() and "kindle" in app.snapshot()
    for _ in range(80):
        app.step(dt=0.05)
    g = scene.game
    assert g.state == "racing" and g.km > 0
    g.kindle = 1.0
    app.feed(Key("space"))
    app.step(dt=0.05)
    assert g.boost > 0
    app.feed(Key("a"))
    app.step(dt=0.05)
    assert not scene.auto
    g.time = 0.01
    for _ in range(120):
        app.step(dt=0.05)
    assert g.state == "over" and "Out of time" in app.snapshot()
    assert scene.best == round(g.km, 3) or abs(scene.best - g.km) < 1e-6
    assert DriveScene(folder=tmp_path, music=False).best > 0
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, DriveScene) and app.scene.game.state == "countdown"
    assert DriveScene.animated


def test_steering_over_lets_go_of_the_other_arrow_where_releases_never_come(tmp_path):
    scene = DriveScene(seed=1, folder=tmp_path, music=False)
    app = App(scene, headless=(60, 24))
    assert DriveScene.key_releases and DriveScene.key_latch <= 0.25
    for _ in range(4):
        app.feed(Key("left"))
        app.step(dt=0.05)
    app.feed(Key("right"))
    app.step(dt=0.05)
    assert scene.held("right") and not scene.held("left")


def test_a_road_of_your_own_with_its_clock_cars_and_colours(tmp_path):
    import pytest
    from hearthglyph.errors import HearthValueError
    from hearthglyph.games.drive import road_from
    road = road_from([["straight", 20], ["curve", 30, -3, 10], ["hill", 25, -12], ["level", 10]])
    assert len(road.segments) == 85 and any(s.curve < 0 for s in road.segments)
    for bad in ([], [["loop", 5]], [["straight", 0]], [["curve"]], ["nonsense"]):
        with pytest.raises(HearthValueError):
            road_from(bad)
    g = DriveGame(1, rivals=2, road=road, scenery=["rocks"], start_time=20, lap_time=5)
    assert len(g.rivals) == 2 and g.time == 20 and g.lap_bonus == 5
    assert {sp.name for s in road.segments for sp in s.sprites} <= {"rock"}
    for kw in ({"rivals": 9}, {"scenery": ["castles"]}, {"start_time": 0}):
        with pytest.raises(HearthValueError):
            DriveGame(**kw)
    scene = DriveScene(folder=tmp_path, music=False, make=lambda: DriveGame(1, road=road_from([["straight", 40]])),
                       title="Dusk run", name="dusk", colours={"fog": "#d8885a", "sky": ("#1a1e4a", "#e8905a")},
                       car={"a": "#1a2a5a"})
    app = App(scene, headless=(60, 20))
    app.step(dt=0.05)
    assert scene.view.fog == "#d8885a" and scene.view.colours["sky"][0] == "#1a1e4a"
    scene.game.state, scene.game.time = "racing", 0.01
    for _ in range(80):
        app.step(dt=0.05)
    assert "Dusk run: out of time" in app.snapshot()
    app.feed(Key("enter"))
    app.step(dt=0)
    assert app.scene.name == "dusk" and app.scene.car_colours == {"a": "#1a2a5a"}
