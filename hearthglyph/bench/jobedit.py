"""The job editor: the jobs of a tactics battle, with how each fares against the rest.

    hearthglyph jobedit [battle.json]

The jobs a battle fights with are kept in its file (a battle without its own uses hearthglyph's
ten); this edits them, and saving writes them into the battle, board and units untouched.
Without a file it starts from the sample battle, and ctrl+s asks where to save.

On the left, the jobs; in the middle, the chosen one's fields: its letter, title and what it is,
its seven stats, move and jump, its weapon and reach (``1-1`` close, ``2-3`` a bow), how strong
its healing is (0 for a fighter), whether it flies, and how likely each stat is to grow at a
level (in 100: ``grows str`` is strength, ``def`` defence, ``mag`` magic, ``res`` resistance,
``spd`` speed, ``skl`` skill). On the right, how it looks in plain colours and as the white and black knights,
and how it fares against every job on open ground, face to face: the damage it does with the
chance to hit (×2 when it strikes twice), and the answer it gets. ``n`` copies a job, ``x``
takes it away (not while a unit in the battle is one), ``[`` and ``]`` move it; a new name
follows into the battle's units. ``g`` plays the battle with these jobs in the tactics lab.
"""
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ..engine.tactics import JOBS, SAMPLE, STATS, WEAPONS, Board, Battle, TacticsMap, Unit, job_to_data, \
    jobs_from_data, load_tactics, save_tactics
from ..errors import CorruptSaveError
from ..term import Surface
from ..term.pixels import PixelCanvas, pixel_mode
from .dataedit import DataEditor, Field
from .tactics_factions import FACTIONS
from .tactics_looks import faction_palette, palette_for, shrink, sprite_for

STAT_NAMES = {"hp": "health", "atk": "strength", "defence": "defence", "magic": "magic", "res": "resistance",
              "speed": "speed", "skill": "skill"}
SHORT = {"hp": "hp", "atk": "str", "defence": "def", "magic": "mag", "res": "res", "speed": "spd", "skill": "skl"}
FIELDS = (
    Field("name", "name", "text"), Field("letter", "glyph", "text", default="?"),
    Field("title", "title", "text", default=""), Field("about", "about", "text", default=""),
    *(Field(STAT_NAMES[s], s, "int", 1, 1 if s == "hp" else 0, 99, default=1 if s == "hp" else 0) for s in STATS),
    Field("move", "move", "int", 1, 0, 12, default=5), Field("jump", "jump", "int", 1, 0, 9, default=2),
    Field("weapon", "weapon", "choice", choices=WEAPONS, default="sword"),
    Field("reach", "reach", "pair", default=[1, 1]), Field("heals", "heals", "int", 1, 0, 99, default=0),
    Field("flies", "flying", "bool", default=False),
    *(Field(f"grows {SHORT[s]}", f"grows {s}", "int", 5, 0, 100, default=0) for s in STATS))


def fare(jobs: dict, mine: str, theirs: str):
    """How a unit of job ``mine`` fares striking one of ``theirs`` face to face on open ground,
    at its nearest reach: the :class:`~hearthglyph.engine.tactics.Forecast` (or None when it
    heals instead)."""
    near = jobs[mine].reach[0]
    board = Board(["." * (near + 2)])
    a, b = Unit(mine, 1, 0, 0, "e"), Unit(theirs, 2, near, 0, "w")
    battle = Battle(board, [a, b], jobs)
    return None if jobs[mine].heals else battle.forecast(a, b)


