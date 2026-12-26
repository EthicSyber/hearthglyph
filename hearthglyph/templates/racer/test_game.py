"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.term import App


def test_the_course_loads():
    g = game.make(seed=1)
    c = game.course()
    assert g.road.length > 0 and len(g.rivals) == c["rivals"] and g.time == c["start_time"]


def test_a_lap_puts_time_back():
    g = game.make(seed=2)
    while g.state == "countdown":
        g.update(0.1)
    g.car.z, g.car.speed = g.road.length - 50, g.car.max_speed
    before = g.time
    assert "lap" in g.update(0.05, gas=True)
    assert g.time > before + game.course()["lap_time"] - 1


def test_the_race_runs_and_the_end_shows_its_name(tmp_path):
    scene = game.scene(seed=3)
    scene.folder, scene.music = tmp_path, False
    app = App(scene, headless=(80, 24))
    for _ in range(60):
        app.step(dt=0.05)
    assert scene.game.state == "racing" and scene.game.km > 0
    scene.game.time = 0.01
    for _ in range(120):
        app.step(dt=0.05)
    assert game.TITLE in app.snapshot()
