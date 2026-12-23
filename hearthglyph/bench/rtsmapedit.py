"""The skirmish map editor: paint a strategy map's ground, put down each side's start, and play it.

    hearthglyph rtsmap [map.json [rules.json]]

Without a map file it starts from the sample map (the river crossing). Two modes, ``tab`` to
change:

- **ground**: a kind of ground's key chooses what to paint (the sidebar lists them: grass ``.``,
  rock ``#``, deep water ``~``, shallows ``-``, swamp ``"``, lava ``%``, snow ``'``, sand ``;`` and
  the rest, or a rules file's own), or ``[`` and ``]`` go through them; **click** or **drag**, or **enter** at the cursor, paints
  it; ``b`` makes the brush bigger (1, 3 or 5 tiles across); ``f`` fills the patch under the
  cursor; a **right-click** picks up the tile there.
- **things**: ``k`` and ``K`` go through the kinds in the rules, ``t`` through the sides (1 to 4);
  **click** or **enter** puts one down (a building's top left at the cursor); a **right-click**
  or ``x`` takes away what's there; ``r`` sets where the building under the cursor sends what it
  makes (then a click or enter on the place); ``l`` gives what's under the cursor a tag, a name a
  mission's objectives and triggers know it by.

In either: arrows move the cursor (shift for five), ``>`` and ``<`` change the chosen side's
money, ``m`` makes the map fair, then a key says how: ``w`` the west half copied, flipped, onto
the east, ``e`` the east onto the west, ``n`` the north onto the south, ``s`` the south onto the
north, ``t`` the west half turned half round onto the east, ``c`` the north-west quarter onto all
four corners for four sides; the start of the side with most in the part kept is copied for the
other (or the others), ``n`` names it and ``a`` says what it is, ``g`` plays it in the strategy lab
against the computer, ctrl+z undoes, ctrl+s saves and ``q`` quits. The sidebar lists anything
that would spoil a game (sides that can't reach each other, a side with no buildings, no ore).
"""
from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine.rts import (KINDS, MIRRORS, RESOURCES, TEAM_COLOURS, TERRAINS, VERSUS, BattleMap, Placed, SKIRMISH_MAP,
                          load_map, resources_from_data, rules_from_data, save_map, terrain_from_data)
from ..errors import HearthglyphException
from ..term import Key, Mouse, Scene, Surface, alert, ask_text, key_hints
from .dataedit import read_json

SIDE = 30                       # the sidebar's width
BRUSHES = (1, 3, 5)
OWN = set("qmnagbftkKxrl<>[]")       # the editor's own keys: ground with these keys is chosen with [ and ]
MONEY_STEP = 250
TEAMS = (1, 2, 3, 4)
MIRROR_KEYS = {"w": "west", "e": "east", "n": "north", "s": "south", "t": "turn", "c": "corners"}


