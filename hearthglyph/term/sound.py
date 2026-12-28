"""Sound with no dependencies: a small synthesiser that writes WAV in pure Python, played by
the player the system already has (``afplay`` on macOS, ``paplay``/``pw-play``/``aplay`` on
Linux, ``winsound`` on Windows). Several play at once; if there's no player, or sound is off,
nothing happens and nothing breaks.

    from hearthglyph.term.sound import Sound, Player, SOUNDS

    zap = Sound(wave="square", freq=880, slide=-1600, attack=0.0, sustain=0.08, release=0.12)
    player = Player()                 # finds the system's player (or stays silent)
    player.play(zap)                  # returns at once; the sound plays alongside the game
    player.play("coin")               # one of SOUNDS by name
    player.volume = 0.5

A :class:`Sound` is plain data (save it as JSON): a wave (``sine``, ``square``, ``triangle``,
``saw``, ``noise``, ``pulse``), a pitch that can slide, jump and wobble (``vibrato``), an
envelope (attack, sustain, release; ``punch`` makes the start louder), filters (``lowpass``,
``highpass``) and a ``crush`` for a rougher, older sound. :func:`render` turns it into samples
and :func:`wav` into a WAV file's bytes. ``HEARTHGLYPH_SOUND=0`` turns sound off everywhere.
"""
from __future__ import annotations

import array
import hashlib
import io
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import wave as wavemod
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthValueError, StorageError

__all__ = ["Sound", "Tune", "Player", "SOUNDS", "TUNES", "WAVES", "EXTRAS", "TONES", "repitch", "faded",
           "hear", "walls_between", "muffled", "reverb", "ROOMS", "set_ui_sounds", "ui_sound", "render", "wav",
           "mix", "find_player", "sound_on", "note_freq", "random_sound", "mutate", "RANDOM_KINDS", "pan_for",
           "read_wav", "room_shape"]

WAVES = ("sine", "square", "triangle", "saw", "noise", "pulse", "pink", "brown")
#: Settings added after the first sounds were saved, at their "off" values: a sound's data leaves
#: them out while they're off, so older sounds keep their keys (and their caches).
EXTRAS = {"fm": (0.0, 0.0), "drop": (0.0, 0.0), "decay": 0.0, "level": 1.0, "tremolo": (0.0, 0.0),
          "resonance": 0.0, "bandpass": 0.0, "sweep": 0.0, "duty_slide": 0.0, "wave2": "", "osc2": (0.0, 0.0),
          "unison": (1.0, 0.0), "chord": (), "drive": 0.0, "ring": (0.0, 0.0), "echo": (0.0, 0.0)}
#: The waves with a pitch: the ones a second oscillator, unison and chords can use.
TONES = ("sine", "square", "triangle", "saw", "pulse")
_PAIRS = ("jump", "vibrato", "fm", "drop", "tremolo", "osc2", "unison", "ring", "echo", "chord")
RATE = 22050                                       # samples a second: plenty for game sounds


