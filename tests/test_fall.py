"""Ember Fall: the falling-block puzzle that burns."""
import pytest

from hearthglyph.games.fall import (BLAST_TIME, BRANDS, BURN_TIME, HEIGHT, HIDDEN, SHAPES, WIDTH, Cell, FallGame,
                                    FallScene, Piece, speed_for)
from hearthglyph.term import App, Key

B = HEIGHT + HIDDEN - 1                                   # the bottom row


def empty(seed=1) -> FallGame:
    g = FallGame(seed)
    g.board = [[None] * WIDTH for _ in range(HEIGHT + HIDDEN)]
    return g


def row(*holes, cinder=None):
    return [None if x in holes else Cell("#fff", x == cinder) for x in range(WIDTH)]


def test_the_pieces_and_the_bag():
    assert all(len(cells) == 4 for cells, _, _ in SHAPES.values()) and len(SHAPES) == 7
    assert all(len(cells) == 5 for cells, _, _ in BRANDS.values())
    p = Piece("fork")
    assert sorted(p.cells(turn=4)) == sorted(p.cells(turn=0)) and sorted(p.cells(turn=1)) != sorted(p.cells())
    g = FallGame(3)
    seen = [g.piece.kind] + [q.kind for q in g.queue]
    for _ in range(3):
        seen.append(g._draw().kind)
    assert set(seen) == set(SHAPES)                       # the first bag: each piece once
    later = {g._draw().kind for _ in range(16)}
    assert later & set(BRANDS)                            # a brand in the second bag
    assert speed_for(1) == pytest.approx(0.8) and speed_for(30) == 0.05
    assert FallGame(5).queue[0].kind == FallGame(5).queue[0].kind            # a seed fixes them


def test_moving_turning_and_kicking_off_the_wall():
    g = empty()
    g.piece = Piece("spar", turn=1, x=-2, y=4)            # standing up, against the left wall
    assert not g.move(-1) and g.move(1) and g.move(-1)
    assert g.rotate(1)                                    # lying down needs room: nudged right
    assert min(x for x, _, _ in g.piece.cells()) == 0
    g.piece = Piece("log", x=4, y=5)
    d = g.ghost()
    assert d == B - 6 and g.hard_drop() == d and g.score == 2 * d
    assert g.board[B][4] and g.board[B][5] and g.piece is not None    # the next piece came in


def test_a_full_row_burns_away():
    g = empty()
    g.board[B] = row(9)
    g.board[B - 1] = row(*range(1, 10))                   # a lone cell on the row above
    g.piece = Piece("spar", turn=1, x=7, y=0)
    g.hard_drop()
    assert g.burning == [B] and g.busy and ("burn", [B], 0) in g.events
    assert not g.move(1)                                  # pieces wait while it burns
    g.tick(BURN_TIME / 2)
    assert g.burning
    g.tick(BURN_TIME)
    assert not g.busy and g.rows == 1 and g.board[B][0] is not None and g.board[B][9] is not None
    assert g.score == 2 * g.events[0][1] + 100 if g.events[0][0] == "drop" else g.score >= 100


def test_a_cinder_detonates_and_what_is_above_settles():
    g = empty()
    g.board[B] = row(9, cinder=2)
    g.board[B - 1] = row(*[x for x in range(WIDTH) if x != 2])          # inside the blast
    g.board[B - 4] = row(*[x for x in range(WIDTH) if x != 3])          # above it: will fall
    g.board[B - 5] = row(*[x for x in range(WIDTH) if x != 7])          # outside its columns: stays
    g.piece = Piece("spar", turn=1, x=7, y=0)
    g.hard_drop()
    g.tick(BURN_TIME + 0.01)
    assert g.blasts == [(2, B)] and any(e[0] == "blast" for e in g.events) and all(c is None for c in g.board[B])
    g.tick(BLAST_TIME + 0.01)
    assert not g.busy
    assert g.board[B][2] is None and g.board[B][3] is not None          # the blast took it; the cell fell
    assert g.board[B - 4][7] is not None                                 # out of the blast, only shifted down
    assert [g.board[y][9] is not None for y in (B - 2, B - 1, B)] == [True] * 3      # the spar's rest
    assert g.score >= 100 + 25


def test_a_settled_row_burns_again_in_a_chain():
    g = empty()
    g.board[B] = row(9, cinder=5)
    g.board[B - 1] = row(4, 5, 6, 9)
    g.board[B - 2] = row(*[x for x in range(WIDTH) if x not in (4, 5, 6)])
    g.piece = Piece("spar", turn=1, x=7, y=0)
    g.hard_drop()
    g.tick(BURN_TIME + 0.01)
    g.events.clear()
    g.tick(BLAST_TIME + 0.01)
    burns = [e for e in g.events if e[0] == "burn"]
    assert burns and burns[0][2] == 1 and g.burning == [B]              # the chain: a second row on fire
    g.tick(BURN_TIME + 0.01)
    assert g.rows == 2 and all(c is None for c in g.board[B][:9])


