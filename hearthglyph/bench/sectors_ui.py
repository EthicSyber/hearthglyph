"""The sector-engine gallery: walk round a keep built from sectors (a hall, steps up to a
landing, a courtyard open to the sky, a window, a low passage and a dark crypt), and a dungeon
made from a grid of characters (:mod:`hearthglyph.engine.sector`).

    hearthglyph sectors

1 keep · 2 dungeon · ↑↓ walk · ←→ turn · a d step aside · r f look up and down · c look ahead ·
tab map · m pixel mode · q quits.
"""
from __future__ import annotations

import math

from ..engine.sector import Level, Mover, SectorView
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

PAGES = ("keep", "dungeon")

STONE, DARK_STONE, WOOD = "#8a7a64", "#5a5048", "#7a5a3a"


def keep() -> Level:
    """A small keep, each room a sector."""
    lv = Level()
    lv.add_sector([(0, 0), (14, 0), (14, 10), (0, 10)], floor=0, ceil=4, wall=STONE,
                  floor_color="#5a4a3a", ceil_color="#3a3028", name="hall")
    lv.add_sector([(5, -0.5), (9, -0.5), (9, 0), (5, 0)], floor=1.2, ceil=2.8, wall=STONE,
                  floor_color="#6a5a48", ceil_color="#3a3028", name="window")
    lv.add_sector([(0, -10), (14, -10), (14, -0.5), (0, -0.5)], floor=0, ceil=5, sky=True, wall="#4a6a3a",
                  floor_color="#3a6a2a", name="garden")
    for i in range(4):                                       # steps up to the landing
        lv.add_sector([(14 + i, 3), (15 + i, 3), (15 + i, 7), (14 + i, 7)], floor=0.5 * (i + 1), ceil=4.5,
                      wall=STONE, floor_color="#6a5a48", ceil_color="#3a3028", name="steps")
    lv.add_sector([(18, 2), (23, 2), (23, 8), (18, 8)], floor=2.0, ceil=5.0, wall=STONE, floor_color=WOOD,
                  ceil_color="#3a3028", name="landing")
    lv.add_sector([(23, -2), (35, -2), (35, 12), (23, 12)], floor=1.0, ceil=6.5, sky=True, wall="#7a8a6a",
                  floor_color="#4a7a3a", name="courtyard")
    lv.add_sector([(29, 12), (35, 12), (35, 16), (29, 16)], floor=0.4, ceil=6.5, sky=True, wall="#7a8a6a",
                  floor_color="#2a5a8a", name="pool")
    lv.add_sector([(4, 10), (8, 10), (8, 14), (4, 14)], floor=0, ceil=2.0, wall=DARK_STONE,
                  floor_color="#4a4038", ceil_color="#2a2420", light=0.8, name="low passage")
    lv.add_sector([(1, 14), (12, 14), (12, 22), (1, 22)], floor=-0.5, ceil=2.6, wall=DARK_STONE,
                  floor_color="#3a3430", ceil_color="#1a1816", light=0.45, name="crypt")
    lv.link()
    return lv


DUNGEON = """\
##############################
#............#...............#
#..~~~.......#.......B.......#
#..~~~.......+.......B.......#
#............#...............#
#####+########.......B.......#
#............#...............#
#.....SSSS...#####+###########
#.....SSSS...................#
#............................#
##############################"""

DUNGEON_LEGEND = {
    "#": {"wall": "#7a6a5a"},
    "B": {"wall": "#5a6a8a"},
    ".": {"floor": 0, "ceil": 3, "floor_color": "#4a4038", "ceil_color": "#2a2620"},
    "+": {"floor": 0, "ceil": 2.4, "floor_color": "#3a3a3a", "ceil_color": "#2a2620", "name": "doorway"},
    "~": {"floor": -0.6, "ceil": 3, "floor_color": "#2a4a7a", "ceil_color": "#2a2620", "name": "water"},
    "S": {"floor": 0.8, "ceil": 3, "floor_color": "#6a5a3a", "ceil_color": "#2a2620", "name": "dais"},
}


def dungeon() -> Level:
    """The raycaster's world: a grid, one sector per open cell."""
    return Level.from_grid(DUNGEON.splitlines(), DUNGEON_LEGEND)


