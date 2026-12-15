"""Charts: :class:`LineChart` (one or more live series, drawn with braille dots, 2×4 to a cell)
and :class:`Histogram` (how values are spread, as bars), with :func:`histogram` for the counts.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Iterable, Mapping, Sequence

from ...errors import HearthValueError
from ..buffer import Surface
from ..color import Style
from ..width import display_width, truncate
from .basic import T, Widget

__all__ = ["LineChart", "Histogram", "histogram", "nice_number", "BrailleCanvas"]

COLOURS = ("#ff8c42", "#6fb8ff", "#7ccf6b", "#ffcf5a", "#b98cff", "#ff6fa8")
_DOTS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))      # [row][column] in a cell


def nice_number(v: float) -> str:
    """A short label for an axis: ``1.5k``, ``12``, ``0.25``, ``3.2M``."""
    if v == 0 or not math.isfinite(v):
        return "0" if v == 0 else str(v)
    a = abs(v)
    for size, suffix in ((1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k")):
        if a >= size:
            return f"{v / size:.3g}{suffix}"
    if a >= 100:
        return f"{v:.0f}"
    return f"{v:.3g}"


class BrailleCanvas:
    """A grid of braille dots, ``width × 2`` by ``height × 4``, each cell with one colour."""

    def __init__(self, width: int, height: int):
        self.width, self.height = max(0, width), max(0, height)
        self.bits = [[0] * self.width for _ in range(self.height)]
        self.colour: list[list[str | None]] = [[None] * self.width for _ in range(self.height)]

    def dot(self, x: int, y: int, colour: str | None = None) -> None:
        """Set one dot (``x`` from the left, ``y`` from the top, in dots)."""
        if 0 <= x < self.width * 2 and 0 <= y < self.height * 4:
            cy, cx = y // 4, x // 2
            self.bits[cy][cx] |= _DOTS[y % 4][x % 2]
            if colour:
                self.colour[cy][cx] = colour

    def line(self, x0: int, y0: int, x1: int, y1: int, colour: str | None = None) -> None:
        """A straight line of dots."""
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.dot(x0, y0, colour)
            if x0 == x1 and y0 == y1:
                return
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def draw(self, s: Surface, x: int = 0, y: int = 0, default: Any = None) -> None:
        """Paint it onto a surface."""
        base = default or T().accent
        for cy, row in enumerate(self.bits):
            for cx, b in enumerate(row):
                if b:
                    c = self.colour[cy][cx]
                    s.text(x + cx, y + cy, chr(0x2800 + b), Style.parse(c) if c else base)


class LineChart(Widget):
    """Lines over time: one series or several, with a scale on the left and a legend.

        cpu = LineChart(maxlen=300, lo=0, hi=100, title="CPU %")
        cpu.push(42.0)                            # every second, say
        net = LineChart({"in": [], "out": []})
        net.push({"in": 120, "out": 80})

    The newest values are on the right; when there are more than fit, the oldest scroll off.

    :param series: values (one series) or ``{name: values}``
    :param lo: the bottom of the scale (worked out from the values if not given)
    :param hi: the top of the scale
    :param maxlen: how many values each series keeps
    :param title: shown at the top left
    :param unit: added to the scale labels (``"%"``, ``" ms"``)
    """

    def __init__(self, series: "Sequence[float] | Mapping[str, Sequence[float]] | None" = None, *,
                 lo: float | None = None, hi: float | None = None, maxlen: int = 1000, title: str = "",
                 unit: str = "", colours: Sequence[str] = COLOURS):
        super().__init__()
        if maxlen < 2:
            raise HearthValueError("maxlen must be at least 2", value=maxlen)
        if lo is not None and hi is not None and lo >= hi:
            raise HearthValueError(f"lo ({lo}) must be below hi ({hi})")
        self.lo, self.hi = lo, hi
        self.maxlen = maxlen
        self.title = title
        self.unit = unit
        self.colours = list(colours)
        self.series: dict[str, deque[float]] = {}
        if isinstance(series, Mapping):
            for name, vals in series.items():
                self.set(str(name), vals)
        elif series is not None:
            self.set("value", series)

    def set(self, name: str, values: Iterable[float]) -> None:
        """Replace a series' values (adding the series if it's new)."""
        self.series[name] = deque((float(v) for v in values), maxlen=self.maxlen)

    def push(self, value: "float | Mapping[str, float]", series: str = "value") -> None:
        """Add the newest value: a number (to ``series``) or ``{name: number}`` for several."""
        items = value.items() if isinstance(value, Mapping) else [(series, value)]
        for name, v in items:
            if name not in self.series:
                self.series[name] = deque(maxlen=self.maxlen)
            self.series[name].append(float(v))

    def clear(self) -> None:
        """Remove every value (the series stay)."""
        for d in self.series.values():
            d.clear()

    def scale(self, width: int | None = None) -> tuple[float, float]:
        """The ``(bottom, top)`` of the scale for what's shown."""
        vals = [v for d in self.series.values() for v in (list(d)[-width:] if width else d) if math.isfinite(v)]
        lo = self.lo if self.lo is not None else (min(vals) if vals else 0.0)
        hi = self.hi if self.hi is not None else (max(vals) if vals else 1.0)
        if hi <= lo:
            lo, hi = (lo - 1, hi + 1) if self.lo is None and self.hi is None else (lo, lo + 1)
        return lo, hi

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width, s.height
        if W < 4 or H < 1:
            return
        top = 0
        names = list(self.series)
        if self.title or len(names) > 1:
            x = s.text(0, 0, truncate(self.title, W), th.title) + (2 if self.title else 0)
            if len(names) > 1:
                for i, n in enumerate(names):
                    last = self.series[n][-1] if self.series[n] else None
                    label = f"● {n}" + (f" {nice_number(last)}{self.unit}" if last is not None else "")
                    if x + display_width(label) >= W:
                        break
                    x = s.text(x, 0, label, Style.parse(self.colours[i % len(self.colours)])) + 2
            elif names and self.series[names[0]]:
                s.text(x, 0, truncate(f"{nice_number(self.series[names[0]][-1])}{self.unit}", max(0, W - x)), th.text)
            top = 1
        ph = H - top
        if ph < 1:
            return
        gut_guess = 6
        lo, hi = self.scale((W - gut_guess) * 2)
        labels = [nice_number(hi) + self.unit, nice_number((lo + hi) / 2) + self.unit, nice_number(lo) + self.unit]
        gut = max(display_width(t) for t in labels) + 1
        pw = W - gut - 1
        if pw < 2:
            return
        lo, hi = self.scale(pw * 2)
        labels = [nice_number(hi) + self.unit, nice_number((lo + hi) / 2) + self.unit, nice_number(lo) + self.unit]
        rows = {0: labels[0], ph - 1: labels[2]}
        if ph >= 5:
            rows[(ph - 1) // 2] = labels[1]
        for y, t in rows.items():
            s.text(gut - 1 - display_width(t), top + y, t, th.muted)
        for y in range(ph):
            s.text(gut, top + y, "┤" if y in rows else "│", th.border)
        canvas = BrailleCanvas(pw, ph)
        dots_w, dots_h = pw * 2, ph * 4
        span = hi - lo
        for i, name in enumerate(names):
            vals = list(self.series[name])[-dots_w:]
            colour = self.colours[i % len(self.colours)]
            start = dots_w - len(vals)
            prev = None
            for k, v in enumerate(vals):
                if not math.isfinite(v):
                    prev = None
                    continue
                y = dots_h - 1 - round((min(max(v, lo), hi) - lo) / span * (dots_h - 1))
                pt = (start + k, y)
                if prev is None:
                    canvas.dot(*pt, colour)
                else:
                    canvas.line(prev[0], prev[1], pt[0], pt[1], colour)
                prev = pt
        canvas.draw(s, gut + 1, top)
        if not any(self.series.values()):
            s.text(gut + 2, top + ph // 2, truncate("no values yet", max(0, pw - 1)), th.muted)


# ======================================================================== histograms
def histogram(values: Iterable[float], bins: int = 10, lo: float | None = None,
              hi: float | None = None) -> list[tuple[float, float, int]]:
    """Count values into ``bins`` equal ranges: ``[(start, end, count)]``. The last range includes
    its end; values outside ``lo``..``hi`` are left out.

    :raises HearthValueError: if ``bins`` is below 1
    """
    if bins < 1:
        raise HearthValueError("bins must be at least 1", value=bins)
    vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
    if not vals and (lo is None or hi is None):
        return []
    a = min(vals) if lo is None else float(lo)
    b = max(vals) if hi is None else float(hi)
    if b <= a:
        b = a + 1
    width = (b - a) / bins
    counts = [0] * bins
    for v in vals:
        if v < a or v > b:
            continue
        i = min(bins - 1, int((v - a) / width))
        counts[i] += 1
    return [(a + i * width, a + (i + 1) * width, n) for i, n in enumerate(counts)]


_EIGHTHS = " ▁▂▃▄▅▆▇█"


class Histogram(Widget):
    """How values are spread: upright bars, one per range, with the ranges underneath.

    :param values: the values (``add`` more later)
    :param bins: how many ranges (``None``: as many as fit nicely, up to 40)
    :param lo: the start of the first range (the smallest value if not given)
    :param hi: the end of the last range
    :param maxlen: keep only the newest this-many values (None: all)
    """

    def __init__(self, values: Iterable[float] = (), *, bins: int | None = None, lo: float | None = None,
                 hi: float | None = None, title: str = "", unit: str = "", colour: str = COLOURS[0],
                 maxlen: int | None = None):
        super().__init__()
        if bins is not None and bins < 1:
            raise HearthValueError("bins must be at least 1", value=bins)
        self.values: deque[float] = deque(maxlen=maxlen)
        self.bins, self.lo, self.hi = bins, lo, hi
        self.title, self.unit, self.colour = title, unit, colour
        self.add(values)

    def add(self, values: "float | Iterable[float]") -> None:
        """Add one value or several."""
        if isinstance(values, (int, float)):
            values = [values]
        for v in values:
            if v is not None:
                f = float(v)
                if math.isfinite(f):
                    self.values.append(f)

    def counts(self, bins: int | None = None) -> list[tuple[float, float, int]]:
        """The ranges and their counts (see :func:`histogram`)."""
        return histogram(self.values, bins or self.bins or 10, self.lo, self.hi)

    def draw(self, s: Surface) -> None:
        super().draw(s)
        th = T()
        W, H = s.width, s.height
        top = 0
        if self.title:
            s.text(0, 0, truncate(f"{self.title}  {len(self.values):,} values", W), th.title)
            top = 1
        if not self.values:
            s.text(0, top, truncate("no values yet", W), th.muted)
            return
        ph = H - top - 1                                      # a row for the ranges
        if ph < 1 or W < 6:
            return
        gut = max(2, display_width(nice_number(len(self.values)))) + 1     # wide enough for any count
        pw = W - gut - 1
        bins = self.bins or max(1, min(40, pw // 2, len(set(self.values))))
        data = self.counts(bins)
        top_count = max(n for *_, n in data) or 1
        if display_width(nice_number(top_count)) + 1 > gut:        # a wider count label: fit the bars again
            gut = display_width(nice_number(top_count)) + 1
            pw = W - gut - 1
            if self.bins is None:
                data = self.counts(max(1, min(40, pw // 2, len(set(self.values)))))
                top_count = max(n for *_, n in data) or 1
        bar_w = max(1, pw // len(data))
        gap = 1 if bar_w >= 3 else 0
        s.text(gut - 1 - display_width(nice_number(top_count)), top, nice_number(top_count), th.muted)
        s.text(gut - 2, top + ph - 1, "0", th.muted)
        for y in range(ph):
            s.text(gut, top + y, "│", th.border)
        st = Style.parse(self.colour)
        for i, (_a, _b, n) in enumerate(data):
            x = gut + 1 + i * bar_w
            if x + bar_w - gap > W:
                break
            eighths = round(n / top_count * ph * 8)
            full, part = divmod(eighths, 8)
            for k in range(ph):
                y = top + ph - 1 - k
                ch = "█" if k < full else (_EIGHTHS[part] if k == full and part else "")
                if ch:
                    s.text(x, y, ch * (bar_w - gap), st)
        y = top + ph
        lo_t = nice_number(data[0][0]) + self.unit
        hi_t = nice_number(data[-1][1]) + self.unit
        s.text(gut + 1, y, lo_t, th.muted)
        end = gut + 1 + min(len(data) * bar_w, pw)
        if end - display_width(hi_t) > gut + 2 + display_width(lo_t):
            s.text(end - display_width(hi_t), y, hi_t, th.muted)
        mid = nice_number((data[0][0] + data[-1][1]) / 2) + self.unit
        mx = gut + 1 + (min(len(data) * bar_w, pw) - display_width(mid)) // 2
        if mx > gut + 2 + display_width(lo_t) and mx + display_width(mid) < end - display_width(hi_t) - 1:
            s.text(mx, y, mid, th.muted)
