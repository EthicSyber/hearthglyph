"""The launcher's games: Alien Chase's rules, intro and drawing."""
from hearthglyph.games.chase import ChaseScene, FLY_IN, VERSUS
from hearthglyph.realm.geometry import Vec
from hearthglyph.term import App


def run(scene, size=(80, 24), seconds=0.0, frames=40):
    app = App(scene, headless=size)
    app.step(dt=seconds / frames if seconds else 0.0, frames=frames)
    return app


def test_intro_beams_every_alien_then_versus_then_play():
    sc = ChaseScene(seed=1)
    app = run(sc, seconds=FLY_IN / 2)
    assert sc.phase == "intro" and "Incoming" in app.snapshot()
    app.step(dt=0.1, frames=80)                    # 8 s: enough for 5 drops and the fly-out
    assert sc.phase in ("versus", "play")
    app.step(dt=0.1, frames=int(VERSUS / 0.1) + 2)
    assert sc.phase == "play"
    assert "caught 0" in app.snapshot()


def test_any_key_skips_the_intro_without_moving():
    sc = ChaseScene(seed=1)
    app = run(sc, seconds=0.2)
    start = sc.player
    app.feed("down")
    app.step()
    assert sc.phase == "play" and sc.player == start and sc.turn == 1


def test_catching_and_losing():
    sc = ChaseScene(seed=2, intro=False, fakeout=0.0)
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(0, 1)]
    sc.aliens_prev = list(sc.aliens)
    sc.move(Vec(0, 1))
    assert sc.state == "won" and sc.caught == 1 and sc.sparkles

    sc = ChaseScene(seed=2, intro=False, fakeout=0.0)
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(0, 2)]
    sc.aliens_prev = list(sc.aliens)
    sc.move(Vec(1, 0))                             # step aside; the alien closes in
    sc.move(Vec(0, 1))
    assert sc.state in ("lost", "play")            # it either got us or is adjacent
    assert abs(sc.aliens[0].x - sc.player.x) + abs(sc.aliens[0].y - sc.player.y) <= 1 or sc.state == "lost"


def test_board_is_pixel_art_with_grey_aliens():
    from hearthglyph.games.chase_art import ALIEN, PALETTE
    for size, frames in ALIEN.items():
        assert len({len(f[0]) for f in frames}) == 1 and all(len(set(map(len, f))) == 1 for f in frames)
        assert all(ch == "." or ch in PALETTE for f in frames for row in f for ch in row)
    sc = ChaseScene(seed=3, intro=False)
    app = run(sc)
    svg = app.screenshot()
    assert PALETTE["g"] in svg            # aliens are drawn
    assert "#3d6b2e" in svg or "#41722f" in svg or "#3a6630" in svg   # on textured grass


def test_draws_in_both_sizes_through_every_phase():
    for size, expect in (((80, 24), "small"), ((120, 36), "large")):
        sc = ChaseScene(seed=3)
        app = run(sc, size=size)
        for _ in range(60):
            app.step(dt=0.2)
        assert sc.size == expect and sc.phase == "play"
        app.feed("down", "left", "left", "down")
        app.step(dt=0.05, frames=5)
        assert "Alien Chase" in app.snapshot()
