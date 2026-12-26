"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.games.wing import Shot
from hearthglyph.term import App


def test_the_waves_come_in_their_order_with_a_warden():
    w = game.waves()
    g = game.make(seed=1)
    assert g.lives == w["lives"]
    seen = []
    for _ in range(w["warden_every"]):
        g.foes.clear()
        g.pause = 0
        events = g.update(0.01)
        seen += [e[0] for e in events if e[0] in ("wave", "warden")]
    assert seen[-1] == "warden" and seen.count("wave") == w["warden_every"] - 1


def test_lasers_kill_and_score():
    g = game.make(seed=2)
    g.pause = 99
    from hearthglyph.games.wing import Foe
    g.foes = [Foe("drone", g.x, 30, 1, path="fall", vy=0)]
    events = []
    for _ in range(20):
        events += g.update(0.05, fire=True)
    assert any(e[0] == "kill" for e in events) and g.score > 0


def test_the_game_plays_in_your_colours_until_the_last_ship(tmp_path):
    scene = game.scene(seed=3)
    scene.folder, scene.music = tmp_path, False
    app = App(scene, headless=(70, 28))
    for _ in range(40):
        app.step(dt=0.05)
    assert scene.laser == game.waves()["laser"] and scene.game.shots
    g = scene.game
    g.lives, g.safe, g.shield = 1, 0, 0
    g.shots.append(Shot(g.x, g.y, 0, 0, mine=False))
    app.step(dt=0.01)
    assert g.state == "over" and game.TITLE in app.snapshot()