class SectorsScene(Scene):
    """The gallery."""
    animated = True
    key_releases = True

    def __init__(self, mode: str | None = None):
        self.page = 0
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.levels = [keep(), dungeon()]
        self.views = [SectorView(self.levels[0], fog="#0c0c12", fog_end=45, sky=("#1a2a6a", "#8aa8d8")),
                      SectorView(self.levels[1], fog="#06060a", fog_end=30)]
        self.movers = [Mover(self.levels[0], 3, 5, angle=90), Mover(self.levels[1], 3, 17, angle=90)]
        self.map = False

    @property
    def you(self) -> Mover:
        return self.movers[self.page]

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(PAGES):
            self.page = int(k) - 1
        elif k == "tab":
            self.map = not self.map
        elif k == "c":
            self.you.pitch = 0.0
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right", "up", "down", "a", "d", "r", "f"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        you = self.you
        turn = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        ahead = (1 if self.held("up") else 0) - (1 if self.held("down") else 0)
        aside = (1 if self.held("d") else 0) - (1 if self.held("a") else 0)
        look = (1 if self.held("r") else 0) - (1 if self.held("f") else 0)
        you.turn(turn * 110 * dt)
        you.look(look * 50 * dt)
        if ahead or aside:
            you.walk(ahead * 5.0 * dt, aside * 3.5 * dt)
        you.update(dt)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        you = self.you
        view = self.views[self.page]
        view.draw(c, you.camera)
        if self.map:
            self.draw_map(c)
        else:                                                   # a crosshair
            mx, my = c.width // 2, c.height // 2
            for dx in (-2, -1, 1, 2):
                c.set(mx + dx, my, "#f0e0c0")
            for dy in (-1, 1):
                c.set(mx, my + dy, "#f0e0c0")
        c.draw(s, 0, 1)
        sec = self.levels[self.page].sectors[you.sector]
        s.text(0, 0, " " * W, "on #10141c")
        x = 1
        for i, page in enumerate(PAGES):
            label = f" {i + 1} {page} "
            s.text(x, 0, label, "bold #10141c on #e0b060" if i == self.page else "#c8b890 on #10141c")
            x += len(label) + 1
        info = f" {sec.name or 'sector ' + str(you.sector)} · floor {sec.floor:g} · ceiling " + \
               ("sky" if sec.sky else f"{sec.ceil:g}") + f" · {view.drawn} sectors drawn"
        s.text(x, 0, info, "#c8d0e0 on #10141c")
        key_hints(s, s.height - 1, [("↑↓", "walk"), ("←→", "turn"), ("a d", "aside"), ("r f", "look"),
                                    ("tab", "map"), ("1-2", "page"), ("m", "pixels"), ("q", "quit")], 1)

    def draw_map(self, c: PixelCanvas) -> None:
        """The level from above, round where you are."""
        lv = self.levels[self.page]
        you = self.you
        size = min(c.width, int(c.height * c.aspect)) * 0.45
        ox, oy = c.width - size - 2, 2
        k = size / 24                                            # 24 units across
        for x in range(int(ox), int(ox + size)):
            for y in range(int(oy), int(oy + size / c.aspect)):
                c.set(x, y, "#101018")

        def at(px: float, py: float) -> tuple[float, float]:
            return ox + size / 2 + (px - you.x) * k, oy + (size / 2 + (py - you.y) * k) / c.aspect

        x0, y0, x1, y1 = ox, oy, ox + size, oy + size / c.aspect
        for si, sec in enumerate(lv.sectors):
            for wi in sec.walls:
                w = lv.walls[wi]
                if w.portal is not None:
                    other = lv.sectors[w.portal]
                    if (other.floor, other.ceil) == (sec.floor, sec.ceil) or w.portal < si:
                        continue                             # an opening to the same kind of room: not drawn
                self._map_line(c, lv, w, at, (x0, y0, x1, y1))
        cx, cy = at(you.x, you.y)
        a = math.radians(you.angle)
        for i in range(4):
            c.set(int(cx + math.sin(a) * i), int(cy - math.cos(a) * i / c.aspect), "#ffd040")
        c.set(int(cx), int(cy), "#ff5a3a")

    @staticmethod
    def _map_line(c: PixelCanvas, lv: Level, w, at, box) -> None:
        """One wall on the map: solid ones light, openings between different rooms dim."""
        x0, y0, x1, y1 = box
        (ax, ay), (bx, by) = lv.vertices[w.a], lv.vertices[w.b]
        (sx, sy), (ex, ey) = at(ax, ay), at(bx, by)
        if max(sx, ex) < x0 or min(sx, ex) > x1 or max(sy, ey) < y0 or min(sy, ey) > y1:
            return
        colour = "#5a5a68" if w.portal is not None else "#e0d0b0"
        steps = int(max(abs(ex - sx), abs(ey - sy))) + 1
        for i in range(steps + 1):
            px, py = sx + (ex - sx) * i / steps, sy + (ey - sy) * i / steps
            if x0 <= px < x1 and y0 <= py < y1:
                c.set(int(px), int(py), colour)


__all__ = ["SectorsScene", "PAGES", "keep", "dungeon", "DUNGEON", "DUNGEON_LEGEND"]
