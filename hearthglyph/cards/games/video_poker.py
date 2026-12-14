"""Jacks or Better video poker (9/6 full-pay)."""
from __future__ import annotations

import random
from collections import Counter

from ..card import Pile, Rank, standard_deck
from ..evaluate import JACKS_OR_BETTER, jacks_or_better_payout, rank5, STRAIGHT
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView, Zone

RULES = Rulebook(
    "Jacks or Better",
    "Single-player draw poker against a pay table. You are dealt five cards, choose which "
    "to keep, replace the rest once, and are paid according to the final hand.",
    players="1",
).section("How to play", """
    1. [bold]Bet[/] 1 to 5 credits.
    2. Five cards are dealt face up.
    3. [bold]Hold[/] any cards you want to keep (press 1–5 to toggle each card).
    4. [bold]Draw[/] — every card you did not hold is replaced from the same deck.
    5. The final hand is paid from the table below. Each hand is dealt from a freshly shuffled 52-card deck.
""").section("Pay table (per credit bet)", """
    - Royal Flush (A K Q J 10 of one suit) — 250 (800 at max bet of 5 credits)
    - Straight Flush (five in sequence, one suit) — 50
    - Four of a Kind — 25
    - Full House (three of a kind + a pair) — 9
    - Flush (five of one suit) — 6
    - Straight (five in sequence; A can be high or low) — 4
    - Three of a Kind — 3
    - Two Pair — 2
    - Jacks or Better (a pair of Jacks, Queens, Kings or Aces) — 1, which only returns your bet
    A pair of 10s or lower pays nothing.
""").section("Strategy in brief", """
    - Always bet 5 credits: the royal flush bonus is what makes this a near-break-even game (99.5% return with perfect play).
    - Keep any paying hand, except break up a made flush or straight only for 4 to a royal flush.
    - With nothing, keep 4 to a flush, then high pairs, 4 to an open straight, low pairs, then high cards (J or better).
    - Never keep a "kicker" next to a pair.
""")


