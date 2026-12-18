"""The colour library: colour spaces, mixing, adjusting, shading ramps, harmonies, contrast,
palettes and colour-blindness previews.

Every function takes any colour :meth:`~hearthglyph.term.Color.parse` understands (``"#ff8c42"``,
``"#f84"``, ``"ember"``, ``"rgb(255,140,66)"``, ``(255, 140, 66)`` or a ``Color``) and returns a
``"#rrggbb"`` string, so the results drop straight into styles, palettes and sprites.

Mixing, gradients and adjustments work in **OKLab** (and its polar form, OKLCH: lightness,
chroma, hue) by default. It's a perceptual space: halfway between two colours looks halfway,
lightening keeps the hue, and a blue-to-yellow gradient doesn't go grey in the middle the way
plain RGB does. Colours that land outside what a screen can show are brought back in by
lowering their chroma, never by clipping, so the hue survives.

* **Spaces**: :func:`to_oklab`, :func:`from_oklab`, :func:`to_oklch`, :func:`from_oklch`,
  :func:`to_hsl`, :func:`from_hsl`, :func:`to_hsv`, :func:`from_hsv`, :func:`rgb`, :func:`to_hex`.
* **Mixing**: :func:`mix`, :func:`gradient`, :func:`distance`, :func:`nearest`.
* **Adjusting**: :func:`lighten`, :func:`darken`, :func:`saturate`, :func:`desaturate`,
  :func:`rotate`, :func:`warm`, :func:`cool`, :func:`grayscale`, :func:`invert`.
* **Shading**: :func:`ramp` (dark to light, with shadows shifted cool and highlights warm, the
  way pixel artists shade) and :func:`tones` (light, base, shadow).
* **Harmonies**: :func:`harmony` (complementary, analogous, triadic, split, square, tetradic).
* **Contrast**: :func:`luminance`, :func:`contrast`, :func:`readable`, :func:`meets`.
* **Palettes**: :class:`Palette`, named colours with nearest-match and ramps.
* **Seeing it as others do**: :func:`simulate` (protanopia, deuteranopia, tritanopia,
  achromatopsia) and :func:`confusable`; :func:`aid_palette` (and, colour by colour,
  :func:`daltonize`) and :func:`boost_contrast` make palettes easier to tell apart.
"""
from __future__ import annotations

import colorsys
import math
from typing import Iterable, Iterator, Mapping, NamedTuple, Sequence

from ..errors import HearthValueError
from .color import Color, ColorError

ColorLike = "str | tuple[int, int, int] | Color"
SPACES = ("oklab", "oklch", "rgb", "linear", "hsl")


# ======================================================================= basics
def rgb(c: ColorLike) -> tuple[int, int, int]:
    """A colour as ``(r, g, b)``, 0-255.

    :raises ColorError: it isn't a colour, or it's the terminal's ``default`` (which has no value)
    """
    value = Color.parse(c).rgb()
    if value is None:
        raise ColorError(f"{c!r} has no fixed value", hint="use a #hex colour or a name", value=c)
    return value


def to_hex(r: float, g: float, b: float) -> str:
    """``"#rrggbb"`` from 0-255 channels (rounded and clamped)."""
    return "#" + "".join(f"{max(0, min(255, round(v))):02x}" for v in (r, g, b))


def _hex(c: ColorLike) -> str:
    return to_hex(*rgb(c))


def _lin(v: float) -> float:
    v /= 255
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _gam(v: float) -> float:
    v = v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055
    return v * 255


def _cbrt(x: float) -> float:
    return math.copysign(abs(x) ** (1 / 3), x)


def to_linear(c: ColorLike) -> tuple[float, float, float]:
    """Linear-light RGB, 0-1 (the space light adds up in)."""
    r, g, b = rgb(c)
    return _lin(r), _lin(g), _lin(b)


def _linear_to_oklab(r: float, g: float, b: float) -> tuple[float, float, float]:
    l_ = _cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m_ = _cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s_ = _cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    return (0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
            1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
            0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_)


