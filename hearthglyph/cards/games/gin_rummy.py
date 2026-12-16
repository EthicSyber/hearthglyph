"""Gin Rummy - two players, sets and runs, knock when your deadwood is low."""
from __future__ import annotations

from functools import lru_cache
from itertools import combinations

from ..card import Card, Pile, Rank, Suit, standard_deck
from ..game import Action, CardGame, GameState, Player, Rulebook, TableView

RULES = Rulebook(
    "Gin Rummy",
    "Make sets and runs, keep the leftover cards (deadwood) low, and knock before your opponent does.",
    players="2",
).section("The deal", """
    Each player gets 10 cards. The next card starts the discard pile face up; the rest is the stock.
""").section("Melds", """
    - A [bold]set[/]: three or four cards of the same rank (7♠ 7♥ 7♣).
    - A [bold]run[/]: three or more cards in sequence in one suit (4♦ 5♦ 6♦). Aces are low: A-2-3 is a run,
      Q-K-A is not.
    - Each card can be in only one meld. The hearthglyph table always arranges your hand the best way.
    - Cards not in a meld are [bold]deadwood[/]. They count: Aces 1, number cards their value, J Q K 10.
""").section("Your turn", """
    1. [bold]Draw[/] the top card of the stock, or the top card of the discard pile.
    2. [bold]Discard[/] one card face up. You can't discard the card you just took from the discard pile.
    - Instead of discarding normally, you may [bold]knock[/] when your deadwood after the discard is 10 or
      less. With no deadwood at all, that's [bold]gin[/].
""").section("Knocking and scoring", """
    - Both hands are shown. Unless the knocker went gin, the other player may [bold]lay off[/] deadwood onto
      the knocker's melds (a 4♦ onto 5♦ 6♦ 7♦). hearthglyph does this for you.
    - The knocker scores the difference between the two deadwood counts.
    - If the other player's deadwood is equal or lower, that's an [bold]undercut[/]: they score the
      difference plus 25.
    - Gin scores 25 plus the other player's deadwood.
    - If only two cards are left in the stock, the hand is a draw.
    - First to 100 points wins.
""").section("Strategy", """
    - Take from the discard pile only when the card helps a meld; it tells your opponent what you're making.
    - Throw high deadwood (kings, queens) early.
    - Watch your opponent's pickups and don't discard into their melds.
    - Knock early with low deadwood; wait for gin only when you're close.
""")

VALUE = {r: min(10, int(r)) for r in Rank}


def value(c: Card) -> int:
    """Deadwood value: Ace 1, 2-10 face value, J Q K 10."""
    return VALUE[c.rank]


def _key(c: Card) -> tuple[int, int]:
    return (int(c.rank), list(Suit).index(c.suit))


def possible_melds(hand: list[Card]) -> list[tuple[Card, ...]]:
    """Every set and run that can be made from ``hand`` (overlapping)."""
    out: list[tuple[Card, ...]] = []
    by_rank: dict[Rank, list[Card]] = {}
    by_suit: dict[Suit, list[Card]] = {}
    for c in hand:
        by_rank.setdefault(c.rank, []).append(c)
        by_suit.setdefault(c.suit, []).append(c)
    for cards in by_rank.values():
        if len(cards) >= 3:
            for k in (3, 4):
                out += [tuple(m) for m in combinations(cards, k)]
    for cards in by_suit.values():
        cards = sorted(cards, key=lambda c: int(c.rank))
        n = len(cards)
        for i in range(n):
            j = i
            while j + 1 < n and int(cards[j + 1].rank) == int(cards[j].rank) + 1:
                j += 1
                if j - i + 1 >= 3:
                    out.append(tuple(cards[i:j + 1]))
    return out


def best_melds(hand: list[Card]) -> tuple[int, list[tuple[Card, ...]], list[Card]]:
    """The arrangement with the least deadwood: ``(deadwood, melds, unmatched cards)``."""
    return _best(tuple(sorted(hand, key=_key)))


