"""Blackjack - a full rules object: shoe, betting, insurance, hit, stand,
double down, split (up to four hands), late surrender, configurable dealer
rule and payouts, and a basic-strategy AI."""
from __future__ import annotations

import random
from dataclasses import dataclass

from ..card import Pile, Rank, standard_deck
from ..evaluate import blackjack_total, blackjack_value, is_blackjack
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView, Zone

MAX_HANDS = 4


@dataclass
class BlackjackOptions:
    decks: int = 6
    penetration: float = 0.75      # reshuffle after this fraction of the shoe is dealt
    dealer_hits_soft_17: bool = False
    blackjack_pays: tuple[int, int] = (3, 2)
    min_bet: int = 5
    max_bet: int = 500
    start_chips: int = 500
    allow_surrender: bool = True
    double_after_split: bool = True


RULES = Rulebook(
    "Blackjack",
    "Beat the dealer by finishing closer to 21 without going over. You play only "
    "against the dealer, never against other players.",
    players="1 player vs. the dealer",
).section("Card values", """
    - Number cards (2–10) are worth their number.
    - Jack, Queen and King are worth 10.
    - An Ace is worth 11, or 1 if 11 would take the hand over 21.
    A hand with an Ace counted as 11 is called [bold]soft[/] (Ace+6 is "soft 17"): it cannot
    bust on the next card because the Ace can drop to 1. Otherwise the hand is [bold]hard[/].
""").section("A round", """
    1. [bold]Bet.[/] Choose your wager before any cards are dealt.
    2. [bold]Deal.[/] You get two cards face up. The dealer gets one face up and one face down (the [italic]hole card[/]).
    3. [bold]Insurance.[/] If the dealer shows an Ace you may take insurance (see below).
    4. [bold]Dealer peek.[/] If the dealer shows an Ace or a 10-value card they check for blackjack. If they have it the round ends immediately.
    5. [bold]Your turn.[/] Play each of your hands using the options below.
    6. [bold]Dealer's turn.[/] The dealer reveals the hole card and must draw until reaching 17 or more. (With "dealer hits soft 17" they also draw on soft 17.) The dealer has no choices.
    7. [bold]Settle.[/] Each of your hands is paid or collected.
""").section("Your options", """
    - [bold]Hit[/] — take another card. You may keep hitting until you stand or bust.
    - [bold]Stand[/] — keep your total and end this hand.
    - [bold]Double down[/] — on your first two cards only: double your bet, receive exactly one more card, then stand.
    - [bold]Split[/] — if your first two cards have the same value, separate them into two hands and place a second equal bet. Each hand gets a new second card and is played separately. You can split up to four hands. Split Aces receive one card each and cannot be hit; 21 on a split hand is not a blackjack.
    - [bold]Surrender[/] — on your first two cards (before splitting), give up half your bet and end the hand.
""").section("Payouts", """
    - [bold]Blackjack[/] (an Ace and a 10-value card as your first two cards) pays 3 to 2 — a 10 bet wins 15 — unless the dealer also has blackjack, which is a push.
    - [bold]Win[/] (dealer busts, or you are closer to 21) pays 1 to 1.
    - [bold]Push[/] (same total as the dealer) returns your bet.
    - [bold]Lose[/] (you bust, or the dealer is closer to 21) — the bet is taken. If you bust you lose even if the dealer busts afterwards; this is the house's edge.
    - [bold]Insurance[/] costs half your bet and pays 2 to 1 if the dealer has blackjack. It is a side bet on the hole card, and over time it loses money unless you are counting cards.
""").section("Strategy in brief", """
    - Stand on hard 17 or more. Stand on 13–16 when the dealer shows 2–6, otherwise hit.
    - Double 11 always, and 10 when the dealer shows 9 or less.
    - Always split Aces and 8s. Never split 10s or 5s.
    - Never take insurance.
    Press [bold]?[/] during play at any time to re-read these rules. Use [bold]Hint[/] in the table to ask the basic-strategy advisor.
""").section("The shoe", """
    Cards are dealt from a shoe of several shuffled decks. When about three quarters of the shoe has been dealt it is reshuffled before the next round.
""")
RULES.glossary.update({
    "Bust": "going over 21 — an immediate loss for that hand",
    "Push": "a tie; your bet is returned",
    "Natural": "another name for blackjack",
    "Hole card": "the dealer's face-down card",
    "Upcard": "the dealer's face-up card",
})


