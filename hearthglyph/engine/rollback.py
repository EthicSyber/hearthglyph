"""Rollback: a game of two players on two computers that answers to your own keys at once,
however far away the other player is.

What the other side presses arrives late. Rather than wait for it, :class:`Rollback` guesses
(they're still holding what they held), plays on, and when the guess turns out wrong it takes the
game back to that frame and plays it again with what really happened, all before the next frame
is drawn. Only what's pressed is sent, never the game itself, so both computers must play the same
frames from the same inputs in the same way.

The game is anything with these three (a :class:`~hearthglyph.engine.versus.Match` has them):

* ``step(first player's input, second player's input)``: one frame. What it returns (a list
  of events, or None) comes back from :meth:`Rollback.advance`;
* ``snapshot()``: the whole state as plain values that nothing changes later;
* ``restore(saved)``: back to a snapshot.

There's no network here: :meth:`Rollback.message` is what to send the other side each frame, and
:meth:`Rollback.hear` takes in what they sent. Messages may be lost, come twice or come out of
order. :class:`BadLine` is a pretend line that does all of that, to try a game on::

    r = Rollback(game, me=0)
    every frame, 60 times a second:
        for msg in line.arrived(): r.hear(msg)
        turn = r.advance(my_input)
        line.send(r.message())
"""
from __future__ import annotations

import json
import random
import zlib
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

from ..errors import HearthValueError

#: Frames between a key and its effect. A few hide most of the guessing, and can't be felt.
DELAY = 2
#: How many frames to play on guesses before waiting for the other side.
AHEAD = 8
#: How often the two sides compare checksums, in frames.
CHECK = 30
#: Frames between waits when this side runs ahead of the other, so easing back can't be seen.
EASE = 12
_SAMPLES = 24


def _same(x: Any) -> Any:
    return x


def _crc(snapshot: Any) -> int:
    return zlib.crc32(repr(snapshot).encode("utf-8"))


def _count(x: Any) -> bool:
    return type(x) is int and x >= 0


@dataclass
class Turn:
    """What one :meth:`Rollback.advance` did.

    ``stepped``: a new frame was played (False: this side waited). ``events`` are the ones to
    show now: the new frame's, and any that came to light on going back, each only once however
    often its frame is played again. They can still turn out not to have happened. ``sure`` are the
    events of frames both sides' inputs are now known for, in order, each exactly once: nothing
    can change them. ``back`` is how many frames were played again."""
    stepped: bool = False
    events: list = field(default_factory=list)
    sure: list = field(default_factory=list)
    back: int = 0


