"""Ember Duel: a fighting game in the Kindle world, made from fighter, stage and ending files.

Four fighters (``fighters/1-kindle.json`` … ``4-lamplighter.json``), the Cinder Warden at the
top of the arcade ladder (``fighters/boss-cinder-warden.json``), five stages (``stages/``) and
an ending for each fighter (``endings.json``). Everything else comes from the engine's
:class:`~hearthglyph.engine.fightgame.FightGame`: arcade, versus against the computer or a
friend, playing online, training, combo trials and replays. Open any of the files in ``hearthglyph
fighteredit``, ``moveedit`` or ``stageedit`` to change them.

    hearthglyph duel [FIGHTER.json ...]             # your own fighters join the roster
    hearthglyph duel --host                         # wait for a friend: shows an address and a key
    hearthglyph duel --join ADDRESS --key KEY
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from ...engine import fightgame
from ...engine.fight import Character
from ...engine.fightgame import FightGame
from ...engine.stage import Stage
from ...term.sound import SOUNDS, TUNES, Sound, Tune

FOLDER = Path(__file__).parent
GAME = "duel"

#: How loud the duel's sounds are beside the library's own.
SOFTNESS = 0.8
#: The library's sounds with their edge taken off, for blows that come thick and fast: less of a
#: snap as they start, and fewer highs.
SOFT: dict[str, Sound | Tune] = {
    "hit": replace(SOUNDS["hit"], punch=0.4, lowpass=3600),
    "bump": replace(SOUNDS["bump"], lowpass=700),
    "thud": replace(SOUNDS["thud"], punch=0.6),
    "whoosh": replace(SOUNDS["whoosh"], lowpass=2600),
    "explosion": replace(SOUNDS["explosion"], punch=0.5, lowpass=1800),
    "victory": replace(TUNES["victory"], instrument=replace(TUNES["victory"].instrument, lowpass=2800)),
}


class SoftSounds:
    """A sound player with the duel's softer sounds. The player it's given stays as it was, as the
    other games share it."""

    def __init__(self, player: Any):
        self.player = player

    def play(self, name: str) -> bool:
        return self.player.play(SOFT.get(name, name), SOFTNESS)

    def prepare(self, *names: str) -> int:
        return self.player.prepare(*(SOFT.get(n, n) for n in names), volume=SOFTNESS)


def fighters(folder: Path = FOLDER) -> list[Character]:
    return fightgame.fighters(folder)


def boss(folder: Path = FOLDER) -> Character | None:
    return fightgame.boss(folder)


def stages(folder: Path = FOLDER) -> list[Stage]:
    return fightgame.stages(folder)


def endings(folder: Path = FOLDER) -> dict[str, str]:
    return fightgame.endings(folder)


class DuelMenu(FightGame):
    """Ember Duel's menu (a :class:`FightGame` over this package's files)."""

    def __init__(self, folder: Path | str = FOLDER, sounds=None, **kw):
        super().__init__(folder, sounds=None if sounds is None else SoftSounds(sounds), title="EMBER DUEL",
                         subtitle="a fighting game in the Kindle world", game=GAME, command="hearthglyph duel", **kw)


__all__ = ["DuelMenu", "FOLDER", "boss", "endings", "fighters", "stages"]
