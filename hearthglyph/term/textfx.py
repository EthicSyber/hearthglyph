"""Text with effects, for dialogue and titles: typed out letter by letter, waving, shaking,
pulsing, in rainbow colours or decoding itself, all written as markup.

Effect tags sit alongside the usual style tags and close the same way::

    line = EffectText("Hello! [wave]Welcome[/] to [bold #ffcf5a][pulse]Hearthstead[/][/]. "
                      "[pause=0.4][shake]Something's wrong...[/]", cps=40)
    line.update(dt)                      # each tick: types on, and moves the effects
    line.draw(s, 2, 1, width=40)         # wrapped at 40 columns

=================  ==============================================================
``[wave]``         letters bob down and up (``[wave=2]`` twice as far) where there's room, and
                   ripple in brightness where lines are packed together
``[shake]``        the words jitter (``[shake=2]`` more)
``[pulse]``        the colour throbs towards white (``[pulse=#ff5a4a]`` another colour)
``[rainbow]``      letters cycle through the hues
``[scramble]``     letters arrive as noise and settle
``[mark]``         a highlighter stroke drawn in behind the words (``[mark=#2a5a2a]`` its colour)
``[shine]``        a bright band sweeps across the words now and then
``[glow]``         the background breathes softly (``[glow=#5a3a8a]`` its colour)
``[glitch]``       now and then the words tear: letters turn to noise, split red and cyan, jump
``[pause=0.5]``    typing stops for half a second here
``[speed=0.5]``    types at half speed until it closes (``[speed=2]`` twice as fast)
=================  ==============================================================

Terminal letters move by whole cells, so waving needs room: it moves letters down into the
row below when the text is one line, or when ``spacing`` leaves a gap between lines; in packed
paragraphs it ripples their brightness instead.

Typing pauses a little after commas and longer after full stops. :meth:`EffectText.skip`
finishes it at once (the usual first press of a key in a conversation), ``on_char`` hears each
letter as it appears (for a typing blip), and :attr:`EffectText.done` says it's all out. Reduced
motion keeps the letters still (no waving, shaking or scrambling). :func:`draw_effects` draws a
title in one call, fully typed.
"""
from __future__ import annotations

import colorsys
import math
import re
from dataclasses import dataclass
from typing import Any, Callable

from ..errors import HearthValueError
from .buffer import Surface
from .color import Color, Style, style as to_style
from .width import char_width

_TAG = re.compile(r"\[\[|\[(/?)([^\[\]\n]*)\]")

#: The effect tags, and the value each takes when none is given.
EFFECTS: dict[str, float | str] = {"wave": 1.0, "shake": 1.0, "pulse": "#ffffff", "rainbow": 1.0, "scramble": 1.0,
                                   "mark": "#6a5a1a", "shine": 1.0, "glow": "#5a3a8a", "glitch": 1.0}

#: Effects that colour the background, so spaces inside them are drawn too.
_BACKED = ("mark", "glow")

#: How long typing waits after these characters (when a space or the end follows), in seconds.
PAUSES: dict[str, float] = {".": 0.28, "!": 0.28, "?": 0.28, "…": 0.35, ",": 0.12, ";": 0.16, ":": 0.16,
                            "\u2014": 0.12}

_NOISE = "!#$%&*+<=>?@^~0123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghkmnpqrstuvwxyz"


@dataclass
class Glyph:
    """One character: its style, its effects (name → value), and when it appears."""
    char: str
    style: Style
    effects: tuple[tuple[str, Any], ...]
    at: float = 0.0
    width: int = 1
    run: int = 0          # glyphs in a row with the same effects share a run (they shake together)