class Rollback:
    """One side of a game played on two computers.

    :param game: what's being played, set up the same on both sides (see the module)
    :param me: which player is on this computer, 0 or 1
    :param idle: the input for doing nothing
    :param guess: from the other side's last input, what they're likely doing next (the same, by
        default). Leave out anything pressed for a single frame
    :param delay: frames between a key and its effect. The two sides may differ
    :param ahead: how many frames to play on guesses before waiting
    :param encode: an input as something JSON can hold; ``decode`` turns it back, raising an
        error at anything that isn't an input
    :param same: two events with the same ``same(event)`` count as one when a frame is played again
        (by default, only equal ones)
    :param checksum: a number for a snapshot, to compare with the other side's

    ``frame`` is how many frames have been played; ``known`` how many of them both sides'
    inputs are known for. ``backs`` counts the times it went back, ``furthest`` the most frames at
    once, and ``waited`` the frames in a row spent waiting for the other side. ``desync`` is None,
    or the frame by which the two games had come apart (they should never: something in the game
    differs between the two computers).
    """

    def __init__(self, game: Any, me: int, idle: Any = None, guess: Callable[[Any], Any] = _same,
                 delay: int = DELAY, ahead: int = AHEAD, encode: Callable[[Any], Any] = _same,
                 decode: Callable[[Any], Any] = _same, same: Callable[[Any], Any] = _same,
                 checksum: Callable[[Any], int] = _crc):
        if me not in (0, 1):
            raise HearthValueError("me is 0 or 1: which of the two players is here", value=me)
        if not 0 <= delay <= 30:
            raise HearthValueError("a delay is 0 to 30 frames", value=delay)
        if not 1 <= ahead <= 60:
            raise HearthValueError("ahead is 1 to 60 frames", value=ahead)
        self.game, self.me = game, me
        self.idle, self.guess, self.delay, self.ahead = idle, guess, delay, ahead
        self.encode, self.decode, self.same, self.checksum = encode, decode, same, checksum
        self.frame = 0
        self.backs = self.furthest = self.waited = 0
        self.desync: int | None = None
        self._mine: list = [idle] * delay                 # by frame
        self._theirs: list = []
        self._used: dict[int, Any] = {}                   # what they were guessed to be doing, by frame
        self._wrong: int | None = None                    # the first frame played on a wrong guess
        self._saved = {0: game.snapshot()}                # the state before each frame
        self._events: dict[int, list] = {}                # by the frame that made them
        self._told = 0                                    # frames whose events have been given as sure
        self._acked = 0                                   # how many of my inputs they have
        self._their_frame = 0
        self._sums: dict[int, int] = {}                   # my checksums, and theirs not yet compared
        self._their_sums: dict[int, int] = {}
        self._checked = 0
        self._leads: deque = deque(maxlen=_SAMPLES)
        self._eased = 0

    # ------------------------------------------------------------------ how it's going
    @property
    def known(self) -> int:
        """How many frames have been played on what both sides really pressed."""
        return min(self.frame, len(self._theirs))

    @property
    def settled(self) -> bool:
        """Is everything played so far certain, with no guesses in it?"""
        return self._wrong is None and len(self._theirs) >= self.frame

    @property
    def lead(self) -> float:
        """Roughly how many frames this side is ahead of the other (behind, below 0), whatever
        the line's delay."""
        return sum(self._leads) / len(self._leads) if self._leads else 0.0

    def inputs(self) -> list[tuple]:
        """What both sides did in every frame that's certain, first player first: a replay."""
        n = self.known
        pairs = (self._mine[:n], self._theirs[:n])
        return list(zip(*(pairs if self.me == 0 else pairs[::-1])))

    # ------------------------------------------------------------------ playing
    def advance(self, mine: Any = None) -> Turn:
        """Once a frame: put right any wrong guess, then play the next frame.

        It doesn't play one when it's :attr:`ahead` frames past what it knows, or now and then to
        let a slower side catch up: ``stepped`` is then False, and ``mine`` isn't used.

        :param mine: this player's input (None: ``idle``), or a function giving it, called only if a
            frame is played, so that a key pressed during a wait isn't lost
        """
        turn = Turn()
        self._put_right(turn)
        if self.frame - len(self._theirs) >= self.ahead:
            self.waited += 1
        elif self._ease():
            pass
        else:
            self.waited = 0
            if callable(mine):
                mine = mine()
            self._mine.append(self.decode(self.encode(self.idle if mine is None else mine)))
            turn.events += self._play(self.frame)
            self.frame += 1
            turn.stepped = True
        self._settle(turn)
        return turn

    def _ease(self) -> bool:
        """Wait a frame, because the other side is behind?"""
        if len(self._leads) < _SAMPLES // 2 or self.lead < 1 or self.frame - self._eased < EASE:
            return False
        self._eased = self.frame
        self._leads = deque((x - 1 for x in self._leads), maxlen=_SAMPLES)
        return True

    def _play(self, n: int) -> list:
        """Play frame ``n``, keep the state after it, and return its events."""
        if n < len(self._theirs):
            theirs = self._theirs[n]
            self._used.pop(n, None)
        else:
            theirs = self._used[n] = self.guess(self._theirs[-1]) if self._theirs else self.idle
        mine = self._mine[n]
        events = list(self.game.step(*((mine, theirs) if self.me == 0 else (theirs, mine))) or ())
        self._saved[n + 1] = self.game.snapshot()
        self._events[n] = events
        return events

    def _put_right(self, turn: Turn) -> None:
        start, self._wrong = self._wrong, None
        if start is None:
            return
        shown = [self.same(e) for n in range(start, self.frame) for e in self._events[n]]
        self.game.restore(self._saved[start])
        for n in range(start, self.frame):
            for e in self._play(n):
                key = self.same(e)
                if key in shown:
                    shown.remove(key)
                else:
                    turn.events.append(e)
        turn.back = self.frame - start
        self.backs += 1
        self.furthest = max(self.furthest, turn.back)

    def _settle(self, turn: Turn) -> None:
        """Hand over what's now certain, compare checksums, and forget what can't be needed."""
        known = self.known
        for n in range(self._told, known):
            turn.sure += self._events.pop(n)
        while self._checked + CHECK <= known:
            self._checked += CHECK
            self._sums[self._checked] = self.checksum(self._saved[self._checked])
        for n in range(self._told, known):
            del self._saved[n]
        self._told = known
        self._compare()

    def _compare(self) -> None:
        for n in [n for n in self._their_sums if n <= self._checked]:
            theirs, mine = self._their_sums.pop(n), self._sums.get(n)
            if mine is not None and mine != theirs and self.desync is None:
                self.desync = n
        for n in [n for n in self._sums if n < self._checked - 20 * CHECK]:
            del self._sums[n]

    # ------------------------------------------------------------------ talking
    def message(self) -> dict[str, Any]:
        """What to send the other side, every frame (and while waiting): plain data JSON can hold.
        It has every input of ours they haven't said they have, so a lost one does no harm."""
        msg = {"n": self.frame, "from": self._acked, "in": [self.encode(i) for i in self._mine[self._acked:]],
               "have": len(self._theirs), "lead": self.frame - self._their_frame}
        if self._checked:
            msg["sum"] = [self._checked, self._sums[self._checked]]
        return msg

    def hear(self, msg: Any) -> bool:
        """Take in a message from the other side. One that makes no sense changes nothing, and
        returns False: whatever's sent, this never raises."""
        most = self.frame + 4 * 60                        # nothing honest is further on than this
        try:
            n, start, sent, have, lead = (msg[k] for k in ("n", "from", "in", "have", "lead"))
            if not (_count(n) and _count(start) and _count(have) and type(lead) is int and isinstance(sent, list)):
                return False
            if have > len(self._mine) or n > most or abs(lead) > most or start + len(sent) > most:
                return False
            check = msg.get("sum")
            if check is not None and not (isinstance(check, list) and len(check) == 2 and _count(check[0])
                                          and _count(check[1]) and check[0] <= most):
                return False
            fresh = [self.decode(i) for i in sent[len(self._theirs) - start:]] if start <= len(self._theirs) else []
        except Exception:                                 # noqa: BLE001 - anything at all may be sent
            return False
        for theirs in fresh:
            f = len(self._theirs)
            self._theirs.append(theirs)
            if f < self.frame and self._used.pop(f, theirs) != theirs and self._wrong is None:
                self._wrong = f
        self._acked = max(self._acked, have)
        if n > self._their_frame:                         # (not one that took the long way round)
            self._their_frame = n
            if have:                                       # (they've heard us, so their lead means something)
                self._leads.append((self.frame - n - lead) / 2)
        if check is not None and check[0] % CHECK == 0 and check[0] > self._checked - 20 * CHECK:
            self._their_sums[check[0]] = check[1]
            self._compare()
        return True


