"""Hearts - four players, avoid points, or shoot the moon."""
from __future__ import annotations

from ..card import Card, Rank, Suit
from ..game import Action, GameState, Rulebook
from ..tricks import TrickGame, by_rank

QUEEN_SPADES = Card(Rank.QUEEN, Suit.SPADES)
TWO_CLUBS = Card(Rank.TWO, Suit.CLUBS)
PASS_DIRS = ["left", "right", "across", "hold"]

RULES = Rulebook(
    "Hearts",
    "A trick-taking game where you want to take as [bold]few[/] points as possible. "
    "Every heart is worth 1 point and the Queen of Spades is worth 13.",
    players="4 (you plus three computer players)",
).section("The deal and the pass", """
    All 52 cards are dealt, 13 each. Before play, everyone passes three cards:
    - hand 1 to the [bold]left[/], hand 2 to the [bold]right[/], hand 3 [bold]across[/], hand 4 no pass (hold), then repeat.
    Pick three cards with the number keys or the menu, then choose [bold]Pass[/].
""").section("Playing a trick", """
    - Whoever holds the [bold]2♣[/] leads it to the first trick.
    - Everyone must [bold]follow suit[/] if they can. If you can't, play anything.
    - The highest card of the suit that was led wins the trick and leads the next one. There are no trumps.
    - On the first trick you may not play a heart or the Q♠ unless you have nothing else.
    - Hearts can't be [bold]led[/] until a heart has been played on an earlier trick ("hearts are broken"),
      unless you have nothing but hearts.
""").section("Scoring", """
    - Each heart you take is 1 point; the Q♠ is 13. There are 26 points in every hand.
    - [bold]Shooting the moon:[/] if you take all 26 points, you score 0 and everyone else scores 26.
    - The game ends when someone reaches 100 points. The [bold]lowest[/] score wins.
""").section("Strategy", """
    - Pass the Q♠, A♠ and K♠ if you are short of spades; pass high hearts; try to empty a suit so you can discard points.
    - Count spades: until the Q♠ falls, leading low spades is a good way to flush it out.
    - When you can't follow suit, dump the Q♠ or your highest heart.
    - Watch for someone collecting every heart — take one point yourself to stop a moon shot.
""")
RULES.glossary.update({"Void": "having no cards in a suit", "Duck": "play under the winning card on purpose",
                       "Moon": "taking all 26 points"})


def points(cards: list[Card]) -> int:
    return sum(1 for c in cards if c.suit == Suit.HEARTS) + (13 if QUEEN_SPADES in cards else 0)


