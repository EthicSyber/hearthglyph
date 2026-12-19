"""The isometric gallery: an island with a castle, for :mod:`hearthglyph.term.iso`.

    hearthglyph iso

Click a piece to choose it (or tab), then a tile to walk there; the tinted tiles are as far as
it goes in one move. ←→↑↓ move the camera (or drag with the right button), r and R turn the map,
+ and − (or the wheel) zoom, g grid, f follow, m pixel mode, space pauses, q quits.
"""
from __future__ import annotations

import random

from ..term import Key, Scene, Surface, key_hints
from ..term.iso import (DIRT, GRASS, SAND, STONE, WATER, IsoMap, IsoPawn, IsoTile, IsoTree, IsoView, rippling)
from ..term.keys import Mouse
from ..term.particles import noise
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

ZOOMS = (4, 6, 8, 10, 12, 16)
MOVE = 5                                                        # tiles a piece walks in one move
SPEED = 3.5                                                     # tiles a second

LEGEND = {
    "~": IsoTile(rippling(WATER), "#1e4a7a", walkable=False, name="water"),
    "s": IsoTile(SAND, "#a8915a", name="sand"),
    ".": IsoTile(GRASS, DIRT, name="grass"),
    "d": IsoTile(("#a07a4a", "#9a7446", "#a88252"), DIRT, name="road"),
    "r": IsoTile(("#7a7a72", "#72726a", "#828278"), "#5a5a52", name="rock"),
    "f": IsoTile(("#8e8a80", "#86827a"), "#6a665e", name="courtyard"),
    "#": IsoTile(STONE, "#6a6a72", height=2, walkable=False, name="wall"),
    "^": IsoTile(STONE, "#6a6a72", height=3, walkable=False, roof="#a8402a", name="tower"),
    "K": IsoTile(("#a0a0a8", "#98989e"), "#6e6e78", height=4, walkable=False, name="keep"),
}

CASTLE = ["^#####^",
          "#fffff#",
          "#fKKff#",
          "#fKKff#",
          "#fffff#",
          "^##d##^"]


