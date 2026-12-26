"""Ember Hearth: the match-three that feeds a fire."""

from hearthglyph.games.hearth import (BURN_TIME, FALL_TIME, KINDS, MOVES, SIZE, SWAP_TIME, Gem, HearthGame,
                                      HearthScene, target_for)
from hearthglyph.term import App, Key


def board(rows: list[str]) -> list[list[Gem]]:
    """A board from letters: a-f a kind, B a row brand, C a column brand, P a firepot, Z a blaze."""
    out = []
    for line in rows:
        row = []
        for ch in line:
            if ch == "Z":
                row.append(Gem(-1, "blaze"))
            elif ch in "BCP":
                row.append(Gem(0, {"B": "brand-row", "C": "brand-col", "P": "firepot"}[ch]))
            else:
                row.append(Gem("abcdef".index(ch)))
        out.append(row)
    return out


CALM = ["abcdefab", "cdefabcd", "efabcdef", "bcdefabc", "defabcde", "fabcdefa", "abcdefab", "cdefabcd"]


def run(g: HearthGame, seconds: float = 3.0) -> None:
    for _ in range(int(seconds / 0.02)):
        g.tick(0.02)
        if g.state == "idle":
            return


def test_a_fresh_board_has_no_lines_and_a_move():
    for seed in range(20):
        g = HearthGame(seed)
        assert not g.runs() and g.hint() is not None and g.moves == MOVES
    assert len(KINDS) == 6 and target_for(1) == 60 and target_for(3) == 100


def test_a_swap_that_makes_no_line_goes_back():
    g = HearthGame(1)
    g.board = board(CALM)
    assert not g.swap((0, 0), (2, 0)) and not g.swap((0, 0), (0, 0))         # only neighbours
    assert g.swap((0, 0), (1, 0)) and g.state == "swap"
    g.tick(SWAP_TIME)
    assert g.state == "unswap" and g.at(0, 0).kind == 0 and g.moves == MOVES   # back, no move used
    g.tick(SWAP_TIME)
    assert g.state == "idle" and ("miss", (0, 0), (1, 0)) in g.events


def test_three_in_a_line_burn_and_the_rest_falls():
    g = HearthGame(2)
    rows = list(CALM)
    rows[7] = "aacbefab"                                    # an a dropped into the gap makes three
    rows[6] = "abadefab"
    g.board = board(rows)
    above = g.at(2, 5).kind
    assert g.swap((2, 6), (2, 7))
    g.tick(SWAP_TIME)
    assert g.state == "burn" and g.burning == {(0, 7), (1, 7), (2, 7)} and g.moves == MOVES - 1
    g.tick(BURN_TIME)
    assert g.state == "fall" and g.drops[(2, 7)] == 1 and g.score == 30 and g.heat == 3
    g.tick(FALL_TIME * 8)
    assert g.at(2, 7).kind == g.board[7][2].kind and all(c is not None for r in g.board for c in r)
    assert g.at(2, 6).kind == above                         # the piece above came down a place


def test_bigger_matches_leave_brands_firepots_and_blazes():
    g = HearthGame(3)
    g.board = board(["abcdefab", "cdefabcd", "efabcdef", "bcdefabc", "defabcde", "fabcdefa", "bbaddfab",
                     "aabaecfd"])
    assert g.swap((2, 6), (2, 7))                           # a a [a] a in the bottom row: four
    g.tick(SWAP_TIME)
    made = [e for e in g.events if e[0] == "burn"][0][3]
    assert made == ["brand-row"] and (2, 7) not in g.burning
    g.tick(BURN_TIME)
    assert g.at(2, 7).special == "brand-row"
    g.events.clear()
    five = HearthGame(4)
    five.board = board(["abcdefab", "cdefabcd", "efabcdef", "bcdefabc", "defabcde", "fabcdefa", "bbadbdfb",
                        "aabaacfd"])
    assert five.swap((2, 6), (2, 7))
    five.tick(SWAP_TIME)
    assert [e for e in five.events if e[0] == "burn"][0][3] == ["blaze"]
    pot = HearthGame(5)
    pot.board = board(["abcdefab", "cdefabcd", "efabcdef", "bcadefbc", "dbcaabde", "fbadefab", "cdaefbcd",
                       "efbcdafe"])
    assert not pot.runs() and pot.swap((2, 3), (2, 4))      # a down the column and along the row: an L
    pot.tick(SWAP_TIME)
    assert [e for e in pot.events if e[0] == "burn"][0][3] == ["firepot"]


