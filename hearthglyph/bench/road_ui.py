"""The pseudo-3D gallery: a road race, a Mode 7 kart track and a flight over an island
(:mod:`hearthglyph.term.road` and :mod:`hearthglyph.term.mode7`).

    hearthglyph road

1 race · 2 kart · 3 flight · ←→ steer · ↑ faster, ↓ brake (a: the throttle stays on by itself,
which it does at first, as not every terminal says when a key is let go) · ↑↓ climb and dive
in the flight · m pixel mode · space pauses · q quits.
"""
from __future__ import annotations

import math
import random

from ..term import Key, Scene, Surface, key_hints
from ..term.mode7 import Billboard, Mode7, Texture
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from ..term.road import Road, RoadView, Sprite

PAGES = ("race", "kart", "flight")

TREE = ["...aaa...", "..aabaa..", ".aaaaaaa.", "aabaaabaa", ".aaaaaaa.", "..aaaaa..", "....c....", "....c...."]
TREE_PALETTE = {"a": "#2f6e2a", "b": "#4a8a3a", "c": "#5a3a1a"}
PALM = ["aa...aa", ".aa.aa.", "..aaa..", "a.ac.a.", "...c...", "...c...", "...c...", "...c..."]
PALM_PALETTE = {"a": "#3a8a3a", "c": "#8a6a3a"}
SIGN = ["aaaaaa", "abbbba", "aaaaaa", "..c...", "..c..."]
SIGN_PALETTE = {"a": "#e8c040", "b": "#2a2a2a", "c": "#6a6a6a"}
CONE = [".a.", ".b.", "aaa"]
CONE_PALETTE = {"a": "#ff7a1a", "b": "#f0f0f0"}

CAR = ["...aaaaaaaa...", "..abbbbbbbba..", ".aaaaaaaaaaaa.", "aacaaaaaaaacaa", "aaaaaaaaaaaaaa",
       "dd.eeeeeeee.dd", "dd..........dd"]
CAR_PALETTE = {"a": "#d02a2a", "b": "#7ab8e8", "c": "#ffd27a", "d": "#1a1a1a", "e": "#3a3a3a"}
RIVAL_COLOURS = ("#2a6ad0", "#e8c040", "#2aa84a", "#e8e8e8", "#8a3ad0")

MAX_SPEED = 12000.0                                         # road units a second


def track() -> Road:
    """The race's road: bends, hills, trees, palms and signs, looping."""
    r = Road()
    r.straight(30).curve(60, 3).hill(60, 25).curve(80, -4, hill=-10).straight(25)
    r.curve(50, 5, hill=15).curve(50, -5).hill(70, -15).curve(90, 2.5).level(40).straight(20)
    r.scenery(TREE, TREE_PALETTE, every=4, side=-1.7, width=1100)
    r.scenery(PALM, PALM_PALETTE, every=6, side=1.8, width=1000, start=2)
    r.scenery(SIGN, SIGN_PALETTE, every=48, side=1.35, width=800, start=20, name="sign")
    return r