class BadLine:
    """A pretend line one way between two sides, for trying a game without a network. Time goes
    in frames: :meth:`arrived` moves it on by one.

    :param delay: frames each message takes, and up to ``jitter`` more, so some overtake others
    :param loss: the share of messages that never arrive (0 to 1)
    :param twice: the share that arrive twice
    """

    def __init__(self, delay: int = 3, jitter: int = 0, loss: float = 0.0, twice: float = 0.0, seed: int | None = None):
        if delay < 0 or jitter < 0 or not 0 <= loss <= 1 or not 0 <= twice <= 1:
            raise HearthValueError("delay and jitter are 0 or more frames, loss and twice 0 to 1")
        self.delay, self.jitter, self.loss, self.twice = delay, jitter, loss, twice
        self.rng = random.Random(seed)
        self.now = 0
        self.sent = self.lost = 0
        self._way: list[tuple[int, int, str]] = []

    def send(self, msg: Any) -> None:
        """Send a message (as JSON, so what arrives is a copy, as from another computer)."""
        text = json.dumps(msg)
        for _ in range(2 if self.rng.random() < self.twice else 1):
            self.sent += 1
            if self.rng.random() < self.loss:
                self.lost += 1
            else:
                self._way.append((self.now + self.delay + self.rng.randint(0, self.jitter), self.sent, text))

    def arrived(self) -> list:
        """One frame on: the messages that arrive in it."""
        self.now += 1
        here = sorted(m for m in self._way if m[0] <= self.now)
        self._way = [m for m in self._way if m[0] > self.now]
        return [json.loads(text) for _, _, text in here]


__all__ = ["AHEAD", "BadLine", "CHECK", "DELAY", "EASE", "Rollback", "Turn"]
