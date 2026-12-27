"""Shared options (theme, speed), App.speed, and Alien Chase's difficulties and high scores."""
from __future__ import annotations

import argparse
import random
import re

import pytest

from hearthglyph.errors import HearthValueError
from hearthglyph.games.chase import DIFFICULTIES, ChaseMenu, ChaseScene, ChaseScores
from hearthglyph.games.options import SPEEDS, OptionsScene, apply, settings
from hearthglyph.games.title import TitleScene
from hearthglyph.realm.geometry import Vec
from hearthglyph.term import App, Scene
from hearthglyph.term.theme import current, set_theme


@pytest.fixture(autouse=True)
def ember_after():
    yield
    set_theme("ember")                                  # the theme is global: put it back


# ------------------------------------------------------------------ App.speed
class Clock(Scene):
    def __init__(self):
        self.t = 0.0

    def update(self, dt):
        self.t += dt


def test_speed_scales_scene_time_but_not_toasts():
    clock = Clock()
    app = App(clock, headless=(20, 5))
    assert app.speed == 1.0
    app.speed = 2
    app.toast("hi", "info", 1.0)
    app.step(dt=0.4)
    assert clock.t == pytest.approx(0.8) and app.time == pytest.approx(0.4) and app.toasts
    app.step(dt=0.7)
    assert not app.toasts                               # gone after 1.1 real seconds, not 0.55
    for bad in (0, 5, -1, "fast", True, None):
        with pytest.raises(HearthValueError):
            app.speed = bad


# ------------------------------------------------------------------ shared options
def test_options_defaults_and_apply(tmp_path):
    opts = settings(tmp_path)
    assert opts["theme"] == "ember" and opts["speed"] == "normal" and opts["chase_difficulty"] == "normal"
    app = App(Clock(), headless=(20, 5))
    opts["theme"], opts["speed"] = "frost", "fastest"
    apply(app, settings(tmp_path))
    assert current().name == "frost" and app.speed == SPEEDS["fastest"]
    opts.update(theme="no-such-theme", speed="ludicrous")
    apply(app, settings(tmp_path))
    assert current().name == "ember" and app.speed == 1.0


def test_damaged_options_fall_back(tmp_path):
    opts = settings(tmp_path)
    opts["theme"] = "mono"
    opts.store.path("settings").write_text("{ broken", encoding="utf-8")
    app = App(Clock(), headless=(20, 5))
    apply(app)                                          # reads hearthglyph's real (per-test) folder
    assert current().name in ("ember", "mono")


def test_options_screen_changes_and_saves(tmp_path):
    opts = settings(tmp_path)
    app = App(OptionsScene(opts), headless=(70, 20))
    screen = app.step()
    assert "Theme" in screen and "‹ ember ›" in screen and "Theme preview" in screen
    app.feed("right")
    assert "‹ frost ›" in app.step() and current().name == "frost" and settings(tmp_path)["theme"] == "frost"
    app.feed("left", "left")
    app.step()
    assert current().name == "brass"                    # past ember, round to the last theme
    app.feed("down", "right")
    screen = app.step()
    assert "‹ fast ›" in screen and app.speed == SPEEDS["fast"] and settings(tmp_path)["speed"] == "fast"
    app.feed("enter")                                   # enter steps forward too
    app.step()
    assert app.speed == SPEEDS["fastest"]
    from hearthglyph.term.motion import reduce_motion
    app.feed("down", "right")                           # Reduce motion: on
    screen = app.step()
    assert "‹ on ›" in screen and reduce_motion() and settings(tmp_path)["reduce_motion"] == "on"
    assert "no screen shake" in screen
    app.feed("left")
    app.step()
    assert not reduce_motion() and settings(tmp_path)["reduce_motion"] == "off"
    app.feed("down", "right")                           # Volume: 80 → 90
    screen = app.step()
    assert "‹ 90 ›" in screen and settings(tmp_path)["volume"] == 90
    app.feed("down", "left")                            # Music: 70 → 60
    screen = app.step()
    assert re.search(r"Music +‹ 60 ›", screen) and settings(tmp_path)["music_volume"] == 60
    app.feed("down", "right")                           # Captions: on
    screen = app.step()
    assert re.search(r"Captions +‹ on ›", screen) and settings(tmp_path)["captions"] == "on" and "arrow for its side" in screen
    app.feed("down", "right", "left")                   # Mono sound: on, then off
    screen = app.step()
    assert re.search(r"Mono sound +‹ off ›", screen) and settings(tmp_path)["mono"] == "off"
    app.feed("down")                                    # Language: English still
    screen = app.step()
    assert re.search(r"Language +‹ English ›", screen) and "Language: the words in menus" in screen
    app.feed("down", "enter")                           # Back
    app.step()
    assert not app.stack