def kart_texture(size: int = 96) -> Texture:
    """A kart circuit: a looping track with kerbs and a start line, on grass."""
    rows = []
    cx = cy = size / 2
    for y in range(size):
        line = []
        for x in range(size):
            a = math.atan2(y - cy, x - cx)
            r = size * (0.33 + 0.07 * math.sin(a * 3))          # a wavy loop
            d = abs(math.hypot(x - cx, (y - cy) * 1.25) - r)
            if d < 4.5:
                ch = "s" if abs(a - math.pi / 2) < 0.06 and (x + y) % 2 else "r"
            elif d < 5.5:
                ch = "k" if int(a * 40) % 2 else "w"
            else:
                ch = "g" if (x // 3 + y // 3) % 2 else "h"
            line.append(ch)
        rows.append("".join(line))
    return Texture(rows, {"r": "#5a5a64", "s": "#f0f0f0", "k": "#d02a2a", "w": "#f0f0f0",
                          "g": "#4a8a3a", "h": "#42803a"}, scale=1.5)


def world_texture() -> Texture:
    """The isometric gallery's island, as a map to fly over."""
    from .iso_ui import island
    m = island(size=40)
    colours = {"~": "#2e66a6", "s": "#d8c48a", "g": "#5f9b4a", "H": "#4e8a3e", "d": "#a07a4a", "r": "#7a7a72",
               "f": "#8e8a80", "#": "#9a9aa0", "^": "#a8402a", "K": "#b0b0b8"}
    rows = []
    for y, row in enumerate(m.rows):                      # grass is "g" here ("." would be see-through)
        rows.append("".join(("H" if m.level(x, y) >= 2 else "g") if ch == "." else ch for x, ch in enumerate(row)))
    return Texture(rows, colours, scale=8, wrap=False, void="#2e66a6")


class RoadScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, mode: str | None = None, seed: int = 4):
        self.page = 0
        self.t = 0.0
        self.paused = False
        self.auto = True
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        rnd = random.Random(seed)
        self.road = track()
        self.view = RoadView(self.road, fog="#a8d0f8")
        self.z, self.x, self.speed = 0.0, 0.0, 0.0
        self.lap, self.lap_time, self.best = 1, 0.0, None
        self.bump = 0.0
        self.rivals = [{"z": rnd.uniform(2000, self.road.length * 0.6), "x": rnd.choice((-0.5, 0.0, 0.5)),
                        "speed": rnd.uniform(0.45, 0.7) * MAX_SPEED,
                        "sprite": Sprite(0, CAR, {**CAR_PALETTE, "a": c}, width=700)} for c in RIVAL_COLOURS]
        self.kart = Mode7(kart_texture(), angle=90, height=4.0, horizon=0.38, fov=75, fog="#b8d8f8",
                          fog_start=30, fog_end=110, sky=("#3a6ac8", "#b8d8f8"))
        tex = self.kart.floor
        size = tex.size[0]
        col = tex.width // 2                                     # start on the track, by the line
        rows = [j for j in range(tex.height // 2, tex.height) if tex.grid[j][col] in ("#5a5a64", "#f0f0f0")]
        self.kart.x = (col + 3) * tex.scale
        self.kart.y = (sum(rows) / len(rows) + 0.5) * tex.scale if rows else size / 2
        self.kart_speed = 0.0
        self.cones = []
        for _ in range(60):
            x, y = rnd.uniform(0, size), rnd.uniform(0, size)
            c = tex.sample(x, y)
            if c in ("#4a8a3a", "#42803a"):
                near = any(tex.sample(x + dx, y + dy) == "#5a5a64" for dx in (-9, 0, 9) for dy in (-9, 0, 9))
                self.cones.append(Billboard(x, y, CONE, CONE_PALETTE, width=1.0) if near
                                  else Billboard(x, y, TREE, TREE_PALETTE, width=rnd.uniform(4, 7)))
        self.fly = Mode7(world_texture(), x=160, y=300, angle=0, height=40, horizon=0.3, fov=80, fog="#c8dcf0",
                         fog_start=80, fog_end=420, sky=("#4a7ad0", "#c8dcf0"))

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "a":
            self.auto = not self.auto
            self.app.toast(f"throttle {'on by itself' if self.auto else 'on ↑'}", "info", 1.2)
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k == "space":
            self.paused = not self.paused
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right", "up", "down"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    # -------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        if self.paused:
            return
        dt = min(dt, 0.1)
        self.t += dt
        steer = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        gas = self.auto or self.held("up")
        brake = self.held("down")
        name = PAGES[self.page]
        if name == "race":
            self.race(dt, steer, gas, brake)
        elif name == "kart":
            self.drive_kart(dt, steer, gas, brake)
        else:
            f = self.fly
            f.turn(steer * 45 * dt)
            f.height = max(10.0, min(120.0, f.height + ((self.held("up") and 30) or (brake and -30) or 0) * dt))
            f.move(60 * dt)
            w, h = f.floor.size
            f.x, f.y = f.x % w, f.y % h

    def race(self, dt: float, steer: int, gas: bool, brake: bool) -> None:
        road = self.road
        seg = road.segment_at(self.z)
        pct = self.speed / MAX_SPEED
        dx = dt * 2.2 * pct
        self.x += steer * dx - dx * pct * seg.curve * 0.3           # bends push you outward
        if brake:
            self.speed -= MAX_SPEED * dt
        elif gas:
            self.speed += MAX_SPEED / 5 * dt
        else:
            self.speed -= MAX_SPEED / 5 * dt
        if abs(self.x) > 1 and self.speed > MAX_SPEED / 4:          # off the road: grass slows you
            self.speed -= MAX_SPEED / 2 * dt
        if abs(self.x) > 1.2 and self.view.sprite_at(self.x, self.z + 400, reach=0.15):
            self.speed = MAX_SPEED / 8                                # hit something
            self.bump = 0.4
        for r in self.rivals:
            r["z"] = (r["z"] + r["speed"] * dt) % road.length
            gap = (r["z"] - self.z) % road.length
            if gap < 300 and abs(r["x"] - self.x) < 0.45:            # ran into the back of one
                self.speed = min(self.speed, r["speed"] * 0.8)
                self.bump = 0.25
        self.x = max(-2.5, min(2.5, self.x))
        self.speed = max(0.0, min(MAX_SPEED, self.speed))
        self.bump = max(0.0, self.bump - dt)
        before = self.z
        self.z = (self.z + self.speed * dt) % road.length
        self.lap_time += dt
        if self.z < before:                                          # round again
            self.best = self.lap_time if self.best is None else min(self.best, self.lap_time)
            self.lap += 1
            self.lap_time = 0.0

    def drive_kart(self, dt: float, steer: int, gas: bool, brake: bool) -> None:
        k = self.kart
        on_track = k.floor.sample(*self._ahead(k, 2)) in ("#5a5a64", "#f0f0f0", "#d02a2a")
        top = 26.0 if on_track else 9.0
        if brake:
            self.kart_speed -= 40 * dt
        elif gas:
            self.kart_speed += 14 * dt
        else:
            self.kart_speed -= 8 * dt
        self.kart_speed = max(0.0, min(top, self.kart_speed if on_track or self.kart_speed < top
                                       else self.kart_speed - 30 * dt))
        k.turn(steer * (50 + self.kart_speed * 2) * dt)
        k.move(self.kart_speed * dt)
        w, h = k.floor.size
        k.x, k.y = k.x % w, k.y % h

    @staticmethod
    def _ahead(m: Mode7, d: float) -> tuple[float, float]:
        fx, fy = m.facing
        return m.x + fx * d, m.y + fy * d

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        name = PAGES[self.page]
        if name == "race":
            traffic = [(r["z"], Sprite(r["x"], r["sprite"].pixels, r["sprite"].palette, r["sprite"].width))
                       for r in self.rivals]
            self.view.draw(c, self.z, self.x, traffic=traffic)
            shake = (1 if int(self.t * 30) % 2 else -1) if self.bump else 0
            k = c.width / 3.2 / len(CAR[0])
            lean = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
            c.blit_transformed(c.width / 2 + shake, c.height - 1, CAR, CAR_PALETTE, angle=lean * 4, scale=k,
                               square=True, pivot=(len(CAR[0]) / 2, len(CAR)))
            info = f" lap {self.lap} · {self.lap_time:5.1f}s" + (f" · best {self.best:5.1f}s" if self.best else "")
            speed = f" {int(self.speed / MAX_SPEED * 240):3d} km/h "
        elif name == "kart":
            k = self.kart
            k.draw(c)
            k.billboards(c, self.cones, far=110)
            scale = c.width / 3.4 / len(CAR[0])
            c.blit_transformed(c.width / 2, c.height - 1, CAR, {**CAR_PALETTE, "a": "#2a6ad0"}, scale=scale,
                               square=True, pivot=(len(CAR[0]) / 2, len(CAR)))
            info = " kart · stay on the track"
            speed = f" {int(self.kart_speed * 4):3d} km/h "
        else:
            self.fly.draw(c)
            info = " flight · ←→ turn, ↑↓ climb and dive"
            speed = f" {int(self.fly.height * 10):4d} m "
        c.draw(s, 0, 1)
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        s.text(x, 0, info, "#c8d0e0 on #10141c")
        s.text(max(x + len(info) + 1, W - len(speed)), 0, speed, "bold #ffe070 on #10141c")
        key_hints(s, s.height - 1, [("1–3", "page"), ("←→", "steer"), ("↑↓", "gas · brake"),
                                    ("a", "throttle on" if not self.auto else "throttle off"), ("m", "pixels"),
                                    ("q", "quit")], 1)


__all__ = ["RoadScene", "PAGES", "track", "kart_texture", "world_texture"]
