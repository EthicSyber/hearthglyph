"""Ambience: a bed of sound that loops under a place (wind, rain, a fire, the sea, a machine) and
the little sounds that come and go on top of it (drips, crackles, crickets), each from a side.

:data:`BEDS` are ready-made; a :class:`Bed` of your own is any :class:`~hearthglyph.term.sound.Sound`
held for a few seconds, made to loop without a seam, with :class:`Extra` sounds now and then::

    amb = Ambience()
    amb.play("cave")            # returns at once; the drips echo in the cave's reverb
    ...
    amb.update()                # each frame (or a timer): loops the bed, plays the extras
    amb.play("wind", fade_in=2)
    amb.stop()

Like :class:`~hearthglyph.term.music.Music` it plays on a :class:`~hearthglyph.term.sound.Player`
of its own, so it never takes a voice from the effects, and ``follows=`` a game's player follows
that player's ``"ambience"`` bus (its volume and its ducks).
"""

from __future__ import annotations

import array
import hashlib
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from ..errors import HearthValueError
from .sound import RATE, SOUNDS, Player, Sound, faded, wav

__all__ = ["Ambience", "Bed", "Extra", "BEDS", "seamless"]

#: Seconds over which the end of a bed is blended into its start.
BLEND = 0.5


@dataclass(frozen=True)
class Extra:
    """A sound that comes now and then over a bed.

    :param sound: a :class:`~hearthglyph.term.sound.Sound`, or a name in the player's library
    :param every: ``(soonest, latest)`` seconds between one and the next, at random
    :param volume: how loud, 0 to 1, beside the bed's own volume
    :param spread: how far to either side it can come from (0: the middle, 1: anywhere)
    :param vary: semitones it can vary up or down, so no two are quite the same
    """

    sound: "Sound | str"
    every: tuple = (2.0, 6.0)
    volume: float = 1.0
    spread: float = 0.8
    vary: float = 0.5


@dataclass(frozen=True)
class Bed:
    """A place's ambience: ``sound`` held for ``seconds`` (1 to 9) and looped without a seam,
    with ``extras`` over it, heard in ``room`` (a name in :data:`~hearthglyph.term.sound.ROOMS`,
    for the extras' reverb)."""

    name: str
    sound: Sound
    seconds: float = 8.0
    extras: tuple = ()
    room: "str | tuple | None" = None

    def __post_init__(self) -> None:
        if not 1 <= self.seconds <= 9:
            raise HearthValueError("a bed is 1 to 9 seconds long, looped", value=self.seconds)

    def key(self) -> str:
        return hashlib.sha1(f"{self.sound.key()}:{self.seconds}".encode()).hexdigest()[:16]

    def render(self) -> array.array:
        """The bed's samples, exactly ``seconds`` long, that loop without a seam."""
        held = self.sound.with_(attack=0, sustain=self.seconds + BLEND, release=0, slide=0)
        return seamless(held.render(), self.seconds)


def seamless(samples: "array.array | list[float]", seconds: float, blend: float = BLEND,
             rate: int = RATE) -> array.array:
    """``seconds`` of ``samples`` (which must be ``blend`` seconds longer) that loop without a
    seam: what comes after the end is faded into the start."""
    n, x = int(seconds * rate), int(blend * rate)
    if len(samples) < n + x:
        raise HearthValueError("the samples are too short to blend into a loop")
    out = array.array("f", samples[:n])
    for i in range(x):
        t = i / x
        out[i] = samples[n + i] * (1 - t) + samples[i] * t
    return out


def _s(**kw) -> Sound:
    return Sound(attack=0, sustain=0.1, release=0, **kw)


_CRACKLE = Sound(wave="noise", freq=7000, sustain=0.008, release=0.03, highpass=1800, volume=0.5, name="crackle")
_DRIP = Sound(wave="sine", freq=900, slide=5000, sustain=0.02, release=0.07, volume=0.35, name="drip")
_CRICKET = Sound(wave="pulse", freq=4300, duty=0.3, tremolo=(1, 32), sustain=0.22, release=0.05, volume=0.12,
                 lowpass=6000, name="cricket")
_CLANK = Sound(wave="square", freq=180, fm=(2.7, 0.9), punch=0.6, sustain=0.02, release=0.25, lowpass=2000,
               volume=0.3, name="clank")
_GULL = Sound(wave="triangle", freq=1300, slide=-1400, vibrato=(0.05, 9), attack=0.03, sustain=0.18, release=0.12,
              volume=0.15, name="gull")