def _oklab_to_linear(L: float, a: float, b: float) -> tuple[float, float, float]:
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)


def to_oklab(c: ColorLike) -> tuple[float, float, float]:
    """``(L, a, b)``: lightness 0-1, then green–red and blue–yellow axes (about ±0.4)."""
    return _linear_to_oklab(*to_linear(c))


def _in_gamut(lin: Sequence[float], eps: float = 1e-4) -> bool:
    return all(-eps <= v <= 1 + eps for v in lin)


def from_oklab(L: float, a: float, b: float) -> str:
    """A colour from OKLab. Outside what a screen shows, chroma is lowered until it fits."""
    lin = _oklab_to_linear(L, a, b)
    if not _in_gamut(lin):
        Lc, C, h = L, math.hypot(a, b), math.atan2(b, a)
        lin = _fit(Lc, C, h)
    return to_hex(*(_gam(min(1.0, max(0.0, v))) for v in lin))


def _fit(L: float, C: float, h: float) -> tuple[float, float, float]:
    L = min(1.0, max(0.0, L))
    lo, hi = 0.0, C
    best = _oklab_to_linear(L, 0.0, 0.0)
    for _ in range(24):                            # binary search on chroma: keeps lightness and hue
        mid = (lo + hi) / 2
        lin = _oklab_to_linear(L, mid * math.cos(h), mid * math.sin(h))
        if _in_gamut(lin):
            lo, best = mid, lin
        else:
            hi = mid
    return best


def to_oklch(c: ColorLike) -> tuple[float, float, float]:
    """``(L, C, h)``: lightness 0-1, chroma (0 = grey, about 0.37 at most), hue in degrees."""
    L, a, b = to_oklab(c)
    C = math.hypot(a, b)
    h = math.degrees(math.atan2(b, a)) % 360 if C > 1e-6 else 0.0
    return L, C, h


def from_oklch(L: float, C: float, h: float) -> str:
    """A colour from OKLCH (brought into the screen's range by lowering chroma)."""
    r = math.radians(h)
    return from_oklab(L, max(0.0, C) * math.cos(r), max(0.0, C) * math.sin(r))


def to_hsl(c: ColorLike) -> tuple[float, float, float]:
    """``(h, s, l)``: hue in degrees, saturation and lightness 0-1."""
    r, g, b = (v / 255 for v in rgb(c))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s, l


def from_hsl(h: float, s: float, l: float) -> str:
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, min(1, max(0, l)), min(1, max(0, s)))
    return to_hex(r * 255, g * 255, b * 255)


def to_hsv(c: ColorLike) -> tuple[float, float, float]:
    """``(h, s, v)``: hue in degrees, saturation and value 0-1."""
    r, g, b = (v / 255 for v in rgb(c))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    return h * 360, s, v


def from_hsv(h: float, s: float, v: float) -> str:
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360, min(1, max(0, s)), min(1, max(0, v)))
    return to_hex(r * 255, g * 255, b * 255)


# ======================================================================= mixing
def _hue_lerp(a: float, b: float, k: float) -> float:
    d = (b - a + 180) % 360 - 180                  # the short way round
    return (a + d * k) % 360


