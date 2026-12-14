"""Colors and styles.

``Color`` understands named ANSI colors, 256-color indexes, ``#rrggbb`` / ``#rgb``
hex and ``rgb(r,g,b)``. Any color can be emitted at any terminal depth: truecolor
is downsampled to the 256 palette or to the 16 basic colors automatically, so
games can use rich hex palettes and still look right on a basic terminal.

``Style`` is an immutable bundle of foreground, background, attributes and an
optional hyperlink. Styles combine with ``+`` (the right side wins).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ..errors import ColorError, StyleError

# --- color depths -----------------------------------------------------------
NO_COLOR = 0
BASIC = 16
EXTENDED = 256
TRUECOLOR = 1 << 24

ANSI_NAMES = ["black", "red", "green", "yellow", "blue", "magenta", "cyan", "white"]

# xterm default palette for the 16 basic colors (used for downsampling)
ANSI_RGB = [
    (0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0),
    (0, 0, 238), (205, 0, 205), (0, 205, 205), (229, 229, 229),
    (127, 127, 127), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
]

_CUBE = [0, 95, 135, 175, 215, 255]

_EXTRA_NAMES = {
    "grey": 8, "gray": 8, "bright_black": 8,
    "orange": "#ff8c1a", "ember": "#ff7a2f", "ash": "#8a8580", "soot": "#2b2624",
    "gold": "#e8b64c", "crimson": "#c0392b", "parchment": "#f4ecd8", "forest": "#2e7d32",
    "sky": "#5fafff", "violet": "#9b6bdf", "pink": "#ff6fa8", "brown": "#8b5a2b",
}


def _nearest_cube(v: int) -> int:
    return min(range(6), key=lambda i: abs(_CUBE[i] - v))


def rgb_to_256(r: int, g: int, b: int) -> int:
    ri, gi, bi = _nearest_cube(r), _nearest_cube(g), _nearest_cube(b)
    cube = (_CUBE[ri], _CUBE[gi], _CUBE[bi])
    cube_idx = 16 + 36 * ri + 6 * gi + bi
    avg = (r + g + b) // 3
    gray_i = max(0, min(23, round((avg - 8) / 10)))
    gray = 8 + 10 * gray_i
    if _dist((r, g, b), (gray, gray, gray)) < _dist((r, g, b), cube):
        return 232 + gray_i
    return cube_idx


def index_to_rgb(i: int) -> tuple[int, int, int]:
    if i < 16:
        return ANSI_RGB[i]
    if i < 232:
        i -= 16
        return _CUBE[i // 36], _CUBE[(i // 6) % 6], _CUBE[i % 6]
    v = 8 + 10 * (i - 232)
    return v, v, v


def _dist(a, b) -> float:
    # "redmean" weighted distance - cheap and perceptually decent
    rm = (a[0] + b[0]) / 2
    dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return (2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db


def rgb_to_16(r: int, g: int, b: int) -> int:
    return min(range(16), key=lambda i: _dist((r, g, b), ANSI_RGB[i]))


@dataclass(frozen=True, slots=True)
class Color:
    """A terminal color. ``kind`` is one of ``ansi``, ``index``, ``rgb``, ``default``."""
    kind: str
    value: object = None

    @staticmethod
    @lru_cache(maxsize=1024)
    def parse(spec: "str | int | tuple | Color") -> "Color":
        """Make a Color from a name (``red``, ``bright_blue``, ``ember``), ``#hex``, ``rgb(r,g,b)``,
        a 0-255 index or an ``(r, g, b)`` tuple. Raises :class:`ColorError`."""
        if isinstance(spec, Color):
            return spec
        if isinstance(spec, int):
            if not 0 <= spec <= 255:
                raise ColorError(f"color index out of range: {spec}", hint="use 0-255", value=spec)
            return Color("ansi", spec) if spec < 16 else Color("index", spec)
        if isinstance(spec, tuple):
            if len(spec) != 3 or not all(isinstance(c, int) and 0 <= c <= 255 for c in spec):
                raise ColorError(f"bad rgb tuple: {spec!r}", hint="three ints 0-255", value=spec)
            return Color("rgb", tuple(spec))
        if not isinstance(spec, str):
            raise ColorError(f"can't make a color from {type(spec).__name__}", value=spec)
        s = spec.strip().lower()
        if s == "default":
            return Color("default")
        if s.startswith("#"):
            h = s[1:]
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            if len(h) != 6 or not re.fullmatch(r"[0-9a-f]{6}", h):
                raise ColorError(f"bad hex color: {spec!r}", hint="use #rgb or #rrggbb", value=spec)
            return Color("rgb", (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
        m = re.fullmatch(r"rgb\((\d+),\s*(\d+),\s*(\d+)\)", s)
        if m:
            return Color("rgb", tuple(min(255, int(x)) for x in m.groups()))
        if s.isdigit():
            return Color.parse(int(s))
        if s.startswith("color") and s[5:].isdigit():
            return Color.parse(int(s[5:]))
        bright = s.startswith("bright_")
        base = s[7:] if bright else s
        if base in ANSI_NAMES:
            return Color("ansi", ANSI_NAMES.index(base) + (8 if bright else 0))
        if s in _EXTRA_NAMES:
            return Color.parse(_EXTRA_NAMES[s])
        raise ColorError(f"unknown color: {spec!r}", value=spec,
                         hint="use a name like 'red', 'bright_blue', 'ember', a #hex value, rgb(r,g,b) or 0-255")

    def rgb(self) -> tuple[int, int, int] | None:
        """The colour as ``(r, g, b)`` (palette colours use the xterm defaults); None for ``default``."""
        if self.kind == "rgb":
            return self.value  # type: ignore[return-value]
        if self.kind in ("ansi", "index"):
            return index_to_rgb(self.value)  # type: ignore[arg-type]
        return None

    @lru_cache(maxsize=4096)
    def params(self, background: bool, depth: int) -> str:
        """SGR parameter string for this color at a given color depth."""
        if depth == NO_COLOR:
            return ""
        if self.kind == "default":
            return "49" if background else "39"
        kind, value = self.kind, self.value
        if kind == "rgb" and depth < TRUECOLOR:
            kind, value = ("index", rgb_to_256(*value)) if depth >= EXTENDED else ("ansi", rgb_to_16(*value))
        if kind == "index" and depth < EXTENDED:
            kind, value = "ansi", rgb_to_16(*index_to_rgb(value))
        if kind == "ansi":
            i = value
            if i < 8:
                return str((40 if background else 30) + i)
            return str((100 if background else 90) + i - 8)
        if kind == "index":
            return f"{48 if background else 38};5;{value}"
        r, g, b = value
        return f"{48 if background else 38};2;{r};{g};{b}"

    def blend(self, other: "Color", t: float) -> "Color":
        """Linear blend toward ``other`` (0 = self, 1 = other)."""
        a, b = self.rgb() or (0, 0, 0), other.rgb() or (0, 0, 0)
        return Color("rgb", tuple(round(x + (y - x) * t) for x, y in zip(a, b)))


# --- attributes ---------------------------------------------------------------
BOLD, DIM, ITALIC, UNDERLINE, BLINK, REVERSE, HIDDEN, STRIKE = (1 << i for i in range(8))
_ATTR_SGR = {BOLD: "1", DIM: "2", ITALIC: "3", UNDERLINE: "4", BLINK: "5", REVERSE: "7", HIDDEN: "8", STRIKE: "9"}
ATTR_NAMES = {
    "bold": BOLD, "b": BOLD, "dim": DIM, "faint": DIM, "italic": ITALIC, "i": ITALIC,
    "underline": UNDERLINE, "u": UNDERLINE, "blink": BLINK, "reverse": REVERSE,
    "invert": REVERSE, "hidden": HIDDEN, "conceal": HIDDEN, "strike": STRIKE, "s": STRIKE,
}


@dataclass(frozen=True, slots=True)
class Style:
    fg: Color | None = None
    bg: Color | None = None
    attrs: int = 0
    link: str | None = None

    def __add__(self, other: "Style | str | None") -> "Style":
        if other is None:
            return self
        if isinstance(other, str):
            other = Style.parse(other)
        return Style(
            other.fg if other.fg is not None else self.fg,
            other.bg if other.bg is not None else self.bg,
            self.attrs | other.attrs,
            other.link if other.link is not None else self.link,
        )

    @staticmethod
    @lru_cache(maxsize=2048)
    def parse(spec: str) -> "Style":
        """Parse e.g. ``"bold #ff8800 on blue"``, ``"red underline"``, ``"link=https://..."``.

        Raises :class:`~hearthglyph.errors.StyleError` (or ``ColorError``) for
        unknown words, which lets markup treat things like ``[A]`` as literal text.
        """
        fg = bg = None
        attrs = 0
        link = None
        tokens = spec.replace(",", " ").split()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            low = tok.lower()
            if low in ATTR_NAMES:
                attrs |= ATTR_NAMES[low]
            elif low == "on":
                i += 1
                if i >= len(tokens):
                    raise StyleError("'on' needs a color after it", value=spec)
                try:
                    bg = Color.parse(tokens[i])
                except ColorError as e:
                    raise StyleError(f"unknown background {tokens[i]!r} in {spec!r}", cause=e, value=spec) from e
            elif low.startswith("on_"):
                bg = Color.parse(tok[3:])
            elif low.startswith("link="):
                link = tok[5:]
            elif low in ("none", "normal", "plain"):
                pass
            else:
                try:
                    fg = Color.parse(tok)
                except ColorError as e:
                    raise StyleError(f"unknown style word {tok!r} in {spec!r}", cause=e, value=spec,
                                     hint="attributes: bold dim italic underline blink reverse strike; "
                                          "colours: names, #hex, 0-255; 'on <colour>' for background") from e
            i += 1
        return Style(fg, bg, attrs, link)

    @lru_cache(maxsize=4096)
    def sgr(self, depth: int = TRUECOLOR) -> str:
        """Full escape sequence that resets and then applies this style."""
        parts = ["0"]
        for bit, code in _ATTR_SGR.items():
            if self.attrs & bit:
                parts.append(code)
        if self.fg is not None:
            p = self.fg.params(False, depth)
            if p:
                parts.append(p)
        if self.bg is not None:
            p = self.bg.params(True, depth)
            if p:
                parts.append(p)
        return "\x1b[" + ";".join(parts) + "m"

    def with_(self, fg=None, bg=None, attrs: int = 0) -> "Style":
        """A copy with a different fg/bg and extra attribute bits."""
        return Style(
            Color.parse(fg) if fg is not None else self.fg,
            Color.parse(bg) if bg is not None else self.bg,
            self.attrs | attrs, self.link,
        )

    @property
    def is_plain(self) -> bool:
        """True when the style changes nothing."""
        return self.fg is None and self.bg is None and not self.attrs and self.link is None


Style.NONE = Style()  # type: ignore[attr-defined]


def style(spec: "Style | str | None") -> Style:
    """Coerce a ``Style``, style string or ``None`` into a ``Style``."""
    if spec is None:
        return Style.NONE  # type: ignore[attr-defined]
    if isinstance(spec, Style):
        return spec
    if not isinstance(spec, str):
        raise StyleError(f"expected a Style or style string, got {type(spec).__name__}", value=spec)
    return Style.parse(spec)
