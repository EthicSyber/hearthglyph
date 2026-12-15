"""Saved card games and win/loss statistics.

A saved game is the seed, the players and the moves made so far. Resuming deals the same
cards from the same seed and plays the same moves again, so any :class:`CardGame` can be
saved without writing a save format for it: it only has to be deterministic, which every
game is when it draws its randomness from ``state.rng``.

Example::

    from hearthglyph.cards import REGISTRY
    from hearthglyph.cards.saved import CardStats, SavedGames

    saves = SavedGames()
    record = saves.load("klondike")          # None if there's no unfinished game
    if record:
        state = record.replay(REGISTRY["klondike"])

    stats = CardStats()
    stats.finished("klondike", won=True)
    stats.get("klondike")                    # {"played": 1, "won": 1, ...}
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from ..errors import CorruptSaveError, HearthglyphException, StateError
from ..term.store import Store, data_dir
from .game import CardGame, GameState, Player

APP = "hearthglyph"
_STAT_KEYS = ("played", "won", "lost", "drawn", "abandoned", "streak", "best")


def _folder():
    return data_dir(APP) / "cards"


# ================================================================== a saved game
@dataclass
class GameRecord:
    """An unfinished game: enough to deal and play it again.

    ``moves`` holds, for each move, its position in ``game.actions(state)`` at that point
    (``-1`` for a computer move that wasn't in the list)."""
    game: str
    seed: int
    players: list[tuple[str, bool]]
    moves: list[int] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    human_moves: int = 0        # moves made by people: what "N moves in" means to a player

    def add(self, index: int, human: bool) -> None:
        """Note a move that was just made."""
        self.moves.append(index)
        if human:
            self.human_moves += 1

    def data(self) -> dict[str, Any]:
        """The record as JSON-ready data."""
        return {"game": self.game, "seed": self.seed, "players": [[n, h] for n, h in self.players],
                "moves": list(self.moves), "started": self.started, "human": self.human_moves}

    @classmethod
    def from_data(cls, data: Any) -> "GameRecord":
        """Check and load data written by :meth:`data`."""
        try:
            rec = cls(str(data["game"]), int(data["seed"]),
                      [(str(n), bool(h)) for n, h in data["players"]],
                      [int(m) for m in data["moves"]], float(data.get("started", 0.0)),
                      int(data.get("human", 0)))
        except (KeyError, TypeError, ValueError) as e:
            raise CorruptSaveError("the saved card game is damaged", cause=e) from e
        if not rec.players or rec.seed < 0 or rec.human_moves < 0 or any(m < -1 for m in rec.moves):
            raise CorruptSaveError("the saved card game is damaged")
        return rec

    def new_state(self, game: CardGame) -> GameState:
        """The game as dealt, before any moves."""
        return game.new_game([Player(n, h) for n, h in self.players], self.seed)

    def replay(self, game: CardGame) -> GameState:
        """Deal again and play every move. People's moves are taken from the record; the
        computer's are worked out again and checked against it.

        :raises StateError: if the moves don't fit the game any more (its rules changed)"""
        if game.key != self.game:
            raise StateError(f"this save is for {self.game!r}, not {game.key!r}")
        st = self.new_state(game)
        for n, index in enumerate(self.moves):
            if st.over:
                raise StateError(f"the saved game ended early, at move {n + 1}")
            legal = game.actions(st)
            if st.current.is_human:
                if not 0 <= index < len(legal):
                    raise StateError(f"saved move {n + 1} isn't possible any more")
                game.apply(st, legal[index])
            else:
                action = game.ai(st)
                if index_of(legal, action) != index:
                    raise StateError(f"the computer's move {n + 1} came out differently")
                game.apply(st, action)
        if st.over:
            raise StateError("the saved game is already over")
        return st


def index_of(legal: list, action) -> int:
    """Where ``action`` is in ``legal`` (``-1`` if it isn't there)."""
    try:
        return legal.index(action)
    except ValueError:
        return -1


class SavedGames:
    """One unfinished game per card game, kept until it ends or is abandoned."""

    def __init__(self, folder=None):
        self.store = Store(APP, kind="cards-game", folder=folder if folder is not None else _folder(),
                           backups=False)

    @staticmethod
    def _name(key: str) -> str:
        return f"game-{key}"[:64]

    def save(self, record: GameRecord) -> None:
        """Keep (or replace) the unfinished game for ``record.game``."""
        self.store.save(self._name(record.game), record.data())

    def has(self, key: str) -> bool:
        """True if there's an unfinished game for ``key`` (without reading it)."""
        return self.store.exists(self._name(key))

    def load(self, key: str) -> GameRecord | None:
        """The unfinished game for ``key``, or ``None`` (a damaged save is deleted)."""
        name = self._name(key)
        if not self.store.exists(name):
            return None
        try:
            rec = GameRecord.from_data(self.store.load(name))
        except HearthglyphException:
            self.store.delete(name)
            return None
        return rec if rec.game == key else None

    def resume(self, game: CardGame) -> tuple[GameRecord, GameState] | None:
        """Load and replay the unfinished game; ``None`` if there isn't one or it can't be
        played again (then it's deleted)."""
        rec = self.load(game.key)
        if rec is None:
            return None
        try:
            return rec, rec.replay(game)
        except Exception:                      # a changed or broken game: drop the save
            self.delete(game.key)
            return None

    def saved_at(self, key: str) -> float | None:
        """When the unfinished game was last saved (seconds since the epoch)."""
        for info in self.store.list():
            if info.name == self._name(key):
                return info.saved_at
        return None

    def delete(self, key: str) -> None:
        """Forget the unfinished game for ``key``."""
        self.store.delete(self._name(key))


# ================================================================== statistics
class CardStats:
    """Games played, won, lost, drawn and abandoned for each card game, with streaks."""

    NAME = "stats"

    def __init__(self, folder=None):
        self.store = Store(APP, kind="cards-stats", folder=folder if folder is not None else _folder())
        try:
            raw = self.store.load(self.NAME, {})
        except HearthglyphException:
            raw = {}
        self._data: dict[str, dict[str, int]] = {}
        if isinstance(raw, dict):
            for key, row in raw.items():
                if isinstance(key, str) and isinstance(row, dict):
                    self._data[key] = {k: max(0, int(row.get(k, 0))) if isinstance(row.get(k, 0), (int, float))
                                       and not isinstance(row.get(k, 0), bool) else 0 for k in _STAT_KEYS}

    def get(self, key: str) -> dict[str, int]:
        """The numbers for one game (all zero if it was never played)."""
        return dict(self._data.get(key) or {k: 0 for k in _STAT_KEYS})

    def keys(self) -> list[str]:
        """Games with any numbers."""
        return [k for k, row in self._data.items() if any(row.values())]

    def _row(self, key: str) -> dict[str, int]:
        return self._data.setdefault(key, {k: 0 for k in _STAT_KEYS})

    def finished(self, key: str, won: bool | None) -> dict[str, int]:
        """Count a finished game: ``won=True``, ``False``, or ``None`` for a draw."""
        row = self._row(key)
        row["played"] += 1
        if won is None:
            row["drawn"] += 1
            row["streak"] = 0
        elif won:
            row["won"] += 1
            row["streak"] += 1
            row["best"] = max(row["best"], row["streak"])
        else:
            row["lost"] += 1
            row["streak"] = 0
        self._save()
        return dict(row)

    def abandoned(self, key: str) -> None:
        """Count a game given up before the end (it breaks a winning streak)."""
        row = self._row(key)
        row["abandoned"] += 1
        row["streak"] = 0
        self._save()

    def reset(self, key: str | None = None) -> None:
        """Clear one game's numbers, or every game's."""
        if key is None:
            self._data.clear()
        else:
            self._data.pop(key, None)
        self._save()

    def _save(self) -> None:
        try:
            self.store.save(self.NAME, self._data)
        except HearthglyphException:
            pass                               # a full disk shouldn't stop the game

    @staticmethod
    def summary(row: dict[str, int]) -> str:
        """One line: ``won 5 of 9 · streak 2 · best 4``."""
        if not row.get("played"):
            return "not played yet" + (f" · {row['abandoned']} abandoned" if row.get("abandoned") else "")
        parts = [f"won {row['won']} of {row['played']}"]
        if row.get("drawn"):
            parts.append(f"{row['drawn']} drawn")
        if row.get("streak"):
            parts.append(f"streak {row['streak']}")
        if row.get("best"):
            parts.append(f"best {row['best']}")
        return " · ".join(parts)
