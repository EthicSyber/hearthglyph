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
import wave as wavemod
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthValueError

__all__ = ["Sound", "Player", "SOUNDS", "WAVES", "render", "wav", "mix", "find_player", "sound_on"]

WAVES = ("sine", "square", "triangle", "saw", "noise", "pulse")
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
    name: str = field(default="", compare=False)

    def __post_init__(self):
        if self.wave not in WAVES:
            raise HearthValueError(f"unknown wave {self.wave!r}", hint=", ".join(WAVES), value=self.wave)
        for k in ("attack", "sustain", "release"):
            if getattr(self, k) < 0:
                raise HearthValueError(f"{k} can't be negative", value=getattr(self, k))
        if self.freq <= 0:
            raise HearthValueError("the pitch must be above 0 Hz", value=self.freq)
        if not 0 <= self.volume <= 1:
            raise HearthValueError("volume is 0 to 1", value=self.volume)
        if self.length > 10:
            raise HearthValueError("a sound effect lasts 10 seconds at most", value=self.length)
        if self.jump is not None:
            self.jump = (float(self.jump[0]), float(self.jump[1]))
        self.vibrato = (float(self.vibrato[0]), float(self.vibrato[1]))

    @property
    def length(self) -> float:
        """Seconds, start to finish."""
        return self.attack + self.sustain + self.release

    def to_data(self) -> dict:
        d = asdict(self)
        d["vibrato"] = list(self.vibrato)
        d["jump"] = list(self.jump) if self.jump else None
        return d

    @classmethod
    def from_data(cls, data: dict) -> "Sound":
        """:raises CorruptSaveError: it isn't a sound"""
        known = {f.name for f in fields(cls)}
        try:
            return cls(**{k: (tuple(v) if k in ("jump", "vibrato") and v is not None else v)
                          for k, v in dict(data).items() if k in known})
        except (TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not a sound: {e}", cause=e) from e

    def key(self) -> str:
        """A short name for exactly this sound (for caching)."""
        return hashlib.sha1(json.dumps(self.to_data(), sort_keys=True).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------- synth
def render(s: Sound, rate: int = RATE) -> array.array:
    """The sound's samples, floats from -1 to 1."""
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


def wav(samples: Sequence[float], rate: int = RATE, volume: float = 1.0) -> bytes:
    """A WAV file (16-bit, mono) of ``samples``, at ``volume``."""
    pcm = array.array("h", (int(max(-1.0, min(1.0, v * volume)) * 32767) for v in samples))
    if sys.byteorder == "big":                          # pragma: no cover - WAV is little-endian
        pcm.byteswap()
    buf = io.BytesIO()
    with wavemod.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


# ------------------------------------------------------------------------------- library
def _s(**kw: Any) -> Sound:
    return Sound(**kw)


#: Ready-made sounds, by name. The ability effects' sound cues use these names.
SOUNDS: dict[str, Sound] = {
    "blip": _s(wave="square", freq=880, sustain=0.03, release=0.04, volume=0.4),
    "select": _s(wave="square", freq=660, jump=(0.04, 1.5), sustain=0.06, release=0.05, volume=0.4),
    "coin": _s(wave="square", freq=988, jump=(0.06, 1.335), sustain=0.12, release=0.18, punch=0.4, volume=0.45),
    "jump": _s(wave="square", freq=300, slide=1600, sustain=0.1, release=0.08, duty=0.3, volume=0.4),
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
}
for _name, _sound in SOUNDS.items():
    _sound.name = _name


# ------------------------------------------------------------------------------- playing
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
    """

    def __init__(self, volume: float = 1.0, voices: int = 6, command: "list[str] | str | Callable | None" = None,
                 enabled: bool | None = None, folder: "str | Path | None" = None):
        self.volume = float(volume)
        self.voices = max(1, int(voices))
        self.enabled = sound_on() if enabled is None else enabled
        self._command, self._looked = command, command is not None
        self.folder = Path(folder) if folder else Path(tempfile.gettempdir()) / "hearthglyph-sounds"
        self.library: dict[str, Sound] = dict(SOUNDS)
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

    def add(self, name: str, sound: Sound) -> None:
        """Make ``sound`` playable by ``name`` (replacing one already called that)."""
        sound.name = name
        self.library[name] = sound

    def file(self, sound: Sound, volume: float = 1.0) -> Path:
        """The WAV file for ``sound`` at ``volume`` (made once, kept)."""
        vol = round(max(0.0, min(1.0, volume)), 2)
        key = f"{sound.key()}-{int(vol * 100)}"
        path = self._files.get(key)
        if path is None or not path.exists():
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{key}.wav"
            if not path.exists():
                tmp = path.with_suffix(".tmp")
                tmp.write_bytes(wav(render(sound), volume=vol))
                os.replace(tmp, path)
            self._files[key] = path
        return path

    def play(self, sound: "Sound | str", volume: float = 1.0) -> bool:
        """Start a sound (by name from the library, or a :class:`Sound`) and return at once.
        False if nothing played: sound off, no player here, a name it doesn't know, or the
        volume at 0."""
        if isinstance(sound, str):
            found = self.library.get(sound)
            self.played.append(sound)
            if found is None:
                return False
            sound = found
        else:
            self.played.append(sound.name or sound.key())
        vol = self.volume * volume
        if not self.available or vol <= 0:
            return False
        try:
            path = self.file(sound, vol)
            return self._start(path)
        except OSError:
            self.errors += 1
            return False

    def _start(self, path: Path) -> bool:
        cmd = self.command
        if callable(cmd):
            cmd(path)
            return True
        if cmd == "winsound":                           # pragma: no cover - Windows only
            import winsound
            winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        self.playing = [p for p in self.playing if p.poll() is None]
        while len(self.playing) >= self.voices:
            old = self.playing.pop(0)
            old.terminate()
        self.playing.append(subprocess.Popen([*cmd, str(path)], stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        return True

    def stop(self) -> None:
        """Stop everything playing."""
        for p in self.playing:
            if p.poll() is None:
                p.terminate()
        self.playing = []
        if self.command == "winsound":                  # pragma: no cover - Windows only
            import winsound
            winsound.PlaySound(None, 0)
