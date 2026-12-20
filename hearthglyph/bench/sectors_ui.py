"""The sector-engine gallery: walk round a keep built from sectors (a hall, steps up to a
landing, a courtyard open to the sky, a window, a low passage and a dark crypt), and a dungeon
made from a grid of characters (:mod:`hearthglyph.engine.sector`). Walls, floors and ceilings
are textured, torches flicker, and things stand about: barrels, a tree, a statue, bones.

    hearthglyph sectors

1 keep · 2 dungeon · ↑↓ walk · ←→ turn · a d step aside · r f look up and down · c look ahead ·
space (or e) opens a door ahead · t textures · tab map · m pixel mode · q quits. The keep's crypt
is behind a door, and a lift in the courtyard rises to the wall walk when you step on it.
"""
from __future__ import annotations

import math

from ..engine.sector import Level, Machines, Mover, SectorView, Thing, bricks, flagstones, grass, planks
from ..term import Key, Scene, Surface, key_hints
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes

PAGES = ("keep", "dungeon")

STONE, DARK_STONE, WOOD = "#8a7a64", "#5a5048", "#7a5a3a"

STONE_WALL = flagstones(("#8a8274", "#7a7264", "#968e80", "#4a463e"), size=2.5)
DARK_WALL = flagstones(("#5a5450", "#4e4844", "#66605a", "#2a2624"), size=2.0, seed=7)
BRICK = bricks()
BLUE_WALL = bricks(("#4a5a7a", "#40506e", "#56668a", "#2a3040"), seed=5)
FLOOR = flagstones()
BOARDS = planks()
LAWN = grass()
WATER = grass(("#2a5a8a", "#2e6290", "#26527e", "#4a7aa8"), size=3, seed=9)
BEAMS = planks(("#3a3028", "#342a22", "#42382e", "#1e1814"), size=3, seed=8)
DOOR = planks(("#6a4a2a", "#5a3e24", "#7a5634", "#2a1e12"), size=1.5, seed=11)

TORCH = [[".a.", "aba", ".b.", ".c.", ".c.", ".c."],
         [".a.", "bab", ".b.", ".c.", ".c.", ".c."]]
TORCH_PAL = {"a": "#ffe080", "b": "#ff8a2a", "c": "#5a4030"}
BARREL = [".aaaa.", "abbbba", "cccccc", "abbbba", "abbbba", "cccccc", "abbbba", ".aaaa."]
BARREL_PAL = {"a": "#6a4a2a", "b": "#8a6038", "c": "#4a4a50"}
TREE = ["...aaa...", ".aabaaaa.", "aaaabbaaa", "abaaaaaba", ".aaabaaa.", "...aaa...", "....c....",
        "....c....", "....c....", "...ccc..."]
TREE_PAL = {"a": "#3a7a2a", "b": "#5a9a3a", "c": "#5a3a22"}
STATUE = ["..a..", ".aba.", "..a..", ".aaa.", "a.a.a", "..a..", ".a.a.", ".a.a.", "ccccc"]
STATUE_PAL = {"a": "#b8b0a0", "b": "#8a8274", "c": "#6a6458"}
BONES = ["..aa..", ".a..a.", "..aa..", "aaaaaa", ".a..a."]
BONES_PAL = {"a": "#d8d0b8"}


