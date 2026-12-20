"""__TITLE__: a first-person dungeon crawl made with hearthglyph's game engine.

Find each dungeon's key, open its locked door and get out, past creatures that come for you.
The dungeons are text files in levels/, one character a square seen from above, and the game is
the engine's public API, so it's a place to start from:

    python game.py                          # play
    python game.py --level 2                # start in the second dungeon
    python game.py --edit                   # the dungeon editor on the first dungeon: F5 plays it
    python game.py --edit levels/2-vault.txt

The characters: # wall, . floor, ~ water, ^ a dais, , a courtyard under the sky, H a ledge and
L a lift up to it, D a door, d a locked door and K its key, @ the start, E the way out; t a
torch and o s T x other things; r a rat, g a ghoul, w a wisp, i an imp (this game's own),
W the crypt warden; h a heart and p an ember flask. Move with the arrows, a and d to step
aside, x to swing, z to cast an ember bolt, space to open doors, tab for the map.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hearthglyph.engine import Achievement, Achievements, AchievementsScene, GameSettings, Stats
from hearthglyph.engine.crawl import CREATURES as ENGINE_CREATURES
from hearthglyph.engine.crawl import Crawl, Kind
from hearthglyph.engine.dungeon import DUNGEON_BRUSHES, DUNGEON_LEGEND
from hearthglyph.engine.dungeonedit import DungeonEditor
from hearthglyph.engine.leveledit import Brush, LevelFile
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
LEVELS = HERE / "levels"

# ---------------------------------------------------------------- a creature of your own
# An imp: quick, weak, and it bites. Frames are rows of palette letters ("." is see-through).
IMP_FRAMES = {
    "walk": [["..a.a..", "..aaa..", ".abcba.", "aabbbaa", "..bbb..", ".b...b."],
             ["..a.a..", "..aaa..", ".abcba.", ".abbba.", "a.bbb.a", "..b.b.."]],
    "attack": [["a.a.a.a", ".aaaaa.", ".abcba.", "aabbbaa", "..bbb..", ".b...b."]],
    "dead": [[".......", ".......", ".......", ".......", ".......", "aabbbca"]],
}
IMP_PALETTE = {"a": "#c03a2a", "b": "#e86a3a", "c": "#ffe040"}
IMP = Kind("imp", IMP_FRAMES, IMP_PALETTE, width=0.8, hp=22, speed=3.8, damage=8, reach=1.2, sight=15,
           cooldown=0.9, fps=8, radius=0.3)

CREATURES = {**ENGINE_CREATURES, "imp": IMP}
LEGEND = {**DUNGEON_LEGEND,
          "i": {"thing": "imp", "under": ".", "data": {"creature": "imp"},
                "look": (IMP_FRAMES["walk"], IMP_PALETTE, 0.8, 0.0, 8.0)}}
BRUSHES = DUNGEON_BRUSHES + (Brush("i", "an imp", "i", "bold #ff6a4a"),)


def levels() -> list[str]:
    """The dungeons in levels/, in order (by file name)."""
    return [p.read_text(encoding="utf-8") for p in sorted(LEVELS.glob("*.txt"))]


def trophies(stats: Stats, app=None, save: bool = True) -> Achievements:
    """Something to earn. Add your own: unlock them from the game's code, or give them a stat."""
    return Achievements(GAME, stats, [
        Achievement("out", "Out", "Get out of every dungeon"),
        Achievement("unhurt", "Not a scratch", "Leave a dungeon without being hurt"),
        Achievement("imps", "Impish", "Put down 20 creatures", stat="beaten", goal=20),
    ], app=app, save=save)


class Game(Crawl):
    """The dungeons one after another, with best times kept between plays.

    :param texts: the dungeons (levels/ unless given: the editor plays one)
    :param keep: keep records (off for playtests and tests)
    """
    # Tune the fight here: how much you can take, and what your swing and bolts do.
    hp_max = 100
    bolt_damage = 20
    swing_damage = 18

    def __init__(self, texts: list[str] | None = None, start: int = 0, back=None, keep: bool = True,
                 sounds=None):
        self.keep = keep and texts is None
        self.records = Stats(GAME, save=self.keep)
        self.trophies: Achievements | None = None
        self._hurt = 0
        self._beaten = 0
        super().__init__(texts if texts is not None else levels(), back=back, start=start, legend=LEGEND,
                         creatures=CREATURES, sounds=GameSettings().sounds if sounds is None else sounds,
                         on_level=self.left, on_finish=self.out)

    def on_enter(self) -> None:
        if self.trophies is None:
            self.trophies = trophies(self.records, self.app, save=self.keep)

    def restart(self) -> None:
        super().restart()
        self._hurt = self.stats.hurt

    def left(self, index: int, seconds: float, run) -> None:
        """Out of dungeon ``index``: count what was put down, keep the best time."""
        self.records.add("beaten", run.beaten - self._beaten)
        self._beaten = run.beaten
        self.records.best(f"time-{index + 1}", round(seconds, 2), lower=True)
        if self.trophies is not None and run.hurt == self._hurt:
            self.trophies.unlock("unhurt")

    def out(self, seconds: float, run) -> None:
        """Out of the last one."""
        self.records.best("time-all", round(seconds, 2), lower=True)
        if self.trophies is not None:
            self.trophies.unlock("out")
        self.records.save()

    def handle(self, ev) -> bool:
        if str(ev) == "t" and self.trophies is not None:
            self.app.push(AchievementsScene(self.trophies, TITLE))
            return True
        return super().handle(ev)


def editor(path: "str | Path | None" = None) -> DungeonEditor:
    """The dungeon editor, with this game's characters (the imp too), playing in this game."""
    files = sorted(LEVELS.glob("*.txt"))
    starters = {LevelFile.load(p).meta.get("name", p.stem): p.read_text(encoding="utf-8") for p in files}
    return DungeonEditor(path if path is not None else (files[0] if files else LEVELS / "1-new.txt"),
                         legend=LEGEND, brushes=BRUSHES, starters=starters,
                         playtest=lambda text, back: Game([text], back=back, keep=False))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--edit", nargs="?", const="", metavar="FILE", help="edit a dungeon (the first unless given)")
    ap.add_argument("--level", type=int, default=1, help="the dungeon to start in (1 is the first)")
    args = ap.parse_args(argv)
    if args.edit is not None:
        App(editor(args.edit or None), title=f"{TITLE} · dungeon editor").run()
        return 0
    try:
        game = Game(start=args.level - 1)
    except HearthglyphException as e:
        print(f"{TITLE}: {e}", file=sys.stderr)
        return 1
    GameSettings().apply()
    App(game, fps=30, title=TITLE).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
