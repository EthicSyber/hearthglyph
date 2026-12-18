"""The cyber gallery: every piece of :mod:`hearthglyph.term.cyber` on its own page.

    hearthglyph cyber

1 digital rain · 2 glitch · 3 neon · 4 HUD · 5 hologram · 6 boot · c: the rain's colour ·
x: hex or binary instead · ↑↓ thicker or thinner rain · space pauses · q quits.
"""
from __future__ import annotations

from ..term import Key, Rect, Scene, Surface, key_hints
from ..term.cyber import (BINARY, HEX, RAIN_CHARS, RAIN_COLORS, BootLog, DigitalRain, Glitch, HackerTyper, Hologram,
                          Radar, brackets, draw_neon, neon_box)
from ..term.post import Scanlines, Vignette, apply
from ..term.textfx import EffectText, draw_effects

PAGES = ("rain", "glitch", "neon", "HUD", "hologram", "boot")

CODE = '''def breach(target):
    for port in scan(target, fast=True):
        if port.open and port.banner.startswith("SSH"):
            key = forge(port.host, bits=4096)
            session = connect(port, key)
            session.run("cat /etc/hearth/secrets")
    return "the ember is lit"

class Daemon(Process):
    def tick(self):
        self.heat += entropy() * 0.42
        if self.heat > THRESHOLD:
            self.vent(pressure=self.heat)
'''

LOGO = [
    "█ █ █▀▀ ▄▀█ █▀█ ▀█▀ █ █",
    "█▀█ ██▄ █▀█ █▀▄  █  █▀█",
    "",
    "  ░▒▓ H O L O G R A M ▓▒░",
]


class CyberScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 1):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.rain = DigitalRain(80, 24, seed=seed)
        self._placed: tuple[int, int] | None = None
        self.colours = list(RAIN_COLORS)
        self.colour = 0
        self.charset = 0
        self.stream = DigitalRain(12, 20, chars=HEX, colors=RAIN_COLORS["ice"], direction="up", density=0.8, seed=seed)
        self.radar = Radar([(0.3, 0.35), (0.72, 0.6), (0.55, 0.2), (0.25, 0.75)])
        self.typer = HackerTyper(CODE, cps=28)
        self.boot = BootLog(seed=seed)
        self.glitch_text = EffectText("ACCESS [glitch=2][#ff3a5a]DENIED[/][/] · retrying with "
                                      "[glitch][#3ae8ff]root[/][/] privileges…", cps=None)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in "123456" and len(k) == 1:
            self.page = int(k) - 1
            if self.page == 5:
                self.boot = BootLog(seed=int(self.t))
        elif k == "c":
            self.colour = (self.colour + 1) % len(self.colours)
            self.rain.colors = RAIN_COLORS[self.colours[self.colour]]
        elif k == "x":
            self.charset = (self.charset + 1) % 3
            self.rain.chars = (RAIN_CHARS, HEX, BINARY)[self.charset]
        elif k in ("up", "down"):
            self.rain.density = max(0.1, min(1.0, self.rain.density + (0.1 if k == "up" else -0.1)))
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            self.typer.key()
            return False
        return True

    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.t += dt
        self.rain.update(dt)
        self.stream.update(dt)
        self.radar.update(dt)
        self.typer.update(dt)
        self.boot.update(dt)
        self.glitch_text.update(dt)

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height - 2
        s.fill(" ", "on #05060c")
        view = s.sub(0, 1, W, H - 1)
        getattr(self, "_" + PAGES[self.page].lower())(view)
        s.text(0, 0, " " * W, "on #10142a")
        x = 1
        for i, name in enumerate(PAGES):
            label = f" {i + 1} {name} "
            s.text(x, 0, label, "bold #07080f on #3ae8ff" if i == self.page else "#8ab0d0 on #10142a")
            x += len(label) + 1
        key_hints(s, s.height - 1, [("1–6", "page"), ("c", "colour"), ("x", "hex/binary"), ("↑↓", "rain"),
                                    ("space", "pause"), ("q", "quit")], 1)

    # ---------------------------------------------------------------- pages
    def _rain(self, s: Surface) -> None:
        self.rain.update(0, s.width, s.height)
        if self._placed != (s.width, s.height):              # the message, once for each size of screen
            self._placed = (s.width, s.height)
            self.rain.clear_message()
            self.rain.message("FOLLOW THE EMBER", max(0, s.width // 2 - 8), s.height // 2)
        self.rain.draw(s)

    def _glitch(self, s: Surface) -> None:
        box = Rect(2, 1, min(s.width - 4, 70), min(s.height - 2, 14))
        s.fill(" ", "on #0a0e18", box)
        s.box(box, style="#2a4a7a")
        s.text(box.x + 2, box.y, " ICE/BREAKER v2.4 ", "bold #ff3aa0")
        lines = ["$ ssh root@hearthstead.local", "Connecting to 10.0.42.7:22 …", "Authenticating with key ember.pem",
                 "Warning: host key changed", "Checking the firewall …"]
        for i, line in enumerate(lines):
            s.text(box.x + 2, box.y + 2 + i, line, "#c8f0ff")
        self.glitch_text.draw(s, box.x + 2, box.y + 3 + len(lines), width=box.w - 4, room=0)
        draw_effects(s, box.x + 2, box.y + box.h - 3, "[bold][glitch=3][#3aff8a]SYSTEM COMPROMISED[/][/][/]", self.t)
        apply(s.sub(box.x, box.y, box.w, box.h), [Glitch(0.6, seed=3)], self.t)

    def _neon(self, s: Surface) -> None:
        s.fill(" ", "on #08040e")
        signs = [("OPEN 24H", "#ff3aa0", 4, 3, 0.6, 1), ("NOODLES", "#3ae8ff", 30, 3, 0.0, 2),
                 ("HOTEL", "#ffe83a", 4, 9, 0.9, 3), ("CYBER·DECK", "#3aff8a", 30, 9, 0.3, 4)]
        for text, colour, x, y, flicker, seed in signs:
            if x + len(text) + 2 < s.width and y + 2 < s.height:
                draw_neon(s, x, y, text, colour, self.t, flicker=flicker, seed=seed)
        if s.width > 60 and s.height > 14:
            neon_box(s, Rect(48, 2, min(24, s.width - 50), 6), "#ff3aa0", self.t, flicker=0.4, seed=5)
            s.text(51, 4, "ROOMS  AVAILABLE", "bold #ffd0f0")
            neon_box(s, Rect(48, 9, min(24, s.width - 50), 4), "#3ae8ff", self.t)
            s.text(51, 10, "→ ARCADE", "bold #d0f8ff")

    def _hud(self, s: Surface) -> None:
        size = min(s.height - 2, 16)
        self.radar.draw(s, 2, 1, size * 2, size)
        tx = size * 2 + 6
        if tx + 30 < s.width:
            target = Rect(tx, 2, 24, 8)
            brackets(s, target, "#3ae8ff", size=3)
            s.text(tx + 3, 4, "TARGET ACQUIRED", "bold #ff3a5a" if int(self.t * 3) % 2 else "bold #ffb0b0")
            s.text(tx + 3, 6, "dist 342m · moving", "#8ab0d0")
            brackets(s, Rect(tx, 12, 24, 6), "#3aff8a", size=1, heavy=True)
            self.typer.draw(s, tx + 2, 13, 20, 4, "#3aff8a")
        if s.width > tx + 44:
            self.stream.update(0, 12, s.height)
            self.stream.draw(s, s.width - 13, 0)

    def _hologram(self, s: Surface) -> None:
        x = max(0, (s.width - 26) // 2)
        y = max(0, s.height // 2 - 3)
        for i, line in enumerate(LOGO):
            s.text(x, y + i, line, "bold #ffcf5a" if i < 2 else "#ff8c42")
        s.text(x - 4, y + 6, "▁▂▃▄▅▆▇ projector online ▇▆▅▄▃▂▁", "#8a96a8")
        apply(s.sub(max(0, x - 6), max(0, y - 2), 40, 10), [Hologram("#3ae8ff", seed=1)], self.t)

    def _boot(self, s: Surface) -> None:
        rows = max(1, s.height - 4)
        self.boot.draw(s, 2, 1, rows)
        if self.boot.done:
            s.text(2, min(s.height - 2, self.boot.shown + 2), "hearthstead login: ", "bold #c8d0c8")
            if int(self.t * 2.5) % 2:
                s.text(21, min(s.height - 2, self.boot.shown + 2), "█", "#c8d0c8")
        apply(s, [Scanlines(0.3, flicker=0.04), Vignette(0.45)], self.t)


__all__ = ["CyberScene", "PAGES"]