def test_the_game_ends_when_a_piece_cannot_come_in():
    g = empty()
    for y in range(HIDDEN, HIDDEN + 3):
        g.board[y] = row(9)
    g.piece = Piece("log", x=4, y=0)
    g.hard_drop()
    assert g.over and ("over",) in g.events
    assert not g.move(1) and not g.rotate() and g.hard_drop() == 0


def test_holding_a_piece():
    g = FallGame(2)
    first, coming = g.piece.kind, g.queue[0].kind
    assert g.hold() and g.held.kind == first and g.piece.kind == coming
    assert not g.hold()                                   # once a piece
    g.hard_drop()
    assert g.hold() and g.piece.kind == first


def test_the_scene_plays_burns_and_keeps_the_best(tmp_path):
    scene = FallScene(seed=4, folder=tmp_path, music=False)
    app = App(scene, headless=(70, 26))
    app.step(dt=0)
    shown = app.snapshot()
    assert "Ember Fall" in shown and "next" in shown and "score 0" in shown
    g = scene.game
    g.board = [[None] * WIDTH for _ in range(HEIGHT + HIDDEN)]
    g.board[B] = row(9, cinder=4)
    g.piece = Piece("spar", turn=1, x=7, y=0)
    app.feed(Key("space"))
    app.step(dt=0.1)
    assert g.burning and scene.sparks and "▒" in app.snapshot() + "▓"
    app.step(dt=BURN_TIME)
    app.step(dt=0.05)
    assert "✶" in app.snapshot() and scene.shake.active
    for _ in range(10):
        app.step(dt=0.1)
    app.feed(Key("p"))
    app.step(dt=0)
    assert "paused" in app.snapshot()
    app.feed(Key("left"))
    app.step(dt=1)
    app.feed(Key("p"))
    for _ in range(400):                                  # let it pile up to the top
        app.feed(Key("space"))
        app.step(dt=0.05)
        if g.over:
            break
    assert g.over and "The fire's out" in app.snapshot()
    assert scene.best == g.score and FallScene(folder=tmp_path, music=False).best == g.score
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, FallScene) and app.scene is not scene and not app.scene.game.over


def test_a_landing_piece_flares_and_puffs_embers(tmp_path):
    scene = FallScene(seed=4, folder=tmp_path, music=False)
    app = App(scene, headless=(70, 26))
    app.step(dt=0)
    g = scene.game
    g.board = [[None] * WIDTH for _ in range(HEIGHT + HIDDEN)]
    g.piece = Piece("fork", x=3, y=2)
    app.feed(Key("space"))
    app.step(dt=0.02)
    assert len(scene.landed) == 4 and scene.land_t > 0 and scene.sparks and scene.shake.active
    assert "██" not in app.snapshot()                                            # glowing embers, not flat bricks
    app.step(dt=0.5)
    assert scene.land_t == 0


def test_scenes_that_move_on_their_own_ask_to_be_redrawn(tmp_path):
    """A scene that changes without a key must say so (``animated``), or a real terminal only
    redraws it when a key is pressed."""
    from hearthglyph.bench.sequencer import Sequencer
    from hearthglyph.bench.tracker import Tracker
    from hearthglyph.bench.voicelab import VoiceLab
    from hearthglyph.games.beat import BeatScene
    from hearthglyph.term.music import Music
    from hearthglyph.term.sound import Player
    quiet = Player(command=lambda p: None, enabled=True)
    assert FallScene(folder=tmp_path, music=False).animated
    assert BeatScene("title", music=Music(quiet), folder=tmp_path).animated
    t = Tracker(player=quiet, clock=lambda: 0.0)
    assert not t.animated
    t.playing = (0.0, [], 1.0)
    assert t.animated
    seq = Sequencer(music=Music(quiet))
    assert not seq.animated
    seq.playing = True
    assert seq.animated
    lab = VoiceLab(player=quiet)
    assert not lab.animated
    lab.typing = 0.0
    assert lab.animated


def test_pieces_of_your_own_with_no_brands_and_the_scene_named_for_them(tmp_path):
    import pytest
    from hearthglyph.errors import HearthValueError
    from hearthglyph.games.fall import FallGame, FallScene
    from hearthglyph.term import App
    shapes = {"bar": ([(0, 0), (1, 0), (2, 0)], 3, "#7ec8ff"), "dot": ([(0, 0)], 1, "#ffd27a")}
    g = FallGame(1, shapes=shapes, brands={}, cinders=0)
    kinds = set()
    for _ in range(30):
        kinds.add(g.queue.pop(0).kind)
        g.queue.append(g._draw())
    assert kinds == {"bar", "dot"} and g.piece.colour in ("#7ec8ff", "#ffd27a")
    assert all(p.cinder is None for p in g.queue)
    for bad in ({}, {"x": ([(3, 0)], 3, "#fff")}, {"x": ([(0, 0)], 9, "#fff")}, {"x": "nonsense"}):
        with pytest.raises(HearthValueError):
            FallGame(shapes=bad)
    with pytest.raises(HearthValueError):
        FallGame(cinders=2)
    scene = FallScene(folder=tmp_path, music=False, make=lambda: FallGame(2, shapes=shapes), title="Bricks",
                      name="bricks")
    app = App(scene, headless=(60, 26))
    app.step(dt=0)
    assert "Bricks" in app.snapshot()
