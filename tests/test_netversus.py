"""Versus over a link: two screens, each in its own app, joined by real sockets on this computer."""
from __future__ import annotations

from dataclasses import replace

import pytest

from hearthglyph.engine.fight import TRAINEE, Contact, Intent, Move
from hearthglyph.engine.netversus import OnlineVersus, _alike
from hearthglyph.engine.versus import Cpu, FightReplay, Match
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.link import Link

from loopback import joined

NAMES = ("Ada", "Sam")


class Clock:
    now = 50.0

    def __call__(self):
        return self.now


class Sounds:
    def __init__(self):
        self.played = []

    def play(self, name):
        self.played.append(name)


class Pair:
    """Both ends of a match, with a clock of their own."""

    def __init__(self, spoil=None, sides=({}, {}), **say):
        self.clock = Clock()
        host = Link.host(0, "k", "127.0.0.1", clock=self.clock)
        self.links = joined(host, Link.join("127.0.0.1", "k", host.port, clock=self.clock))
        for _ in range(2000):
            for link in self.links:
                link.poll()
            self.clock.now += 0.01
            if self.links[0].state == self.links[1].state == "open":
                break
        if spoil:
            for i, link in enumerate(self.links):
                link.spoil(*spoil, seed=i)
        self.left = [[], []]
        say = {"rounds": 1, "seconds": 5, "names": NAMES, "mode": "quadrant", "seed": 1, **say}
        self.scenes = [OnlineVersus(link, me, sounds=Sounds(), back=self.left[me].append, **{**say, **sides[me]})
                       for me, link in enumerate(self.links)]
        self.apps = [App(scene, headless=(100, 30), mouse=False) for scene in self.scenes]
        for scene in self.scenes:                            # drawn only when looked at, to be quick
            scene.really_draw, scene.draw = scene.draw, lambda s: None

    def see(self, i):
        """What's on a side's screen."""
        self.scenes[i].draw = self.scenes[i].really_draw
        self.apps[i].dirty = True
        self.apps[i].step(dt=0)
        self.scenes[i].draw = lambda s: None
        return self.apps[i].snapshot()

    def run(self, frames=1, until=None, only=None):
        for _ in range(frames):
            for i, app in enumerate(self.apps):
                if only in (None, i):
                    app.step(dt=1 / 60)
            self.clock.now += 1 / 60
            if until and until():
                return True
        return until is None

    def computers(self, level=6):
        """Let two computers do the pressing."""
        for i, scene in enumerate(self.scenes):
            scene.cpus[i] = Cpu(i, level, seed=i + 3)

    def close(self):
        for link in self.links:
            link.close()


@pytest.fixture
def pair():
    made = []

    def make(*args, **say):
        made.append(Pair(*args, **say))
        return made[-1]
    yield make
    for p in made:
        p.close()


def test_a_match_a_rematch_and_a_replay(pair, tmp_path):
    p = pair(spoil=(50, 30, 0.08), replays=tmp_path)
    p.computers()
    a, b = p.scenes
    assert p.run(60)
    assert "▲ you" in p.see(0) and "TRAINEE · Ada" in p.see(1)
    assert p.run(1200, until=lambda: a.finished and b.finished), (a.trouble, b.trouble)
    assert a.rollback.backs > 10 and not a.trouble and not b.trouble
    assert a.match.winner == b.match.winner is not None and a._length > 300
    for side, scene in enumerate(p.scenes):
        heard = scene.sounds.played
        assert heard.count("victory" if a.match.winner == side else "defeat") == 1 and heard.count("explosion") <= 1
        assert "hit" in heard or "bump" in heard
    p.run(60)
    text = p.see(0)
    assert "rematch" in text and "ms" in text
    p.apps[0].feed(Key("s"))
    p.run(3)
    replay = FightReplay.load(a.saved)                       # plays back to the same end
    m = Match(replay.p1, replay.p2, replay.rounds, replay.seconds, replay.stage.width)
    for both in replay.frames:
        m.step(*both)
    assert m.over and m.winner == a.match.winner == replay.winner and replay.names == ("ADA", "SAM")

    p.apps[1].feed(Key("enter"))
    p.run(30)
    assert "Sam wants a rematch" in p.see(0) and "waiting for Ada to say yes" in p.see(1)
    assert a.game == b.game == 0
    p.apps[0].feed(Key("enter"))
    assert p.run(60, until=lambda: a.game == b.game == 1)
    assert a.match.round == 1 and not a.finished and a.match is a.rollback.game
    assert p.run(1200, until=lambda: a.finished and b.finished) and a.match.winner == b.match.winner
    assert a.rollback.desync is b.rollback.desync is None