@dataclass
class Sound:
    """One sound effect, described.

    :param wave: the oscillator, one of :data:`WAVES`
    :param freq: starting pitch in Hz
    :param slide: how the pitch moves, in Hz a second (negative falls)
    :param jump: ``(seconds, factor)``: the pitch is multiplied by ``factor`` at that moment
        (a coin's two notes)
    :param vibrato: ``(depth, speed)``: the pitch wobbles by ``depth`` (0-1) ``speed`` times a second
    :param duty: for ``pulse``, how much of each cycle is high (0.5 is a square)
    :param attack: seconds to rise to full volume
    :param sustain: seconds held
    :param release: seconds to fade away
    :param punch: extra loudness at the start of the sustain, fading (0-1)
    :param volume: 0-1
    :param lowpass: cut highs above this many Hz (0: off)
    :param highpass: cut lows below this many Hz (0: off)
    :param crush: 0-1, fewer levels for a rougher sound
    :param min_freq: the pitch stops sliding here
    :param seed: for ``noise``, which noise
    :param fm: ``(ratio, depth)``: a second, hidden tone at ``ratio`` times the pitch bends the
        wave's phase by up to ``depth`` cycles: bells, metal and alien warbles (0: off)
    :param drop: ``(semitones, seconds)``: the pitch starts that many semitones higher (negative:
        lower) and glides to ``freq`` over that time: the snap of a kick or a laser
    :param decay: seconds after the attack to fall to ``level``, where it's held
    :param level: the loudness held after the decay (0-1)
    :param tremolo: ``(depth, speed)``: the loudness dips by ``depth`` (0-1) ``speed`` times a second
    :param resonance: 0-0.95, a ringing peak at the filter's cut-off (the low-pass, band-pass or
        sweep), for zaps and wows
    :param bandpass: keep only the sound around this many Hz (0: off): radios and telephones
    :param sweep: the filter's cut-off moves to this many Hz over the sound (0: off): from the
        low-pass's, or the band-pass's, or 200 Hz if neither is set
    :param duty_slide: for ``pulse``, how the duty moves each second (the chiptune "wah")
    :param wave2: the second oscillator's wave, one of :data:`TONES` (``""``: the same as ``wave``)
    :param osc2: ``(semitones, mix)``: a second oscillator that many semitones from the first,
        mixed in by ``mix`` (0-1; 0: off): thickness, an octave below, a fifth above
    :param unison: ``(voices, cents)``: up to 7 copies of the wave, spread over ``cents`` either
        side, for a thick, shimmering sound (1: off)
    :param chord: semitones above the pitch played at once, up to 5: ``(0, 7, 12)`` is a power
        chord, ``(0, 4, 7)`` a major one (empty: one note)
    :param drive: 0-1, overdrive: the sound pushed and rounded off, from warm to fuzz
    :param ring: ``(hz, mix)``: ring modulation, the sound times a tone at ``hz``, mixed by ``mix``
        (0-1): metal, robots and alien voices
    :param echo: ``(seconds, feedback)``: repeats that far apart, each ``feedback`` (0-0.9) as loud
        as the last; the sound is longer by its tail (0: off)

    ``pink`` and ``brown`` are softer, deeper noises than ``noise``, a new value every sample:
    rain and wind, rumbles and a shadow's hiss.
    """
    wave: str = "square"
    freq: float = 440.0
    slide: float = 0.0
    jump: tuple[float, float] | None = None
    vibrato: tuple[float, float] = (0.0, 0.0)
    duty: float = 0.5
    attack: float = 0.0
    sustain: float = 0.12
    release: float = 0.12
    punch: float = 0.0
    volume: float = 0.6
    lowpass: float = 0.0
    highpass: float = 0.0
    crush: float = 0.0
    min_freq: float = 20.0
    seed: int = 1
    fm: tuple[float, float] = (0.0, 0.0)
    drop: tuple[float, float] = (0.0, 0.0)
    decay: float = 0.0
    level: float = 1.0
    tremolo: tuple[float, float] = (0.0, 0.0)
    resonance: float = 0.0
    bandpass: float = 0.0
    sweep: float = 0.0
    duty_slide: float = 0.0
    wave2: str = ""
    osc2: tuple[float, float] = (0.0, 0.0)
    unison: tuple[float, float] = (1.0, 0.0)
    chord: tuple[float, ...] = ()
    drive: float = 0.0
    ring: tuple[float, float] = (0.0, 0.0)
    echo: tuple[float, float] = (0.0, 0.0)
    name: str = field(default="", compare=False)

    def __post_init__(self):
        for f in ("freq", "slide", "duty", "attack", "sustain", "release", "punch", "volume", "lowpass", "highpass",
                  "crush", "min_freq", "decay", "level", "resonance", "bandpass", "sweep", "duty_slide", "drive"):
            setattr(self, f, float(getattr(self, f)))           # 440 and 440.0 are the same sound
        if self.wave not in WAVES:
            raise HearthValueError(f"unknown wave {self.wave!r}", hint=", ".join(WAVES), value=self.wave)
        for k in ("attack", "sustain", "release"):
            if getattr(self, k) < 0:
                raise HearthValueError(f"{k} can't be negative", value=getattr(self, k))
        if self.freq <= 0:
            raise HearthValueError("the pitch must be above 0 Hz", value=self.freq)
        if not 0 <= self.volume <= 1:
            raise HearthValueError("volume is 0 to 1", value=self.volume)
        for k in ("fm", "drop", "tremolo", "osc2", "unison", "ring", "echo"):
            pair = getattr(self, k)
            setattr(self, k, (float(pair[0]), float(pair[1])))
        self.chord = tuple(float(c) for c in self.chord)
        if self.wave2 and self.wave2 not in TONES:
            raise HearthValueError(f"the second oscillator's wave is one of {', '.join(TONES)}", value=self.wave2)
        if not 0 <= self.osc2[1] <= 1 or not 0 <= self.ring[1] <= 1 or not 0 <= self.drive <= 1:
            raise HearthValueError("a mix or the drive is 0 to 1")
        if abs(self.osc2[0]) > 48 or len(self.chord) > 5 or any(abs(c) > 48 for c in self.chord):
            raise HearthValueError("the second oscillator and a chord's notes are within 48 semitones")
        if self.unison[0] not in (1, 2, 3, 4, 5, 6, 7) or not 0 <= self.unison[1] <= 100:
            raise HearthValueError("unison is 1 to 7 voices, spread 0 to 100 cents", value=self.unison)
        if self.ring[0] < 0 or not 0 <= self.echo[0] <= 1 or not 0 <= self.echo[1] <= 0.9:
            raise HearthValueError("ring is above 0 Hz; an echo is 0 to 1 s apart, its feedback 0 to 0.9")
        if self.length > 10:
            raise HearthValueError("a sound effect lasts 10 seconds at most", value=self.length)
        if self.jump is not None:
            self.jump = (float(self.jump[0]), float(self.jump[1]))
        self.vibrato = (float(self.vibrato[0]), float(self.vibrato[1]))
        if self.decay < 0 or self.drop[1] < 0 or self.tremolo[1] < 0 or self.fm[0] < 0:
            raise HearthValueError("a time, speed or ratio can't be negative")
        if not 0 <= self.level <= 1 or not 0 <= self.tremolo[0] <= 1:
            raise HearthValueError("a level or a depth is 0 to 1")
        if not 0 <= self.resonance <= 0.95:
            raise HearthValueError("resonance is 0 to 0.95", value=self.resonance)
        if self.bandpass < 0 or self.sweep < 0:
            raise HearthValueError("a filter's frequency can't be negative")

    @property
    def length(self) -> float:
        """Seconds, start to finish (with an echo's tail)."""
        return self.attack + self.sustain + self.release + self.tail

    @property
    def tail(self) -> float:
        """Seconds the echo goes on after the sound, till it's too quiet to hear (at most 4)."""
        gap, fb = self.echo
        if not gap or not fb:
            return 0.0
        return min(4.0, gap * math.ceil(math.log(0.02) / math.log(fb)))

    def to_data(self) -> dict:
        d = asdict(self)
        d["vibrato"] = list(self.vibrato)
        d["jump"] = list(self.jump) if self.jump else None
        for k, off in EXTRAS.items():
            if d[k] == off:
                del d[k]                         # left out while off, so older sounds keep their keys
            elif isinstance(off, tuple):
                d[k] = list(d[k])
        return d

    @classmethod
    def from_data(cls, data: dict) -> "Sound":
        """:raises CorruptSaveError: it isn't a sound"""
        known = {f.name for f in fields(cls)}
        try:
            return cls(**{k: (tuple(v) if k in _PAIRS and v is not None else v)
                          for k, v in dict(data).items() if k in known})
        except (TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a sound: {e}", cause=e) from e

    def key(self) -> str:
        """A short name for exactly this sound (for caching)."""
        return hashlib.sha1(json.dumps(self.to_data(), sort_keys=True).encode()).hexdigest()[:16]

    def render(self, rate: int = RATE) -> array.array:
        """The samples (see :func:`render`)."""
        return render(self, rate)

    def with_(self, **changes: Any) -> "Sound":
        """A copy with ``changes``."""
        return Sound.from_data({**self.to_data(), **changes})


# ------------------------------------------------------------------------------- synth
def render(s: Sound, rate: int = RATE) -> array.array:
    """The sound's samples, floats from -1 to 1."""
    if s.wave in ("pink", "brown") or any(getattr(s, k) != off for k, off in EXTRAS.items()):
        return _render_more(s, rate)
    n = max(1, int(s.length * rate))
    out = array.array("f", bytes(4 * n))
    rng = random.Random(s.seed)
    phase, freq = 0.0, s.freq
    noise_val, noise_phase = rng.uniform(-1, 1), 0.0
    jump_at = int(s.jump[0] * rate) if s.jump else -1
    vdepth, vspeed = s.vibrato
    a_end, s_end = s.attack * rate, (s.attack + s.sustain) * rate
    lp = _one_pole(s.lowpass, rate)
    hp = 1 - _one_pole(s.highpass, rate) if s.highpass else 0.0
    low = high_in = high_out = 0.0
    levels = 2 ** max(1, int(16 - 14 * s.crush)) if s.crush > 0 else 0
    slide = s.slide / rate
    tau = math.tau
    for i in range(n):
        if i == jump_at:
            freq *= s.jump[1]
        f = freq * (1 + vdepth * math.sin(tau * vspeed * i / rate)) if vdepth else freq
        phase += f / rate
        if phase >= 1.0:
            phase -= int(phase)
        w = s.wave
        if w == "sine":
            v = math.sin(tau * phase)
        elif w == "square":
            v = 1.0 if phase < 0.5 else -1.0
        elif w == "pulse":
            v = 1.0 if phase < s.duty else -1.0
        elif w == "triangle":
            v = 4 * phase - 1 if phase < 0.5 else 3 - 4 * phase
        elif w == "saw":
            v = 2 * phase - 1
        else:                                       # noise: a new random value each cycle
            noise_phase += f / rate
            if noise_phase >= 1.0:
                noise_phase -= int(noise_phase)
                noise_val = rng.uniform(-1, 1)
            v = noise_val
        if i < a_end:
            env = i / a_end
        elif i < s_end:
            env = 1.0 + s.punch * (1 - (i - a_end) / max(1.0, s_end - a_end))
        else:
            env = max(0.0, 1 - (i - s_end) / max(1.0, n - s_end))
        v *= env
        if lp:
            low += lp * (v - low)
            v = low
        if hp:
            high_out = hp * (high_out + v - high_in)
            high_in = v
            v = high_out
        if levels:
            v = round(v * levels) / levels
        out[i] = max(-1.0, min(1.0, v * s.volume))
        freq = max(s.min_freq, freq + slide)
    return out


def _render_more(s: Sound, rate: int) -> array.array:
    """:func:`render` for a sound using the later settings (FM, the pitch drop, decay, tremolo,
    the resonant filters, the duty slide, pink and brown noise, the second oscillator, unison,
    chords, drive, ring modulation and echo)."""
    n = max(1, int(s.length * rate))
    end = n if not s.tail else max(1, int((s.length - s.tail) * rate))       # the sound, before its echo
    out = array.array("f", bytes(4 * n))
    rng = random.Random(s.seed)
    tau = math.tau
    phase, mod_phase, freq = 0.0, 0.0, s.freq
    noise_val, noise_phase = rng.uniform(-1, 1), 0.0
    b0 = b1 = b2 = brown = 0.0                               # pink and brown noise's memory
    jump_at = int(s.jump[0] * rate) if s.jump else -1
    vdepth, vspeed = s.vibrato
    fm_ratio, fm_depth = s.fm
    drop_semis, drop_n = s.drop[0], s.drop[1] * rate
    tdepth, tspeed = s.tremolo
    a_end, s_end = s.attack * rate, (s.attack + s.sustain) * rate
    d_end = a_end + s.decay * rate
    duty, duty_step = s.duty, s.duty_slide / rate
    resonant = s.resonance > 0 or s.bandpass > 0 or s.sweep > 0
    start_cut = s.bandpass or s.lowpass or 200.0
    band_mode = s.bandpass > 0
    lp = 0.0 if resonant else _one_pole(s.lowpass, rate)
    hp = 1 - _one_pole(s.highpass, rate) if s.highpass else 0.0
    low = high_in = high_out = 0.0
    sv_low = sv_band = 0.0
    damp = 2.0 * (1.0 - s.resonance)                       # the state-variable filter's damping
    levels = 2 ** max(1, int(16 - 14 * s.crush)) if s.crush > 0 else 0
    slide = s.slide / rate
    held = 1.0
    w = s.wave
    stack, noise_gain, norm = _voices(s)
    ph = [random.Random(s.seed + k).random() if s.unison[0] > 1 else 0.0 for k in range(len(stack))]
    mph = [0.0] * len(stack)
    ring_f, ring_mix = s.ring
    drive_k = 1 + 12 * s.drive
    drive_n = math.tanh(drive_k)
    for i in range(end):
        if i == jump_at:
            freq *= s.jump[1]
        f = freq * (1 + vdepth * math.sin(tau * vspeed * i / rate)) if vdepth else freq
        if drop_n and i < drop_n:
            f *= 2 ** (drop_semis * (1 - i / drop_n) / 12)
        phase += f / rate
        if phase >= 1.0:
            phase -= int(phase)
        p = phase
        if fm_depth:
            mod_phase += f * fm_ratio / rate
            p = (phase + fm_depth * math.sin(tau * mod_phase)) % 1.0
        if w == "sine":
            v = math.sin(tau * p)
        elif w == "square":
            v = 1.0 if p < 0.5 else -1.0
        elif w == "pulse":
            v = 1.0 if p < duty else -1.0
            if duty_step:
                duty = min(0.95, max(0.05, duty + duty_step))
        elif w == "triangle":
            v = 4 * p - 1 if p < 0.5 else 3 - 4 * p
        elif w == "saw":
            v = 2 * p - 1
        elif w == "pink":                                # a light pink filter on white noise
            white = rng.uniform(-1, 1)
            b0 = 0.99765 * b0 + white * 0.0990460
            b1 = 0.96300 * b1 + white * 0.2965164
            b2 = 0.57000 * b2 + white * 1.0526913
            v = (b0 + b1 + b2 + white * 0.1848) * 0.16
        elif w == "brown":                               # white noise, summed and leaking back
            brown = (brown + 0.02 * rng.uniform(-1, 1)) / 1.02
            v = brown * 3.5
        else:
            noise_phase += f / rate
            if noise_phase >= 1.0:
                noise_phase -= int(noise_phase)
                noise_val = rng.uniform(-1, 1)
            v = noise_val
        if stack:
            acc = v * noise_gain
            for k, (mult, vw, gain) in enumerate(stack):
                q = ph[k] + f * mult / rate
                q -= int(q)
                ph[k] = q
                if fm_depth:
                    mph[k] += f * mult * fm_ratio / rate
                    q = (q + fm_depth * math.sin(tau * mph[k])) % 1.0
                if vw == "sine":
                    acc += gain * math.sin(tau * q)
                elif vw == "square":
                    acc += gain if q < 0.5 else -gain
                elif vw == "pulse":
                    acc += gain if q < duty else -gain
                elif vw == "triangle":
                    acc += gain * (4 * q - 1 if q < 0.5 else 3 - 4 * q)
                else:
                    acc += gain * (2 * q - 1)
            v = acc * norm
        if ring_mix:
            v *= 1 - ring_mix + ring_mix * math.sin(tau * ring_f * i / rate)
        if i < a_end:
            env = i / a_end
        elif i < s_end:
            env = 1.0 + s.punch * (1 - (i - a_end) / max(1.0, s_end - a_end))
            if s.decay:
                held = s.level + (1 - s.level) * max(0.0, 1 - (i - a_end) / max(1.0, d_end - a_end))
            elif s.level < 1:
                held = s.level
            env *= held
        else:
            env = held * max(0.0, 1 - (i - s_end) / max(1.0, end - s_end))
        if tdepth:
            env *= 1 - tdepth * (0.5 - 0.5 * math.cos(tau * tspeed * i / rate))
        v *= env
        if resonant:
            cut = start_cut * (s.sweep / start_cut) ** (i / end) if s.sweep else start_cut
            g = 2 * math.sin(math.pi * min(cut, rate / 6) / rate)
            sv_low += g * sv_band
            high = v - sv_low - damp * sv_band
            sv_band += g * high
            v = sv_band if band_mode else sv_low
        elif lp:
            low += lp * (v - low)
            v = low
        if hp:
            high_out = hp * (high_out + v - high_in)
            high_in = v
            v = high_out
        if s.drive:
            v = math.tanh(v * drive_k) / drive_n
        if levels:
            v = round(v * levels) / levels
        out[i] = max(-1.0, min(1.0, v * s.volume))
        freq = max(s.min_freq, freq + slide)
    if s.tail:
        gap, fb = int(s.echo[0] * rate), s.echo[1]
        for i in range(gap, n):                         # each repeat feeds the next
            out[i] = max(-1.0, min(1.0, out[i] + fb * out[i - gap]))
    return out


def _voices(s: Sound) -> tuple[list[tuple[float, str, float]], float, float]:
    """The oscillators a stacked sound plays, ``(pitch ×, wave, loudness)`` each, how loud the
    noise is beside them, and what the sum is scaled by. No stack for a sound of one wave."""
    voices, cents = int(s.unison[0]), s.unison[1]
    semis2, mix2 = s.osc2
    if voices == 1 and not mix2 and not s.chord:
        return [], 1.0, 1.0
    notes = s.chord or (0.0,)
    stack = []
    if s.wave in TONES:
        spread = [cents * (2 * k / (voices - 1) - 1) if voices > 1 else 0.0 for k in range(voices)]
        stack += [(2 ** (c / 12 + d / 1200), s.wave, 1.0) for c in notes for d in spread]
        noise_gain = 0.0
    else:
        noise_gain = 1.0                                # noise keeps its own voice; the chord doesn't touch it
    if mix2:
        w2 = s.wave2 or (s.wave if s.wave in TONES else "sine")
        stack += [(2 ** ((c + semis2) / 12), w2, mix2) for c in notes]
    total = noise_gain + sum(g for _, _, g in stack)
    return stack, noise_gain, 1 / total ** 0.75


def _one_pole(cutoff: float, rate: int) -> float:
    """The coefficient for a simple filter at ``cutoff`` Hz (0: off)."""
    if not cutoff:
        return 0.0
    x = math.exp(-math.tau * min(cutoff, rate / 2) / rate)
    return 1 - x if cutoff > 0 else 0.0


def mix(parts: Sequence[tuple[Sequence[float], float]], rate: int = RATE) -> array.array:
    """Several sounds into one: ``[(samples, start_seconds), ...]``, clipped to -1..1."""
    end = max((int(at * rate) + len(smp) for smp, at in parts), default=0)
    out = array.array("f", bytes(4 * end))
    for smp, at in parts:
        o = int(at * rate)
        for i, v in enumerate(smp):
            out[o + i] += v
    for i in range(end):
        out[i] = max(-1.0, min(1.0, out[i]))
    return out


def wav(samples: Sequence[float], rate: int = RATE, volume: float = 1.0, pan: float | None = None) -> bytes:
    """A WAV file (16-bit) of ``samples`` at ``volume``: mono, or stereo with ``pan`` from -1
    (all left) to 1 (all right), 0 being the middle."""
    if pan is None:
        pcm = array.array("h", (int(max(-1.0, min(1.0, v * volume)) * 32767) for v in samples))
    else:
        a = (max(-1.0, min(1.0, pan)) + 1) * math.pi / 4             # equal power: as loud anywhere
        left, right = math.cos(a) * volume * 32767, math.sin(a) * volume * 32767
        pcm = array.array("h", bytes(4 * len(samples)))
        for i, v in enumerate(samples):
            v = max(-1.0, min(1.0, v))
            pcm[2 * i] = int(v * left)
            pcm[2 * i + 1] = int(v * right)
    if sys.byteorder == "big":                          # pragma: no cover - WAV is little-endian
        pcm.byteswap()
    buf = io.BytesIO()
    with wavemod.open(buf, "wb") as w:
        w.setnchannels(1 if pan is None else 2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def repitch(samples: Sequence[float], semitones: float) -> array.array:
    """``samples`` played ``semitones`` higher (and shorter) or lower (and longer), as a tape
    sped up or slowed down would."""
    step = 2 ** (semitones / 12)
    n = max(1, int(len(samples) / step))
    out = array.array("f", bytes(4 * n))
    last = len(samples) - 1
    for i in range(n):
        x = i * step
        j = int(x)
        if j >= last:
            out[i] = samples[last]
        else:
            t = x - j
            out[i] = samples[j] * (1 - t) + samples[j + 1] * t
    return out


def faded(samples: Sequence[float], fade_in: float = 0.0, fade_out: float = 0.0, rate: int = RATE) -> array.array:
    """``samples`` fading in over the first ``fade_in`` seconds and away over the last
    ``fade_out`` (a copy; the same samples if neither is set)."""
    out = array.array("f", samples)
    n = len(out)
    a, b = min(n, int(fade_in * rate)), min(n, int(fade_out * rate))
    for i in range(a):
        out[i] *= i / a
    for i in range(b):
        out[n - 1 - i] *= i / b
    return out


# ------------------------------------------------------------------------------- library
def _s(**kw: Any) -> Sound:
    return Sound(**kw)


#: Ready-made sounds, by name. The ability effects' sound cues use these names.
SOUNDS: dict[str, Sound] = {
    "blip": _s(wave="square", freq=880, sustain=0.03, release=0.04, volume=0.32, lowpass=2600),
    "select": _s(wave="square", freq=660, jump=(0.04, 1.5), sustain=0.06, release=0.05, volume=0.32, lowpass=2800),
    "coin": _s(wave="square", freq=988, jump=(0.06, 1.335), sustain=0.12, release=0.2, punch=0.15, volume=0.36,
               lowpass=3000),
    "jump": _s(wave="square", freq=300, slide=1600, sustain=0.1, release=0.08, volume=0.34, lowpass=3200),
    "hit": _s(wave="noise", freq=2400, slide=-9000, sustain=0.05, release=0.1, punch=0.6, volume=0.6),
    "hurt": _s(wave="saw", freq=420, slide=-1400, sustain=0.08, release=0.12, punch=0.4, volume=0.5, lowpass=3000),
    "explosion": _s(wave="noise", freq=600, slide=-700, sustain=0.2, release=0.6, punch=0.8, volume=0.8,
                    lowpass=2400),
    "laser": _s(wave="square", freq=1400, slide=-5000, sustain=0.06, release=0.14, duty=0.25, volume=0.4),
    "powerup": _s(wave="triangle", freq=330, slide=900, vibrato=(0.05, 14), sustain=0.3, release=0.15, volume=0.5),
    # the ability effects' sounds
    "charge": _s(wave="triangle", freq=220, slide=700, vibrato=(0.04, 18), attack=0.1, sustain=0.25, release=0.1,
                 volume=0.35),
    "cast": _s(wave="square", freq=520, slide=600, sustain=0.06, release=0.1, duty=0.25, volume=0.35),
    "whoosh": _s(wave="noise", freq=5000, slide=-9000, attack=0.05, sustain=0.1, release=0.2, volume=0.45,
                 lowpass=3500, highpass=300),
    "chime": _s(wave="sine", freq=1320, jump=(0.08, 1.5), sustain=0.12, release=0.5, punch=0.3, volume=0.4),
    "zap": _s(wave="square", freq=1800, slide=-6000, vibrato=(0.3, 60), sustain=0.08, release=0.12, volume=0.4,
              crush=0.4),
    "thud": _s(wave="noise", freq=300, slide=-300, sustain=0.08, release=0.25, punch=0.9, volume=0.8, lowpass=600),
    "splash": _s(wave="noise", freq=8000, slide=-12000, attack=0.01, sustain=0.08, release=0.35, volume=0.5,
                 lowpass=5000, highpass=400),
    "hum": _s(wave="saw", freq=90, vibrato=(0.03, 6), attack=0.08, sustain=0.3, release=0.25, volume=0.4,
              lowpass=900),
    "hiss": _s(wave="noise", freq=9000, attack=0.05, sustain=0.2, release=0.25, volume=0.35, highpass=2500),
    # the games' sounds
    "card": _s(wave="noise", freq=7000, slide=-20000, sustain=0.015, release=0.05, volume=0.35, highpass=1800),
    "step": _s(wave="triangle", freq=180, slide=-300, sustain=0.02, release=0.04, volume=0.3),
    "bump": _s(wave="square", freq=110, sustain=0.03, release=0.05, volume=0.25, lowpass=900),
    # stacked and shaped: the synth's later voice
    "alien": _s(wave="sine", freq=330, fm=(1.5, 1.1), vibrato=(0.12, 7), tremolo=(0.4, 11), ring=(47, 0.5),
                attack=0.04, sustain=0.45, release=0.3, volume=0.45),
    "beam": _s(wave="pulse", freq=196, slide=520, duty=0.2, duty_slide=1.2, chord=(0, 7, 12), tremolo=(0.6, 18),
               attack=0.25, sustain=0.7, release=0.45, volume=0.38, lowpass=3200),
    "plasma": _s(wave="saw", freq=55, unison=(3, 18), tremolo=(0.25, 9), drive=0.3, lowpass=520, resonance=0.75,
                 attack=0.12, sustain=0.9, release=0.35, volume=0.42),
    "phase_out": _s(wave="saw", freq=220, slide=-110, unison=(5, 30), tremolo=(0.5, 14), lowpass=6000, sweep=160,
                    resonance=0.6, sustain=0.5, release=0.3, volume=0.4),
    "phase_in": _s(wave="saw", freq=110, slide=220, unison=(5, 30), tremolo=(0.5, 14), lowpass=160, sweep=6000,
                   resonance=0.6, attack=0.1, sustain=0.5, release=0.15, volume=0.4),
    "cloak": _s(wave="noise", freq=11000, bandpass=2400, sweep=320, resonance=0.3, tremolo=(0.35, 6),
                echo=(0.11, 0.35), attack=0.3, sustain=0.35, release=0.55, volume=0.6),
    "clash": _s(wave="square", freq=1250, fm=(2.76, 1.4), ring=(1730, 0.7), punch=0.8, sustain=0.02, release=0.6,
                highpass=900, echo=(0.07, 0.3), volume=0.42),
    "bolt": _s(wave="saw", freq=1500, slide=-4200, unison=(3, 25), osc2=(-12, 0.6), drive=0.5, lowpass=4200,
               sweep=500, resonance=0.5, sustain=0.08, release=0.22, punch=0.5, min_freq=90, volume=0.45),
}
for _name, _sound in SOUNDS.items():
    _sound.name = _name


# ------------------------------------------------------------------------------- tunes
_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_freq(note: str) -> float:
    """The pitch of a note like ``"A4"`` (440 Hz), ``"C#5"``, ``"Eb3"`` (octaves 0 to 8)."""
    n = note.strip()
    if len(n) < 2 or n[0].upper() not in _SEMITONES:
        raise HearthValueError(f"not a note: {note!r}", hint="a letter A-G, then # or b, then an octave: C#4")
    semi = _SEMITONES[n[0].upper()]
    rest = n[1:]
    while rest and rest[0] in "#b":
        semi += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    if not rest.isdigit() or not 0 <= int(rest) <= 8:
        raise HearthValueError(f"not a note: {note!r}", hint="the octave is 0 to 8: C#4")
    midi = (int(rest) + 1) * 12 + semi
    return 440.0 * 2 ** ((midi - 69) / 12)


@dataclass
class Tune:
    """A short tune: notes played one after another on an ``instrument`` (a :class:`Sound`).

    ``notes`` is text: notes like ``C4`` or ``F#5``, ``R`` for a rest, ``:2`` after one for two
    beats (``:0.5`` for half a beat), ``+`` between notes played together (``C4+E4+G4``), and
    ``|`` between bars, which is just for reading. A jingle::

        Tune("C5:0.5 E5:0.5 G5:0.5 C6:1.5", tempo=160)
    """
    notes: str
    instrument: Sound = field(default_factory=lambda: Sound(wave="pulse", duty=0.35, attack=0.005, release=0.06,
                                                            volume=0.5))
    tempo: float = 120.0
    legato: float = 0.9
    name: str = field(default="", compare=False)

    def __post_init__(self):
        self.tempo, self.legato = float(self.tempo), float(self.legato)
        if self.tempo <= 0:
            raise HearthValueError("the tempo is beats a minute, above 0", value=self.tempo)
        self.events()                                   # checks the notes now

    def events(self) -> list[tuple[float, float, list[float]]]:
        """``(start_beat, beats, [pitches])`` for each note or chord (rests have no pitches)."""
        out, beat = [], 0.0
        for tok in self.notes.replace("|", " ").split():
            name, _, length = tok.partition(":")
            try:
                beats = float(length) if length else 1.0
            except ValueError:
                raise HearthValueError(f"not a length: {tok!r}", hint="like C4:2 or C4:0.5") from None
            if beats <= 0:
                raise HearthValueError(f"a note lasts more than 0 beats: {tok!r}")
            pitches = [] if name.upper() == "R" else [note_freq(n) for n in name.split("+")]
            out.append((beat, beats, pitches))
            beat += beats
        if beat * 60 / self.tempo > 60:
            raise HearthValueError("a tune lasts a minute at most")
        return out

    @property
    def length(self) -> float:
        """Seconds, start to finish: to the end of the last beat, or of the last note's fade."""
        spb, ins = 60 / self.tempo, self.instrument
        ends = [0.0]
        for start, beats, pitches in self.events():
            ends.append((start + beats) * spb)
            if pitches:
                ends.append(start * spb + max(beats * spb * self.legato, ins.attack) + ins.release)
        return max(ends)

    def render(self, rate: int = RATE) -> array.array:
        spb = 60 / self.tempo
        ins = self.instrument
        parts = []
        for start, beats, pitches in self.events():
            hold = max(0.0, beats * spb * self.legato - ins.attack)
            for f in pitches:
                note = ins.with_(freq=f, sustain=hold, volume=ins.volume / max(1, len(pitches)) ** 0.5)
                parts.append((render(note, rate), start * spb))
        out = mix(parts, rate) if parts else array.array("f")
        n = int(self.length * rate)
        if len(out) < n:                                    # a rest at the end is still time
            out.extend(array.array("f", bytes(4 * (n - len(out)))))
        return out

    def to_data(self) -> dict:
        return {"notes": self.notes, "instrument": self.instrument.to_data(), "tempo": self.tempo,
                "legato": self.legato, "name": self.name}

    @classmethod
    def from_data(cls, data: dict) -> "Tune":
        try:
            return cls(str(data["notes"]), Sound.from_data(data.get("instrument", {})),
                       float(data.get("tempo", 120)), float(data.get("legato", 0.9)), str(data.get("name", "")))
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a tune: {e}", cause=e) from e

    def key(self) -> str:
        return hashlib.sha1(json.dumps(self.to_data(), sort_keys=True).encode()).hexdigest()[:16]


_BELL = Sound(wave="triangle", attack=0.005, release=0.25, volume=0.5)
_LEAD = Sound(wave="pulse", duty=0.35, attack=0.005, release=0.08, volume=0.45)
_LOW = Sound(wave="triangle", attack=0.01, release=0.35, volume=0.5, lowpass=2000)

#: Ready-made tunes, by name (a :class:`Player` plays them by name too).
TUNES: dict[str, "Tune"] = {
    "fanfare": Tune("C5:0.5 E5:0.5 G5:0.5 C6:1.5", _LEAD, tempo=168),
    "victory": Tune("G4:0.5 G4:0.5 G4:0.5 C5:1 | G4+C5+E5:2", _LEAD, tempo=150),
    "defeat": Tune("E4:1 Eb4:1 D4:1 Db4:2", _LOW, tempo=110),
    "level_up": Tune("C5:0.25 E5:0.25 G5:0.25 C6:0.25 E6:0.25 G6:1", _BELL, tempo=200),
    "start": Tune("G4:0.5 C5:0.5 E5:1", _BELL, tempo=180),
}
for _name, _tune in TUNES.items():
    _tune.name = _name


# ------------------------------------------------------------------------------ random
#: The kinds :func:`random_sound` makes, as in sfxr.
RANDOM_KINDS = ("coin", "laser", "explosion", "powerup", "hit", "jump", "blip", "alien", "beam")


def random_sound(kind: str = "coin", seed: int | None = None) -> Sound:
    """A new sound of a ``kind`` from :data:`RANDOM_KINDS`, different each time (or each ``seed``)."""
    if kind not in RANDOM_KINDS:
        raise HearthValueError(f"no kind of sound {kind!r}", hint=", ".join(RANDOM_KINDS))
    r = random.Random(seed)
    u = r.uniform
    if kind == "coin":
        return Sound(wave=r.choice(["square", "pulse", "triangle"]), freq=u(600, 1400), duty=u(0.2, 0.5),
                     jump=(u(0.03, 0.09), r.choice([1.25, 1.335, 1.5, 2.0])), sustain=u(0.05, 0.14),
                     release=u(0.1, 0.3), punch=u(0.2, 0.6), volume=0.45, seed=r.randrange(1000))
    if kind == "laser":
        return Sound(wave=r.choice(["square", "pulse", "saw", "sine"]), freq=u(700, 2400), slide=-u(2000, 9000),
                     duty=u(0.1, 0.5), sustain=u(0.04, 0.12), release=u(0.05, 0.2), volume=0.4,
                     vibrato=(r.choice([0.0, u(0.05, 0.3)]), u(10, 60)), min_freq=u(80, 300))
    if kind == "explosion":
        return Sound(wave="noise", freq=u(200, 1200), slide=-u(100, 1200), sustain=u(0.1, 0.35),
                     release=u(0.3, 0.9), punch=u(0.4, 1.0), volume=0.8, lowpass=u(800, 4000),
                     crush=r.choice([0.0, u(0.1, 0.5)]), seed=r.randrange(1000))
    if kind == "powerup":
        return Sound(wave=r.choice(["square", "triangle", "pulse"]), freq=u(200, 600), slide=u(300, 1600),
                     duty=u(0.2, 0.5), vibrato=(r.choice([0.0, u(0.02, 0.1)]), u(8, 20)), sustain=u(0.2, 0.4),
                     release=u(0.1, 0.3), volume=0.45,
                     jump=(u(0.1, 0.2), 1.5) if r.random() < 0.4 else None)
    if kind == "hit":
        return Sound(wave=r.choice(["noise", "square", "saw"]), freq=u(200, 2500), slide=-u(1000, 8000),
                     sustain=u(0.02, 0.08), release=u(0.05, 0.2), punch=u(0.3, 0.9), volume=0.55,
                     lowpass=r.choice([0.0, u(1500, 6000)]), seed=r.randrange(1000))
    if kind == "alien":
        return Sound(wave=r.choice(["sine", "triangle"]), freq=u(150, 700),
                     fm=(r.choice([0.5, 1.5, 2.5, 3.5]), u(0.4, 1.6)),
                     vibrato=(u(0.05, 0.25), u(4, 14)), tremolo=(u(0.2, 0.6), u(5, 16)),
                     ring=(u(20, 120), u(0.3, 0.8)) if r.random() < 0.5 else (0.0, 0.0), attack=u(0.02, 0.1),
                     sustain=u(0.2, 0.6), release=u(0.15, 0.4), volume=0.45)
    if kind == "beam":
        return Sound(wave=r.choice(["pulse", "saw", "square"]), freq=u(120, 400), slide=u(200, 900), duty=u(0.1, 0.4),
                     duty_slide=u(0.5, 1.5), chord=r.choice([(), (0, 7), (0, 7, 12), (0, 12)]),
                     tremolo=(u(0.3, 0.7), u(10, 24)), attack=u(0.1, 0.3), sustain=u(0.4, 0.8), release=u(0.2, 0.5),
                     volume=0.38, lowpass=u(2000, 4000))
    if kind == "jump":
        return Sound(wave=r.choice(["square", "pulse"]), freq=u(200, 500), slide=u(800, 2400), duty=u(0.2, 0.5),
                     sustain=u(0.06, 0.14), release=u(0.05, 0.15), volume=0.4)
    return Sound(wave=r.choice(["square", "pulse", "sine"]), freq=u(400, 1600), duty=u(0.2, 0.5),
                 sustain=u(0.02, 0.06), release=u(0.02, 0.06), volume=0.4)


def mutate(s: Sound, amount: float = 0.1, seed: int | None = None) -> Sound:
    """A sound a little like ``s``: each number nudged by up to ``amount`` of itself."""
    r = random.Random(seed)

    def nudge(v: float, lo: float = 0.0, hi: float | None = None) -> float:
        v = v * (1 + r.uniform(-amount, amount)) + r.uniform(-amount, amount) * (0.01 if abs(v) < 0.05 else 0)
        v = max(lo, v)
        return v if hi is None else min(hi, v)
    return s.with_(freq=nudge(s.freq, 20, 8000), slide=s.slide * (1 + r.uniform(-amount, amount)),
                   attack=nudge(s.attack), sustain=nudge(s.sustain), release=nudge(s.release),
                   punch=nudge(s.punch, 0, 1), duty=nudge(s.duty, 0.05, 0.95),
                   lowpass=nudge(s.lowpass) if s.lowpass else 0.0, highpass=nudge(s.highpass) if s.highpass else 0.0)


# ------------------------------------------------------------------------------- playing
def pan_for(x: float, width: float) -> float:
    """The pan (-1 left to 1 right) for something at ``x`` across a ``width``: on the screen, or
    in the camera's view."""
    if width <= 0:
        return 0.0
    return max(-1.0, min(1.0, 2 * x / width - 1))


def hear(at: "tuple[float, float]", listener: "tuple[float, float]" = (0.0, 0.0),
         reach: float = 30.0) -> tuple[float, float]:
    """How something at ``at`` sounds from ``listener``: ``(share of its volume, pan)``. The
    share falls from 1 beside the listener to 0 at ``reach``, faster close by than far off, and
    the pan leans to the side it's on (fully over at half the reach)."""
    dx, dy = at[0] - listener[0], at[1] - listener[1]
    d = math.hypot(dx, dy)
    if reach <= 0 or d >= reach:
        return 0.0, 0.0
    return (1 - d / reach) ** 2, max(-1.0, min(1.0, dx / (reach / 2)))


def walls_between(a: "tuple[float, float]", b: "tuple[float, float]", solid: "Callable[[int, int], bool]") -> int:
    """How many solid cells lie on the straight line from ``a`` to ``b`` (not counting either
    end): ``solid(x, y)`` says which are."""
    x0, y0, x1, y1 = int(round(a[0])), int(round(a[1])), int(round(b[0])), int(round(b[1]))
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
    err, count = dx + dy, 0
    x, y = x0, y0
    while (x, y) != (x1, y1):
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
        if (x, y) != (x1, y1) and solid(x, y):
            count += 1
    return count


def muffled(samples: Sequence[float], cutoff: float = 800.0, rate: int = RATE) -> array.array:
    """``samples`` with what's above ``cutoff`` Hz cut away, twice over, as a wall or a door
    does to a sound behind it."""
    a = _one_pole(cutoff, rate)
    out = array.array("f", samples)
    lo1 = lo2 = 0.0
    for i, v in enumerate(out):
        lo1 += a * (v - lo1)
        lo2 += a * (lo1 - lo2)
        out[i] = lo2
    return out


#: Places and their reverb, ``(size, wet)``: how big the space sounds (0 to 1) and how much of
#: the reverb is heard. ``"outside"`` has none.
ROOMS = {"cell": (0.15, 0.25), "room": (0.3, 0.2), "hall": (0.65, 0.3), "church": (0.85, 0.35),
         "cave": (0.95, 0.4), "outside": (0.0, 0.0)}


def room_shape(room: "str | tuple[float, float] | None") -> tuple[float, float]:
    """``(size, wet)`` for a name in :data:`ROOMS`, a pair, or none."""
    if not room:
        return 0.0, 0.0
    if isinstance(room, str):
        if room not in ROOMS:
            raise HearthValueError(f"there's no room called {room!r} (there's {', '.join(ROOMS)})")
        return ROOMS[room]
    size, wet = float(room[0]), float(room[1])
    if not (0 <= size <= 1 and 0 <= wet <= 1):
        raise HearthValueError("a room's size and wet are 0 to 1", value=room)
    return size, wet


def reverb(samples: Sequence[float], size: float = 0.5, wet: float = 0.3, rate: int = RATE) -> array.array:
    """``samples`` in a room: four echoing combs and two blurring all-passes (a small Schroeder
    reverb). ``size`` 0 to 1 is how big it sounds and how long it rings, ``wet`` how much is
    heard; the result is longer by the ring (up to 3 seconds)."""
    if wet <= 0:
        return array.array("f", samples)
    scale = rate / 44100 * (0.5 + size)
    combs = [max(1, int(d * scale)) for d in (1116, 1188, 1277, 1356)]
    feedback, damp = 0.7 + 0.27 * size, 0.25
    passes = [max(1, int(d * scale)) for d in (556, 441)]
    tail = int(min(3.0, 0.3 + 2.5 * size) * rate)
    n = len(samples) + tail
    lines = [array.array("f", bytes(4 * d)) for d in combs]
    lows = [0.0] * 4
    heads = [0] * 4
    alines = [array.array("f", bytes(4 * d)) for d in passes]
    aheads = [0, 0]
    out = array.array("f", bytes(4 * n))
    dry, gain = 1 - wet * 0.5, wet * 0.25
    for i in range(n):
        x = samples[i] if i < len(samples) else 0.0
        acc = 0.0
        for k in range(4):
            line, h = lines[k], heads[k]
            y = line[h]
            lows[k] = y * (1 - damp) + lows[k] * damp
            line[h] = x + lows[k] * feedback
            heads[k] = h + 1 if h + 1 < combs[k] else 0
            acc += y
        for k in range(2):
            line, h = alines[k], aheads[k]
            b = line[h]
            y = b - acc * 0.5
            line[h] = acc + b * 0.5
            aheads[k] = h + 1 if h + 1 < passes[k] else 0
            acc = y
        out[i] = max(-1.0, min(1.0, x * dry + acc * gain))
    return out


def read_wav(path: "str | Path") -> tuple[array.array, int, int]:
    """A WAV file's samples (floats, channels interleaved), its rate and how many channels.
    8- and 16-bit PCM.

    :raises StorageError: it can't be read
    :raises CorruptSaveError: it isn't a WAV this can read
    """
    path = Path(path)
    try:
        with wavemod.open(str(path), "rb") as w:
            ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except OSError as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    except (wavemod.Error, EOFError) as e:
        raise CorruptSaveError(f"{path.name} isn't a WAV file this can read", cause=e, path=str(path)) from e
    if width == 2:
        pcm = array.array("h", raw)
        if sys.byteorder == "big":                      # pragma: no cover
            pcm.byteswap()
        return array.array("f", (v / 32768 for v in pcm)), rate, ch
    if width == 1:
        return array.array("f", ((v - 128) / 128 for v in raw)), rate, ch
    raise CorruptSaveError(f"{path.name} is {width * 8}-bit; 8 and 16 are what can be changed", path=str(path))


def sound_on() -> bool:
    """False when ``HEARTHGLYPH_SOUND`` is ``0``/``off``/``no`` (or the tests are running)."""
    v = os.environ.get("HEARTHGLYPH_SOUND", "").strip().lower()
    if v in ("0", "off", "no", "false"):
        return False
    return "PYTEST_CURRENT_TEST" not in os.environ or v in ("1", "on", "yes", "true")


def find_player() -> list[str] | str | None:
    """How this system plays a WAV file: a command (``["afplay"]``), ``"winsound"``, or None."""
    if sys.platform == "win32":
        return "winsound"
    candidates = [["afplay"]] if sys.platform == "darwin" else [["paplay"], ["pw-play"], ["aplay", "-q"],
                                                                ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]]
    for cmd in candidates:
        if shutil.which(cmd[0]):
            return cmd
    return None


class Player:
    """Plays sounds without waiting for them.

    :param volume: 0 to 1, for everything it plays (a game's setting: ``settings.volume("effects")``)
    :param voices: the most playing at once (the oldest stops for a new one)
    :param command: how to play a WAV (found by :func:`find_player` unless given); a function
        ``fn(path)`` works too, which is how tests listen in
    :param enabled: False for silence (``HEARTHGLYPH_SOUND=0`` also turns it off)
    :param clock: the time in seconds (``time.monotonic`` unless given; tests give their own)
    :param seed: for :meth:`play`'s ``vary`` (random unless given)

    Sounds go through **buses**, ``"effects"`` unless ``play(bus=...)`` says otherwise: each
    has a volume (:meth:`set_bus`), can be **ducked** for a while (:meth:`duck`), or ducked
    whenever another bus plays (:meth:`duck_under`). :meth:`limit` keeps a sound from piling up
    (footsteps, a machine gun), and ``priority`` decides what stops when the voices are full.
    A sound's volume is settled as it starts: a duck or a bus change is heard on the sounds
    started after it (and by :class:`~hearthglyph.term.music.Music` that follows this player).
    """

    def __init__(self, volume: float = 1.0, voices: int = 6, command: "list[str] | str | Callable | None" = None,
                 enabled: bool | None = None, folder: "str | Path | None" = None,
                 clock: "Callable[[], float] | None" = None, seed: int | None = None):
        import time as _time
        self.clock = clock or _time.monotonic
        self.rng = random.Random(seed)
        self.buses: dict[str, float] = {"effects": 1.0, "ui": 1.0, "voice": 1.0, "music": 1.0, "ambience": 1.0}
        #: Where the sounds are: a name in :data:`ROOMS` or ``(size, wet)``, its reverb on every
        #: effect (``None``: none). ``play(room=...)`` overrides it for one sound.
        self.place: "str | tuple[float, float] | None" = None
        #: True for mono: every sound in the middle, for one ear or one speaker.
        self.mono = False
        #: A :class:`~hearthglyph.term.soundview.Captions` that each sound played is captioned in
        #: (even where there's no sound to hear), or None.
        self.captions: Any = None
        self._ducks: dict[str, tuple[float, float, float]] = {}      # bus: (by, from, until)
        self._duck_rules: dict[str, tuple[tuple[str, ...], float]] = {}
        self._limits: dict[str, tuple[int, float]] = {}
        self._live: dict[str, list[tuple[float, float]]] = {}         # name: [(started, ends)]
        self._priority: list[int] = []                                # beside self.playing
        self.volume = float(volume)
        self.voices = max(1, int(voices))
        self.enabled = sound_on() if enabled is None else enabled
        self._command, self._looked = command, command is not None
        self.folder = Path(folder) if folder else Path(tempfile.gettempdir()) / "hearthglyph-sounds"
        self.library: dict[str, "Sound | Tune"] = {**SOUNDS, **TUNES}
        self.playing: list[Any] = []
        self.played: list[str] = []                 # names (or keys) of what was asked for, newest last
        self.errors = 0
        self._files: dict[str, Path] = {}

    @property
    def command(self) -> "list[str] | str | Callable | None":
        """How it plays a WAV (looked for the first time it's needed)."""
        if not self._looked:
            self._command, self._looked = find_player(), True
        return self._command

    @property
    def available(self) -> bool:
        """Whether it can make a sound at all here."""
        return bool(self.enabled and self.command)

    def add(self, name: str, sound: "Sound | Tune") -> None:
        """Make ``sound`` (or a :class:`Tune`) playable by ``name`` (replacing one already called that)."""
        sound.name = name
        self.library[name] = sound

    def _cached(self, key: str, make: Callable[[], bytes]) -> Path:
        path = self._files.get(key)
        if path is None or not path.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{key}.wav"
            if not path.exists():
                tmp = self.folder / f"{key}.{os.getpid()}-{threading.get_ident()}.tmp"    # (two may make it at once)
                tmp.write_bytes(make())
                try:
                    os.replace(tmp, path)
                except OSError:                       # Windows, when the other's is already playing: as good
                    tmp.unlink(missing_ok=True)
                    if not path.exists():
                        raise
            self._files[key] = path
        return path

    @staticmethod
    def _levels(volume: float, pan: float | None) -> tuple[float, float | None, str]:
        vol = round(max(0.0, min(1.0, volume)), 2)
        p = None if pan is None else round(max(-1.0, min(1.0, pan)), 1)
        return vol, p, f"{int(vol * 100)}" + ("" if p is None else f"p{int(p * 10):+d}")

    def file(self, sound: "Sound | Tune", volume: float = 1.0, pan: float | None = None, pitch: float = 0.0,
             fade_in: float = 0.0, fade_out: float = 0.0, muffle: float = 0.0,
             room: "str | tuple[float, float] | None" = None) -> Path:
        """The WAV file for ``sound`` (or a :class:`Tune`) at ``volume`` and ``pan``, ``pitch``
        semitones up or down (faster and higher, or slower and lower, as a tape would), with
        fades at either end, muffled above ``muffle`` Hz (as through a wall) and with a room's
        reverb (made once, kept)."""
        vol, p, tag = self._levels(volume, pan)
        pitch = round(pitch * 4) / 4
        size, wet = room_shape(room)
        muffle = round(muffle, -1)
        if pitch or fade_in or fade_out:
            tag += f"t{pitch:+g}i{fade_in:g}o{fade_out:g}"
        if muffle:
            tag += f"m{muffle:g}"
        if wet:
            tag += f"r{size:g},{wet:g}"

        def make() -> bytes:
            samples = sound.render()
            if pitch:
                samples = repitch(samples, pitch)
            if muffle:
                samples = muffled(samples, muffle)
            if wet:
                samples = reverb(samples, size, wet)
            return wav(faded(samples, fade_in, fade_out), volume=vol, pan=p)
        return self._cached(f"{sound.key()}-{tag}", make)

    # ------------------------------------------------------------------ the mix
    def set_bus(self, bus: str, volume: float) -> None:
        """How loud a bus is, 0 to 1 (a new bus is made by naming it)."""
        self.buses[bus] = max(0.0, min(1.0, float(volume)))

    def duck(self, bus: str, by: float = 0.5, seconds: float = 1.0) -> None:
        """Turn a bus down to ``by`` of itself for ``seconds`` (a deeper duck already on wins)."""
        now = self.clock()
        by = max(0.0, min(1.0, float(by)))
        old = self._ducks.get(bus)
        if old and now < old[2]:
            by, until = min(by, old[0]), max(now + seconds, old[2])
        else:
            until = now + seconds
        self._ducks[bus] = (by, now, until)

    def duck_under(self, bus: str, under: "str | Sequence[str]" = "music", by: float = 0.5) -> None:
        """Whenever something plays on ``bus``, duck ``under`` (a bus or several) to ``by`` for as
        long as it lasts: ``player.duck_under("voice", ("music", "effects"))`` so speech is
        heard. ``by=1`` stops it."""
        under = (under,) if isinstance(under, str) else tuple(under)
        if by >= 1:
            self._duck_rules.pop(bus, None)
        else:
            self._duck_rules[bus] = (under, float(by))

    def level(self, bus: str = "effects") -> float:
        """A bus's share now: its volume, ducked if a duck is on."""
        share = self.buses.get(bus, 1.0)
        d = self._ducks.get(bus)
        if d and self.clock() < d[2]:
            share *= d[0]
        return share

    def limit(self, name: str, voices: int = 1, gap: float = 0.0) -> None:
        """At most ``voices`` of the sound called ``name`` at once, and at least ``gap`` seconds
        between starts; more are skipped. ``voices=0`` takes the limit off."""
        if voices <= 0:
            self._limits.pop(name, None)
        else:
            self._limits[name] = (int(voices), float(gap))

    def _allowed(self, name: str, length: float) -> bool:
        rule = self._limits.get(name)
        now = self.clock()
        live = [(s, e) for s, e in self._live.get(name, []) if e > now]
        if rule:
            voices, gap = rule
            if len(live) >= voices or (live and now - max(s for s, _ in live) < gap):
                self._live[name] = live
                return False
        live.append((now, now + length))
        self._live[name] = live
        return True

    def prepare(self, *sounds: "Sound | Tune | str", volume: float = 1.0, bus: str = "effects") -> int:
        """Make these sounds' files now, so that playing one for the first time doesn't hold anything
        up (a long tune takes a tenth of a second to make). Returns how many are ready. It can run on
        another thread: ``app.run_in_thread(player.prepare, "explosion", "victory")``."""
        vol = self.volume * volume * self.level(bus)
        ready = 0
        if self.available and vol > 0:
            for sound in sounds:
                found = self.library.get(sound) if isinstance(sound, str) else sound
                if found is not None:
                    try:
                        self.file(found, vol, room=self.place)
                        ready += 1
                    except OSError:
                        self.errors += 1
        return ready

    def play(self, sound: "Sound | Tune | str", volume: float = 1.0, pan: float | None = None, *,
             bus: str = "effects", priority: int = 0, pitch: float = 0.0, vary: float = 0.0,
             fade_in: float = 0.0, fade_out: float = 0.0, muffle: float = 0.0,
             room: "str | tuple[float, float] | None | bool" = True) -> bool:
        """Start a sound or a :class:`Tune` (or one from the library by name) and return at
        once, ``pan`` -1 (left) to 1 (right) if given (:func:`pan_for` works it out from a
        position). False if nothing played: sound off, no player here, a name it doesn't know,
        the volume at 0, or a :meth:`limit` reached.

        :param bus: which bus it goes through (its volume and ducks apply)
        :param priority: when every voice is busy, the lowest priority stops for it (the oldest
            of those); a sound lower than all that's playing doesn't start
        :param pitch: semitones up (or down), faster and higher like a tape
        :param vary: up to this many semitones up or down at random, in quarter steps, so a
            sound heard often isn't the same every time (each step is made once and kept)
        :param fade_in: seconds to fade in from silence
        :param fade_out: seconds to fade away at the end
        :param muffle: cut the sound above this many Hz, as heard through a wall (0: not)
        :param room: a room's reverb, a name in :data:`ROOMS` or ``(size, wet)``; ``True`` (the
            default) is :attr:`place`, ``None`` or ``False`` none
        """
        if isinstance(sound, str):
            found = self.library.get(sound)
            self.played.append(sound)
            if found is None:
                return False
            sound = found
        else:
            self.played.append(sound.name or sound.key())
        side, pan = pan, (None if self.mono else pan)          # captions still say which side
        vol = self.volume * volume * self.level(bus)
        if self.captions is not None and vol > 0:
            self.captions.heard(sound.name or "", side, getattr(sound, "text", None))
        if not self.available or vol <= 0:
            return False
        if vary:
            pitch += self.rng.randint(-int(vary * 4), int(vary * 4)) / 4
        length = sound.length / 2 ** (round(pitch * 4) / 48)
        if not self._allowed(sound.name or sound.key(), length):
            return False
        place = self.place if room is True else (room or None)
        try:
            started = self._start(self.file(sound, vol, pan, pitch, fade_in, fade_out, muffle, place), priority)
        except OSError:
            self.errors += 1
            return False
        if started and bus in self._duck_rules:
            under, by = self._duck_rules[bus]
            for other in under:
                self.duck(other, by, length)
        return started

    def play_at(self, sound: "Sound | Tune | str", at: "tuple[float, float]",
                listener: "tuple[float, float]" = (0.0, 0.0), reach: float = 30.0, walls: int = 0,
                solid: "Callable[[int, int], bool] | None" = None, volume: float = 1.0, **kw: Any) -> bool:
        """Play a sound from a place in the world, heard from ``listener``: quieter with distance
        (silent past ``reach``), panned to its side, and through each wall between them half as
        loud and more muffled. ``solid(x, y)`` (True for a wall) counts the walls on the line
        between them for you; else give ``walls``. The rest is as :meth:`play`. False if it's too
        far to hear."""
        share, pan = hear(at, listener, reach)
        if solid is not None:
            walls = walls_between(at, listener, solid)
        if walls:
            share *= 0.5 ** walls
            kw.setdefault("muffle", 1600.0 / 2 ** (min(walls, 4) - 1))
        if share < 0.02:
            return False
        return self.play(sound, volume * share, pan, **kw)

    def play_file(self, path: "str | Path", volume: float = 1.0, pan: float | None = None, *,
                  bus: str = "effects", priority: int = 0) -> bool:
        """Play an audio file of your own (anything the system's player can: WAV, and on macOS
        also AIFF, MP3, M4A...). The volume and pan are applied to 8- and 16-bit WAV files; other
        files play as they are.

        :raises StorageError: there's no such file
        """
        path = Path(path)
        if not path.is_file():
            raise StorageError(f"there's no sound file {path.name}", path=str(path))
        self.played.append(path.name)
        if self.mono:
            pan = None
        vol = self.volume * volume * self.level(bus)
        if not self.available or vol <= 0:
            return False
        try:
            target = path
            if path.suffix.lower() == ".wav" and (vol != 1 or pan is not None):
                v, p, tag = self._levels(vol, pan)
                st = path.stat()
                key = hashlib.sha1(f"{path.resolve()}:{st.st_mtime_ns}:{st.st_size}".encode()).hexdigest()[:16]

                def make() -> bytes:
                    samples, rate, ch = read_wav(path)
                    if ch == 2:                                     # to mono, then panned again
                        samples = array.array("f", ((samples[i] + samples[i + 1]) / 2
                                                    for i in range(0, len(samples) - 1, 2)))
                    elif ch != 1:
                        raise CorruptSaveError(f"{path.name} has {ch} channels")
                    return wav(samples, rate, volume=v, pan=p)
                target = self._cached(f"{key}-{tag}", make)
            return self._start(target, priority)
        except (OSError, CorruptSaveError):
            self.errors += 1
            return False

    def _start(self, path: Path, priority: int = 0) -> bool:
        cmd = self.command
        if callable(cmd):
            cmd(path)
            return True
        if cmd == "winsound":                           # pragma: no cover - Windows only
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        if len(self._priority) != len(self.playing):
            self._priority = [0] * len(self.playing)
        kept = [(p, pr) for p, pr in zip(self.playing, self._priority) if p.poll() is None]
        while len(kept) >= self.voices:
            low = min(pr for _, pr in kept)
            if priority < low:
                self.playing, self._priority = [p for p, _ in kept], [pr for _, pr in kept]
                return False                        # everything playing matters more
            i = next(i for i, (_, pr) in enumerate(kept) if pr == low)
            kept.pop(i)[0].terminate()
        kept.append((subprocess.Popen([*cmd, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL), priority))
        self.playing, self._priority = [p for p, _ in kept], [pr for _, pr in kept]
        return True

    def stop(self) -> None:
        """Stop everything playing."""
        for p in self.playing:
            if p.poll() is None:
                p.terminate()
        self.playing, self._priority, self._live = [], [], {}
        if self.command == "winsound":                  # pragma: no cover - Windows only
            import winsound
            winsound.PlaySound(None, 0)


# ----------------------------------------------------------------------------- the UI's
_ui: "Callable[[], Player | None] | None" = None


def set_ui_sounds(source: "Player | Callable[[], Player | None] | None") -> None:
    """Let menus and the like make small sounds (a blip as the highlight moves, a click when
    something's chosen) through ``source``: a :class:`Player`, or a function giving one (so a
    changed volume is heard at once). None turns them off. Games turn them on; tools leave them
    off."""
    global _ui
    if source is None or callable(source) and not isinstance(source, Player):
        _ui = source
    else:
        _ui = lambda: source            # noqa: E731


def ui_sound(name: str) -> bool:
    """Play one of the UI's sounds, if :func:`set_ui_sounds` turned them on."""
    if _ui is None:
        return False
    player = _ui()
    return bool(player is not None and player.play(name, 0.5))
