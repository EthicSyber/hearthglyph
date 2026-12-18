"""Steampunk: brass gears turning, steam, gauges and pendulums, riveted panels and Victorian
frames, Nixie tubes and split-flap boards, a telegraph tape, gaslight, airships, parchment and
blueprints.

The moving machinery draws into a :class:`~hearthglyph.term.pixels.PixelCanvas`: a
:class:`Gear` turns at its own speed, and :func:`mesh` sets one beside another so their teeth
interlock and they turn the right way at the right speed. :class:`Gauge` has a needle that
swings to its value and trembles, and redlines; :class:`Pendulum` swings. Panels, frames,
tubes, boards and the ticker draw in cells::

    c = PixelCanvas.for_cells(40, 12, pixel_mode())
    big = Gear(teeth=16, radius=14, x=20, y=24, speed=0.2)
    small = mesh(big, Gear(teeth=8, radius=7), angle=20)        # turns twice as fast, the other way
    for gear in (big, small):
        gear.draw(c, t)
    c.draw(s)

    riveted_panel(s, Rect(0, 0, 30, 8), title="BOILER No. 3")
    draw_nixie(s, 2, 2, "1886", t)
    self.post = [Sepia(0.6), Gaslight()]

:func:`steam` is a ready-made puff of steam for a pipe or a valve (a particle emitter).
"""
from __future__ import annotations

import math
import random
from typing import Any, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .color import Color
from .layout import Rect
from .post import Pass

#: Brass, from its brightest to its darkest, and copper, iron and verdigris.
BRASS = ("#fff0b0", "#e8c060", "#c89a3a", "#8a6420", "#4a3410")
COPPER = ("#ffd0a0", "#e0904a", "#b0602a", "#703a18", "#3a1c0a")
IRON = ("#c8c8c8", "#8a8a8a", "#5a5a5a", "#3a3a3a", "#1a1a1a")
VERDIGRIS = ("#c8f0d8", "#6ac8a0", "#3a9070", "#1a5a40", "#0a2a1a")
METALS = {"brass": BRASS, "copper": COPPER, "iron": IRON, "verdigris": VERDIGRIS}


def _rgb(c: str) -> tuple[int, int, int]:
    return Color.parse(c).rgb()


def _hex(c: Sequence[float]) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


def _mix(a: str, b: str, k: float) -> str:
    return _hex([p + (q - p) * k for p, q in zip(_rgb(a), _rgb(b))])


def _shade(colors: Sequence[str], k: float) -> str:
    """A colour ``k`` of the way from the brightest (0) to the darkest (1)."""
    k = max(0.0, min(0.9999, k)) * (len(colors) - 1)
    i = int(k)
    return _mix(colors[i], colors[i + 1], k - i)


def _now(t: float) -> float:
    from .motion import reduce_motion
    return 0.0 if reduce_motion() else t


def _metal(name: "str | Sequence[str]") -> tuple[str, ...]:
    if isinstance(name, str):
        if name not in METALS:
            raise HearthValueError(f"no metal {name!r}", hint=", ".join(METALS))
        return METALS[name]
    return tuple(name)


