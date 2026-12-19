"""The sprite gallery: turning, scaling and colour cycling (:mod:`hearthglyph.term.sprites`).

    hearthglyph sprites

1 turn (plain and smooth side by side) · 2 asteroids · 3 zoom · 4 colour cycling ·
s smooth on or off · ↑↓ faster or slower · m pixel mode · space pauses · q quits.
"""
from __future__ import annotations

import math
import random

from ..term import Key, Scene, Surface, key_hints
from ..term.particles import noise
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.sprites import PaletteCycle

PAGES = ("turn", "asteroids", "zoom", "cycling")

SHIP = [".....a.....",
        "....aba....",
        "....aba....",
        "...aacaa...",
        "...accca...",
        "..aaacaaa..",
        ".aaaabaaaa.",
        "aaa.aba.aaa",
        "aa..ddd..aa",
        "a...e.e...a"]
SHIP_PALETTE = {"a": "#c8d0e0", "b": "#6a7a98", "c": "#3ae8ff", "d": "#5a6070", "e": "#ff8a2a"}

ROCK_PALETTE = {"a": "#b8a890", "b": "#8a7a64", "c": "#5a4c3c", "d": "#3a3028"}

# the waterfall scene's letters: 1–4 falling water, 5–8 the pool, x y z torch fire
SCENE_PALETTE = {"s": "#1a2440", "t": "#24305a", "r": "#5a5048", "q": "#463e38", "g": "#3f7a34",
                 "1": "#9ad8ff", "2": "#5aa8e8", "3": "#3a80c8", "4": "#6ab8f0",
                 "5": "#2e66a6", "6": "#3474b4", "7": "#3a80c0", "8": "#3474b4",
                 "w": "#4a3a2a", "x": "#ffe070", "y": "#ff9a2a", "z": "#d0400a"}
FALLS = PaletteCycle(("1234", 10), ("5678", 3), ("xyz", 7))


def rock(size: int, seed: int) -> list[str]:
    """A lumpy round rock ``size`` pixels across, lit from the top left."""
    r = size / 2
    rows = []
    for y in range(size):
        line = ""
        for x in range(size):
            dx, dy = (x + 0.5 - r) / r, (y + 0.5 - r) / r
            edge = 0.78 + 0.22 * noise(math.atan2(dy, dx) * 1.6 + 9, seed * 3.1, seed)
            d = (dx * dx + dy * dy) ** 0.5
            if d > edge:
                line += "."
                continue
            light = -dx * 0.6 - dy * 0.8 + noise(x * 0.6, y * 0.6, seed + 7) * 0.7 - 0.35
            line += "a" if light > 0.35 else "b" if light > -0.1 else "c" if d < edge - 0.12 or light > -0.5 else "d"
        rows.append(line)
    return rows