@lru_cache(maxsize=4096)
def _best(hand: tuple[Card, ...]) -> tuple[int, list[tuple[Card, ...]], list[Card]]:
    melds = possible_melds(list(hand))
    best = (sum(value(c) for c in hand), [], list(hand))

    def search(start: int, used: frozenset, chosen: list) -> None:
        nonlocal best
        left = [c for c in hand if c not in used]
        dw = sum(value(c) for c in left)
        if dw < best[0]:
            best = (dw, list(chosen), left)
        for k in range(start, len(melds)):
            m = melds[k]
            if not used.intersection(m):
                chosen.append(m)
                search(k + 1, used | frozenset(m), chosen)
                chosen.pop()
    search(0, frozenset(), [])
    return best


def lay_off(deadwood: list[Card], melds: list[tuple[Card, ...]]) -> tuple[list[Card], list[Card]]:
    """Lay deadwood onto someone else's melds where it fits; returns ``(laid off, still deadwood)``."""
    melds = [list(m) for m in melds]
    left = sorted(deadwood, key=lambda c: -value(c))
    laid: list[Card] = []
    changed = True
    while changed:
        changed = False
        for c in list(left):
            for m in melds:
                is_set = len({x.rank for x in m}) == 1
                if is_set and c.rank == m[0].rank and len(m) < 4:
                    m.append(c)
                elif not is_set and c.suit == m[0].suit:
                    ranks = sorted(int(x.rank) for x in m)
                    if int(c.rank) in (ranks[0] - 1, ranks[-1] + 1):
                        m.append(c)
                    else:
                        continue
                else:
                    continue
                left.remove(c)
                laid.append(c)
                changed = True
                break
    return laid, left


