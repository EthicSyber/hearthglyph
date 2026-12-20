"""Fighting-game frame data: boxes, moves, hits and blocks frame by frame, and the lab."""
from __future__ import annotations

import pytest

from hearthglyph.engine.fight import (DOWN, TRAINEE, Box, Fight, Fighter, Intent, Move, frame_bar, overlap,
                                      with_moves)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key


def duel(gap: float = 34, width: float = 400, at: float = 100):
    a, b = Fighter(TRAINEE, at), Fighter(TRAINEE, at + gap)
    return Fight(a, b, width), a, b


def play(name: str, guard: Intent = Intent(), gap: float = 34):
    """P1 does a move at P2 holding ``guard``; gives back the contact and how many frames
    sooner P1 could act than P2 (the advantage, played out)."""
    fight, a, b = duel(gap)
    fight.step(Intent(attack=name), guard)
    contact, mine, theirs = None, None, None
    for _ in range(200):
        for kind, *rest in fight.step(Intent(), guard):
            if kind in ("hit", "block"):
                contact = rest[0]
        if contact is not None and fight.hitstop == 0:
            mine = mine if mine is not None or not a.actionable else fight.frame
            theirs = theirs if theirs is not None or not b.actionable else fight.frame
            if mine is not None and theirs is not None:
                return contact, theirs - mine, b
    return contact, None, b


def test_boxes_turn_with_their_fighter():
    box = Box(6, 30, 20, 8)
    assert box.at(100, 0, 1) == (106, 30, 126, 38)
    assert box.at(100, 0, -1) == (74, 30, 94, 38)
    assert overlap((0, 0, 10, 10), (9, 9, 20, 20)) and not overlap((0, 0, 10, 10), (10, 0, 20, 10))
    assert Box.from_data(box.to_data()) == box
    with pytest.raises(HearthValueError):
        Box(0, 0, 0, 5)
    with pytest.raises(CorruptSaveError):
        Box.from_data([1, 2])


def test_a_move_is_its_frames():
    kick = TRAINEE.moves["kick"]
    assert kick.total == 25 and frame_bar(kick) == "s" * 8 + "AAA" + "r" * 14
    assert [kick.phase(f) for f in (1, 8, 9, 11, 12, 25, 26)] == ["startup", "startup", "active", "active",
                                                                  "recovery", "recovery", "done"]
    assert kick.on_hit() == 17 - 16 and kick.on_block() == 12 - 16
    assert kick.on_hit(11) == 17 - 14                          # a late (meaty) hit is better
    assert TRAINEE.moves["sweep"].on_hit() == DOWN - 22
    assert Move.from_data(kick.to_data()) == kick
    with pytest.raises(HearthValueError):
        Move("x", 3, 0, 3, hit=(Box(0, 0, 1, 1),))
    with pytest.raises(HearthValueError):
        Move("x", 3, 2, 3)                                    # no hit box
    with pytest.raises(HearthValueError):
        Move("x", 3, 2, 3, guard="sideways", hit=(Box(0, 0, 1, 1),))
    with pytest.raises(CorruptSaveError):
        Move.from_data({"name": "x", "startup": "soon"})


@pytest.mark.parametrize("name", ["jab", "kick", "overhead", "heavy", "sweep"])
def test_the_advantage_played_out_matches_the_book(name):
    move = TRAINEE.moves[name]
    contact, adv, b = play(name, gap=30)
    assert contact is not None and not contact.blocked and adv == move.on_hit() == contact.advantage
    assert b.hp == TRAINEE.hp - move.damage
    guard = Intent(dx=1, crouch=move.guard == "low")            # holding back (P2 faces left)
    contact, adv, b = play(name, guard, gap=30)
    assert contact.blocked and adv == move.on_block() and b.hp == TRAINEE.hp - move.chip


def test_guards():
    for name, stand, crouch in (("kick", True, True), ("sweep", False, True), ("overhead", True, False)):
        for low, expect in ((False, stand), (True, crouch)):
            contact, _, _ = play(name, Intent(dx=1, crouch=low), gap=30)
            assert contact.blocked == expect, (name, low)
    unblockable = with_moves(TRAINEE, grab=Move("grab", 5, 2, 20, damage=80, guard="unblockable",
                                                 hit=(Box(4, 10, 16, 20),)))
    fight = Fight(Fighter(unblockable, 100), Fighter(unblockable, 126))
    fight.step(Intent(attack="grab"), Intent(dx=1))
    kinds = [e[0] for _ in range(10) for e in fight.step(Intent(), Intent(dx=1))]
    assert "hit" in kinds and "block" not in kinds