def mix(a: ColorLike, b: ColorLike, k: float = 0.5, space: str = "oklab") -> str:
    """The colour ``k`` of the way from ``a`` to ``b`` (0 = a, 1 = b).

    :param space: ``"oklab"`` (even-looking, the default), ``"oklch"`` (keeps colours vivid by
        going round the hue wheel), ``"linear"`` (how light adds up), ``"rgb"`` (plain sRGB, as
        :meth:`Color.blend` does) or ``"hsl"``
    """
    if space not in SPACES:
        raise HearthValueError(f"unknown colour space {space!r}", hint=f"one of {', '.join(SPACES)}")
    if space == "oklab":
        x, y = to_oklab(a), to_oklab(b)
        return from_oklab(*(p + (q - p) * k for p, q in zip(x, y)))
    if space == "oklch":
        (L1, C1, h1), (L2, C2, h2) = to_oklch(a), to_oklch(b)
        if C1 < 1e-4:
            h1 = h2
        if C2 < 1e-4:
            h2 = h1
        return from_oklch(L1 + (L2 - L1) * k, C1 + (C2 - C1) * k, _hue_lerp(h1, h2, k))
    if space == "hsl":
        (h1, s1, l1), (h2, s2, l2) = to_hsl(a), to_hsl(b)
        return from_hsl(_hue_lerp(h1, h2, k), s1 + (s2 - s1) * k, l1 + (l2 - l1) * k)
    if space == "linear":
        x, y = to_linear(a), to_linear(b)
        return to_hex(*(_gam(p + (q - p) * k) for p, q in zip(x, y)))
    x, y = rgb(a), rgb(b)
    return to_hex(*(p + (q - p) * k for p, q in zip(x, y)))


def gradient(stops: Sequence[ColorLike], n: int, space: str = "oklab") -> list[str]:
    """``n`` colours evenly through ``stops`` (two or more), ends included."""
    if len(stops) < 2:
        raise HearthValueError("a gradient needs at least two colours")
    if n < 2:
        return [_hex(stops[0])][:max(n, 0)]
    out = []
    for i in range(n):
        t = i / (n - 1) * (len(stops) - 1)
        j = min(int(t), len(stops) - 2)
        out.append(mix(stops[j], stops[j + 1], t - j, space))
    return out


def distance(a: ColorLike, b: ColorLike) -> float:
    """How different two colours look (OKLab distance: about 0.02 is just noticeable, 1 is
    black to white)."""
    return math.dist(to_oklab(a), to_oklab(b))


def nearest(c: ColorLike, choices: "Iterable[ColorLike] | Mapping[str, ColorLike]") -> str:
    """The closest-looking colour in ``choices`` (the key, if ``choices`` is a mapping)."""
    items = list(choices.items()) if isinstance(choices, Mapping) else [(x, x) for x in choices]
    if not items:
        raise HearthValueError("nearest() needs at least one colour to choose from")
    target = to_oklab(c)
    key, _ = min(items, key=lambda kv: math.dist(target, to_oklab(kv[1])))
    return key if isinstance(choices, Mapping) else _hex(key)


# ===================================================================== adjusting
def _clamp01(v: float) -> float:
    return min(1.0, max(0.0, v))


def lighten(c: ColorLike, amount: float = 0.1) -> str:
    """Lighter by ``amount`` of OKLCH lightness (0-1), keeping its hue."""
    L, C, h = to_oklch(c)
    return from_oklch(_clamp01(L + amount), C, h)


def darken(c: ColorLike, amount: float = 0.1) -> str:
    """Darker by ``amount`` of OKLCH lightness, keeping its hue."""
    return lighten(c, -amount)


def saturate(c: ColorLike, amount: float = 0.25) -> str:
    """More colourful: chroma times ``1 + amount``."""
    L, C, h = to_oklch(c)
    return from_oklch(L, C * (1 + amount), h)


def desaturate(c: ColorLike, amount: float = 0.25) -> str:
    """Greyer: chroma times ``1 - amount`` (1 = grey)."""
    L, C, h = to_oklch(c)
    return from_oklch(L, C * max(0.0, 1 - amount), h)


def rotate(c: ColorLike, degrees: float) -> str:
    """The hue turned by ``degrees`` round the OKLCH wheel."""
    L, C, h = to_oklch(c)
    return from_oklch(L, C, h + degrees)


#: Hues that read as warm (golden light) and cool (blue-violet shadow), in OKLCH degrees.
WARM_HUE, COOL_HUE = 90.0, 275.0


def _toward(h: float, target: float, degrees: float) -> float:
    d = (target - h + 180) % 360 - 180
    return (h + math.copysign(min(abs(d), abs(degrees)), d)) % 360


