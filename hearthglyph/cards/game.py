"""The card-game rule framework.

A game is a :class:`CardGame` - a *rules object* that never touches the screen:

* :meth:`CardGame.setup` builds a :class:`GameState` (players, piles, data)
* :meth:`CardGame.actions` lists the legal :class:`Action` s for whoever is to act
* :meth:`CardGame.apply` performs one action and advances the game
* :meth:`CardGame.view` describes what a given player can see (a :class:`TableView`)
* :meth:`CardGame.ai` picks an action for computer players
* :attr:`CardGame.rulebook` is the full human-readable explanation of the game

Because the UI only ever sees actions and views, any game - built-in, written
as a subclass, or assembled with :mod:`hearthglyph.cards.builder` - is playable
in the terminal table, by AI, or in tests, with no extra code.
"""
from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..errors import HearthKeyError, HearthTypeError, IllegalActionError, Registry, StateError
from .card import Card, Pile


# -------------------------------------------------------------- rulebook
@dataclass
class Rulebook:
    """Full explanation of a game. Rendered by the table's rules pager."""
    title: str
    summary: str
    players: str = ""
    sections: list[tuple[str, str]] = field(default_factory=list)
    glossary: dict[str, str] = field(default_factory=dict)
    controls: str = ""

    def section(self, heading: str, body: str) -> "Rulebook":
        """Add a section (heading and text); returns the rulebook."""
        self.sections.append((heading, _dedent(body)))
        return self

    def to_markup(self) -> str:
        """The rulebook as markup for the pager."""
        out = [f"# {self.title}", "", _dedent(self.summary)]
        if self.players:
            out += ["", f"[bold]Players:[/] {self.players}"]
        for heading, body in self.sections:
            out += ["", f"# {heading}", body]
        if self.glossary:
            out += ["", "# Glossary"]
            out += [f"- [bold]{k}[/] — {v}" for k, v in self.glossary.items()]
        if self.controls:
            out += ["", "# Controls", _dedent(self.controls)]
        return "\n".join(out)

    def to_text(self) -> str:
        """The rulebook as plain text."""
        from ..term.markup import strip
        return strip(self.to_markup())


def _dedent(text: str) -> str:
    import textwrap
    return textwrap.dedent(text).strip("\n")


# ------------------------------------------------------------------ core types
@dataclass
class Player:
    name: str
    is_human: bool = False
    chips: int = 0
    score: int = 0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Action:
    """One legal move. ``kind`` is machine-readable; ``label`` is shown to people.

    ``cards``/``source``/``target`` let the UI highlight what the move touches."""
    kind: str
    label: str
    cards: tuple[Card, ...] = ()
    source: str | None = None
    target: str | None = None
    value: Any = None
    hotkey: str | None = None
    hint: str = ""


@dataclass
class GameState:
    players: list[Player]
    piles: dict[str, Pile] = field(default_factory=lambda: Registry("pile"))
    turn: int = 0
    phase: str = "play"
    rng: random.Random = field(default_factory=random.Random)
    log: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    over: bool = False
    winners: list[int] = field(default_factory=list)
    round: int = 1
    message: str = ""
    private: list[tuple[int, str]] = field(default_factory=list)   # (player, line) only they may see

    def add_pile(self, pile: Pile) -> Pile:
        """Add a pile to the table."""
        pile.order = len(self.piles)
        self.piles[pile.name] = pile
        return pile

    def pile(self, name: str) -> Pile:
        """A pile by name."""
        return self.piles[name]

    def hand(self, player: int | None = None) -> Pile:
        """A player's hand (the acting player by default)."""
        i = self.turn if player is None else player
        if not 0 <= i < len(self.players):
            raise HearthKeyError(f"no player {i} (there are {len(self.players)})", key=i)
        return self.piles[f"hand{i}"]

    @property
    def current(self) -> Player:
        """The player to act."""
        return self.players[self.turn]

    def next_turn(self, step: int = 1) -> int:
        """Advance the turn by ``step`` seats."""
        self.turn = (self.turn + step) % len(self.players)
        return self.turn

    def say(self, text: str) -> None:
        """Add a line to the log and make it the current message."""
        self.log.append(text)
        self.message = text

    def tell(self, player: int, text: str) -> None:
        """A log line only ``player`` sees (the cards they drew, what was passed to them).

        Use this instead of :meth:`say` for anything secret: in online games, the public log goes
        to everyone at the table.
        """
        self.private.append((player, text))

    def finish(self, winners: Iterable[int], message: str | None = None) -> None:
        """End the game with winners and an optional message."""
        self.over = True
        self.winners = list(winners)
        if message:
            self.say(message)