#: Ready-made ambience, by name. Their slow swells go a whole number of times round each loop.
BEDS: dict[str, Bed] = {
    "wind": Bed("wind", _s(wave="brown", tremolo=(0.55, 0.25), lowpass=900, volume=0.7)),
    "rain": Bed("rain", _s(wave="noise", freq=11000, highpass=1500, lowpass=7000, volume=0.22),
                extras=(Extra(_DRIP, (0.4, 1.6), 0.6, 1.0),)),
    "fire": Bed("fire", _s(wave="brown", lowpass=320, tremolo=(0.3, 0.5), volume=0.55),
                extras=(Extra(_CRACKLE, (0.05, 0.45), 1.0, 0.5, 2),)),
    "cave": Bed("cave", _s(wave="brown", lowpass=160, volume=0.45),
                extras=(Extra(_DRIP, (1.5, 5.0), 1.0, 0.9, 3),), room="cave"),
    "sea": Bed("sea", _s(wave="pink", tremolo=(0.75, 0.125), lowpass=1400, volume=0.9),
               extras=(Extra(_GULL, (5.0, 14.0), 0.8, 1.0, 2),)),
    "night": Bed("night", _s(wave="pink", lowpass=700, volume=0.35),
                 extras=(Extra(_CRICKET, (0.5, 2.5), 1.0, 1.0, 1),)),
    "machine": Bed("machine", _s(wave="saw", freq=50, lowpass=320, resonance=0.6, tremolo=(0.3, 2), volume=0.4),
                   extras=(Extra(_CLANK, (2.0, 7.0), 1.0, 0.6, 1),), room="hall"),
}


class Ambience:
    """Plays a :class:`Bed`, looping, and its extras at random times.

    :param player: what plays it (a :class:`~hearthglyph.term.sound.Player` of its own, three
        voices, unless given)
    :param volume: 0 to 1
    :param clock: the time in seconds (``time.monotonic`` unless given; tests give their own)
    :param follows: a game's effects player whose ``"ambience"`` bus it follows
    :param seed: for when the extras come and from where (random unless given)
    """

    def __init__(self, player: Player | None = None, volume: float = 1.0, clock: Callable[[], float] | None = None,
                 follows: Player | None = None, seed: int | None = None):
        self.player = player if player is not None else Player(voices=3)
        self.volume = float(volume)
        self.clock = clock or time.monotonic
        self.follows = follows
        self.rng = random.Random(seed)
        self.bed: Bed | None = None
        self.started = 0.0
        self._applied = 1.0
        self._loop: array.array | None = None
        self._next: list[float] = []

    @property
    def playing(self) -> bool:
        return self.bed is not None

    def share(self) -> float:
        """How much of its volume it plays at now: the ``"ambience"`` bus it follows."""
        if self.follows is None or self.follows is self.player:
            return 1.0
        return self.follows.level("ambience")

    def play(self, bed: "Bed | str", volume: float | None = None, fade_in: float = 0.0) -> bool:
        """Start a bed (or one of :data:`BEDS` by name), fading in over ``fade_in`` seconds; the
        bed already playing carries on. False if nothing plays.

        :raises HearthValueError: there's no bed by that name
        """
        if isinstance(bed, str):
            if bed not in BEDS:
                raise HearthValueError(f"there's no ambience called {bed!r} (there's {', '.join(BEDS)})")
            bed = BEDS[bed]
        if volume is not None:
            self.volume = float(volume)
        if self.bed is not None and self.bed.key() == bed.key():
            return True
        self.stop()
        self.bed, self._loop = bed, None
        now = self.clock()
        self._next = [now + self.rng.uniform(*e.every) for e in bed.extras]
        return self._start(fade_in)

    def _file(self, vol: float, fade_in: float = 0.0):
        if self._loop is None:
            self._loop = self.bed.render()
        loop = self._loop
        tag = f"bed-{self.bed.key()}-{int(vol * 100)}" + (f"i{fade_in:g}" if fade_in else "")
        return self.player._cached(tag, lambda: wav(faded(loop, fade_in) if fade_in else loop, volume=vol))

    def _start(self, fade_in: float = 0.0) -> bool:
        self.started = self.clock()
        self._applied = self.share()
        vol = round(max(0.0, min(1.0, self.volume * self._applied)), 2)
        if vol <= 0 or not self.player.available:
            return False
        self.player.stop()
        return self.player.play_file(self._file(vol, fade_in), bus="_bed", priority=100)

    def set_volume(self, volume: float) -> None:
        """How loud, 0 to 1; the bed starts its loop again at the new volume."""
        volume = max(0.0, min(1.0, float(volume)))
        if abs(volume - self.volume) < 1e-9:
            return
        self.volume = volume
        if self.bed is not None:
            self._start()

    def update(self) -> None:
        """Loop the bed when it ends, follow the bus, and play any extras that are due."""
        if self.bed is None:
            return
        now = self.clock()
        if now - self.started >= self.bed.seconds or abs(self.share() - self._applied) > 0.02:
            self._start()
        for i, extra in enumerate(self.bed.extras):
            if now < self._next[i]:
                continue
            self._next[i] = now + self.rng.uniform(*extra.every)
            sound = extra.sound if isinstance(extra.sound, Sound) else SOUNDS.get(extra.sound, extra.sound)
            pan = self.rng.uniform(-extra.spread, extra.spread)
            self.player.play(sound, self.volume * self._applied * extra.volume, pan, bus="_bed",
                             vary=extra.vary, room=self.bed.room or None)

    def stop(self) -> None:
        if self.bed is not None:
            self.player.stop()
        self.bed = None