def test_reduce_motion_is_applied_from_the_saved_options(tmp_path):
    from hearthglyph.games.options import apply
    from hearthglyph.term.motion import reduce_motion
    opts = settings(tmp_path)
    apply(None, opts)
    assert not reduce_motion()
    opts["reduce_motion"] = "on"
    apply(None, opts)
    assert reduce_motion()


@pytest.mark.parametrize("size", [(30, 8), (60, 16), (120, 40)])
def test_options_screen_at_any_size(size, tmp_path):
    app = App(OptionsScene(settings(tmp_path)), headless=size)
    rng = random.Random(size[0])
    for _ in range(60):
        app.feed(rng.choice(["up", "down", "left", "right", "enter"]))
        app.step()
        if not app.stack:
            app.push(OptionsScene(settings(tmp_path)))


def test_title_has_options_and_the_chase_menu():
    app = App(TitleScene(), headless=(90, 30))
    titles = [it.value for it in app.scene.menu.items]
    app.scene.menu.index = titles.index("options")         # the menu scrolls to it when it's long
    assert "Options" in app.step()
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, OptionsScene)
    app.feed("escape")
    app.step()
    app.scene.menu.index = titles.index("chase")
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, ChaseMenu)


# ------------------------------------------------------------------ difficulties
def test_difficulty_presets_and_overrides():
    normal = ChaseScene(seed=1)
    assert (normal.n, normal.sight, normal.fakeout, normal.difficulty) == (5, 5, 0.25, "normal")
    for name, preset in DIFFICULTIES.items():
        sc = ChaseScene(seed=1, difficulty=name)
        assert (sc.n, sc.sight, sc.fakeout) == (preset["aliens"], preset["sight"], preset["fakeout"])
        assert len(sc.aliens) == preset["aliens"]
    custom = ChaseScene(seed=1, difficulty="hard", aliens=2, fakeout=0.5)
    assert (custom.n, custom.sight, custom.fakeout) == (2, 7, 0.5)
    with pytest.raises(KeyError):
        ChaseScene(difficulty="impossible")


def test_hard_is_harder_than_easy():
    """Simple greedy play: chase the nearest alien. Easy should be won more often."""
    def wins(difficulty):
        won = 0
        for seed in range(40):
            sc = ChaseScene(seed=seed, intro=False, difficulty=difficulty)
            for _ in range(200):
                if sc.state != "play":
                    break
                target = min(sc.aliens, key=lambda a: abs(a.x - sc.player.x) + abs(a.y - sc.player.y))
                options = [Vec(1, 0), Vec(-1, 0), Vec(0, 1), Vec(0, -1)]
                options.sort(key=lambda d: abs(target.x - (sc.player + d).x) + abs(target.y - (sc.player + d).y))
                for d in options:
                    if sc._free(sc.player + d):
                        sc.move(d)
                        break
            won += sc.state == "won"
        return won
    assert wins("easy") > wins("hard")


# ------------------------------------------------------------------ high scores
def test_scores_board_keeps_the_five_best(tmp_path):
    sc = ChaseScores(tmp_path)
    assert sc.best("normal") is None and sc.board("normal") == [] and sc.record("normal") == (0, 0)
    places = [sc.won("normal", t) for t in (30, 20, 25, 40, 35)]
    assert places == [1, 1, 2, 4, 4]
    assert sc.won("normal", 50) is None                 # too slow for the board
    assert sc.won("normal", 10) == 1
    again = ChaseScores(tmp_path)
    assert [e["turns"] for e in again.board("normal")] == [10, 20, 25, 30, 35]
    assert again.best("normal") == 10 and again.record("normal") == (7, 0) and again.best("hard") is None
    again.lost("normal")
    again.won("hard", 44)
    again.reset("normal")
    third = ChaseScores(tmp_path)
    assert third.board("normal") == [] and third.record("normal") == (0, 0) and third.best("hard") == 44
    third.reset()
    assert ChaseScores(tmp_path).best("hard") is None


