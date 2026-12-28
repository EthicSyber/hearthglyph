"""Rollback: guessing, going back, and two sides that end up with the same game."""
from __future__ import annotations

import random

import pytest

from hearthglyph.engine.fight import Intent
from hearthglyph.engine.rollback import AHEAD, CHECK, BadLine, Rollback
from hearthglyph.engine.versus import INTRO, Cpu, FightReplay, Match
from hearthglyph.engine.stage import stage
from hearthglyph.errors import CorruptSaveError, HearthValueError


class Tally:
    """A tiny game: each side holds a number, added up every frame; a 9 is an event."""

    def __init__(self):
        self.at = [0, 0]
        self.frame = 0

    def step(self, a, b):
        self.frame += 1
        self.at = [self.at[0] * 3 % 1009 + a, self.at[1] * 5 % 1013 + b]       # order matters
        return [(who, self.frame) for who, x in enumerate((a, b)) if x == 9]

    def snapshot(self):
        return self.frame, *self.at

    def restore(self, saved):
        self.frame, *self.at = saved


def pair(make=Tally, **say):
    say = {"idle": 0, "guess": lambda x: 0 if x == 9 else x, **say}
    return [Rollback(make(), me, **say) for me in (0, 1)]


def run(sides, lines, frames, press, paces=(1.0, 1.0), after=200):
    """Both sides at their own pace over two lines (ours to theirs, theirs to ours), then on
    with nothing pressed until all is known. Returns every turn, by side."""
    turns, due = ([], []), [0.0, 0.0]
    for t in range(frames + after):
        for i, r in enumerate(sides):
            for msg in lines[1 - i].arrived():
                assert r.hear(msg)
            due[i] += paces[i] if t < frames else 1.0
            while due[i] >= 1:
                due[i] -= 1
                turns[i].append(r.advance((lambda i=i: press(i)) if t < frames else None))
            lines[i].send(r.message())
    return turns


def presses(seed):
    rngs, now = [random.Random(seed), random.Random(seed + 1)], [0, 0]

    def press(i):
        if rngs[i].random() < 0.1:
            now[i] = rngs[i].randrange(9)
        return 9 if rngs[i].random() < 0.05 else now[i]
    return press


@pytest.mark.parametrize("line", [{"delay": 0}, {"delay": 3}, {"delay": 5, "jitter": 4},
                                  {"delay": 3, "jitter": 3, "loss": 0.25, "twice": 0.2}, {"delay": 14}])
def test_both_sides_play_the_same_game(line):
    sides = pair()
    lines = [BadLine(**line, seed=5), BadLine(**line, seed=6)]
    turns = run(sides, lines, 1200, presses(3))
    a, b = sides
    n = min(a.known, b.known)
    assert n > 700 and a.inputs()[:n] == b.inputs()[:n]
    assert a.desync is b.desync is None
    truth, events = Tally(), []                              # what one computer makes of those inputs
    for both in a.inputs():
        events += truth.step(*both)
    assert events and [e for t in turns[0] for e in t.sure] == events       # each once, in order
    shown = [e for t in turns[0] for e in t.events]
    assert len(shown) == len(set(shown)) and set(events) <= set(shown)      # none shown twice, none missed
    assert all(r.furthest <= AHEAD for r in sides)
    assert (a.backs == 0) == (line["delay"] == 0)


def test_keys_answer_at_once_and_a_slow_line_waits():
    a, _ = pair(delay=2)
    for n in range(AHEAD):
        assert a.advance(1).stepped
        assert a.game.at[0] == (0 if n < 2 else sum(3 ** k for k in range(n - 1)) % 1009)   # 2 frames on
    calls = []
    for n in range(5):                                       # nothing heard: too far ahead to go on
        turn = a.advance(lambda: calls.append(1))
        assert not turn.stepped and a.waited == n + 1
    assert not calls and a.frame == AHEAD and a.known == 0 and not a.settled      # the press was left alone


def test_the_side_that_is_ahead_eases_back():
    sides = pair()
    run(sides, [BadLine(4), BadLine(4)], 2400, presses(8), paces=(1.0, 0.95), after=0)
    assert 0 <= sides[0].frame - sides[1].frame <= 4         # not running into the wait at AHEAD
    sides = pair()
    turns = run(sides, [BadLine(6), BadLine(6)], 600, presses(8), after=0)
    assert all(t.stepped for side in turns for t in side)    # a far-off line alone makes nobody wait


def test_nothing_piles_up():
    sides = pair()
    run(sides, [BadLine(3, 2, 0.1, seed=1), BadLine(3, 2, 0.1, seed=2)], 3000, presses(1), after=0)
    for r in sides:
        kept = (r._saved, r._events, r._used, r._sums, r._their_sums)
        assert max(len(x) for x in kept) <= 30 and len(r.message()["in"]) < 40


