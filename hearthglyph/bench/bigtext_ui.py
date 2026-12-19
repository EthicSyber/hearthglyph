"""The big text gallery (:mod:`hearthglyph.term.bigtext`).

    hearthglyph bigtext

1 title · 2 announcer · 3 fonts · 4 type your own (escape to leave it) · tab the next colours ·
m pixel mode · space pauses · q quits.
"""
from __future__ import annotations

import math

from ..term import Key, Scene, Surface, key_hints
from ..term.bigtext import FIRE, FONTS, GOLD, ICE, NEON, Announcer, draw_big, measure, units
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.retro import Starfield

PAGES = ("title", "announcer", "fonts", "type")
GRADIENTS = (("fire", FIRE), ("gold", GOLD), ("ice", ICE), ("neon", NEON))
CALLS = (("ROUND 1", GOLD, "slam"), ("FIGHT!", ("#ffffff", "#ffd0d0", "#ff3a3a", "#a01010"), "slam"),
         ("K.O.", ("#ffffff", "#ff8c42", "#a02000"), "slam"), ("PERFECT", ICE, "drop"),
         ("YOU WIN", NEON, "slide"))


def fit(c: PixelCanvas, text: str, font: str = "block", width: float | None = None, most: int = 8) -> int:
    """The biggest whole scale (at most ``most``) at which ``text`` fits ``width`` pixels."""
    fw, _ = measure(text, font)
    room = (c.width - 6) if width is None else width
    best = 1
    for k in range(1, most + 1):
        if units(c, k)[0] * fw <= room:
            best = k
    return best


class BigTextScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.gradient = 0
        self.typed = "Hello"
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.stars = Starfield(count=140, speed=0.6)
        self.shake = 0.0
        self.calls = Announcer(on_slam=self.slammed)
        self.slams = 0

    def slammed(self, text: str) -> None:
        self.shake = 0.3
        self.slams += 1

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if PAGES[self.page] == "type":                     # everything typed is text; escape leaves
            if k == "backspace":
                self.typed = self.typed[:-1]
                return True
            if k == "enter":
                self.typed += "\n"
                return True
            if k == "space":
                k = " "
            if len(k) == 1 and k.isprintable():
                if len(self.typed) < 40:
                    self.typed += k
                return True
            if k == "escape":
                self.page = 0
                return True
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "tab":
            self.gradient = (self.gradient + 1) % len(GRADIENTS)
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    # -------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.t += dt
        self.stars.update(dt)
        self.shake = max(0.0, self.shake - dt)
        if PAGES[self.page] == "announcer":
            if self.calls.done:
                for text, colors, style in CALLS:
                    self.calls.say(text, colors, hold=0.8, style=style)
            self.calls.update(dt)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#06060e")
        name = PAGES[self.page]
        colors = GRADIENTS[self.gradient][1]
        if name in ("title", "announcer"):
            self.stars.draw(c, "#06060e")
        if name == "title":
            scale = fit(c, "HEARTHGLYPH", most=5)
            draw_big(c, None, c.height * 0.22, "HEARTHGLYPH", scale=scale, colors=colors, outline="#1a0a04",
                     shadow="#000000", wave=0.8, t=self.t, shine="#ffffff")
            sub = "A TERMINAL TOOLKIT"
            draw_big(c, None, c.height * 0.62, sub, "small", scale=fit(c, sub, "small", most=3),
                     colors=("#c8d0e0", "#8a98b0"))
            if int(self.t * 1.6) % 2 == 0:
                draw_big(c, None, c.height * 0.82, "PRESS START", "small", scale=max(1, scale // 2),
                         colors=("#ffffff",))
        elif name == "announcer":
            self.calls.draw(c)
        elif name == "fonts":
            y = 2.0
            for fname, font in FONTS.items():
                chars = "".join(sorted(ch for ch in font if ch != " "))
                letters, rest = "".join(ch for ch in chars if ch.isalpha()), "".join(ch for ch in chars if not ch.isalpha())
                for group in (letters, rest):
                    lines, line = [], ""
                    for ch in group:                               # as many as fit on a line
                        if line and units(c, 1)[0] * measure(line + ch, fname)[0] > c.width - 4:
                            lines.append(line)
                            line = ""
                        line += ch
                    lines.append(line)
                    for line in lines:
                        _, _, _, h = draw_big(c, None, y, line, fname, scale=fit(c, line, fname, most=3),
                                              colors=colors)
                        y += h + 2
        else:
            text = self.typed or " "
            scale = fit(c, max(text.split("\n"), key=len) or " ")
            draw_big(c, None, None, text, scale=scale, colors=colors, outline="#000000", wave=0.5, t=self.t)
            if int(self.t * 2) % 2 == 0:
                c.fill("#ffffff", c.width - 3, c.height - 4, 2, 2)
        dx = round(math.sin(self.t * 60) * 2) if self.shake else 0
        c.draw(s, dx, 1)
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        right = f" {GRADIENTS[self.gradient][0]} · {self.mode} "
        s.text(max(x, W - len(right)), 0, right, "#8a98b0 on #10141c")
        hints = [("1–4", "page"), ("tab", "colours"), ("m", "pixels"), ("space", "pause"), ("q", "quit")]
        if name == "type":
            hints = [("type", "your text"), ("enter", "new line"), ("⌫", "rub out"), ("tab", "colours"),
                     ("esc", "back")]
        key_hints(s, s.height - 1, hints, 1)


__all__ = ["BigTextScene", "PAGES"]