# ------------------------------------------------------------------------------ gears
class Gear:
    """A gear of ``teeth`` teeth, ``radius`` pixels to the tips of its teeth, centred at
    ``(x, y)``, turning ``speed`` turns a second (negative: the other way), in a ``metal``."""

    def __init__(self, teeth: int = 12, radius: float = 10, x: float = 0, y: float = 0, speed: float = 0.25,
                 metal: "str | Sequence[str]" = "brass", spokes: int = 5, phase: float = 0.0):
        if teeth < 3:
            raise HearthValueError("a gear needs at least three teeth", value=teeth)
        if radius < 2:
            raise HearthValueError("a gear needs a radius of at least 2", value=radius)
        self.teeth, self.radius, self.x, self.y = int(teeth), float(radius), float(x), float(y)
        self.speed, self.phase, self.spokes = float(speed), float(phase), int(spokes)
        self.colors = _metal(metal)

    @property
    def pitch(self) -> float:
        """The radius where teeth meet another gear's (a little inside the tips)."""
        return self.radius - self.depth / 2

    @property
    def depth(self) -> float:
        return max(1.5, self.radius * 0.18)

    def angle(self, t: float) -> float:
        """How far it has turned at ``t``, in turns."""
        return self.phase + self.speed * _now(t)

    def draw(self, c: Any, t: float = 0.0) -> None:
        """Paint it into a canvas at time ``t``: teeth, rim, spokes and hub, lit from the top left."""
        a = c.aspect
        R, depth = self.radius, self.depth
        rim_in = R - depth - max(1.0, R * 0.14)
        hub = max(1.0, R * 0.18)
        turn = self.angle(t) * 2 * math.pi
        cols = self.colors
        x0, x1 = int(self.x - R - 1), int(self.x + R + 2)
        y0, y1 = int(self.y - R / a - 1), int(self.y + R / a + 2)
        W, H, px = c.width, c.height, c.px
        for py in range(max(0, y0), min(H, y1)):
            dy = (py + 0.5 - self.y) * a
            row = py * W
            for qx in range(max(0, x0), min(W, x1)):
                dx = qx + 0.5 - self.x
                r = math.hypot(dx, dy)
                if r > R:
                    continue
                ang = math.atan2(dy, dx)
                rel = (ang - turn) / (2 * math.pi) * self.teeth
                if r > R - depth and (rel % 1.0) > 0.5:
                    continue                                    # between two teeth
                if hub * 1.6 < r < rim_in and self.spokes and R >= 9:   # holes between the spokes (big gears)
                    sp = ((ang - turn) / (2 * math.pi) * self.spokes) % 1.0
                    if 0.18 < sp < 0.82:
                        continue
                light = 0.5 - 0.35 * math.cos(ang + math.pi * 0.75)   # lit from the top left
                if r <= hub * 0.55:
                    k = 0.95                                    # the axle hole
                elif r <= hub:
                    k = 0.15 + light * 0.3
                elif abs(r - rim_in) < 1.0 or abs(r - (R - depth)) < 0.8:
                    k = 0.55 + light * 0.3                      # the rim's edges
                else:
                    k = 0.2 + light * 0.5
                px[row + qx] = _shade(cols, k)


def mesh(driver: Gear, gear: Gear, angle: float = 0.0) -> Gear:
    """Place ``gear`` against ``driver`` at ``angle`` degrees (0 to the right, 90 below) so
    their teeth interlock, turning the other way at the speed their teeth set. Its radius is
    set so its teeth are the size of the driver's (gears only mesh when they are). Returns ``gear``."""
    a = math.radians(angle)
    pitch = driver.pitch * gear.teeth / driver.teeth          # the same spacing of teeth round both
    gear.radius = max(2.0, pitch / 0.91 if pitch / 0.91 >= 1.5 / 0.18 else pitch + 0.75)
    dist = driver.pitch + gear.pitch
    gear.x = driver.x + math.cos(a) * dist
    gear.y = driver.y + math.sin(a) * dist                 # in pixels across; the canvas's aspect is applied when drawn
    gear.speed = -driver.speed * driver.teeth / gear.teeth
    # Where they touch, the gear's teeth mirror the driver's: a gap of one meets a tooth of the
    # other, and as they turn the teeth pass the same way.
    gear.phase = ((a + math.pi) / (2 * math.pi) + (a / (2 * math.pi) - driver.phase) * driver.teeth / gear.teeth) % 1.0
    return gear


def mesh_on(c: Any, driver: Gear, gear: Gear, angle: float = 0.0) -> Gear:
    """:func:`mesh`, for a canvas whose pixels aren't square: places ``gear`` so it touches on
    screen."""
    mesh(driver, gear, angle)
    gear.y = driver.y + (gear.y - driver.y) / c.aspect
    return gear


