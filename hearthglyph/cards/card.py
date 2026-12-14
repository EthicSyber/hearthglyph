"""Cards, suits, ranks, piles and deck factories."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Iterable, Iterator

from ..errors import HearthIndexError, HearthKeyError, HearthValueError


class Suit(Enum):
    """The four suits, with symbol, name and colour."""
    SPADES = ("♠", "Spades", "black")
    HEARTS = ("♥", "Hearts", "red")
    DIAMONDS = ("♦", "Diamonds", "red")
    CLUBS = ("♣", "Clubs", "black")

    @property
    def symbol(self) -> str:
        """``♠ ♥ ♦ ♣``"""
        return self.value[0]

    @property
    def label(self) -> str:
        """``Spades``, ``Hearts``..."""
        return self.value[1]

    @property
    def color(self) -> str:
        """``"red"`` or ``"black"``."""
        return self.value[2]

    @property
    def is_red(self) -> bool:
        """True for hearts and diamonds."""
        return self.value[2] == "red"

    @property
    def letter(self) -> str:
        """``S H D C``"""
        return self.value[1][0]

    def __repr__(self) -> str:
        return f"Suit.{self.name}"


SUITS = list(Suit)


class Rank(IntEnum):
    """Ace (1) to King (13)."""
    ACE = 1
    TWO = 2
    THREE = 3
    FOUR = 4
    FIVE = 5
    SIX = 6
    SEVEN = 7
    EIGHT = 8
    NINE = 9
    TEN = 10
    JACK = 11
    QUEEN = 12
    KING = 13

    @property
    def label(self) -> str:
        """``A 2 … 10 J Q K``"""
        return {1: "A", 11: "J", 12: "Q", 13: "K"}.get(self.value, str(self.value))

    @property
    def word(self) -> str:
        """``Ace``, ``Two``..."""
        return self.name.capitalize()

    @property
    def is_face(self) -> bool:
        """True for J, Q, K."""
        return self.value >= 11

    @property
    def high(self) -> int:
        """Value with ace high (2..14)."""
        return 14 if self.value == 1 else self.value


RANKS = list(Rank)
_RANK_PARSE = {"a": 1, "j": 11, "q": 12, "k": 13, "t": 10, "1": 1}
_SUIT_PARSE = {"s": Suit.SPADES, "h": Suit.HEARTS, "d": Suit.DIAMONDS, "c": Suit.CLUBS,
               "♠": Suit.SPADES, "♥": Suit.HEARTS, "♦": Suit.DIAMONDS, "♣": Suit.CLUBS}


@dataclass(frozen=True, slots=True)
class Card:
    rank: Rank | None
    suit: Suit | None
    joker: str | None = None  # "red" / "black" for jokers

    @staticmethod
    def make_joker(color: str = "black") -> "Card":
        """A joker (``"red"`` or ``"black"``)."""
        return Card(None, None, color)

    @property
    def is_joker(self) -> bool:
        """True for jokers."""
        return self.joker is not None

    @property
    def is_red(self) -> bool:
        """True for red suits (and the red joker)."""
        return self.joker == "red" if self.is_joker else bool(self.suit and self.suit.is_red)

    @property
    def label(self) -> str:
        """Short label, e.g. ``10♥``."""
        if self.is_joker:
            return "JK"
        return f"{self.rank.label}{self.suit.symbol}"  # type: ignore[union-attr]

    @property
    def name(self) -> str:
        """Full name, e.g. ``Ten of Hearts``."""
        if self.is_joker:
            return f"{self.joker.capitalize()} Joker"  # type: ignore[union-attr]
        return f"{self.rank.word} of {self.suit.label}"  # type: ignore[union-attr]

    def __str__(self) -> str:
        return self.label

    def __repr__(self) -> str:
        return f"Card({self.label})"

    @staticmethod
    def parse(text: str) -> "Card":
        """``"As"``, ``"10h"``, ``"Td"``, ``"Q♦"``, ``"joker"``."""
        t = text.strip().lower()
        if t.startswith("jok") or t == "jk":
            return Card.make_joker("red" if "red" in t else "black")
        m = re.fullmatch(r"(10|[2-9ajqkt1])\s*([shdc♠♥♦♣])", t)
        if not m:
            raise HearthValueError(f"cannot parse card {text!r}", value=text, hint='e.g. "As", "10h", "Qd", "K♠", "joker"')
        r, s = m.groups()
        return Card(Rank(int(r) if r.isdigit() and r != "1" else _RANK_PARSE[r]), _SUIT_PARSE[s])

    def sort_key(self, ace_high: bool = True) -> tuple:
        """Key for sorting by rank then suit."""
        if self.is_joker:
            return (99, 0)
        r = self.rank.high if ace_high else int(self.rank)  # type: ignore[union-attr]
        return (r, SUITS.index(self.suit))  # type: ignore[arg-type]


def cards(spec: str) -> list[Card]:
    """``cards("As Kd 10h")`` -> list of Card."""
    return [Card.parse(t) for t in spec.split()]


def standard_deck(decks: int = 1, jokers: int = 0) -> list[Card]:
    """52 cards per deck (``decks`` copies) plus ``jokers`` jokers."""
    out = [Card(r, s) for _ in range(decks) for s in SUITS for r in RANKS]
    out += [Card.make_joker("red" if i % 2 else "black") for i in range(jokers)]
    return out


def stripped_deck(min_rank: int = 7, decks: int = 1) -> list[Card]:
    """Piquet (min 7, 32 cards), euchre (min 9, 24 cards) style decks; aces kept."""
    return [c for c in standard_deck(decks) if c.rank == Rank.ACE or c.rank >= min_rank]  # type: ignore[operator]


# ------------------------------------------------------------------- piles
@dataclass
class Pile:
    """An ordered stack of cards (top = last). Each card carries its own face-up flag.

    Display hints (used by the table UI):

    * ``layout``: ``fan`` (hand), ``row`` (spaced row), ``stack`` (top card + count),
      ``cascade`` (vertical overlap, solitaire), ``hidden`` (back + count), ``mini`` (one-line)
    * ``area``: ``top`` / ``middle`` / ``bottom`` band of the table
    * ``owner``: player index for hands; ``private`` hides faces from other players
    """
    name: str
    cards: list[Card] = field(default_factory=list)
    face_up: list[bool] = field(default_factory=list)
    default_face: bool = True
    layout: str = "row"
    area: str = "middle"
    owner: int | None = None
    private: bool = False
    label: str | None = None
    order: int = 0

    def __post_init__(self) -> None:
        if len(self.face_up) != len(self.cards):
            self.face_up = [self.default_face] * len(self.cards)

    def __len__(self) -> int:
        return len(self.cards)

    def __iter__(self) -> Iterator[Card]:
        return iter(self.cards)

    def __contains__(self, card: object) -> bool:
        return card in self.cards

    def __bool__(self) -> bool:
        return True  # an empty pile is still a pile

    @property
    def title(self) -> str:
        """Display title (label or name)."""
        return self.label or self.name

    @property
    def top(self) -> Card | None:
        """The top card (or None)."""
        return self.cards[-1] if self.cards else None

    @property
    def top_face_up(self) -> bool:
        """True if the top card is face up."""
        return bool(self.face_up and self.face_up[-1])

    def push(self, card: Card, face_up: bool | None = None) -> None:
        """Put a card on top (face per ``face_up`` or the pile default)."""
        self.cards.append(card)
        self.face_up.append(self.default_face if face_up is None else face_up)

    def extend(self, cards: Iterable[Card], face_up: bool | None = None) -> None:
        """Put several cards on top."""
        for c in cards:
            self.push(c, face_up)

    def pop(self, index: int = -1) -> Card:
        """Remove and return a card (top by default)."""
        if not self.cards:
            raise HearthIndexError(f"pile {self.name!r} is empty")
        if not -len(self.cards) <= index < len(self.cards):
            raise HearthIndexError(f"no card at position {index} in pile {self.name!r} ({len(self)} cards)")
        self.face_up.pop(index)
        return self.cards.pop(index)

    def take(self, n: int) -> list[tuple[Card, bool]]:
        """Remove the top ``n`` cards, keeping their order and faces."""
        n = min(n, len(self.cards))
        if n <= 0:
            return []
        out = list(zip(self.cards[-n:], self.face_up[-n:]))
        del self.cards[-n:]
        del self.face_up[-n:]
        return out

    def remove(self, card: Card) -> Card:
        """Remove a specific card."""
        return self.pop(self.index(card))

    def index(self, card: Card) -> int:
        """Position of a card in the pile."""
        try:
            return self.cards.index(card)
        except ValueError as e:
            raise HearthKeyError(f"{card} is not in pile {self.name!r}", key=card, cause=e) from e

    def flip_top(self, up: bool = True) -> None:
        """Turn the top card face up (or down)."""
        if self.cards:
            self.face_up[-1] = up

    def set_faces(self, up: bool) -> None:
        """Turn every card face up (or down)."""
        self.face_up = [up] * len(self.cards)

    def clear(self) -> list[Card]:
        """Remove and return every card."""
        out = self.cards
        self.cards, self.face_up = [], []
        return out

    def shuffle(self, rng: random.Random) -> None:
        """Shuffle in place."""
        pairs = list(zip(self.cards, self.face_up))
        rng.shuffle(pairs)
        self.cards = [c for c, _ in pairs]
        self.face_up = [f for _, f in pairs]

    def sort(self, key=None) -> None:
        """Sort in place (by rank and suit, or ``key``)."""
        pairs = sorted(zip(self.cards, self.face_up), key=lambda p: (key or Card.sort_key)(p[0]))
        self.cards = [c for c, _ in pairs]
        self.face_up = [f for _, f in pairs]

    def draw_to(self, other: "Pile", n: int = 1, face_up: bool | None = None) -> list[Card]:
        """Move the top ``n`` cards to another pile; returns them."""
        moved = []
        for _ in range(min(n, len(self.cards))):
            c = self.pop()
            other.push(c, face_up)
            moved.append(c)
        return moved

    def visible(self, viewer: int | None) -> list[tuple[Card, bool]]:
        """Cards with the face state *as seen by* ``viewer``."""
        hide = self.private and self.owner is not None and viewer != self.owner
        return [(c, f and not hide) for c, f in zip(self.cards, self.face_up)]