def test_holding_back_walks_away_unless_an_attack_is_coming():
    fight, a, b = duel()
    x = b.x
    fight.step(Intent(), Intent(dx=1))
    assert b.x > x                                             # walked back
    x = b.x
    fight.step(Intent(attack="overhead"), Intent(dx=1))
    fight.step(Intent(), Intent(dx=1))
    assert b.x == x and b.blocking                             # held their ground, guarding


def test_hitstop_freezes_everything_and_pushback_slides():
    fight, a, b = duel(gap=30)
    fight.step(Intent(attack="heavy"))
    while not fight.hitstop:
        fight.step()
    frozen = (a.frame, b.frame, a.x, b.x)
    for _ in range(fight.hitstop):
        fight.step()
        assert (a.frame, b.frame, a.x, b.x) == frozen
    for _ in range(20):
        fight.step()
    assert b.x > frozen[3]                                     # pushed back


def test_the_wall_pushes_the_attacker_instead():
    fight = Fight(Fighter(TRAINEE, 160), Fighter(TRAINEE, 190), width=196)
    a, b = fight.fighters
    fight.step(Intent(attack="heavy"))
    for _ in range(60):
        fight.step()
    assert b.x == pytest.approx(196 - TRAINEE.push.w / 2) and a.x < 160


def test_push_boxes_keep_fighters_apart():
    fight, a, b = duel(gap=40)
    for _ in range(60):
        fight.step(Intent(dx=1), Intent(dx=-1))               # walking into each other
    assert b.x - a.x >= TRAINEE.push.w - 1e-6


def test_trades_combos_and_a_knockout():
    fight, a, b = duel(gap=30)
    fight.step(Intent(attack="jab"), Intent(attack="jab"))
    hits = [e for _ in range(8) for e in fight.step() if e[0] == "hit"]
    assert len(hits) == 2 and a.hp == b.hp == TRAINEE.hp - 30  # both landed on the same frame
    stunner = with_moves(TRAINEE, poke=Move("poke", 3, 2, 4, damage=10, hitstun=30, hitstop=0,
                                            pushback=0, hit=(Box(6, 30, 20, 8),)))
    fight = Fight(Fighter(stunner, 100), Fighter(stunner, 130))
    a, b = fight.fighters
    combos = []
    for _ in range(3):
        fight.step(Intent(attack="poke"))
        for _ in range(9):
            combos += [e[1].combo for e in fight.step() if e[0] == "hit"]
    assert combos == [1, 2, 3]
    b.hp = 10
    fight.step(Intent(attack="poke"))
    events = [e for _ in range(9) for e in fight.step()]
    assert ("ko", 1) in events and fight.over and b.state == "down"


def test_the_frame_lab():
    from hearthglyph.bench.frames_ui import DUMMY, FramesScene
    sc = FramesScene(mode="quadrant")
    app = App(sc, headless=(100, 26))
    app.step(dt=0)
    app.feed(Key("d"), Key("d"))                               # guard standing
    app.step(dt=0)
    assert DUMMY[sc.dummy] == "guard standing"
    app.feed(Key("space"))                                     # pause, then a frame at a time
    app.step(dt=0)
    app.feed(Key("2"))
    app.step(dt=0)
    for _ in range(60):
        app.feed(Key("."))
        app.step(dt=0)
    assert sc.result == "kick blocked: -4 (the book says -4)"
    assert "active" in sc.strips[0] and "freeze" in sc.strips[0] and "blockstun" in sc.strips[1]
    screen = app.screen.front.text()
    assert "kick blocked: -4" in screen and "sweep" in screen


def test_the_lab_keeps_short_hit_boxes_in_view():
    from hearthglyph.bench.frames_ui import FramesScene
    sc = FramesScene(mode="quadrant")
    App(sc, headless=(100, 26)).step(dt=0)
    assert sc.key_latch == 0.4
    sc.queued = "jab"                                          # two active frames: easily missed at 30 fps
    seen = []
    for _ in range(30):
        sc.step()
        seen.append(bool(sc.glow[0]))
        if sc.fight.hitstop:
            assert sc.glow[0] and sc.glow[0][0][2]             # held through the freeze, marked as a hit
    first = seen.index(True)
    assert sum(seen) >= sc.GLOW + 2 and not any(seen[first + sum(seen):])