class Gauge:
    """A pressure gauge: its needle swings to :attr:`value` (``low`` to ``high``) on a spring,
    trembles a little, and the dial turns red past ``red``."""

    def __init__(self, value: float = 0.0, low: float = 0.0, high: float = 100.0, red: float | None = 80.0,
                 label: str = "PSI", metal: "str | Sequence[str]" = "brass", tremble: float = 0.6, seed: int = 0):
        if high <= low:
            raise HearthValueError("a gauge's high must be above its low", value=(low, high))
        self.low, self.high, self.red, self.label = float(low), float(high), red, label
        self.value = float(value)
        self.shown = float(value)
        self._v = 0.0
        self.colors = _metal(metal)
        self.tremble, self.seed = float(tremble), seed
        self.t = 0.0

    def update(self, dt: float) -> None:
        self.t += dt
        k = 30.0                                            # a stiff spring, nicely damped
        self._v += ((self.value - self.shown) * k - self._v * 7.0) * dt
        self.shown += self._v * dt

    @property
    def redlined(self) -> bool:
        return self.red is not None and self.shown >= self.red

    def draw(self, c: Any, cx: float, cy: float, r: float) -> None:
        """Paint it into a canvas centred at ``(cx, cy)``, ``r`` pixels across the face."""
        from .motion import reduce_motion
        a = c.aspect
        face = "#f0e6c8" if not self.redlined else "#ffd8c0"
        c.ellipse(cx, cy, r + 2, (r + 2) / a, _shade(self.colors, 0.35), fill=True)
        c.ellipse(cx, cy, r, r / a, face, fill=True)
        sweep = math.radians(270)
        start = math.radians(135)

        def at(v: float) -> float:
            return start + (v - self.low) / (self.high - self.low) * sweep
        if self.red is not None:                             # the red zone
            for k in range(24):
                ang = at(self.red + (self.high - self.red) * k / 23)
                c.line(cx + math.cos(ang) * r * 0.75, cy + math.sin(ang) * r * 0.75 / a,
                       cx + math.cos(ang) * r * 0.95, cy + math.sin(ang) * r * 0.95 / a, "#c02a1a")
        for k in range(11):                                   # ticks
            ang = start + sweep * k / 10
            inner = 0.78 if k % 5 else 0.68
            c.line(cx + math.cos(ang) * r * inner, cy + math.sin(ang) * r * inner / a,
                   cx + math.cos(ang) * r * 0.95, cy + math.sin(ang) * r * 0.95 / a, "#3a2a1a")
        wob = 0.0
        if not reduce_motion() and self.tremble:
            wob = (math.sin(self.t * 23 + self.seed) * 0.6 + math.sin(self.t * 37.7) * 0.4) * self.tremble * 0.012
            if self.redlined:
                wob *= 3
        v = max(self.low - (self.high - self.low) * 0.02, min(self.high + (self.high - self.low) * 0.02, self.shown))
        ang = at(v) + wob * sweep
        c.line(cx, cy, cx + math.cos(ang) * r * 0.85, cy + math.sin(ang) * r * 0.85 / a, "#1a1410", width=1)
        c.ellipse(cx, cy, max(1, r * 0.12), max(1, r * 0.12) / a, _shade(self.colors, 0.5), fill=True)


class Pendulum:
    """A pendulum swinging from ``(x, y)``: ``length`` pixels, ``period`` seconds a swing and
    back, ``swing`` degrees each way."""

    def __init__(self, x: float, y: float, length: float = 12, period: float = 2.0, swing: float = 25,
                 metal: "str | Sequence[str]" = "brass"):
        self.x, self.y, self.length, self.period, self.swing = float(x), float(y), float(length), float(period), \
            float(swing)
        self.colors = _metal(metal)

    def angle(self, t: float) -> float:
        """Degrees from hanging straight down at ``t``."""
        return self.swing * math.sin(_now(t) * 2 * math.pi / self.period)

    def draw(self, c: Any, t: float = 0.0) -> None:
        ang = math.radians(self.angle(t))
        a = c.aspect
        bx = self.x + math.sin(ang) * self.length
        by = self.y + math.cos(ang) * self.length / a
        c.line(self.x, self.y, bx, by, _shade(self.colors, 0.55))
        rad = max(1.5, self.length * 0.18)
        c.ellipse(bx, by, rad, rad / a, _shade(self.colors, 0.25), fill=True)
        c.ellipse(bx - rad * 0.3, by - rad * 0.3 / a, rad * 0.3, rad * 0.3 / a, self.colors[0], fill=True)


