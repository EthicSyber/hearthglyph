"""Voices: blips as dialogue types out, a synthesised speaking voice, and recorded voices edited.

Three ways a character can sound:

- **Blips.** Each letter, as it appears, makes a little tone, pitched by the letter and by who's
  speaking: :class:`Talker` plays them as a :func:`~hearthglyph.term.anim.typewriter` reveals
  the text. ``talker.typed(shown)`` each frame does it.
- **Speech.** :class:`Speech` reads text aloud in a made voice, vowels and consonants shaped
  from a buzzing source through two resonances (formants), as old speaking machines did; with
  ``robot`` it goes flat and metallic. It plays like any sound: ``player.play(Speech("Halt!"))``.
- **Recordings.** :class:`Sample` holds a recorded voice (a WAV file) and edits it: trimmed,
  made as loud as it can be, pitched up or down, reversed, put on a radio, made robotic, rung in
  a room, faded. ``hearthglyph voices FILE.wav`` does the same by ear.

:data:`VOICES` are ready-made speakers; a :class:`Voice` of your own is a pitch, a speed, a size
(small creatures have higher resonances, big ones lower) and how robotic it is.
"""

from __future__ import annotations

import array
import hashlib
import math
import random
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Sequence

from ..errors import CorruptSaveError, HearthValueError
from .sound import RATE, Player, Sound, faded, muffled, read_wav, repitch, reverb, room_shape, wav

__all__ = ["Voice", "VOICES", "blip", "Talker", "Speech", "speak", "Sample"]


@dataclass(frozen=True)
class Voice:
    """Who's speaking.

    :param pitch: the voice's pitch in Hz (about 100 low, 220 high)
    :param speed: how fast it talks (1 an ordinary pace)
    :param size: resonances scaled by this (above 1 small and bright, below 1 big and dark)
    :param robot: 0 to 1, how flat and metallic
    :param wave: the blips' wave
    :param volume: 0 to 1
    """

    pitch: float = 140.0
    speed: float = 1.0
    size: float = 1.0
    robot: float = 0.0
    wave: str = "square"
    volume: float = 0.5

    def __post_init__(self) -> None:
        if not 40 <= self.pitch <= 800 or not 0.3 <= self.speed <= 3 or not 0.5 <= self.size <= 2:
            raise HearthValueError("a voice's pitch is 40-800 Hz, its speed 0.3-3 and its size 0.5-2")
        if not 0 <= self.robot <= 1 or not 0 <= self.volume <= 1:
            raise HearthValueError("a voice's robot and volume are 0 to 1")


#: Ready-made speakers.
VOICES = {
    "hero": Voice(150, 1.0, 1.0),
    "elder": Voice(105, 0.8, 0.92, wave="triangle"),
    "child": Voice(260, 1.2, 1.25, wave="pulse"),
    "beast": Voice(70, 0.75, 0.7, wave="saw", volume=0.6),
    "sprite": Voice(420, 1.4, 1.5, wave="sine", volume=0.4),
    "robot": Voice(110, 0.9, 1.0, robot=1.0, wave="square"),
    "ghost": Voice(190, 0.7, 1.1, robot=0.3, wave="sine", volume=0.35),
    "lady": Voice(215, 0.95, 1.15, wave="triangle"),
    "void": Voice(85, 0.8, 0.75, robot=0.45, wave="saw", volume=0.5),
}

_VOWELS = "aeiouy"


def blip(char: str, voice: Voice = VOICES["hero"]) -> Sound:
    """The little tone a letter makes as it types out, in ``voice``: pitched by the letter (the
    same letter always the same), a vowel a touch longer."""
    c = char.lower()
    step = (ord(c) * 7) % 5 - 2
    long = c in _VOWELS
    return Sound(wave=voice.wave, freq=round(voice.pitch * 2 * 2 ** (step / 12), 1), attack=0.002,
                 sustain=0.045 if long else 0.03, release=0.03, volume=voice.volume * 0.6, lowpass=5000,
                 name="blip")


