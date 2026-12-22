"""__TITLE__: a first-person fighting game in true 3D, made with hearthglyph's game engine.

Fight through each level to the way out. The levels, the enemies, the weapons and the models are
all files in levels/, and the game is the engine's public API, so it's a place to start from:

    python game.py                              # play
    python game.py --level 2                    # start in the second level
    python game.py --edit                       # the level editor on the first level: F5 plays it
    python game.py --edit levels/2-the-vault.json
    python game.py --armoury                    # the weapons and enemies, with an arena
    python game.py --model levels/models/axe.obj    # the model editor

Aim with the mouse and hold its left button to attack, or use the keys along the bottom; o changes
them. 0 shows what you've achieved.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hearthglyph.bench.armouryedit import ArmouryEditor
from hearthglyph.bench.modeledit import ModelEditor
from hearthglyph.bench.worldedit import WorldEditor
from hearthglyph.engine import Achievement, Achievements, AchievementsScene, GameSettings, Stats
from hearthglyph.engine.level3d import ARMOURY, Level3D
from hearthglyph.engine.shoot3d import Campaign3D, Tally3D
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
LEVELS = HERE / "levels"

# ---------------------------------------------------------------- what you set out with
WEAPONS = ("sword",)
AMMO: dict[str, int] = {}                                         # such as {"bolts": 12}


def level_files() -> list[Path]:
    """The levels, in the order of their file names."""
    return [p for p in sorted(LEVELS.glob("*.json"), key=lambda p: p.name) if p.name != ARMOURY]


def trophies(stats: Stats, app=None, save: bool = True) -> Achievements:
    """Something to earn. Add your own: unlock them from the game's code, or give them a stat."""
    return Achievements(GAME, stats, [
        Achievement("out", "Out", "Get out of every level"),
        Achievement("standing", "Still standing", "Get out of every level without falling"),
        Achievement("unhurt", "Not a scratch", "Leave a level without being hurt"),
        Achievement("fifty", "Fifty down", "Beat 50 enemies", stat="beaten", goal=50),
    ], app=app, save=save)


class Game(Campaign3D):
    """The levels one after another, with best times kept between plays.

    :param levels: the levels (those in levels/ unless given: the editor plays one)
    :param keep: keep records (off for playtests and tests)
    """
    rest = 25.0                                                   # the health you get back between levels

    def __init__(self, levels: "list[Level3D] | None" = None, keep: bool = True, sounds=None, **more):
        self.keep = keep and levels is None
        self.records = Stats(GAME, save=self.keep)
        self.trophies: Achievements | None = None
        self._before = Tally3D()                                  # as it was when this level began
        super().__init__(level_files() if levels is None else levels, weapons=WEAPONS, ammo=AMMO, on_level=self.out_of,
                         on_finish=self.out, sounds=GameSettings().sounds if sounds is None else sounds, **more)

    def on_enter(self) -> None:
        if self.trophies is None:
            self.trophies = trophies(self.records, self.app, save=self.keep)

    def restart(self) -> None:
        super().restart()
        self._before = Tally3D(**vars(self.tally))

    def event(self, event: str, what) -> None:
        super().event(event, what)
        if event == "dead":
            self.records.add("beaten")

    def out_of(self, index: int, seconds: float, tally: Tally3D) -> None:
        """Out of a level: keep the best time."""
        self.records.best(f"time-{index + 1}", round(seconds, 2), lower=True)
        if self.trophies is not None and tally.hurt == self._before.hurt:
            self.trophies.unlock("unhurt")

    def out(self, seconds: float, tally: Tally3D) -> None:
        """Out of the last one."""
        if tally.levels == len(self.levels):                      # from the first to the last
            self.records.best("time-all", round(seconds, 2), lower=True)
            if self.trophies is not None:
                self.trophies.unlock("out")
                if not tally.falls:
                    self.trophies.unlock("standing")
        self.records.save()
        self.say(f"You're out, in {seconds:.0f} s, with {tally.beaten} beaten and {tally.falls} falls.")

    def handle(self, ev) -> bool:
        if str(ev) == "0" and self.trophies is not None:
            self.app.push(AchievementsScene(self.trophies, TITLE))
            return True
        return super().handle(ev)


def editor(path: "str | Path | None" = None) -> WorldEditor:
    """The level editor, playing in this game."""
    return WorldEditor(path if path is not None else (level_files() or [LEVELS / "1-new.json"])[0],
                       play_with=lambda level, **more: Game([level], keep=False, **more))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--edit", nargs="?", const="", metavar="FILE", help="edit a level (the first unless given)")
    ap.add_argument("--armoury", action="store_true", help="edit the weapons and enemies")
    ap.add_argument("--model", metavar="FILE.obj", help="edit a model")
    ap.add_argument("--level", type=int, default=1, help="the level to start in (1 is the first)")
    args = ap.parse_args(argv)
    try:
        if args.edit is not None:
            scene, what = editor(args.edit or None), "level editor"
        elif args.armoury:
            scene, what = ArmouryEditor(LEVELS / ARMOURY), "weapons and enemies"
        elif args.model:
            scene, what = ModelEditor(args.model), "model editor"
        else:
            GameSettings().apply()
            scene, what = Game(first=args.level - 1), ""
    except HearthglyphException as e:
        print(f"{TITLE}: {e}", file=sys.stderr)
        return 1
    App(scene, fps=30, title=f"{TITLE} · {what}" if what else TITLE).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