def test_damaged_scores_start_over(tmp_path):
    sc = ChaseScores(tmp_path)
    sc.store.path("scores").write_text("nope", encoding="utf-8")
    assert ChaseScores(tmp_path).board("normal") == []
    sc.store.save("scores", {"normal": {"best": [{"turns": 9, "when": 1}, {"turns": -2}, "x", {"turns": True}],
                                        "won": -4, "lost": "lots"}, "easy": 5})
    clean = ChaseScores(tmp_path)
    assert clean.board("normal") == [{"turns": 9, "when": 1}] and clean.record("normal") == (0, 0)


def test_a_round_records_wins_and_losses(tmp_path):
    scores = ChaseScores(tmp_path)
    sc = ChaseScene(seed=2, intro=False, fakeout=0.0, scores=scores)
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(0, 1)]
    sc.aliens_prev = list(sc.aliens)
    sc.move(Vec(0, 1))
    assert sc.state == "won" and "A new best!" in sc.message and scores.best("normal") == 1

    sc = ChaseScene(seed=2, intro=False, fakeout=0.0, scores=scores)
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(0, 1)]
    sc.aliens_prev = list(sc.aliens)
    sc.turn = 5
    sc.move(Vec(0, 1))
    assert "#2 on the board" in sc.message

    sc = ChaseScene(seed=2, intro=False, fakeout=0.0, scores=scores, difficulty="hard")
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(1, 1), sc.player + Vec(-1, 1)]   # both step onto us
    sc.aliens_prev = list(sc.aliens)
    sc.move(Vec(0, 1))
    assert sc.state == "lost" and scores.record("hard") == (0, 1)    # counted once


def test_without_scores_nothing_is_recorded(tmp_path):
    sc = ChaseScene(seed=2, intro=False, fakeout=0.0)
    sc.walls.clear()
    sc.aliens = [sc.player + Vec(0, 1)]
    sc.aliens_prev = list(sc.aliens)
    sc.move(Vec(0, 1))
    assert sc.state == "won" and "best" not in sc.message and ChaseScores(tmp_path).best("normal") is None


# ------------------------------------------------------------------ the chase menu
def test_chase_menu_difficulty_play_and_clear(tmp_path):
    opts = settings(tmp_path)
    scores = ChaseScores(tmp_path)
    scores.won("hard", 33)
    app = App(ChaseMenu(scores, opts, seed=4), headless=(80, 30))
    screen = app.step()
    assert "2 normal" in screen and "No wins yet" in screen
    app.feed("right")
    screen = app.step()
    assert "33 turns" in screen and "won 1" in screen and settings(tmp_path)["chase_difficulty"] == "hard"
    assert ChaseMenu(scores, settings(tmp_path)).difficulty == "hard"     # remembered
    app.feed("1")
    assert "4 aliens" in app.step()
    app.feed("3", "enter")
    app.step()
    game = app.scene
    assert isinstance(game, ChaseScene) and game.difficulty == "hard" and game.scores is scores and game.n == 7
    app.feed("escape")
    app.step()
    app.feed("x")
    assert "Clear the hard board" in app.step()
    app.feed("enter")
    app.step()
    assert scores.best("hard") is None and isinstance(app.scene, ChaseMenu)
    app.feed("x")                                       # nothing to clear: no question
    app.step()
    assert isinstance(app.scene, ChaseMenu)
    app.feed("escape")
    app.step()
    assert not app.stack


@pytest.mark.parametrize("size", [(30, 10), (50, 16), (80, 24), (200, 60)])
def test_chase_menu_at_any_size(size, tmp_path):
    scores = ChaseScores(tmp_path)
    for t in (12, 18, 30, 31, 40, 50):
        scores.won("normal", t)
    app = App(ChaseMenu(scores, None), headless=size)
    for k in ("right", "left", "left", "up", "down", "x", "escape"):
        app.feed(k)
        app.step(dt=0.2)


# ------------------------------------------------------------------ the command line
def test_command_line_targets():
    from hearthglyph.__main__ import _scene
    from hearthglyph.cards.saved import SavedGames
    from hearthglyph.cards.ui import TableScene
    from tests.test_saved_cards import play_some
    from hearthglyph.cards import REGISTRY
    ns = argparse.Namespace(seed=None)
    scene, title = _scene("chase", ns)
    assert isinstance(scene, ChaseMenu) and title == "Alien Chase"
    rec, _ = play_some(REGISTRY["hearts"], 3, 20)
    SavedGames().save(rec)
    table, _ = _scene("hearts", ns)
    assert isinstance(table, TableScene) and table.resumed      # the command line resumes too
    table, _ = _scene("hearts", argparse.Namespace(seed=5))
    assert not table.resumed                                    # ...unless a seed asks for a fresh deal
