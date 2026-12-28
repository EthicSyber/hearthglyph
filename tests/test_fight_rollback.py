"""Going back in a fight: snapshots, restoring them, and checksums."""
from __future__ import annotations

import json
import random

import pytest

from hearthglyph.engine.fight import TRAINEE, Fight, Fighter, Intent, Move, with_moves
from hearthglyph.engine.versus import Cpu, Match
from hearthglyph.errors import HearthValueError


def everything(match: Match) -> dict:
    """Every value the match, its fight and its fighters hold, found without snapshot()'s help."""
    out = {k: v for k, v in vars(match).items() if k not in ("fight", "characters")}
    out["fight"] = {k: v for k, v in vars(match.fight).items() if k not in ("fighters", "events")}
    for i, f in enumerate(match.fighters):
        out[i] = {k: v for k, v in vars(f).items() if k not in ("character", "move", "inputs")}
        out[i]["move"] = f.move.name if f.move else None
        out[i]["inputs"] = [list(x) for x in f.inputs.frames]
    return json.loads(json.dumps(out))                   # a copy, so nothing is shared


def a_match(seed: int, frames: int, lanes: bool = False):
    """A lively match between two computers: the match, what each side did, and how it stood
    before every frame (everything it held, and its snapshot)."""
    match = Match(rounds=2, seconds=8, lanes=lanes)
    cpus, rng = (Cpu(0, 6, seed), Cpu(1, 6, seed + 1)), random.Random(seed)
    played, stood, saved = [], [], []
    for _ in range(frames):
        stood.append(everything(match))
        saved.append(match.snapshot())
        both = [c.intent(match.fight) if match.phase == "fight" else Intent() for c in cpus]
        if lanes and rng.random() < 0.03:
            both[0] = Intent(side=rng.choice((-1, 1)))
        elif rng.random() < 0.05:                        # buttons too, for the input buffer
            both[1] = Intent(dx=rng.choice((-1, 0, 1)), button=rng.choice("zxcv"))
        match.step(*both)
        played.append(tuple(both))
    return match, played, stood, saved


@pytest.mark.parametrize("lanes", [False, True])
def test_back_to_any_frame_and_the_same_again(lanes):
    match, played, stood, saved = a_match(3, 1500, lanes)
    assert match.round > 1 or match.over                  # it went past the end of a round
    states = {s[i]["state"] for s in stood for i in ("0", "1")}
    assert {"attack", "hitstun", "blockstun", "down"} <= states and ("side" in states) == lanes
    end, order = everything(match), list(range(len(saved)))
    random.Random(1).shuffle(order)
    for n in order:                                       # any frame, from any other
        match.restore(saved[n])
        assert everything(match) == stood[n] and match.snapshot() == saved[n]
    for n in range(0, len(saved), 7):                     # and on from there, as rollback does
        match.restore(saved[n])
        for i in range(n, min(n + 10, len(saved))):
            assert match.snapshot() == saved[i]
            match.step(*played[i])
    match.restore(saved[0])
    for both in played:
        match.step(*both)
    assert everything(match) == end


def test_a_wrong_guess_leaves_nothing_behind():
    match, played, _, saved = a_match(5, 900)
    for n in range(130, 880, 15):
        match.restore(saved[n])
        for i in range(8):                                # the other side guessed wrong for 8 frames
            match.step(played[n + i][0], Intent(dx=-1, button="x" if i == 2 else None))
        match.restore(saved[n])
        for i in range(8):
            match.step(*played[n + i])
        assert match.snapshot() == saved[n + 8]


def test_checksums():
    a, played, _, _ = a_match(7, 400)
    b = Match(rounds=2, seconds=8)
    for both in played:
        b.step(*both)
    assert a.checksum() == b.checksum() and a.fight.checksum() == b.fight.checksum()
    b.fighters[1].x += 1e-9                               # the smallest difference shows
    assert a.checksum() != b.checksum()
    # a fixed number, so every system and Python that runs this test agrees on it
    fight = Fight(Fighter(TRAINEE, 100), Fighter(TRAINEE, 126, -1))
    for i in range(60):
        fight.step(Intent(attack="jab") if i == 5 else Intent(dx=1), Intent(dx=-1, crouch=i > 30))
    assert fight.checksum() == 3786657692


def test_a_move_listed_under_another_name():
    ch = with_moves(TRAINEE, palm=Move("jab", 6, 2, 20))          # not the jab it already has
    fight = Fight(Fighter(ch, 60), Fighter(TRAINEE, 200, -1))
    fight.step(Intent(attack="palm"))
    saved = fight.snapshot()
    fight.step()
    fight.restore(saved)
    assert fight.fighters[0].move is ch.moves["palm"]


def test_a_snapshot_that_does_not_fit():
    special = with_moves(TRAINEE, headbutt=Move("headbutt", 4, 3, 9))
    a = Fight(Fighter(TRAINEE, 60), Fighter(special, 200, -1))
    a.step(Intent(attack="jab"), Intent(attack="headbutt"))
    b = Fight(Fighter(TRAINEE, 60), Fighter(TRAINEE, 200, -1))
    before = b.snapshot()
    with pytest.raises(HearthValueError, match="headbutt"):
        b.restore(a.snapshot())
    assert b.snapshot() == before                         # refused, and left alone
    for thing in (b, b.fighters[0], Match()):
        with pytest.raises(HearthValueError, match="snapshot"):
            thing.restore(())
