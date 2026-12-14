"""Progress bars and spinners (time-driven, usable in scenes and inline tools)."""
from __future__ import annotations

import time

from ...errors import HearthValueError, RegistryError
from ..buffer import Surface
from ..color import Style
from .basic import T, Widget, gauge

SPINNERS = {
    "dots": "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏",
    "line": "-\\|/",
    "arc": "◜◠◝◞◡◟",
    "ember": "·•●•",
    "bounce": "⠁⠂⠄⠂",
    "blocks": "▖▘▝▗",
}


def _num(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 10 or float(v).is_integer() else f"{v:.2g}"


def _fmt_seconds(s: float) -> str:
    if s != s or s == float("inf"):
        return "--:--"
    s = int(s)
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


class Spinner(Widget):
    """An animated spinner. Frame advances with wall-clock time (no update calls needed)."""

    def __init__(self, label: str = "", kind: str = "dots", interval: float = 0.08, style=None):
        super().__init__()
        if kind not in SPINNERS:
            raise RegistryError(f"unknown spinner {kind!r}", key=kind, hint=f"one of {', '.join(SPINNERS)}")
        if interval <= 0:
            raise HearthValueError("spinner interval must be positive")
        self.label = label
        self.frames = SPINNERS[kind]
        self.interval = interval
        self.style = style
        self.start = time.monotonic()

    @property
    def frame(self) -> str:
        """The frame to show right now."""
        i = int((time.monotonic() - self.start) / self.interval) % len(self.frames)
        return self.frames[i]

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        x = s.text(0, 0, self.frame, Style.parse(self.style) if isinstance(self.style, str) else th.accent)
        if self.label:
            s.markup(x + 1, 0, self.label, th.text)


class ProgressBar(Widget):
    """Determinate (``total`` known) or indeterminate progress with rate and ETA.

    Call :meth:`advance` / :meth:`update`; the bar measures time itself."""

    def __init__(self, total: float | None = None, label: str = "", unit: str = "", show_eta: bool = True):
        super().__init__()
        if total is not None and total < 0:
            raise HearthValueError(f"total can't be negative ({total})")
        self.total = total
        self.done = 0.0
        self.label = label
        self.unit = unit
        self.show_eta = show_eta
        self.start = time.monotonic()
        self.finished_at: float | None = None

    def advance(self, n: float = 1) -> None:
        """Add ``n`` to the progress."""
        self.update(self.done + n)

    def update(self, done: float) -> None:
        """Set the progress to ``done``."""
        if done < 0:
            raise HearthValueError("progress can't go below zero")
        self.done = done
        if self.total is not None and done >= self.total and self.finished_at is None:
            self.finished_at = time.monotonic()

    @property
    def fraction(self) -> float | None:
        """Progress from 0 to 1 (None when the total is unknown)."""
        if not self.total:
            return None
        return max(0.0, min(1.0, self.done / self.total))

    @property
    def elapsed(self) -> float:
        """Seconds since the bar was created (frozen when finished)."""
        return (self.finished_at or time.monotonic()) - self.start

    @property
    def rate(self) -> float:
        """Units per second so far."""
        return self.done / self.elapsed if self.elapsed > 0 else 0.0

    @property
    def eta(self) -> float:
        """Estimated seconds remaining (nan when unknown)."""
        if self.total is None or self.rate <= 0:
            return float("nan")
        return max(0.0, (self.total - self.done) / self.rate)

    def summary(self) -> str:
        """``"42.0%  42/100  3.1/s  eta 00:18"`` style text."""
        frac = self.fraction
        parts = []
        if frac is not None:
            parts.append(f"{frac * 100:5.1f}%")
            parts.append(f"{_num(self.done)}/{_num(self.total)}{self.unit}")
        else:
            parts.append(f"{_num(self.done)}{self.unit}")
        if self.show_eta:
            parts.append(f"{_num(self.rate)}/s")
            parts.append(("eta " + _fmt_seconds(self.eta)) if self.finished_at is None and frac is not None
                         else _fmt_seconds(self.elapsed))
        return "  ".join(parts)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        info = self.summary()
        label_w = len(self.label) + 1 if self.label else 0
        bar_w = max(4, s.width - label_w - len(info) - 2)
        x = 0
        if self.label:
            x = s.markup(0, 0, self.label, th.text) + 1
        frac = self.fraction
        if frac is None:  # indeterminate: a sliding glow
            pos = int((time.monotonic() - self.start) * bar_w * 0.8) % (bar_w * 2)
            pos = pos if pos < bar_w else 2 * bar_w - pos - 1
            s.text(x, 0, "─" * bar_w, th.muted)
            s.text(x + max(0, pos - 2), 0, "━━━━━"[: max(0, min(5, bar_w - max(0, pos - 2)))], th.accent)
        else:
            done = self.finished_at is not None
            gauge(s, x, 0, bar_w, frac, 1.0, fill="#7ccf6b" if done else "#ff8c42")
        s.text(x + bar_w + 1, 0, info, th.muted)
