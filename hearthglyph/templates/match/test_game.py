"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.games.hearth import HearthScene
from hearthglyph.term import App, Key


def test_the_pieces_load_and_a_board_starts_with_a_move():
    found = game.kinds()
    assert 3 <= len(found) <= 8
    for seed in range(5):
        g = game.make(seed)
        assert not g.runs() and g.hint() is not None
        assert {gem.kind for row in g.board for gem in row} <= set(range(len(found)))


def test_a_move_burns_a_line_and_scores():
    g = game.make(1)
    a, b = g.hint()
    assert g.swap(a, b)
    for _ in range(100):
        g.tick(0.05)
        if g.state == "idle":
            break
    assert g.score > 0 and g.moves < 25


def test_the_game_plays_with_your_pieces(tmp_path):
    scene = HearthScene(folder=tmp_path, music=False, make=lambda: game.make(2), title=game.TITLE, name=game.GAME)
    app = App(scene, headless=(80, 24))
    app.step(dt=0)
    shown = app.snapshot()
    assert game.TITLE in shown and game.kinds()[0][1] in shown
    app.feed(Key("h"))
    app.step(dt=0)
    assert scene.shown_hint is not None
