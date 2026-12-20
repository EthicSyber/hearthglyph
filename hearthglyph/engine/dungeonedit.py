"""The dungeon editor: paint a dungeon from above and see it from inside as you go.

It's the level editor (:class:`~hearthglyph.engine.leveledit.LevelEditor`: every painting tool,
the mouse, undo, details, F5 and F6 to play) with the dungeon characters
(:data:`~hearthglyph.engine.dungeon.DUNGEON_BRUSHES`) and a view from the cursor beside the map,
built again whenever the map changes: ``v`` turns it. Playing runs
:class:`~hearthglyph.engine.crawl.Crawl` (creatures and all) and comes back when you leave or get out.

    hearthglyph dungeonedit cellar.txt
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Sequence

from ..errors import HearthglyphException, HearthValueError
from ..term import Command, Key, Rect, Surface, panel
from ..term import current_theme as theme
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.width import truncate
from .crawl import Crawl
from .dungeon import (DUNGEON_BRUSHES, DUNGEON_FIELDS, DUNGEON_LEGEND, EMBER_CELLAR, Dungeon, build_dungeon,
                      check_dungeon)
from .leveledit import EMPTY, Brush, LevelEditor, LevelFile, Playtest
from .sector import Camera, SectorView

COMPASS = {0: "north", 90: "east", 180: "south", 270: "west"}


def blank_dungeon(width: int = 40, height: int = 20) -> LevelFile:
    """Solid rock with one walled room in the top left: the start at one end, the way out at
    the other."""
    if width < 8 or height < 5:
        raise HearthValueError(f"a dungeon is at least 8×5, not {width}×{height}")
    w, h = min(width, 14), min(height, 7)
    rows = ["#" * w] + ["#" + "." * (w - 2) + "#" for _ in range(h - 2)] + ["#" * w]
    mid = h // 2
    rows[mid] = "#@" + "." * (w - 4) + "E#"
    return LevelFile(rows, {"name": "A new dungeon", "light": "dim"})


class DungeonEditor(LevelEditor):
    """Edit a dungeon, with a live view from inside.

    :param path: the file (a new dungeon if it doesn't exist yet, or with None)
    :param legend: what the characters become (:data:`DUNGEON_LEGEND` unless given)
    :param brushes: the characters on offer (:data:`DUNGEON_BRUSHES` unless given)
    :param playtest: ``fn(text, back) -> Scene``; a :class:`~hearthglyph.engine.crawl.Crawl` unless given
    :param starters: dungeons to start from (The Ember Cellar unless given)
    :param sounds: a sound player for the playtest
    """
    new_size = "40x20"

    def __init__(self, path: "str | Path | None" = None, level: LevelFile | None = None,
                 legend: Mapping[str, Mapping[str, Any]] | None = None, brushes: Sequence[Brush] | None = None,
                 playtest: Playtest | None = None, starters: dict[str, str] | None = None, sounds=None,
                 mode: str | None = None):
        self.legend = DUNGEON_LEGEND if legend is None else legend
        self.facing: float | None = None                  # the view's direction (None: the start's)
        self.mode = mode or pixel_mode()
        self._built: tuple | None = None
        legend_now = self.legend
        if playtest is None:
            def playtest(text, back):
                return Crawl(text, back=back, sounds=sounds, legend=legend_now)
        super().__init__(path, brushes=DUNGEON_BRUSHES if brushes is None else brushes, playtest=playtest,
                         fields=DUNGEON_FIELDS, starters={"The Ember Cellar": EMBER_CELLAR} if starters is None
                         else starters, level=level, title="Dungeon editor")

    # ---------------------------------------------------------------- level
    def blank(self, width: int, height: int) -> LevelFile:
        return blank_dungeon(width, height)

    def problems_of(self, level: LevelFile) -> list[str]:
        return check_dungeon(level, self.brushes, self.legend)

    def _render(self, value: str, x: int, y: int):
        if value == EMPTY:
            return "░", "#2e2a26"
        return super()._render(value, x, y)

    # ---------------------------------------------------------------- view
    def built(self) -> tuple[Dungeon | None, SectorView | None, str | None]:
        """The dungeon as it is now (doors shut), its view, or why it can't be built yet."""
        text = self.text()
        if self._built is None or self._built[0] != text:
            try:
                d = build_dungeon(text, self.legend)
                d.machines()                                  # doors shut, lifts down
                self._built = (text, d, d.view(), None)
            except HearthglyphException as e:
                self._built = (text, None, None, e.describe())
        return self._built[1], self._built[2], self._built[3]

    def camera(self) -> Camera | None:
        """Where the view looks from: the cursor's cell when it's a room, else the start."""
        d, _, _ = self.built()
        if d is None:
            return None
        cell = (self.grid.x, self.grid.y)
        if cell in d.cells:
            x, y = d.centre(*cell)
        else:
            x, y = d.start[0], d.start[1]
        s = d.level.sector_at(x, y)
        if s is None:
            return None
        angle = d.start[2] if self.facing is None else self.facing
        return Camera(x, y, d.level.sectors[s].floor + 1.6, angle, 0.0, 75.0, s)

    def turn_view(self, by: float = 90.0) -> None:
        """Turn the view (clockwise)."""
        d, _, _ = self.built()
        now = self.facing if self.facing is not None else (d.start[2] if d else 0.0)
        self.facing = (now + by) % 360

    # --------------------------------------------------------------- input
    def commands(self) -> list[Command]:
        return super().commands() + [
            Command("Turn the view", lambda: self.turn_view(90), key="v", group="View",
                    hint="the view from the cursor"),
            Command("Turn the view back", lambda: self.turn_view(-90), key="V", group="View"),
        ]

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and str(ev) in ("v", "V") and self.grid.anchor is None:
            self.turn_view(90 if str(ev) == "v" else -90)
            return True
        return super().handle(ev)

    # ---------------------------------------------------------------- draw
    def side_width(self, width: int) -> int:
        return min(48, max(0, width - 40))

    def hints(self) -> list[tuple[str, str]]:
        return [("1-9", "brush"), ("space", "paint"), ("x", "erase"), ("r", "rect"), ("f", "fill"),
                ("v", "turn view"), ("p", "details"), ("f5", "play"), ("f6", "from here"), ("ctrl+s", "save"),
                ("f10", "menus")]

    def draw_side(self, s: Surface, area: Rect) -> None:
        if area.h < 16:
            return super().draw_side(s, area)
        top = max(8, int(area.h * 0.5))
        d, view, why = self.built()
        cam = self.camera()
        facing = COMPASS.get(int(round(cam.angle)) % 360, f"{cam.angle:g}°") if cam else ""
        where = "from the cursor" if d is not None and (self.grid.x, self.grid.y) in d.cells else "from the start"
        box = panel(s, Rect(area.x, area.y, area.w, top), "Inside", focus=False,
                    footer=f"{where}, facing {facing} · v turns" if cam else "")
        if view is not None and cam is not None:
            c = PixelCanvas.for_cells(box.width, box.height, self.mode, fill="#000000")
            view.draw(c, cam, d.things, 0.0)
            c.draw(box, 0, 0)
        else:
            th = theme()
            for i, line in enumerate((why or "Nothing to see yet").split("\n")[: box.height]):
                box.text(1, i, truncate(line, box.width - 2), th.warn)
        super().draw_side(s, Rect(area.x, area.y + top, area.w, area.h - top))


def editor(path: "str | Path | None" = None, sounds=None) -> DungeonEditor:
    """``hearthglyph dungeonedit [FILE.txt]``."""
    return DungeonEditor(path, sounds=sounds)


__all__ = ["COMPASS", "DungeonEditor", "blank_dungeon", "editor"]