def keep() -> Level:
    """A small keep, each room a sector."""
    lv = Level()
    lv.add_sector([(0, 0), (14, 0), (14, 10), (0, 10)], floor=0, ceil=4, wall=STONE, wall_texture=STONE_WALL,
                  floor_color="#5a4a3a", ceil_color="#3a3028", floor_texture=FLOOR, ceil_texture=BEAMS,
                  name="hall", effect="flicker", speed=0.6, light=0.95)
    lv.add_sector([(5, -0.5), (9, -0.5), (9, 0), (5, 0)], floor=1.2, ceil=2.8, wall=STONE, wall_texture=STONE_WALL,
                  floor_color="#6a5a48", ceil_color="#3a3028", name="window")
    lv.add_sector([(0, -10), (14, -10), (14, -0.5), (0, -0.5)], floor=0, ceil=5, sky=True, wall="#4a6a3a",
                  wall_texture=BRICK, floor_color="#3a6a2a", floor_texture=LAWN, name="garden")
    for i in range(4):                                       # steps up to the landing
        lv.add_sector([(14 + i, 3), (15 + i, 3), (15 + i, 7), (14 + i, 7)], floor=0.5 * (i + 1), ceil=4.5,
                      wall=STONE, wall_texture=STONE_WALL, floor_color="#6a5a48", ceil_color="#3a3028",
                      floor_texture=FLOOR, ceil_texture=BEAMS, name="steps")
    lv.add_sector([(18, 2), (23, 2), (23, 8), (18, 8)], floor=2.0, ceil=5.0, wall=STONE, wall_texture=STONE_WALL,
                  floor_color=WOOD, floor_texture=BOARDS, ceil_color="#3a3028", ceil_texture=BEAMS, name="landing")
    lv.add_sector([(23, -2), (32, -2), (32, 12), (23, 12)], floor=1.0, ceil=6.5, sky=True, wall="#7a8a6a",
                  wall_texture=BRICK, floor_color="#4a7a3a", floor_texture=LAWN, name="courtyard")
    lv.add_sector([(32, 9), (35, 9), (35, 12), (32, 12)], floor=1.0, ceil=6.5, sky=True, wall="#7a8a6a",
                  wall_texture=BRICK, floor_color="#4a7a3a", floor_texture=LAWN, name="courtyard")
    lv.add_sector([(32, -2), (35, -2), (35, 6), (32, 6)], floor=3.5, ceil=6.5, sky=True, wall="#7a8a6a",
                  wall_texture=BRICK, floor_color="#6a6458", floor_texture=FLOOR, name="wall walk")
    lv.add_sector([(32, 6), (35, 6), (35, 9), (32, 9)], floor=1.0, ceil=6.5, sky=True, wall="#7a8a6a",
                  wall_texture=BRICK, lower="#5a5048", floor_color="#5a4a3a", floor_texture=BOARDS, name="lift",
                  tag="lift")
    lv.add_sector([(29, 12), (35, 12), (35, 16), (29, 16)], floor=0.4, ceil=6.5, sky=True, wall="#7a8a6a",
                  wall_texture=BRICK, floor_color="#2a5a8a", floor_texture=WATER, name="pool", effect="pulse",
                  speed=0.8)
    lv.add_sector([(4, 10), (8, 10), (8, 10.5), (4, 10.5)], floor=0, ceil=2.0, wall=WOOD, wall_texture=DOOR,
                  floor_color="#4a4038", ceil_color="#2a2420", light=0.8, name="door", tag="crypt door")
    lv.add_sector([(4, 10.5), (8, 10.5), (8, 14), (4, 14)], floor=0, ceil=2.0, wall=DARK_STONE,
                  wall_texture=DARK_WALL, floor_color="#4a4038", ceil_color="#2a2420", light=0.8, name="low passage")
    lv.add_sector([(1, 14), (12, 14), (12, 22), (1, 22)], floor=-0.5, ceil=2.6, wall=DARK_STONE,
                  wall_texture=DARK_WALL, floor_color="#3a3430", floor_texture=FLOOR, ceil_color="#1a1816",
                  light=0.55, effect="flicker", speed=1.4, name="crypt")
    lv.link()
    return lv


def keep_machines(lv: Level, say) -> Machines:
    """The keep's door to the crypt, the lift up to the wall walk, and what's said on the way."""
    m = Machines(lv)
    m.door("crypt door", wait=4.0)
    m.lift("lift", high=3.5, wait=3.0)
    m.on_enter("crypt", lambda who, s: say("The crypt is cold, and the torch gutters."), once=True)
    m.on_enter("wall walk", lambda who, s: say("The wall walk: the whole keep below you."), once=True)
    m.on_enter("lift", lambda who, s: say("The lift creaks."), once=True)
    return m


def dungeon_machines(lv: Level, say) -> Machines:
    m = Machines(lv)
    for s in lv.tagged("doorway"):
        m.door(s, wait=3.0)
    m.on_enter("dais", lambda who, s: say("You step up onto the dais."), once=True)
    return m


def keep_things() -> list[Thing]:
    """What stands about the keep."""
    return [Thing(0.6, 2, frames=TORCH, palette=TORCH_PAL, width=0.4, z=1.3, fps=5, name="torch"),
            Thing(0.6, 8, frames=TORCH, palette=TORCH_PAL, width=0.4, z=1.3, fps=4, name="torch"),
            Thing(12.8, 1.2, BARREL, BARREL_PAL, width=0.9, name="barrel"),
            Thing(12.6, 2.4, BARREL, BARREL_PAL, width=0.9, name="barrel"),
            Thing(21.5, 5, STATUE, STATUE_PAL, width=1.2, name="statue"),
            Thing(29, 3, TREE, TREE_PAL, width=3.0, name="tree"),
            Thing(26, 8, TREE, TREE_PAL, width=2.4, name="tree"),
            Thing(6, 19, BONES, BONES_PAL, width=0.9, name="bones"),
            Thing(10.6, 15, frames=TORCH, palette=TORCH_PAL, width=0.4, z=1.1, fps=6, name="torch")]