class Blackjack(CardGame):
    name = "Blackjack"
    key = "blackjack"
    rulebook = RULES
    min_players = max_players = default_players = 1
    ai_delay = 0.6

    def __init__(self, options: BlackjackOptions | None = None):
        self.opt = options or BlackjackOptions()

    # ------------------------------------------------------------------ setup
    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players[:1], rng=rng, phase="bet")
        st.players[0].chips = self.opt.start_chips
        st.add_pile(Pile("shoe", layout="none", default_face=False))
        st.add_pile(Pile("dealer", layout="row", area="top", label="Dealer"))
        for i in range(MAX_HANDS):
            st.add_pile(Pile(f"hand{i}", layout="row", area="bottom", owner=0, label=f"Hand {i + 1}"))
        st.add_pile(Pile("discard", layout="none", default_face=False))
        self._reshuffle(st)
        st.data.update(hands=[], active=0, last_bet=self.opt.min_bet * 2, insurance=0,
                       results=[], net=0, hands_played=0)
        st.say("Place your bet.")
        return st

    def _reshuffle(self, st: GameState) -> None:
        shoe = st.pile("shoe")
        shoe.clear()
        st.pile("discard").clear()
        shoe.extend(standard_deck(self.opt.decks), False)
        shoe.shuffle(st.rng)
        st.data["cut"] = int(len(shoe) * (1 - self.opt.penetration))
        st.say("The shoe is shuffled.")

    def _deal(self, st: GameState, pile: str, face_up: bool = True) -> None:
        shoe = st.pile("shoe")
        if not shoe.cards:
            self._reshuffle(st)
        shoe.draw_to(st.pile(pile), 1, face_up)

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def hands(st: GameState) -> list[dict]:
        return st.data["hands"]

    @staticmethod
    def total(st: GameState, pile: str) -> tuple[int, bool]:
        p = st.pile(pile)
        return blackjack_total([c for c, f in zip(p.cards, p.face_up) if f])

    def _active(self, st: GameState) -> dict | None:
        hs = self.hands(st)
        i = st.data["active"]
        return hs[i] if 0 <= i < len(hs) else None

    # ---------------------------------------------------------------- actions
    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        chips = st.players[0].chips
        o = self.opt
        if st.phase == "bet":
            acts = []
            last = st.data["last_bet"]
            if o.min_bet <= last <= min(chips, o.max_bet):
                acts.append(Action("bet", f"Bet {last} (same as last)", value=last, hotkey="r"))
            for amt in (5, 10, 25, 50, 100, 250):
                if o.min_bet <= amt <= min(chips, o.max_bet) and amt != last:
                    acts.append(Action("bet", f"Bet {amt}", value=amt))
            if chips >= o.min_bet and min(chips, o.max_bet) not in (5, 10, 25, 50, 100, 250, last):
                acts.append(Action("bet", f"Bet {min(chips, o.max_bet)} (max)", value=min(chips, o.max_bet)))
            acts.append(Action("leave", "Leave the table", hotkey="q"))
            return acts
        if st.phase == "insurance":
            h = self.hands(st)[0]
            cost = h["bet"] // 2
            acts = [Action("insurance", "No insurance", value=False, hotkey="n")]
            if cost and chips >= cost:
                acts.insert(0, Action("insurance", f"Take insurance ({cost})", value=True, hotkey="i"))
            return acts
        if st.phase == "play":
            h = self._active(st)
            assert h is not None
            pile = st.pile(h["pile"])
            total, _ = self.total(st, h["pile"])
            acts = [Action("hit", "Hit", hotkey="h", hint="h"), Action("stand", "Stand", hotkey="s", hint="s")]
            first_two = len(pile) == 2
            if first_two and chips >= h["bet"] and (not h["split"] or o.double_after_split):
                acts.append(Action("double", f"Double down (+{h['bet']})", hotkey="d", hint="d"))
            if (first_two and len(self.hands(st)) < MAX_HANDS and chips >= h["bet"]
                    and blackjack_value(pile.cards[0]) == blackjack_value(pile.cards[1])):
                acts.append(Action("split", f"Split (+{h['bet']})", hotkey="p", hint="p"))
            if o.allow_surrender and first_two and len(self.hands(st)) == 1:
                acts.append(Action("surrender", "Surrender (lose half)", hotkey="u", hint="u"))
            acts.append(Action("hint", "Hint: ask the advisor", hotkey="a", hint="a"))
            return acts
        if st.phase == "result":
            if chips < o.min_bet:
                return [Action("leave", "Leave the table (out of chips)")]
            return [Action("next", "Next hand", hotkey="n"), Action("leave", "Leave the table", hotkey="q")]
        return []

    def apply(self, st: GameState, a: Action) -> None:
        getattr(self, f"_do_{a.kind}")(st, a)

    # -- phase: bet
    def _do_bet(self, st: GameState, a: Action) -> None:
        p = st.players[0]
        bet = int(a.value)
        p.chips -= bet
        st.data["last_bet"] = bet
        # clear the table
        for pile in ["dealer"] + [f"hand{i}" for i in range(MAX_HANDS)]:
            st.pile("discard").extend(st.pile(pile).clear(), False)
        if len(st.pile("shoe")) < st.data["cut"]:
            self._reshuffle(st)
        st.data.update(hands=[dict(pile="hand0", bet=bet, done=False, split=False, doubled=False,
                                   result=None, surrendered=False)],
                       active=0, insurance=0, results=[], net=-bet)
        st.data["hands_played"] += 1
        self._deal(st, "hand0")
        self._deal(st, "dealer")
        self._deal(st, "hand0")
        self._deal(st, "dealer", face_up=False)
        up = st.pile("dealer").cards[0]
        st.say(f"You bet {bet}. Dealer shows {up}.")
        if up.rank == Rank.ACE:
            st.phase = "insurance"
            st.say("Dealer shows an Ace — insurance?")
        else:
            self._after_insurance(st)

    def _do_leave(self, st: GameState, a: Action) -> None:
        p = st.players[0]
        diff = p.chips - self.opt.start_chips
        st.finish([0] if diff > 0 else [],
                  f"You leave with {p.chips} chips ({'+' if diff >= 0 else ''}{diff}).")

    # -- phase: insurance
    def _do_insurance(self, st: GameState, a: Action) -> None:
        if a.value:
            cost = self.hands(st)[0]["bet"] // 2
            st.players[0].chips -= cost
            st.data["insurance"] = cost
            st.data["net"] -= cost
            st.say(f"Insurance taken for {cost}.")
        self._after_insurance(st)

    def _after_insurance(self, st: GameState) -> None:
        dealer = st.pile("dealer")
        up = dealer.cards[0]
        dealer_bj = is_blackjack(dealer.cards)
        if blackjack_value(up) >= 10 and dealer_bj:
            dealer.set_faces(True)
            st.say("Dealer checks the hole card… Blackjack!")
            self._settle(st)
            return
        if st.data["insurance"]:
            st.say("Dealer does not have blackjack — insurance lost.")
        if is_blackjack(st.pile("hand0").cards):
            st.say("Blackjack!")
            self.hands(st)[0]["done"] = True
            self._finish_player(st)
            return
        st.phase = "play"
        self._announce(st)

    def _announce(self, st: GameState) -> None:
        h = self._active(st)
        if h:
            t, soft = self.total(st, h["pile"])
            n = len(self.hands(st))
            which = f"Hand {st.data['active'] + 1}: " if n > 1 else ""
            st.message = f"{which}{'soft ' if soft else ''}{t}. Hit or stand?"

    # -- phase: play
    def _do_hit(self, st: GameState, a: Action) -> None:
        h = self._active(st)
        self._deal(st, h["pile"])
        t, _ = self.total(st, h["pile"])
        card = st.pile(h["pile"]).top
        if t > 21:
            st.say(f"You draw {card} — {t}, bust.")
            h["done"] = True
            self._advance(st)
        elif t == 21:
            st.say(f"You draw {card} — 21!")
            h["done"] = True
            self._advance(st)
        else:
            st.say(f"You draw {card}.")
            self._announce(st)

    def _do_stand(self, st: GameState, a: Action) -> None:
        h = self._active(st)
        t, _ = self.total(st, h["pile"])
        st.say(f"You stand on {t}.")
        h["done"] = True
        self._advance(st)

    def _do_double(self, st: GameState, a: Action) -> None:
        h = self._active(st)
        st.players[0].chips -= h["bet"]
        st.data["net"] -= h["bet"]
        h["bet"] *= 2
        h["doubled"] = True
        self._deal(st, h["pile"])
        t, _ = self.total(st, h["pile"])
        st.say(f"Double down: {st.pile(h['pile']).top} for {t}{' — bust' if t > 21 else ''}.")
        h["done"] = True
        self._advance(st)

    def _do_split(self, st: GameState, a: Action) -> None:
        hs = self.hands(st)
        h = self._active(st)
        new_pile = f"hand{len(hs)}"
        st.players[0].chips -= h["bet"]
        st.data["net"] -= h["bet"]
        src = st.pile(h["pile"])
        moved = src.pop()
        st.pile(new_pile).push(moved, True)
        nh = dict(pile=new_pile, bet=h["bet"], done=False, split=True, doubled=False, result=None, surrendered=False)
        h["split"] = True
        hs.insert(st.data["active"] + 1, nh)
        aces = moved.rank == Rank.ACE
        self._deal(st, h["pile"])
        self._deal(st, new_pile)
        st.say(f"Split {moved.rank.label}s.")
        if aces:
            h["done"] = nh["done"] = True
            st.say("Split Aces get one card each.")
            self._advance(st)
            return
        if self.total(st, h["pile"])[0] == 21:
            h["done"] = True
            self._advance(st)
        else:
            self._announce(st)

    def _do_surrender(self, st: GameState, a: Action) -> None:
        h = self._active(st)
        h["surrendered"] = h["done"] = True
        st.say("You surrender half your bet.")
        self._advance(st)

    def _do_hint(self, st: GameState, a: Action) -> None:
        best = self.advice(st)
        st.message = f"Advisor: {best.label.split(' (')[0].lower()}."
        st.log.append(st.message)

    def _advance(self, st: GameState) -> None:
        hs = self.hands(st)
        for i, h in enumerate(hs):
            if not h["done"]:
                st.data["active"] = i
                if self.total(st, h["pile"])[0] == 21:  # e.g. split hand that drew to 21
                    h["done"] = True
                    continue
                self._announce(st)
                return
        self._finish_player(st)

    def _finish_player(self, st: GameState) -> None:
        st.data["active"] = -1
        dealer = st.pile("dealer")
        dealer.set_faces(True)
        live = [h for h in self.hands(st) if not h["surrendered"] and self.total(st, h["pile"])[0] <= 21
                and not (len(self.hands(st)) == 1 and is_blackjack(st.pile(h["pile"]).cards))]
        st.say(f"Dealer reveals {dealer.cards[1]}: {self.total(st, 'dealer')[0]}.")
        if live:
            while True:
                t, soft = self.total(st, "dealer")
                if t < 17 or (t == 17 and soft and self.opt.dealer_hits_soft_17):
                    self._deal(st, "dealer")
                    st.say(f"Dealer draws {dealer.top}: {self.total(st, 'dealer')[0]}.")
                else:
                    break
        self._settle(st)

    def _settle(self, st: GameState) -> None:
        p = st.players[0]
        dealer = st.pile("dealer")
        dealer.set_faces(True)
        dt, _ = blackjack_total(dealer.cards)
        dealer_bj = is_blackjack(dealer.cards)
        num, den = self.opt.blackjack_pays
        results = []
        if st.data["insurance"] and dealer_bj:
            win = st.data["insurance"] * 3
            p.chips += win
            st.data["net"] += win
            st.say(f"Insurance pays {st.data['insurance'] * 2}.")
        for h in self.hands(st):
            cards = st.pile(h["pile"]).cards
            t, _ = blackjack_total(cards)
            bet = h["bet"]
            natural = is_blackjack(cards) and not h["split"]
            if h["surrendered"]:
                pay, res = bet // 2, "surrender"
            elif t > 21:
                pay, res = 0, "bust"
            elif dealer_bj:
                pay, res = (bet, "push") if natural else (0, "lose")
            elif natural:
                pay, res = bet + bet * num // den, "blackjack"
            elif dt > 21 or t > dt:
                pay, res = bet * 2, "win"
            elif t == dt:
                pay, res = bet, "push"
            else:
                pay, res = 0, "lose"
            p.chips += pay
            st.data["net"] += pay
            h["result"] = res
            results.append(res)
        st.data["results"] = results
        net = st.data["net"]
        words = {"blackjack": "Blackjack pays!", "win": "You win!", "push": "Push.", "lose": "Dealer wins.",
                 "bust": "Bust.", "surrender": "Surrendered."}
        summary = " / ".join(words[r] for r in results)
        st.say(f"{summary}  ({'+' if net >= 0 else ''}{net})")
        st.phase = "result"

    def _do_next(self, st: GameState, a: Action) -> None:
        st.phase = "bet"
        st.round += 1
        st.message = "Place your bet."

    # ---------------------------------------------------------------- strategy
    def advice(self, st: GameState) -> Action:
        """Basic strategy for the active hand (multi-deck, dealer stands on soft 17)."""
        acts = {a.kind: a for a in self.actions(st)}
        h = self._active(st)
        pile = st.pile(h["pile"])
        up = blackjack_value(st.pile("dealer").cards[0])
        t, soft = blackjack_total(pile.cards)
        can_double = "double" in acts

        def dbl_or(kind: str) -> Action:
            return acts["double"] if can_double else acts[kind]

        if "split" in acts:
            v = blackjack_value(pile.cards[0])
            if v in (11, 8):
                return acts["split"]
            if v == 9 and up not in (7, 10, 11):
                return acts["split"]
            if v in (2, 3, 7) and up <= 7:
                return acts["split"]
            if v == 6 and up <= 6:
                return acts["split"]
            if v == 4 and up in (5, 6):
                return acts["split"]
        if "surrender" in acts and not soft and ((t == 16 and up >= 9) or (t == 15 and up == 10)):
            return acts["surrender"]
        if soft:
            if t >= 19:
                return acts["stand"]
            if t == 18:
                if 3 <= up <= 6:
                    return dbl_or("stand")
                return acts["stand"] if up <= 8 else acts["hit"]
            if (t == 17 and 3 <= up <= 6) or (t in (15, 16) and 4 <= up <= 6) or (t in (13, 14) and up in (5, 6)):
                return dbl_or("hit")
            return acts["hit"]
        if t >= 17:
            return acts["stand"]
        if 13 <= t <= 16:
            return acts["stand"] if up <= 6 else acts["hit"]
        if t == 12:
            return acts["stand"] if 4 <= up <= 6 else acts["hit"]
        if t == 11:
            return dbl_or("hit")
        if t == 10:
            return dbl_or("hit") if up <= 9 else acts["hit"]
        if t == 9:
            return dbl_or("hit") if 3 <= up <= 6 else acts["hit"]
        return acts["hit"]

    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase == "play":
            return self.advice(st)
        if st.phase == "insurance":
            return next(a for a in acts if a.value is False)
        if st.phase == "bet":
            if st.data["hands_played"] >= 50:
                return next(a for a in acts if a.kind == "leave")
            bets = [a for a in acts if a.kind == "bet"]
            return min(bets, key=lambda a: a.value) if bets else acts[-1]
        if st.phase == "result":
            return acts[0]
        return acts[0]

    # -------------------------------------------------------------------- view
    def view(self, st: GameState, viewer: int) -> TableView:
        zones = []
        d = st.pile("dealer")
        if d.cards:
            t, soft = self.total(st, "dealer")
            hidden = not all(d.face_up)
            note = f"showing {t}" if hidden else f"{'soft ' if soft else ''}{t}" + (" · bust" if t > 21 else "")
        else:
            note = ""
        zones.append(Zone("dealer", "Dealer", d.visible(viewer), "row", "top", note=note))
        active = st.data.get("active", -1)
        for i, h in enumerate(self.hands(st)):
            pile = st.pile(h["pile"])
            t, soft = self.total(st, h["pile"])
            bits = [f"{'soft ' if soft and t <= 21 else ''}{t}", f"bet {h['bet']}"]
            if h["doubled"]:
                bits.append("doubled")
            if h["result"]:
                bits.append(h["result"].upper())
            elif t > 21:
                bits.append("BUST")
            title = "Your hand" if len(self.hands(st)) == 1 else f"Hand {i + 1}"
            zones.append(Zone(h["pile"], title, pile.visible(viewer), "row", "bottom", note=" · ".join(bits),
                              active=(i == active and st.phase == "play"), order=i))
        p = st.players[0]
        o = self.opt
        status = [
            f"[bold]Chips[/]  [gold]{p.chips}[/]",
            f"[dim]Shoe[/]   {len(st.pile('shoe'))} cards · {o.decks} decks",
            f"[dim]Rules[/]  BJ pays {o.blackjack_pays[0]}:{o.blackjack_pays[1]} · "
            f"dealer {'hits' if o.dealer_hits_soft_17 else 'stands on'} soft 17",
            f"[dim]Bets[/]   {o.min_bet}–{o.max_bet}",
        ]
        if st.data.get("insurance"):
            status.append(f"[dim]Insurance[/] {st.data['insurance']}")
        return TableView("Blackjack", zones, status)