def test_keys_reach_the_other_screen(pair):
    p = pair()
    a, b = p.scenes
    p.run(130)                                               # the calls
    assert a.match.phase == "fight"
    at = b.match.fighters[1].x
    p.apps[1].feed(Key("left"))
    p.run(12)
    assert a.match.fighters[1].x < at and b.match.fighters[1].x < at
    p.apps[1].feed(Key("right"))                             # Apple Terminal: turns round at once
    p.run(1)
    assert not p.apps[1].held.is_held("left") and p.apps[1].held.is_held("right")
    p.run(60)
    p.apps[0].feed(Key("z"))
    seen = set()
    p.run(20, until=lambda: seen.add(b.match.fighters[0].state) or False)
    assert "attack" in seen
    assert a.hints()[0][0] == b.hints()[0][0] == "left/right/down"       # arrows for both: each has a keyboard


def test_a_wait_says_who_for(pair):
    p = pair()
    p.run(200)
    p.run(40, only=0)                                        # the other computer has stalled
    a = p.scenes[0]
    assert "waiting for Sam…" in p.see(0) and not a.trouble
    p.apps[0].feed(Key("z"))
    p.apps[0].feed(Key("x"))
    p.run(10, only=0)
    assert a.pressed[0] == ["x"]                             # the last thing pressed still counts
    p.run(200, only=0)
    assert "waiting for Sam… 6 s" in p.see(0)
    p.run(30)
    assert "waiting" not in p.see(0) and not a.trouble       # it came back
    p.run(620, only=0)
    assert a.trouble == "nothing from Sam for 10 seconds" and a.trouble in p.see(0)
    p.apps[0].feed(Key("q"))
    p.run(1, only=0)
    assert p.left[0] == [None]


def test_leaving(pair, tmp_path):
    p = pair(replays=tmp_path)
    p.computers()
    a, b = p.scenes
    p.run(200)
    p.apps[0].feed(Key("escape"))
    before = a.rollback.frame
    p.run(30)
    assert "leave the fight?" in p.see(0) and a.rollback.frame > before + 20     # nobody can pause it
    p.apps[0].feed(Key("escape"))
    p.run(1)
    assert not a.asking
    p.apps[0].feed(Key("p"))
    p.apps[0].feed(Key("q"))
    p.run(5)
    assert p.left == [[None], []] and b.trouble == "Ada left" and "Ada left" in p.see(1)
    p.apps[1].feed(Key("s"))
    p.run(1, only=1)
    replay = FightReplay.load(b.saved)
    assert len(replay.frames) > 180 and replay.winner is None
    p.apps[1].feed(Key("enter"))
    p.run(1, only=1)
    assert p.left[1] == [None]


def test_quitting_the_app_tells_the_other_side(pair):
    p = pair()
    p.run(20)
    p.scenes[0].on_exit()
    p.run(3, only=1)
    assert p.scenes[1].trouble == "Ada left"


@pytest.mark.parametrize("other", [{"seconds": 6}, {"lanes": True}, {"p1": replace(TRAINEE, walk=9.0)}])
def test_the_same_fight_on_both_sides(pair, other):
    p = pair(sides=({}, other))
    p.run(10)
    assert "different fights" in p.scenes[0].trouble or "different fights" in p.scenes[1].trouble
    assert all(s.trouble for s in p.scenes)


def test_games_that_come_apart_stop(pair):
    p = pair()
    p.run(20)
    p.scenes[0].match.fighters[0].character = replace(TRAINEE, walk=5.0)       # cheating
    p.run(120)
    p.apps[0].feed(Key("right"))
    p.run(120)
    assert any("no longer agree" in s.trouble for s in p.scenes) and all(s.trouble for s in p.scenes)


def test_nonsense_from_the_other_side(pair):
    p = pair()
    p.run(130)
    a, b = p.scenes
    real, good = b.link.send, {"g": 0, "f": b._setup, "a": False}
    for bad in ({}, {"g": "x"}, {**good, "r": None}, {**good, "g": 7}, {**good, "a": 1},
                {**good, "r": {**b.rollback.message(), "in": [[0, 0, "no such move"]]}}):
        real(bad)
    p.run(30)
    assert not a.trouble and a.again == [False, False] and a.game == 0
    with pytest.raises(HearthValueError):
        OnlineVersus(b.link, 2)


def test_alike():
    def contact(who, damage):
        return Contact(who, Move("jab", 3, 2, 6), False, damage, 10, 2, 1)
    assert _alike(("hit", contact(0, 30))) == _alike(("hit", contact(0, 24))) != _alike(("hit", contact(1, 30)))
    assert _alike(("fight",)) == ("fight", None) and _alike(("side", 1)) == ("side", 1)
    assert Intent.held(Intent(1, True, button="z")) == Intent(1, True)
