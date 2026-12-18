"""Cyber looks: digital rain, glitches, neon, HUD pieces, holograms, boot logs and hacker typing.

:class:`DigitalRain` is the falling-code background: columns of glyphs dropping at their own
speeds, each with a bright head and a fading tail, flipping as they fall, in green, amber, ice or
any colours, and able to leave a message lit where it passes. :class:`Glitch` and
:class:`Hologram` are post-processing passes (:mod:`hearthglyph.term.post`) that tear, shift
and corrupt a frame, or turn it into a flickering projection. :func:`draw_neon` and
:func:`neon_box` light text and frames like tubes, dead letters and all. :func:`brackets` and
:class:`Radar` are HUD pieces, and :class:`BootLog` and :class:`HackerTyper` scroll a start-up
log or type code as fast as keys are pressed::

    rain = DigitalRain(80, 24, colors=GREEN)
    rain.message("WAKE UP", 30, 12)

    def update(self, dt):
        rain.update(dt, s.width, s.height)

    def draw(self, s):
        rain.draw(s)
        draw_neon(s, 4, 2, "OPEN 24H", "#ff3aa0", self.t, flicker=0.3)
        self.post = [Glitch(0.4)]

Reduced motion stills the glitches and flicker (the rain keeps falling, slowly).
"""
from __future__ import annotations

import math
import random
from typing import Any, Iterable, Sequence

from ..errors import HearthValueError
from .buffer import Buffer, Surface
from .color import Color, Style
from .layout import Rect
from .post import Pass

#: Half-width katakana (one cell each), as the films use.
KATAKANA = "".join(chr(c) for c in range(0xFF66, 0xFF9E))
DIGITS = "0123456789"
SYMBOLS = ":.=*+-<>¦|\"'"
HEX = "0123456789ABCDEF"
BINARY = "01"
#: The usual mix for digital rain.
RAIN_CHARS = KATAKANA + DIGITS + SYMBOLS

#: Colour ramps for rain, head first: the bright head, then the tail fading out.
GREEN = ("#e8ffe8", "#7aff7a", "#2ad42a", "#14801a", "#0a3a0e")
AMBER = ("#fff4d8", "#ffc040", "#d08010", "#7a4a08", "#3a2404")
ICE = ("#f0fcff", "#8ae8ff", "#2aa8e0", "#14608a", "#0a2a40")
VIOLET = ("#fff0ff", "#ff7af0", "#c02ad4", "#601a80", "#2a0a3a")
RAIN_COLORS = {"green": GREEN, "amber": AMBER, "ice": ICE, "violet": VIOLET}

NOISE = "▓▒░█▄▀■□◆◇※#@%&$!?<>/\\|"