class Talker:
    """Plays a voice's blips as text appears.

    :param player: what plays them (``"voice"`` is their bus)
    :param voice: a :class:`Voice` or a name in :data:`VOICES`
    :param every: a blip every this many letters (spaces and marks don't count)
    """

    def __init__(self, player: Player | None = None, voice: "Voice | str" = "hero", every: int = 2):
        self.player = player if player is not None else Player(voices=4)
        self.voice = VOICES[voice] if isinstance(voice, str) else voice
        self.every = max(1, int(every))
        self._shown = ""
        self._letters = 0

    def typed(self, shown: str) -> int:
        """Call with the text shown so far (each frame); blips for the letters new since last
        time, and returns how many played. Shorter text than before starts a new line."""
        if not shown.startswith(self._shown):
            self._shown, self._letters = "", 0
        new, self._shown = shown[len(self._shown):], shown
        played = 0
        for ch in new:
            if not ch.isalnum():
                continue
            self._letters += 1
            if (self._letters - 1) % self.every == 0 and self.player.play(blip(ch, self.voice), bus="voice"):
                played += 1
        return played

    def say(self, text: str) -> bool:
        """Speak ``text`` aloud in the talker's voice (:class:`Speech`)."""
        return self.player.play(Speech(text, self.voice), bus="voice")


# ------------------------------------------------------------------ speech
#: ``(F1, F2, seconds, how voiced 0-1, noise band Hz or 0)`` for each sound a letter makes.
_UNITS = {
    "a": (730, 1090, 0.11, 1, 0), "e": (530, 1840, 0.1, 1, 0), "i": (300, 2250, 0.09, 1, 0),
    "o": (570, 840, 0.11, 1, 0), "u": (320, 870, 0.1, 1, 0), "y": (300, 2250, 0.08, 1, 0),
    "l": (360, 1300, 0.06, 0.8, 0), "r": (450, 1250, 0.06, 0.8, 0), "w": (300, 700, 0.05, 0.8, 0),
    "m": (280, 1100, 0.07, 0.5, 0), "n": (280, 1500, 0.06, 0.5, 0),
    "s": (0, 0, 0.08, 0, 5200), "z": (280, 1500, 0.07, 0.4, 4800), "f": (0, 0, 0.07, 0, 3000),
    "v": (300, 1200, 0.06, 0.5, 2600), "h": (500, 1500, 0.05, 0, 1400), "x": (0, 0, 0.08, 0, 3800),
    "c": (0, 0, 0.05, 0, 2400), "j": (280, 2000, 0.06, 0.5, 2600), "q": (0, 0, 0.05, 0, 1800),
    "p": (0, 0, 0.04, 0, 900), "b": (300, 900, 0.04, 0.5, 700), "t": (0, 0, 0.04, 0, 4200),
    "d": (300, 1700, 0.04, 0.5, 3600), "k": (0, 0, 0.05, 0, 2000), "g": (300, 1900, 0.05, 0.5, 1800),
}
_PAUSES = {" ": 0.05, ",": 0.15, ";": 0.18, ":": 0.18, ".": 0.28, "!": 0.28, "?": 0.3, "-": 0.08}
_STOPS = "pbtdkgcq"