def steam(at: tuple[float, float] = (0.0, 0.0), **changes: Any) -> Any:
    """Puffs of steam rising and spreading from ``at`` (a particle emitter; keywords change it)."""
    from .particles import preset
    base = dict(colors=("#ffffff", "#d8dce0", "#9aa0a8", "#5a6068"), rate=14, life=(0.8, 1.8), glyphs="@Oo°·",
                speed=(2, 5))
    base.update(changes)
    return preset("smoke", at, **base)


# ------------------------------------------------------------------------------ panels and frames
def riveted_panel(s: Surface, rect: Rect, metal: "str | Sequence[str]" = "brass", title: str | None = None,
                  rivets: int = 6) -> Rect:
    """A plate of metal with rivets round its edge and a stamped ``title``; returns the space
    inside for its contents."""
    cols = _metal(metal)
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    if w < 3 or h < 3:
        return Rect(x, y, 0, 0)
    for row in range(h):                                     # brighter at the top, like light from above
        k = 0.25 + 0.4 * row / max(1, h - 1)
        s.fill(" ", f"on {_shade(cols, k)}", Rect(x, y + row, w, 1))
    edge = _shade(cols, 0.75)
    s.box(rect, border="double", style=f"{edge} on {_shade(cols, 0.3)}")
    rivet = f"bold {cols[0]} on {_shade(cols, 0.3)}"
    step = max(2, (w - 1) // max(1, rivets))
    for xx in list(range(x + 2, x + w - 2, step)) + [x + w - 3]:
        s.text(xx, y, "●", rivet)
        s.text(xx, y + h - 1, "●", rivet)
    if title:
        label = f" {title} "
        tx = x + max(1, (w - len(label)) // 2)
        s.text(tx, y, label, f"bold {cols[-1]} on {cols[1]}")
    return Rect(x + 2, y + 1, w - 4, h - 2)


def ornate_frame(s: Surface, rect: Rect, color: str = "#c89a3a", title: str | None = None) -> Rect:
    """A Victorian frame: double lines with flourishes at the corners and the middles; returns
    the space inside."""
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    if w < 5 or h < 3:
        return Rect(x, y, 0, 0)
    st = f"bold {color}"
    s.text(x, y, "❦" + "═" * (w - 2) + "❧", st)
    s.text(x, y + h - 1, "❧" + "═" * (w - 2) + "❦", st)
    for yy in range(y + 1, y + h - 1):
        s.text(x, yy, "║", st)
        s.text(x + w - 1, yy, "║", st)
    s.text(x + w // 2, y, "✥", st)
    s.text(x + w // 2, y + h - 1, "✥", st)
    if title:
        label = f"❮ {title} ❯"
        s.text(x + max(1, (w - len(label)) // 2), y, label, st)
    return Rect(x + 2, y + 1, w - 4, h - 2)


# ------------------------------------------------------------------------------ dials and boards
#: Digits 3 pixels wide and 5 high, for Nixie tubes.
DIGITS_3X5 = {
    "0": ("###", "#.#", "#.#", "#.#", "###"), "1": (".#.", "##.", ".#.", ".#.", "###"),
    "2": ("###", "..#", "###", "#..", "###"), "3": ("###", "..#", ".##", "..#", "###"),
    "4": ("#.#", "#.#", "###", "..#", "..#"), "5": ("###", "#..", "###", "..#", "###"),
    "6": ("###", "#..", "###", "#.#", "###"), "7": ("###", "..#", ".#.", ".#.", ".#."),
    "8": ("###", "#.#", "###", "#.#", "###"), "9": ("###", "#.#", "###", "..#", "###"),
    ":": ("...", ".#.", "...", ".#.", "..."), " ": ("...",) * 5, "-": ("...", "...", "###", "...", "..."),
}


def draw_nixie(s: Surface, x: int, y: int, text: str, t: float = 0.0, mode: str = "half",
               glow: str = "#ff8a2a") -> int:
    """Digits glowing in Nixie tubes (each tube 5 cells across), with the unlit digits faint
    behind; returns the width used. Characters other than digits, ``:`` and ``-`` are blank."""
    from .pixels import PixelCanvas
    from .motion import reduce_motion
    width = 0
    flick = 1.0 if reduce_motion() else 0.9 + 0.1 * math.sin(_now(t) * 50)
    hot = _mix("#000000", glow, flick)
    for i, ch in enumerate(text):
        c = PixelCanvas.for_cells(4, 4, mode)
        W, H = c.width, c.height
        c.fill("#1a0e06")
        c.ellipse(W / 2 - 0.5, H / 2 - 0.5, W / 2 - 0.5, H / 2 - 0.5, "#2a1608", fill=True)   # the glass
        sx, sy = max(1, W // 4), max(1, H // 8)
        cell_w = max(1, (W - 2 * sx) // 3)
        cell_h = max(1, (H - 2 * sy) // 5)
        ghost = DIGITS_3X5["8"]
        rows = DIGITS_3X5.get(ch, DIGITS_3X5[" "])
        for r in range(5):
            for col in range(3):
                lit = rows[r][col] == "#"
                if lit or ghost[r][col] == "#":
                    c.fill(hot if lit else "#3a2010", sx + col * cell_w, sy + r * cell_h, cell_w, cell_h)
        c.draw(s, x + i * 5, y)
        width += 5
    return width


class SplitFlap:
    """A split-flap board (a railway station's): each letter flips through the alphabet until it
    shows what :meth:`set` asks, at ``rate`` flips a second."""

    ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:-/"

    def __init__(self, text: str = "", width: int | None = None, rate: float = 18.0, seed: int = 0):
        self.width = width or len(text)
        self.rate = float(rate)
        self.rng = random.Random(seed)
        self.shown = [" "] * self.width
        self.target = [" "] * self.width
        self._clock = [0.0] * self.width
        self.set(text)

    def set(self, text: str) -> None:
        """Flip to ``text`` (upper case; anything not on a flap shows as a space)."""
        text = text.upper()[:self.width].ljust(self.width)
        self.target = [ch if ch in self.ALPHABET else " " for ch in text]
        self._clock = [self.rng.uniform(0, 0.3) for _ in range(self.width)]

    @property
    def settled(self) -> bool:
        return self.shown == self.target

    def update(self, dt: float) -> None:
        from .motion import reduce_motion
        if reduce_motion():
            self.shown = list(self.target)
            return
        A = self.ALPHABET
        for i in range(self.width):
            if self.shown[i] == self.target[i]:
                continue
            self._clock[i] -= dt
            while self._clock[i] <= 0 and self.shown[i] != self.target[i]:
                self.shown[i] = A[(A.index(self.shown[i]) + 1) % len(A)]
                self._clock[i] += 1 / self.rate

    def draw(self, s: Surface, x: int, y: int, color: str = "#f0e8d0") -> int:
        """Each letter on its own dark flap with the split across its middle; returns the width."""
        for i, ch in enumerate(self.shown):
            moving = ch != self.target[i]
            s.text(x + i * 2, y, ch, f"bold {'#c8c0a8' if moving else color} on #1a1816")
            s.text(x + i * 2 + 1, y, " ", "on #0a0908")
        return self.width * 2


#: International Morse code.
MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..",
    "J": ".---", "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..",
    "0": "-----", "1": ".----", "2": "..---", "3": "...--", "4": "....-", "5": ".....", "6": "-....",
    "7": "--...", "8": "---..", "9": "----.", ".": ".-.-.-", ",": "--..--", "?": "..--..", "!": "-.-.--",
}


def morse(text: str) -> str:
    """``text`` in Morse: letters apart by a space, words by `` / `` (unknown characters dropped)."""
    words = []
    for word in text.upper().split():
        codes = [MORSE[ch] for ch in word if ch in MORSE]
        if codes:
            words.append(" ".join(codes))
    return " / ".join(words)


class Ticker:
    """A telegraph tape: ``text`` running past in Morse at ``speed`` cells a second, the letters
    printed beneath as their code goes by."""

    def __init__(self, text: str, speed: float = 8.0):
        if not text.strip():
            raise HearthValueError("the ticker needs something to send")
        self.text, self.speed = text, float(speed)
        self.t = 0.0
        cells: list[tuple[str, str]] = []                     # (mark, letter under it)
        for word in text.upper().split():
            for ch in word:
                code = MORSE.get(ch)
                if not code:
                    continue
                for k, sym in enumerate(code):
                    cells.append(("▬▬" if sym == "-" else "•", ch if k == 0 else ""))
                    cells.append((" ", ""))
                cells.append((" ", ""))
            cells.extend([(" ", ""), (" ", ""), (" ", "")])
        self.tape: list[tuple[str, str]] = []
        for mark, letter in cells:
            for i, part in enumerate(mark):
                self.tape.append((part, letter if i == 0 else ""))

    def update(self, dt: float) -> None:
        from .motion import reduce_motion
        self.t += dt * (0.3 if reduce_motion() else 1.0)

    def draw(self, s: Surface, x: int, y: int, width: int, paper: str = "#e8dcb8", ink: str = "#2a1a10") -> None:
        """The tape across ``width`` cells at ``(x, y)``, the letters on the row beneath."""
        n = len(self.tape)
        off = int(self.t * self.speed)
        s.fill(" ", f"on {paper}", Rect(x, y, width, 1))
        for i in range(width):                               # read left to right, running off to the left
            mark, letter = self.tape[(off + i) % n]
            if mark.strip():
                s.text(x + i, y, mark, f"bold {ink} on {paper}")
            if letter:
                s.text(x + i, y + 1, letter, f"bold {_mix(paper, ink, 0.4)}")


# ------------------------------------------------------------------------------ light and paper
class Sepia(Pass):
    """Everything in the browns of an old photograph, ``amount`` of the way."""
    uniform = True

    def __init__(self, amount: float = 0.7):
        self.amount = float(amount)

    def apply(self, rgb, k):
        r, g, b = rgb
        tone = (r * 0.393 + g * 0.769 + b * 0.189, r * 0.349 + g * 0.686 + b * 0.168, r * 0.272 + g * 0.534 + b * 0.131)
        tone = tuple(min(255, v) for v in tone)
        m = self.amount * k
        return tuple(round(a + (b2 - a) * m) for a, b2 in zip(rgb, tone))


class Gaslight(Pass):
    """The warm, unsteady light of gas lamps: a golden wash that brightens and dims as the
    flames flicker (still with reduced motion)."""

    def __init__(self, strength: float = 0.35, color: str = "#ffb060"):
        self.strength, self.color = float(strength), color
        self._rgb = _rgb(color)
        self.uniform = True
        self._k = 1.0

    def factor(self, x, y, w, h, t, aspect):
        from .motion import reduce_motion
        from .particles import noise
        if reduce_motion():
            return 1.0
        return 0.75 + 0.5 * noise(t * 3.0, 0.5, 11)

    def apply(self, rgb, k):
        tr, tg, tb = self._rgb
        warm = (rgb[0] * tr / 255, rgb[1] * tg / 255, rgb[2] * tb / 255)
        lit = tuple(min(255, v * (0.7 + 0.45 * k)) for v in warm)
        return tuple(round(a + (b - a) * self.strength) for a, b in zip(rgb, lit))


def parchment(c: Any, seed: int = 0, color: str = "#e8dcb8") -> None:
    """Fill a canvas with old paper: blotched, browning towards its edges."""
    from .particles import noise
    W, H, px = c.width, c.height, c.px
    base = _rgb(color)
    for y in range(H):
        for x in range(W):
            n = noise(x * 0.18, y * 0.18 * c.aspect, seed) * 0.6 + noise(x * 0.6, y * 0.6, seed + 1) * 0.4
            ex = min(x, W - 1 - x) / max(1, W / 2)
            ey = min(y, H - 1 - y) / max(1, H / 2)
            edge = max(0.0, 0.35 - min(ex, ey)) * 1.4
            k = 0.78 + n * 0.22 - edge
            px[y * W + x] = _hex([v * k for v in base])


def blueprint(c: Any, cell: int = 6, color: str = "#1a4a8a", lines: str = "#6a9ad0") -> None:
    """Fill a canvas with blueprint paper: blue, with a fine grid and a heavier one every five."""
    W, H, px = c.width, c.height, c.px
    major = _mix(lines, "#ffffff", 0.3)
    for y in range(H):
        yy = round(y * c.aspect)
        for x in range(W):
            on_major = x % (cell * 5) == 0 or yy % (cell * 5) == 0
            on_minor = x % cell == 0 or yy % cell == 0
            px[y * W + x] = major if on_major else lines if on_minor else color


#: An airship, side on (a gas bag, its ribs, and a gondola beneath).
AIRSHIP = [
    "......bbbbbbbbbbbb......",
    "...bbBBBBBBBBBBBBBBbb...",
    ".bbBBrBBBBrBBBBrBBBBbbf.",
    "bBBBBrBBBBrBBBBrBBBBBBff",
    ".bbBBrBBBBrBBBBrBBBBbbf.",
    "...bbBBBBBBBBBBBBBBbb...",
    "......bbbbbbbbbbbb......",
    "........l......l........",
    ".........gggggg.........",
    ".........gwgwgg.........",
]
AIRSHIP_PALETTE = {"b": "#7a5a3a", "B": "#a07a4a", "r": "#5a3a20", "f": "#6a4a2a", "l": "#3a2a1a", "g": "#5a3a20",
                   "w": "#ffcf5a"}


class Airship:
    """An airship drifting across, bobbing gently: ``speed`` pixels a second, ``scale`` times
    the size of :data:`AIRSHIP`."""

    def __init__(self, x: float = 0.0, y: float = 0.0, speed: float = 3.0, scale: int = 1, flip: bool = False):
        self.x, self.y, self.speed, self.scale, self.flip = float(x), float(y), float(speed), int(scale), flip

    def update(self, dt: float, width: float) -> None:
        from .motion import reduce_motion
        if reduce_motion():
            return
        self.x += self.speed * dt * (-1 if self.flip else 1)
        w = len(AIRSHIP[0]) * self.scale
        if not self.flip and self.x > width + 2:
            self.x = -w - 2
        elif self.flip and self.x < -w - 2:
            self.x = width + 2

    def draw(self, c: Any, t: float = 0.0) -> None:
        bob = math.sin(_now(t) * 1.3) * 1.2
        c.blit(int(self.x), int(self.y + bob), AIRSHIP, AIRSHIP_PALETTE, scale=self.scale, flip=self.flip)


__all__ = ["Gear", "mesh", "mesh_on", "Gauge", "Pendulum", "steam", "riveted_panel", "ornate_frame", "draw_nixie",
           "DIGITS_3X5", "SplitFlap", "MORSE", "morse", "Ticker", "Sepia", "Gaslight", "parchment", "blueprint",
           "Airship", "AIRSHIP", "AIRSHIP_PALETTE", "BRASS", "COPPER", "IRON", "VERDIGRIS", "METALS"]
