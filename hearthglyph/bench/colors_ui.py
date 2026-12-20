"""The ``hearthglyph colors`` workbench: pick a colour, shade it, find what goes with it, check
it's readable, see it as colour-blind players do, and keep a palette.

On the left is the colour, with sliders for its OKLCH lightness, chroma and hue (``↑``/``↓``
choose one, ``←``/``→`` move it, shift for bigger steps); ``/`` types any colour. On the right,
tabs (``tab`` or ``1``-``6``): Ramp, Harmony, Contrast, Vision, Palette and Theme. Click any
swatch to make it the colour.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthglyphException, HearthValueError, StorageError
from ..term import App, Command, Scene, Store, alert, ask_text, chroma, key_hints, open_palette, panel, pick_file
from ..term.buffer import Surface
from ..term.color import Style
from ..term.keys import Key, Mouse
from ..term.layout import Rect
from ..term.store import atomic_write
from ..term.theme import current as _theme
from ..term.width import truncate
from .colors import EXPORTS, describe, export_palette, grade

__all__ = ["ColorsScene", "run_colors"]

TABS = ("Ramp", "Harmony", "Contrast", "Vision", "Palette", "Theme")
CHANNELS = ("lightness", "chroma", "hue")
STEPS = {"lightness": 0.01, "chroma": 0.005, "hue": 2.0}
LIMITS = {"lightness": (0.0, 1.0), "chroma": (0.0, 0.37), "hue": (0.0, 360.0)}
STORE_KEY = "colors"


def _style(fg: str | None = None, bg: str | None = None, bold: bool = False) -> Style:
    return Style.parse(" ".join(p for p in ("bold" if bold else "", fg or "", f"on {bg}" if bg else "") if p))


class ColorsScene(Scene):
    """The colour workbench. ``color`` starts it on a colour; the palette, last colour and
    contrast background are kept in hearthglyph's data folder between runs."""

    def __init__(self, color: str | None = None, store: Store | None = None, seed: int | None = None):
        self.store = store or Store("hearthglyph")
        saved = self._load()
        self.color = chroma.to_hex(*chroma.rgb(color or saved.get("color") or "#e04a1a"))
        self.bg = saved.get("bg") or "#1d1815"
        self.palette: list[str] = [c for c in saved.get("palette", []) if isinstance(c, str)]
        self.tab = 0
        self.channel = 0
        self.ramp_n = 5
        self.past: list[str] = []
        self.rng = random.Random(seed)
        self._hits: list[tuple[int, int, int, int, str]] = []

    # ------------------------------------------------------------- state
    def _load(self) -> dict[str, Any]:
        try:
            got = self.store.load(STORE_KEY, default={})
        except StorageError:
            return {}
        return got if isinstance(got, dict) else {}

    def _save(self) -> None:
        try:
            self.store.save(STORE_KEY, {"color": self.color, "bg": self.bg, "palette": self.palette})
        except StorageError:
            pass

    def set_color(self, c: Any) -> None:
        """Make ``c`` the colour (any form :mod:`~hearthglyph.term.chroma` reads); ctrl+z goes back."""
        h = chroma.to_hex(*chroma.rgb(c))
        if h != self.color:
            self.past.append(self.color)
            del self.past[:-100]
            self.color = h

    def back(self) -> None:
        if self.past:
            self.color = self.past.pop()

    def lch(self) -> tuple[float, float, float]:
        return chroma.to_oklch(self.color)

    def nudge(self, steps: float) -> None:
        """Move the chosen OKLCH channel by ``steps`` of its step size."""
        L, C, H = self.lch()
        ch = CHANNELS[self.channel]
        lo, hi = LIMITS[ch]
        if ch == "lightness":
            L = min(hi, max(lo, L + steps * STEPS[ch]))
        elif ch == "chroma":
            C = min(hi, max(lo, C + steps * STEPS[ch]))
        else:
            H = (H + steps * STEPS[ch]) % 360
        self.set_color(chroma.from_oklch(L, C, H))

    def add_to_palette(self, c: str | None = None) -> None:
        c = c or self.color
        if c not in self.palette:
            self.palette.append(c)
            self._save()
            self.app.toast(f"{c} added to the palette ({len(self.palette)})", "good", 1.5)

    def drop_from_palette(self) -> None:
        if self.palette:
            gone = self.palette.pop(self.palette.index(self.color) if self.color in self.palette else -1)
            self._save()
            self.app.toast(f"{gone} taken out of the palette", "info", 1.5)

    def tab_colors(self) -> list[str]:
        """The colours the current tab shows (what ``Y`` copies)."""
        name = TABS[self.tab]
        if name == "Ramp":
            return chroma.ramp(self.color, self.ramp_n)
        if name == "Harmony":
            return [c for k in chroma.HARMONIES for c in chroma.harmony(self.color, k)]
        if name == "Contrast":
            return [self.color, self.bg]
        if name == "Theme":
            return list(self.theme_colors().values())
        return list(self.palette or [self.color])

    def theme_colors(self) -> dict[str, str]:
        """A small dark theme built round the colour as its accent."""
        L, C, H = self.lch()
        bg = chroma.from_oklch(0.17, min(C, 0.04) * 0.6, H)
        panel_bg = chroma.from_oklch(0.21, min(C, 0.04) * 0.7, H)
        accent = chroma.readable(panel_bg, [self.color], level="AA")       # the colour, or the nearest that reads
        text = chroma.from_oklch(0.92, min(C, 0.04) * 0.4, H)
        muted = chroma.readable(panel_bg, [chroma.mix(text, panel_bg, 0.4)], level="AA")
        return {"background": bg, "panel": panel_bg, "accent": accent, "text": text,
                "muted": muted, "on_accent": chroma.readable(accent),
                "good": "#6ac85a", "warn": "#ffd24a", "bad": "#ff5a4a"}

    # ------------------------------------------------------------- dialogs
    def ask_color(self, then: Callable[[str], Any] | None = None, title: str = "Colour") -> None:
        ask_text(self.app, title, "#hex, a name, rgb(r,g,b), or oklch(L C h) like oklch(0.62 0.19 37)",
                 lambda t: (then or self.set_color)(_parse(t)), value=self.color, validate=lambda t: _parse(t))

    def ask_background(self) -> None:
        self.ask_color(lambda c: setattr(self, "bg", c) or self._save(), "Background")

    def swap(self) -> None:
        self.color, self.bg = self.bg, self.color
        self._save()

    def export(self) -> None:
        if not self.palette:
            self.app.toast("The palette is empty: a adds the colour", "warn", 2)
            return

        def copy(fmt):
            self.app.copy(export_palette(self.palette, fmt))
            self.app.toast(f"Copied the palette as {fmt}", "good", 2)

        def save(fmt):
            def done(p):
                try:
                    atomic_write(Path(p), export_palette(self.palette, fmt))
                except HearthglyphException as e:
                    alert(self.app, "Not saved", e.describe())
                    return
                self.app.toast(f"Saved {Path(p).name}", "good", 2)
            pick_file(self.app, Path.cwd(), mode="save", name=f"palette{EXPORTS[fmt]}", on_pick=done)
        open_palette(self.app, [Command(f"Copy as {f}", (lambda f=f: copy(f)), group="Copy") for f in EXPORTS]
                     + [Command(f"Save as {f}…", (lambda f=f: save(f)), group="Save", hint=EXPORTS[f])
                        for f in EXPORTS], placeholder="Export the palette as…")

    def random_color(self) -> None:
        self.set_color(chroma.from_oklch(self.rng.uniform(0.45, 0.85), self.rng.uniform(0.06, 0.2),
                                         self.rng.uniform(0, 360)))

    def quit(self) -> None:
        self._save()
        self.app.pop(self)

    # ------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        return [
            Command("Type a colour…", self.ask_color, key="/", group="Colour"),
            Command("Copy its hex", lambda: (self.app.copy(self.color), self.app.toast(f"Copied {self.color}",
                                                                                         "good", 1.5)),
                    key="y", group="Colour"),
            Command("Copy this tab's colours", lambda: (self.app.copy(" ".join(self.tab_colors())),
                                                        self.app.toast("Copied", "good", 1.5)), key="Y",
                    group="Colour"),
            Command("Previous colour", self.back, key="ctrl+z", group="Colour"),
            Command("A random colour", self.random_color, key="r", group="Colour"),
            Command("Lighten", lambda: self.set_color(chroma.lighten(self.color, 0.05)), group="Adjust"),
            Command("Darken", lambda: self.set_color(chroma.darken(self.color, 0.05)), group="Adjust"),
            Command("More colourful", lambda: self.set_color(chroma.saturate(self.color, 0.2)), group="Adjust"),
            Command("Greyer", lambda: self.set_color(chroma.desaturate(self.color, 0.2)), group="Adjust"),
            Command("Warmer", lambda: self.set_color(chroma.warm(self.color, 10)), group="Adjust"),
            Command("Cooler", lambda: self.set_color(chroma.cool(self.color, 10)), group="Adjust"),
            Command("Its complement", lambda: self.set_color(chroma.rotate(self.color, 180)), group="Adjust"),
            Command("Invert", lambda: self.set_color(chroma.invert(self.color)), group="Adjust"),
            Command("More shades", lambda: self._ramp(2), key="+", group="Ramp"),
            Command("Fewer shades", lambda: self._ramp(-2), key="-", group="Ramp"),
            Command("Use it as the background", lambda: (setattr(self, "bg", self.color), self._save()), key="b",
                    group="Contrast"),
            Command("Type the background…", self.ask_background, key="B", group="Contrast"),
            Command("Swap colour and background", self.swap, key="x", group="Contrast"),
            Command("Add it to the palette", self.add_to_palette, key="a", group="Palette"),
            Command("Take it out of the palette", self.drop_from_palette, key="d", group="Palette"),
            Command("Add this tab's colours to the palette", lambda: [self.add_to_palette(c) for c in
                                                                      self.tab_colors()], key="A", group="Palette"),
            Command("Sort the palette by lightness", self._sort, group="Palette"),
            Command("Clear the palette", self._clear, group="Palette"),
            Command("Export the palette…", self.export, key="e", group="Palette",
                    hint="JSON, CSS, Python, GIMP/Aseprite, hex"),
            *[Command(f"Show {t}", (lambda i=i: setattr(self, "tab", i)), key=str(i + 1), group="Tabs")
              for i, t in enumerate(TABS)],
            Command("Quit", self.quit, key="q", group="Colour"),
        ]

    def _ramp(self, d: int) -> None:
        self.ramp_n = max(3, min(9, self.ramp_n + d))
        self.tab = 0

    def _sort(self) -> None:
        self.palette = chroma.Palette(self.palette).sorted("lightness").colors()
        self._save()

    def _clear(self) -> None:
        self.palette = []
        self._save()

    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            if ev.action == "press" and ev.button == "left":
                for x, y, w, h, c in reversed(self._hits):
                    if x <= ev.x < x + w and y <= ev.y < y + h:
                        self.set_color(c)
                        return True
            return False
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        moves = {"up": -1, "down": 1}
        if k in moves:
            self.channel = (self.channel + moves[k]) % len(CHANNELS)
            return True
        nudges = {"left": -1, "right": 1, "shift+left": -5, "shift+right": 5}
        if k in nudges:
            self.nudge(nudges[k])
            return True
        if k in ("tab", "shift+tab"):
            self.tab = (self.tab + (1 if k == "tab" else -1)) % len(TABS)
            return True
        if k == "enter":
            self.ask_color()
            return True
        if k == "=":
            k = "+"
        if k == "escape":
            self.quit()
            return True
        for c in self.commands():
            if c.key == k:
                c.action()
                return True
        return False

    # ------------------------------------------------------------- drawing
    def _swatch(self, s: Surface, x: int, y: int, w: int, h: int, c: str, label: str = "",
                mark: bool = False) -> None:
        text_color = chroma.readable(c)
        for yy in range(h):
            s.text(x, y + yy, " " * w, _style(bg=c))
        if label:
            s.text(x + max(0, (w - len(label)) // 2), y + h // 2, truncate(label, w), _style(text_color, c, mark))
        self._hits.append((s.rect.x + x, s.rect.y + y, w, h, c))

    def draw(self, s: Surface) -> None:
        self._hits = []
        th = _theme()
        W, H = s.width, s.height
        left = min(40, max(28, W * 2 // 5))
        a = panel(s, Rect(0, 0, left, H - 1), "Colour", focus=True)
        self._draw_colour(a)
        b = panel(s, Rect(left, 0, W - left, H - 1), None)
        x = 0
        for i, t in enumerate(TABS):
            label = f" {i + 1} {t} "
            x = b.text(x, 0, label, th.highlight if i == self.tab else th.muted)
        getattr(self, f"_draw_{TABS[self.tab].lower()}")(b.sub(0, 2, b.width, b.height - 2))
        key_hints(s, H - 1, [("/", "type"), ("↑↓←→", "adjust"), ("tab", "next"), ("a", "keep"),
                             ("y", "copy"), ("e", "export"), ("ctrl+p", "all")], 1)

    def _draw_colour(self, s: Surface) -> None:
        th = _theme()
        d = describe(self.color)
        self._swatch(s, 0, 0, s.width, 5, self.color, self.color, True)
        y = 6
        for k in ("rgb", "hsl", "hsv", "oklch"):
            s.text(0, y, truncate(d[k], s.width), th.text)
            y += 1
        y += 1
        L, C, H = self.lch()
        bar = max(4, s.width - 16)
        for i, (name, value, shown) in enumerate((("lightness", L, f"{L * 100:.1f}%"), ("chroma", C, f"{C:.3f}"),
                                                  ("hue", H, f"{H:.1f}°"))):
            chosen = i == self.channel
            s.text(0, y, ("▸ " if chosen else "  ") + {"lightness": "light"}.get(name, name), th.accent if chosen
                   else th.muted)
            lo, hi = LIMITS[name]
            for j in range(bar):
                v = lo + (hi - lo) * (j + 0.5) / bar
                c = chroma.from_oklch(v, C, H) if name == "lightness" else \
                    chroma.from_oklch(L, v, H) if name == "chroma" else chroma.from_oklch(L, C, v)
                here = int((value - lo) / (hi - lo) * bar) == j if hi > lo else False
                s.text(9 + j, y, "▲" if here else " ", _style(chroma.readable(c), c, True))
            s.text(10 + bar, y, shown, th.text)
            y += 1
        y += 1
        s.text(0, y, truncate(f"on black {d['on_black']}:1 · on white {d['on_white']}:1", s.width), th.muted)
        y += 2
        if y + 2 < s.height:
            s.text(0, y, "nearby", th.muted)
            nearby = [chroma.darken(self.color, 0.08), chroma.desaturate(self.color, 0.3), chroma.rotate(self.color, -20),
                      chroma.rotate(self.color, 20), chroma.saturate(self.color, 0.3), chroma.lighten(self.color, 0.08)]
            w = max(2, (s.width - 7) // len(nearby))
            for i, c in enumerate(nearby):
                self._swatch(s, 7 + i * w, y, w - 1, 1, c)

    def _draw_ramp(self, s: Surface) -> None:
        th = _theme()
        shades = chroma.ramp(self.color, self.ramp_n)
        s.text(0, 0, truncate(f"{self.ramp_n} shades, darkest first: shadows cool, light warm (+ and - for more or "
                              "fewer)", s.width), th.muted)
        h = max(1, min(3, (s.height - 3) // len(shades)))
        for i, c in enumerate(shades):
            y = 2 + i * h
            if y + h > s.height:
                break
            self._swatch(s, 0, y, 14, h, c)
            L, C, H = chroma.to_oklch(c)
            s.text(16, y + h // 2, f"{c}   L {L * 100:4.1f}%  C {C:.3f}  h {H:5.1f}°"
                   + ("   ◂ the colour" if c == self.color else ""), th.accent if c == self.color else th.text)

    def _draw_harmony(self, s: Surface) -> None:
        th = _theme()
        y = 0
        for kind in chroma.HARMONIES:
            if y + 2 > s.height:
                break
            s.text(0, y, kind, th.muted)
            for i, c in enumerate(chroma.harmony(self.color, kind)):
                self._swatch(s, 14 + i * 11, y, 10, 2, c, c)
            y += 3

    def _draw_contrast(self, s: Surface) -> None:
        th = _theme()
        g = grade(self.color, self.bg)
        w = min(s.width, 46)
        for yy in range(6):
            s.text(0, yy, " " * w, _style(bg=self.bg))
        s.text(2, 1, "Large or bold text, like a title", _style(self.color, self.bg, True))
        s.text(2, 3, "Ordinary text, the size of this line,", _style(self.color, self.bg))
        s.text(2, 4, "is what most of a screen is made of.", _style(self.color, self.bg))
        self._hits.append((s.rect.x, s.rect.y, w, 6, self.bg))
        y = 7
        s.text(0, y, f"{self.color} on {self.bg}:  {g['ratio']}:1", th.title)
        y += 2
        for lv in ("AA", "AAA"):
            for large in (False, True):
                ok = g[lv + ("_large" if large else "")]
                need = chroma.LEVELS[lv][large]
                s.text(0, y, ("✓ " if ok else "✗ ") + f"{lv} {'large text' if large else 'text':<11} needs {need}:1",
                       th.good if ok else th.bad)
                y += 1
        y += 1
        if not g["AA"]:
            fix = chroma.readable(self.bg, [self.color], level="AA")
            s.text(0, y, "nearest that passes AA:", th.muted)
            self._swatch(s, 24, y, 10, 1, fix, fix)
            y += 2
        s.text(0, y, truncate("b uses the colour as the background · B types one · x swaps them", s.width), th.muted)

    def _draw_vision(self, s: Surface) -> None:
        th = _theme()
        if len(self.palette) >= 2:
            colors = self.palette[:10]
            intro = "your palette, as people see it"
        else:
            t = chroma.tones(self.color)
            colors = [t.shadow, self.color, t.light] + chroma.harmony(self.color, "triadic")[1:]
            intro = "the colour, its tones and its triad (keep two or more with a to check a palette)"
        s.text(0, 0, truncate(intro, s.width), th.muted)
        w = max(3, min(8, (s.width - 16) // max(1, len(colors))))
        y = 2
        for vision in (None,) + chroma.VISION:
            if y + 1 > s.height:
                break
            s.text(0, y, vision or "typical", th.text)
            for i, c in enumerate(colors):
                self._swatch(s, 15 + i * w, y, w - 1, 1, chroma.simulate(c, vision) if vision else c)
            y += 2
        clashes = [(v, a, b) for v in chroma.VISION[:3] for a, b in chroma.confusable(colors, v)]
        if y < s.height:
            if not clashes:
                s.text(0, y, "✓ no two colours look alike to anyone", th.good)
            for v, a, b in clashes[: max(0, s.height - y)]:
                s.text(0, y, truncate(f"⚠ {a} and {b} look alike with {v}", s.width), th.warn)
                y += 1

    def _draw_palette(self, s: Surface) -> None:
        th = _theme()
        if not self.palette:
            s.text(0, 0, "Empty. a keeps the colour, A keeps a whole tab (a ramp, a harmony…).", th.muted)
            return
        s.text(0, 0, truncate(f"{len(self.palette)} colours · d takes the colour out · e exports (JSON, CSS, Python, "
                              "GIMP)", s.width), th.muted)
        per = max(1, s.width // 12)
        for i, c in enumerate(self.palette):
            x, y = (i % per) * 12, 2 + (i // per) * 3
            if y + 2 > s.height:
                break
            self._swatch(s, x, y, 11, 2, c, c, c == self.color)

    def _draw_theme(self, s: Surface) -> None:
        t = self.theme_colors()
        w, h = min(s.width, 50), min(s.height - 3, 12)
        if w < 20 or h < 6:
            return
        for yy in range(h):
            s.text(0, yy, " " * w, _style(bg=t["background"]))
        box = s.sub(2, 1, w - 4, h - 2)
        box.box(None, border="rounded", style=_style(t["accent"], t["panel"]), title=" A window ",
                title_style=_style(t["accent"], t["panel"], True), fill=_style(bg=t["panel"]))
        x0 = 4
        s.text(x0, 3, "Ordinary text on the panel", _style(t["text"], t["panel"]))
        s.text(x0, 4, "quieter text for hints", _style(t["muted"], t["panel"]))
        s.text(x0, 6, " Selected item         ", _style(t["on_accent"], t["accent"], True))
        s.text(x0, 7, " Another item", _style(t["text"], t["panel"]))
        s.text(x0, 9, "✓ saved", _style(t["good"], t["panel"]))
        s.text(x0 + 10, 9, "⚠ 2 warnings", _style(t["warn"], t["panel"]))
        y = h + 1
        th = _theme()
        for name in ("text", "muted", "accent"):
            r = chroma.contrast(t[name], t["panel"])
            s.text(0, y, f"{name:<7} {t[name]}  {r:4.1f}:1 on the panel " + ("✓" if r >= 4.5 else "large only" if r >= 3
                                                                             else "✗"), th.text)
            y += 1


def _parse(text: str) -> str:
    """A colour from text, including ``oklch(L C h)`` (L as 0-1 or a percentage)."""
    t = text.strip().lower()
    if t.startswith("oklch(") and t.endswith(")"):
        parts = t[6:-1].replace(",", " ").replace("/", " ").split()
        try:
            L = float(parts[0].rstrip("%")) / (100 if parts[0].endswith("%") else 1)
            return chroma.from_oklch(L, float(parts[1]), float(parts[2].rstrip("°")))
        except (IndexError, ValueError):
            raise HearthValueError("oklch needs three numbers: oklch(0.62 0.19 37)") from None
    return chroma.to_hex(*chroma.rgb(t))


def run_colors(color: str | None = None, **app_options: Any) -> None:
    """Open the colour workbench."""
    app = App(ColorsScene(color), title="colors", **app_options)
    app.keymap.standard()
    app.run()
