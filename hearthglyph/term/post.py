"""Post-processing: passes over a finished frame, on the screen's cells or a pixel canvas.

A pass changes colours where it falls: :class:`Scanlines` dims every other row like an old
monitor, :class:`Vignette` darkens the edges, :class:`Fog` drifts a colour over everything (or
beyond a lantern's reach), :class:`Fade` takes the whole palette towards black or any colour,
:class:`Tint` washes it with a colour, :func:`day_night` gives the tint for an hour of the day,
:class:`Palette` keeps only some colours (dithered between them if you like, for a Game Boy
look) and :class:`Wipe` covers the frame in a dithered pattern: across, from the middle out, in
a diamond, or dissolving.

Give a scene a ``post`` list and its passes run after it's drawn (a dialog on top isn't
touched); ``app.post`` runs over everything. A pixel canvas takes them with :func:`apply`::

    class Game(Scene):
        def __init__(self):
            self.post = [Vignette(0.5), day_night(9.5)]

    apply(canvas, [Scanlines(0.3), Palette(GAMEBOY, dither=True)])

Every pass is plain data with a ``t`` for animation (the fog drifts, the wipe has a
``progress``), and reduced motion stops the drifting.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError
from .buffer import CONT, Buffer
from .color import Color, Style

RGB = tuple[int, int, int]

#: The Bayer matrix (4 × 4) that ordered dithering uses, as thresholds 0 to 1.
BAYER = [[(v + 0.5) / 16 for v in row] for row in ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))]

#: The four greens of the first handheld, darkest first.
GAMEBOY = ("#0f380f", "#306230", "#8bac0f", "#9bbc0f")

#: Kinds of :class:`Wipe`.
WIPES = ("dissolve", "left", "right", "up", "down", "iris", "diamond")


def bayer(x: int, y: int) -> float:
    """The ordered-dithering threshold for a cell or pixel, 0 to 1."""
    return BAYER[y & 3][x & 3]


def _rgb(c: "str | Sequence[int]") -> RGB:
    if isinstance(c, str):
        return Color.parse(c).rgb()
    r, g, b = c
    return int(r), int(g), int(b)


def _lerp(a: RGB, b: RGB, k: float) -> RGB:
    return (round(a[0] + (b[0] - a[0]) * k), round(a[1] + (b[1] - a[1]) * k), round(a[2] + (b[2] - a[2]) * k))


def _hex(c: RGB) -> str:
    return f"#{max(0, min(255, c[0])):02x}{max(0, min(255, c[1])):02x}{max(0, min(255, c[2])):02x}"


class Pass:
    """A post-processing pass. :meth:`factor` says how strongly it falls on a spot (None: not
    at all), :meth:`apply` changes a colour by that much. Subclasses set those two; a pass that
    moves characters about (a glitch) sets ``on_cells(buf, t, region)`` and
    ``on_pixels(canvas, t, region)`` instead."""

    on_cells: Any = None
    on_pixels: Any = None

    def factor(self, x: int, y: int, w: int, h: int, t: float, aspect: float) -> float | None:
        return 1.0

    def apply(self, rgb: RGB, k: float) -> RGB:
        return rgb

    #: True when :meth:`factor` doesn't depend on where (so each colour is changed once).
    uniform = False
    #: True to work in half-cell rows on the screen (each cell's top and bottom half apart, as
    #: half-block pixel art draws them): ``y`` and ``h`` are then counted in half rows.
    fine = True

    def __call__(self, target: Any, t: float = 0.0) -> None:
        apply(target, [self], t)


# ------------------------------------------------------------------------------- passes
class Tint(Pass):
    """Wash everything with ``color`` (multiplied in, so whites take its colour and darks stay
    dark), ``amount`` of the way."""
    uniform = True

    def __init__(self, color: str = "#6a80c0", amount: float = 0.5):
        self.color, self.amount = color, float(amount)
        self._rgb = _rgb(color)

    def apply(self, rgb: RGB, k: float) -> RGB:
        tr, tg, tb = self._rgb
        mul = (rgb[0] * tr // 255, rgb[1] * tg // 255, rgb[2] * tb // 255)
        return _lerp(rgb, mul, self.amount * k)


class Fade(Pass):
    """Every colour ``amount`` of the way to ``color`` (black: fade out; white: a flash)."""
    uniform = True

    def __init__(self, amount: float = 0.5, color: str = "#000000"):
        self.amount, self.color = float(amount), color
        self._rgb = _rgb(color)

    def apply(self, rgb: RGB, k: float) -> RGB:
        return _lerp(rgb, self._rgb, max(0.0, min(1.0, self.amount * k)))


class Vignette(Pass):
    """Darken towards the edges: ``strength`` at the corners, nothing inside ``inner`` of the
    way out (cells count as twice as tall as wide, so it stays round)."""

    def __init__(self, strength: float = 0.5, inner: float = 0.45, color: str = "#000000"):
        self.strength, self.inner, self.color = float(strength), float(inner), color
        self._rgb = _rgb(color)

    def factor(self, x, y, w, h, t, aspect):
        dx = (x + 0.5) / max(1, w) * 2 - 1
        dy = ((y + 0.5) / max(1, h) * 2 - 1)
        d = math.hypot(dx, dy) / math.sqrt(2)
        if d <= self.inner:
            return None
        k = (d - self.inner) / max(1e-6, 1 - self.inner)
        return k * k * (3 - 2 * k)

    def apply(self, rgb, k):
        return _lerp(rgb, self._rgb, self.strength * k)


class Scanlines(Pass):
    """Dim every other row by ``strength``, like a CRT (on a pixel canvas: every other pixel
    row). ``flicker`` makes the whole frame shimmer a little."""

    def __init__(self, strength: float = 0.25, flicker: float = 0.0):
        self.strength, self.flicker = float(strength), float(flicker)

    def factor(self, x, y, w, h, t, aspect):
        wobble = 0.0
        if self.flicker:
            from .motion import reduce_motion
            if not reduce_motion():
                wobble = self.flicker * (0.5 + 0.5 * math.sin(t * 47.0))
        k = (self.strength if y % 2 else 0.0) + wobble
        return k or None

    def apply(self, rgb, k):
        return _lerp(rgb, (0, 0, 0), min(1.0, k))


class Fog(Pass):
    """A colour drifting over the frame: ``density`` everywhere, or, given ``around`` (a point)
    and ``radius``, clear near it and thickening beyond, like a lantern's reach. ``drift``
    swirls it with noise as time passes; ``depth(x, y) -> 0..1`` sets it per spot instead."""

    def __init__(self, color: str = "#8a96a8", density: float = 0.5, around: tuple[float, float] | None = None,
                 radius: float = 8.0, drift: float = 0.35, depth: Callable[[int, int], float] | None = None,
                 seed: int = 0):
        self.color, self.density, self.around, self.radius = color, float(density), around, float(radius)
        self.drift, self.depth, self.seed = float(drift), depth, seed
        self._rgb = _rgb(color)
        self.fine = False                      # soft anyway, and `around` is in cells on screen

    def factor(self, x, y, w, h, t, aspect):
        if self.depth is not None:
            k = float(self.depth(x, y))
        elif self.around is not None:
            ax, ay = self.around
            d = math.hypot(x - ax, (y - ay) * aspect)
            k = max(0.0, min(1.0, (d - self.radius * 0.5) / max(1e-6, self.radius)))
        else:
            k = 1.0
        if self.drift:
            from .motion import reduce_motion
            from .particles import noise
            tt = 0.0 if reduce_motion() else t
            n = noise(x * 0.12 + tt * 0.4, y * 0.12 * aspect - tt * 0.1, self.seed)
            k *= 1 - self.drift + self.drift * 2 * n
        k = max(0.0, min(1.0, k * self.density))
        return k or None

    def apply(self, rgb, k):
        return _lerp(rgb, self._rgb, k)


class Palette(Pass):
    """Keep only ``colors``: each colour becomes the nearest of them. With ``dither``, colours
    between two are mixed by ordered dithering, as old consoles drew gradients."""

    def __init__(self, colors: Sequence[str] = GAMEBOY, dither: bool = False):
        if not colors:
            raise HearthValueError("a palette needs at least one colour")
        self.colors, self.dither = tuple(colors), dither
        self._rgbs = [_rgb(c) for c in colors]
        self._near: dict[RGB, tuple[RGB, RGB, float]] = {}
        self.uniform = not dither

    def factor(self, x, y, w, h, t, aspect):
        return bayer(x, y) if self.dither else 1.0

    def _two(self, rgb: RGB) -> tuple[RGB, RGB, float]:
        got = self._near.get(rgb)
        if got is None:
            def dist(c: RGB) -> int:
                return (c[0] - rgb[0]) ** 2 * 3 + (c[1] - rgb[1]) ** 2 * 4 + (c[2] - rgb[2]) ** 2 * 2
            ranked = sorted(self._rgbs, key=dist)
            a = ranked[0]
            b = ranked[1] if len(ranked) > 1 else a
            da, db = math.sqrt(dist(a)), math.sqrt(dist(b))
            got = (a, b, da / (da + db) if da + db else 0.0)       # how far towards b this colour sits
            if len(self._near) > 8192:
                self._near.clear()
            self._near[rgb] = got
        return got

    def apply(self, rgb, k):
        a, b, between = self._two(rgb)
        if not self.dither:
            return a
        return b if between > k else a


class Wipe(Pass):
    """Cover the frame with ``color`` in a dithered pattern, ``progress`` of the way (0 nothing,
    1 all of it): ``kind`` is one of :data:`WIPES`. ``soft`` is how wide the dithered edge is."""

    def __init__(self, kind: str = "dissolve", progress: float = 0.5, color: str = "#000000", soft: float = 0.35):
        if kind not in WIPES:
            raise HearthValueError(f"no wipe {kind!r}", hint=", ".join(WIPES))
        self.kind, self.progress, self.color, self.soft = kind, float(progress), color, float(soft)
        self._rgb = _rgb(color)

    def covered(self, x: int, y: int, w: int, h: int, aspect: float = 2.0) -> bool:
        """Whether the wipe has reached this spot yet."""
        return wipe_at(self.kind, x, y, w, h, aspect, self.soft) < self.progress

    def factor(self, x, y, w, h, t, aspect):
        return 1.0 if self.covered(x, y, w, h, aspect) else None

    def apply(self, rgb, k):
        return self._rgb


def wipe_at(kind: str, x: int, y: int, w: int, h: int, aspect: float = 2.0, soft: float = 0.35) -> float:
    """When a :class:`Wipe` of ``kind`` reaches a spot: 0 (first) to 1 (last)."""
    fx, fy = (x + 0.5) / max(1, w), (y + 0.5) / max(1, h)
    if kind == "dissolve":
        return bayer(x, y)
    if kind == "left":
        shape = fx
    elif kind == "right":
        shape = 1 - fx
    elif kind == "up":
        shape = 1 - fy
    elif kind == "down":
        shape = fy
    else:
        dx, dy = (fx - 0.5) * 2, (fy - 0.5) * 2 * (h * aspect / max(1, w))
        if kind == "iris":
            shape = math.hypot(dx, dy) / math.hypot(1, h * aspect / max(1, w))
        elif kind == "diamond":
            shape = (abs(dx) + abs(dy)) / (1 + h * aspect / max(1, w))
        else:
            raise HearthValueError(f"no wipe {kind!r}", hint=", ".join(WIPES))
    return shape * (1 - soft) + bayer(x, y) * soft


def day_night(hour: float, strength: float = 1.0) -> Tint:
    """The tint for ``hour`` (0 to 24): deep blue at night, warm at dawn and dusk, nothing at noon."""
    keys = [(0, "#3a4a8a", 0.75), (5, "#4a5aa0", 0.65), (6.5, "#ffb088", 0.35), (9, "#fff0d8", 0.1),
            (12, "#ffffff", 0.0), (16, "#fff0d8", 0.1), (18.5, "#ff9a6a", 0.4), (20.5, "#5a5ab0", 0.6),
            (24, "#3a4a8a", 0.75)]
    hour %= 24
    for (h0, c0, a0), (h1, c1, a1) in zip(keys, keys[1:]):
        if h0 <= hour <= h1:
            k = (hour - h0) / (h1 - h0)
            return Tint(_hex(_lerp(_rgb(c0), _rgb(c1), k)), (a0 + (a1 - a0) * k) * strength)
    return Tint("#ffffff", 0.0)


# ------------------------------------------------------------------------------- applying
def apply(target: Any, passes: Iterable[Pass], t: float = 0.0, region: tuple[int, int, int, int] | None = None) -> None:
    """Run ``passes`` in order over ``target``: a :class:`~hearthglyph.term.buffer.Buffer` (the
    screen's cells), a :class:`~hearthglyph.term.buffer.Surface` (just its area) or a
    :class:`~hearthglyph.term.pixels.PixelCanvas`. ``region`` limits it to ``(x, y, w, h)``."""
    passes = list(passes)
    if not passes:
        return
    if hasattr(target, "px") and hasattr(target, "aspect"):
        for p in passes:
            _pixels(target, p, t, region)
        return
    buf, rect = target, region
    if not isinstance(target, Buffer):
        buf = target.buffer
        r = target.clip
        rect = (r.x, r.y, r.w, r.h) if region is None else region
    for p in passes:
        _cells(buf, p, t, rect)


def _cells(buf: Buffer, p: Pass, t: float, region) -> None:
    if p.on_cells is not None:
        p.on_cells(buf, t, region if region is not None else (0, 0, buf.width, buf.height))
        return
    W, H = buf.width, buf.height
    x0, y0, w, h = region if region is not None else (0, 0, W, H)
    cache: dict[tuple, tuple[str, Style]] = {}
    styles, chars = buf.styles, buf.chars
    if p.uniform:
        k = p.factor(0, 0, w, h, t, 2.0)
        if k is None:
            return
        for y in range(max(0, y0), min(H, y0 + h)):
            row = y * W
            for x in range(max(0, x0), min(W, x0 + w)):
                i = row + x
                st = styles[i]
                key = (id(st), 0)
                got = cache.get(key)
                if got is None:
                    got = cache[key] = (chars[i], _restyle(st, p, k, k))
                styles[i] = got[1]
        return
    for y in range(max(0, y0), min(H, y0 + h)):
        row = y * W
        for x in range(max(0, x0), min(W, x0 + w)):
            i = row + x
            ch = chars[i]
            if ch == CONT:
                continue
            if p.fine:                                 # the top and the bottom half of the cell
                kt = p.factor(x - x0, (y - y0) * 2, w, h * 2, t, 1.0)
                kb = p.factor(x - x0, (y - y0) * 2 + 1, w, h * 2, t, 1.0)
            else:
                kt = kb = p.factor(x - x0, y - y0, w, h, t, 2.0)
            if kt is None and kb is None:
                continue
            st = styles[i]
            key = (id(st), ch, None if kt is None else round(kt * 64), None if kb is None else round(kb * 64))
            got = cache.get(key)
            if got is None:
                got = cache[key] = _halves(ch, st, p, kt, kb)
            chars[i], styles[i] = got


def _apply(p: Pass, rgb: RGB, k: float | None) -> RGB:
    return rgb if k is None else p.apply(rgb, k)


def _halves(ch: str, st: Style, p: Pass, kt: float | None, kb: float | None) -> tuple[str, Style]:
    """A cell with its top half changed by ``kt`` and its bottom by ``kb``: half blocks keep
    their halves, a blank or full cell becomes a half block when its halves come out different."""
    fg = st.fg.rgb() if st.fg is not None else _DEFAULT_FG
    bg = st.bg.rgb() if st.bg is not None else _DEFAULT_BG
    if ch in (" ", "█"):
        base = bg if ch == " " else fg
        top, bottom = _apply(p, base, kt), _apply(p, base, kb)
        if top == bottom:
            return (" ", Style(st.fg, Color("rgb", top), st.attrs, st.link)) if ch == " " else \
                (ch, Style(Color("rgb", top), st.bg, st.attrs, st.link))
        return "▀", Style(Color("rgb", top), Color("rgb", bottom), st.attrs, st.link)
    if ch == "▀":
        return ch, Style(Color("rgb", _apply(p, fg, kt)), Color("rgb", _apply(p, bg, kb)), st.attrs, st.link)
    if ch == "▄":
        return ch, Style(Color("rgb", _apply(p, fg, kb)), Color("rgb", _apply(p, bg, kt)), st.attrs, st.link)
    kf = kt if kt is not None else kb
    return ch, Style(Color("rgb", _apply(p, fg, kf)), Color("rgb", _apply(p, bg, kb if kb is not None else kt)),
                     st.attrs, st.link)


_DEFAULT_FG, _DEFAULT_BG = (232, 224, 212), (0, 0, 0)


def _restyle(st: Style, p: Pass, kf: float, kb: float) -> Style:
    fg = st.fg.rgb() if st.fg is not None else _DEFAULT_FG
    bg = st.bg.rgb() if st.bg is not None else _DEFAULT_BG
    return Style(Color("rgb", p.apply(fg, kf)), Color("rgb", p.apply(bg, kb)), st.attrs, st.link)


def _pixels(canvas: Any, p: Pass, t: float, region) -> None:
    if p.on_pixels is not None:
        p.on_pixels(canvas, t, region if region is not None else (0, 0, canvas.width, canvas.height))
        return
    W, H, px = canvas.width, canvas.height, canvas.px
    x0, y0, w, h = region if region is not None else (0, 0, W, H)
    aspect = canvas.aspect
    cache: dict[tuple[str, int], str] = {}
    uni = p.factor(0, 0, w, h, t, aspect) if p.uniform else None
    for y in range(max(0, y0), min(H, y0 + h)):
        row = y * W
        for x in range(max(0, x0), min(W, x0 + w)):
            c = px[row + x]
            if c is None:
                continue
            k = uni if p.uniform else p.factor(x - x0, y - y0, w, h, t, aspect)
            if k is None:
                continue
            key = (c, round(k * 64))
            got = cache.get(key)
            if got is None:
                got = cache[key] = _hex(p.apply(_rgb(c), k))
            px[row + x] = got


__all__ = ["Pass", "Tint", "Fade", "Vignette", "Scanlines", "Fog", "Palette", "Wipe", "day_night", "apply",
           "wipe_at", "bayer", "BAYER", "GAMEBOY", "WIPES"]
