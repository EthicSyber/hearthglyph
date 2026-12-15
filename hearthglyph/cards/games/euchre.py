"""Euchre - partnerships, a 24-card deck, and the two jacks that change sides."""
from __future__ import annotations

from ..card import Card, Pile, Rank, Suit, stripped_deck
from ..game import Action, GameState, Rulebook, TableView
from ..tricks import TrickGame, _suit_sort

RULES = Rulebook(
    "Euchre",
    "A fast partnership trick-taking game. Name trump, then win at least three of the five tricks.",
    players="4 in two partnerships: partners sit opposite each other",
).section("The cards", """
    Only the 9, 10, Jack, Queen, King and Ace of each suit are used: 24 cards. Each player gets 5;
    the next card is turned face up (the [bold]upcard[/]) and the rest are set aside.
""").section("Trump and the bowers", """
    The highest trump is the Jack of trump: the [bold]right bower[/]. Next is the other Jack of the same
    colour: the [bold]left bower[/], which counts as a trump, not as its own suit. Then Ace, King, Queen,
    10, 9 of trump. In the other suits, Ace is high.
""").section("Choosing trump", """
    - Starting left of the dealer, each player may [bold]order it up[/]: the upcard's suit becomes trump,
      and the dealer picks up the upcard and discards a card face down. Or they [bold]pass[/].
    - If everyone passes, the upcard is turned down and there's a second round: each player may name any
      [italic]other[/] suit as trump, or pass.
    - If it comes back to the dealer, the dealer must name a suit ([bold]stick the dealer[/]).
    - The side that chose trump are the [bold]makers[/]; the other side are the defenders.
""").section("Play", """
    The player left of the dealer leads. Follow suit if you can (remember the left bower is a trump);
    otherwise play anything. The highest trump wins, or else the highest card of the suit led.
""").section("Scoring", """
    - Makers win 3 or 4 tricks: [bold]1 point[/]. All 5 (a [bold]march[/]): [bold]2 points[/].
    - Makers win fewer than 3: they are [bold]euchred[/] and the defenders get [bold]2 points[/].
    - First side to 10 points wins.
""").section("Strategy", """
    - Order it up with two or three trumps, especially a bower.
    - Ordering the upcard into your partner's hand (when your partner deals) gives your side an extra trump.
    - Lead trump when your side made it; save trumps when defending.
""")

RANKS = (Rank.NINE, Rank.TEN, Rank.JACK, Rank.QUEEN, Rank.KING, Rank.ACE)
SAME_COLOUR = {Suit.HEARTS: Suit.DIAMONDS, Suit.DIAMONDS: Suit.HEARTS, Suit.SPADES: Suit.CLUBS,
               Suit.CLUBS: Suit.SPADES}


def team(i: int) -> int:
    return i % 2


def effective_suit(card: Card, trump: Suit | None) -> Suit:
    """A card's suit for following and winning: the left bower belongs to trump."""
    if trump is not None and card.rank == Rank.JACK and card.suit == SAME_COLOUR[trump]:
        return trump
    return card.suit  # type: ignore[return-value]


def power(card: Card, trump: Suit | None, led: Suit | None) -> int:
    """How strong a card is in a trick: right bower 100, left 99, trumps 50+, led suit 0+, else -1."""
    if trump is not None and card.rank == Rank.JACK:
        if card.suit == trump:
            return 100
        if card.suit == SAME_COLOUR[trump]:
            return 99
    suit = effective_suit(card, trump)
    if suit == trump:
        return 50 + card.rank.high
    if suit == led:
        return card.rank.high
    return -1