def test_games_that_come_apart_are_noticed():
    a, b = pair()
    b.game.at[1] = 1
    b._saved[0] = b.game.snapshot()                          # one side began differently
    run([a, b], [BadLine(2), BadLine(2)], 100, presses(2))
    assert a.desync == b.desync == CHECK


def test_an_input_that_is_not_one():
    a, b = (Rollback(Match(), me, idle=Intent(), encode=Intent.to_data, decode=Intent.from_data) for me in (0, 1))
    b.advance(Intent(1))
    good = b.message()
    assert good["in"] == [[], [], [1]]
    assert a.hear({**good, "in": [[], [], [7]]}) is False and a._theirs == []
    assert a.hear(good) and a._theirs == [Intent(), Intent(), Intent(1)]


@pytest.mark.parametrize("junk", [None, 7, [], {}, {"n": 1}, "hello", {"n": -1}, {"have": 999}, {"have": True},
                                  {"in": "abc"}, {"in": [None]}, {"in": [[1]]}, {"in": [1] * 9999}, {"from": -3}, {"n": 10 ** 30},
                                  {"lead": 1.5}, {"lead": 10 ** 9}, {"sum": 3}, {"sum": [30]}, {"sum": [30, "x"]}])
def test_nonsense_changes_nothing(junk):
    def number(x):
        if type(x) is not int:
            raise ValueError("not a number")
        return x
    a, b = pair(decode=number)
    for _ in range(4):
        a.advance(1), b.advance(2)
    good = b.message()
    msg = {**good, **junk} if isinstance(junk, dict) and junk and junk != {"n": 1} else junk
    before = {k: repr(v) for k, v in vars(a).items()}
    assert a.hear(msg) is False
    assert {k: repr(v) for k, v in vars(a).items()} == before
    assert a.hear(good) and a.hear(good)                     # and it still listens; twice does no harm
    assert a._theirs == [0, 0, 2, 2, 2, 2]


def test_gaps_wait_for_what_is_missing():
    a, b = pair()
    b.advance(4)
    b._acked = 2                                             # they think we have more than we do
    assert a.hear(b.message()) and a._theirs == []
    b._acked = 0
    assert a.hear(b.message()) and a._theirs == [0, 0, 4]


def test_settings():
    for say in ({"me": 2}, {"me": 0, "delay": -1}, {"me": 0, "ahead": 0}):
        with pytest.raises(HearthValueError):
            Rollback(Tally(), **say)
    for say in ({"loss": 2}, {"delay": -1}):
        with pytest.raises(HearthValueError):
            BadLine(**say)


def test_a_fight_over_a_bad_line():
    def match():
        return Match(rounds=1, seconds=12)

    sides = [Rollback(match(), me, idle=Intent(), guess=Intent.held, encode=Intent.to_data, decode=Intent.from_data,
                      same=lambda e: e[0]) for me in (0, 1)]
    cpus = [Cpu(0, 6, 4), Cpu(1, 6, 5)]

    def press(i):
        m = sides[i].game
        return cpus[i].intent(m.fight) if m.phase == "fight" else Intent()

    lines = [BadLine(4, 3, 0.1, 0.1, seed=1), BadLine(4, 3, 0.1, 0.1, seed=2)]
    turns = run(sides, lines, INTRO + 12 * 60 + 300, press)
    a, b = sides
    assert a.game.over and b.game.over and a.desync is b.desync is None
    assert a.backs > 20 and a.game.winner == b.game.winner and a.game.wins == b.game.wins
    sure = [[e for t in side for e in t.sure] for side in turns]
    assert [e for e in sure[0] if e[0] == "hit"] and sure[0] == sure[1][:len(sure[0])]
    assert sum(e[0] == "match" for e in sure[0]) == 1
    p1, p2 = a.game.characters
    replay = FightReplay(p1, p2, stage(None), 1, 12, frames=a.inputs())       # it plays back as it was
    again = match()
    for both in FightReplay.from_data(replay.to_data()).frames:
        again.step(*both)
    assert again.over and again.snapshot() == a._saved[a.known]


def test_a_replay_with_a_bad_intent():
    replay = FightReplay(Match().characters[0], Match().characters[1], stage(None), frames=[(Intent(1), Intent())])
    data = replay.to_data()
    data["frames"][0][1] = [5]
    with pytest.raises(CorruptSaveError):
        FightReplay.from_data(data)


def test_intents_as_data():
    for i in (Intent(), Intent(-1), Intent(1, True, button="x"), Intent(side=-1), Intent(attack="jab")):
        assert Intent.from_data(i.to_data()) == i
    assert Intent().to_data() == [] and Intent(1, True, "jab", "z", 1).held() == Intent(1, True)
    for bad in (None, 5, "ab", [2], [0, 5], [0, 0, 3], [0, 0, None, ["x"]], [0, 0, None, None, 9], [0] * 6, [[1]]):
        with pytest.raises(HearthValueError):
            Intent.from_data(bad)