def warm(c: ColorLike, degrees: float = 15.0) -> str:
    """Hue moved up to ``degrees`` toward warm gold (never past it)."""
    L, C, h = to_oklch(c)
    return from_oklch(L, C, _toward(h, WARM_HUE, degrees))


def cool(c: ColorLike, degrees: float = 15.0) -> str:
    """Hue moved up to ``degrees`` toward cool blue-violet (never past it)."""
    L, C, h = to_oklch(c)
    return from_oklch(L, C, _toward(h, COOL_HUE, degrees))


def grayscale(c: ColorLike) -> str:
    """The grey with the same OKLab lightness."""
    return from_oklab(to_oklab(c)[0], 0.0, 0.0)


def invert(c: ColorLike) -> str:
    r, g, b = rgb(c)
    return to_hex(255 - r, 255 - g, 255 - b)


# ======================================================================= shading
class Tones(NamedTuple):
    """Three tones of one colour, as the heroes are shaded: the lit side, the colour itself, the shadow."""
    light: str
    base: str
    shadow: str


def ramp(c: ColorLike, n: int = 5, spread: float = 0.42, hue_shift: float = 24.0, chroma: float = 0.1) -> list[str]:
    """``n`` shades of a colour, darkest first, with the colour itself in the middle (for odd ``n``).

    Like a painter's shading rather than adding black and white: shadows turn toward cool
    blue-violet and keep their colour, highlights turn toward warm yellow and soften.

    :param spread: how far the ends are from the base in lightness (0-1 overall)
    :param hue_shift: how far, in degrees, the darkest and lightest shades turn
    :param chroma: how much the highlights soften and the shadows deepen (0 = not at all)
    """
    if n < 1:
        raise HearthValueError("a ramp needs at least one colour")
    if n == 1:
        return [_hex(c)]
    L, C, h = to_oklch(c)
    mid = (n - 1) / 2
    out = []
    for i in range(n):
        t = (i - mid) / mid                       # -1 darkest … 0 base … +1 lightest
        if t < 0:                                 # shadow: darker, cooler, a little richer
            Li = L + t * min(spread / 2, max(0.0, L - 0.04))
            hi = _toward(h, COOL_HUE, hue_shift * -t) if C > 0.01 else h
            Ci = C * (1 - chroma * t * 0.5)
        else:                                     # light: lighter, warmer, softer
            Li = L + t * min(spread / 2, max(0.0, 0.985 - L))
            hi = _toward(h, WARM_HUE, hue_shift * t) if C > 0.01 else h
            Ci = C * (1 - chroma * t)
        out.append(_hex(c) if abs(t) < 1e-9 else from_oklch(Li, Ci, hi))
    return out


def tones(c: ColorLike, spread: float = 0.28, hue_shift: float = 18.0) -> Tones:
    """Light, base and shadow tones of a colour (a three-step :func:`ramp`)."""
    shadow, base, light = ramp(c, 3, spread, hue_shift)
    return Tones(light, base, shadow)


# ====================================================================== harmonies
HARMONIES = {
    "complementary": (0, 180),
    "analogous": (-30, 0, 30),
    "triadic": (0, 120, 240),
    "split": (0, 150, 210),
    "square": (0, 90, 180, 270),
    "tetradic": (0, 60, 180, 240),
}


def harmony(c: ColorLike, kind: str = "complementary") -> list[str]:
    """Colours that go with ``c`` by turning its hue round the OKLCH wheel (``c`` comes first,
    or in the middle for ``analogous``). ``kind`` is one of :data:`HARMONIES`."""
    if kind not in HARMONIES:
        raise HearthValueError(f"unknown harmony {kind!r}", hint=f"one of {', '.join(HARMONIES)}")
    return [_hex(c) if d == 0 else rotate(c, d) for d in HARMONIES[kind]]


# ======================================================================= contrast
def luminance(c: ColorLike) -> float:
    """Relative luminance (WCAG): 0 for black, 1 for white."""
    r, g, b = to_linear(c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: ColorLike, b: ColorLike) -> float:
    """The WCAG contrast ratio, from 1 (the same) to 21 (black on white)."""
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


