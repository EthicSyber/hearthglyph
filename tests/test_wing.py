"""Ember Wing: the shoot-'em-up."""
from hearthglyph.games.wing import BOSS_EVERY, HEIGHT, KINDS, LIVES, WIDTH, Foe, Shot, Spark, WingGame, WingScene
from hearthglyph.term import App, Key


def kinds(events):
    return [e[0] for e in events]


def test_waves_come_in_and_the_ship_flies_within_the_field():
    g = WingGame(1)
    events = []
    for _ in range(30):
        events += g.update(0.1)
    assert ("wave", 1) in events and g.wave == 1 and g.foes
    for _ in range(40):
        g.update(0.1, dx=-1, dy=-1)
    assert g.x == 5 and g.y == HEIGHT * 0.35
    for _ in range(40):
        g.update(0.1, dx=1, dy=1)
    assert g.x == WIDTH - 5 and g.y == HEIGHT - 5


def test_lasers_fire_on_a_beat_and_kill():
    g = WingGame(2)
    g.foes = [Foe("drone", g.x, g.y - 20, 1, path="fall", vy=0)]
    g.foes[0].y = 18
    g.x = g.foes[0].x
    events = []
    for _ in range(20):
        events += g.update(0.05, fire=True)
    assert kinds(events).count("fire") >= 4
    assert "kill" in kinds(events) and g.score >= KINDS["drone"][3]


def test_more_lasers_spread_and_tougher_foes_take_more_hits():
    g = WingGame(3)
    g.power = 3
    g.update(0.01, fire=True)
    assert len([s for s in g.shots if s.mine]) == 3
    g.shots.clear()
    gun = Foe("gunship", g.x, 18, KINDS["gunship"][2], path="fall", vy=0, cool=99)
    g.foes = [gun]
    g.power = 1
    events = []
    for _ in range(40):
        events += g.update(0.05, fire=True)
        gun.x = gun.x0 = g.x
        gun.cool = 99
        if "kill" in kinds(events):
            break
    assert kinds(events).count("hit") == KINDS["gunship"][2] - 1 and "kill" in kinds(events)


def test_being_hit_costs_a_ship_then_a_moment_safe_and_the_last_ends_it():
    g = WingGame(4)
    g.pause = 99
    g.shots.append(Shot(g.x, g.y, 0, 0, mine=False))
    assert "hurt" in kinds(g.update(0.01)) and g.lives == LIVES - 1 and g.safe > 0
    g.shots.append(Shot(g.x, g.y, 0, 0, mine=False))
    assert "hurt" not in kinds(g.update(0.01))                # still safe
    g.safe, g.shield = 0, 5
    g.shots.append(Shot(g.x, g.y, 0, 0, mine=False))
    assert "shield-hit" in kinds(g.update(0.01)) and g.lives == LIVES - 1 and g.shield == 0
    g.lives, g.safe = 1, 0
    g.foes = [Foe("drone", g.x, g.y, 1, path="fall", vy=0)]
    events = g.update(0.01)
    assert "over" in kinds(events) and g.state == "over"


def test_sparks_power_up_and_shield():
    g = WingGame(5)
    g.pause = 99
    g.sparks = [Spark(g.x, g.y, "laser")]
    assert ("spark", "laser") in g.update(0.01) and g.power == 2
    g.sparks = [Spark(g.x, g.y, "shield")]
    assert ("spark", "shield") in g.update(0.01) and g.shield > 0


def test_a_warden_every_fifth_wave_fires_three_ways():
    g = WingGame(6)
    g.wave = BOSS_EVERY - 1
    g.pause = 0
    assert ("warden",) in g.update(0.01)
    boss = g.foes[0]
    assert boss.kind == "warden" and boss.hp >= KINDS["warden"][2]
    counts = set()
    for t in (0.5, 4.5, 8.5):
        boss.t, boss.y, boss.cool = t, 16, 0
        g.shots.clear()
        g._move_foes(0.0)
        counts.add(len([s for s in g.shots if not s.mine]))
    assert counts == {3, 7, 12}
    boss.hp = 1
    g.x = boss.x
    g.shots = [Shot(boss.x, boss.y, 0, 0)] + [Shot(1, 1, 0, 0, mine=False)]
    events = g.update(0.0)
    assert "kill" in kinds(events) and not [s for s in g.shots if not s.mine] and g.sparks


