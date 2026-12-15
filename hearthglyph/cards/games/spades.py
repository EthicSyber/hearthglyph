"""Spades - partnership bidding game, spades always trump."""
from __future__ import annotations

from ..card import Card, Suit
from ..game import Action, GameState, Rulebook
from ..tricks import TrickGame, by_rank

RULES = Rulebook(
    "Spades",
    "A partnership trick-taking game. Each side bids how many tricks it will take; "
    "spades are always trump.",
    players="4 in two partnerships — you and North (sitting opposite) against West and East",
).section("Teams and the deal", """
    You sit opposite your partner. All 52 cards are dealt, 13 each.
""").section("Bidding", """
    Starting left of the dealer, each player bids the number of tricks they expect to win (0–13).
    A team's [bold]contract[/] is the total of both partners' bids.
    - A bid of 0 is [bold]Nil[/]: you promise to win no tricks at all. Nil is scored separately from your partner.
""").section("Play", """
    - The player left of the dealer leads the first trick.
    - Follow suit if you can; otherwise play anything — including a spade, which [bold]trumps[/].
    - A trick is won by the highest spade in it, or if there are none, the highest card of the suit led.
    - Spades can't be [bold]led[/] until a spade has been played on an earlier trick ("spades are broken"),
      unless you have nothing but spades.
""").section("Scoring", """
    - Make your contract: [bold]10 × bid[/], plus 1 point per extra trick (an extra trick is a [bold]bag[/]).
    - Fall short: [bold]−10 × bid[/].
    - Every 10 bags collected over the game costs [bold]100[/] points — so don't overshoot too often.
    - Nil: +100 if the nil bidder takes no tricks, −100 if they take any (their tricks still count toward
      the partner's contract).
    - The first team to reach the target score (300 here) wins; if both pass it together, the higher score wins.
""").section("Strategy", """
    - Count an Ace as about one trick, a King as one if it's guarded, and long spades as extra tricks.
    - Support your partner's nil by winning tricks they would otherwise be forced to take.
    - Late in a hand, deliberately losing tricks avoids bags.
""")


def team(i: int) -> int:
    return i % 2