def parse_effects(text: str, base: "Style | str | None" = None, cps: float = 40.0,
                  pauses: "dict[str, float] | None" = None) -> list[Glyph]:
    """Turn effect markup into :class:`Glyph` s, each with the moment it's typed (at ``cps``
    characters a second, slowed and paused as the markup and ``pauses`` say)."""
    if cps <= 0:
        raise HearthValueError("cps must be more than 0", value=cps)
    pauses = PAUSES if pauses is None else pauses
    base_style = to_style(base)
    stack: list[tuple[str, Any]] = []                # ("style", Style) / ("effect", name, value) / ("speed", k)
    glyphs: list[Glyph] = []
    clock = 0.0
    pending = 0.0                                    # a pause waiting for the next letter

    def current() -> tuple[Style, tuple, float]:
        st, fx, speed = base_style, [], 1.0
        for item in stack:
            if item[0] == "style":
                st = st + item[1]
            elif item[0] == "effect":
                fx = [f for f in fx if f[0] != item[1]] + [(item[1], item[2])]
            elif item[0] == "speed":
                speed *= item[1]
        return st, tuple(fx), speed

    run = [0, ()]

    def emit(chunk: str) -> None:
        nonlocal clock, pending
        st, fx, speed = current()
        if chunk and fx != run[1]:
            run[0] += 1
            run[1] = fx
        for ch in chunk:
            clock += pending
            pending = 0.0
            glyphs.append(Glyph(ch, st, fx, clock, max(1, char_width(ch)) if ch != "\n" else 0, run[0]))
            clock += 1.0 / (cps * speed)
            if ch in pauses:
                pending = pauses[ch]                 # only if more follows a space (checked below)

    pos = 0
    for m in _TAG.finditer(text):
        emit(text[pos:m.start()])
        pos = m.end()
        if m.group(0) == "[[":
            emit("[")
            continue
        closing, body = m.group(1), m.group(2).strip()
        name, _, value = body.partition("=")
        name = name.strip().lower()
        if closing:
            if stack:
                for i in range(len(stack) - 1, -1, -1):       # [/wave] closes the wave; [/] the latest
                    if not name or (stack[i][0] == "effect" and stack[i][1] == name) or \
                            (stack[i][0] == name):
                        del stack[i]
                        break
                else:
                    stack.pop()
            continue
        if name == "pause":
            pending += _number(value, 0.5, body)
            continue
        if name == "speed":
            k = _number(value, 1.0, body)
            if k <= 0:
                raise HearthValueError(f"[{body}]: speed must be more than 0")
            stack.append(("speed", k))
            continue
        if name in EFFECTS:
            default = EFFECTS[name]
            if isinstance(default, str):
                stack.append(("effect", name, value.strip() or default))
            else:
                stack.append(("effect", name, _number(value, float(default), body)))
            continue
        try:
            st = Style.parse(body) if body else None
        except HearthValueError:
            st = None
        if st is None:
            emit(m.group(0))                         # not a tag: the brackets are text
        else:
            stack.append(("style", st))
    emit(text[pos:])
    # a pause after punctuation only counts when a space or a line break follows it
    for i, g in enumerate(glyphs[:-1]):
        if g.char in pauses and glyphs[i + 1].char not in (" ", "\n"):
            gap = glyphs[i + 1].at - g.at - 1.0 / cps
            if gap > 0:
                for later in glyphs[i + 1:]:
                    later.at -= min(gap, pauses[g.char])
    return glyphs


def _number(value: str, default: float, body: str) -> float:
    if not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        raise HearthValueError(f"[{body}] needs a number", value=value) from None


def layout(glyphs: list[Glyph], width: int | None = None) -> list[tuple[int, int]]:
    """``(column, row)`` for each glyph, wrapping between words at ``width`` columns."""
    out: list[tuple[int, int]] = []
    col = row = 0
    i, n = 0, len(glyphs)
    while i < n:
        g = glyphs[i]
        if g.char == "\n":
            out.append((col, row))
            col, row = 0, row + 1
            i += 1
            continue
        if g.char == " ":
            out.append((col, row))
            col += 1
            i += 1
            continue
        j, w = i, 0                                       # a word: wrap it whole if it fits on a line
        while j < n and glyphs[j].char not in (" ", "\n"):
            w += glyphs[j].width
            j += 1
        if width is not None and col > 0 and col + w > width:
            col, row = 0, row + 1
        for k in range(i, j):
            if width is not None and col + glyphs[k].width > width and col > 0:
                col, row = 0, row + 1                     # a word longer than the line breaks anywhere
            out.append((col, row))
            col += glyphs[k].width
        i = j
    return out


