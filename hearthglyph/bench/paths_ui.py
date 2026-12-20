"""The pathfinding gallery: hunters, flankers, runaways and a crowd, and the maps they follow.

    hearthglyph paths

You're the ``@``; move with the arrows (they move when you do, a step for each of yours, or in
real time with ``t``). Pages:

1. **chase**: three hunters, each finding its own way to you by A*;
2. **flank**: three hunters sharing out the ways round, so they come from different sides;
3. **flee**: rabbits running from you, round corners and out of dead ends;
4. **crowd**: thirty walkers following one flow field to you.

``m`` shows the map they follow (heat: near is bright), ``f`` its directions, ``d`` lets
walkers go diagonally, a click (or ``w`` on your cell's neighbour ahead) adds or knocks down a
wall, ``r`` starts the page again, ``q`` quits.
"""
from __future__ import annotations

import bisect
import random

from ..engine.paths import UNREACHED, DijkstraMap, FlowField, Grid, astar, flank
from ..term import Key, Mouse, Scene, Surface, key_hints

MAZE = [
    "##############################################",
    "#..........#...........#.....................#",
    "#..........#...........#.....................#",
    "#...####...#....###....#....#########...#....#",
    "#...#.....................#.........#...#....#",
    "#...#......#.....#........#.........#...#....#",
    "#...########.....#.....#..#####.#####...######",
    "#..........#.....#.....#.....................#",
    "#..........#.....#######.....................#",
    "####.#######...........#.....#######.........#",
    "#..........#...........#.....#.....#.....#...#",
    "#..........#...........#.....#.....#.....#...#",
    "#..........######.######.....#.....#.....#...#",
    "#............................#.....#.....#...#",
    "#..........#...........#...........#.........#",
    "##############################################",
]
PAGES = ("chase", "flank", "flee", "crowd")
ARROWS = {(1, 0): "→", (-1, 0): "←", (0, 1): "↓", (0, -1): "↑", (1, 1): "↘", (1, -1): "↗", (-1, 1): "↙",
          (-1, -1): "↖", (0, 0): "·"}
HEAT = ["#ffe6a0", "#ffcf5a", "#ffb36b", "#ff8c42", "#e0602a", "#b0402a", "#80302a", "#5a2428", "#3a1c24",
        "#2a1820"]


