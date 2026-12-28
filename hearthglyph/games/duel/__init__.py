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

from pathlib import Path

from ...engine import fightgame
from ...engine.fight import Character
from ...engine.fightgame import FightGame
from ...engine.stage import Stage

FOLDER = Path(__file__).parent
GAME = "duel"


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

    def __init__(self, folder: Path | str = FOLDER, **kw):
        super().__init__(folder, title="EMBER DUEL", subtitle="a fighting game in the Kindle world", game=GAME,
                         command="hearthglyph duel", **kw)


__all__ = ["DuelMenu", "FOLDER", "boss", "endings", "fighters", "stages"]
