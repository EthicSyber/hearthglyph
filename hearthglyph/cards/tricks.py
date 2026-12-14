"""Trick-taking engine: the shared machinery behind Hearts, Spades and friends.

Subclass :class:`TrickGame` and override the hooks you need:

* :meth:`TrickGame.legal_cards` - follow-suit is built in; add leading rules
* :meth:`TrickGame.trump` - a trump suit, or ``None``
* :meth:`TrickGame.score_hand` - turn captured tricks into points
* :meth:`TrickGame.pre_play` - an extra phase before play (passing, bidding)
* :meth:`TrickGame.choose_card` - computer play
"""
from __future__ import annotations

import random

from .card import Card, Pile, Suit, standard_deck
from .game import Action, CardGame, GameState, Player, TableView


class TrickGame(CardGame):
    min_players = max_players = default_players = 4
    ai_delay = 0.55
    target = 100

    # ------------------------------------------------------------- hooks
    def trump(self, st: GameState) -> Suit | None:
        return None

    def first_leader(self, st: GameState) -> int:
        return (st.data["dealer"] + 1) % len(st.players)

    def legal_cards(self, st: GameState, player: int) -> list[Card]:
        hand = st.hand(player).cards
        led = st.data["led"]
        if led is not None:
            follow = [c for c in hand if c.suit == led]
            if follow:
                return follow
        return list(hand)

    def score_hand(self, st: GameState) -> None:
        """Called after the last trick: update ``player.score`` and announce."""

    def pre_play(self, st: GameState) -> None:
        """Start of a hand after the deal: set ``st.phase`` and say something."""
        st.phase = "play"

    def pre_play_actions(self, st: GameState) -> list[Action]:
        return []

    def apply_pre_play(self, st: GameState, a: Action) -> None:
        pass

    def is_game_over(self, st: GameState) -> list[int] | None:
        """Winners once the match is decided, else None."""
        return None

    def choose_card(self, st: GameState, player: int, legal: list[Card]) -> Card:
        return st.rng.choice(legal)

    def card_note(self, st: GameState, player: int) -> str:
        return ""

    # ---------------------------------------------------------- engine
    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players, rng=rng)
        n = len(players)
        for i in range(n):
            st.add_pile(Pile(f"hand{i}", layout="fan", area="auto", owner=i, private=True, label=players[i].name))
        for i in range(n):
            st.add_pile(Pile(f"play{i}", layout="row", area="middle", label=players[i].name))
        st.add_pile(Pile("deck", layout="none", default_face=False))
        st.data.update(dealer=rng.randrange(n), hand_no=0, led=None, trick=[], tricks=[0] * n,
                       taken=[[] for _ in range(n)], show_trick=False, last_winner=None, broken=False)
        self._deal(st)
        return st

    def _deal(self, st: GameState) -> None:
        n = len(st.players)
        d = st.data
        d["hand_no"] += 1
        d["dealer"] = (d["dealer"] + 1) % n
        for i in range(n):
            st.pile(f"hand{i}").clear()
            st.pile(f"play{i}").clear()
        deck = st.pile("deck")
        deck.clear()
        deck.extend(self.deck_cards(n), False)
        deck.shuffle(st.rng)
        i = 0
        while deck.cards:
            deck.draw_to(st.pile(f"hand{i % n}"), 1, True)
            i += 1
        for i in range(n):
            st.pile(f"hand{i}").sort(key=_suit_sort)
        d.update(led=None, trick=[], tricks=[0] * n, taken=[[] for _ in range(n)], show_trick=False,
                 broken=False, tricks_played=0)
        st.turn = self.first_leader(st)
        self.pre_play(st)

    def deck_cards(self, n: int) -> list[Card]:
        cards = standard_deck()
        # remove low clubs/diamonds so the deck divides evenly (classic 3/5/6-player rule)
        removable = [c for c in cards if int(c.rank) == 2 and c.suit in (Suit.DIAMONDS, Suit.CLUBS)] + \
                    [c for c in cards if int(c.rank) == 3 and c.suit in (Suit.DIAMONDS, Suit.CLUBS)]
        while len(cards) % n:
            cards.remove(removable.pop(0))
        return cards

    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        if st.phase != "play":
            return self.pre_play_actions(st)
        legal = self.legal_cards(st, st.turn)
        return [Action("play", f"Play {c}", (c,), f"hand{st.turn}", f"play{st.turn}",
                       hint=self.card_note(st, st.turn)) for c in legal]

    def apply(self, st: GameState, a: Action) -> None:
        if st.phase != "play":
            self.apply_pre_play(st, a)
            return
        d = st.data
        n = len(st.players)
        if d["show_trick"]:  # sweep the finished trick off the table
            for i in range(n):
                st.pile(f"play{i}").clear()
            d["show_trick"] = False
        card = a.cards[0]
        p = st.turn
        st.hand(p).remove(card)
        st.pile(f"play{p}").push(card, True)
        if not d["trick"]:
            d["led"] = card.suit
        d["trick"].append((p, card))
        if card.suit == self.broken_suit():
            d["broken"] = True
        if len(d["trick"]) < n:
            st.next_turn()
            return
        winner = self.trick_winner(st)
        cards = [c for _, c in d["trick"]]
        d["tricks"][winner] += 1
        d["taken"][winner].extend(cards)
        d["tricks_played"] += 1
        d["last_winner"] = winner
        st.say(f"{st.players[winner].name} take{'' if st.players[winner].name == 'You' else 's'} the trick"
               + self.trick_note(st, cards) + ".")
        d["trick"], d["led"] = [], None
        d["show_trick"] = True
        st.turn = winner
        if not st.hand(winner).cards:
            self.score_hand(st)
            winners = self.is_game_over(st)
            if winners is not None:
                st.finish(winners)
                return
            self._deal(st)

    def broken_suit(self) -> Suit | None:
        """A suit that can't be led until it has been played (hearts, spades)."""
        return None

    def trick_note(self, st: GameState, cards: list[Card]) -> str:
        return ""

    def trick_winner(self, st: GameState) -> int:
        trump = self.trump(st)
        led = st.data["led"]

        def strength(pc):
            c = pc[1]
            return (2 if c.suit == trump else (1 if c.suit == led else 0), c.rank.high)
        return max(st.data["trick"], key=strength)[0]

    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase != "play":
            return self.ai_pre_play(st, acts)
        legal = [a.cards[0] for a in acts]
        card = self.choose_card(st, st.turn, legal)
        return next(a for a in acts if a.cards[0] == card)

    def ai_pre_play(self, st: GameState, acts: list[Action]) -> Action:
        return acts[0]

    # ----------------------------------------------------------- helpers
    @staticmethod
    def current_winning(st: GameState, game: "TrickGame") -> tuple[int, Card] | None:
        if not st.data["trick"]:
            return None
        trump, led = game.trump(st), st.data["led"]
        return max(st.data["trick"], key=lambda pc: (2 if pc[1].suit == trump else (1 if pc[1].suit == led else 0),
                                                     pc[1].rank.high))

    def view(self, st: GameState, viewer: int) -> TableView:
        v = super().view(st, viewer)
        d = st.data
        for z in v.zones:
            if z.name.startswith("play"):
                i = int(z.name[4:])
                z.note = f"{d['tricks'][i]} trick{'s' if d['tricks'][i] != 1 else ''}"
                z.active = i == st.turn and not st.over and st.phase == "play"
                if d["show_trick"] and i == d["last_winner"]:
                    z.note += " · won"
        return v


def _suit_sort(c: Card) -> tuple:
    order = {Suit.CLUBS: 0, Suit.DIAMONDS: 1, Suit.SPADES: 2, Suit.HEARTS: 3}
    return (order[c.suit], c.rank.high)


def by_rank(cards: list[Card]) -> list[Card]:
    return sorted(cards, key=lambda c: c.rank.high)