def _hash(*parts: int) -> float:
    h = 2166136261
    for p in parts:
        h = ((h ^ (p & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    h ^= h >> 15
    h = (h * 2246822519) & 0xFFFFFFFF
    h ^= h >> 13
    return (h & 0xFFFFFF) / 0x1000000


def _rgb(c: str) -> tuple[int, int, int]:
    return Color.parse(c).rgb()


def _mix(a: str, b: str, k: float) -> str:
    x, y = _rgb(a), _rgb(b)
    return "#" + "".join(f"{round(p + (q - p) * k):02x}" for p, q in zip(x, y))


def _still() -> bool:
    from .motion import reduce_motion
    return reduce_motion()


# ------------------------------------------------------------------------------ rain
class DigitalRain:
    """Falling code over a ``width`` × ``height`` screen.

    :param chars: what falls (:data:`RAIN_CHARS`, :data:`HEX`, :data:`BINARY`, your own)
    :param colors: head to tail (:data:`GREEN`, :data:`AMBER`, :data:`ICE`, :data:`VIOLET`)
    :param density: 0 to 1, how many columns are falling at once
    :param speed: how fast (1 is the usual pace)
    :param direction: ``"down"`` or ``"up"`` (a data stream rising)
    """

    def __init__(self, width: int = 80, height: int = 24, chars: str = RAIN_CHARS,
                 colors: Sequence[str] = GREEN, density: float = 0.6, speed: float = 1.0, direction: str = "down",
                 seed: int = 0):
        if not chars:
            raise HearthValueError("digital rain needs something to fall")
        if direction not in ("down", "up"):
            raise HearthValueError("direction is 'down' or 'up'", value=direction)
        if len(colors) < 2:
            raise HearthValueError("rain needs at least two colours, head and tail")
        self.chars, self.colors, self.density, self.speed = chars, tuple(colors), float(density), float(speed)
        self.direction = direction
        self.rng = random.Random(seed)
        self.width = self.height = 0
        self.grid: list[list[str]] = []
        self.drops: list[list[float]] = []            # [column, head row, rows a second, length]
        self.lit: dict[tuple[int, int], str] = {}      # message cells waiting to be lit
        self.shown: dict[tuple[int, int], str] = {}    # message cells already lit
        self.t = 0.0
        self.resize(width, height)

    def resize(self, width: int, height: int) -> None:
        """Fit a new screen size (the falling carries on)."""
        width, height = max(0, width), max(0, height)
        if (width, height) == (self.width, self.height):
            return
        self.width, self.height = width, height
        self.grid = [[self.rng.choice(self.chars) for _ in range(width)] for _ in range(height)]
        self.drops = [d for d in self.drops if d[0] < width]

    def message(self, text: str, x: int, y: int) -> None:
        """Letters at ``(x, y)`` that light up as the rain passes over them, and stay."""
        for i, ch in enumerate(text):
            if ch != " ":
                self.lit[(x + i, y)] = ch

    def clear_message(self) -> None:
        self.lit.clear()
        self.shown.clear()

    def _spawn(self, col: int) -> None:
        length = self.rng.randint(max(4, self.height // 4), max(6, self.height))
        start = -self.rng.uniform(0, self.height * 0.5) if self.direction == "down" else \
            self.height + self.rng.uniform(0, self.height * 0.5)
        self.drops.append([col, start, self.rng.uniform(6, 22) * self.speed, length])

    def update(self, dt: float, width: int | None = None, height: int | None = None) -> None:
        """Move on ``dt`` seconds (on a screen resized to ``width`` × ``height`` if given)."""
        if width is not None and height is not None:
            self.resize(width, height)
        if _still():
            dt *= 0.35
        self.t += dt
        W, H = self.width, self.height
        if not W or not H:
            return
        sign = 1 if self.direction == "down" else -1
        busy = {int(d[0]) for d in self.drops}
        want = int(W * self.density)
        for col in self.rng.sample(range(W), min(W, max(0, want - len(busy)))):
            if col not in busy and self.rng.random() < dt * 3:
                self._spawn(col)
        keep = []
        for d in self.drops:
            before = d[1]
            d[1] += sign * d[2] * dt
            col = int(d[0])
            lo, hi = sorted((int(before), int(d[1])))
            for row in range(lo, hi + 1):                       # light the message where the head passed
                ch = self.lit.get((col, row))
                if ch is not None:
                    self.shown[(col, row)] = ch
            tail = d[1] - sign * d[3]
            if (sign > 0 and tail < H) or (sign < 0 and tail > 0):
                keep.append(d)
        self.drops = keep
        flips = int(W * H * dt * 0.6) + 1                      # glyphs change as they fall
        for _ in range(flips):
            self.grid[self.rng.randrange(H)][self.rng.randrange(W)] = self.rng.choice(self.chars)

    def draw(self, s: Surface, x: int = 0, y: int = 0, bg: str | None = None) -> None:
        """Draw the rain with its top-left at ``(x, y)`` (over what's there, or on ``bg``)."""
        W, H, cols = self.width, self.height, self.colors
        if bg is not None:
            s.fill(" ", f"on {bg}", Rect(x, y, W, H))
        sign = 1 if self.direction == "down" else -1
        styles = [Style.parse(("bold " if i == 0 else "") + c + (f" on {bg}" if bg else "")) for i, c in enumerate(cols)]
        for col, head, _, length in self.drops:
            c = int(col)
            h = int(head)
            n = int(length)
            for k in range(n):
                row = h - sign * k
                if 0 <= row < H:
                    idx = 0 if k == 0 else 1 + min(len(cols) - 2, int((k / n) * (len(cols) - 1)))
                    s.text(x + c, y + row, self.grid[row][c], styles[idx])
        lit = Style.parse(f"bold {cols[0]}" + (f" on {bg}" if bg else ""))
        for (c, r), ch in self.shown.items():
            if 0 <= c < W and 0 <= r < H:
                s.text(x + c, y + r, ch, lit)


# ------------------------------------------------------------------------------ passes
class Glitch(Pass):
    """Bursts of digital damage: rows torn sideways, colours split red and cyan, blocks of
    corrupted characters, the odd frame frozen dark. ``amount`` 0 to 1 is how often and how much;
    ``rate`` how many times a second it can change. Still with reduced motion."""

    def __init__(self, amount: float = 0.5, rate: float = 12.0, seed: int = 0):
        self.amount, self.rate, self.seed = float(amount), float(rate), seed

    def on_cells(self, buf: Buffer, t: float, region) -> None:
        """Glitch the cells of ``region`` for time ``t``."""
        if _still() or self.amount <= 0:
            return
        x0, y0, w, h = region
        if w <= 0 or h <= 0:
            return
        frame = int(t * self.rate)
        rng = random.Random(self.seed * 7919 + frame)
        if rng.random() > self.amount * 0.7:
            return                                           # most frames are clean
        W = buf.width
        chars, styles = buf.chars, buf.styles
        for _ in range(rng.randint(1, 1 + int(self.amount * 4))):
            kind = rng.random()
            top = y0 + rng.randrange(h)
            rows = range(top, min(y0 + h, top + rng.randint(1, max(1, h // 6))))
            if kind < 0.45:                                  # tear: shift a band sideways
                dx = rng.choice((-1, 1)) * rng.randint(1, max(1, int(w * 0.08 * self.amount) + 1))
                for y in rows:
                    i = y * W
                    seg_c, seg_s = chars[i + x0:i + x0 + w], styles[i + x0:i + x0 + w]
                    chars[i + x0:i + x0 + w] = seg_c[-dx:] + seg_c[:-dx]
                    styles[i + x0:i + x0 + w] = seg_s[-dx:] + seg_s[:-dx]
            elif kind < 0.8:                                 # split: red one way, cyan the other
                for y in rows:
                    i = y * W
                    for x in range(x0, x0 + w):
                        st = styles[i + x]
                        if chars[i + x].strip():
                            tone = "#ff3a5a" if (x + y) % 2 else "#3ae8ff"
                            fg = st.fg.rgb() if st.fg is not None else (232, 224, 212)
                            mixed = _mix("#%02x%02x%02x" % fg, tone, 0.55)
                            styles[i + x] = Style(Color.parse(mixed), st.bg, st.attrs, st.link)
            else:                                            # corrupt a block
                bx = x0 + rng.randrange(w)
                bw = rng.randint(2, max(2, int(w * 0.15)))
                hue = rng.choice(("#ff3a5a", "#3ae8ff", "#e8ff3a", "#ffffff"))
                st = Style.parse(f"{hue} on #0a0a12")
                for y in rows:
                    for x in range(bx, min(x0 + w, bx + bw)):
                        chars[y * W + x] = rng.choice(NOISE)
                        styles[y * W + x] = st

    def on_pixels(self, canvas: Any, t: float, region) -> None:
        """Tear rows of a pixel canvas sideways for time ``t``."""
        if _still() or self.amount <= 0:
            return
        x0, y0, w, h = region
        frame = int(t * self.rate)
        rng = random.Random(self.seed * 7919 + frame)
        if rng.random() > self.amount * 0.7:
            return
        W, px = canvas.width, canvas.px
        for _ in range(rng.randint(1, 1 + int(self.amount * 4))):
            top = y0 + rng.randrange(max(1, h))
            dx = rng.choice((-1, 1)) * rng.randint(1, max(1, int(w * 0.1)))
            for y in range(top, min(y0 + h, top + rng.randint(1, max(1, h // 8)))):
                row = px[y * W + x0:y * W + x0 + w]
                px[y * W + x0:y * W + x0 + w] = row[-dx:] + row[:-dx]


class Hologram(Pass):
    """The frame as a projection: everything in ``color``'s light by brightness, bands of
    interference rolling down, a flicker, and the odd row slipping sideways."""

    def __init__(self, color: str = "#3ae8ff", strength: float = 0.8, seed: int = 0):
        self.color, self.strength, self.seed = color, float(strength), seed
        self._rgb = _rgb(color)

    def _tone(self, rgb: tuple[int, int, int], k: float) -> Color:
        lum = (rgb[0] * 0.3 + rgb[1] * 0.59 + rgb[2] * 0.11) / 255
        r, g, b = self._rgb
        holo = (r * (0.25 + lum), g * (0.25 + lum), b * (0.25 + lum))
        out = tuple(max(0, min(255, round(p + (q - p) * self.strength * k))) for p, q in zip(rgb, holo))
        return Color("rgb", out)

    def on_cells(self, buf: Buffer, t: float, region) -> None:
        """Project the cells of ``region`` for time ``t``."""
        x0, y0, w, h = region
        W = buf.width
        still = _still()
        flick = 1.0 if still else 0.85 + 0.15 * math.sin(t * 31) * math.sin(t * 7.3)
        cache: dict[tuple, Style] = {}
        for y in range(y0, y0 + h):
            band = 1.0 if still else (0.55 if (y - t * 6) % 9 < 1.2 else 1.0)
            k = band * flick
            for x in range(x0, x0 + w):
                i = y * W + x
                st = buf.styles[i]
                key = (id(st), round(k * 20))
                got = cache.get(key)
                if got is None:
                    fg = st.fg.rgb() if st.fg is not None else (232, 224, 212)
                    bg = st.bg.rgb() if st.bg is not None else (0, 0, 0)
                    f, b = self._tone(fg, 1.0), self._tone(bg, 1.0)
                    f = Color("rgb", tuple(round(c * k) for c in f.rgb()))
                    b = Color("rgb", tuple(round(c * (0.4 + 0.6 * k)) for c in b.rgb()))
                    got = cache[key] = Style(f, b, st.attrs, st.link)
                buf.styles[i] = got
            if not still and _hash(self.seed, y, int(t * 10)) < 0.04:     # a row slips
                i = y * W
                seg_c, seg_s = buf.chars[i + x0:i + x0 + w], buf.styles[i + x0:i + x0 + w]
                buf.chars[i + x0:i + x0 + w] = seg_c[1:] + seg_c[:1]
                buf.styles[i + x0:i + x0 + w] = seg_s[1:] + seg_s[:1]


# ------------------------------------------------------------------------------ neon
def draw_neon(s: Surface, x: int, y: int, text: str, color: str = "#ff3aa0", t: float = 0.0, flicker: float = 0.0,
              halo: bool = True, seed: int = 0) -> int:
    """Text lit like a neon tube: bright, with a halo of its light on the cells around it. With
    ``flicker`` (0 to 1), a dead letter stutters and now and then the whole sign blinks. Returns
    its width."""
    still = _still()
    frame = int(t * 15)
    off = not still and flicker > 0 and _hash(seed, frame // 2, 1) < 0.03 * flicker
    dead = int(_hash(seed, 2) * max(1, len(text)))
    glow = _mix(color, "#000000", 0.78)
    if halo and not off:                                     # the tube's light on the cells round it
        for yy in (y - 1, y, y + 1):
            for xx in range(x - 1, x + len(text) + 1):
                if yy != y or not x <= xx < x + len(text):
                    s.text(xx, yy, " ", f"on {glow}")
    bright = _mix(color, "#ffffff", 0.35)
    for i, ch in enumerate(text):
        dim = off or (not still and flicker > 0 and i == dead and _hash(seed, frame, 3) < 0.45 * flicker)
        st = f"{_mix(color, '#000000', 0.65)}" if dim else f"bold {bright}"
        s.text(x + i, y, ch, st + (f" on {glow}" if halo and not off else ""))
    return len(text)


def neon_box(s: Surface, rect: Rect, color: str = "#3ae8ff", t: float = 0.0, flicker: float = 0.0,
             seed: int = 0) -> None:
    """A rounded frame lit like a tube, with its glow just inside."""
    still = _still()
    on = still or flicker <= 0 or _hash(seed, int(t * 15) // 2, 4) >= 0.03 * flicker
    line = _mix(color, "#ffffff", 0.25) if on else _mix(color, "#000000", 0.6)
    glow = _mix(color, "#000000", 0.82)
    x, y, w, h = rect.x, rect.y, rect.w, rect.h
    if w < 2 or h < 2:
        return
    if on and h > 2 and w > 2:                               # its glow just inside
        for yy in (y + 1, y + h - 2):
            s.text(x + 1, yy, " " * (w - 2), f"on {glow}")
        for yy in range(y + 1, y + h - 1):
            s.text(x + 1, yy, " ", f"on {glow}")
            s.text(x + w - 2, yy, " ", f"on {glow}")
    s.box(rect, border="rounded", style=("bold " if on else "") + line)


# ------------------------------------------------------------------------------ HUD
def brackets(s: Surface, rect: Rect, color: str = "#3ae8ff", size: int = 2, heavy: bool = False) -> None:
    """Corner brackets round ``rect``, as a targeting frame or a HUD panel."""
    h_, v = ("━", "┃") if heavy else ("─", "│")
    tl, tr, bl, br = ("┏", "┓", "┗", "┛") if heavy else ("┌", "┐", "└", "┘")
    x, y, w, hh = rect.x, rect.y, rect.w, rect.h
    if w < 2 or hh < 2:
        return
    n = max(1, min(size, (w - 2) // 2))
    m = max(0, min(size - 1, (hh - 2) // 2))
    for cx, cy, corner, dx, dy in ((x, y, tl, 1, 1), (x + w - 1, y, tr, -1, 1), (x, y + hh - 1, bl, 1, -1),
                                   (x + w - 1, y + hh - 1, br, -1, -1)):
        s.text(cx, cy, corner, color)
        for k in range(1, n + 1):
            s.text(cx + dx * k, cy, h_, color)
        for k in range(1, m + 1):
            s.text(cx, cy + dy * k, v, color)


class Radar:
    """A radar sweep: a line turning round, lighting ``blips`` (points 0 to 1 across and down)
    as it passes, and leaving them to fade."""

    def __init__(self, blips: Iterable[tuple[float, float]] = (), color: str = "#3aff8a", speed: float = 0.4):
        self.blips = list(blips)
        self.color, self.speed = color, float(speed)
        self.t = 0.0

    def update(self, dt: float) -> None:
        self.t += dt * (0.3 if _still() else 1.0)

    @property
    def angle(self) -> float:
        return (self.t * self.speed * 360) % 360

    def draw(self, s: Surface, x: int, y: int, cols: int, rows: int, mode: str | None = None) -> None:
        """Draw it in ``cols`` × ``rows`` cells (a pixel canvas in ``mode``, the finest the
        terminal draws by default)."""
        from .pixels import PixelCanvas, pixel_mode
        c = PixelCanvas.for_cells(cols, rows, mode or pixel_mode())
        W, H = c.width, c.height
        cx, cy = W / 2, H / 2
        r = min(W / 2, H / 2 * c.aspect) - 1
        dim = _mix(self.color, "#000000", 0.75)
        c.circle(cx, cy, r, dim)
        c.circle(cx, cy, r * 0.5, dim)
        c.line(cx - r, cy, cx + r, cy, dim)
        c.line(cx, cy - r / c.aspect, cx, cy + r / c.aspect, dim)
        a = math.radians(self.angle)
        for k in range(12):                                   # the sweep and its fading wake
            ak = a - math.radians(k * 3)
            col = _mix(self.color, "#000000", k / 12 * 0.85)
            c.line(cx, cy, cx + math.cos(ak) * r, cy + math.sin(ak) * r / c.aspect, col)
        for bx, by in self.blips:
            px, py = bx * W, by * H
            ang = math.degrees(math.atan2((py - cy) * c.aspect, px - cx)) % 360
            since = (self.angle - ang) % 360 / 360                # 0 just swept, 1 a turn ago
            if since < 0.85:
                c.circle(px, py, 1, _mix("#ffffff", "#000000", since * 0.9), fill=True)
        c.draw(s, x, y)


# ------------------------------------------------------------------------------ text
BOOT_LINES = (
    "[ [#3aff8a]OK[/] ] Mounting the hearth filesystem",
    "[ [#3aff8a]OK[/] ] Starting network manager",
    "[ [#3aff8a]OK[/] ] Reached target encrypted volumes",
    "[ [#e8c14c]WAIT[/] ] Negotiating with the ember daemon",
    "[ [#3aff8a]OK[/] ] Ember daemon listening on port 2525",
    "[ [#3aff8a]OK[/] ] Loading kernel modules: glyph, flame, ash",
    "[ [#ff5a4a]FAIL[/] ] Mounting /dev/coffee: no such device",
    "[ [#3aff8a]OK[/] ] Starting display manager",
    "[ [#3aff8a]OK[/] ] Reached target graphical interface",
)


class BootLog:
    """Lines of a start-up log appearing one after another, ``rate`` a second on average, the
    newest at the bottom (markup allowed)."""

    def __init__(self, lines: Sequence[str] = BOOT_LINES, rate: float = 6.0, seed: int = 0):
        self.lines, self.rate = list(lines), float(rate)
        rng = random.Random(seed)
        self.times = []
        at = 0.0
        for _ in self.lines:
            at += rng.uniform(0.2, 1.8) / self.rate
            self.times.append(at)
        self.t = 0.0

    def update(self, dt: float) -> None:
        self.t += dt

    @property
    def shown(self) -> int:
        return sum(1 for a in self.times if a <= self.t)

    @property
    def done(self) -> bool:
        return self.shown >= len(self.lines)

    def draw(self, s: Surface, x: int, y: int, rows: int, width: int | None = None) -> None:
        n = self.shown
        for i, line in enumerate(self.lines[max(0, n - rows):n]):
            s.markup(x, y + i, line, "#c8d0c8")


class HackerTyper:
    """Code typed as fast as keys are pressed: each :meth:`key` reveals ``per_key`` more
    characters of ``source`` (round and round), or :meth:`update` types at ``cps`` on its own."""

    def __init__(self, source: str, per_key: int = 4, cps: float = 0.0):
        if not source:
            raise HearthValueError("the hacker typer needs some source to type")
        self.source, self.per_key, self.cps = source, int(per_key), float(cps)
        self.n = 0
        self._carry = 0.0
        self.t = 0.0

    def key(self) -> None:
        self.n += self.per_key

    def update(self, dt: float) -> None:
        self.t += dt
        if self.cps:
            self._carry += self.cps * dt
            k = int(self._carry)
            self._carry -= k
            self.n += k

    def text(self) -> str:
        """Everything typed so far."""
        src = self.source
        full, part = divmod(self.n, len(src))
        return src * full + src[:part]

    def draw(self, s: Surface, x: int, y: int, cols: int, rows: int, color: str = "#3aff8a") -> None:
        lines = self.text().split("\n")[-rows:]
        for i, line in enumerate(lines):
            s.text(x, y + i, line[:cols], color)
        if int(self.t * 2.5) % 2 == 0 and lines:
            s.text(x + min(cols - 1, len(lines[-1])), y + len(lines) - 1, "█", color)


__all__ = ["DigitalRain", "Glitch", "Hologram", "draw_neon", "neon_box", "brackets", "Radar", "BootLog",
           "HackerTyper", "KATAKANA", "DIGITS", "SYMBOLS", "HEX", "BINARY", "RAIN_CHARS", "GREEN", "AMBER", "ICE",
           "VIOLET", "RAIN_COLORS", "NOISE", "BOOT_LINES"]