class Euchre(TrickGame):
    name = "Euchre"
    key = "euchre"
    rulebook = RULES
    target = 10
    ai_delay = 0.55

    def deck_cards(self, n: int) -> list[Card]:
        return [c for c in stripped_deck(9)]

    # ---------------------------------------------------------- dealing
    def setup(self, players, rng):
        st = super().setup(players, rng)
        st.data.setdefault("team_score", [0, 0])
        return st

    def _deal(self, st: GameState) -> None:
        """Five cards each and an upcard (the trick engine deals the whole deck, so this replaces it)."""
        n = len(st.players)
        d = st.data
        if "kitty" not in st.piles:
            st.add_pile(Pile("kitty", layout="stack", area="middle", label="Upcard", default_face=False))
        d["hand_no"] += 1
        d["dealer"] = (d["dealer"] + 1) % n
        for i in range(n):
            st.pile(f"hand{i}").clear()
            st.pile(f"play{i}").clear()
        deck = st.pile("deck")
        deck.clear()
        deck.extend(self.deck_cards(n), False)
        deck.shuffle(st.rng)
        for i in range(n):
            deck.draw_to(st.pile(f"hand{(d['dealer'] + 1 + i) % n}"), 5, True)
        kitty = st.pile("kitty")
        kitty.clear()
        kitty.extend(deck.cards[:3], False)
        kitty.push(deck.cards[3], True)
        deck.clear()
        for i in range(n):
            st.pile(f"hand{i}").sort(key=_suit_sort)
        d.update(led=None, trick=[], tricks=[0] * n, taken=[[] for _ in range(n)], show_trick=False, broken=False,
                 tricks_played=0, trump=None, maker=None, passes=0, round=1)
        st.turn = (d["dealer"] + 1) % n
        st.phase = "bid"
        up = kitty.top
        dealer = st.players[d["dealer"]].name
        st.say(f"Hand {d['hand_no']}: {dealer} deal{'' if dealer == 'You' else 's'}. The upcard is {up}.")

    def trump(self, st: GameState) -> Suit | None:
        return st.data.get("trump")

    # ----------------------------------------------------- choosing trump
    def pre_play_actions(self, st: GameState) -> list[Action]:
        d = st.data
        up = st.pile("kitty").top
        dealer = d["dealer"]
        if st.phase == "discard":
            return [Action("discard", f"Discard {c}", (c,), f"hand{st.turn}", hint="face down")
                    for c in st.hand(st.turn).cards]
        if d["round"] == 1:
            words = "Pick it up" if st.turn == dealer else "Order it up"
            return [Action("order", f"{words} ({up.suit.symbol} trump)", hotkey="o", hint="o"),
                    Action("pass", "Pass", hotkey="p", hint="p")]
        acts = [Action("name", f"Name {s.label} {s.symbol}", value=s) for s in Suit if s != up.suit]
        if st.turn != dealer:
            acts.append(Action("pass", "Pass", hotkey="p", hint="p"))
        return acts

    def apply_pre_play(self, st: GameState, a: Action) -> None:
        d = st.data
        n = len(st.players)
        who = st.current.name
        kitty = st.pile("kitty")
        if a.kind == "discard":
            st.hand(st.turn).remove(a.cards[0])
            kitty.push(a.cards[0], False)
            st.say(f"{who} discard{'' if who == 'You' else 's'} a card.")
            self._start_play(st)
            return
        if a.kind == "pass":
            d["passes"] += 1
            st.say(f"{who} pass{'' if who == 'You' else 'es'}.")
            if d["round"] == 1 and d["passes"] == n:
                d["round"] = 2
                kitty.set_faces(False)
                st.say(f"Everyone passed. The {kitty.top} is turned down: name another suit.")
            st.next_turn()
            return
        if a.kind == "order":
            up = kitty.pop()
            d["trump"], d["maker"] = up.suit, st.turn
            dealer = st.players[d["dealer"]].name
            st.say(f"{who} order{'' if who == 'You' else 's'} up {up.suit.label}. {dealer} "
                   f"pick{'' if dealer == 'You' else 's'} up the {up}.")
            dealer_hand = st.hand(d["dealer"])
            dealer_hand.push(up, True)
            dealer_hand.sort(key=lambda c: self._sort_key(c, up.suit))
            st.turn = d["dealer"]
            st.phase = "discard"
            return
        d["trump"], d["maker"] = a.value, st.turn
        st.say(f"{who} name{'' if who == 'You' else 's'} {a.value.label} as trump.")
        self._start_play(st)

    def _start_play(self, st: GameState) -> None:
        d = st.data
        trump = d["trump"]
        for i in range(len(st.players)):
            st.hand(i).sort(key=lambda c: self._sort_key(c, trump))
        st.phase = "play"
        st.turn = (d["dealer"] + 1) % len(st.players)

    @staticmethod
    def _sort_key(c: Card, trump: Suit | None):
        suit = effective_suit(c, trump)
        order = [s for s in Suit if s != trump] + ([trump] if trump else [])
        return (order.index(suit), power(c, trump, suit))

    # ----------------------------------------------------------- playing
    def legal_cards(self, st: GameState, player: int) -> list[Card]:
        hand = st.hand(player).cards
        led = st.data["led"]
        if led is None:
            return list(hand)
        follow = [c for c in hand if effective_suit(c, self.trump(st)) == led]
        return follow or list(hand)

    def apply(self, st: GameState, a: Action) -> None:
        super().apply(st, a)
        if st.phase == "play" and len(st.data["trick"]) == 1:   # a led left bower leads trump
            st.data["led"] = effective_suit(st.data["trick"][0][1], self.trump(st))

    def trick_winner(self, st: GameState) -> int:
        trump, led = self.trump(st), st.data["led"]
        return max(st.data["trick"], key=lambda pc: power(pc[1], trump, led))[0]

    def score_hand(self, st: GameState) -> None:
        d = st.data
        maker_team = team(d["maker"])
        won = d["tricks"][maker_team] + d["tricks"][maker_team + 2]
        names = self._team_names(st)
        if won == 5:
            pts, who, why = 2, maker_team, "march: all five tricks"
        elif won >= 3:
            pts, who, why = 1, maker_team, f"{won} tricks"
        else:
            pts, who, why = 2, 1 - maker_team, f"euchred with only {won} trick{'s' * (won != 1)}"
        d["team_score"][who] += pts
        for i, p in enumerate(st.players):
            p.score = d["team_score"][team(i)]
        st.say(f"{names[maker_team]} made {d['trump'].label} trump: {why}. {names[who]} +{pts} "
               f"({d['team_score'][0]}–{d['team_score'][1]}).")

    def is_game_over(self, st: GameState) -> list[int] | None:
        s = st.data["team_score"]
        if max(s) >= self.target:
            t = 0 if s[0] >= s[1] else 1
            st.message = f"{self._team_names(st)[t]} win {s[t]}–{s[1 - t]}!"
            return [i for i in range(len(st.players)) if team(i) == t]
        return None

    @staticmethod
    def _team_names(st: GameState) -> list[str]:
        p = st.players
        return [f"{p[0].name} + {p[2].name}", f"{p[1].name} + {p[3].name}"]

    # ------------------------------------------------------------------ AI
    def hand_strength(self, cards: list[Card], trump: Suit) -> float:
        """Roughly how many tricks a hand could take with this trump."""
        s = 0.0
        for c in cards:
            p = power(c, trump, None)
            if p >= 99:
                s += 1.0
            elif p >= 50:
                s += 0.35 + (c.rank.high - 9) * 0.08
            elif c.rank == Rank.ACE:
                s += 0.6
        return s

    def ai_pre_play(self, st: GameState, acts: list[Action]) -> Action:
        d = st.data
        me = st.turn
        hand = list(st.hand(me).cards)
        up = st.pile("kitty").top
        if st.phase == "discard":
            trump = d["trump"]
            # throw the weakest non-trump (shortest suit first), else the weakest trump
            def weakness(c: Card):
                suit = effective_suit(c, trump)
                return (suit == trump, sum(1 for x in hand if effective_suit(x, trump) == suit), power(c, trump, suit))
            worst = min(hand, key=weakness)
            return next(a for a in acts if a.cards[0] == worst)
        if d["round"] == 1:
            extra = 0.0
            if team(me) == team(d["dealer"]):
                extra = 0.5 if power(up, up.suit, None) >= 50 else 0.2
            else:
                extra = -0.4
            strength = self.hand_strength(hand + ([up] if me == d["dealer"] else []), up.suit) + extra
            return next(a for a in acts if a.kind == ("order" if strength >= 2.6 else "pass"))
        options = [(self.hand_strength(hand, a.value), a) for a in acts if a.kind == "name"]
        best, choice = max(options, key=lambda t: t[0])
        if best >= 2.4 or not any(a.kind == "pass" for a in acts):
            return choice
        return next(a for a in acts if a.kind == "pass")

    def choose_card(self, st: GameState, player: int, legal: list[Card]) -> Card:
        d = st.data
        trump, led = self.trump(st), d["led"]
        if not d["trick"]:
            ours = team(d["maker"]) == team(player)
            trumps = [c for c in legal if effective_suit(c, trump) == trump]
            if ours and trumps:
                return max(trumps, key=lambda c: power(c, trump, trump))
            aces = [c for c in legal if c.rank == Rank.ACE and effective_suit(c, trump) != trump]
            if aces:
                return aces[0]
            return min(legal, key=lambda c: power(c, trump, effective_suit(c, trump)))
        best_pos, best_card = max(d["trick"], key=lambda pc: power(pc[1], trump, led))
        partner_winning = team(best_pos) == team(player)
        beats = [c for c in legal if power(c, trump, led) > power(best_card, trump, led)]
        if partner_winning or not beats:
            return min(legal, key=lambda c: power(c, trump, led))
        return min(beats, key=lambda c: power(c, trump, led))

    # ---------------------------------------------------------------- view
    def view(self, st: GameState, viewer: int) -> TableView:
        v = super().view(st, viewer)
        d = st.data
        s = d.get("team_score", [0, 0])
        names = self._team_names(st)
        trump = d.get("trump")
        maker = d.get("maker")
        v.status = [f"[bold]{names[0]}[/] {s[0]:>3}" + ("  [dim]makers[/]" if maker is not None and team(maker) == 0 else ""),
                    f"[bold]{names[1]}[/] {s[1]:>3}" + ("  [dim]makers[/]" if maker is not None and team(maker) == 1 else ""),
                    f"[dim]Trump[/] {trump.symbol + ' ' + trump.label if trump else 'not chosen'}",
                    f"[dim]Dealer[/] {st.players[d['dealer']].name} · [dim]to[/] {self.target}"]
        if st.phase == "play" or trump:
            tricks = d.get("tricks", [0] * 4)
            v.status.append(f"[dim]Tricks[/] {tricks[0] + tricks[2]}–{tricks[1] + tricks[3]}")
        return v


__all__ = ["Euchre", "effective_suit", "power"]
