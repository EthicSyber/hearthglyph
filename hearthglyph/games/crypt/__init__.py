"""Ember Crypt: a first-person crawl through three dungeons, made only with the game engine.

Below the hearth the cellar stair goes down to a drowned crypt, and under that the hall the
Warden keeps. Find each gold key, open the locked door, and get out; rats, ghouls and wisps
stand in the way, and the Warden waits at the bottom. Swing with ``x``, cast an ember bolt with
``z``. The dungeons are text files beside this one, made in the dungeon editor:

    hearthglyph crypt                     # play
    hearthglyph dungeonedit my-crypt.txt  # make a dungeon (it offers these to start from)
    hearthglyph crypt my-crypt.txt        # play it
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...engine import Achievement, Achievements, AchievementsScene, Stats
from ...engine.crawl import Crawl
from ...engine.crawl import Stats as RunStats
from ...engine.dungeonedit import DungeonEditor
from ...engine.leveledit import LevelFile
from ...errors import StorageError

GAME = "crypt"
HERE = Path(__file__).resolve().parent


def levels() -> list[str]:
    """The game's dungeons (their text), in order."""
    out = []
    for path in sorted(HERE.glob("*.txt")):
        try:
            out.append(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"the dungeon {path.name} couldn't be read", cause=e) from e
    return out


def names() -> list[str]:
    return [LevelFile.parse(t).meta.get("name", f"Dungeon {i + 1}") for i, t in enumerate(levels())]


def trophies(stats: Stats, app: Any = None, save: bool = True) -> Achievements:
    """Ember Crypt's achievements."""
    found = [Achievement(f"done-{i + 1}", name, f"Find the way out of {name}") for i, name in enumerate(names())]
    found += [Achievement("warden", "Warden's end", "Put the crypt warden down"),
              Achievement("out", "Out of the crypt", "Get out of all three"),
              Achievement("unhurt", "Not a scratch", "Leave a dungeon without being hurt"),
              Achievement("swordless", "Ember hand", "Leave a dungeon without swinging once", hidden=True),
              Achievement("foes", "Ratcatcher", "Put down 50 creatures", stat="beaten", goal=50)]
    return Achievements(GAME, stats, found, app=app, save=save)


class EmberCrypt(Crawl):
    """The game: the three dungeons in a row (or one of your own), with best times and
    achievements kept between plays.

    :param texts: the dungeons (the game's own unless given)
    :param stats: where records are kept (the game's own store unless given)
    :param save: keep records and achievements (off for your own dungeons and tests)
    """

    def __init__(self, texts: list[str] | None = None, start: int = 0, back=None, sounds=None, mode=None,
                 stats: Stats | None = None, save: bool = True):
        self.own = texts is None
        self.saved = stats if stats is not None else Stats(GAME, save=save and self.own)
        self.trophies: Achievements | None = None
        self._save = save and self.own
        self._hurt_at = 0
        self._swings = 0
        super().__init__(levels() if texts is None else texts, back=back, sounds=sounds, mode=mode, start=start,
                         on_level=self._left, on_finish=self._out)

    def on_enter(self) -> None:
        if self.trophies is None:
            self.trophies = trophies(self.saved, self.app, save=self._save)

    def restart(self) -> None:
        super().restart()
        self._hurt_at = self.stats.hurt
        self._swings = 0
        self._beaten = self.stats.beaten

    def strike(self):
        self._swings += 1
        return super().strike()

    def _hit(self, c, amount: int) -> None:
        super()._hit(c, amount)
        if not c.alive and c.kind.name == "warden" and self.trophies is not None:
            self.trophies.unlock("warden")

    def _left(self, index: int, seconds: float, run: RunStats) -> None:
        self.saved.add("beaten", run.beaten - self._beaten)
        self._beaten = run.beaten
        if not self.own:
            return
        self.saved.best(f"time-{index + 1}", round(seconds, 2), lower=True)
        if self.trophies is not None:
            self.trophies.unlock(f"done-{index + 1}")
            if run.hurt == self._hurt_at:
                self.trophies.unlock("unhurt")
            if self._swings == 0:
                self.trophies.unlock("swordless")
        self.saved.save()

    def _out(self, seconds: float, run: RunStats) -> None:
        if not self.own:
            return
        if len(run.levels) == len(self.levels):                      # the whole way down, in one go
            self.saved.best("time-all", round(seconds, 2), lower=True)
            if self.trophies is not None:
                self.trophies.unlock("out")
        self.saved.save()

    def handle(self, ev) -> bool:
        if str(ev) == "t" and self.trophies is not None and self.app is not None:
            self.app.push(AchievementsScene(self.trophies, "Ember Crypt"))
            return True
        return super().handle(ev)


def crypt(path: Any = None, sounds=None) -> EmberCrypt:
    """``hearthglyph crypt [FILE.txt]``: the game, or one dungeon of your own.

    :raises StorageError: the file can't be read
    :raises CorruptSaveError: it isn't a dungeon
    """
    if path is None:
        return EmberCrypt(sounds=sounds)
    text = LevelFile.load(Path(path)).text()
    from ...engine.dungeon import build_dungeon
    build_dungeon(text)                                              # fails now if it can't be played
    return EmberCrypt([text], sounds=sounds)


def editor(path: Any = None, sounds=None) -> DungeonEditor:
    """The dungeon editor, with the game's dungeons to start from."""
    starters = {LevelFile.parse(t).meta.get("name", "Dungeon"): t for t in levels()}
    from ...engine.dungeon import EMBER_CELLAR
    starters["The Ember Cellar"] = EMBER_CELLAR
    return DungeonEditor(path, starters=starters, sounds=sounds)


__all__ = ["EmberCrypt", "GAME", "crypt", "editor", "levels", "names", "trophies"]