class Hearts(TrickGame):
    name = "Hearts"
    key = "hearts"
    rulebook = RULES
    target = 100

    def broken_suit(self) -> Suit | None:
        return Suit.HEARTS

    def first_leader(self, st: GameState) -> int:
        return st.data.get("leader2c", 0)

    def pre_play(self, st: GameState) -> None:
        d = st.data
        d["pass_dir"] = PASS_DIRS[(d["hand_no"] - 1) % 4]
        d["selected"] = {i: set() for i in range(len(st.players))}
        d["passed"] = set()
        if d["pass_dir"] == "hold":
            self._start_play(st)
        else:
            st.phase = "pass"
            st.turn = next(i for i, p in enumerate(st.players) if p.is_human) if any(
                p.is_human for p in st.players) else 0
            st.say(f"Hand {d['hand_no']}: pass three cards to the {d['pass_dir']}.")

    def _start_play(self, st: GameState) -> None:
        st.phase = "play"
        for i in range(len(st.players)):
            if TWO_CLUBS in st.hand(i).cards:
                st.turn = i
        st.say(f"{st.players[st.turn].name} lead{'' if st.current.name == 'You' else 's'} the 2♣.")

    def pre_play_actions(self, st: GameState) -> list[Action]:
        sel = st.data["selected"][st.turn]
        acts = []
        if len(sel) == 3:
            acts.append(Action("pass", f"Pass {', '.join(str(c) for c in sel)} to the {st.data['pass_dir']}",
                               hotkey="p", hint="p"))
        for i, c in enumerate(st.hand().cards):
            chosen = c in sel
            if chosen or len(sel) < 3:
                acts.append(Action("select", f"{'✓ ' if chosen else '  '}{c}", (c,), f"hand{st.turn}",
                                   value=c, hint="selected" if chosen else ""))
        return acts

    def apply_pre_play(self, st: GameState, a: Action) -> None:
        d = st.data
        sel = d["selected"][st.turn]
        if a.kind == "select":
            sel.symmetric_difference_update({a.value})
            return
        d["passed"].add(st.turn)
        waiting = [i for i, p in enumerate(st.players) if p.is_human and i not in d["passed"]]
        if waiting:                       # other people still choosing (online play)
            st.turn = waiting[0]
            return
        for i in range(len(st.players)):  # computer players choose now
            if i not in d["passed"]:
                d["selected"][i] = set(self._ai_pass(st, i))
                d["passed"].add(i)
        n = len(st.players)
        shift = {"left": 1, "right": -1, "across": 2}[d["pass_dir"]]
        moving = {i: list(d["selected"][i]) for i in range(n)}
        for i, cards in moving.items():
            for c in cards:
                st.hand(i).remove(c)
        received = {}
        for i, cards in moving.items():
            j = (i + shift) % n
            st.hand(j).extend(cards, True)
            st.hand(j).sort(key=lambda c: ({Suit.CLUBS: 0, Suit.DIAMONDS: 1, Suit.SPADES: 2, Suit.HEARTS: 3}[c.suit],
                                           c.rank.high))
            received[j] = cards
        for i, p in enumerate(st.players):
            if p.is_human:
                st.tell(i, f"You received {', '.join(str(c) for c in received[i])}.")
        self._start_play(st)

    def _ai_pass(self, st: GameState, i: int) -> list[Card]:
        hand = st.hand(i).cards
        spades = [c for c in hand if c.suit == Suit.SPADES]
        danger = []
        if len(spades) < 5:
            danger += [c for c in hand if c.suit == Suit.SPADES and c.rank.high >= 12]
        danger += sorted([c for c in hand if c.suit == Suit.HEARTS and c.rank.high >= 10], key=lambda c: -c.rank.high)
        rest = sorted(hand, key=lambda c: -c.rank.high)
        out = []
        for c in danger + rest:
            if c not in out:
                out.append(c)
            if len(out) == 3:
                break
        return out

    def ai_pre_play(self, st: GameState, acts: list[Action]) -> Action:
        want = set(self._ai_pass(st, st.turn))
        sel = st.data["selected"][st.turn]
        for a in acts:
            if a.kind == "select" and (a.value in want) != (a.value in sel):
                return a
        return next(a for a in acts if a.kind == "pass")

    def legal_cards(self, st: GameState, player: int) -> list[Card]:
        d = st.data
        hand = st.hand(player).cards
        if d["tricks_played"] == 0 and not d["trick"]:
            return [TWO_CLUBS] if TWO_CLUBS in hand else list(hand)
        legal = super().legal_cards(st, player)
        if d["led"] is None:  # leading
            if not d["broken"]:
                non_hearts = [c for c in legal if c.suit != Suit.HEARTS]
                return non_hearts or legal
            return legal
        if d["tricks_played"] == 0:
            safe = [c for c in legal if points([c]) == 0]
            return safe or legal
        return legal

    def trick_note(self, st: GameState, cards: list[Card]) -> str:
        p = points(cards)
        return f" (+{p} pt{'s' if p != 1 else ''})" if p else ""

    def card_note(self, st: GameState, player: int) -> str:
        return ""

    def score_hand(self, st: GameState) -> None:
        taken = [points(t) for t in st.data["taken"]]
        moon = next((i for i, p in enumerate(taken) if p == 26), None)
        if moon is not None:
            for i, p in enumerate(st.players):
                p.score += 0 if i == moon else 26
            st.say(f"☾ {st.players[moon].name} shot the moon! Everyone else takes 26.")
        else:
            for p, pts in zip(st.players, taken):
                p.score += pts
            st.say("Hand over: " + ", ".join(f"{p.name} +{t}" for p, t in zip(st.players, taken)))

    def is_game_over(self, st: GameState) -> list[int] | None:
        if max(p.score for p in st.players) < self.target:
            return None
        low = min(p.score for p in st.players)
        return [i for i, p in enumerate(st.players) if p.score == low]

    def result_text(self, st: GameState) -> str:
        table = "  ".join(f"{p.name} {p.score}" for p in st.players)
        return super().result_text(st) + f"\nFinal scores: {table}"

    # ------------------------------------------------------------------ AI
    def choose_card(self, st: GameState, player: int, legal: list[Card]) -> Card:
        d = st.data
        trick = d["trick"]
        if not trick:  # leading: lowest card of the suit where we are safest
            spade_q_out = all(QUEEN_SPADES not in t for t in d["taken"])
            holds_q = QUEEN_SPADES in st.hand(player).cards
            options = [c for c in legal if not (c.suit == Suit.SPADES and c.rank.high >= 12 and spade_q_out)]
            if spade_q_out and not holds_q:
                low_spades = [c for c in options if c.suit == Suit.SPADES and c.rank.high < 12]
                if low_spades:
                    return by_rank(low_spades)[0]
            return by_rank(options or legal)[0]
        led = d["led"]
        winning = TrickGame.current_winning(st, self)[1]
        pts = points([c for _, c in trick])
        following = [c for c in legal if c.suit == led]
        if following:
            under = [c for c in following if c.rank.high < winning.rank.high]
            last = len(trick) == len(st.players) - 1
            if under:
                return by_rank(under)[-1]          # highest card that still ducks
            if last and pts == 0 and QUEEN_SPADES not in following:
                return by_rank(following)[-1]      # safe to win: shed a high card
            no_q = [c for c in following if c != QUEEN_SPADES]
            return by_rank(no_q or following)[0]
        # void: dump danger
        if QUEEN_SPADES in legal:
            return QUEEN_SPADES
        hearts = [c for c in legal if c.suit == Suit.HEARTS]
        if hearts:
            return by_rank(hearts)[-1]
        high_spades = [c for c in legal if c.suit == Suit.SPADES and c.rank.high > 12]
        if high_spades:
            return by_rank(high_spades)[-1]
        return by_rank(legal)[-1]

    def view(self, st: GameState, viewer: int):
        v = super().view(st, viewer)
        if st.phase == "pass":
            sel = st.data["selected"].get(viewer, set())
            for z in v.zones:
                if z.name == f"hand{viewer}":
                    z.marks = {i: "PASS" for i, (c, _) in enumerate(z.cards) if c in sel}
        taken = [points(t) for t in st.data["taken"]]
        v.status = [f"[bold]{p.name:<8}[/] {p.score:>3} pts" + (f"  [dim]+{taken[i]} this hand[/]" if taken[i] else "")
                    + ("  ◀" if i == st.turn and not st.over else "") for i, p in enumerate(st.players)]
        v.status += ["", f"[dim]Hand[/] {st.data['hand_no']} · [dim]pass[/] {st.data.get('pass_dir', '')}",
                     f"[dim]Hearts[/] {'broken' if st.data['broken'] else 'not broken'}",
                     f"[dim]Game to[/] {self.target}"]
        return v
