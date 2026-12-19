"""The retro gallery: synthwave and the demoscene classics of :mod:`hearthglyph.term.retro`.

    hearthglyph retro

1 synthwave · 2 stars · 3 warp · 4 tunnel · 5 plasma · 6 fire · 7 rotozoom · m: pixel mode
(half, quadrant, sextant, octant) · ↑↓ faster or slower · space pauses · q quits.
"""
from __future__ import annotations

from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.retro import Fire, Plasma, Rotozoom, Starfield, Synthwave, Tunnel
from ..term.textfx import draw_effects

PAGES = ("synthwave", "stars", "warp", "tunnel", "plasma", "fire", "rotozoom")


class RetroScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 1, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.speed = 1.0
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.synth = Synthwave()
        self.stars = Starfield(speed=1.0, seed=seed)
        self.warp = Starfield(count=220, speed=6.0, color="#c8e8ff", seed=seed + 1)
        self.tunnel, self.plasma, self.fire, self.roto = Tunnel(), Plasma(), Fire(seed=seed), Rotozoom()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k in ("up", "down"):
            self.speed = max(0.25, min(4.0, self.speed * (1.25 if k == "up" else 0.8)))
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if self.paused:
            return
        dt *= self.speed
        self.t += dt
        self.stars.update(dt)
        self.warp.update(dt)

    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode)
        name = PAGES[self.page]
        if name == "synthwave":
            self.synth.draw(c, self.t)
        elif name == "stars":
            self.stars.draw(c)
        elif name == "warp":
            self.warp.draw(c)
        elif name == "tunnel":
            self.tunnel.draw(c, self.t)
        elif name == "plasma":
            self.plasma.draw(c, self.t)
        elif name == "fire":
            self.fire.draw(c, self.t)
        else:
            self.roto.draw(c, self.t)
        c.draw(s, 0, 1)
        if name == "synthwave" and H > 6:
            draw_effects(s, max(0, W // 2 - 9), 2, "[bold #ffe8ff][shine]N E O N · D R I V E[/][/]", self.t)
        s.text(0, 0, " " * W, "on #10142a")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #07080f on #ff3aa0" if i == self.page else "#d0a0d8 on #10142a")
            x += len(label) + 1
        s.text(max(x, W - 16), 0, f" {self.mode} ×{self.speed:.2g} ", "#8ab0d0 on #10142a")
        key_hints(s, s.height - 1, [("1–7", "page"), ("m", "pixel mode"), ("↑↓", "speed"), ("space", "pause"),
                                    ("q", "quit")], 1)


__all__ = ["RetroScene", "PAGES"]