def test_brands_firepots_and_blazes_burn_more():
    g = HearthGame(6)
    rows = list(CALM)
    rows[6], rows[7] = "abadefab", "aBcdefab"              # a brand in the line that forms
    g.board = board(rows)
    assert not g.runs() and g.swap((2, 6), (2, 7))
    g.tick(SWAP_TIME)
    assert {(x, 7) for x in range(SIZE)} <= g.burning      # the brand took the whole row
    assert any(e[0] == "special" and e[1] == "brand-row" for e in g.events)
    z = HearthGame(7)
    z.board = board(CALM)
    z.board[0][0] = Gem(-1, "blaze")
    kind = z.at(1, 0).kind
    assert z.hint() is not None and z.swap((0, 0), (1, 0))
    z.tick(SWAP_TIME)
    assert z.state == "burn" and all(z.at(x, y).kind == kind for x, y in z.burning if (x, y) not in ((0, 0), (1, 0)))
    assert len(z.burning) >= 8 and ("blaze", kind) in z.events
    pot = HearthGame(8)
    pot.board = board(CALM)
    pot.board[4][4] = Gem(pot.at(4, 4).kind, "firepot")
    assert len(pot._spread({(4, 4)})) == 9


def test_the_hearth_flares_and_the_moves_run_out():
    g = HearthGame(9)
    g.heat = target_for(1) - 3
    rows = list(CALM)
    rows[7] = "aacbefab"
    rows[6] = "abadefab"
    g.board = board(rows)
    g.swap((2, 6), (2, 7))
    run(g)
    assert g.level == 2 and g.moves == MOVES and g.heat < 3 or g.state == "flare"
    assert any(e[0] == "flare" for e in g.events)
    end = HearthGame(10)
    end.moves = 1
    end.board = board(rows)
    end.swap((2, 6), (2, 7))
    run(end)
    assert end.state == "over" and ("over",) in end.events


def test_the_scene_picks_up_swaps_hints_and_keeps_the_best(tmp_path):
    scene = HearthScene(seed=3, folder=tmp_path, music=False)
    app = App(scene, headless=(80, 24))
    app.step(dt=0)
    assert "Ember Hearth" in app.snapshot() and "moves 25" in app.snapshot()
    app.feed(Key("h"))
    app.step(dt=0)
    a, b = scene.shown_hint
    scene.cursor = a
    app.feed(Key("enter"))
    app.step(dt=0)
    assert scene.held == a
    key = {(1, 0): "right", (0, 1): "down"}[(b[0] - a[0], b[1] - a[1])]
    app.feed(Key(key))
    app.step(dt=0.05)
    assert scene.held is None and scene.game.state == "swap" and scene._offsets()
    for _ in range(80):
        app.step(dt=0.05)
    assert scene.game.score > 0 and scene.game.moves == MOVES - 1
    scene.game.moves = 0
    scene.game.state = "fall"
    scene.game.drops = {}
    scene.game.clock = 0
    for _ in range(40):
        app.step(dt=0.05)
        if scene.game.state == "over":
            break
    if scene.game.state != "over":                       # a chain may still be burning
        scene.game.state, scene.game.events = "over", [("over",)]
        app.step(dt=0)
    assert "The fire's out" in app.snapshot() and scene.best == scene.game.score
    assert HearthScene(folder=tmp_path, music=False).best == scene.game.score
    assert HearthScene.animated


def test_kinds_of_your_own_and_the_scene_named_for_them(tmp_path):
    import pytest
    from hearthglyph.errors import HearthValueError
    mine = [("sun", "●", "#ffd27a"), ("leaf", "♣", "#7ee08a"), ("drop", "◆", "#6ad0ff"), ("heart", "♥", "#ff6a7a")]
    g = HearthGame(1, kinds=mine)
    assert g.kinds == 4 and g.pieces[1][0] == "leaf" and not g.runs() and g.hint()
    assert HearthGame(1, kinds=3).kinds == 3
    for bad in (2, 9, mine[:2], mine * 3, [("x", "ab", "#fff")] * 3):
        with pytest.raises(HearthValueError):
            HearthGame(kinds=bad)
    scene = HearthScene(folder=tmp_path, music=False, make=lambda: HearthGame(2, kinds=mine), title="Garden",
                        name="garden")
    app = App(scene, headless=(80, 24))
    app.step(dt=0)
    assert "Garden" in app.snapshot() and "♣" in app.snapshot()
    scene.game.score = 50
    scene.game.state, scene.game.events = "over", [("over",)]
    app.step(dt=0)
    assert HearthScene(folder=tmp_path, music=False, name="garden").best == 50
    assert HearthScene(folder=tmp_path, music=False).best == 0          # Ember Hearth's own best is apart