#: Contrast ratios WCAG asks for: (normal text, large text).
LEVELS = {"AA": (4.5, 3.0), "AAA": (7.0, 4.5)}


def meets(fg: ColorLike, bg: ColorLike, level: str = "AA", large: bool = False) -> bool:
    """Whether text in ``fg`` on ``bg`` is readable enough for WCAG ``level`` (``"AA"`` or ``"AAA"``)."""
    if level not in LEVELS:
        raise HearthValueError(f"unknown level {level!r}", hint="AA or AAA")
    return contrast(fg, bg) >= LEVELS[level][large]


def readable(bg: ColorLike, choices: Sequence[ColorLike] = ("#000000", "#ffffff"), level: str | None = None) -> str:
    """The choice that reads best on ``bg``. With a ``level``, if none of them reach it, the best
    one is lightened or darkened until it does, or as far as it can (a mid-grey can't reach AAA)."""
    best = max(choices, key=lambda c: contrast(c, bg))
    if level is None or meets(best, bg, level):
        return _hex(best)
    step = 0.02 if luminance(bg) < 0.18 else -0.02
    c = _hex(best)
    for _ in range(60):
        c = lighten(c, step)
        if meets(c, bg, level):
            break
    return c


# ====================================================================== seeing it
_SIM = {   # Machado, Oliveira & Fernandes (2009), full severity, in linear RGB
    "protanopia": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
    "deuteranopia": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    "tritanopia": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602),
                   (0.004733, 0.691367, 0.303900)),
}
VISION = tuple(_SIM) + ("achromatopsia",)


def simulate(c: ColorLike, vision: str) -> str:
    """How ``c`` looks with a colour-vision deficiency: ``protanopia`` (no red cones),
    ``deuteranopia`` (no green; the most common), ``tritanopia`` (no blue) or ``achromatopsia``
    (no colour at all)."""
    if vision == "achromatopsia":
        y = _gam(luminance(c))
        return to_hex(y, y, y)
    if vision not in _SIM:
        raise HearthValueError(f"unknown vision {vision!r}", hint=f"one of {', '.join(VISION)}")
    lin = to_linear(c)
    return to_hex(*(_gam(_clamp01(sum(m * v for m, v in zip(row, lin)))) for row in _SIM[vision]))


# How the colour lost to each deficiency is moved into channels that are still seen (Fidaner et al.)
_SHIFT = {"protanopia": ((0, 0, 0), (0.7, 1, 0), (0.7, 0, 1)),
          "deuteranopia": ((0, 0, 0), (0.7, 1, 0), (0.7, 0, 1)),
          "tritanopia": ((1, 0, 0.7), (0, 1, 0.7), (0, 0, 0))}


def daltonize(c: ColorLike, vision: str, amount: float = 1.0) -> str:
    """``c`` changed so that colours a person with ``vision`` (``protanopia``, ``deuteranopia`` or
    ``tritanopia``) confuses become easier to tell apart: what they can't see is moved into what
    they can. ``amount`` from 0 (unchanged) to 1. Use it on a game's palette, not on text."""
    if vision not in _SHIFT:
        raise HearthValueError(f"daltonize works for {', '.join(_SHIFT)}, not {vision!r}", value=vision)
    if not 0 <= amount <= 1:
        raise HearthValueError(f"amount must be 0 to 1, got {amount!r}", value=amount)
    have = [v / 255 for v in rgb(c)]
    sim = [v / 255 for v in rgb(simulate(c, vision))]
    err = [a - b for a, b in zip(have, sim)]
    out = [_clamp01(v + amount * sum(m * e for m, e in zip(row, err))) for v, row in zip(have, _SHIFT[vision])]
    return to_hex(*(v * 255 for v in out))