# ------------------------------------------------------------------ table view
@dataclass
class Zone:
    """Something drawn on the table: a pile as one viewer sees it."""
    name: str
    title: str
    cards: list[tuple[Card, bool]]
    layout: str = "row"
    area: str = "middle"
    marks: dict[int, str] = field(default_factory=dict)  # card index -> label under it
    note: str = ""        # small text after the title (totals, counts)
    active: bool = False  # e.g. the hand currently being played
    order: int = 0
    dim: bool = False     # drawn faded (folded hands, inactive seats)
    slots: int = 0        # reserve room for at least this many cards (e.g. a 5-card board)


@dataclass
class TableView:
    title: str
    zones: list[Zone]
    status: list[str] = field(default_factory=list)  # markup lines for the side panel


# --------------------------------------------------------------- the rules object
class CardGame(ABC):
    """A card game's rules: setup, legal actions, applying actions, views, AI and a rulebook."""
    name: str = "Card Game"
    key: str = "game"
    rulebook: Rulebook = Rulebook("Card Game", "")
    min_players: int = 1
    max_players: int = 1
    default_players: int = 1
    ai_delay: float = 0.7  # seconds between AI moves in the table UI

    @abstractmethod
    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        """Create a new game state for these players."""

    @abstractmethod
    def actions(self, state: GameState) -> list[Action]:
        """Legal actions for ``state.current``. Empty only when the game is over."""

    @abstractmethod
    def apply(self, state: GameState, action: Action) -> None:
        """Perform one action (no legality check; see :meth:`play`)."""

    # -- optional hooks --------------------------------------------------
    def view(self, state: GameState, viewer: int) -> TableView:
        """What ``viewer`` can see: zones of cards plus status lines."""
        zones = []
        for p in sorted(state.piles.values(), key=lambda p: p.order):
            if p.layout == "none":
                continue
            area = p.area
            if p.owner is not None and area == "auto":
                area = "bottom" if p.owner == viewer else "top"
            layout = p.layout
            if p.private and p.owner is not None and p.owner != viewer and layout in ("fan", "row"):
                layout = "hidden"  # opponents' hands: one back with a count
            zones.append(Zone(p.name, p.title, p.visible(viewer), layout, area,
                              note=f"{len(p)}" if layout in ("stack", "hidden") else "",
                              active=p.owner == state.turn and not state.over, order=p.order))
        status = [f"[bold]{pl.name}[/]{'  ◀' if i == state.turn and not state.over else ''}"
                  + (f"  [dim]{pl.score} pts[/]" if pl.score else "")
                  for i, pl in enumerate(state.players)]
        return TableView(self.name, zones, status)

    def ai(self, state: GameState) -> Action:
        """Choose an action for the player to act."""
        return state.rng.choice(self.actions(state))

    def make_players(self, human_name: str = "You", opponents: int | None = None) -> list[Player]:
        """You plus computer opponents."""
        n = self.default_players if opponents is None else opponents + 1
        n = max(self.min_players, min(self.max_players, n))
        names = ["Ash", "Brand", "Cinder", "Flint", "Pyra", "Smolder"]
        return [Player(human_name, True)] + [Player(names[i % len(names)]) for i in range(n - 1)]

    def new_game(self, players: list[Player] | None = None, seed: int | None = None) -> GameState:
        """Set up a game (seeded for reproducibility)."""
        return self.setup(players or self.make_players(), random.Random(seed))

    def result_text(self, state: GameState) -> str:
        """A sentence describing the result."""
        if not state.winners:
            return state.message or "Game over."
        names = ", ".join(state.players[i].name for i in state.winners)
        return f"{names} win{'s' if len(state.winners) == 1 and names != 'You' else ''}!"

    def play(self, state: GameState, action: Action) -> None:
        """Checked version of :meth:`apply`: refuses actions that aren't legal right now."""
        if state.over:
            raise StateError(f"{self.name} is over; start a new game", hint="use new_game()")
        if not isinstance(action, Action):
            raise HearthTypeError(f"expected an Action, got {type(action).__name__}", value=action)
        legal = self.actions(state)
        if action not in legal:
            labels = ", ".join(a.label for a in legal[:6]) + ("…" if len(legal) > 6 else "")
            raise IllegalActionError(f"{action.label!r} is not legal for {state.current.name} right now",
                                     hint=f"legal: {labels}", action=action)
        self.apply(state, action)

    def play_out(self, state: GameState, max_steps: int = 100_000) -> GameState:
        """Let the AI play every seat until the game ends (simulation, tests, balancing)."""
        for _ in range(max_steps):
            if state.over:
                break
            self.apply(state, self.ai(state))
        return state


# ---------------------------------------------------------------- registry
REGISTRY: Registry = Registry("card game")


def register(game: CardGame) -> CardGame:
    """Make a game appear in the card table launcher."""
    if not isinstance(game, CardGame):
        raise HearthTypeError(f"register() needs a CardGame, got {type(game).__name__}", value=game)
    REGISTRY[game.key] = game
    return game