class JobEditor(DataEditor):
    """The job editor (see the module's notes).

    :param path: a battle file to open (and save to); without one, a copy of the sample battle
    :param back: called to leave, when another scene opened this one
    """
    title = "Jobs"

    def __init__(self, path: Any = None, back: Callable[[], Any] | None = None):
        self.battle = load_tactics(path) if path is not None and Path(path).exists() else copy.deepcopy(SAMPLE)
        jobs = jobs_from_data(self.battle.jobs) if self.battle.jobs else JOBS
        super().__init__({"jobs": [self._flat(job_to_data(j)) for j in jobs.values()]}, path)
        self.back = back

    # ---------------------------------------------------------------- the data
    @staticmethod
    def _flat(data: dict) -> dict:
        """A job's data with its growth as one field a stat (``grows hp``)."""
        out = {k: v for k, v in data.items() if k != "growth"}
        for s, n in data.get("growth", {}).items():
            out[f"grows {s}"] = n
        return out

    @staticmethod
    def _nested(item: dict) -> dict:
        out = {k: v for k, v in item.items() if not k.startswith("grows ")}
        growth = {k[6:]: v for k, v in item.items() if k.startswith("grows ") and v}
        if growth:
            out["growth"] = growth
        return out

    def jobs(self) -> dict:
        """The jobs as they are now (:class:`~hearthglyph.engine.tactics.Job` by name)."""
        return jobs_from_data([self._nested(i) for i in self.lists["jobs"]])

    def fields(self, list_name: str) -> list[Field]:
        return list(FIELDS)

    def label(self, list_name: str, item: dict) -> str:
        return f"{item.get('glyph', '?')} {item.get('name')}"

    def blank(self, list_name: str) -> dict:
        return self._flat(job_to_data(JOBS["soldier"]))

    def check(self) -> None:
        names = [i.get("name") for i in self.lists["jobs"]]
        if not names:
            raise CorruptSaveError("a battle needs at least one job")
        twice = next((n for n in names if names.count(n) > 1), None)
        if twice:
            raise CorruptSaveError(f"there's a {twice} already")
        if any(not str(n or "").strip() for n in names):
            raise CorruptSaveError("every job needs a name")
        if any(len(str(i.get("glyph", ""))) != 1 for i in self.lists["jobs"]):
            raise CorruptSaveError("a job's letter is one character")
        jobs = self.jobs()
        used = next((p for p in self.battle.units if p.job not in jobs), None)
        if used is not None:
            raise CorruptSaveError(f"{used.name or 'a unit'} in the battle is a {used.job}: it can't go")

    def value(self, f: Field) -> Any:
        if f.key == "reach":
            return list(self.item.get("reach", [1, 1]))
        return super().value(f)

    def set_value(self, f: Field, value: Any) -> bool:
        if f.key == "name":
            old, new = self.item.get("name"), str(value or "").strip()
            if new and old and new != old:
                def rename():                                  # follow the name into the battle's units
                    self.item["name"] = new
                    self.battle.units = [replace(p, job=new) if p.job == old else p for p in self.battle.units]
                before = copy.deepcopy(self.battle)
                if not self.change(rename):
                    self.battle = before
                    return False
                return True
        if f.key == "reach" and value is not None:
            lo, hi = max(1, int(value[0])), max(1, int(value[1]))
            value = [lo, max(lo, hi)]
        return super().set_value(f, value)

    def nudge(self, f: Field, by: int) -> None:
        if f.key == "reach":                                   # ←→ move the far end; it never comes nearer than the near
            lo, hi = self.value(f)
            self.set_value(f, [lo, max(lo, hi + by)])
            return
        super().nudge(f, by)

    def with_jobs(self) -> TacticsMap:
        """The battle, carrying these jobs."""
        out = copy.deepcopy(self.battle)
        out.jobs = [self._nested(i) for i in self.lists["jobs"]]
        return out

    def save_to(self, path: Any) -> None:
        self.check()
        save_tactics(path, self.with_jobs())

    def more_keys(self, k: str) -> bool:
        if k == "g":
            self.play()
            return True
        return False

    def play(self) -> None:
        """Play the battle with these jobs in the tactics lab."""
        battle = self.with_jobs()
        problems = battle.problems(set(FACTIONS))
        if problems:
            self.note(f"Can't play it yet: {problems[0]}.")
            return
        from .tactics_ui import TacticsScene
        self.app.push(TacticsScene(battle, back=lambda: self.app.pop(self.app.scene),
                                   title=battle.title or "Your battle"))

    def hints(self) -> list:
        return super().hints()[:-1] + [("g", "play"), ("q", "quit")] if self.pane == "list" else super().hints()

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            super().leave()

    # ----------------------------------------------------------------- preview
    def draw_preview(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        if self.item is None or width < 12:
            return
        try:
            jobs = self.jobs()
        except Exception as e:                                 # an unfinished job: say so rather than draw
            s.text(x, y, str(e)[:width], "#ff8a6a")
            return
        name = self.item["name"]
        job = jobs[name]
        s.text(x, y, (job.title or name)[:width], "bold #f0e0c0")
        line = y + 1
        if job.about and height > 12:
            s.text(x, line, job.about[:width], "#a8a090")
            line += 1
        line = self._sprites(s, x, line + 1, width, name)
        s.text(x, line, "against, face to face:", "#8a8278")
        line += 1
        for other in jobs:
            if line >= y + height:
                break
            if job.heals:
                s.text(x, line, f"heals {job.heals + job.magic // 2} a time", "#6ad06a")
                break
            f = fare(jobs, name, other)
            times = f"×{f.times}" if f.times > 1 else "  "
            back = "—" if f.answer is None else f"{f.answer.damage}{'×2' if f.answer.times > 1 else ''} {f.answer.hit}%"
            s.text(x, line, f"{jobs[other].glyph} {other[:8]:<8} {f.damage:>2}{times} {f.hit:>3}%"[:width], "#c8c0b0")
            if width > 22:
                s.text(x + 21, line, f"←{back}"[:width - 21], "#ff9a7a" if f.answer else "#6a6a6a")
            line += 1

    def _sprites(self, s: Surface, x: int, y: int, width: int, job: str) -> int:
        """The job in plain colours and in each faction, side by side; returns the next free row."""
        looks = [(sprite_for(job, (1, 1))[0], dict(palette_for("#5aa0ff")))]
        for name in FACTIONS:
            looks.append((sprite_for(job, (1, 1), name)[0], dict(faction_palette(name))))
        mode = pixel_mode()
        rows = 5
        c = PixelCanvas.for_cells(min(width, 30), rows, mode, fill=None)
        across = c.width // len(looks)
        for i, (art, palette) in enumerate(looks):
            small = shrink(art, max(1, round(len(art[0]) * c.height / len(art) * c.aspect)), c.height)
            c.blit(i * across + max(0, (across - len(small[0])) // 2), 0, small, palette)
        c.draw(s, x, y)
        return y + rows + 1


__all__ = ["FIELDS", "JobEditor", "fare"]