def speak(text: str, voice: "Voice | str" = "hero", rate: int = RATE) -> array.array:
    """``text`` read aloud in ``voice``: the samples. Letters are sounded one by one (a made
    voice, not a person), a sentence falls in pitch to its end and a question rises."""
    voice = VOICES[voice] if isinstance(voice, str) else voice
    text = " ".join(str(text).split())[:400]
    plan: list[tuple[float, float, float, float, float]] = []     # f1, f2, seconds, voiced, noise
    for ch in text.lower():
        if ch in _UNITS:
            f1, f2, secs, voiced, noise = _UNITS[ch]
            if ch in _STOPS:
                plan.append((0, 0, 0.025, 0, 0))                    # the closure before a burst
            plan.append((f1 * voice.size, f2 * voice.size, secs, voiced, noise))
        elif ch in _PAUSES:
            plan.append((0, 0, _PAUSES[ch], 0, 0))
        elif ch.isdigit():
            plan.append((500 * voice.size, 1500 * voice.size, 0.09, 1, 0))
    if not plan:
        return array.array("f", bytes(4 * int(0.1 * rate)))
    plan.append((0, 0, 0.12, 0, 0))
    scale = 1 / voice.speed
    n = int(sum(p[2] for p in plan) * scale * rate)
    out = array.array("f", bytes(4 * n))
    rng = random.Random(text)
    question = text.rstrip().endswith("?")
    phase = 0.0
    f1 = f2 = 0.0
    lo1 = bd1 = lo2 = bd2 = lo3 = bd3 = 0.0
    tau = math.tau
    i = 0
    noise_val = 0.0
    for g1, g2, secs, voiced, noise in plan:
        count = int(secs * scale * rate)
        if not voiced and not noise:                                # silence: let the resonances ring out
            for _ in range(count):
                if i >= n:
                    break
                lo1 *= 0.995
                bd1 *= 0.995
                lo2 *= 0.995
                bd2 *= 0.995
                out[i] = (bd1 + 0.6 * bd2) * 0.15 * voice.volume
                i += 1
            continue
        if not f1:
            f1, f2 = g1 or 500 * voice.size, g2 or 1500 * voice.size
        for k in range(count):
            if i >= n:
                break
            t = i / n
            f1 += ((g1 or f1) - f1) * 0.004                       # glide to this sound's resonances
            f2 += ((g2 or f2) - f2) * 0.004
            pitch = voice.pitch * (1.0 + (0.18 * t if question else -0.12 * t))
            if voice.robot < 1:
                pitch *= 1 + 0.03 * (1 - voice.robot) * math.sin(tau * 5.5 * i / rate)
            phase += pitch / rate
            if phase >= 1:
                phase -= 1
            src = (2 * phase - 1) * voiced                         # a buzz: the vocal folds
            if noise:
                noise_val = rng.uniform(-1, 1)
                a3 = 2 * math.sin(math.pi * min(noise, rate / 6) / rate)
                lo3 += a3 * bd3
                bd3 += a3 * (noise_val - lo3 - 0.7 * bd3)
            a1 = 2 * math.sin(math.pi * min(f1, rate / 6) / rate)
            a2 = 2 * math.sin(math.pi * min(f2, rate / 6) / rate)
            lo1 += a1 * bd1
            bd1 += a1 * (src - lo1 - 0.25 * bd1)
            lo2 += a2 * bd2
            bd2 += a2 * (src - lo2 - 0.3 * bd2)
            v = (bd1 + 0.6 * bd2) * 0.15 + (bd3 * 0.6 if noise else 0.0)
            edge = min(1.0, k / (0.006 * rate), (count - k) / (0.006 * rate))
            out[i] = v * edge * voice.volume
            i += 1
    if voice.robot:
        mix = voice.robot * 0.7
        for j in range(n):
            out[j] *= 1 - mix + mix * math.sin(tau * 55 * j / rate)
    peak = max(1e-6, max(abs(v) for v in out))
    gain = min(4.0, voice.volume * 0.95 / peak)
    for j in range(n):
        out[j] = max(-1.0, min(1.0, out[j] * gain))
    return out


class Speech:
    """``text`` spoken in a voice, as a sound a :class:`~hearthglyph.term.sound.Player` plays
    (its samples are made the first time they're needed, then kept)."""

    def __init__(self, text: str, voice: "Voice | str" = "hero"):
        self.text = str(text)
        self.voice = VOICES[voice] if isinstance(voice, str) else voice
        self.name = "speech"
        self._samples: array.array | None = None

    def key(self) -> str:
        v = self.voice
        return "speech-" + hashlib.sha1(f"{self.text}|{v}".encode()).hexdigest()[:16]

    def render(self, rate: int = RATE) -> array.array:
        if self._samples is None or rate != RATE:
            samples = speak(self.text, self.voice, rate)
            if rate != RATE:
                return samples
            self._samples = samples
        return self._samples

    @property
    def length(self) -> float:
        return len(self.render()) / RATE


