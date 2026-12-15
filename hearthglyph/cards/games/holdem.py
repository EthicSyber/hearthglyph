"""No-limit Texas Hold'em: blinds that rise, side pots, and a simulating AI."""
from __future__ import annotations

import random
from dataclasses import dataclass

from ..card import Card, Pile, standard_deck
from ..evaluate import best_hand
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView, Zone

STREETS = ["preflop", "flop", "turn", "river"]
BLINDS = [(10, 20), (15, 30), (25, 50), (50, 100), (75, 150), (100, 200), (150, 300), (250, 500), (500, 1000)]

RULES = Rulebook(
    "Texas Hold'em",
    "No-limit Hold'em against computer players. Make the best five-card hand from your two "
    "private cards and five shared cards — or make everyone else fold.",
    players="2–6 (you plus 1–5 computer players), tournament style: last player with chips wins",
).section("A hand", """
    1. [bold]Blinds.[/] The two players left of the dealer button post the small and big blind (forced bets).
    2. [bold]Hole cards.[/] Everyone gets two private cards.
    3. [bold]Pre-flop betting[/], starting left of the big blind.
    4. [bold]The flop:[/] three shared cards, then a betting round.
    5. [bold]The turn:[/] a fourth shared card, then betting.
    6. [bold]The river:[/] a fifth shared card, then a final round of betting.
    7. [bold]Showdown:[/] remaining players reveal; the best five-card hand from their seven cards wins.
""").section("Betting", """
    On your turn you can:
    - [bold]Fold[/] — give up the hand.
    - [bold]Check[/] — pass, if nobody has bet this round.
    - [bold]Call[/] — match the current bet.
    - [bold]Bet / Raise[/] — put in more. A raise must be at least the size of the previous bet or raise.
      In no-limit you can bet any amount up to everything you have.
    - [bold]All-in[/] — bet everything. You can't be forced out of a pot: if you can't cover a bet,
      you play for the part you can match.
    A round ends when everyone still in has either matched the biggest bet or is all-in.
""").section("Side pots", """
    When a player is all-in for less than others, the chips they can win are capped. Extra chips bet
    by the others go into a [bold]side pot[/] that only those players can win. Each pot is awarded
    to the best hand among the players eligible for it. Ties split the pot.
""").section("Hand rankings (best first)", """
    - Royal flush — A K Q J 10, one suit
    - Straight flush — five in sequence, one suit
    - Four of a kind
    - Full house — three of a kind plus a pair
    - Flush — five of one suit
    - Straight — five in sequence (A can be high or low)
    - Three of a kind
    - Two pair
    - One pair
    - High card
""").section("Tournament", """
    Everyone starts with 1,000 chips. The blinds rise every 8 hands. Players who run out of chips
    are eliminated; the last player standing wins. You can leave between hands.
""").section("Strategy in brief", """
    - Position matters: acting last (on the button) is a big advantage.
    - Play fewer, stronger starting hands: pairs, two high cards, suited aces.
    - Compare the price of a call with your chance of winning (pot odds).
    - The computer players estimate their chances by simulating many run-outs, and some are braver than others.
""")


@dataclass
class Seat:
    bet: int = 0          # put in on this street
    committed: int = 0    # put in this hand
    folded: bool = False
    allin: bool = False
    acted: bool = False
    out: bool = False     # eliminated from the tournament