class JacksOrBetter(CardGame):
    name = "Video Poker"
    key = "video_poker"
    rulebook = RULES
    min_players = max_players = default_players = 1
    ai_delay = 0.4

    def __init__(self, credits: int = 100):
        self.credits = credits

    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players[:1], rng=rng, phase="bet")
        st.players[0].chips = self.credits
        st.add_pile(Pile("deck", layout="none", default_face=False))
        st.add_pile(Pile("hand", layout="row", area="bottom", owner=0, label="Hand"))
        st.data.update(held=set(), bet=5, last=None, won=0, hands=0)
        st.say("Bet 1–5 credits to deal.")
        return st

    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        credits = st.players[0].chips
        if st.phase == "bet":
            acts = [Action("deal", f"Deal — bet {n}" + (" (max)" if n == 5 else ""), value=n, hotkey=str(n))
                    for n in range(5, 0, -1) if n <= credits]
            return acts + [Action("cash", "Cash out", hotkey="q")]
        if st.phase == "hold":
            hand = st.pile("hand").cards
            acts = [Action("draw", "Draw", hotkey="d", hint="d")]
            for i, c in enumerate(hand):
                held = i in st.data["held"]
                acts.append(Action("hold", f"{'Release' if held else 'Hold'} {i + 1}: {c}", cards=(c,),
                                   value=i, hotkey=str(i + 1), hint=str(i + 1)))
            return acts
        if st.phase == "result":
            bet = min(st.data["bet"], credits)
            if credits <= 0:
                return [Action("cash", "Out of credits — leave")]
            return [Action("deal", f"Deal again — bet {bet}", value=bet, hotkey="enter"),
                    Action("rebet", "Change bet", hotkey="b"), Action("cash", "Cash out", hotkey="q")]
        return []

    def apply(self, st: GameState, a: Action) -> None:
        p = st.players[0]
        if a.kind == "deal":
            bet = int(a.value)
            p.chips -= bet
            st.data.update(bet=bet, held=set(), last=None, won=0)
            st.data["hands"] += 1
            deck, hand = st.pile("deck"), st.pile("hand")
            deck.clear()
            hand.clear()
            deck.extend(standard_deck(), False)
            deck.shuffle(st.rng)
            deck.draw_to(hand, 5, True)
            st.phase = "hold"
            st.say(f"Bet {bet}. Choose cards to hold, then draw.")
        elif a.kind == "hold":
            held = st.data["held"]
            held.symmetric_difference_update({a.value})
            st.message = f"Holding {len(held)} card{'s' if len(held) != 1 else ''}."
        elif a.kind == "draw":
            hand, deck = st.pile("hand"), st.pile("deck")
            for i in range(5):
                if i not in st.data["held"]:
                    hand.cards[i] = deck.pop()
            name, pay = jacks_or_better_payout(hand.cards, st.data["bet"])
            p.chips += pay
            st.data.update(last=name, won=pay)
            st.say(f"{name} — wins {pay}!" if name else f"{rank5(hand.cards).name} — no win.")
            st.phase = "result"
        elif a.kind == "rebet":
            st.phase = "bet"
            st.message = "Choose a new bet."
        elif a.kind == "cash":
            diff = p.chips - self.credits
            st.finish([0] if diff > 0 else [], f"You cash out {p.chips} credits ({'+' if diff >= 0 else ''}{diff}).")

    # simplified expert holding strategy
    def best_hold(self, cards) -> set[int]:
        r = rank5(cards)
        values = [c.rank.high for c in cards]
        counts = Counter(values)
        suits = Counter(c.suit for c in cards)
        royal = {10, 11, 12, 13, 14}
        for s, n in suits.items():
            idx = {i for i, c in enumerate(cards) if c.suit == s and c.rank.high in royal}
            if len(idx) == 4 and r.category < 8:
                return idx
        if r.category >= STRAIGHT:
            return set(range(5))
        if r.category in (2, 3):  # two pair, trips, quads: hold the sets only
            return {i for i, v in enumerate(values) if counts[v] >= 2}
        for s, n in suits.items():
            if n == 4:
                return {i for i, c in enumerate(cards) if c.suit == s}
        if r.category == 1:
            return {i for i, v in enumerate(values) if counts[v] == 2}
        for lo in range(2, 11):
            seq = set(range(lo, lo + 5))
            have = [i for i, v in enumerate(values) if v in seq]
            if len({values[i] for i in have}) == 4 and lo + 4 != 14:
                seen, keep = set(), set()
                for i in have:
                    if values[i] not in seen:
                        seen.add(values[i])
                        keep.add(i)
                return keep
        high = [i for i, v in enumerate(values) if v >= 11]
        return set(sorted(high, key=lambda i: values[i])[:2])

    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase == "hold":
            want = self.best_hold(st.pile("hand").cards)
            for a in acts:
                if a.kind == "hold" and ((a.value in want) != (a.value in st.data["held"])):
                    return a
            return acts[0]
        if st.phase == "result" and st.data["hands"] >= 40:
            return acts[-1]
        return acts[0]

    def view(self, st: GameState, viewer: int) -> TableView:
        hand = st.pile("hand")
        marks = {i: "HELD" for i in st.data["held"]} if st.phase == "hold" else {}
        note = ""
        if st.phase == "result":
            note = st.data["last"] or "no win"
        zones = [Zone("hand", "Hand", hand.visible(viewer), "row", "bottom", marks=marks, note=note,
                      active=st.phase == "hold")]
        bet = st.data["bet"]
        status = [f"[bold]Credits[/] [gold]{st.players[0].chips}[/]   [dim]bet[/] {bet}", ""]
        for name, per in JACKS_OR_BETTER.items():
            pay = 800 * bet if name == "Royal Flush" and bet == 5 else per * bet
            won = st.phase == "result" and st.data["last"] == name
            line = f"{name:<16}{pay:>5}"
            status.append(f"[bold gold]{line}  ◀[/]" if won else f"[dim]{line}[/]")
        return TableView("Jacks or Better", zones, status)


_ = Rank  # re-export convenience