# ------------------------------------------------------------------ recordings
@dataclass(frozen=True)
class Sample:
    """A recorded sound, a voice say, to edit and play. Each edit gives a new sample, so earlier
    ones are there to go back to. It plays like any sound: ``player.play(sample)``."""

    samples: tuple
    rate: int = RATE
    name: str = "sample"

    @classmethod
    def load(cls, path: "str | Path") -> "Sample":
        """A WAV file (8- or 16-bit, mono or stereo, which is made mono).

        :raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a WAV this can read
        """
        samples, rate, channels = read_wav(path)
        if channels == 2:
            samples = [(samples[i] + samples[i + 1]) / 2 for i in range(0, len(samples) - 1, 2)]
        elif channels != 1:
            raise CorruptSaveError(f"{Path(path).name} has {channels} channels")
        if not samples:
            raise CorruptSaveError(f"{Path(path).name} has no sound in it")
        return cls(tuple(samples), rate, Path(path).stem)

    def key(self) -> str:
        data = array.array("f", self.samples).tobytes()
        return "sample-" + hashlib.sha1(data + str(self.rate).encode()).hexdigest()[:16]

    def render(self, rate: int = RATE) -> array.array:
        """The samples at ``rate`` (resampled if it was recorded at another)."""
        if self.rate == rate:
            return array.array("f", self.samples)
        return repitch(self.samples, 12 * math.log2(self.rate / rate))

    @property
    def length(self) -> float:
        return len(self.samples) / self.rate

    def _with(self, samples: Sequence[float]) -> "Sample":
        return replace(self, samples=tuple(samples))

    def save(self, path: "str | Path") -> None:
        """Write it as a 16-bit mono WAV file."""
        Path(path).write_bytes(wav(array.array("f", self.samples), self.rate))

    # ---- edits
    def trimmed(self, start: float = 0.0, end: float | None = None) -> "Sample":
        """Only the part from ``start`` to ``end`` seconds."""
        a = max(0, int(start * self.rate))
        b = len(self.samples) if end is None else min(len(self.samples), int(end * self.rate))
        if b <= a:
            raise HearthValueError("the end comes after the start", value=(start, end))
        return self._with(self.samples[a:b])

    def trim_silence(self, below: float = 0.02) -> "Sample":
        """Without the quiet at either end."""
        loud = [i for i, v in enumerate(self.samples) if abs(v) >= below]
        if not loud:
            return self
        return self._with(self.samples[loud[0]:loud[-1] + 1])

    def normalised(self, peak: float = 0.95) -> "Sample":
        """As loud as it can be without clipping (its loudest at ``peak``)."""
        top = max(abs(v) for v in self.samples) or 1.0
        return self._with(v * peak / top for v in self.samples)

    def louder(self, by: float) -> "Sample":
        """Times ``by`` (kept from clipping)."""
        return self._with(max(-1.0, min(1.0, v * by)) for v in self.samples)

    def pitched(self, semitones: float) -> "Sample":
        """Higher and shorter, or lower and longer, as a tape sped up or slowed down."""
        return self._with(repitch(self.samples, semitones))

    def reversed(self) -> "Sample":
        return self._with(self.samples[::-1])

    def faded(self, fade_in: float = 0.0, fade_out: float = 0.0) -> "Sample":
        return self._with(faded(self.samples, fade_in, fade_out, self.rate))

    def radio(self) -> "Sample":
        """Thin and boxy, as heard over a radio or a speaking tube: the lows and highs cut."""
        low = muffled(self.samples, 3200, self.rate)
        thin = array.array("f", low)
        lo = 0.0
        a = 1 - math.exp(-math.tau * 400 / self.rate)
        for i, v in enumerate(low):
            lo += a * (v - lo)
            thin[i] = max(-1.0, min(1.0, (v - lo) * 1.8))
        return self._with(thin)

    def robot(self, amount: float = 1.0, hz: float = 60.0) -> "Sample":
        """Metallic: ring-modulated by a ``hz`` tone, ``amount`` 0 to 1."""
        mix = max(0.0, min(1.0, amount))
        tau = math.tau
        return self._with(v * (1 - mix + mix * math.sin(tau * hz * i / self.rate)) for i, v in enumerate(self.samples))

    def in_room(self, room: "str | tuple[float, float]" = "hall") -> "Sample":
        """Rung in a room's reverb (a name in :data:`~hearthglyph.term.sound.ROOMS`); longer by
        its ring."""
        size, wet = room_shape(room)
        return self._with(reverb(self.samples, size, wet, self.rate))