DUNGEON = """##############################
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
    "#": {"wall": "#7a6a5a", "texture": DARK_WALL},
    "B": {"wall": "#5a6a8a", "texture": BLUE_WALL},
    ".": {"floor": 0, "ceil": 3, "floor_color": "#4a4038", "ceil_color": "#2a2620", "floor_texture": FLOOR},
    "+": {"floor": 0, "ceil": 2.4, "floor_color": "#3a3a3a", "ceil_color": "#2a2620", "name": "doorway"},
    "~": {"floor": -0.6, "ceil": 3, "floor_color": "#2a4a7a", "ceil_color": "#2a2620", "name": "water",
          "floor_texture": WATER, "effect": "pulse"},
    "S": {"floor": 0.8, "ceil": 3, "floor_color": "#6a5a3a", "ceil_color": "#2a2620", "name": "dais",
          "floor_texture": BOARDS},
}


def dungeon() -> Level:
    """The raycaster's world: a grid, one sector per open cell."""
    return Level.from_grid(DUNGEON.splitlines(), DUNGEON_LEGEND)


def dungeon_things() -> list[Thing]:
    return [Thing(14, 15, STATUE, STATUE_PAL, width=1.2, z=0.8, name="statue"),
            Thing(9, 3, BARREL, BARREL_PAL, width=0.9, name="barrel"),
            Thing(10, 3, BARREL, BARREL_PAL, width=0.9, name="barrel"),
            Thing(50, 9, BONES, BONES_PAL, width=0.9, name="bones"),
            Thing(27, 15, frames=TORCH, palette=TORCH_PAL, width=0.4, z=1.2, name="torch")]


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
        self.things = [keep_things(), dungeon_things()]
        self.machines = [keep_machines(self.levels[0], self.say), dungeon_machines(self.levels[1], self.say)]
        self.plain = [self._untextured(lv) for lv in self.levels]
        self.textured = True
        self.map = False
        self.message = ""
        self.clock = 0.0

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
        elif k == "t":
            self.textured = not self.textured
            self._swap(self.textured)
        elif k == "c":
            self.you.pitch = 0.0
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
            self.app.toast(f"pixel mode: {self.mode}", "info", 1.2)
        elif k in ("space", "e"):
            said = self.machines[self.page].use(self.you)
            if said and said.startswith("locked"):
                self.say(said.capitalize())
        elif k in ("q", "escape"):
            self.app.quit()
        elif k in ("left", "right", "up", "down", "a", "d", "r", "f"):
            pass                                                # read as held keys in update
        else:
            return False
        return True

    def say(self, text: str) -> None:
        """A line for the player (a toast, when there's an app to show it)."""
        self.message = text
        if getattr(self, "app", None) is not None:
            self.app.toast(text, "info", 2.5)

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    @staticmethod
    def _untextured(lv: Level) -> tuple[list, list]:
        return ([w.texture for w in lv.walls],
                [(s.floor_texture, s.ceil_texture) for s in lv.sectors])

    def _swap(self, on: bool) -> None:
        """Textures on or off (to compare, and as the cheaper look)."""
        for lv, (walls, flats) in zip(self.levels, self.plain):
            for w, tex in zip(lv.walls, walls):
                w.texture = tex if on else None
            for s, (f, c) in zip(lv.sectors, flats):
                s.floor_texture, s.ceil_texture = (f, c) if on else (None, None)

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.clock += dt
        you = self.you
        turn = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        ahead = (1 if self.held("up") else 0) - (1 if self.held("down") else 0)
        aside = (1 if self.held("d") else 0) - (1 if self.held("a") else 0)
        look = (1 if self.held("r") else 0) - (1 if self.held("f") else 0)
        you.turn(turn * 110 * dt)
        you.look(look * 50 * dt)
        if ahead or aside:
            you.walk(ahead * 5.0 * dt, aside * 3.5 * dt)
        for m in self.machines:
            m.update(dt, [self.movers[self.machines.index(m)]])
        you.update(dt)

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        you = self.you
        view = self.views[self.page]
        view.draw(c, you.camera, self.things[self.page], self.clock)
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
                                    ("space", "use"), ("t", "textures"), ("tab", "map"), ("1-2", "page"),
                                    ("m", "pixels"), ("q", "quit")], 1)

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


__all__ = ["SectorsScene", "PAGES", "keep", "keep_things", "dungeon", "dungeon_things", "DUNGEON", "DUNGEON_LEGEND"]