class PathsScene(Scene):
    """The pathfinding gallery (see the module's notes)."""
    animated = True
    mouse_moves = True

    def __init__(self, seed: int = 7):
        self.seed = seed
        self.page = 0
        self.diagonal = False
        self.show_map = True
        self.show_flow = False
        self.realtime = False
        self.clock = 0.0
        self.walls_changed: set[tuple[int, int]] = set()
        self.reset()

    # ----------------------------------------------------------------- state
    def grid(self) -> Grid:
        rows = [list(r) for r in MAZE]
        for x, y in self.walls_changed:
            rows[y][x] = "." if rows[y][x] == "#" else "#"
        return Grid.from_rows(["".join(r) for r in rows], diagonal=self.diagonal)

    def reset(self) -> None:
        self.rng = random.Random(self.seed)
        self.g = self.grid()
        self.you = (20, 7)
        open_cells = [c for c in self.g.cells() if abs(c[0] - self.you[0]) + abs(c[1] - self.you[1]) > 12]
        page = PAGES[self.page]
        n = {"chase": 3, "flank": 3, "flee": 6, "crowd": 30}[page]
        self.walkers = self.rng.sample(open_cells, n) if page != "flee" else \
            self.rng.sample([c for c in self.g.cells() if abs(c[0] - self.you[0]) + abs(c[1] - self.you[1]) < 9
                             and c != self.you], n)
        self.caught = 0
        self.turns = 0
        self.think()

    def think(self) -> None:
        """The maps for where things stand now."""
        page = PAGES[self.page]
        self.toward = DijkstraMap(self.g, [self.you])
        self.away = self.toward.flee() if page == "flee" else None
        self.flanks = flank(self.g, self.you, self.walkers) if page == "flank" else None
        self.flow = FlowField(self.toward) if page == "crowd" else None
        self.shown_flow = FlowField(self.shown_map()) if self.show_flow else None
        self.routes = [astar(self.g, w, self.you) or [w] for w in self.walkers] if page == "chase" else []

    def shown_map(self) -> DijkstraMap:
        if self.away is not None:
            return self.away
        if self.flanks:
            return self.flanks[-1]
        return self.toward

    # ------------------------------------------------------------------ turns
    def move_you(self, dx: int, dy: int) -> None:
        x, y = self.you[0] + dx, self.you[1] + dy
        if self.g.walkable(x, y):
            self.you = (x, y)
        self.turn()

    def turn(self) -> None:
        """Everyone else takes a step."""
        self.turns += 1
        page = PAGES[self.page]
        taken = set(self.walkers)
        moved = []
        for i, w in enumerate(self.walkers):
            taken.discard(w)
            if page == "chase":
                route = astar(self.g, w, self.you, blocked=taken)
                nxt = route[1] if route and len(route) > 1 else w
            elif page == "flank":
                nxt = self.flanks[i].step(*w, blocked=taken) or w
            elif page == "flee":
                nxt = self.away.step(*w, blocked=taken | {self.you}) or w
            else:
                dx, dy = self.flow.direction(*w)
                nxt = (w[0] + dx, w[1] + dy)
                if nxt in taken or not self.g.walkable(*nxt):
                    nxt = self.toward.step(*w, blocked=taken) or w
            if nxt == self.you and page != "flee":
                self.caught += 1
                nxt = w
            taken.add(nxt)
            moved.append(nxt)
        self.walkers = moved
        self.think()

    def toggle_wall(self, x: int, y: int) -> None:
        if 0 < x < len(MAZE[0]) - 1 and 0 < y < len(MAZE) - 1 and (x, y) != self.you and (x, y) not in self.walkers:
            self.walls_changed ^= {(x, y)}
            self.g = self.grid()
            self.think()

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left":
            gx, gy = (ev.x - self._ox) // 2, ev.y - self._oy
            self.toggle_wall(gx, gy)
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        moves = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        if k in moves:
            self.move_you(*moves[k])
        elif k in ("1", "2", "3", "4"):
            self.page = int(k) - 1
            self.reset()
        elif k == "tab":
            self.page = (self.page + 1) % len(PAGES)
            self.reset()
        elif k == "m":
            self.show_map = not self.show_map
        elif k == "f":
            self.show_flow = not self.show_flow
            self.think()
        elif k == "d":
            self.diagonal = not self.diagonal
            self.g = self.grid()
            self.think()
        elif k == "t":
            self.realtime = not self.realtime
        elif k == "r":
            self.reset()
        elif k == ".":
            self.turn()
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if not self.realtime:
            return
        self.clock += min(dt, 0.1)
        while self.clock >= 0.18:
            self.clock -= 0.18
            self.turn()

    # ------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        page = PAGES[self.page]
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"{i + 1} {p}" for i, p in enumerate(PAGES))
        s.text(1, 0, "Paths · " + tabs, "#c8c0b0 on #10141c")
        x = len("Paths · ") + 1 + sum(len(f"{i + 1} {p}") + 2 for i, p in enumerate(PAGES[:self.page]))
        s.text(x, 0, f"{self.page + 1} {page}", "bold #10141c on #ffd27a")
        gw, gh = len(MAZE[0]) * 2, len(MAZE)
        self._ox, self._oy = max(0, (W - gw) // 2), 2
        dmap = self.shown_map()
        finite = sorted(v for v in dmap.values if v != UNREACHED)      # shaded by rank: even spread
        n = max(1, len(finite))
        for y in range(gh):
            for gx in range(len(MAZE[0])):
                cx, cy = self._ox + gx * 2, self._oy + y
                if cx + 1 >= W or cy >= H - 2:
                    continue
                if not self.g.walkable(gx, y):
                    s.text(cx, cy, "██", "#4a4058")
                    continue
                bg = "#14121c"
                if self.show_map:
                    v = dmap.at(gx, y)
                    if v != UNREACHED:
                        k = bisect.bisect_left(finite, v) / n
                        bg = HEAT[min(len(HEAT) - 1, int(k * len(HEAT)))]
                        bg = _dim(bg)
                text, fg = "  ", "#c8c0b0"
                if self.shown_flow is not None:
                    text, fg = ARROWS[self.shown_flow.direction(gx, y)] + " ", "#8a8078"
                s.text(cx, cy, text, f"{fg} on {bg}")
        for route in self.routes:                         # the hunters' A* paths
            for gx, gy in route[1:-1]:
                s.text(self._ox + gx * 2, self._oy + gy, "·", "bold #ff6a5a")
        glyph = {"chase": ("h", "#ff5a4a"), "flank": ("h", "#ff8a3a"), "flee": ("r", "#7ad06a"),
                 "crowd": ("o", "#7ab0ff")}[page]
        for gx, gy in self.walkers:
            s.text(self._ox + gx * 2, self._oy + gy, glyph[0], f"bold {glyph[1]}")
        s.text(self._ox + self.you[0] * 2, self._oy + self.you[1], "@", "bold #ffffff")
        info = {"chase": "each hunter finds its own way by A* (its path dotted)",
                "flank": "the hunters share the ways round: each next one finds the others' routes dearer",
                "flee": "a fleeing map: round corners and out of dead ends, not just away",
                "crowd": "thirty walkers, one flow field"}[page]
        row = self._oy + gh + 1
        s.text(1, row, f"{info} · turn {self.turns}" + (f" · caught you {self.caught}×" if self.caught else ""),
               "#a8a090")
        s.text(1, row + 1, f"map {'on' if self.show_map else 'off'} · flow {'on' if self.show_flow else 'off'} · "
                           f"diagonal {'on' if self.diagonal else 'off'} · {'real time' if self.realtime else 'turns'}",
               "#7a7468")
        key_hints(s, H - 1, [("arrows", "move"), ("1-4", "page"), ("m", "map"), ("f", "flow"), ("d", "diagonal"),
                             ("t", "real time"), ("click", "wall"), ("r", "again"), ("q", "quit")], 1)


def _dim(colour: str) -> str:
    from ..term.chroma import darken
    return darken(colour, 0.55)


__all__ = ["MAZE", "PAGES", "PathsScene"]
