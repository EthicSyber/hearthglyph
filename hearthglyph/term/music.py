"""Songs for the synth: patterns of notes on a few channels, played in order, as a tracker
writes them, and :class:`Music` to play one under a game, looping.

A :class:`Song` has channels (four by default: a lead, a harmony, a bass and drums), patterns
(rows down, a cell for each channel in each row) and an order (which pattern plays next). Each
row lasts the same time: ``60 / bpm / rows_per_beat`` seconds. A cell is text:

- ``""`` (nothing): the note before goes on sounding;
- ``"C#4"``: a note, on the channel's own instrument;
- ``"C#4 bass"``: a note on another instrument;
- ``"C#4 bass 6"``: and how loud, 1 to 9 (9 unless given);
- ``"kick"``: an instrument on its own pitch (for drums);
- ``"off"``: the note before stops;
- after a note, effects: ``/7`` slides up 7 semitones over the note (``\\5`` down 5), ``~`` adds
  vibrato (``~3`` deeper, 1 to 9), and ``+4,7`` plays those semitones above it too (a chord):
  ``"C4 bass 6 /12"``, ``"E4 ~ +3,7"``.

An instrument is a :class:`~hearthglyph.term.sound.Sound`. One whose ``sustain`` is 0 is held for
as long as its note lasts (until the next note or ``off`` on its channel); any other plays its own
length, as a drum does. :data:`INSTRUMENTS` are ready-made, and a song can have its own::

    song = Song(title="Little march", bpm=120, patterns={"A": [
        ["C5", "E4", "C3", "kick"], ["", "", "", "hat"], ["G4", "", "", "snare"], ["", "", "", "hat"]]},
        order=["A", "A"])
    Music().play(song)          # under a game, looping, until stop()
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import sys
import time
import wave as wavemod
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from ..errors import CorruptSaveError, HearthValueError, StorageError
from .sound import RATE, Player, Sound, faded, mix, note_freq, render

__all__ = ["transpose", "parse_effect", "effect_text", "Song", "Cell", "Music", "INSTRUMENTS", "CHANNELS",
           "parse_cell", "save_song", "load_song", "song_json", "MAX_SECONDS", "MIX"]

MAX_SECONDS = 180.0                     # a song lasts three minutes at most
MIX = 0.45                              # every note's share, so four channels at once don't clip

#: Ready-made instruments, by name. Those with ``sustain=0`` are held as long as their note.
INSTRUMENTS: dict[str, Sound] = {
    "lead": Sound(wave="pulse", duty=0.25, attack=0.004, sustain=0, release=0.06, volume=0.34, lowpass=5000),
    "square": Sound(wave="pulse", duty=0.5, attack=0.004, sustain=0, release=0.06, volume=0.3, lowpass=4000),
    "soft": Sound(wave="triangle", attack=0.02, sustain=0, release=0.12, volume=0.38),
    "bell": Sound(wave="sine", attack=0.003, sustain=0.05, release=0.45, punch=0.3, volume=0.34),
    "pluck": Sound(wave="pulse", duty=0.35, attack=0.002, sustain=0.03, release=0.18, volume=0.32, lowpass=3200),
    "bass": Sound(wave="triangle", attack=0.006, sustain=0, release=0.06, volume=0.5, lowpass=1800),
    "power": Sound(wave="saw", chord=(0, 7, 12), drive=0.6, attack=0.004, sustain=0, release=0.08, volume=0.3,
                   lowpass=2600),
    "pad": Sound(wave="saw", attack=0.12, sustain=0, release=0.3, vibrato=(0.004, 5), volume=0.18, lowpass=1400),
    "kick": Sound(wave="sine", freq=150, slide=-900, sustain=0.03, release=0.12, punch=0.4, volume=0.6, min_freq=40),
    "snare": Sound(wave="noise", freq=3800, sustain=0.02, release=0.12, punch=0.4, volume=0.42, highpass=600),
    "hat": Sound(wave="noise", freq=9000, sustain=0.005, release=0.04, volume=0.22, highpass=5000),
    "tom": Sound(wave="sine", freq=220, slide=-300, sustain=0.03, release=0.16, punch=0.4, volume=0.5),
}
for _name, _ins in INSTRUMENTS.items():
    _ins.name = _name

#: The channels a new song has, and each one's own instrument.
CHANNELS = (("lead", "lead"), ("harmony", "soft"), ("bass", "bass"), ("drums", "kick"))


@dataclass(frozen=True)
class Cell:
    """A cell, read: ``kind`` is ``"note"``, ``"off"`` or ``"empty"``; ``freq`` is None for an
    instrument on its own pitch."""
    kind: str
    freq: float | None = None
    instrument: str = ""
    volume: int = 9
    effects: tuple = ()          # ("slide", semitones), ("vibrato", depth 1-9), ("chord", (semitones, ...))


#: What an effect in a cell starts with.
EFFECT_MARKS = "/\\~+"


def parse_effect(word: str) -> tuple:
    """An effect's word read: ``("slide", 7)``, ``("vibrato", 5)`` or ``("chord", (4, 7))``.

    :raises HearthValueError: it isn't one
    """
    mark, rest = word[0], word[1:]
    try:
        if mark in "/\\":
            n = int(rest)
            if not 1 <= n <= 24:
                raise ValueError
            return ("slide", n if mark == "/" else -n)
        if mark == "~":
            n = int(rest) if rest else 5
            if not 1 <= n <= 9:
                raise ValueError
            return ("vibrato", n)
        if mark == "+":
            steps = tuple(int(x) for x in rest.split(","))
            if not 1 <= len(steps) <= 4 or any(abs(x) > 24 for x in steps):
                raise ValueError
            return ("chord", steps)
    except ValueError:
        pass
    raise HearthValueError(f"not an effect: {word!r}", hint="/7 or \\7 to slide, ~ or ~3 for vibrato, +4,7 a chord")


def effect_text(effect: tuple) -> str:
    kind, v = effect
    if kind == "slide":
        return f"/{v}" if v > 0 else f"\\{-v}"
    if kind == "vibrato":
        return "~" if v == 5 else f"~{v}"
    return "+" + ",".join(str(x) for x in v)


def transpose(text: str, semitones: int) -> str:
    """A cell's text with its note moved ``semitones`` up (or down), kept within octaves 0 to 8;
    anything else in the cell, and cells without a note, as they were."""
    words = str(text or "").split()
    if not words or words[0].lower() == "off" or words[0][0].upper() not in "ABCDEFG":
        return text
    try:
        freq = note_freq(words[0])
    except HearthValueError:
        return text
    number = round(69 + 12 * math.log2(freq / 440.0)) + semitones
    number = max(12, min(119, number))
    words[0] = f"{('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')[number % 12]}{number // 12 - 1}"
    return " ".join(words)


def parse_cell(text: str, default: str, instruments: dict[str, Sound]) -> Cell:
    """Read a cell's text (see the module's notes), with ``default`` the channel's instrument.

    :raises HearthValueError: a note, an instrument or a volume that isn't right
    """
    words = str(text or "").split()
    if not words:
        return Cell("empty")
    if words[0].lower() == "off":
        if len(words) > 1:
            raise HearthValueError(f"nothing comes after off: {text!r}")
        return Cell("off")
    effects = tuple(parse_effect(w) for w in words if w[0] in EFFECT_MARKS)
    words = [w for w in words if w[0] not in EFFECT_MARKS]
    if not words:
        raise HearthValueError(f"an effect goes after a note: {text!r}")
    freq, ins, volume = None, default, 9
    rest = words
    if rest[0] not in instruments:
        freq = note_freq(rest[0])
        rest = rest[1:]
    if rest and not rest[0].isdigit():
        if rest[0] not in instruments:
            raise HearthValueError(f"there's no instrument {rest[0]!r}", hint=", ".join(instruments))
        ins, rest = rest[0], rest[1:]
    if rest:
        if len(rest) > 1 or not rest[0].isdigit() or not 1 <= int(rest[0]) <= 9:
            raise HearthValueError(f"a volume is 1 to 9, last in the cell: {text!r}")
        volume = int(rest[0])
    if ins not in instruments:
        raise HearthValueError(f"there's no instrument {ins!r}", hint=", ".join(instruments))
    return Cell("note", freq, ins, volume, effects)


@dataclass
class Song:
    """A song (see the module's notes).

    :param channels: the channels' names, left to right
    :param defaults: each channel's own instrument
    :param instruments: the song's own instruments (on top of :data:`INSTRUMENTS`)
    :param patterns: ``{name: rows}``, each row a list of cells, one a channel
    :param order: the patterns, in the order they play
    :param loop: whether a game plays it round again
    :param intro: patterns played once before the order, the first time only
    :param beats: beats to a bar (for changing song or layer on the bar)
    :param layers: named sets of channels, ``{"calm": ["lead", "bass"], "battle": [...]}``, for
        :meth:`Music.layer` to bring in and take out as a game's mood changes
    """
    title: str = ""
    bpm: float = 120.0
    rows_per_beat: int = 4
    channels: list[str] = field(default_factory=lambda: [c for c, _ in CHANNELS])
    defaults: list[str] = field(default_factory=lambda: [i for _, i in CHANNELS])
    instruments: dict[str, Sound] = field(default_factory=dict)
    patterns: dict[str, list[list[str]]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    loop: bool = True
    intro: list[str] = field(default_factory=list)
    beats: int = 4
    layers: dict[str, list[str]] = field(default_factory=dict)
    name: str = field(default="", compare=False)

    def __post_init__(self) -> None:
        self.bpm, self.rows_per_beat, self.beats = float(self.bpm), int(self.rows_per_beat), int(self.beats)
        if not 1 <= self.beats <= 16:
            raise HearthValueError("a bar is 1 to 16 beats", value=self.beats)
        if not 20 <= self.bpm <= 400:
            raise HearthValueError("a song's tempo is 20 to 400 beats a minute", value=self.bpm)
        if not 1 <= self.rows_per_beat <= 16:
            raise HearthValueError("a beat is 1 to 16 rows", value=self.rows_per_beat)
        if not self.channels or len(self.defaults) != len(self.channels):
            raise HearthValueError("a song needs channels, each with its own instrument")
        if not self.patterns:
            self.patterns = {"A": self.blank()}
        if not self.order:
            self.order = [next(iter(self.patterns))]
        self.check()

    # ------------------------------------------------------------------ reading
    @property
    def kit(self) -> dict[str, Sound]:
        """Every instrument it can use: the ready-made ones and its own."""
        return {**INSTRUMENTS, **self.instruments}

    @property
    def row_seconds(self) -> float:
        return 60.0 / self.bpm / self.rows_per_beat

    def blank(self, rows: int = 16) -> list[list[str]]:
        """An empty pattern of ``rows`` rows."""
        return [[""] * len(self.channels) for _ in range(rows)]

    def cell(self, pattern: str, row: int, channel: int) -> Cell:
        return parse_cell(self.patterns[pattern][row][channel], self.defaults[channel], self.kit)

    def check(self) -> None:
        """Raise :class:`~hearthglyph.errors.HearthValueError` if anything in it isn't right."""
        kit = self.kit
        for d in self.defaults:
            if d not in kit:
                raise HearthValueError(f"there's no instrument {d!r}", hint=", ".join(kit))
        for name, rows in self.patterns.items():
            if not rows or len(rows) > 256:
                raise HearthValueError(f"pattern {name} has 1 to 256 rows", value=len(rows))
            for r, row in enumerate(rows):
                if len(row) != len(self.channels):
                    raise HearthValueError(f"pattern {name}, row {r}: a cell for each of {len(self.channels)} channels")
                for c, text in enumerate(row):
                    try:
                        parse_cell(text, self.defaults[c], kit)
                    except HearthValueError as e:
                        raise HearthValueError(f"pattern {name}, row {r}, {self.channels[c]}: {e}") from None
        for p in [*self.order, *self.intro]:
            if p not in self.patterns:
                raise HearthValueError(f"the order plays pattern {p!r}, which isn't there")
        for name, chans in self.layers.items():
            for c in chans:
                if c not in self.channels:
                    raise HearthValueError(f"layer {name!r} has a channel {c!r} the song hasn't",
                                           hint=", ".join(self.channels))
        if self.length + self.intro_length > MAX_SECONDS:
            raise HearthValueError(f"a song lasts {MAX_SECONDS / 60:.0f} minutes at most", value=round(self.length))

    def rows(self, order: list[str] | None = None) -> list[tuple[str, int]]:
        """Every row it plays, in order, as ``(pattern, row)``."""
        return [(p, r) for p in (self.order if order is None else order) for r in range(len(self.patterns[p]))]

    @property
    def length(self) -> float:
        """Seconds, start to finish (one time through, without the intro)."""
        return sum(len(self.patterns[p]) for p in self.order) * self.row_seconds

    @property
    def intro_length(self) -> float:
        """Seconds the intro lasts (0 without one)."""
        return sum(len(self.patterns[p]) for p in self.intro) * self.row_seconds

    @property
    def beat_seconds(self) -> float:
        return 60.0 / self.bpm

    @property
    def bar_seconds(self) -> float:
        return self.beat_seconds * self.beats

    def opening(self) -> "Song":
        """The song as it plays the first time: the intro, then the order once."""
        if not self.intro:
            return self
        return replace(self, order=[*self.intro, *self.order], intro=[], loop=False, layers={})

    def only(self, channels: "list[str] | None") -> "Song":
        """The song with only ``channels`` playing (the rest left empty); all of it for None. A
        layer's name works too."""
        if channels is None:
            return self
        if isinstance(channels, str):
            if channels not in self.layers:
                raise HearthValueError(f"there's no layer {channels!r}", hint=", ".join(self.layers) or "none")
            channels = self.layers[channels]
        keep = [c in channels for c in self.channels]
        patterns = {n: [[cell if keep[i] else "" for i, cell in enumerate(row)] for row in rows]
                    for n, rows in self.patterns.items()}
        return replace(self, patterns=patterns, layers={})

    def notes(self, order: list[str] | None = None, start: int = 0) -> list[tuple[float, float, Sound, int]]:
        """``(start_seconds, held_seconds, instrument, channel)`` for every note it plays, from row
        ``start`` of ``order`` (the song's own unless given). The instrument has its note's pitch
        and loudness in it already."""
        rows = self.rows(order)[start:]
        spr, kit = self.row_seconds, self.kit
        sounding: list[tuple[int, Cell] | None] = [None] * len(self.channels)
        out: list[tuple[float, float, Sound, int]] = []

        def close(ch: int, at: int) -> None:
            begun = sounding[ch]
            if begun is None:
                return
            i, cell = begun
            ins = kit[cell.instrument]
            held = (at - i) * spr
            loud = ins.volume * cell.volume / 9 * MIX
            if ins.sustain == 0:
                hold = max(0.0, min(held - ins.attack, 10 - ins.attack - ins.release))
                note = ins.with_(sustain=hold, volume=loud)
            else:
                note = ins.with_(volume=loud)
            if cell.freq is not None:
                note = note.with_(freq=cell.freq)
            for kind, v in cell.effects:
                if kind == "slide":
                    target = note.freq * 2 ** (v / 12)
                    note = note.with_(slide=(target - note.freq) / max(0.05, note.length),
                                      min_freq=min(note.min_freq, target * 0.9))
                elif kind == "vibrato":
                    note = note.with_(vibrato=(0.006 * v, 6))
                else:
                    note = note.with_(chord=[0, *v])
            out.append((i * spr, held, note, ch))
            sounding[ch] = None
        for i, (p, r) in enumerate(rows):
            for ch in range(len(self.channels)):
                cell = parse_cell(self.patterns[p][r][ch], self.defaults[ch], kit)
                if cell.kind == "empty":
                    continue
                close(ch, i)
                if cell.kind == "note":
                    sounding[ch] = (i, cell)
        for ch in range(len(self.channels)):
            close(ch, len(rows))
        return out

    # ---------------------------------------------------------------- the sound
    def render(self, rate: int = RATE, order: list[str] | None = None, start: int = 0) -> array.array:
        """The song's samples, one time through (or from row ``start`` of ``order``), exactly its
        length: a note still sounding at the end is cut there, so it loops without a gap."""
        cache: dict[str, array.array] = {}
        parts = []
        for at, _held, note, _ch in self.notes(order, start):
            key = note.key()
            if key not in cache:
                cache[key] = render(note, rate)
            parts.append((cache[key], at))
        n = int(len(self.rows(order)[start:]) * self.row_seconds * rate)
        out = mix(parts, rate) if parts else array.array("f")
        if len(out) < n:
            out.extend(array.array("f", bytes(4 * (n - len(out)))))
        del out[n:]
        return out

    def key(self) -> str:
        """A short name for exactly this song (for caching its sound)."""
        return hashlib.sha1(json.dumps(self.to_data(), sort_keys=True).encode()).hexdigest()[:16]

    # ---------------------------------------------------------------- as data
    def to_data(self) -> dict:
        data: dict[str, Any] = {"format": "hearthglyph-song", "version": 1, "title": self.title, "bpm": self.bpm,
                                "rows_per_beat": self.rows_per_beat, "channels": list(self.channels),
                                "defaults": list(self.defaults), "patterns": self.patterns, "order": list(self.order),
                                "loop": self.loop}
        if self.intro:                                       # only when used, so older songs keep their keys
            data["intro"] = list(self.intro)
        if self.beats != 4:
            data["beats"] = self.beats
        if self.layers:
            data["layers"] = {n: list(c) for n, c in self.layers.items()}
        if self.instruments:
            data["instruments"] = {n: {k: v for k, v in s.to_data().items() if k != "name"}
                                   for n, s in self.instruments.items()}
        return data

    @classmethod
    def from_data(cls, data: dict) -> "Song":
        if not isinstance(data, dict) or data.get("format") != "hearthglyph-song":
            raise CorruptSaveError("that isn't a song")
        try:
            instruments = {str(n): Sound.from_data(s) for n, s in dict(data.get("instruments") or {}).items()}
            for n, s in instruments.items():
                s.name = n
            patterns = {str(n): [[str(c) for c in row] for row in rows] for n, rows in dict(data["patterns"]).items()}
            return cls(str(data.get("title", "")), float(data.get("bpm", 120)), int(data.get("rows_per_beat", 4)),
                       [str(c) for c in data["channels"]], [str(d) for d in data["defaults"]], instruments, patterns,
                       [str(p) for p in data["order"]], bool(data.get("loop", True)),
                       [str(p) for p in data.get("intro") or []], int(data.get("beats", 4)),
                       {str(n): [str(c) for c in chans] for n, chans in dict(data.get("layers") or {}).items()})
        except (KeyError, TypeError, ValueError) as e:
            raise CorruptSaveError(f"a song isn't right: {e}", cause=e) from e
        except HearthValueError as e:
            raise CorruptSaveError(f"a song isn't right: {e}", cause=e) from e


def song_json(song: Song) -> str:
    """``song`` as JSON text, a pattern's row to a line, so a file reads (and changes) row by row."""
    data = song.to_data()
    patterns = data.pop("patterns")
    head = json.dumps(data, indent=1)[:-2]                    # without the closing brace
    blocks = []
    for name, rows in patterns.items():
        lines = ",\n".join("   " + json.dumps(row) for row in rows)
        blocks.append(f"  {json.dumps(name)}: [\n{lines}\n  ]")
    return head + ',\n "patterns": {\n' + ",\n".join(blocks) + "\n }\n}\n"


def save_song(path, song: Song) -> None:
    """Keep ``song`` as a JSON file, a row to a line (the tracker opens it)."""
    from .store import atomic_write
    atomic_write(path, song_json(song))


def load_song(path) -> Song:
    """A :class:`Song` from a file written by :func:`save_song`."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise StorageError(f"can't read {path}: {e.strerror or e}", cause=e) from e
    except json.JSONDecodeError as e:
        raise CorruptSaveError(f"{path} isn't JSON: {e}", cause=e) from e
    return Song.from_data(data)


class Music:
    """Plays a song under a game, round and round, without waiting: :meth:`play` starts it,
    :meth:`update` (each frame, or now and then) starts it again when it ends, :meth:`stop`
    stops it. Playing the same song again carries on rather than starting over.

    :param player: what plays it (a :class:`~hearthglyph.term.sound.Player` of its own, one voice,
        unless given)
    :param volume: 0 to 1 (a game's setting: ``settings.volume("music")``)
    :param clock: the time in seconds (``time.monotonic`` unless given; tests give their own)
    :param follows: a game's effects :class:`~hearthglyph.term.sound.Player` whose ``"music"``
        bus it follows: that bus's volume, and its ducks (``player.duck_under("voice")`` turns the
        music down while someone speaks)

    A change of volume, a duck (:meth:`duck`, or the bus it follows) and :meth:`fade_out` carry
    on from where the song is, at the next :meth:`update`.

    It can follow a game's mood too: a song's intro plays once before it loops, :meth:`layer`
    brings channels in and takes them out (the drums when a fight starts), ``play(on="bar")``
    changes song on the next bar, and :meth:`sting` plays a short sound on the beat with the
    music ducked under it. Changes on the beat or bar happen at the :meth:`update` that reaches
    them, so call it each frame for them to land in time.
    """

    def __init__(self, player: Player | None = None, volume: float = 1.0, clock: Callable[[], float] | None = None,
                 follows: Player | None = None, stings: Player | None = None):
        self.player = player if player is not None else Player(voices=1)
        self.stings = stings
        self.volume = float(volume)
        self.clock = clock or time.monotonic
        self.follows = follows
        self.song: Song | None = None
        self.started = 0.0
        self.rounds = 0
        self._applied = 1.0                     # the share it's playing at now
        self._duck = (1.0, 0.0)                 # (by, until)
        self._fade_end: float | None = None
        self._samples: array.array | None = None
        self._pcm: dict[float, array.array] = {}
        self._flip = 0
        self.current: Song | None = None        # what's playing now: the song, its intro or a layer of it
        self.layer_name: str | None = None
        self._queue: list[tuple[float, str, Any]] = []      # (when, what, with)

    @property
    def playing(self) -> bool:
        return self.song is not None

    def play(self, song: Song, volume: float | None = None, fade_in: float = 0.0, on: str = "now",
             layer: str | None = None) -> bool:
        """Start ``song`` (its sound is made once and kept), fading in over ``fade_in`` seconds;
        False if nothing plays.

        :param on: when a song is already playing, when to change: ``"now"``, on the next
            ``"beat"`` or ``"bar"``, or at the ``"end"`` of its time round
        :param layer: one of the song's layers to start with (all of it unless given)
        """
        if volume is not None:
            self.volume = float(volume)
        if self.song is not None and self.song.key() == song.key() and self._fade_end is None:
            return True
        if layer is not None:
            song.only(layer)                                # an unknown layer is caught now
        if self.song is not None and on != "now":
            self._queue = [q for q in self._queue if q[1] != "play"]
            self._queue.append((self.next(on), "play", (song, fade_in, layer)))
            return True
        self.stop()
        self.song, self.rounds, self.layer_name = song, 0, layer
        return self._start(fade_in)

    def next(self, on: str) -> float:
        """When the next ``"beat"``, ``"bar"`` or ``"end"`` (of this time round) comes, by the
        clock; now for ``"now"``.

        :raises HearthValueError: it isn't one of those
        """
        now = self.clock()
        if on == "now" or self.current is None:
            return now
        if on == "end":
            return self.started + self.current.length
        if on not in ("beat", "bar"):
            raise HearthValueError("on is now, beat, bar or end", value=on)
        unit = self.song.beat_seconds if on == "beat" else self.song.bar_seconds
        gone = now - self.started
        return self.started + math.ceil(gone / unit - 1e-9) * unit

    def layer(self, name: str | None, on: str = "now") -> None:
        """Play only the channels of one of the song's layers (all of them for None), carrying on
        from where it is, ``on`` the next beat or bar if asked.

        :raises HearthValueError: the song hasn't that layer
        """
        if self.song is None:
            return
        self.song.only(name)
        if on != "now":
            self._queue = [q for q in self._queue if q[1] != "layer"]
            self._queue.append((self.next(on), "layer", name))
            return
        if name == self.layer_name:
            return
        self.layer_name = name
        if self._fade_end is None:
            pos = self.at()
            self._choose(self.rounds == 1)
            self._play_from(pos)

    def sting(self, sound: "Sound | str", on: str = "beat", duck: float = 0.5) -> None:
        """Play a short sound (a fanfare, a hit, a jingle) over the music on the next beat or bar
        (or ``"now"``), with the music ducked to ``duck`` under it."""
        self._queue.append((self.next(on) if self.song is not None else self.clock(), "sting", (sound, duck)))
        self._due()

    def _sting(self, sound: "Sound | str", duck: float) -> None:
        if self.stings is None:
            self.stings = Player(voices=2, command=self.player.command, enabled=self.player.enabled,
                                 folder=self.player.folder)
        found = sound if not isinstance(sound, str) else self.stings.library.get(sound)
        if found is None:
            return
        self.stings.play(found, self.volume * self.share())
        if self.song is not None and duck < 1:
            self.duck(duck, found.length)

    def _due(self) -> None:
        now = self.clock()
        for item in sorted([q for q in self._queue if q[0] <= now + 1e-9], key=lambda q: q[0]):
            self._queue.remove(item)
            _, what, arg = item
            if what == "play":
                song, fade_in, layer = arg
                self._halt()
                self.song, self.rounds, self.layer_name = song, 0, layer
                self._start(fade_in)
            elif what == "layer":
                self.layer(arg)
            else:
                self._sting(*arg)

    def _choose(self, first: bool) -> None:
        """Settle what plays this time round: the intro the first time, and the layer."""
        song = self.song.only(self.layer_name)
        song = song.opening() if first and self.song.intro else song
        if self.current is None or song.key() != self.current.key():
            self._samples, self._pcm = None, {}
        self.current = song

    def share(self) -> float:
        """How much of its volume it should play at now: the bus it follows, and its own duck."""
        s = self.follows.level("music") if self.follows is not None and self.follows is not self.player else 1.0
        by, until = self._duck
        return s * by if self.clock() < until else s

    def _start(self, fade_in: float = 0.0) -> bool:
        self.started = self.clock()
        self.rounds += 1
        self._applied = self.share()
        self._choose(self.rounds == 1)
        return self.player.play(self.current, self.volume * self._applied, bus="music", fade_in=fade_in)

    def _play_from(self, pos: float, fade_out: float = 0.0) -> bool:
        """Play on from ``pos`` seconds at the volume and share it should have now."""
        if self._samples is None:
            self._samples = self.current.render()
        self._applied = self.share()
        vol = round(self.volume * self._applied, 2)
        pcm = self._pcm.get(vol)
        if pcm is None:
            pcm = self._pcm[vol] = array.array("h", (int(max(-1.0, min(1.0, v * vol)) * 32767)
                                                     for v in self._samples))
        start = min(len(pcm), int(pos * RATE))
        part = pcm[start:]
        if fade_out:
            part = array.array("h", (int(v) for v in faded(part[:int(fade_out * RATE)], 0, fade_out)))
        if sys.byteorder == "big":                      # pragma: no cover - WAV is little-endian
            part.byteswap()
        self._flip ^= 1
        path = self.player.folder / f"music-{id(self)}-{self._flip}.wav"
        self.player.folder.mkdir(parents=True, exist_ok=True)
        with wavemod.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(part.tobytes())
        self.player.stop()
        self.started = self.clock() - pos
        return self.player.play_file(path, bus="music")

    def set_volume(self, volume: float) -> None:
        """Change how loud it is, 0 to 1; a song playing carries on from where it is."""
        volume = max(0.0, min(1.0, float(volume)))
        if abs(volume - self.volume) < 1e-9:
            return
        self.volume = volume
        if self.song is not None and self._fade_end is None:
            self._play_from(self.at())

    def duck(self, by: float = 0.4, seconds: float = 2.0) -> None:
        """Turn it down to ``by`` of its volume for ``seconds`` (for a line of dialogue, a
        fanfare), then back up; heard from the next :meth:`update`."""
        self._duck = (max(0.0, min(1.0, float(by))), self.clock() + seconds)

    def fade_out(self, seconds: float = 2.0) -> None:
        """Fade away over ``seconds`` from where it is, then stop."""
        if self.song is None or self._fade_end is not None:
            return
        self._fade_end = self.clock() + seconds
        self._play_from(self.at(), fade_out=seconds)

    def update(self) -> None:
        """Start it again if it has ended and loops (or let it go if it doesn't), follow a
        duck or a fade, and make any change that's come due (a song, a layer, a sting)."""
        self._due()
        if self.song is None:
            return
        now = self.clock()
        if self._fade_end is not None:
            if now >= self._fade_end:
                self.song, self._fade_end = None, None
            return
        if now - self.started >= self.current.length:
            if self.song.loop:
                self._start()
            else:
                self.song = None
            return
        if abs(self.share() - self._applied) > 0.02:
            self._play_from(self.at())

    # ------------------------------------------------------------ keeping time
    def beat(self) -> float:
        """Beats into this time round (2.5: halfway through the third); 0 when nothing plays."""
        return 0.0 if self.song is None else self.at() / self.song.beat_seconds

    def bar(self) -> float:
        """Bars into this time round."""
        return 0.0 if self.song is None else self.at() / self.song.bar_seconds

    def pulse(self, fall: float = 0.25) -> float:
        """1 right on each beat, falling to 0 over ``fall`` of a beat: for a light, a bounce or a
        border that throbs with the music (0 when nothing plays)."""
        if self.song is None:
            return 0.0
        part = self.beat() % 1.0
        return max(0.0, 1.0 - part / max(1e-6, fall))

    def new_beats(self) -> int:
        """How many beats have begun since this was last asked (0 the first time): call it each
        frame and do something on each."""
        if self.song is None:
            self._beat_seen = None
            return 0
        now = (self.rounds, math.floor(self.beat() + 1e-9))
        seen = getattr(self, "_beat_seen", None)
        self._beat_seen = now
        if seen is None:
            return 0
        if now[0] != seen[0]:                        # a new time round: its beats from its start
            return now[1] + 1
        return max(0, now[1] - seen[1])

    def samples_now(self):
        """The samples of what's playing (made the first time they're asked for)."""
        if self.current is None:
            return None
        if self._samples is None:
            self._samples = self.current.render()
        return self._samples

    def level(self) -> float:
        """How loud the song is where it is now, 0 to 1 (0 when nothing plays)."""
        from .soundview import level
        smp = self.samples_now()
        return 0.0 if smp is None else level(smp, self.at()) * self.volume * self.share()

    def spectrum(self, bands: int = 16) -> list[float]:
        """How strong each band of pitches is in the song where it is now (see
        :func:`~hearthglyph.term.soundview.spectrum`); all 0 when nothing plays."""
        from .soundview import spectrum
        smp = self.samples_now()
        if smp is None:
            return [0.0] * bands
        return spectrum(smp, bands, start=int(self.at() * RATE))

    def at(self) -> float:
        """Seconds into the song, this time round (0 when nothing plays)."""
        return 0.0 if self.song is None else min(self.current.length, self.clock() - self.started)

    def stop(self) -> None:
        """Stop the song, and forget any change waiting for its beat."""
        self._halt()
        self._queue = []

    def _halt(self) -> None:
        if self.song is not None:
            self.player.stop()
        self.song, self._fade_end, self.current = None, None, None