class EffectText:
    """Effect markup typed out over time (see the module's notes for the tags).

    :param cps: letters a second (``None``: all there at once)
    :param base: the style under everything
    :param on_char: ``fn(char)`` as each letter (not space) appears, for a typing sound
    :param fade_in: seconds each letter takes to come up from dim, as it's typed
    :param seed: for the shaking and scrambling
    """

    def __init__(self, text: str, cps: float | None = 40.0, base: "Style | str | None" = None,
                 on_char: Callable[[str], Any] | None = None, fade_in: float = 0.12, seed: int = 0,
                 pauses: "dict[str, float] | None" = None):
        self.text = text
        self.cps = cps
        self.glyphs = parse_effects(text, base, cps or 1000.0, pauses)
        if cps is None:
            for g in self.glyphs:
                g.at = 0.0
        self.on_char, self.fade_in, self.seed = on_char, float(fade_in), seed
        self.t = 0.0
        self._heard = 0
        self._layout: tuple[int | None, list[tuple[int, int]]] | None = None

    # ---------------------------------------------------------------- time
    @property
    def length(self) -> float:
        """Seconds until the last letter is out."""
        return self.glyphs[-1].at if self.glyphs else 0.0

    @property
    def shown(self) -> int:
        """How many glyphs are out."""
        n = 0
        for g in self.glyphs:
            if g.at > self.t + 1e-9:
                break
            n += 1
        return n

    @property
    def done(self) -> bool:
        return self.shown >= len(self.glyphs)

    @property
    def plain(self) -> str:
        """The text without its tags."""
        return "".join(g.char for g in self.glyphs)

    def typed(self) -> str:
        """The plain text typed so far."""
        return "".join(g.char for g in self.glyphs[:self.shown])

    def update(self, dt: float) -> None:
        """Move on ``dt`` seconds: type on, and tell ``on_char`` about new letters."""
        self.t += dt
        self._hear()

    def skip(self) -> None:
        """Every letter out now (effects carry on)."""
        self.t = max(self.t, self.length)
        self._heard = len(self.glyphs)              # no burst of typing sounds

    def restart(self) -> None:
        self.t = 0.0
        self._heard = 0

    def _hear(self) -> None:
        n = self.shown
        if self.on_char is not None:
            for g in self.glyphs[self._heard:n]:
                if g.char.strip():
                    self.on_char(g.char)
        self._heard = max(self._heard, n)

    # ---------------------------------------------------------------- drawing
    def size(self, width: int | None = None) -> tuple[int, int]:
        """``(columns, rows)`` it takes, wrapped at ``width``."""
        pos = self._positions(width)
        if not pos:
            return 0, 0
        cols = max((c + g.width for (c, _), g in zip(pos, self.glyphs) if g.char not in (" ", "\n")), default=0)
        return cols, pos[-1][1] + 1

    def lines(self, width: int | None = None) -> list[str]:
        """The whole text as plain rows, wrapped at ``width`` (for sizing a box around it)."""
        rows: dict[int, list[str]] = {}
        for (c, r), g in zip(self._positions(width), self.glyphs):
            if g.char != "\n":
                row = rows.setdefault(r, [])
                row.extend(" " * (c - sum(char_width(ch) for ch in row)))
                row.append(g.char)
        return ["".join(rows.get(r, [])).rstrip() for r in range(max(rows, default=-1) + 1)]

    def _runs(self) -> tuple[dict[int, int], dict[int, int]]:
        """Where each run of the same effects starts, and how long it is."""
        if getattr(self, "_run_cache", None) is None or self._run_cache[0] is not self.glyphs:
            starts: dict[int, int] = {}
            lengths: dict[int, int] = {}
            for i, g in enumerate(self.glyphs):
                starts.setdefault(g.run, i)
                lengths[g.run] = lengths.get(g.run, 0) + 1
            self._run_cache = (self.glyphs, starts, lengths)
        return self._run_cache[1], self._run_cache[2]

    def _positions(self, width: int | None) -> list[tuple[int, int]]:
        if self._layout is None or self._layout[0] != width:
            self._layout = (width, layout(self.glyphs, width))
        return self._layout[1]

    def draw(self, s: Surface, x: int = 0, y: int = 0, width: int | None = None, spacing: int = 1,
             room: int | None = None) -> int:
        """Draw what's typed so far at ``(x, y)``, wrapped at ``width``, a line every ``spacing``
        rows (2 leaves room for waving between them); returns the rows used. ``room`` is how many
        rows a waving letter may drop (by default the gap between lines, or one below a single
        line; 0 inside a box keeps letters off its border)."""
        from .motion import reduce_motion
        still = reduce_motion()
        pos = self._positions(width)
        n = self.shown
        t = self.t
        rows = pos[-1][1] + 1 if pos else 0
        if room is None:                                                 # rows a letter may drop
            room = max(0, spacing - 1) if rows > 1 else max(1, spacing - 1)
        moved = []
        starts, lengths = self._runs()
        for i, (g, (c, r)) in enumerate(zip(self.glyphs, pos)):
            if i >= n:
                break
            if g.char == "\n" or (g.char == " " and not any(name in _BACKED for name, _ in g.effects)):
                continue
            ch, st, dx, dy = g.char, g.style, 0, 0
            age = t - g.at
            k_run = i - starts[g.run]                          # place in its run of the same effects
            for name, value in g.effects:
                if name == "wave":
                    phase = (1 - math.cos(t * 6.0 - i * 0.55)) / 2              # 0 to 1
                    if room and not still:
                        dy += round(phase * min(room, float(value)))
                    else:
                        st = Style(_mix(st.fg, "#ffffff", phase * 0.45), st.bg, st.attrs, st.link)
                elif name == "shake" and not still:
                    h = _hash(g.run, int(t * 14), self.seed)
                    if h < 0.45:
                        dx += (-1, 1)[int(h * 1000) % 2] * max(1, round(float(value)))
                elif name == "pulse":
                    k = (1 - math.cos(t * 2 * math.pi * 1.2)) / 2
                    st = Style(_mix(st.fg, str(value), k * 0.8), st.bg, st.attrs, st.link)
                elif name == "rainbow":
                    r_, g_, b_ = colorsys.hsv_to_rgb((t * 0.35 * float(value) - i * 0.06) % 1, 0.65, 1.0)
                    st = Style(Color("rgb", (int(r_ * 255), int(g_ * 255), int(b_ * 255))), st.bg, st.attrs, st.link)
                elif name == "scramble" and not still and age < 0.45 * float(value):
                    ch = _NOISE[int(_hash(i, int(t * 20), self.seed) * len(_NOISE))]
                elif name == "mark":                           # the stroke follows the typing, left to right
                    if still or age >= 0.08 + k_run * 0.025:
                        st = Style(st.fg, Color.parse(str(value)), st.attrs, st.link)
                elif name == "shine" and not still:
                    span = lengths[g.run] + 8
                    head = (t * 14 * float(value)) % (span + 20) - 4  # sweeps across, then rests a while
                    d = abs(k_run - head)
                    if d < 2.5:
                        st = Style(_mix(st.fg, "#ffffff", (1 - d / 2.5) * 0.9), st.bg, st.attrs | 1, st.link)
                elif name == "glitch" and not still:
                    frame = int(t * 12)
                    if _hash(g.run, frame, self.seed) < 0.12 * min(4.0, float(value)):   # a burst on this run
                        dx += (-1, 1)[frame % 2]
                        if _hash(i, frame, self.seed + 1) < 0.35:
                            ch = _NOISE[int(_hash(i, frame, self.seed + 2) * len(_NOISE))]
                        tone = "#ff3a5a" if (i + frame) % 2 else "#3ae8ff"
                        st = Style(_mix(st.fg, tone, 0.7), st.bg, st.attrs, st.link)
                elif name == "glow":
                    k = 0.5 if still else (1 - math.cos(t * 2 * math.pi * 0.6)) / 2
                    under = st.bg if st.bg is not None else Color("rgb", (0, 0, 0))
                    st = Style(st.fg, _mix(under, str(value), 0.35 + 0.65 * k), st.attrs, st.link)
            if self.fade_in > 0 and age < self.fade_in and self.cps:
                st = Style(_mix(st.fg, "#000000", (1 - age / self.fade_in) * 0.7), st.bg, st.attrs, st.link)
            cell = (x + c + dx, y + r * spacing + dy, ch, st)
            if dx or dy:
                moved.append(cell)                   # drawn last, over whatever they move onto
            else:
                s.text(*cell)
        for cell in moved:
            s.text(*cell)
        return (rows - 1) * spacing + 1 if rows else 0


def _hash(a: int, b: int, seed: int) -> float:
    h = (a * 374761393 + b * 668265263 + seed * 2246822519) & 0xFFFFFFFF
    h = (h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFF) / 0x10000


def _mix(fg: Color | None, to: str, k: float) -> Color:
    a = fg.rgb() if fg is not None else (232, 224, 212)
    b = Color.parse(to).rgb()
    return Color("rgb", tuple(round(p + (q - p) * k) for p, q in zip(a, b)))


def draw_effects(s: Surface, x: int, y: int, text: str, t: float, width: int | None = None,
                 base: "Style | str | None" = None, seed: int = 0, spacing: int = 1) -> int:
    """Draw effect markup fully typed, its effects at ``t`` seconds (for titles and labels; a
    one-line title waves down into the row below it); returns the rows used."""
    fx = EffectText(text, cps=None, base=base, seed=seed, fade_in=0)
    fx.t = t
    return fx.draw(s, x, y, width, spacing)


__all__ = ["EffectText", "Glyph", "parse_effects", "layout", "draw_effects", "EFFECTS", "PAUSES"]
