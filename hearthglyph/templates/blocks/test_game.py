"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.games.fall import FallScene
from hearthglyph.term import App, Key


def test_every_piece_fits_its_grid_and_comes_up():
    g = game.make(seed=1)
    p = game.pieces()
    seen = set()
    for _ in range(40):
        seen.add(g.queue.pop(0).kind)
        g.queue.append(g._draw())
    assert set(p["shapes"]) <= seen                      # every shape in a few bags
    assert "pole" in game.drawing()


def test_a_full_row_burns_and_scores():
    from hearthglyph.games.fall import HEIGHT, HIDDEN, WIDTH, Cell
    g = game.make(seed=2)
    bottom = HEIGHT + HIDDEN - 1
    lowest = max(y for _, y, _ in g.piece.cells(x=0, y=0))
    gaps = {x for x, y, _ in g.piece.cells(x=0, y=0) if y == lowest}      # where the piece's bottom lands
    for x in range(WIDTH):
        if x not in gaps:
            g.board[bottom][x] = Cell("#888888")
    while g.move(-1):
        pass
    g.hard_drop()
    for _ in range(200):
        g.tick(0.05)
        if g.rows:
            break
    assert g.rows >= 1 and g.score > 0


def test_the_game_plays_and_keeps_its_name(tmp_path):
    scene = FallScene(folder=tmp_path, music=False, make=lambda: game.make(3), title=game.TITLE, name=game.GAME)
    app = App(scene, headless=(70, 26))
    for key in ("left", "up", "space", "right", "space"):
        app.feed(Key(key))
        app.step(dt=0.1)
    assert game.TITLE in app.snapshot() and scene.game.score >= 0
    assert game.main(["--pieces"]) == 0
