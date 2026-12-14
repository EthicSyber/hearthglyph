"""Kindle, the hearthglyph mascot, as animated pixel art.

Kindle is drawn with :func:`hearthglyph.term.pixels.draw_pixels` (two pixels per cell). The
animation is a function of time alone, so it's the same at any frame rate and easy to test:

* the flame tips flicker between shapes and colours
* the body glows a little brighter and dimmer
* Kindle bobs up and down by one pixel
* the eyes blink every few seconds
"""
from __future__ import annotations

import math

from ..term.buffer import Surface
from ..term.pixels import draw_pixels

# Left halves (10 pixels); each row is mirrored to make the full 20-pixel sprite.
_BODY = [
    "..OOoooyyy",
    "..OOooEEoy",
    "..ROOoEEoo",
    "..ROOooomo",
    "rrRROOooom",
    ".rRRROOOoo",
    "...RRROOOO",
    "....dRRROO",
    ".....dRRRR",
    ".....ddR..",
    ".....ddd..",
]

# Flame tips: rows above the body. Three shapes, flickered between.
_TIPS = [
    [".........Y", "........yY", "....o...yy", "....oo.yyy", "...oOo.yyy", "...oOooyyy", "...OOoyyyy"],
    ["..........", ".........Y", "....o...yy", "...oo..yyy", "...oOo.yyy", "...oOooyyy", "...OOoyyyy"],
    ["........Y.", "........yy", ".....o..yy", "....oo.yyy", "...oOooyyy", "...oOooyyy", "...OOoyyyy"],
]

WIDTH, HEIGHT = 20, len(_TIPS[0]) + len(_BODY) + 1   # +1 pixel of headroom for the bob

_BASE = {
    "Y": (255, 236, 170), "y": (255, 207, 90), "o": (255, 179, 107), "O": (255, 140, 66),
    "r": (255, 106, 42), "R": (224, 74, 26), "d": (150, 48, 20),
    "E": (255, 248, 220), "m": (140, 30, 16),
}


def _mirror(half: str) -> str:
    return half + half[::-1]


def frame(t: float) -> list[str]:
    """Kindle's pixels at time ``t`` (seconds)."""
    tips = _TIPS[int(t * 7 + math.sin(t * 3.1) * 2) % len(_TIPS)]
    rows = [_mirror(r) for r in tips + _BODY]
    blink = (t % 4.2) < 0.14
    if blink:
        rows = [r.replace("E", "y") for r in rows]
    return rows


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], k: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(round(x + (y - x) * k) for x, y in zip(a, b)))


def palette(t: float) -> dict[str, str]:
    """Kindle's colours at time ``t``: the body glow breathes, and the flame shimmers faster.

    Colours are blended towards white (brighter) or deep red (dimmer), never just darkened,
    so yellows stay yellow instead of turning olive.
    """
    glow = math.sin(t * 2.4)                      # -1..1, slow
    shimmer = 0.5 + 0.5 * math.sin(t * 11.0)      # 0..1, fast
    white, ember = (255, 255, 235), (150, 30, 10)
    out = {}
    for key, rgb in _BASE.items():
        if key in "Em":
            out[key] = _mix(rgb, rgb, 0)
        elif key in "Yy":
            out[key] = _mix(rgb, white, 0.45 * shimmer)
        elif glow >= 0:
            out[key] = _mix(rgb, white, 0.12 * glow)
        else:
            out[key] = _mix(rgb, ember, 0.10 * -glow)
    return out


def bob(t: float) -> int:
    """Vertical offset in pixels (0 or 1)."""
    return 1 if math.sin(t * 2.0) > 0.35 else 0


def draw_kindle(s: Surface, x: int, y: int, t: float, bg: str | None = None) -> None:
    """Draw Kindle with its top-left at cell ``x``, cell row ``y``, animated for time ``t``.

    Kindle takes :data:`WIDTH` × ``(HEIGHT + 1) // 2`` cells.
    """
    draw_pixels(s, x, y * 2 + bob(t), frame(t), palette(t), bg=bg)


__all__ = ["draw_kindle", "frame", "palette", "WIDTH", "HEIGHT"]