def aid_palette(colors: "Mapping[str, ColorLike] | Iterable[ColorLike]", vision: str, threshold: float = 0.08,
                rounds: int = 4) -> "dict[str, str] | list[str]":
    """A palette changed so ``vision`` (``protanopia``, ``deuteranopia`` or ``tritanopia``) can
    tell its colours apart: for each pair that sight confuses (but normal sight doesn't), one of
    the two is moved, trying :func:`daltonize` at several strengths and lighter and darker
    shades, and keeping whichever is furthest from every other colour as that sight sees them,
    so no new pair is made confusable. Colours that weren't confused stay as they were.
    Returns the same shape it was given (a dict, or a list)."""
    if vision not in _SHIFT:
        raise HearthValueError(f"aid_palette works for {', '.join(_SHIFT)}, not {vision!r}", value=vision)
    as_map = isinstance(colors, Mapping)
    keys = list(colors) if as_map else list(range(len(list(colors))))
    orig = [_hex(colors[k]) for k in keys] if as_map else [_hex(c) for c in colors]
    cur = list(orig)
    lab = [to_oklab(c) for c in orig]
    sims = [to_oklab(simulate(c, vision)) for c in cur]
    n = len(cur)

    def apart(i: int, s: tuple) -> float:
        """How far a colour seen as ``s`` would be from the others that normal sight tells from ``i``."""
        return min((math.dist(s, sims[j]) for j in range(n) if j != i and math.dist(lab[i], lab[j]) >= threshold),
                   default=math.inf)

    for _ in range(max(1, rounds)):
        pairs = sorted(((math.dist(sims[i], sims[j]), i, j) for i in range(n) for j in range(i + 1, n)
                        if math.dist(lab[i], lab[j]) >= threshold and math.dist(sims[i], sims[j]) < threshold))
        if not pairs:
            break
        moved = False
        for _, i, j in pairs:
            if math.dist(sims[i], sims[j]) >= threshold:
                continue                                    # fixed by an earlier move
            best = None
            for k in (i, j):
                L, A, B = lab[k]
                tries = [daltonize(orig[k], vision, a) for a in (0.35, 0.7, 1.0)]
                tries += [from_oklab(min(1.0, max(0.0, L + d)), A, B) for d in (-0.2, -0.12, 0.12, 0.2)]
                tries += [from_oklab(min(1.0, max(0.0, to_oklab(c)[0] + d)), *to_oklab(c)[1:])
                          for c in tries[:3] for d in (-0.1, 0.1)]
                for c in tries:
                    s = to_oklab(simulate(c, vision))
                    gain = apart(k, s)
                    change = math.dist(to_oklab(c), lab[k])
                    score = min(gain, threshold * 2) - 0.25 * change
                    if gain >= threshold and (best is None or score > best[0]):
                        best = (score, k, c, s)
            if best is not None:
                _, k, c, s = best
                cur[k], sims[k] = c, s
                moved = True
        if not moved:
            break
    return dict(zip(keys, cur)) if as_map else cur


def boost_contrast(c: ColorLike, amount: float = 0.35) -> str:
    """``c`` pushed away from middle lightness and made more vivid: a high-contrast palette."""
    if not 0 <= amount <= 1:
        raise HearthValueError(f"amount must be 0 to 1, got {amount!r}", value=amount)
    L, C, h = to_oklch(c)
    L = min(1.0, max(0.0, 0.5 + (L - 0.5) * (1 + amount * 1.5)))
    return from_oklch(L, min(0.37, C * (1 + amount)), h)


def confusable(colors: "Iterable[ColorLike] | Mapping[str, ColorLike]", vision: str = "deuteranopia",
               threshold: float = 0.06) -> list[tuple[str, str]]:
    """Pairs of colours that look nearly the same with ``vision`` (but not with normal sight)."""
    items = list(colors.items()) if isinstance(colors, Mapping) else [(_hex(x), x) for x in colors]
    seen = [(k, to_oklab(simulate(v, vision)), to_oklab(v)) for k, v in items]
    out = []
    for i, (k1, s1, n1) in enumerate(seen):
        for k2, s2, n2 in seen[i + 1:]:
            if math.dist(s1, s2) < threshold <= math.dist(n1, n2):
                out.append((k1, k2))
    return out