def falls_scene(w: int, h: int) -> list[str]:
    """A cliff with a waterfall into a pool, and two torches, as sprite rows to colour-cycle."""
    rows = []
    fall_l, fall_r = int(w * 0.42), int(w * 0.58)
    cliff = int(h * 0.22)
    pool = int(h * 0.74)
    for y in range(h):
        line = []
        for x in range(w):
            if y < cliff:
                ch = "s" if y < cliff * 0.6 else "t"
            elif y >= pool:
                ch = "5678"[(x // 3 + y) % 4] if y < h - 1 else "g"
            elif fall_l <= x < fall_r:
                ch = "1234"[(y + (x * 7) % 3) % 4]                  # bands that the cycle walks downwards
            else:
                ch = "q" if (x + y * 2) % 11 == 0 or noise(x * 0.3, y * 0.3, 4) > 0.62 else "r"
                if y == cliff or (y == cliff + 1 and x % 3):
                    ch = "g"
            line.append(ch)
        rows.append("".join(line))
    for tx in (int(w * 0.2), int(w * 0.8)):                         # torches on the cliff face
        for dy in range(int(h * 0.12)):
            y = int(h * 0.42) + dy
            if 0 <= y < h:
                rows[y] = rows[y][:tx] + "w" + rows[y][tx + 1:]
        for dy, span in ((1, 1), (2, 3), (3, 3), (4, 1)):
            y = int(h * 0.42) - dy
            for dx in range(-(span // 2), span // 2 + 1):
                if 0 <= y < h and 0 <= tx + dx < w:
                    rows[y] = rows[y][:tx + dx] + "xyz"[(dy + dx) % 3] + rows[y][tx + dx + 1:]
    return rows


class SpritesScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 5, mode: str | None = None):
        self.page = 0
        self.t = 0.0
        self.speed = 1.0
        self.paused = False
        self.smooth = True
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        rnd = random.Random(seed)
        self.rocks = [{"rows": rock(rnd.choice((8, 10, 12, 16)), rnd.randint(1, 999)), "x": rnd.random(),
                       "y": rnd.random(), "vx": rnd.uniform(-0.06, 0.06), "vy": rnd.uniform(-0.04, 0.04),
                       "spin": rnd.uniform(-90, 90), "a": rnd.uniform(0, 360)} for _ in range(9)]
        self._scene: tuple[tuple[int, int], list[str]] | None = None

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "s":
            self.smooth = not self.smooth
            self.app.toast(f"smooth {'on' if self.smooth else 'off'}", "info", 1.0)
        elif k in ("up", "down"):
            self.speed = max(0.25, min(4.0, self.speed * (1.25 if k == "up" else 0.8)))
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

    def update(self, dt: float) -> None:
        if self.paused:
            return
        dt *= self.speed
        self.t += dt
        for r in self.rocks:
            r["x"] = (r["x"] + r["vx"] * dt) % 1.0
            r["y"] = (r["y"] + r["vy"] * dt) % 1.0
            r["a"] = (r["a"] + r["spin"] * dt) % 360

    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#0c1020")
        name = PAGES[self.page]
        big = max(1.0, min(c.width / 30, c.height * c.aspect / 24))        # the ship's size on screen
        sq = {"square": True}
        if name == "turn":
            angle = (self.t * 45) % 360
            c.blit_transformed(c.width * 0.3, c.height / 2, SHIP, SHIP_PALETTE, angle, big, smooth=False, **sq)
            c.blit_transformed(c.width * 0.7, c.height / 2, SHIP, SHIP_PALETTE, angle, big, smooth=True, **sq)
        elif name == "asteroids":
            for i in range(60):                                             # a few stars behind
                c.set(int(noise(i, 1, 3) * 7919) % c.width, int(noise(i, 2, 3) * 104729) % c.height, "#5a6a8a")
            for r in self.rocks:
                c.blit_transformed(r["x"] * c.width, r["y"] * c.height, r["rows"], ROCK_PALETTE, r["a"],
                                   big * 0.4, smooth=self.smooth, **sq)
            c.blit_transformed(c.width / 2, c.height / 2, SHIP, SHIP_PALETTE, math.sin(self.t) * 40, big * 0.5,
                               smooth=self.smooth, **sq)
        elif name == "zoom":
            k = (math.sin(self.t * 0.9) + 1) / 2
            scale = 0.3 + (big * 2.4 - 0.3) * k * k
            c.blit_transformed(c.width / 2, c.height / 2, SHIP, SHIP_PALETTE, math.sin(self.t * 0.5) * 12, scale,
                               smooth=self.smooth, **sq)
        else:
            size = (c.width, c.height)
            if self._scene is None or self._scene[0] != size:
                self._scene = (size, falls_scene(*size))
            c.blit(0, 0, self._scene[1], FALLS.palette(SCENE_PALETTE, self.t))
        c.draw(s, 0, 1)
        if name == "turn" and H > 4:
            for x, label in ((W * 3 // 10, "plain"), (W * 7 // 10, "smooth")):
                s.text(x - len(label) // 2, s.height - 3, label, "#8a98b0")
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        right = f" {self.mode} · smooth {'on' if self.smooth else 'off'} "
        s.text(max(x, W - len(right)), 0, right, "#8a98b0 on #10141c")
        key_hints(s, s.height - 1, [("1–4", "page"), ("s", "smooth"), ("↑↓", "speed"), ("m", "pixels"),
                                    ("space", "pause"), ("q", "quit")], 1)


__all__ = ["SpritesScene", "PAGES", "rock", "falls_scene", "SHIP", "SHIP_PALETTE"]
