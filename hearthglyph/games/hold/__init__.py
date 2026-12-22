"""Ember Hold: first person in true 3D, made only with the game engine.

The hearth of Ember Hold has gone cold. Walk the Ash Road through the village to its gate, find the key
to the forge stair in the Cinder Halls, and put out the Cinder Warden in the Forge. Ash hounds, ash wraiths
and the hold's old skeletons stand in the way. The levels, the enemies and their models are files in
``levels/``, made with the level editor, the armoury editor and the model editor::

    hearthglyph hold                      # play
    hearthglyph hold --level 3            # start in the Forge
    hearthglyph worldedit my-hold.json    # make a level (it can use the hold's enemies if it's beside them)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ...engine import Achievement, Achievements, AchievementsScene, Stats
from ...engine.level3d import ARMOURY, Level3D
from ...engine.shoot3d import Campaign3D, Tally3D

GAME = "hold"
HERE = Path(__file__).resolve().parent
LEVELS = HERE / "levels"


def level_files() -> list[Path]:
    """The hold's levels, in order."""
    return [p for p in sorted(LEVELS.glob("*.json")) if p.name != ARMOURY]


def trophies(stats: Stats, app: Any = None, save: bool = True) -> Achievements:
    """Ember Hold's achievements."""
    found = [Achievement(f"done-{i + 1}", Level3D.load(p).name, f"Find the way out of {Level3D.load(p).name}")
             for i, p in enumerate(level_files())]
    found += [Achievement("warden", "Hearth lit", "Put out the Cinder Warden"),
              Achievement("out", "Ember Hold", "Get through all three"),
              Achievement("standing", "Still standing", "Get through all three without falling"),
              Achievement("unhurt", "Not a scratch", "Leave a level without being hurt"),
              Achievement("axe", "Woodcutter", "Beat the Warden with the war axe", hidden=True),
              Achievement("lord", "Embers out", "Find the hidden shrine and beat the cinder lord", hidden=True),
              Achievement("foes", "Ash to ash", "Beat 60 enemies", stat="beaten", goal=60)]
    return Achievements(GAME, stats, found, app=app, save=save)


class EmberHold(Campaign3D):
    """The game: the three levels in a row (or levels of your own), with best times and
    achievements kept between plays.

    :param levels: the levels (the hold's own unless given)
    :param stats: where records are kept (the game's own store unless given)
    :param save: keep records and achievements (off for your own levels and tests)
    """

    def __init__(self, levels: list[Any] | None = None, first: int = 0, stats: Stats | None = None, save: bool = True, **more: Any):
        self.save_records = save and levels is None
        self.records = stats if stats is not None else Stats(GAME, save=self.save_records)
        self.trophies: Achievements | None = None
        self._hurt = 0.0
        super().__init__(level_files() if levels is None else levels, first=first, on_level=self._out_of, on_finish=self._out,
                         **more)

    def on_enter(self) -> None:
        if self.trophies is None:
            self.trophies = trophies(self.records, self.app, save=self.save_records)

    def restart(self) -> None:
        super().restart()
        self._hurt = self.tally.hurt
        self.sealed = False                                       # has the forge door shut behind you?

    def update(self, dt: float) -> None:
        super().update(dt)
        if not self.sealed and self.you.at.z < -1.2:              # into the forge: no going back
            for m in self.world.machines:
                if m.name == "forge door":
                    m.key, m.by_hand, m.wait, self.sealed = "sealed", False, 0.5, True
                    self.say("The door grinds shut behind you.")

    def event(self, event: str, what: Any) -> None:
        super().event(event, what)
        if event == "dead":
            self.records.add("beaten")
            if what.kind.name == "cinder lord" and self.trophies is not None:
                self.trophies.unlock("lord")
            if what.kind.name == "cinder warden":
                if self.trophies is not None:
                    self.trophies.unlock("warden")
                    if self.battle.weapon.name == "war axe":
                        self.trophies.unlock("axe")

    def _out_of(self, index: int, seconds: float, tally: Tally3D) -> None:
        self.records.best(f"time-{index + 1}", round(seconds, 2), lower=True)
        if self.trophies is not None:
            if self.save_records:
                self.trophies.unlock(f"done-{index + 1}")
            if tally.hurt == self._hurt:
                self.trophies.unlock("unhurt")

    def _out(self, seconds: float, tally: Tally3D) -> None:
        if tally.levels == len(self.levels):
            self.records.best("time-all", round(seconds, 2), lower=True)
            if self.trophies is not None and self.save_records:
                self.trophies.unlock("out")
                if not tally.falls:
                    self.trophies.unlock("standing")
        self.records.save()
        self.say(f"The hearth is lit again: {seconds:.0f} s, {tally.beaten} beaten, {tally.falls} falls.")

    def handle(self, ev: Any) -> bool:
        if str(ev) == "0" and self.trophies is not None:
            self.app.push(AchievementsScene(self.trophies, "Ember Hold"))
            return True
        return super().handle(ev)


def hold(first: int = 0, sounds: Any = None, mode: str | None = None) -> EmberHold:
    """Ember Hold from the beginning (or from level ``first``, from 0)."""
    return EmberHold(first=first, sounds=sounds, mode=mode)


__all__ = ["EmberHold", "hold", "level_files", "trophies", "LEVELS"]
