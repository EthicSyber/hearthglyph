"""Sound you can see: a waveform, a spectrum and a level meter to draw, and captions that say what
was heard and from which side, for players who can't hear it.

    draw_wave(surface, sound.render())                     # the shape of a sound
    draw_spectrum(surface, spectrum(samples, bands=24))    # how much of each pitch, low to high
    meter = level(samples, at=0.5)                         # how loud, half a second in (0 to 1)

    captions = Captions()
    player.captions = captions                             # each sound played adds its caption
    captions.attach(app)                                   # drawn over every scene

A :class:`~hearthglyph.term.music.Music` keeps time for things that move with it: ``beat()``,
``bar()``, ``pulse()`` (1 on each beat, falling away) and ``new_beats()``; and ``level()`` and
``spectrum()`` for where it is in the song.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any, Sequence

from .sound import RATE

__all__ = ["peaks", "draw_wave", "spectrum", "draw_spectrum", "level", "Captions", "CAPTIONS"]

_BLOCKS = " ▁▂▃▄▅▆▇█"


def peaks(samples: Sequence[float], columns: int) -> list[tuple[float, float]]:
    """``(lowest, highest)`` of the samples in each of ``columns`` equal stretches."""
    if columns <= 0 or not samples:
        return []
    n = len(samples)
    out = []
    for c in range(columns):
        a, b = c * n // columns, max(c * n // columns + 1, (c + 1) * n // columns)
        chunk = samples[a:b]
        out.append((min(chunk), max(chunk)) if chunk else (0.0, 0.0))
    return out


def draw_wave(s: Any, samples: Sequence[float], style: str = "#ffd27a", at: float | None = None,
              mark: str = "#f0e0c0") -> None:
    """Draw the waveform over the whole of surface ``s``: its highs above the middle line and its
    lows below, in eighth blocks; ``at`` (0 to 1) puts a play head there."""
    w, h = s.width, s.height
    if w <= 0 or h <= 0:
        return
    mid = h / 2
    for x, (lo, hi) in enumerate(peaks(samples, w)):
        top, bottom = mid - max(0.0, hi) * mid, mid - min(0.0, lo) * mid
        for y in range(h):
            cover = max(0.0, min(y + 1, bottom) - max(y, top))
            if cover >= 0.999:
                s.text(x, y, "█", style)
            elif cover > 0.06:
                s.text(x, y, _BLOCKS[max(1, round(cover * 8))] if top <= y + 0.5 else "▀", style)
    if at is not None:
        x = max(0, min(w - 1, int(at * w)))
        for y in range(h):
            s.text(x, y, "│", mark)


def spectrum(samples: Sequence[float], bands: int = 16, start: int = 0, size: int = 1024, rate: int = RATE,
             low: float = 60.0, high: float = 8000.0) -> list[float]:
    """How strong each band of pitches is, 0 to 1, in ``size`` samples from ``start``: ``bands``
    bands from ``low`` to ``high`` Hz, spaced as the ear hears them (each a step up the scale),
    on a decibel scale where 0 is 60 dB down and 1 full strength."""
    if bands <= 0:
        return []
    size = 1 << max(6, (max(64, size) - 1).bit_length())                 # a power of two
    window = list(samples[max(0, start):max(0, start) + size])
    window += [0.0] * (size - len(window))
    data = [complex(v * (0.5 - 0.5 * math.cos(math.tau * i / (size - 1))), 0) for i, v in enumerate(window)]
    mags = [abs(c) / (size / 4) for c in _fft(data)[:size // 2]]
    hz = rate / size
    out = []
    for b in range(bands):                           # each band: its loudest bin
        f0, f1 = low * (high / low) ** (b / bands), low * (high / low) ** ((b + 1) / bands)
        i0, i1 = int(f0 / hz), max(int(f0 / hz) + 1, int(math.ceil(f1 / hz)))
        amp = max(mags[i0:min(i1, len(mags))] or [0.0])
        db = 20 * math.log10(max(amp, 1e-6))
        out.append(max(0.0, min(1.0, (db + 60) / 60)))
    return out


def _fft(data: list[complex]) -> list[complex]:
    """The discrete Fourier transform of ``data`` (its length a power of two)."""
    n = len(data)
    j = 0
    a = list(data)
    for i in range(1, n):                            # bit-reversed order
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    size = 2
    while size <= n:
        step = complex(math.cos(-math.tau / size), math.sin(-math.tau / size))
        half = size // 2
        for start in range(0, n, size):
            w = 1 + 0j
            for k in range(start, start + half):
                t = w * a[k + half]
                a[k + half] = a[k] - t
                a[k] = a[k] + t
                w *= step
        size *= 2
    return a


def draw_spectrum(s: Any, levels: Sequence[float], style: str = "#6ad0ff", peak: str = "#ffd27a") -> None:
    """Draw ``levels`` (0 to 1, low pitches first) as bars across surface ``s``, rising from the
    bottom in eighth blocks; each bar's top in ``peak``."""
    w, h = s.width, s.height
    if w <= 0 or h <= 0 or not levels:
        return
    for x in range(w):
        v = levels[min(len(levels) - 1, x * len(levels) // w)]
        tall = v * h
        for y in range(h):
            fill = max(0.0, min(1.0, tall - (h - 1 - y)))
            if fill <= 0:
                continue
            top = fill < 1 or tall - (h - 1 - y) < 1.5
            s.text(x, y, "█" if fill >= 1 else _BLOCKS[max(1, round(fill * 8))], peak if top else style)


def level(samples: Sequence[float], at: float = 0.0, window: float = 0.05, rate: int = RATE) -> float:
    """How loud the samples are around ``at`` seconds (0 to 1, the loudest in ``window`` seconds)."""
    i = int(at * rate)
    half = max(1, int(window * rate / 2))
    chunk = samples[max(0, i - half):i + half]
    return max((abs(v) for v in chunk), default=0.0)


#: What the ready-made sounds are captioned as (others by their name).
CAPTIONS = {
    "blip": "blip", "select": "click", "coin": "coin", "jump": "jump", "hit": "hit", "hurt": "ouch",
    "explosion": "explosion", "laser": "laser", "powerup": "power-up", "charge": "charging up",
    "cast": "spell", "whoosh": "whoosh", "chime": "chime", "zap": "zap", "thud": "thud", "splash": "splash",
    "hum": "hum", "hiss": "hiss", "card": "card", "step": "footsteps", "bump": "bump", "alien": "alien voice",
    "beam": "beaming up", "plasma": "plasma hum", "phase_out": "phasing out", "phase_in": "phasing in",
    "cloak": "cloak hiss", "clash": "swords clash", "bolt": "laser bolt", "speech": "speech",
}


class Captions:
    """Short captions for the sounds heard, each for a few seconds, with an arrow for the side it
    came from (◀ left, ▶ right); the same sound again soon counts up (``footsteps ×3``) instead of
    filling the screen.

    :param seconds: how long a caption stays
    :param lines: the most shown at once (the newest)
    :param clock: the time in seconds (``time.monotonic`` unless given)
    """

    def __init__(self, seconds: float = 2.5, lines: int = 4, clock: Callable[[], float] | None = None):
        self.seconds = float(seconds)
        self.lines = int(lines)
        self.clock = clock or time.monotonic
        self.items: list[list[Any]] = []            # [text, side, until, count]
        self.names = dict(CAPTIONS)
        self._apps: set[int] = set()

    def add(self, text: str, pan: float | None = None, seconds: float | None = None) -> None:
        """Show ``text`` (``pan`` -1 to 1 for its side)."""
        now = self.clock()
        side = 0 if pan is None or abs(pan) < 0.34 else (-1 if pan < 0 else 1)
        until = now + (self.seconds if seconds is None else seconds)
        self.items = [i for i in self.items if i[2] > now]
        for item in self.items:
            if item[0] == text and item[1] == side:
                item[2], item[3] = until, item[3] + 1
                return
        self.items.append([text, side, until, 1])
        del self.items[:-max(1, self.lines) * 3]

    def heard(self, name: str, pan: float | None = None, words: str | None = None) -> None:
        """A sound called ``name`` played: caption it (by :data:`CAPTIONS`, or its own name);
        speech shows its ``words``, for as long as they take to read."""
        if words:
            words = " ".join(str(words).split())
            self.add(f"“{words[:60]}{'…' if len(words) > 60 else ''}”", pan, max(self.seconds, len(words) / 12))
            return
        text = self.names.get(name) or name.replace("_", " ").replace("-", " ").strip()
        if text and not text.startswith("sample-") and len(text) <= 40:
            self.add(text, pan)

    def current(self) -> list[tuple[str, int]]:
        """``(text, side)`` for each caption showing, oldest first."""
        now = self.clock()
        live = [i for i in self.items if i[2] > now]
        return [((t if n == 1 else f"{t} ×{n}"), side) for t, side, _, n in live[-self.lines:]]

    def draw(self, s: Any) -> None:
        """Draw the captions in the bottom right of ``s``, above its last row, in brackets."""
        shown = self.current()
        for k, (text, side) in enumerate(reversed(shown)):
            line = text if text.startswith("“") else f"[{text}]"
            line = (f"◀ {line}" if side < 0 else f"{line} ▶" if side > 0 else line)[:max(0, s.width - 2)]
            y = s.height - 2 - k
            if y < 0:
                break
            s.text(max(0, s.width - len(line) - 2), y, f" {line} ", "#f0e0c0 on #1a1a22")

    def attach(self, app: Any) -> None:
        """Draw the captions over every scene of ``app`` (once, however often it's asked)."""
        if id(app) not in self._apps:
            self._apps.add(id(app))
            app.overlays.append(self.draw)
