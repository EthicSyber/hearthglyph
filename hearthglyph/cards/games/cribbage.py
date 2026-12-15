"""Cribbage - two players, pegging to 31, then counting fifteens, pairs, runs and flushes to 121."""
from __future__ import annotations

from collections import Counter
from itertools import combinations

from ..card import Card, Pile, Rank, Suit, standard_deck
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView

RULES = Rulebook(
    "Cribbage",
    "Score points by playing cards to a running count, then by counting the combinations in your hand. "
    "First to 121 wins.",
    players="2",
).section("The deal and the crib", """
    Each player gets 6 cards and puts 2 of them face down into the [bold]crib[/], which belongs to the
    dealer this hand. A card is then cut from the deck: the [bold]starter[/]. If it's a Jack, the dealer
    pegs 2 ([bold]his heels[/]).
""").section("Pegging", """
    Starting with the non-dealer, players take turns laying a card and saying the running total
    (Aces 1, J Q K 10). The total can't go over 31.
    - Make the count [bold]15[/]: 2 points. Make it exactly [bold]31[/]: 2 points.
    - Play a card of the same rank as the one before: a pair, 2. Three of a kind: 6. Four: 12.
    - Make a run of 3 or more with the last cards played, in any order (5 3 4): 1 point per card.
    - If you can't play without passing 31, say [bold]go[/]. Your opponent keeps playing while they can;
      whoever played the last card pegs 1 (unless they made 31), and the count starts again from 0.
    - The last card of all pegs 1.
""").section("The show", """
    Hands are then counted with the starter as a fifth card: non-dealer first, then the dealer, then the
    dealer's crib.
    - Every combination of cards adding to 15: 2 each.
    - Each pair: 2 (so three of a kind is 6, four is 12).
    - Runs of 3 or more: 1 per card, counted again for each way to make them (a double run).
    - Four cards of one suit in the hand: 4, or 5 if the starter matches. The crib only scores a flush with
      all five.
    - The Jack of the starter's suit ([bold]his nobs[/]): 1.
""").section("Winning", """
    The first player to reach [bold]121[/] wins at once, even in the middle of pegging or counting.
""").section("Strategy", """
    - Keep cards that make fifteens and runs together (5s are precious).
    - Don't give your opponent's crib 5s or pairs; do give your own crib good cards.
    - In pegging, avoid leaving the count at 5 or 21: a ten-card then makes 15 or 31.
""")


def peg_value(c: Card) -> int:
    return min(10, int(c.rank))


def score_hand(hand: list[Card], starter: Card | None, crib: bool = False) -> tuple[int, list[str]]:
    """The show score for a hand of four (plus the starter), with a breakdown."""
    cards = list(hand) + ([starter] if starter is not None else [])
    parts: list[str] = []
    fifteens = sum(1 for k in range(2, len(cards) + 1) for combo in combinations(cards, k)
                   if sum(peg_value(c) for c in combo) == 15)
    if fifteens:
        parts.append(f"fifteen {2 * fifteens}")
    pairs = sum(1 for a, b in combinations(cards, 2) if a.rank == b.rank)
    if pairs:
        parts.append(f"pairs {2 * pairs}")
    ranks = Counter(int(c.rank) for c in cards)
    run_pts = 0
    for length in (5, 4, 3):
        for start in range(1, 15 - length):
            seq = range(start, start + length)
            if all(r in ranks for r in seq):
                ways = 1
                for r in seq:
                    ways *= ranks[r]
                # only count the longest runs (a run of 4 isn't also two runs of 3)
                if not any(all(r in ranks for r in range(s, s + length + 1)) for s in (start - 1, start)):
                    run_pts += ways * length
        if run_pts:
            break
    if run_pts:
        parts.append(f"runs {run_pts}")
    flush = 0
    if len(hand) == 4 and len({c.suit for c in hand}) == 1:
        if starter is not None and starter.suit == hand[0].suit:
            flush = 5
        elif not crib:
            flush = 4
    if flush:
        parts.append(f"flush {flush}")
    nobs = 1 if starter is not None and any(c.rank == Rank.JACK and c.suit == starter.suit for c in hand) else 0
    if nobs:
        parts.append("nobs 1")
    return 2 * fifteens + 2 * pairs + run_pts + flush + nobs, parts


