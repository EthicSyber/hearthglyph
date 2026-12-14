"""Hand evaluation: blackjack totals and a complete poker ranker."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Iterable

from ..errors import HearthValueError
from .card import Card, Rank


# ---------------------------------------------------------------- blackjack
def blackjack_total(hand: Iterable[Card]) -> tuple[int, bool]:
    """Best total and whether it is *soft* (an ace still counted as 11).

    Aces count 11 unless that would bust, then 1 - so A+A = 12 (soft), A+A+9 = 21.
    """
    total, aces = 0, 0
    for c in hand:
        if c.is_joker:
            continue
        if c.rank == Rank.ACE:
            aces += 1
            total += 1
        else:
            total += min(10, int(c.rank))  # type: ignore[arg-type]
    soft = False
    if aces and total + 10 <= 21:
        total += 10
        soft = True
    return total, soft


def blackjack_value(card: Card) -> int:
    """Value of a single card for comparisons/splits (ace = 11, faces = 10)."""
    if card.rank == Rank.ACE:
        return 11
    return min(10, int(card.rank))  # type: ignore[arg-type]


def is_blackjack(hand: list[Card]) -> bool:
    return len(hand) == 2 and blackjack_total(hand)[0] == 21


# ---------------------------------------------------------------------- poker
HIGH_CARD, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL_HOUSE, QUADS, STRAIGHT_FLUSH = range(9)
CATEGORY_NAMES = ["High Card", "Pair", "Two Pair", "Three of a Kind", "Straight", "Flush",
                  "Full House", "Four of a Kind", "Straight Flush"]


@dataclass(frozen=True, order=True)
class PokerRank:
    category: int
    tiebreak: tuple[int, ...]

    @property
    def name(self) -> str:
        if self.category == STRAIGHT_FLUSH and self.tiebreak[0] == 14:
            return "Royal Flush"
        return CATEGORY_NAMES[self.category]


def rank5(hand: list[Card]) -> PokerRank:
    """Rank exactly five cards. Higher ``PokerRank`` compares greater."""
    if len(hand) != 5:
        raise HearthValueError(f"rank5 needs exactly 5 cards, got {len(hand)}", value=hand)
    values = sorted((c.rank.high for c in hand), reverse=True)  # type: ignore[union-attr]
    counts = Counter(values)
    # order values by (count, value) so pairs/trips come first in the tiebreak
    grouped = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    shape = [n for _, n in grouped]
    ordered = tuple(v for v, _ in grouped)
    flush = len({c.suit for c in hand}) == 1
    uniq = sorted(set(values), reverse=True)
    straight_high = 0
    if len(uniq) == 5:
        if uniq[0] - uniq[4] == 4:
            straight_high = uniq[0]
        elif uniq == [14, 5, 4, 3, 2]:  # the wheel
            straight_high = 5
    if straight_high and flush:
        return PokerRank(STRAIGHT_FLUSH, (straight_high,))
    if shape == [4, 1]:
        return PokerRank(QUADS, ordered)
    if shape == [3, 2]:
        return PokerRank(FULL_HOUSE, ordered)
    if flush:
        return PokerRank(FLUSH, tuple(values))
    if straight_high:
        return PokerRank(STRAIGHT, (straight_high,))
    if shape == [3, 1, 1]:
        return PokerRank(TRIPS, ordered)
    if shape == [2, 2, 1]:
        return PokerRank(TWO_PAIR, ordered)
    if shape == [2, 1, 1, 1]:
        return PokerRank(PAIR, ordered)
    return PokerRank(HIGH_CARD, tuple(values))


def best_hand(cards: list[Card], size: int = 5) -> tuple[PokerRank, tuple[Card, ...]]:
    """Best ``size``-card poker hand from any number of cards (e.g. Hold'em's 7)."""
    best = None
    for combo in combinations(cards, size):
        r = rank5(list(combo))
        if best is None or r > best[0]:
            best = (r, combo)
    if best is None:
        raise HearthValueError(f"need at least {size} cards, got {len(cards)}", value=cards)
    return best


# Jacks or Better (9/6 full-pay table), payout per credit for 1-4 credits;
# royal flush pays 800 per credit at max bet (5 credits).
JACKS_OR_BETTER = {
    "Royal Flush": 250, "Straight Flush": 50, "Four of a Kind": 25, "Full House": 9,
    "Flush": 6, "Straight": 4, "Three of a Kind": 3, "Two Pair": 2, "Jacks or Better": 1,
}


def jacks_or_better(hand: list[Card]) -> str | None:
    """Name of the paying Jacks-or-Better hand, or ``None``."""
    r = rank5(hand)
    if r.category == PAIR:
        return "Jacks or Better" if r.tiebreak[0] >= 11 else None
    if r.category == HIGH_CARD:
        return None
    return r.name


def jacks_or_better_payout(hand: list[Card], bet: int) -> tuple[str | None, int]:
    name = jacks_or_better(hand)
    if not name:
        return None, 0
    per = JACKS_OR_BETTER[name]
    if name == "Royal Flush" and bet == 5:
        per = 800
    return name, per * bet