def test_the_scene_plays_and_keeps_the_best(tmp_path):
    scene = WingScene(seed=3, folder=tmp_path, music=False)
    app = App(scene, headless=(70, 28))
    for _ in range(80):
        app.step(dt=0.05)
    assert "wave 1" in app.snapshot() and scene.game.shots
    app.feed(Key("f"))
    app.step(dt=0.05)
    assert not scene.auto
    scene.game.score = 1234
    scene.game.lives, scene.game.safe, scene.game.shield = 1, 0, 0
    scene.game.shots.append(Shot(scene.game.x, scene.game.y, 0, 0, mine=False))
    app.step(dt=0.01)
    assert scene.game.state == "over" and "The last ship is down" in app.snapshot()
    assert scene.best == 1234 and WingScene(folder=tmp_path, music=False).best == 1234
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, WingScene) and app.scene.game.score == 0
    assert WingScene.animated


def test_a_fast_laser_cannot_slip_through_a_foe_between_frames():
    g = WingGame(7)
    g.pause = 99
    g.foes = [Foe("drone", 30, 40, 1, path="fall", vy=0)]
    g.shots = [Shot(30, 60, 0, -400)]                           # 40 units in one step, past the drone
    assert "kill" in kinds(g.update(0.1))


def test_turning_round_lets_go_of_the_other_arrow_where_releases_never_come(tmp_path):
    scene = WingScene(seed=1, folder=tmp_path, music=False)
    app = App(scene, headless=(60, 26))
    assert WingScene.key_releases and WingScene.key_latch <= 0.25
    app.step(dt=0.05)
    for _ in range(4):                                         # holding right: a press and repeats
        app.feed(Key("right"))
        app.step(dt=0.05)
    assert scene.held("right")
    app.feed(Key("left"))                                      # straight over to left
    app.step(dt=0.05)
    assert scene.held("left") and not scene.held("right")
    x = scene.game.x
    app.step(dt=0.1)
    assert scene.game.x < x                                    # going left at once, not stuck


def test_waves_of_your_own_with_wardens_gunships_and_colours(tmp_path):
    import pytest
    from hearthglyph.errors import HearthValueError
    g = WingGame(1, waves=["rocks", "dive"], lives=5, warden_every=3, gunships_from=0)
    assert g.lives == 5
    came = []
    for _ in range(6):
        g.foes.clear()
        g.pause = 0
        for e in g.update(0.01):
            if e[0] in ("wave", "warden"):
                came.append((e[0], {f.kind for f in g.foes}))
    kinds = [k for _, k in came]
    assert [c for c, _ in came] == ["wave", "wave", "warden", "wave", "wave", "warden"]
    assert kinds[0] == {"rock"} and kinds[1] == {"drone"} and kinds[3] == {"rock"}   # no gunships, in order
    assert WingGame(warden_every=0).warden_every == 0
    for kw in ({"waves": []}, {"waves": ["spiral"]}, {"lives": 0}, {"warden_every": -1}):
        with pytest.raises(HearthValueError):
            WingGame(**kw)
    scene = WingScene(folder=tmp_path, music=False, make=lambda: WingGame(2, lives=1), title="Star wing", name="star",
                      ship={"h": "#2a3a5a"}, laser="#3affa0")
    app = App(scene, headless=(50, 24))
    for _ in range(30):
        app.step(dt=0.05)
    g = scene.game
    g.safe = g.shield = 0
    g.shots.append(Shot(g.x, g.y, 0, 0, mine=False))
    app.step(dt=0.01)
    assert "Star wing: game over" in app.snapshot()
    app.feed(Key("enter"))
    app.step(dt=0)
    assert app.scene.laser == "#3affa0" and app.scene.name == "star" and app.scene.game.lives == 1