class RtsMapEditor(Scene):
    """The skirmish map editor (see the module's notes).

    :param path: a map file to open (and save to); without one, a copy of the sample map
    :param rules: a rules file (:func:`~hearthglyph.engine.rts.save_rules`) for the kinds to put down
    :param back: called to leave, when another scene opened this one
    """
    mouse_moves = True

    def __init__(self, path: Any = None, rules: Any = None, back: Callable[[], Any] | None = None):
        self.path, self.back = path, back
        if rules is not None:
            data = read_json(rules)
            (self.kinds, self.versus), self.terrain = rules_from_data(data), terrain_from_data(data)
            self.resources = resources_from_data(data)
        else:
            self.kinds, self.versus, self.terrain = dict(KINDS), dict(VERSUS), dict(TERRAINS)
            self.resources = dict(RESOURCES)
        self.map = load_map(path) if path is not None and Path(path).exists() else copy.deepcopy(SKIRMISH_MAP)
        self.mode = "ground"
        self.brush, self.size = ".", 1
        self.kind, self.team = "soldier" if "soldier" in self.kinds else next(iter(self.kinds)), 1
        self.cursor = [self.map.width // 2, self.map.height // 2]
        self.cam = [0, 0]
        self.undo: list[BattleMap] = []
        self.dirty = False
        self.rallying: Placed | None = None
        self.mirroring = False                          # m pressed: the next key says which way
        self.problems = self.map.problems(self.kinds, self.terrain)
        self.screen = (100, 30)
        self.brush = "." if "." in self.terrain else next(iter(self.terrain))
        self._stroke = False                            # a drag paints as one change

    # ------------------------------------------------------------------ changes
    def change(self, fn: Callable[[], Any], keep: bool = True) -> None:
        if keep:
            self.undo.append(copy.deepcopy(self.map))
            del self.undo[:-200]
        fn()
        self.dirty = True
        self.problems = self.map.problems(self.kinds, self.terrain)

    def paint(self, x: int, y: int, keep: bool = True) -> None:
        r = self.size // 2
        cells = [(x + i, y + j) for j in range(-r, r + 1) for i in range(-r, r + 1)
                 if 0 <= x + i < self.map.width and 0 <= y + j < self.map.height]
        if all(self.map.rows[cy][cx] == self.brush for cx, cy in cells):
            return

        def do():
            rows = [list(row) for row in self.map.rows]
            for cx, cy in cells:
                rows[cy][cx] = self.brush
            self.map.rows = ["".join(row) for row in rows]
        self.change(do, keep)

    def fill(self, x: int, y: int) -> None:
        old = self.map.rows[y][x]
        if old == self.brush:
            return

        def do():
            rows = [list(row) for row in self.map.rows]
            todo = [(x, y)]
            while todo:
                cx, cy = todo.pop()
                if 0 <= cx < self.map.width and 0 <= cy < self.map.height and rows[cy][cx] == old:
                    rows[cy][cx] = self.brush
                    todo += [(cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)]
            self.map.rows = ["".join(row) for row in rows]
        self.change(do)

    def put(self, x: int, y: int) -> bool:
        """Put the chosen kind down for the chosen side, if there's room."""
        thing = Placed(self.kind, self.team, x, y)
        for cx, cy in self.map.cells(thing, self.kinds):
            if not self.fits(thing.kind, cx, cy):
                self.note(f"a {self.kind} can't stand there")
                return False
            if self.map.at(cx, cy, self.kinds) is not None:
                self.note("something's there already")
                return False
        self.change(lambda: self.map.things.append(thing))
        return True

    def take(self, x: int, y: int) -> bool:
        thing = self.map.at(x, y, self.kinds)
        if thing is None:
            return False
        self.change(lambda: self.map.things.remove(thing))
        return True

    def rally(self, x: int, y: int) -> None:
        b = self.rallying
        self.rallying = None

        def do():
            i = self.map.things.index(b)
            self.map.things[i] = Placed(b.kind, b.team, b.x, b.y, (x + 0.5, y + 0.5))
        if b in self.map.things:
            self.change(do)

    def tag(self, thing: Placed, tag: str) -> None:
        """Give something on the map a tag, for a mission's objectives and triggers."""
        if thing not in self.map.things:
            return
        i = self.map.things.index(thing)
        self.change(lambda: self.map.things.__setitem__(i, Placed(thing.kind, thing.team, thing.x, thing.y,
                                                                    thing.rally, tag)))

    def set_money(self, by: int) -> None:
        now = self.map.money.get(self.team, 0)
        self.change(lambda: self.map.money.__setitem__(self.team, max(0, now + by)))

    def mirror(self, how: str = "west") -> None:
        """Make the map fair (see :meth:`~hearthglyph.engine.rts.BattleMap.mirrored`): the start
        of the side with most in the part kept is copied for the other side (or the others)."""
        team = self.map.copied_side(how, self.kinds)
        self.change(lambda: setattr(self, "map", self.map.mirrored(self.kinds, how, team)))
        whose = "everyone else" if how == "corners" else f"side {1 if team == 2 else 2}"
        self.note(f"{MIRRORS[how][0].upper()}{MIRRORS[how][1:]}, and side {team}'s start given to {whose}.")

    def look(self, key: str) -> tuple[str, str, str]:
        t = self.terrain.get(key)
        return t.look if t is not None else ("??", "#ff4040", "#400000")

    def ground_name(self, x: int, y: int) -> str:
        t = self.terrain.get(self.map.rows[y][x])
        return t.name if t is not None else f"unknown ground {self.map.rows[y][x]!r}"

    def fits(self, kind: str, x: int, y: int) -> bool:
        """Whether a ``kind`` can stand on tile ``(x, y)``'s ground."""
        if not (0 <= x < self.map.width and 0 <= y < self.map.height):
            return False
        t, k = self.terrain.get(self.map.rows[y][x]), self.kinds.get(kind)
        if t is None:
            return False
        wet = t.liquid == "water"
        moves = k.moves if k is not None else "land"
        stands = t.walk if moves == "land" else wet if moves == "water" else t.walk or wet
        return stands and (k is None or not k.building or t.build)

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
        if self.mirroring:
            self.mirroring = False
            if k in MIRROR_KEYS:
                self.mirror(MIRROR_KEYS[k])
            return True
        if k in ("up", "down", "left", "right", "shift+up", "shift+down", "shift+left", "shift+right"):
            step = 5 if "shift" in k else 1
            dx = {"left": -1, "right": 1}.get(k.split("+")[-1], 0) * step
            dy = {"up": -1, "down": 1}.get(k.split("+")[-1], 0) * step
            self.cursor = [min(self.map.width - 1, max(0, x + dx)), min(self.map.height - 1, max(0, y + dy))]
        elif k == "ctrl+s":
            self.save()
        elif k == "ctrl+z":
            if self.undo:
                self.map = self.undo.pop()
                self.problems = self.map.problems(self.kinds, self.terrain)
        elif k == "escape" and self.rallying is not None:
            self.rallying = None
        elif k in ("q", "escape"):
            self.leave()
        elif k == "tab":
            self.mode = "things" if self.mode == "ground" else "ground"
        elif k == "enter":
            self.act(x, y)
        elif k == ">":
            self.set_money(MONEY_STEP)
        elif k == "<":
            self.set_money(-MONEY_STEP)
        elif k == "m":
            self.mirroring = True
        elif k == "g":
            self.play()
        elif k == "n":
            ask_text(self.app, "Name", "what the map is called", lambda t: self.change(
                lambda: setattr(self.map, "title", t.strip())), value=self.map.title)
        elif k == "a":
            ask_text(self.app, "About", "a sentence or two", lambda t: self.change(
                lambda: setattr(self.map, "about", t.strip())), value=self.map.about)
        elif k == "t":
            self.team = TEAMS[(TEAMS.index(self.team) + 1) % len(TEAMS)]
        elif self.mode == "ground" and k in self.terrain and k not in OWN:
            self.brush = k
        elif self.mode == "ground" and k in ("[", "]"):
            keys = list(self.terrain)
            i = keys.index(self.brush) if self.brush in keys else 0
            self.brush = keys[(i + (1 if k == "]" else -1)) % len(keys)]
        elif self.mode == "ground" and k == "b":
            self.size = BRUSHES[(BRUSHES.index(self.size) + 1) % len(BRUSHES)]
        elif self.mode == "ground" and k == "f":
            self.fill(x, y)
        elif self.mode == "things" and k in ("k", "K"):
            names = list(self.kinds)
            i = names.index(self.kind) if self.kind in names else 0
            self.kind = names[(i + (1 if k == "k" else -1)) % len(names)]
        elif self.mode == "things" and k == "x":
            self.take(x, y)
        elif self.mode == "things" and k == "l":
            thing = self.map.at(x, y, self.kinds)
            if thing is None:
                self.note("Put the cursor on something first.")
            else:
                ask_text(self.app, "Tag", "a name a mission knows it by (empty for none)",
                         lambda t: self.tag(thing, t.strip()), value=thing.tag)
        elif self.mode == "things" and k == "r":
            thing = self.map.at(x, y, self.kinds)
            if thing is None or not self.kinds[thing.kind].building:
                self.note("Put the cursor on a building first.")
            else:
                self.rallying = thing
        else:
            return False
        self._follow()
        return True

    def act(self, x: int, y: int, keep: bool = True) -> None:
        """What a click or enter does at a tile, in the mode it's in."""
        if self.rallying is not None:
            self.rally(x, y)
        elif self.mode == "ground":
            self.paint(x, y, keep)
        else:
            self.put(x, y)

    def tile_at(self, cx: int, cy: int) -> tuple[int, int] | None:
        """The map tile under screen cell ``(cx, cy)``."""
        W, H = self.screen
        if not (0 <= cx < W - SIDE and 1 <= cy < H - 1):
            return None
        x, y = cx // 2 + self.cam[0], cy - 1 + self.cam[1]
        return (x, y) if 0 <= x < self.map.width and 0 <= y < self.map.height else None

    def click(self, ev: Mouse) -> bool:
        if ev.action in ("scroll_up", "scroll_down"):
            self.cam[1] += 3 if ev.action == "scroll_down" else -3
            self._clamp()
            return True
        spot = self.tile_at(ev.x, ev.y)
        if spot is None:
            return ev.action != "move"
        x, y = spot
        if ev.action == "move":
            self.cursor = [x, y]
            return True
        self.cursor = [x, y]
        if ev.button == "left" and ev.action == "press":
            self._stroke = self.mode == "ground" and self.rallying is None
            self.act(x, y)
        elif ev.button == "left" and ev.action == "drag" and self._stroke:
            self.paint(x, y, keep=False)
        elif ev.button == "right" and ev.action == "press":
            if self.mode == "ground":
                self.brush = self.map.rows[y][x]
            else:
                self.take(x, y)
        elif ev.action == "release":
            self._stroke = False
        return True

    def play(self) -> None:
        """Play the map in the strategy lab, against the computer at level 2."""
        if self.problems:
            self.note(f"Can't play it yet: {self.problems[0]}.")
            return
        from .rts_ui import RtsScene
        battle, kinds, versus = copy.deepcopy(self.map), self.kinds, self.versus
        terrain, resources = self.terrain, self.resources
        self.app.push(RtsScene(make=lambda: battle.field(kinds, versus, terrain=terrain, resources=resources), back=lambda: self.app.pop(self.app.scene),
                               title=battle.title or "Your map"))

    def save(self) -> None:
        if self.path is None:
            ask_text(self.app, "Save as", "a .json file", lambda t: self._save(t.strip()) if t.strip() else None)
        else:
            self._save(self.path)

    def _save(self, path: Any) -> None:
        try:
            save_map(path, self.map)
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
        return max(1, (W - SIDE) // 2), max(1, H - 2)

    def _clamp(self) -> None:
        vw, vh = self.view()
        self.cam[0] = max(0, min(self.cam[0], self.map.width - vw))
        self.cam[1] = max(0, min(self.cam[1], self.map.height - vh))

    def _follow(self) -> None:
        vw, vh = self.view()
        x, y = self.cursor
        self.cam[0] = min(max(self.cam[0], x - vw + 3), x - 2)
        self.cam[1] = min(max(self.cam[1], y - vh + 3), y - 2)
        self._clamp()

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        self.screen = (W, H)
        self._clamp()
        m, kinds = self.map, self.kinds
        vw, vh = self.view()
        s.text(0, 0, " " * W, "on #10141c")
        mark = " •" if self.dirty else ""
        where = f" · {self.path}" if self.path else ""
        s.text(1, 0, f"Map: {m.title or 'untitled'}{mark}{where} · {m.width}×{m.height}"[:W - 2], "#c8c0b0 on #10141c")
        for ty in range(min(vh, m.height - self.cam[1])):
            row = m.rows[ty + self.cam[1]]
            for tx in range(min(vw, m.width - self.cam[0])):
                text, fg, bg = self.look(row[tx + self.cam[0]])
                s.text(tx * 2, ty + 1, text, f"{fg} on {bg}")
        for t in m.things:
            colour = TEAM_COLOURS.get(t.team, ("#c8c0b0",))[0]
            k = kinds.get(t.kind)
            glyph = k.glyph if k else "?"
            for i, (cx, cy) in enumerate(m.cells(t, kinds)):
                c = self._cell(cx, cy)
                if c is not None:
                    s.text(c[0], c[1], (glyph + " ") if i == 0 else "  ",
                           f"bold #10141c on {colour}" if k and k.building else f"bold {colour}")
            if t.rally is not None:
                c = self._cell(int(t.rally[0]), int(t.rally[1]))
                if c is not None:
                    s.text(c[0] + 1, c[1], "⚑", f"bold {colour}")
        self._draw_cursor(s)
        self._side(s, W - SIDE + 1, H)
        hints = [("tab", "things" if self.mode == "ground" else "ground")]
        if self.mode == "ground":
            hints += [("[]", "ground"), ("b", "brush"), ("f", "fill")]
        else:
            hints += [("k", "kind"), ("t", "side"), ("x", "remove"), ("r", "rally"), ("l", "tag")]
        hints += [("<>", "money"), ("m", "mirror"), ("g", "play"), ("^s", "save"), ("^z", "undo"), ("q", "quit")]
        key_hints(s, H - 1, hints, 1)

    def _cell(self, x: int, y: int) -> tuple[int, int] | None:
        vw, vh = self.view()
        tx, ty = x - self.cam[0], y - self.cam[1]
        return (tx * 2, ty + 1) if 0 <= tx < vw and 0 <= ty < vh else None

    def _draw_cursor(self, s: Surface) -> None:
        x, y = self.cursor
        if self.mode == "things" and self.rallying is None:
            cells = self.map.cells(Placed(self.kind, self.team, x, y), self.kinds)
            ok = all(self.fits(self.kind, cx, cy) and self.map.at(cx, cy, self.kinds) is None for cx, cy in cells)
            k = self.kinds.get(self.kind)
            for i, (cx, cy) in enumerate(cells):
                c = self._cell(cx, cy)
                if c is not None:
                    s.text(c[0], c[1], (k.glyph + " ") if i == 0 and k else "  ",
                           f"bold #10141c on {'#5ac05a' if ok else '#d05a4a'}")
            return
        r = self.size // 2 if self.mode == "ground" and self.rallying is None else 0
        for j in range(-r, r + 1):
            for i in range(-r, r + 1):
                c = self._cell(x + i, y + j)
                if c is not None:
                    text = self.look(self.brush)[0] if self.rallying is None else "⚑ "
                    s.text(c[0], c[1], text, "bold #10141c on #ffd27a")

    def _side(self, s: Surface, x: int, H: int) -> None:
        m = self.map
        for row in range(1, H - 1):
            s.text(x - 1, row, " " * SIDE, "on #12161e")
        line = 1

        def say(text: str, style: str = "#a8a090 on #12161e") -> None:
            nonlocal line
            if line < H - 1:
                s.text(x, line, text[:SIDE - 2], style)
            line += 1
        say(f"mode: {self.mode}", "bold #ffd27a on #12161e")
        if self.mode == "ground":
            keys = list(self.terrain)
            half = SIDE // 2 - 1
            for i in range(0, len(keys), 2):
                for j, key in enumerate(keys[i:i + 2]):
                    t = self.terrain[key]
                    on = key == self.brush
                    cx = x + j * half
                    if line < H - 1:
                        s.text(cx, line, key, "bold #ffd27a on #12161e" if on else "#8a8278 on #12161e")
                        s.text(cx + 1, line, t.look[0], f"{t.look[1]} on {t.look[2]}")
                        s.text(cx + 3, line, t.name[:half - 4].ljust(half - 4),
                               "bold #10141c on #ffd27a" if on else "#a8a090 on #12161e")
                line += 1
            t = self.terrain.get(self.brush)
            if t is not None:
                bits = ["can't walk" if not t.walk else f"slow ×{t.slow:g}" if t.slow != 1 else "open",
                        "" if t.build else "no building", "burns" if t.harm else "", "hides" if t.sight else "",
                        f"yields {t.yields}" if t.yields else ""]
                say(f"{t.name}: " + ", ".join(b for b in bits if b), "#f0e0c0 on #12161e")
            say(f"brush {self.size}×{self.size}")
        else:
            k = self.kinds.get(self.kind)
            colour = TEAM_COLOURS.get(self.team, ("#c8c0b0",))[0]
            say(f"side {self.team}", f"bold {colour} on #12161e")
            if k is not None:
                say(f"{k.glyph} {k.label}" + (f" · {k.role}" if k.role else ""), "#f0e0c0 on #12161e")
                say(f"{k.size[0]}×{k.size[1]}" if k.building else f"cost {k.cost}")
        if self.rallying is not None:
            say(f"rally for the {self.rallying.kind}: a place", "bold #ffd27a on #12161e")
        if self.mirroring:
            line += 1
            say("mirror which way?", "bold #ffd27a on #12161e")
            for key, how in MIRROR_KEYS.items():
                for i, chunk in enumerate(_wrap(MIRRORS[how], SIDE - 6)):
                    say(f"{key if i == 0 else ' '}   {chunk}", "#f0e0c0 on #12161e")
            say("esc   not now")
        line += 1
        here = m.at(*self.cursor, self.kinds)
        for chunk in _wrap(f"at {self.cursor[0]},{self.cursor[1]}: {self.ground_name(*self.cursor)}"
                           + (f", side {here.team}'s {here.kind}" if here else "")
                           + (f" «{here.tag}»" if here and here.tag else ""), SIDE - 2):
            say(chunk)
        line += 1
        for team in m.teams or [1, 2]:
            count = sum(1 for t in m.things if t.team == team)
            colour = TEAM_COLOURS.get(team, ("#c8c0b0",))[0]
            say(f"side {team}: {count} things · {m.money.get(team, 0)}", f"{colour} on #12161e")
        line += 1
        if self.problems:
            say("before it can be played:", "bold #ff8a6a on #12161e")
            for p in self.problems[:8]:
                for chunk in _wrap(p, SIDE - 4):
                    say("  " + chunk, "#ff8a6a on #12161e")
        else:
            say("ready to play (g)", "bold #6ad06a on #12161e")


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    return out + ([line] if line else [])


__all__ = ["BRUSHES", "MIRROR_KEYS", "MONEY_STEP", "RtsMapEditor"]