class GinRummy(CardGame):
    name = "Gin Rummy"
    key = "gin_rummy"
    rulebook = RULES
    min_players = max_players = default_players = 2
    ai_delay = 0.6
    target = 100

    # ------------------------------------------------------------- setup
    def setup(self, players: list[Player], rng) -> GameState:
        st = GameState(players=players, rng=rng)
        for i in range(2):
            st.add_pile(Pile(f"hand{i}", layout="fan", area="auto", owner=i, private=True, label=players[i].name))
        st.add_pile(Pile("stock", layout="stack", area="middle", label="Stock", default_face=False))
        st.add_pile(Pile("discard", layout="stack", area="middle", label="Discard"))
        for i in range(2):
            st.add_pile(Pile(f"shown{i}", layout="row", area="middle", label=f"{players[i].name}'s hand"))
        st.data.update(dealer=rng.randrange(2), hand_no=0, scores=[0, 0], drawn=None)
        self._deal(st)
        return st

    def _deal(self, st: GameState) -> None:
        d = st.data
        d["hand_no"] += 1
        d["dealer"] = 1 - d["dealer"]
        stock, discard = st.pile("stock"), st.pile("discard")
        for name in ("stock", "discard", "hand0", "hand1", "shown0", "shown1"):
            st.pile(name).clear()
        stock.extend(standard_deck(), False)
        stock.shuffle(st.rng)
        for _ in range(10):
            for i in range(2):
                stock.draw_to(st.hand(i), 1, True)
        stock.draw_to(discard, 1, True)
        for i in range(2):
            self._sort(st, i)
        d.update(drawn=None, from_discard=None)
        st.phase = "draw"
        st.turn = 1 - d["dealer"]
        dealer, first = st.players[d["dealer"]].name, st.current.name
        st.say(f"Hand {d['hand_no']}: {dealer} deal{'' if dealer == 'You' else 's'}. "
               f"{first} go{'' if first == 'You' else 'es'} first.")

    def _sort(self, st: GameState, i: int) -> None:
        """Melds first (as the best arrangement has them), then deadwood by rank."""
        hand = st.hand(i)
        _, melds, dead = best_melds(hand.cards)
        order = [c for m in melds for c in m] + sorted(dead, key=_key)
        pos = {c: n for n, c in enumerate(order)}
        hand.sort(key=lambda c: pos.get(c, 99))

    # ----------------------------------------------------------- actions
    def actions(self, st: GameState) -> list[Action]:
        if st.over:
            return []
        if st.phase == "hand_over":
            return [Action("next", "Next hand", hotkey="n", hint="n")]
        me = st.turn
        if st.phase == "draw":
            top = st.pile("discard").top
            acts = [Action("stock", "Draw from the stock", source="stock", target=f"hand{me}", hotkey="s", hint="s")]
            if top is not None:
                acts.append(Action("take", f"Take the {top}", (top,), "discard", f"hand{me}", hotkey="t", hint="t"))
            return acts
        hand = st.hand(me).cards
        acts = []
        for c in hand:
            if c == st.data.get("from_discard"):
                continue
            rest = [x for x in hand if x is not c]
            dw = best_melds(rest)[0]
            if dw == 0:
                acts.append(Action("gin", f"Gin! discarding {c}", (c,), f"hand{me}", "discard", hint="gin", value=0))
            elif dw <= 10:
                acts.append(Action("knock", f"Knock, discarding {c}", (c,), f"hand{me}", "discard",
                                   hint=f"deadwood {dw}", value=dw))
        for c in hand:
            if c == st.data.get("from_discard"):
                continue
            dw = best_melds([x for x in hand if x is not c])[0]
            acts.append(Action("discard", f"Discard {c}", (c,), f"hand{me}", "discard", hint=f"leaves {dw}", value=dw))
        return acts

    def apply(self, st: GameState, a: Action) -> None:
        d = st.data
        me = st.turn
        who = st.current.name
        verb = "" if who == "You" else "s"
        if a.kind == "next":
            self._deal(st)
            return
        if a.kind == "stock":
            card = st.pile("stock").draw_to(st.hand(me), 1, True)[0]
            d["drawn"], d["from_discard"] = card, None
            st.say(f"{who} draw{verb} from the stock.")
            st.tell(me, f"You drew {card}.")
            st.phase = "discard"
            return
        if a.kind == "take":
            card = st.pile("discard").pop()
            st.hand(me).push(card, True)
            d["drawn"], d["from_discard"] = card, card
            st.say(f"{who} take{verb} the {card}.")
            st.phase = "discard"
            return
        card = a.cards[0]
        st.hand(me).remove(card)
        st.pile("discard").push(card, True)
        d["from_discard"] = None
        self._sort(st, me)
        if a.kind in ("knock", "gin"):
            self._knock(st, me, gin=a.kind == "gin")
            return
        st.say(f"{who} discard{verb} the {card}.")
        if len(st.pile("stock")) <= 2:
            st.say("Only two cards left in the stock: this hand is a draw.")
            self._reveal(st)
            st.phase = "hand_over"
            return
        st.next_turn()
        st.phase = "draw"

    def _reveal(self, st: GameState) -> None:
        for i in range(2):
            shown = st.pile(f"shown{i}")
            shown.clear()
            shown.extend(st.hand(i).cards, True)

    def _knock(self, st: GameState, k: int, gin: bool) -> None:
        d = st.data
        o = 1 - k
        kp, op = st.players[k], st.players[o]
        k_dw, k_melds, _ = best_melds(st.hand(k).cards)
        o_dw, o_melds, o_dead = best_melds(st.hand(o).cards)
        laid: list[Card] = []
        if not gin:
            laid, still = lay_off(o_dead, k_melds)
            o_dw = sum(value(c) for c in still)
        self._reveal(st)
        you = kp.name == "You"
        lines = [f"{kp.name} {('go gin' if you else 'goes gin') if gin else ('knock' if you else 'knocks')} "
                 f"with {k_dw} deadwood."]
        if laid:
            lines.append(f"{op.name} lay{'' if op.name == 'You' else 's'} off {' '.join(str(c) for c in laid)}.")
        if gin:
            pts, winner, why = 25 + o_dw, k, f"gin bonus 25 + {o_dw}"
        elif o_dw <= k_dw:
            pts, winner, why = 25 + (k_dw - o_dw), o, f"undercut! 25 + {k_dw - o_dw}"
        else:
            pts, winner, why = o_dw - k_dw, k, f"{o_dw} − {k_dw}"
        d["scores"][winner] += pts
        for i, p in enumerate(st.players):
            p.score = d["scores"][i]
        lines.append(f"{st.players[winner].name} score{'' if st.players[winner].name == 'You' else 's'} {pts} "
                     f"({why}). {d['scores'][0]}–{d['scores'][1]}.")
        for line in lines:
            st.say(line)
        if max(d["scores"]) >= self.target:
            w = 0 if d["scores"][0] >= d["scores"][1] else 1
            st.finish([w], f"{st.players[w].name} win{'' if st.players[w].name == 'You' else 's'} "
                           f"{d['scores'][w]}–{d['scores'][1 - w]}!")
            return
        st.phase = "hand_over"
        st.turn = next((i for i, p in enumerate(st.players) if p.is_human), winner)

    # ------------------------------------------------------------------ AI
    def ai(self, st: GameState) -> Action:
        acts = self.actions(st)
        if st.phase == "hand_over":
            return acts[0]
        me = st.turn
        hand = list(st.hand(me).cards)
        if st.phase == "draw":
            top = st.pile("discard").top
            now = best_melds(hand)[0]
            if top is not None:
                with_top = min(best_melds([x for x in hand + [top] if x is not c])[0] for c in hand)
                if with_top < now - 3 or best_melds(hand + [top])[0] < now - value(top):
                    return next(a for a in acts if a.kind == "take")
            return acts[0]
        gin = [a for a in acts if a.kind == "gin"]
        if gin:
            return gin[0]
        knocks = sorted((a for a in acts if a.kind == "knock"), key=lambda a: a.value)
        stock_left = len(st.pile("stock"))
        if knocks and (knocks[0].value <= 4 or stock_left < 12 or st.rng.random() < 0.6):
            return knocks[0]
        discards = [a for a in acts if a.kind == "discard"]
        return min(discards, key=lambda a: (a.value, -value(a.cards[0])))

    # ---------------------------------------------------------------- view
    def view(self, st: GameState, viewer: int) -> TableView:
        v = super().view(st, viewer)
        d = st.data
        revealed = st.phase == "hand_over" or st.over
        seated = 0 <= viewer < len(st.players)              # -1: someone watching, who has no hand
        v.zones = [z for z in v.zones if not z.name.startswith("shown") or (revealed and z.cards)]
        for z in v.zones:
            if z.name.startswith("shown"):
                i = int(z.name[5:])
                dw, melds, _ = best_melds(st.hand(i).cards)
                z.note = f"deadwood {dw}"
                z.area = "middle"
                z.title = "Your hand" if st.players[i].name == "You" else f"{st.players[i].name}'s hand"
            elif seated and z.name == f"hand{viewer}" and not revealed:
                dw = best_melds(st.hand(viewer).cards)[0]
                z.note = f"deadwood {dw}"
        mine = [c for m in best_melds(st.hand(viewer).cards)[1] for c in m] if seated else []
        for z in v.zones:
            if z.name == f"hand{viewer}":
                z.marks = {n: "·" for n, (c, _up) in enumerate(z.cards) if c in mine}
        s = d["scores"]
        v.status = [f"[bold]{st.players[i].name}[/] {s[i]:>4}" for i in range(2)] + [
            f"[dim]Hand[/] {d['hand_no']} · [dim]game to[/] {self.target}",
            f"[dim]Stock[/] {len(st.pile('stock'))} cards"]
        return v


__all__ = ["GinRummy", "best_melds", "possible_melds", "lay_off", "value"]