class TexasHoldem(CardGame):
    name = "Texas Hold'em"
    key = "holdem"
    rulebook = RULES
    min_players, max_players, default_players = 2, 6, 4
    ai_delay = 0.8

    def __init__(self, chips: int = 1000, hands_per_level: int = 8, sims: int = 90):
        self.chips = chips
        self.hands_per_level = hands_per_level
        self.sims = sims

    # ---------------------------------------------------------------- setup
    def setup(self, players: list[Player], rng: random.Random) -> GameState:
        st = GameState(players=players, rng=rng, phase="betting")
        for i, p in enumerate(players):
            p.chips = self.chips
            st.add_pile(Pile(f"hand{i}", layout="row", area="auto", owner=i, private=True, label=p.name))
        st.add_pile(Pile("board", layout="row", area="middle", label="Board"))
        st.add_pile(Pile("deck", layout="none", default_face=False))
        st.data.update(button=rng.randrange(len(players)), hand_no=0, seats=[Seat() for _ in players],
                       style={i: rng.uniform(0.75, 1.35) for i in range(len(players))})
        self._new_hand(st)
        return st

    @staticmethod
    def seats(st: GameState) -> list[Seat]:
        return st.data["seats"]

    def blinds(self, st: GameState) -> tuple[int, int]:
        lvl = min(len(BLINDS) - 1, (st.data["hand_no"] - 1) // self.hands_per_level)
        return BLINDS[lvl]

    def _alive(self, st: GameState) -> list[int]:
        return [i for i, s in enumerate(self.seats(st)) if not s.out]

    def _next(self, st: GameState, i: int, pred) -> int:
        n = len(st.players)
        for k in range(1, n + 1):
            j = (i + k) % n
            if pred(j):
                return j
        return i

    def _new_hand(self, st: GameState) -> None:
        d = st.data
        seats = self.seats(st)
        for i, s in enumerate(seats):
            if st.players[i].chips <= 0:
                s.out = True
        alive = self._alive(st)
        d["hand_no"] += 1
        d["button"] = self._next(st, d["button"], lambda j: not seats[j].out)
        for i, s in enumerate(seats):
            out = s.out
            seats[i] = Seat(out=out, folded=out)
            st.pile(f"hand{i}").clear()
        st.pile("board").clear()
        deck = st.pile("deck")
        deck.clear()
        deck.extend(standard_deck(), False)
        deck.shuffle(st.rng)
        for _ in range(2):
            for i in alive:
                deck.draw_to(st.pile(f"hand{i}"), 1, True)
        sb, bb = self.blinds(st)
        heads_up = len(alive) == 2
        sb_seat = d["button"] if heads_up else self._next(st, d["button"], lambda j: not seats[j].out)
        bb_seat = self._next(st, sb_seat, lambda j: not seats[j].out)
        self._put(st, sb_seat, min(sb, st.players[sb_seat].chips))
        self._put(st, bb_seat, min(bb, st.players[bb_seat].chips))
        d.update(street="preflop", current=bb, min_raise=bb, sb_seat=sb_seat, bb_seat=bb_seat,
                 winners_text="", showdown=False, best={})
        st.phase = "betting"
        st.turn = self._next(st, bb_seat, lambda j: self._can_act(st, j))
        st.say(f"Hand {d['hand_no']} — blinds {sb}/{bb}. {st.players[d['button']].name} {'have' if st.players[d['button']].name == 'You' else 'has'} the button.")
        self._maybe_advance(st)

    def _can_act(self, st: GameState, i: int) -> bool:
        s = self.seats(st)[i]
        return not (s.out or s.folded or s.allin)

    def _put(self, st: GameState, i: int, amount: int) -> None:
        s = self.seats(st)[i]
        p = st.players[i]
        amount = min(amount, p.chips)
        p.chips -= amount
        s.bet += amount
        s.committed += amount
        if p.chips == 0:
            s.allin = True

    def pot(self, st: GameState) -> int:
        return sum(s.committed for s in self.seats(st))

    # -------------------------------------------------------------- actions
    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        if st.phase == "hand_over":
            me = st.players[st.turn]
            acts = [Action("next", "Next hand", hotkey="n")]
            if me.is_human:
                acts.append(Action("leave", "Leave the table", hotkey="q"))
            return acts
        i = st.turn
        s = self.seats(st)[i]
        p = st.players[i]
        d = st.data
        to_call = d["current"] - s.bet
        acts = []
        if to_call > 0:
            acts.append(Action("fold", "Fold", hotkey="f", hint="f"))
            acts.append(Action("call", f"Call {min(to_call, p.chips)}" + (" (all-in)" if to_call >= p.chips else ""),
                               value=min(to_call, p.chips), hotkey="c", hint="c"))
        else:
            acts.append(Action("check", "Check", hotkey="c", hint="c"))
        if p.chips > to_call:
            max_to = s.bet + p.chips
            min_to = min(max_to, d["current"] + d["min_raise"])
            pot_after_call = self.pot(st) + to_call
            sizes = {min_to, d["current"] + pot_after_call // 2, d["current"] + pot_after_call}
            verb = "Raise to" if d["current"] > 0 else "Bet"
            for t in sorted(x for x in sizes if min_to <= x < max_to):
                tag = " (min)" if t == min_to else (" (½ pot)" if t == d["current"] + pot_after_call // 2 else " (pot)")
                acts.append(Action("raise", f"{verb} {t}{tag}", value=t, hint="r" if t == min_to else ""))
            acts.append(Action("raise", f"All-in ({max_to})", value=max_to, hotkey="a", hint="a"))
        return acts

    def apply(self, st: GameState, a: Action) -> None:
        d = st.data
        i = st.turn
        s = self.seats(st)[i]
        p = st.players[i]
        name = p.name
        you = name == "You"
        if a.kind == "next":
            self._start_next(st)
            return
        if a.kind == "leave":
            st.finish([0] if p.chips > self.chips else [], f"You leave with {p.chips} chips.")
            return
        if a.kind == "fold":
            s.folded = True
            st.say(f"{name} fold{'' if you else 's'}.")
        elif a.kind == "check":
            st.say(f"{name} check{'' if you else 's'}.")
        elif a.kind == "call":
            self._put(st, i, a.value)
            st.say(f"{name} call{'' if you else 's'} {a.value}" + (" — all-in!" if s.allin else "."))
        elif a.kind == "raise":
            target = a.value
            raise_by = target - d["current"]
            self._put(st, i, target - s.bet)
            if s.bet > d["current"]:
                if raise_by >= d["min_raise"]:
                    d["min_raise"] = raise_by
                d["current"] = s.bet
                for j, other in enumerate(self.seats(st)):
                    if j != i:
                        other.acted = False
            verb = "go" if you else "goes"
            st.say(f"{name} {verb} all-in for {s.bet}!" if s.allin else
                   f"{name} {'bet' if d['current'] == s.bet and raise_by == s.bet else 'raise'}"
                   f"{'' if you else 's'} to {s.bet}.")
        s.acted = True
        self._maybe_advance(st)

    def _maybe_advance(self, st: GameState) -> None:
        d = st.data
        seats = self.seats(st)
        live = [i for i, s in enumerate(seats) if not s.folded and not s.out]
        if len(live) == 1:
            self._award_uncontested(st, live[0])
            return
        need = [i for i in live if self._can_act(st, i) and (not seats[i].acted or seats[i].bet < d["current"])]
        if need:
            if st.turn not in need or seats[st.turn].acted:
                st.turn = self._next(st, st.turn, lambda j: j in need)
            return
        # street over
        can_act = [i for i in live if self._can_act(st, i)]
        if d["street"] == "river" or len(can_act) <= 1:
            self._run_out(st)
            self._showdown(st)
            return
        self._deal_street(st)
        if len([i for i in live if self._can_act(st, i)]) <= 1:
            self._maybe_advance(st)
            return
        st.turn = self._next(st, d["button"], lambda j: self._can_act(st, j))

    def _deal_street(self, st: GameState) -> None:
        d = st.data
        d["street"] = STREETS[STREETS.index(d["street"]) + 1]
        n = 3 if d["street"] == "flop" else 1
        st.pile("deck").draw_to(st.pile("board"), n, True)
        for s in self.seats(st):
            s.bet, s.acted = 0, False
        d["current"], d["min_raise"] = 0, self.blinds(st)[1]
        st.say(f"{d['street'].capitalize()}: {' '.join(str(c) for c in st.pile('board').cards)}")

    def _run_out(self, st: GameState) -> None:
        while len(st.pile("board")) < 5:
            self._deal_street(st)

    def _award_uncontested(self, st: GameState, w: int) -> None:
        pot = self.pot(st)
        st.players[w].chips += pot
        st.data["winners_text"] = f"{st.players[w].name} win{'' if st.players[w].name == 'You' else 's'} {pot}"
        st.say(st.data["winners_text"] + " uncontested.")
        self._end_hand(st)

    def _showdown(self, st: GameState) -> None:
        d = st.data
        seats = self.seats(st)
        board = st.pile("board").cards
        live = [i for i, s in enumerate(seats) if not s.folded and not s.out]
        ranks = {i: best_hand(st.pile(f"hand{i}").cards + board) for i in live}
        d["best"] = {i: r[0].name for i, r in ranks.items()}
        d["showdown"] = True
        contrib = [s.committed for s in seats]
        results: dict[int, int] = {}
        while sum(contrib) > 0:
            eligible = [i for i in live if contrib[i] > 0]
            if not eligible:  # dead money from folded players goes to the last pot
                break
            level = min(contrib[i] for i in eligible)
            pot = sum(min(c, level) for c in contrib)
            contrib = [c - min(c, level) for c in contrib]
            best = max(ranks[i][0] for i in eligible)
            winners = [i for i in eligible if ranks[i][0] == best]
            share, extra = divmod(pot, len(winners))
            order = sorted(winners, key=lambda j: (j - d["button"] - 1) % len(st.players))
            for k, w in enumerate(order):
                results[w] = results.get(w, 0) + share + (1 if k < extra else 0)
        leftover = sum(contrib)
        if leftover and results:
            first = next(iter(results))
            results[first] += leftover
        for w, amt in results.items():
            st.players[w].chips += amt
        txt = "; ".join(f"{st.players[w].name} win{'' if st.players[w].name == 'You' else 's'} {amt} "
                        f"with {d['best'][w].lower()}" for w, amt in results.items())
        d["winners_text"] = txt
        for i in live:
            st.say(f"{st.players[i].name}: {' '.join(str(c) for c in st.pile(f'hand{i}').cards)} — {d['best'][i]}")
        st.say(txt + ".")
        self._end_hand(st)

    def _end_hand(self, st: GameState) -> None:
        humans = [i for i, p in enumerate(st.players) if p.is_human]
        alive = [i for i, p in enumerate(st.players) if p.chips > 0]
        if humans and all(st.players[i].chips <= 0 for i in humans):
            who = "You're" if len(humans) == 1 else "Everyone's"
            st.finish([], f"{who} out of chips after {st.data['hand_no']} hands.")
            return
        if len(alive) == 1:
            st.finish(alive, f"{st.players[alive[0]].name} won the tournament!")
            return
        st.phase = "hand_over"
        st.turn = next((i for i in humans if st.players[i].chips > 0), alive[0])

    def _start_next(self, st: GameState) -> None:
        self._new_hand(st)

    # ------------------------------------------------------------------- AI
    def equity(self, st: GameState, i: int, sims: int | None = None) -> float:
        """Chance to win (ties count half) by simulating random opponent hands and boards."""
        rng = st.rng
        sims = sims or self.sims
        hole = st.pile(f"hand{i}").cards
        board = st.pile("board").cards
        opponents = [j for j, s in enumerate(self.seats(st)) if j != i and not s.folded and not s.out]
        if not board:
            return self._preflop_strength(hole, len(opponents))
        known = set(hole) | set(board)
        deck = [c for c in standard_deck() if c not in known]
        score = 0.0
        for _ in range(sims):
            rng.shuffle(deck)
            k = 0
            full_board = board + deck[k:k + 5 - len(board)]
            k += 5 - len(board)
            mine = best_hand(hole + full_board)[0]
            outcome = 1.0
            for _o in opponents:
                theirs = best_hand(deck[k:k + 2] + full_board)[0]
                k += 2
                if theirs > mine:
                    outcome = 0.0
                    break
                if theirs == mine:
                    outcome = min(outcome, 0.5)
            score += outcome
        return score / sims

    @staticmethod
    def _preflop_strength(hole: list[Card], opponents: int) -> float:
        a, b = sorted((c.rank.high for c in hole), reverse=True)
        suited = hole[0].suit == hole[1].suit
        base = {14: 10, 13: 8, 12: 7, 11: 6}.get(a, a / 2)
        if a == b:
            base = max(5, base * 2)
        if suited:
            base += 2
        gap = a - b - 1
        base -= {0: 0, 1: 1, 2: 2, 3: 4}.get(gap, 5) if a != b else 0
        if gap <= 1 and a < 12 and a != b:
            base += 1
        strength = max(0.0, min(1.0, base / 20))
        return strength ** (0.6 + 0.25 * max(0, opponents - 1))

    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase == "hand_over":
            return acts[0]
        i = st.turn
        d = st.data
        s = self.seats(st)[i]
        brave = d["style"][i]
        to_call = d["current"] - s.bet
        pot = self.pot(st)
        eq = self.equity(st, i)
        eq_b = min(1.0, eq * brave)
        odds = to_call / (pot + to_call) if to_call else 0.0
        kinds = {a.kind: a for a in acts}
        raises = [a for a in acts if a.kind == "raise"]
        r = st.rng.random()
        if raises and (eq_b > 0.8 or (eq_b > 0.62 and r < 0.6)):
            pick = raises[-1] if eq_b > 0.9 and r < 0.4 else raises[min(len(raises) - 1, 1 if eq_b > 0.7 else 0)]
            return pick
        if not to_call:
            if raises and r < 0.07 * brave:  # the occasional bluff
                return raises[0]
            return kinds["check"]
        if eq_b >= odds + 0.04 or (to_call <= self.blinds(st)[1] and eq_b > 0.3):
            return kinds["call"]
        return kinds["fold"]

    # ----------------------------------------------------------------- view
    def view(self, st: GameState, viewer: int) -> TableView:
        d = st.data
        seats = self.seats(st)
        zones = []
        for i, p in enumerate(st.players):
            s = seats[i]
            pile = st.pile(f"hand{i}")
            reveal = i == viewer or (d.get("showdown") and not s.folded)
            cards = [(c, bool(reveal) and not s.folded) for c in pile.cards]
            bits = [f"{p.chips}"]
            if s.bet:
                bits.append(f"bet {s.bet}")
            if i == d["button"]:
                bits.append("Ⓓ")
            if s.out:
                bits = ["out"]
            elif s.folded:
                bits.append("folded")
            elif s.allin:
                bits.append("ALL-IN")
            if d.get("showdown") and i in d.get("best", {}):
                bits.append(d["best"][i])
            zones.append(Zone(f"hand{i}", p.name, cards, "row", "bottom" if i == viewer else "top",
                              note=" · ".join(bits), active=i == st.turn and st.phase == "betting" and not st.over,
                              order=i, dim=s.folded or s.out))
        board = st.pile("board")
        zones.append(Zone("board", "Board", [(c, True) for c in board.cards], "row", "middle",
                          note=f"pot {self.pot(st)}" if st.phase == "betting" else d.get("winners_text", ""),
                          slots=5))
        sb, bb = self.blinds(st)
        me = seats[viewer]
        to_call = d["current"] - me.bet if st.phase == "betting" else 0
        status = [f"[bold]Pot[/]      [gold]{self.pot(st)}[/]",
                  f"[dim]Blinds[/]   {sb}/{bb}",
                  f"[dim]Hand[/]     {d['hand_no']} · {d['street']}"]
        if to_call > 0 and st.turn == viewer:
            status.append(f"[dim]To call[/]  {to_call}")
        if d.get("winners_text") and st.phase == "hand_over":
            status.append(f"[bold #ffd24a]{d['winners_text']}[/]")
        return TableView("Texas Hold'em", zones, status)
