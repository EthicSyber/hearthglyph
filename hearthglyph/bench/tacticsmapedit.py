"""The battle-map editor: paint a tactics board's ground and heights, put each side's units down,
dress the sides as factions, and play it.

    hearthglyph tacticsmap [battle.json]

Without a file it starts from the sample battle (the ford). Three modes, ``tab`` to change:

- **ground**: a ground's key chooses what to paint (the sidebar lists them: grass ``.``, road
  ``,``, bridge ``=``, forest ``T``, hill ``^``, marsh ``"``, sand ``_``, fort ``F``, water ``~``,
  rock ``#``), or ``[`` and ``]`` go through them; **click** or **drag**, or **enter** at the
  cursor, paints it; ``f`` fills the patch under the cursor; a **right-click** picks up the ground
  there.
- **height**: a digit (``0`` to ``9``) chooses the height to paint, and a click, drag or enter
  paints it; ``+`` and ``-`` raise and lower the tile under the cursor; a right-click picks up
  the height there.
- **units**: ``j`` and ``J`` go through the jobs and ``t`` through the sides (1 to 4); a click or
  enter puts one down facing the way chosen with ``o`` (a unit already there is replaced); a
  right-click or ``x`` takes away the unit there. On a unit: ``o`` turns it, ``l`` makes it its
  side's leader (or not), ``N`` names it and ``k`` goes through the special looks its side's
  faction has (a hero, a griffon rider). ``F`` dresses the chosen side as the next faction (the
  white knights, the black knights, or none).

In any mode: the arrows move the cursor (shift for five), ``v`` shows the board up close as the
lab does (``r`` and ``R`` turn it there), ``G`` switches the goal between routing the other side and
felling its leader, ``s`` resizes the board, ``n`` names the battle and ``a`` says what it is,
``g`` plays it in the tactics lab against the computer, ctrl+z undoes, ctrl+s saves and ``q``
quits. The sidebar lists anything that would spoil the battle.
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine.tactics import FACINGS, GOALS, GROUNDS, JOBS, SAMPLE, Placed, TacticsMap, jobs_from_data, jobs_to_data, \
    load_tactics, save_tactics
from ..errors import HearthglyphException
from ..term import Key, Mouse, Scene, Surface, alert, ask_text, key_hints
from ..term.pixels import PixelCanvas, pixel_mode
from .tactics_factions import FACTIONS
from .tactics_looks import Figure, iso_map, trees
from .tactics_ui import ARROWS, TEAMS

SIDE = 30                          # the sidebar's width
TW, TH = 4, 2                      # cells a tile across and down, from above
MODES = ("ground", "height", "units")
SIDES = (1, 2, 3, 4)
TURNS = ("n", "e", "s", "w")
PATTERNS = {"forest": "♣ ♣ ", "hill": "^ ^ ", "marsh": "˷ ˷ ", "water": "≈ ≈ ", "rock": "▓▓▓▓", "fort": "▙▟▙▟",
            "sand": ". . ", "bridge": "════"}
MAX_SIZE = (60, 40)


def _mix(a: str, b: str, k: float) -> str:
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(ca, cb))


def looks_of(faction: str | None) -> list[str]:
    """The special looks a faction has beyond its jobs (``""`` first, for none)."""
    if faction not in FACTIONS:
        return [""]
    return [""] + [k for k in FACTIONS[faction].sprites if k not in JOBS]


class TacticsMapEditor(Scene):
    """The battle-map editor (see the module's notes).

    :param path: a battle file to open (and save to); without one, a copy of the sample battle
    :param back: called to leave, when another scene opened this one
    :param jobs: a game's own jobs, for a battle without its own (they aren't saved into it, but
        they're what it's played and checked with)
    """
    mouse_moves = True

    def __init__(self, path: Any = None, back: Callable[[], Any] | None = None, jobs: dict | None = None):
        self.path, self.back, self.shared = path, back, jobs
        self.map = load_tactics(path) if path is not None and Path(path).exists() else copy.deepcopy(SAMPLE)
        self._square()
        self.mode = "ground"
        self.brush, self.height = ".", 1
        self.job, self.team, self.facing = "soldier", 1, "n"
        self.cursor = [self.map_width // 2, len(self.map.rows) // 2]
        self.cam = [0, 0]
        self.undo: list[TacticsMap] = []
        self.dirty = False
        self.close = False             # up close, as the lab draws it
        self.turned = 0
        self.canvas: PixelCanvas | None = None
        self.screen = (100, 30)
        self._stroke = False
        self.problems = self.check()

    def check(self) -> list[str]:
        return self.map.problems(set(FACTIONS), self.shared)

    # ------------------------------------------------------------------ the board
    @property
    def map_width(self) -> int:
        return max(len(r) for r in self.map.rows)

    @property
    def map_height(self) -> int:
        return len(self.map.rows)

    def _square(self) -> None:
        """Every row the same width and a height for every tile."""
        w, h = self.map_width, self.map_height
        self.map.rows = [r.ljust(w, "#") for r in self.map.rows]
        hs = list(self.map.heights) + [""] * (h - len(self.map.heights))
        self.map.heights = [hs[y][:w].ljust(w, "0") for y in range(h)]

    @property
    def jobs(self) -> dict:
        return jobs_from_data(self.map.jobs) if self.map.jobs else (self.shared or JOBS)

    def ground_at(self, x: int, y: int):
        return GROUNDS.get(self.map.rows[y][x], GROUNDS["#"])

    def height_at(self, x: int, y: int) -> int:
        return int(self.map.heights[y][x])

    def unit_at(self, x: int, y: int) -> Placed | None:
        return next((p for p in self.map.units if (p.x, p.y) == (x, y)), None)

    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.map_width and 0 <= y < self.map_height

    # ------------------------------------------------------------------ changes
    def change(self, fn: Callable[[], Any], keep: bool = True) -> None:
        if keep:
            self.undo.append(copy.deepcopy(self.map))
            del self.undo[:-200]
        fn()
        self.dirty = True
        self.problems = self.check()

    def _set(self, rows: list[str], x: int, y: int, ch: str) -> None:
        rows[y] = rows[y][:x] + ch + rows[y][x + 1:]

    def paint(self, x: int, y: int, keep: bool = True) -> None:
        """Paint the ground or the height (by the mode) at a tile."""
        if self.mode == "height":
            if self.height_at(x, y) != self.height:
                self.change(lambda: self._set(self.map.heights, x, y, str(self.height)), keep)
        elif self.map.rows[y][x] != self.brush:
            self.change(lambda: self._set(self.map.rows, x, y, self.brush), keep)

    def fill(self, x: int, y: int) -> None:
        """Paint the ground over the patch of the same ground under ``(x, y)``."""
        was = self.map.rows[y][x]
        if was == self.brush:
            return

        def do():
            todo, seen = [(x, y)], {(x, y)}
            while todo:
                cx, cy = todo.pop()
                self._set(self.map.rows, cx, cy, self.brush)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if self.inside(nx, ny) and (nx, ny) not in seen and self.map.rows[ny][nx] == was:
                        seen.add((nx, ny))
                        todo.append((nx, ny))
        self.change(do)

    def lift(self, x: int, y: int, by: int) -> None:
        h = max(0, min(9, self.height_at(x, y) + by))
        if h != self.height_at(x, y):
            self.change(lambda: self._set(self.map.heights, x, y, str(h)))

    def put(self, x: int, y: int) -> None:
        """Put a unit of the chosen job and side at a tile (in place of one there)."""
        def do():
            self.map.units = [p for p in self.map.units if (p.x, p.y) != (x, y)]
            self.map.units.append(Placed(self.job, self.team, x, y, self.facing))
        self.change(do)

    def take(self, x: int, y: int) -> None:
        if self.unit_at(x, y) is not None:
            self.change(lambda: setattr(self.map, "units", [p for p in self.map.units if (p.x, p.y) != (x, y)]))

    def turn_unit(self, p: Placed) -> None:
        self.change(lambda: setattr(p, "facing", TURNS[(TURNS.index(p.facing) + 1) % 4]
                                    if p.facing in TURNS else "n"))

    def lead(self, p: Placed) -> None:
        """Make ``p`` its side's leader (the side's only one), or not."""
        def do():
            was = p.leader
            for q in self.map.units:
                if q.team == p.team:
                    q.leader = False
            p.leader = not was
        self.change(do)

    def next_look(self, p: Placed) -> None:
        looks = looks_of(self.map.factions.get(p.team))
        if len(looks) < 2:
            self.note("Its side's faction has no special looks (F dresses a side).")
            return
        i = looks.index(p.look) if p.look in looks else 0
        self.change(lambda: setattr(p, "look", looks[(i + 1) % len(looks)]))

    def dress(self, team: int) -> None:
        """Dress side ``team`` as the next faction, or none after the last."""
        names = [None] + list(FACTIONS)
        now = self.map.factions.get(team)
        nxt = names[(names.index(now) + 1) % len(names)] if now in names else None

        def do():
            if nxt is None:
                self.map.factions.pop(team, None)
            else:
                self.map.factions[team] = nxt
            for p in self.map.units:                      # looks the new faction hasn't go
                if p.team == team and p.look not in looks_of(nxt):
                    p.look = ""
        self.change(do)

    def resize(self, text: str) -> None:
        """Make the board ``W×H`` (``20x10``): new tiles are grass at height 0; units left off
        it go."""
        try:
            w, h = (int(n) for n in text.lower().replace("×", "x").split("x"))
        except ValueError:
            self.note("Give the size as width x height, 20x10 say.")
            return
        if not (4 <= w <= MAX_SIZE[0] and 4 <= h <= MAX_SIZE[1]):
            self.note(f"Between 4x4 and {MAX_SIZE[0]}x{MAX_SIZE[1]}.")
            return

        def do():
            rows = [r[:w].ljust(w, ".") for r in self.map.rows[:h]] + ["." * w] * max(0, h - self.map_height)
            heights = [r[:w].ljust(w, "0") for r in self.map.heights[:h]] + ["0" * w] * max(0, h - self.map_height)
            self.map.rows, self.map.heights = rows, heights
            self.map.units = [p for p in self.map.units if p.x < w and p.y < h]
        self.change(do)
        self.cursor = [min(self.cursor[0], w - 1), min(self.cursor[1], h - 1)]

    def note(self, text: str) -> None:
        if getattr(self, "app", None) is not None:
            self.app.toast(text[:90], "info", 2.5)

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.click(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        x, y = self.cursor
        here = self.unit_at(x, y)
        arrows = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
        if k.split("+")[-1] in arrows and k.replace("shift+", "") in arrows:
            dx, dy = self.step(*arrows[k.split("+")[-1]])
            n = 5 if k.startswith("shift+") else 1
            self.cursor = [min(self.map_width - 1, max(0, x + dx * n)), min(self.map_height - 1, max(0, y + dy * n))]
        elif k == "ctrl+s":
            self.save()
        elif k == "ctrl+z":
            if self.undo:
                self.map = self.undo.pop()
                self.problems = self.check()
        elif k in ("q", "escape"):
            self.leave()
        elif k == "tab":
            self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
        elif k == "shift+tab":
            self.mode = MODES[(MODES.index(self.mode) - 1) % len(MODES)]
        elif k == "enter":
            self.act(x, y)
        elif k == "v":
            self.close = not self.close
        elif k == "G":
            self.change(lambda: setattr(self.map, "goal", GOALS[(GOALS.index(self.map.goal) + 1) % len(GOALS)]
                                        if self.map.goal in GOALS else GOALS[0]))
        elif k == "g":
            self.play()
        elif k == "n":
            ask_text(self.app, "Name", "what the battle is called", lambda t: self.change(
                lambda: setattr(self.map, "title", t.strip())), value=self.map.title)
        elif k == "a":
            ask_text(self.app, "About", "a sentence or two", lambda t: self.change(
                lambda: setattr(self.map, "about", t.strip())), value=self.map.about)
        elif k == "s":
            ask_text(self.app, "Size", "width x height", lambda t: self.resize(t.strip()),
                     value=f"{self.map_width}x{self.map_height}")
        elif self.mode == "ground" and k in GROUNDS:
            self.brush = k
        elif self.mode == "ground" and k in ("[", "]"):
            keys = list(GROUNDS)
            i = keys.index(self.brush) if self.brush in keys else 0
            self.brush = keys[(i + (1 if k == "]" else -1)) % len(keys)]
        elif self.mode == "ground" and k == "f":
            self.fill(x, y)
        elif self.mode == "height" and k.isdigit() and len(k) == 1:
            self.height = int(k)
        elif self.mode == "height" and k in ("+", "="):
            self.lift(x, y, 1)
        elif self.mode == "height" and k == "-":
            self.lift(x, y, -1)
        elif self.close and k in ("r", "R"):
            self.turned = (self.turned + (1 if k == "r" else -1)) % 4
        elif self.mode == "units" and k in ("j", "J"):
            names = list(self.jobs)
            i = names.index(self.job) if self.job in names else 0
            self.job = names[(i + (1 if k == "j" else -1)) % len(names)]
        elif self.mode == "units" and k == "t":
            self.team = SIDES[(SIDES.index(self.team) + 1) % len(SIDES)]
        elif self.mode == "units" and k == "F":
            self.dress(self.team)
        elif self.mode == "units" and k == "x":
            self.take(x, y)
        elif self.mode == "units" and k == "o":
            if here is not None:
                self.turn_unit(here)
            else:
                self.facing = TURNS[(TURNS.index(self.facing) + 1) % 4]
        elif self.mode == "units" and k in ("l", "N", "k"):
            if here is None:
                self.note("Put the cursor on a unit first.")
            elif k == "l":
                self.lead(here)
            elif k == "k":
                self.next_look(here)
            else:
                ask_text(self.app, "Name", "what the unit is called (empty for none)",
                         lambda t: self.change(lambda: setattr(here, "name", t.strip())), value=here.name)
        else:
            return False
        self._follow()
        return True

    def step(self, dx: int, dy: int) -> tuple[int, int]:
        """An arrow's step on the board: turned with the map up close, as in the lab."""
        if not self.close:
            return dx, dy
        m = self._iso()
        ox, oy = m.unturn(0, 0)
        ux, uy = m.unturn(dx, dy)
        return round(ux - ox), round(uy - oy)

    def act(self, x: int, y: int, keep: bool = True) -> None:
        """What a click or enter does at a tile, in the mode it's in."""
        if self.mode == "units":
            self.put(x, y)
        else:
            self.paint(x, y, keep)

    def tile_at(self, cx: int, cy: int) -> tuple[int, int] | None:
        """The board tile under screen cell ``(cx, cy)``."""
        W, H = self.screen
        if not (0 <= cx < W - SIDE and 1 <= cy < H - 1):
            return None
        if self.close:
            if self.canvas is None:
                return None
            c = self._iso().pick_cell(self.canvas, cx, cy, 0, 1)
            return c if c is not None and self.inside(*c) else None
        x, y = cx // TW + self.cam[0], (cy - 1) // TH + self.cam[1]
        return (x, y) if self.inside(x, y) else None

    def click(self, ev: Mouse) -> bool:
        if ev.action in ("scroll_up", "scroll_down"):
            self.cam[1] += 2 if ev.action == "scroll_down" else -2
            self._clamp()
            return True
        spot = self.tile_at(ev.x, ev.y)
        if spot is None:
            return ev.action != "move"
        x, y = spot
        if ev.action == "move":
            if not self.close:
                self.cursor = [x, y]
            return True
        self.cursor = [x, y]
        if ev.button == "left" and ev.action == "press":
            self._stroke = self.mode != "units"
            self.act(x, y)
        elif ev.button == "left" and ev.action == "drag" and self._stroke:
            self.paint(x, y, keep=False)
        elif ev.button == "right" and ev.action == "press":
            if self.mode == "ground":
                self.brush = self.map.rows[y][x]
            elif self.mode == "height":
                self.height = self.height_at(x, y)
            else:
                self.take(x, y)
        elif ev.action == "release":
            self._stroke = False
        return True

    def play(self) -> None:
        """Play the battle in the tactics lab."""
        if self.problems:
            self.note(f"Can't play it yet: {self.problems[0]}.")
            return
        from .tactics_ui import TacticsScene
        battle = copy.deepcopy(self.map)
        if not battle.jobs and self.shared:
            battle.jobs = jobs_to_data(self.shared)
        self.app.push(TacticsScene(battle, back=lambda: self.app.pop(self.app.scene),
                                   title=battle.title or "Your battle"))

    def save(self) -> None:
        if self.path is None:
            ask_text(self.app, "Save as", "a .json file", lambda t: self._save(t.strip()) if t.strip() else None)
        else:
            self._save(self.path)

    def _save(self, path: Any) -> None:
        try:
            save_tactics(path, self.map)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.path, self.dirty = path, False
        self.note(f"Saved {Path(path).name}" + (f" ({len(self.problems)} problems)" if self.problems else ""))

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        elif len(self.app.stack) > 1:
            self.app.pop(self)
        else:
            self.app.quit()

    # ------------------------------------------------------------------- view
    def view(self) -> tuple[int, int]:
        W, H = self.screen
        return max(1, (W - SIDE) // TW), max(1, (H - 2) // TH)

    def _clamp(self) -> None:
        vw, vh = self.view()
        self.cam[0] = max(0, min(self.cam[0], self.map_width - vw))
        self.cam[1] = max(0, min(self.cam[1], self.map_height - vh))

    def _follow(self) -> None:
        vw, vh = self.view()
        x, y = self.cursor
        self.cam[0] = min(max(self.cam[0], x - vw + 2), max(0, x - 1))
        self.cam[1] = min(max(self.cam[1], y - vh + 2), max(0, y - 1))
        self._clamp()

    def _iso(self):
        key = (tuple(self.map.rows), tuple(self.map.heights), self.turned)
        if getattr(self, "_iso_key", None) != key:
            self._iso_key = key
            board = self.map.board()
            self._iso_map = iso_map(board, 12)
            self._iso_map.view.turn = self.turned
            self._iso_trees = trees(board, self._iso_map)
        return self._iso_map

    def _facing_on_screen(self, facing: str, m) -> tuple[float, float]:
        fx, fy = FACINGS.get(facing, (0, 1))
        u0, v0 = m.turn(0, 0)
        u, v = m.turn(fx, fy)
        du, dv = u - u0, v - v0
        return du - dv, du + dv

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        self.screen = (W, H)
        self._clamp()
        m = self.map
        s.text(0, 0, " " * W, "on #10141c")
        mark = " •" if self.dirty else ""
        where = f" · {self.path}" if self.path else ""
        s.text(1, 0, f"Battle: {m.title or 'untitled'}{mark}{where} · {self.map_width}×{self.map_height}"
                     f" · goal: {'rout' if m.goal == 'rout' else 'fell the leader'}"[:W - 2], "#c8c0b0 on #10141c")
        if self.close:
            self._draw_close(s, W - SIDE, H - 2)
        else:
            self._draw_above(s)
        self._side(s, W - SIDE + 1, H)
        hints = [("tab", MODES[(MODES.index(self.mode) + 1) % len(MODES)])]
        if self.mode == "ground":
            hints += [("[]", "ground"), ("f", "fill")]
        elif self.mode == "height":
            hints += [("0-9", "height"), ("+−", "raise")]
        else:
            hints += [("j", "job"), ("t", "side"), ("o", "face"), ("l", "leader"), ("k", "look"), ("F", "faction")]
        if self.mode == "units":                         # the most keys: leave saving and turning to the notes
            hints += [("v", "above" if self.close else "close"), ("g", "play"), ("q", "quit")]
        else:
            hints += ([("r", "turn")] if self.close else []) + [("v", "above" if self.close else "close"),
                                                               ("g", "play"), ("^s", "save"), ("q", "quit")]
        key_hints(s, H - 1, hints, 1)

    def _draw_above(self, s: Surface) -> None:
        vw, vh = self.view()
        cx0, cy0 = self.cam
        for ty in range(min(vh, self.map_height - cy0)):
            for tx in range(min(vw, self.map_width - cx0)):
                x, y = tx + cx0, ty + cy0
                g, h = self.ground_at(x, y), self.height_at(x, y)
                fg, bg = g.look
                bg = _mix(bg, "#ffffff", min(0.45, h * 0.08)) if h else bg
                x0, y0 = tx * TW, 1 + ty * TH
                s.text(x0, y0, PATTERNS.get(g.name, "    "), f"{fg} on {bg}")
                s.text(x0, y0 + 1, "    ", f"{fg} on {bg}")
                if h:
                    s.text(x0 + 3, y0, str(h), f"{_mix(bg, '#000000', 0.6)} on {bg}")
                p = self.unit_at(x, y)
                if p is not None:
                    job = self.jobs.get(p.job)
                    colour = TEAMS.get(p.team, "#c8c0b0")
                    s.text(x0 + 1, y0 + 1, (job.glyph if job else "?") + ARROWS.get(p.facing, " "),
                           f"bold {colour} on {bg}")
                    if p.leader:
                        s.text(x0, y0, "★", f"#ffd060 on {bg}")
                    if p.look:
                        s.text(x0 + 2, y0, "✦", f"#e8d8ff on {bg}")
                if [x, y] == self.cursor:
                    s.text(x0, y0 + 1, "[", f"bold #ffffff on {bg}")
                    s.text(x0 + 3, y0 + 1, "]", f"bold #ffffff on {bg}")

    def _draw_close(self, s: Surface, w: int, h: int) -> None:
        try:
            m = self._iso()
        except HearthglyphException:
            self.canvas = None
            s.text(1, 2, "The board can't be drawn up close yet.", "#ff8a6a")
            return
        c = PixelCanvas.for_cells(w, h, pixel_mode(), fill="#141a24")
        self.canvas = c
        x, y = self.cursor
        m.look_at(x + 0.5, y + 0.5)
        figures = []
        for p in self.map.units:
            if not self.inside(p.x, p.y):
                continue
            job = self.jobs.get(p.job)
            figures.append(Figure(p.x + 0.5, p.y + 0.5, p.job, TEAMS.get(p.team, "#c8c0b0"),
                                  self._facing_on_screen(p.facing, m), 1.0, p.leader,
                                  z=0.35 if job is not None and job.flying else None,
                                  faction=self.map.factions.get(p.team), look=p.look))
        m.draw(c, self._iso_trees + figures)
        m.outline(c, x, y, "#ffffff")
        c.draw(s, 0, 1)

    def _side(self, s: Surface, x: int, H: int) -> None:
        m = self.map
        bg = "on #12161e"
        for row in range(1, H - 1):
            s.text(x - 1, row, " " * SIDE, bg)
        line = 1

        def say(text: str, style: str = f"#a8a090 {bg}") -> None:
            nonlocal line
            if line < H - 1:
                s.text(x, line, text[:SIDE - 2], style)
            line += 1
        say(f"mode: {self.mode}", f"bold #ffd27a {bg}")
        if self.mode == "ground":
            keys = list(GROUNDS)
            half = SIDE // 2 - 1
            for i in range(0, len(keys), 2):
                for j, key in enumerate(keys[i:i + 2]):
                    g = GROUNDS[key]
                    on = key == self.brush
                    cx = x + j * half
                    if line < H - 1:
                        s.text(cx, line, key, f"bold #ffd27a {bg}" if on else f"#8a8278 {bg}")
                        s.text(cx + 1, line, "  ", f"on {g.look[1]}")
                        s.text(cx + 4, line, g.name[:half - 5].ljust(half - 5),
                               "bold #10141c on #ffd27a" if on else f"#a8a090 {bg}")
                line += 1
            g = GROUNDS.get(self.brush)
            if g is not None:
                bits = ["can't walk" if not g.walk or g.wall else f"costs {g.cost}",
                        f"cover {g.cover:+d}" if g.cover else "", f"armour {g.armour}" if g.armour else "",
                        "heals" if g.heal else ""]
                say(f"{g.name}: " + ", ".join(b for b in bits if b), f"#f0e0c0 {bg}")
        elif self.mode == "height":
            say(f"painting height {self.height}", f"#f0e0c0 {bg}")
            say("a unit climbs its job's jump;")
            say("higher ground strikes harder")
        else:
            colour = TEAMS.get(self.team, "#c8c0b0")
            faction = m.factions.get(self.team)
            say(f"side {self.team}" + (f" · {FACTIONS[faction].title}" if faction in FACTIONS else ""),
                f"bold {colour} {bg}")
            job = self.jobs.get(self.job)
            if job is not None:
                say(f"{job.glyph} {job.title or job.name} · faces {self.facing}", f"#f0e0c0 {bg}")
                near, far = job.reach
                say(f"move {job.move} · jump {job.jump} · {job.weapon} {near}" + (f"–{far}" if far > near else ""))
        line += 1
        x0, y0 = self.cursor
        g = self.ground_at(x0, y0)
        say(f"at {x0},{y0}: {g.name}, height {self.height_at(x0, y0)}")
        p = self.unit_at(x0, y0)
        if p is not None:
            text = (f"side {p.team}'s {p.job}" + (f" {p.name}" if p.name else "") + (" ★" if p.leader else "")
                    + (f" · {p.look}" if p.look else "") + f" · faces {p.facing}")
            for chunk in _wrap(text, SIDE - 2):
                say(chunk, f"#f0e0c0 {bg}")
        line += 1
        for team in sorted({q.team for q in m.units} | set(m.factions)) or [1, 2]:
            count = sum(1 for q in m.units if q.team == team)
            faction = m.factions.get(team)
            say(f"side {team}: {count} units" + (f" · {faction}" if faction else ""),
                f"{TEAMS.get(team, '#c8c0b0')} {bg}")
        line += 1
        if self.problems:
            say("before it can be played:", f"bold #ff8a6a {bg}")
            for problem in self.problems[:8]:
                for chunk in _wrap(problem, SIDE - 4):
                    say("  " + chunk, f"#ff8a6a {bg}")
        else:
            say("ready to play (g)", f"bold #6ad06a {bg}")


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return out + ([line] if line else [])


__all__ = ["MODES", "TacticsMapEditor", "looks_of"]
