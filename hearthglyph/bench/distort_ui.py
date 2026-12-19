"""The distortion gallery (:mod:`hearthglyph.term.distort`).

    hearthglyph distort

1 shockwave · 2 ripples · 3 heat haze · 4 underwater · 5 swirl · 6 lens · 7 text (whole
characters moved) · click to set one off where you click (or move the lens) · b a shockwave in
the middle · m pixel mode · space pauses · q quits.
"""
from __future__ import annotations

import math

from ..term import Key, Scene, Surface, key_hints
from ..term.distort import HeatHaze, Lens, Ripple, Shockwave, Swirl, Underwater
from ..term.keys import Mouse
from ..term.pixels import MODES, PixelCanvas, pixel_mode, pixel_modes
from ..term.post import Tint, apply
from ..term.retro import Fire, Plasma, Synthwave

PAGES = ("shockwave", "ripples", "haze", "underwater", "swirl", "lens", "text")

TEXT = """The lamplighter came up the hill as the sun went down, the ladder on his shoulder and the
flame in its little brass cage swinging at his side. "Every lamp on the road," he said, "and
not one of them lights itself." Below, the river ran silver under the bridge, and the mill
wheel turned, and somewhere a dog barked twice and was quiet. He set the ladder against the
first post and climbed. The glass was cold. The wick took the flame the way a cat takes a
warm lap: slowly, then all at once. He climbed down, shouldered the ladder, and went on."""


class DistortScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.waves: list[Shockwave] = []
        self.ripples: list[Ripple] = [Ripple(0.5, 0.86, radius=16, strength=1.3),
                                      Ripple(0.25, 0.92, radius=10, speed=5, strength=1.1)]
        self.lens = Lens(0.5, 0.5, radius=10, power=0.55)
        self.swirl = Swirl(0.5, 0.5, radius=16, angle=200, spin=90)
        self.synth, self.fire, self.plasma = Synthwave(), Fire(seed=3), Plasma()
        self.island = None
        self.next_boom = 0.6
        self.size = (1, 1)

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "b":
            self.boom(0.5, 0.5)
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

    def mouse(self, ev: Mouse) -> bool:
        W, H = self.size
        fx, fy = (ev.x + 0.5) / max(1, W), (ev.y - 1 + 0.5) / max(1, H)
        if not (0 <= fx <= 1 and 0 <= fy <= 1):
            return False
        name = PAGES[self.page]
        if name == "lens" and ev.action in ("move", "drag", "press"):
            self.lens.x, self.lens.y = fx, fy
        elif ev.action == "press":
            if name == "ripples":
                self.ripples = (self.ripples + [Ripple(fx, fy, radius=12, strength=1.3)])[-4:]
            elif name == "swirl":
                self.swirl.x, self.swirl.y = fx, fy
            else:
                self.boom(fx, fy)
        return True

    def boom(self, x: float, y: float) -> None:
        self.waves = [w for w in self.waves if not w.done(self.t)] + [Shockwave(x, y, start=self.t)]

    # -------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.t += dt
        name = PAGES[self.page]
        if name in ("shockwave", "text"):
            self.next_boom -= dt
            if self.next_boom <= 0:                          # one goes off by itself now and then
                self.next_boom = 1.8
                self.boom(0.3 + (self.t * 0.37) % 0.4, 0.35 + (self.t * 0.23) % 0.3)
        self.waves = [w for w in self.waves if not w.done(self.t)]

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        self.size = (W, H)
        name = PAGES[self.page]
        t = self.t
        if name == "text":
            body = s.sub(0, 1, W, H)
            body.fill(" ", "on #141820")
            y = 1
            for para in TEXT.split("\n"):
                body.text(2, y, para[:max(0, W - 4)], "#e8e0c8 on #141820")
                y += 2
            apply(body, [Underwater(0.6, 10, 2.0)] + self.waves, t)
        else:
            c = PixelCanvas.for_cells(W, H, self.mode, fill="#0c1020")
            if name == "shockwave":
                self.synth.draw(c, t)
                apply(c, self.waves, t)
            elif name == "ripples":
                from .sprites_ui import FALLS, SCENE_PALETTE, falls_scene
                c.blit(0, 0, falls_scene(c.width, c.height), FALLS.palette(SCENE_PALETTE, t))
                apply(c, self.ripples, t)
            elif name == "haze":
                self._haze(c, t)
            elif name == "underwater":
                if self.island is None:
                    from .iso_ui import island
                    self.island = island()
                    self.island.view.tile = 10
                self.island.draw(c, t=t)
                apply(c, [Underwater(), Tint("#3a8ac8", 0.35)], t)
            elif name == "swirl":
                self.plasma.draw(c, t)
                apply(c, [self.swirl], t)
            else:
                cols, rows = MODES[self.mode]                   # a checkerboard shows the lens best:
                sq_w, sq_h = 3 * cols, 3 * rows // 2            # squares 3 cells across
                for y in range(0, c.height, sq_h):
                    for x in range(0, c.width, sq_w):
                        c.fill("#2a3450" if (x // sq_w + y // sq_h) % 2 else "#c8d0e0", x, y, sq_w, sq_h)
                apply(c, [self.lens], t)
            c.draw(s, 0, 1)
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        s.text(max(x, W - len(self.mode) - 2), 0, f" {self.mode} ", "#8a98b0 on #10141c")
        key_hints(s, s.height - 1, [("1–7", "page"), ("click", "set one off"), ("b", "boom"), ("m", "pixels"),
                                    ("space", "pause"), ("q", "quit")], 1)

    def _haze(self, c: PixelCanvas, t: float) -> None:
        cw, ch = c.width, c.height
        bh = max(2, ch // 10)
        for y in range(ch):                                     # a brick wall
            for x in range(cw):
                row = y // bh
                gap = y % bh == 0 or (x + (row % 2) * bh) % (bh * 3) == 0
                c.set(x, y, "#2a1a14" if gap else ("#7a3a2a" if (x // (bh * 3) + row) % 3 else "#6a3224"))
        fire = PixelCanvas(cw // 2, max(6, ch // 3), mode=c.mode)
        self.fire.draw(fire, t)
        fire.recolor({"#000000": None})                         # where it's cold, the wall shows
        fw, fh = fire.width, fire.height
        for x in range(fw):                                     # a bonfire: tall in the middle
            edge = abs(x + 0.5 - fw / 2) / (fw / 2)
            top = round(fh * (0.15 + 0.85 * edge ** 1.6) + 2 * math.sin(x * 0.9 + t * 7))
            for y in range(min(fh, max(0, top))):
                fire.px[y * fw + x] = None
        c.canvas(fire, cw // 4, ch - fire.height)
        apply(c, [HeatHaze(1.0, area=(0.2, 0.1, 0.6, 0.57), speed=10)], t)


__all__ = ["DistortScene", "PAGES"]