def island(size: int = 26, seed: int = 3) -> IsoMap:
    """A generated island with a castle on its hill and a road down to the shore."""
    rows = [["~"] * size for _ in range(size)]
    heights = [[0] * size for _ in range(size)]
    mid = (size - 1) / 2
    raw = [[noise(x * 0.22, y * 0.22, seed) * 0.6 + noise(x * 0.5, y * 0.5, seed + 1) * 0.25 + 0.45
            - (((x - mid) / mid) ** 2 + ((y - mid) / mid) ** 2) ** 0.5 * 0.75 for x in range(size)] for y in range(size)]
    field = [[sum(raw[j][i] for j in range(max(0, y - 1), min(size, y + 2)) for i in range(max(0, x - 1), min(size, x + 2)))
              / ((min(size, y + 2) - max(0, y - 1)) * (min(size, x + 2) - max(0, x - 1)))
              for x in range(size)] for y in range(size)]           # smoothed, so ledges are long, not specks
    for y in range(size):
        for x in range(size):
            v = field[y][x]
            if v < 0.3 or min(x, y, size - 1 - x, size - 1 - y) < 2:       # open sea all round
                continue
            if v < 0.36:
                rows[y][x] = "s"
            elif v < 0.62:
                rows[y][x], heights[y][x] = ".", 1 + (v > 0.5)
            else:
                rows[y][x], heights[y][x] = "r", 3 + (v > 0.72)
    for y in range(size):                                    # a tile unlike all four neighbours joins them
        for x in range(size):
            around = [(rows[j][i], heights[j][i]) for i, j in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
                      if 0 <= i < size and 0 <= j < size]
            if len(around) == 4 and len(set(around)) == 1 and around[0] != (rows[y][x], heights[y][x]):
                rows[y][x], heights[y][x] = around[0]
    cx, cy = size // 2 - 3, size // 2 - 4
    for j, line in enumerate(CASTLE):                       # the castle on a level hilltop
        for i, ch in enumerate(line):
            rows[cy + j][cx + i], heights[cy + j][cx + i] = ch, 2
    for j in range(cy - 1, cy + len(CASTLE) + 1):
        for i in range(cx - 1, cx + len(CASTLE[0]) + 1):
            if rows[j][i] in "~sr." and not (cy <= j < cy + len(CASTLE) and cx <= i < cx + len(CASTLE[0])):
                rows[j][i], heights[j][i] = ".", 2
    gx = cx + CASTLE[-1].index("d")
    y = cy + len(CASTLE)
    while y < size and rows[y][gx] != "~":                   # the road down from the gate
        rows[y][gx] = "d"
        heights[y][gx] = max(1, 2 - (y - cy - len(CASTLE)) // 3) if heights[y][gx] else 0
        y += 1
    return IsoMap(["".join(r) for r in rows], LEGEND, heights=heights, view=IsoView(tile=8))


class IsoScene(Scene):
    """The gallery."""
    animated = True

    def __init__(self, seed: int = 3, mode: str | None = None):
        self.t = 0.0
        self.paused = False
        self.map = m = island(seed=seed)
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.canvas: PixelCanvas | None = None
        self.hover: tuple[int, int] | None = None
        self.follow = False
        self.drag: tuple[int, int] | None = None
        rnd = random.Random(seed)
        self.trees = [IsoTree(x + 0.5, y + 0.5, rnd.choice(("#3f7a34", "#47843a", "#376e2e")), rnd.uniform(0.55, 0.85))
                      for y in range(m.height) for x in range(m.width)
                      if m.rows[y][x] == "." and rnd.random() < 0.12]
        spots = [(x, y) for y in range(m.height) for x in range(m.width)
                 if m.rows[y][x] in "s.d" and not any(int(t.x) == x and int(t.y) == y for t in self.trees)]
        rnd.shuffle(spots)
        gate = next((x, y) for y in range(m.height) for x in range(m.width) if m.rows[y][x] == "d")
        home = sorted(spots, key=lambda p: abs(p[0] - gate[0]) + abs(p[1] - gate[1]))
        away = sorted(spots, key=lambda p: -(abs(p[0] - gate[0]) + abs(p[1] - gate[1])))
        self.blue = [IsoPawn(x + 0.5, y + 0.5, "#4a8ae0", name=f"knight {i + 1}") for i, (x, y) in enumerate(home[:3])]
        self.red = [IsoPawn(x + 0.5, y + 0.5, "#d04a3a", name=f"raider {i + 1}") for i, (x, y) in enumerate(away[:3])]
        self.chosen: IsoPawn | None = None
        self.choose(self.blue[0])
        self.walks: dict[int, list] = {}                     # id(pawn) → [path, step, progress]
        self.rnd = rnd
        self.wander = 2.0
        m.look_at(gate[0] + 0.5, gate[1] - 1.5)

    # -------------------------------------------------------------- pieces
    @property
    def pawns(self) -> list[IsoPawn]:
        return self.blue + self.red

    def tile_of(self, p: IsoPawn) -> tuple[int, int]:
        return int(p.x), int(p.y)

    def taken(self, but: IsoPawn | None = None) -> set[tuple[int, int]]:
        out = set()
        for p in self.pawns:
            if p is but:
                continue
            w = self.walks.get(id(p))
            out.add(w[0][-1] if w else self.tile_of(p))
        return out | {(int(t.x), int(t.y)) for t in self.trees}

    def reach(self) -> dict[tuple[int, int], int]:
        if self.chosen is None or id(self.chosen) in self.walks:
            return {}
        return self.map.reach(*self.tile_of(self.chosen), MOVE, blocked=self.taken(self.chosen))

    def walk(self, p: IsoPawn, goal: tuple[int, int], limit: int | None = MOVE) -> bool:
        path = self.map.path(self.tile_of(p), goal, blocked=self.taken(p))
        if not path or len(path) < 2 or (limit is not None and len(path) - 1 > limit):
            return False
        self.walks[id(p)] = [path, 0, 0.0]
        return True

    def choose(self, p: IsoPawn | None) -> None:
        if self.chosen is not None:
            self.chosen.ring = None
        self.chosen = p
        if p is not None:
            p.ring = "#ffe070"

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        m = self.map
        if isinstance(ev, Mouse):
            return self.mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("left", "right", "up", "down"):
            dx, dy = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}[k]
            m.scroll(dx, dy)
            self.follow = False
        elif k in ("r", "R"):
            m.view.turn = (m.view.turn + (1 if k == "r" else 3)) % 4
            self.app.toast(f"turned to {'NESW'[m.view.turn]}", "info", 0.8)
        elif k in ("+", "=", "-", "_"):
            self.zoom(1 if k in "+=" else -1)
        elif k == "g":
            m.view.grid = None if m.view.grid else "#2a3424"
        elif k == "f":
            self.follow = not self.follow
        elif k == "tab":
            i = next((j for j, p in enumerate(self.blue) if p is self.chosen), -1)
            self.choose(self.blue[(i + 1) % len(self.blue)])
            m.look_at(self.chosen.x, self.chosen.y)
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

    def zoom(self, by: int) -> None:
        v = self.map.view
        i = min(range(len(ZOOMS)), key=lambda j: abs(ZOOMS[j] - v.tile))
        v.tile = ZOOMS[max(0, min(len(ZOOMS) - 1, i + by))]

    def mouse(self, ev: Mouse) -> bool:
        if self.canvas is None:
            return False
        m = self.map
        if ev.action in ("scroll_up", "scroll_down"):
            self.zoom(1 if ev.action == "scroll_up" else -1)
            return True
        if ev.button == "right" and ev.action in ("press", "drag"):
            if self.drag is not None and ev.action == "drag":
                dx, dy = ev.x - self.drag[0], ev.y - self.drag[1]
                v = m.view
                m.scroll(-dx / max(1, v.tile), -dy * 2 / max(1, v.tile))
                self.follow = False
            self.drag = (ev.x, ev.y)
            return True
        if ev.action == "release":
            self.drag = None
        self.hover = m.pick_cell(self.canvas, ev.x, ev.y, 0, 1)
        if ev.action == "press" and ev.button == "left" and self.hover:
            mine = next((p for p in self.blue if self.tile_of(p) == self.hover), None)
            if mine is not None:
                self.choose(mine)
            elif self.chosen is not None and self.hover in self.reach():
                self.walk(self.chosen, self.hover)
        return True

    # -------------------------------------------------------------- time
    def update(self, dt: float) -> None:
        if self.paused:
            return
        self.t += dt
        m = self.map
        for p in self.pawns:
            w = self.walks.get(id(p))
            if not w:
                continue
            path, i, k = w
            k += dt * SPEED
            while k >= 1 and i < len(path) - 1:
                k -= 1
                i += 1
            if i >= len(path) - 1:
                p.x, p.y, p.z = path[-1][0] + 0.5, path[-1][1] + 0.5, None
                del self.walks[id(p)]
                continue
            (ax, ay), (bx, by) = path[i], path[i + 1]
            p.x, p.y = ax + 0.5 + (bx - ax) * k, ay + 0.5 + (by - ay) * k
            ha, hb = m.level(ax, ay), m.level(bx, by)                   # climb smoothly between levels
            p.z = ha + (hb - ha) * k - m.level(p.x, p.y)
            w[1], w[2] = i, k
        self.wander -= dt
        if self.wander <= 0:                                            # the raiders roam
            self.wander = self.rnd.uniform(1.5, 3.0)
            p = self.rnd.choice(self.red)
            if id(p) not in self.walks:
                spots = list(m.reach(*self.tile_of(p), 3, blocked=self.taken(p)))
                if spots:
                    self.walk(p, self.rnd.choice(spots), None)
        if self.follow and self.chosen is not None:
            m.look_at(self.chosen.x, self.chosen.y)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#0e1a2a")
        self.canvas = c
        m = self.map
        reach = self.reach()
        marks = {p: "#a8e0ff" for p in reach}
        if self.hover in reach and self.chosen is not None:
            for p in m.path(self.tile_of(self.chosen), self.hover, blocked=self.taken(self.chosen)) or ():
                marks[p] = "#ffe070"
        m.draw(c, self.trees + self.pawns, t=self.t, marks=marks)
        if self.hover:
            m.outline(c, *self.hover, "#ffffff")
        c.draw(s, 0, 1)
        if m.view.tile >= 8:                                            # names over the pieces
            for p in self.pawns:
                cx, cy = m.cell_of(c, p.x, p.y, m.level(p.x, p.y) + (p.z or 0) + 3.2)
                if 0 <= cy < H and p is self.chosen:
                    s.text(cx - len(p.name) // 2, cy + 1, p.name, "bold #ffe070")
        s.text(0, 0, " " * W, "on #10141c")
        s.text(1, 0, " ◆ isometric ", "bold #10141c on #e0b060")
        info = ""
        if self.hover:
            tile = m.tile(*self.hover)
            if tile:
                info = f"{tile.name} · level {m.level(*self.hover)} · {self.hover[0]},{self.hover[1]}"
                info += "" if tile.walkable else " · blocked"
        s.text(16, 0, info, "#c8d0e0 on #10141c")
        right = f" {'NESW'[m.view.turn]} · {self.mode} · zoom {m.view.tile:g} "
        s.text(max(16 + len(info) + 2, W - len(right)), 0, right, "#8a98b0 on #10141c")
        key_hints(s, s.height - 1, [("click", "choose / walk"), ("tab", "next"), ("←→↑↓", "camera"),
                                    ("r R", "turn"), ("+ −", "zoom"), ("g", "grid"), ("f", "follow"),
                                    ("m", "pixels"), ("q", "quit")], 1)


__all__ = ["IsoScene", "island", "LEGEND"]