def peg_points(sequence: list[Card], count: int) -> tuple[int, list[str]]:
    """Points for the card just played: ``sequence`` is this round's cards, last one just played."""
    pts, why = 0, []
    if count == 15:
        pts, why = pts + 2, why + ["fifteen 2"]
    if count == 31:
        pts, why = pts + 2, why + ["thirty-one 2"]
    same = 1
    for c in reversed(sequence[:-1]):
        if c.rank == sequence[-1].rank:
            same += 1
        else:
            break
    if same >= 2:
        p = {2: 2, 3: 6, 4: 12}[same]
        pts, why = pts + p, why + [{2: "pair 2", 3: "three of a kind 6", 4: "four of a kind 12"}[same]]
    for n in range(len(sequence), 2, -1):
        tail = sorted(int(c.rank) for c in sequence[-n:])
        if all(b - a == 1 for a, b in zip(tail, tail[1:])):
            pts, why = pts + n, why + [f"run of {n}"]
            break
    return pts, why


class Cribbage(CardGame):
    name = "Cribbage"
    key = "cribbage"
    rulebook = RULES
    min_players = max_players = default_players = 2
    ai_delay = 0.6
    target = 121

    # ------------------------------------------------------------- setup
    def setup(self, players: list[Player], rng) -> GameState:
        st = GameState(players=players, rng=rng)
        for i in range(2):
            st.add_pile(Pile(f"hand{i}", layout="fan", area="auto", owner=i, private=True, label=players[i].name))
        st.add_pile(Pile("deck", layout="stack", area="middle", label="Starter", default_face=False))
        st.add_pile(Pile("crib", layout="stack", area="middle", label="Crib", default_face=False))
        st.add_pile(Pile("played", layout="row", area="middle", label="Count"))
        for i in range(2):
            st.add_pile(Pile(f"kept{i}", layout="none"))   # each hand's four cards, for the show
        st.data.update(dealer=rng.randrange(2), hand_no=0, scores=[0, 0])
        self._deal(st)
        return st

    def _deal(self, st: GameState) -> None:
        d = st.data
        d["hand_no"] += 1
        d["dealer"] = 1 - d["dealer"]
        for name in ("deck", "crib", "played", "hand0", "hand1", "kept0", "kept1"):
            st.pile(name).clear()
        deck = st.pile("deck")
        deck.extend(standard_deck(), False)
        deck.shuffle(st.rng)
        for _ in range(6):
            for i in range(2):
                deck.draw_to(st.hand(i), 1, True)
        for i in range(2):
            st.hand(i).sort(key=lambda c: (int(c.rank), list(Suit).index(c.suit)))
        d.update(starter=None, count=0, sequence=[], go=[False, False], last=None, discarded=[0, 0], show=[])
        st.phase = "discard"
        st.turn = 1 - d["dealer"]
        dealer = st.players[d["dealer"]].name
        st.say(f"Hand {d['hand_no']}: {dealer} deal{'' if dealer == 'You' else 's'} and own"
               f"{'' if dealer == 'You' else 's'} the crib. Each player puts two cards in it.")

    # ------------------------------------------------------------- scoring
    def _peg(self, st: GameState, player: int, pts: int, why: str) -> bool:
        """Add points; True if that won the game."""
        if pts <= 0:
            return False
        d = st.data
        d["scores"][player] += pts
        for i, p in enumerate(st.players):
            p.score = d["scores"][i]
        name = st.players[player].name
        st.say(f"{name} peg{'' if name == 'You' else 's'} {pts} ({why}): {d['scores'][player]}.")
        if d["scores"][player] >= self.target:
            st.finish([player], f"{name} reach{'' if name == 'You' else 'es'} {self.target}! "
                                f"{d['scores'][0]}–{d['scores'][1]}.")
            return True
        return False

    # ------------------------------------------------------------- actions
    def playable(self, st: GameState, player: int) -> list[Card]:
        return [c for c in st.hand(player).cards if st.data["count"] + peg_value(c) <= 31]

    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        me = st.turn
        if st.phase == "hand_over":
            return [Action("next", "Next hand", hotkey="n", hint="n")]
        if st.phase == "discard":
            own = st.data["dealer"] == me
            return [Action("crib", f"Put {c} in {'your' if own else 'their'} crib", (c,), f"hand{me}", "crib")
                    for c in st.hand(me).cards]
        cards = self.playable(st, me)
        if not cards:
            return [Action("go", "Go (can't play)", hotkey="g", hint="g")]
        return [Action("play", f"Play {c}", (c,), f"hand{me}", "played",
                       hint=f"count {st.data['count'] + peg_value(c)}") for c in cards]

    def apply(self, st: GameState, a: Action) -> None:
        d = st.data
        me = st.turn
        who = st.current.name
        if a.kind == "next":
            self._deal(st)
            return
        if a.kind == "crib":
            card = a.cards[0]
            st.hand(me).remove(card)
            st.pile("crib").push(card, False)
            d["discarded"][me] += 1
            if d["discarded"][me] == 2:
                if sum(d["discarded"]) == 4:
                    self._cut(st)
                else:
                    st.say(f"{who} put{'' if who == 'You' else 's'} two cards in the crib.")
                    st.next_turn()
            return
        if a.kind == "go":
            d["go"][me] = True
            st.say(f"{who}: go.")
            other = 1 - me
            if d["go"][other] or not self.playable(st, other):
                if not d["go"][other] and not st.hand(other).cards:
                    pass
                self._end_round(st)
            else:
                st.turn = other
            return
        card = a.cards[0]
        st.hand(me).remove(card)
        st.pile("played").push(card, True)
        d["count"] += peg_value(card)
        d["sequence"].append(card)
        d["last"] = me
        pts, why = peg_points(d["sequence"], d["count"])
        st.say(f"{who} play{'' if who == 'You' else 's'} {card}: {d['count']}.")
        if self._peg(st, me, pts, ", ".join(why)):
            return
        if d["count"] == 31:
            self._reset_count(st, me, scored_31=True)
            return
        if not st.hand(0).cards and not st.hand(1).cards:
            if self._peg(st, me, 1, "last card"):
                return
            self._show(st)
            return
        other = 1 - me
        if self.playable(st, other) and not d["go"][other]:
            st.turn = other
        elif self.playable(st, me):
            st.turn = me                          # the other has said go (or can't): keep playing
            if not d["go"][other]:
                d["go"][other] = True
                st.say(f"{st.players[other].name}: go.")
        else:
            self._end_round(st)

    def _cut(self, st: GameState) -> None:
        d = st.data
        deck = st.pile("deck")
        cut = st.rng.randrange(len(deck))
        starter = deck.pop(cut)
        deck.push(starter, True)
        d["starter"] = starter
        for i in range(2):
            st.pile(f"kept{i}").extend(st.hand(i).cards, True)
        st.say(f"The starter is {starter}.")
        if starter.rank == Rank.JACK and self._peg(st, d["dealer"], 2, "his heels"):
            return
        st.phase = "peg"
        st.turn = 1 - d["dealer"]

    def _end_round(self, st: GameState) -> None:
        """Nobody can play: the last player to play pegs 1 for the go, and the count restarts."""
        d = st.data
        last = d["last"]
        if last is not None and d["count"] != 31:
            if self._peg(st, last, 1, "go"):
                return
        self._reset_count(st, last, scored_31=False)

    def _reset_count(self, st: GameState, last: int | None, scored_31: bool) -> None:
        d = st.data
        d["count"], d["sequence"], d["go"] = 0, [], [False, False]
        st.pile("played").set_faces(False)
        if not st.hand(0).cards and not st.hand(1).cards:
            self._show(st)
            return
        st.say("The count starts again.")
        nxt = 1 - last if last is not None else 1 - d["dealer"]
        if not st.hand(nxt).cards:
            nxt = 1 - nxt
        st.turn = nxt

    def _show(self, st: GameState) -> None:
        d = st.data
        starter = d["starter"]
        dealer = d["dealer"]
        pone = 1 - dealer
        st.pile("played").clear()
        st.pile("crib").set_faces(True)
        for who, cards, crib in ((pone, st.pile(f"kept{pone}").cards, False),
                                 (dealer, st.pile(f"kept{dealer}").cards, False),
                                 (dealer, st.pile("crib").cards, True)):
            pts, parts = score_hand(list(cards), starter, crib)
            label = "crib" if crib else "hand"
            name = st.players[who].name
            whose = "Your" if name == "You" else f"{name}'s"
            st.say(f"{whose} {label} {' '.join(str(c) for c in cards)} + {starter}: "
                   + (", ".join(parts) if parts else "nineteen (nothing)") + f" = {pts}.")
            if self._peg(st, who, pts, label):
                return
        st.phase = "hand_over"
        st.turn = next((i for i, p in enumerate(st.players) if p.is_human), pone)

    # ------------------------------------------------------------------ AI
    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase == "hand_over" or acts[0].kind == "go":
            return acts[0]
        me = st.turn
        d = st.data
        if st.phase == "discard":
            hand = st.hand(me).cards
            mine = d["dealer"] == me
            if len(hand) == 6:
                best = max(combinations(hand, 2), key=lambda out: self._keep_value(st, [c for c in hand if c not in out],
                                                                                     list(out), mine))
                d.setdefault("ai_out", {})[me] = best
            plan = d.get("ai_out", {}).get(me, ())
            return next((a for a in acts if a.cards[0] in plan), acts[0])

        def peg_choice(a: Action):
            c = a.cards[0]
            count = d["count"] + peg_value(c)
            pts, _ = peg_points(d["sequence"] + [c], count)
            danger = 1 if count in (5, 21) else 0
            return (pts, -danger, peg_value(c) if count < 15 else -peg_value(c))
        return max(acts, key=peg_choice)

    def _keep_value(self, st: GameState, keep: list[Card], out: list[Card], my_crib: bool) -> float:
        seen = set(st.hand(st.turn).cards)
        starters = [c for c in standard_deck() if c not in seen][::3]   # a sample keeps it quick
        total = sum(score_hand(keep, s)[0] for s in starters) / len(starters)
        crib_guess = 2.0 * sum(1 for c in out if c.rank == Rank.FIVE) + (1.5 if out[0].rank == out[1].rank else 0) \
            + (1.0 if sum(peg_value(c) for c in out) == 15 else 0)
        return total + (crib_guess if my_crib else -crib_guess)

    # ---------------------------------------------------------------- view
    def view(self, st: GameState, viewer: int) -> TableView:
        v = super().view(st, viewer)
        d = st.data
        for z in v.zones:
            if z.name == "played":
                z.note = str(d["count"])
                z.slots = 4
            elif z.name == "crib":
                dealer = st.players[d["dealer"]].name
                z.note = "yours" if dealer == "You" else f"{dealer}'s"
            elif z.name == "deck":
                z.title = "Starter" if d.get("starter") else "Deck"
        s = d["scores"]
        bar = []
        for i in range(2):
            filled = round(min(s[i], self.target) / self.target * 20)
            bar.append(f"[bold]{st.players[i].name}[/] {s[i]:>3} [#ffb36b]{'▰' * filled}[/][dim]{'▱' * (20 - filled)}[/]")
        v.status = bar + [f"[dim]Dealer[/] {st.players[d['dealer']].name} · [dim]to[/] {self.target}"]
        return v


__all__ = ["Cribbage", "score_hand", "peg_points", "peg_value"]