class Spades(TrickGame):
    name = "Spades"
    key = "spades"
    rulebook = RULES
    target = 300

    def trump(self, st: GameState) -> Suit | None:
        return Suit.SPADES

    def broken_suit(self) -> Suit | None:
        return Suit.SPADES

    def setup(self, players, rng):
        st = super().setup(players, rng)
        st.data.setdefault("team_score", [0, 0])
        st.data.setdefault("bags", [0, 0])
        return st

    def pre_play(self, st: GameState) -> None:
        st.data["bids"] = [None] * len(st.players)
        st.data.setdefault("team_score", [0, 0])
        st.data.setdefault("bags", [0, 0])
        st.phase = "bid"
        st.turn = self.first_leader(st)
        st.say(f"Hand {st.data['hand_no']}: bidding starts with {st.current.name}.")

    def pre_play_actions(self, st: GameState) -> list[Action]:
        est = self.estimate(st, st.turn)
        acts = [Action("bid", f"Bid {n}" + (" (nil)" if n == 0 else ""), value=n,
                       hint="suggested" if n == est else "") for n in range(0, 14)]
        # put the suggestion first so enter does something sensible
        acts.sort(key=lambda a: (a.value != est, a.value))
        return acts

    def apply_pre_play(self, st: GameState, a: Action) -> None:
        bids = st.data["bids"]
        bids[st.turn] = a.value
        who = st.current.name
        st.say(f"{who} bid{'' if who == 'You' else 's'} {'nil' if a.value == 0 else a.value}.")
        if None in bids:
            st.next_turn()
            return
        st.phase = "play"
        st.turn = self.first_leader(st)
        t = [bids[0] + bids[2], bids[1] + bids[3]]
        st.say(f"Contracts: your team {t[0]}, theirs {t[1]}.")

    def estimate(self, st: GameState, p: int) -> int:
        hand = st.hand(p).cards
        tricks = 0.0
        spades = [c for c in hand if c.suit == Suit.SPADES]
        for s in (Suit.HEARTS, Suit.DIAMONDS, Suit.CLUBS):
            suit = [c for c in hand if c.suit == s]
            ranks = {c.rank.high for c in suit}
            if 14 in ranks:
                tricks += 1
            if 13 in ranks and len(suit) >= 2:
                tricks += 0.8 if 14 in ranks else 0.5
            if not suit and spades:
                tricks += 0.6
        for c in spades:
            if c.rank.high >= 12:
                tricks += 1
        tricks += max(0, len(spades) - 3) * 0.8
        return max(1, min(13, round(tricks)))

    def ai_pre_play(self, st: GameState, acts: list[Action]) -> Action:
        est = self.estimate(st, st.turn)
        return next(a for a in acts if a.value == est)

    def legal_cards(self, st: GameState, player: int) -> list[Card]:
        legal = super().legal_cards(st, player)
        if st.data["led"] is None and not st.data["broken"]:
            return [c for c in legal if c.suit != Suit.SPADES] or legal
        return legal

    def score_hand(self, st: GameState) -> None:
        d = st.data
        bids, tricks = d["bids"], d["tricks"]
        lines = []
        for t in (0, 1):
            seats = [i for i in range(4) if team(i) == t]
            contract = sum(bids[i] for i in seats if bids[i] > 0)
            won = sum(tricks[i] for i in seats)
            delta = 0
            for i in seats:
                if bids[i] == 0:
                    delta += 100 if tricks[i] == 0 else -100
            if contract:
                if won >= contract:
                    bags = won - contract
                    delta += 10 * contract + bags
                    d["bags"][t] += bags
                    if d["bags"][t] >= 10:
                        d["bags"][t] -= 10
                        delta -= 100
                        lines.append(f"{'Your team' if t == 0 else 'Opponents'} hit 10 bags: −100")
                else:
                    delta -= 10 * contract
            d["team_score"][t] += delta
            lines.append(f"{'Your team' if t == 0 else 'Opponents'}: bid {contract}, won {won} → "
                         f"{'+' if delta >= 0 else ''}{delta}")
        for i, p in enumerate(st.players):
            p.score = d["team_score"][team(i)]
        st.say(" · ".join(lines))

    def is_game_over(self, st: GameState) -> list[int] | None:
        s = st.data["team_score"]
        if max(s) < self.target or s[0] == s[1]:
            return None
        win = 0 if s[0] > s[1] else 1
        return [i for i in range(4) if team(i) == win]

    def result_text(self, st: GameState) -> str:
        s = st.data["team_score"]
        ours = 0 in st.winners
        return f"{'Your team wins' if ours else 'The opponents win'} {max(s)}–{min(s)}!"

    def make_players(self, human_name: str = "You", opponents: int | None = None):
        from ..game import Player
        return [Player(human_name, True), Player("West"), Player("North"), Player("East")]

    # ------------------------------------------------------------------ AI
    def choose_card(self, st: GameState, player: int, legal: list[Card]) -> Card:
        d = st.data
        trick = d["trick"]
        partner = (player + 2) % 4
        my_need = d["bids"][player]
        team_need = sum(d["bids"][i] for i in range(4) if team(i) == team(player) and d["bids"][i])
        team_won = sum(d["tricks"][i] for i in range(4) if team(i) == team(player))
        want = (team_won < team_need) and my_need != 0
        if not trick:
            if want:
                aces = [c for c in legal if c.rank.high == 14 and c.suit != Suit.SPADES]
                if aces:
                    return aces[0]
                return by_rank(legal)[-1]
            return by_rank(legal)[0]
        win_p, win_c = TrickGame.current_winning(st, self)
        partner_winning = win_p == partner

        def beats(c: Card) -> bool:
            if c.suit == win_c.suit:
                return c.rank.high > win_c.rank.high
            return c.suit == Suit.SPADES and win_c.suit != Suit.SPADES

        winners = [c for c in legal if beats(c)]
        if want and not partner_winning and winners:
            return by_rank(winners)[0]       # win as cheaply as possible
        losers = [c for c in legal if not beats(c)]
        if losers:
            non_spade = [c for c in losers if c.suit != Suit.SPADES]
            return by_rank(non_spade or losers)[0] if want else by_rank(non_spade or losers)[-1]
        return by_rank(legal)[0]

    def view(self, st: GameState, viewer: int):
        v = super().view(st, viewer)
        d = st.data
        bids = d.get("bids", [None] * 4)
        for z in v.zones:
            if z.name.startswith("play"):
                i = int(z.name[4:])
                b = bids[i]
                z.note = (f"bid {'nil' if b == 0 else b} · " if b is not None else "") + z.note
        s = d.get("team_score", [0, 0])
        bags = d.get("bags", [0, 0])
        p = st.players
        v.status = [f"[bold]{p[0].name} + {p[2].name}[/] {s[0]:>4} [dim]bags {bags[0]}[/]",
                    f"[bold]{p[1].name} + {p[3].name}[/] {s[1]:>4} [dim]bags {bags[1]}[/]",
                    f"[dim]Hand[/] {d['hand_no']} · [dim]game to[/] {self.target}",
                    f"[dim]Spades[/] {'broken' if d['broken'] else 'not broken'}"]
        return v