# ======================================================================= palettes
class Palette:
    """Named colours in order: a sprite's palette, a theme, a chart's series colours.

    >>> p = Palette({"skin": "#f2c29a", "tunic": "#e04a1a"})
    >>> p.add_ramp("tunic", 3)          # adds tunic_1 (shadow) and tunic_3 (light) round it
    ['tunic_1', 'tunic', 'tunic_3']
    >>> p.nearest("#d84020")
    'tunic'
    """

    def __init__(self, colors: "Mapping[str, ColorLike] | Iterable[ColorLike] | None" = None):
        self._c: dict[str, str] = {}
        if isinstance(colors, Mapping):
            for k, v in colors.items():
                self[k] = v
        elif colors is not None:
            for i, v in enumerate(colors):
                self[str(i)] = v

    def __getitem__(self, name: str) -> str:
        return self._c[name]

    def __setitem__(self, name: str, color: ColorLike) -> None:
        self._c[name] = _hex(color)

    def __delitem__(self, name: str) -> None:
        del self._c[name]

    def __contains__(self, name: object) -> bool:
        return name in self._c

    def __iter__(self) -> Iterator[str]:
        return iter(self._c)

    def __len__(self) -> int:
        return len(self._c)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Palette) and other._c == self._c

    def __repr__(self) -> str:
        return f"Palette({self._c!r})"

    def items(self):
        return self._c.items()

    def names(self) -> list[str]:
        return list(self._c)

    def colors(self) -> list[str]:
        return list(self._c.values())

    def to_dict(self) -> dict[str, str]:
        return dict(self._c)

    def nearest(self, c: ColorLike) -> str:
        """The name of the closest-looking colour."""
        return nearest(c, self._c)

    def add_ramp(self, name: str, n: int = 3, **ramp_args) -> list[str]:
        """Shades round the colour called ``name``, added as ``name_1`` (darkest) … ``name_n``,
        with the middle one being ``name`` itself. Returns the new names, darkest first."""
        shades = ramp(self._c[name], n, **ramp_args)
        names = []
        for i, c in enumerate(shades, 1):
            k = name if (n % 2 and i == (n + 1) // 2) else f"{name}_{i}"
            if k != name:
                self._c[k] = c
            names.append(k)
        return names

    def sorted(self, by: str = "lightness") -> "Palette":
        """A copy ordered by ``lightness``, ``hue`` or ``chroma``."""
        keys = {"lightness": lambda kv: to_oklch(kv[1])[0], "chroma": lambda kv: to_oklch(kv[1])[1],
                "hue": lambda kv: (to_oklch(kv[1])[1] < 0.02, to_oklch(kv[1])[2])}
        if by not in keys:
            raise HearthValueError(f"can't sort by {by!r}", hint="lightness, hue or chroma")
        return Palette(dict(sorted(self._c.items(), key=keys[by])))

    def simulate(self, vision: str) -> "Palette":
        """The palette as someone with ``vision`` sees it (see :func:`simulate`)."""
        return Palette({k: simulate(v, vision) for k, v in self._c.items()})

    def confusable(self, vision: str = "deuteranopia", threshold: float = 0.06) -> list[tuple[str, str]]:
        return confusable(self._c, vision, threshold)


__all__ = ["rgb", "to_hex", "to_linear", "to_oklab", "from_oklab", "to_oklch", "from_oklch", "to_hsl", "from_hsl",
           "to_hsv", "from_hsv", "mix", "gradient", "distance", "nearest", "lighten", "darken", "saturate",
           "desaturate", "rotate", "warm", "cool", "grayscale", "invert", "WARM_HUE", "COOL_HUE", "Tones", "ramp",
           "tones", "HARMONIES", "harmony", "luminance", "contrast", "LEVELS", "meets", "readable", "VISION",
           "simulate", "confusable", "Palette", "SPACES"]
