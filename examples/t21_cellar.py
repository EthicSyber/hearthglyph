"""Tutorial 21: a first-person crawl of your own, the Lamplit Cellar.

The cellar under the lamp office has gone dark. Walk it in first person, light its three lamps
(each one brightens its room), and the iron gate to the stair grinds open. Moths come for the
light. A dungeon drawn as text, characters of your own, a creature of your own, a gate opened by
the game, a best time, and the dungeon editor playing what you paint.

    python examples/t21_cellar.py           # ↑↓ walk, ←→ turn, space lights a lamp, x swings, z casts
    python examples/t21_cellar.py --edit    # paint lamplit-cellar.txt; F5 plays it
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from hearthglyph.engine import Stats
from hearthglyph.engine.crawl import CREATURES, Crawl, Kind
from hearthglyph.engine.dungeon import DUNGEON_BRUSHES, DUNGEON_LEGEND
from hearthglyph.engine.dungeonedit import DungeonEditor
from hearthglyph.engine.leveledit import Brush, LevelFile
from hearthglyph.term import App

# ------------------------------------------------------------------------- the dungeon
LEVEL = """\
; name: The Lamplit Cellar
; light: dark
; intro: Three lamps to light, and the gate to the stair will open.
##########################
#@....#.........#....l...#
#.....D....m....D........#
#..l..#.........#......m.#
#.....#..o...o..####D#####
###D###.........#........#
#.....######G####...m....#
#.h...#.........#........#
#.....#....E....#...l....#
##########################
"""

# ------------------------------------------------------------- characters of our own
LAMP_DARK = [["..aa..", ".a..a.", ".a..a.", "..aa..", "..bb..", "..bb..", "..bb..", ".bbbb."]]
LAMP_LIT = [["..aa..", ".acca.", ".adda.", "..aa..", "..bb..", "..bb..", "..bb..", ".bbbb."],
            ["..aa..", ".adca.", ".acda.", "..aa..", "..bb..", "..bb..", "..bb..", ".bbbb."]]
LAMP_PALETTE = {"a": "#7a6a50", "b": "#4a4038", "c": "#ffe080", "d": "#ff9a2a"}

MOTH_FRAMES = {"walk": [["a...a", "aabaa", ".aba.", "..a.."], [".....", "aabaa", "aabaa", "..a.."]],
               "attack": [["aa.aa", "aabaa", "aabaa", "a.a.a"]],
               "dead": [[".....", ".....", ".....", "aabaa"]]}
MOTH_PALETTE = {"a": "#c8b890", "b": "#5a4a3a"}
MOTH = Kind("moth", MOTH_FRAMES, MOTH_PALETTE, width=0.6, hp=12, speed=3.6, damage=5, reach=1.2, sight=12,
            cooldown=0.8, fly=1.0, fps=10, radius=0.25)

LEGEND = {
    **DUNGEON_LEGEND,
    "l": {"thing": "lamp", "under": ".", "data": {"lamp": True}, "look": (LAMP_DARK, LAMP_PALETTE, 0.5, 0.6, 4.0)},
    "m": {"thing": "moth", "under": ".", "data": {"creature": "moth"},
          "look": (MOTH_FRAMES["walk"], MOTH_PALETTE, 0.6, 1.0, 10.0)},
    "G": {**DUNGEON_LEGEND["."], "name": "gate", "door": True, "shut": True, "wall_texture": "iron"},
}
BRUSHES = DUNGEON_BRUSHES + (Brush("l", "a lamp to light", "ı", "bold #ffd040"),
                             Brush("m", "a moth", "m", "bold #c8b890"),
                             Brush("G", "the gate (opens when every lamp is lit)", "▦", "#9a9aa8"))


# ------------------------------------------------------------------------------ the game
class Cellar(Crawl):
    """Light every lamp; the gate opens."""

    def __init__(self, text: str = LEVEL, back=None, stats: Stats | None = None):
        self.best = stats if stats is not None else Stats("lamplit-cellar", save=back is None)
        super().__init__(text, back=back, legend=LEGEND, creatures={**CREATURES, "moth": MOTH},
                         on_finish=self.out)

    def restart(self) -> None:
        super().restart()
        self.lamps = [t for t in self.dungeon.things if t.data.get("lamp")]
        self.lit = 0

    def light(self) -> bool:
        """Light the dark lamp in front of you, if there is one."""
        you = self.you
        for lamp in self.lamps:
            if lamp.data.get("lit"):
                continue
            ahead = math.degrees(math.atan2(lamp.x - you.x, -(lamp.y - you.y))) % 360
            if math.hypot(lamp.x - you.x, lamp.y - you.y) < 2.4 and abs((ahead - you.angle + 540) % 360 - 180) < 45:
                lamp.data["lit"] = True
                lamp.frames, lamp.fps = [list(f) for f in LAMP_LIT], 6.0
                room = self.dungeon.level.sector_at(lamp.x, lamp.y)
                for s in [room, *self.dungeon.level.neighbours(room)]:      # its room brightens
                    sec = self.dungeon.level.sectors[s]
                    sec.light = min(1.0, sec.light + 0.35)
                self.lit += 1
                self.play("chime")
                if self.lit == len(self.lamps):
                    self.machines.start("gate 1")
                    self.say("Every lamp is lit. Somewhere, the gate grinds open.")
                else:
                    self.say(f"{self.lit} of {len(self.lamps)} lamps lit.")
                return True
        return False

    def locked(self, key: str | None) -> str:
        return "The gate won't move. Light the lamps first." if key is None else super().locked(key)

    def handle(self, ev) -> bool:
        if str(ev) in ("space", "e") and self.light():
            return True
        return super().handle(ev)

    def out(self, seconds: float, run) -> None:
        if self.best.best("time", round(seconds, 2), lower=True):
            self.say(f"Out in {seconds:.1f} s: your best yet!")
        self.best.save()


def editor(path: str = "lamplit-cellar.txt") -> DungeonEditor:
    """Edit a copy of the cellar; F5 plays it in Cellar."""
    level = LevelFile.load(path) if Path(path).exists() else LevelFile.parse(LEVEL)
    return DungeonEditor(path, level=level, legend=LEGEND, brushes=BRUSHES,
                         playtest=lambda text, back: Cellar(text, back=back))


def make_scene():
    return Cellar()


def main() -> None:
    if "--edit" in sys.argv:
        App(editor(), title="The Lamplit Cellar · dungeon editor").run()
    else:
        App(Cellar(), title="The Lamplit Cellar").run()


if __name__ == "__main__":
    main()
