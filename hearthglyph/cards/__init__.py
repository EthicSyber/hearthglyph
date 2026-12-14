"""hearthglyph.cards - cards, piles, rule objects, rulebooks, a game builder and a terminal table.

Quick start::

    from hearthglyph.cards import ui
    ui.run()                 # launcher with every registered game
    ui.run("blackjack")      # straight to one game
"""
from .builder import Ctx, GameBuilder
from .card import RANKS, SUITS, Card, Pile, Rank, Suit, cards, standard_deck, stripped_deck
from .evaluate import best_hand, blackjack_total, jacks_or_better, rank5
from .game import REGISTRY, Action, CardGame, GameState, Player, Rulebook, TableView, Zone, register

__all__ = [
    "Ctx", "GameBuilder", "RANKS", "SUITS", "Card", "Pile", "Rank", "Suit", "cards", "standard_deck",
    "stripped_deck", "best_hand", "blackjack_total", "jacks_or_better", "rank5", "REGISTRY", "Action",
    "CardGame", "GameState", "Player", "Rulebook", "TableView", "Zone", "register", "games",
]

from . import games  # noqa: E402  (importing it registers the built-in games)
