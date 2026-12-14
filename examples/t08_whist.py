"""Tutorial 8 - a trick-taking game on the TrickGame engine: Whist.

    python examples/t08_whist.py          # play it
    python examples/t08_whist.py --sim    # let the AI play 200 games

Whist in ~80 lines: partnerships, a trump suit revealed by the dealer's last
card, follow suit, and one point per trick over six. First side to 5 wins.
"""
import sys

from hearthglyph.cards import GameState, Player, Rulebook, register
from hearthglyph.cards.card import Card, Suit
from hearthglyph.cards.tricks import TrickGame, by_rank

RULES = (Rulebook("Whist", "The classic partnership trick-taking game, ancestor of Bridge and Spades.",
                  players="4 in two partnerships: you and North against West and East")
         .section("Trumps", "The dealer's last card is shown; its suit is trumps for the hand.")
         .section("Play", """
             Follow suit if you can; otherwise play anything. The highest trump wins the trick,
             or if no trump was played, the highest card of the suit led. The winner leads next.
         """)
         .section("Scoring", """
             After 13 tricks, the side that took more scores one point for every trick over six
             (taking 9 tricks scores 3). The first side to 5 points wins.
         """))


class Whist(TrickGame):
    name = "Whist"
    key = "whist"
    rulebook = RULES
    target = 5

    def make_players(self, human_name: str = "You", opponents: int | None = None) -> list[Player]:
        return [Player(human_name, True), Player("West"), Player("North"), Player("East")]

    # --- the hooks TrickGame asks for -------------------------------------
    def pre_play(self, st: GameState) -> None:
        dealer = st.data["dealer"]
        last = st.hand(dealer).cards[-1]           # the dealer's last card names trumps
        st.data["trump"] = last.suit
        st.data.setdefault("score", [0, 0])
        st.phase = "play"
        st.say(f"Trumps are {last.suit.symbol} {last.suit.label} ({st.players[dealer].name} turned {last}).")

    def trump(self, st: GameState) -> Suit | None:
        return st.data.get("trump")

    def score_hand(self, st: GameState) -> None:
        tricks = st.data["tricks"]
        sides = [tricks[0] + tricks[2], tricks[1] + tricks[3]]
        winner = 0 if sides[0] > sides[1] else 1
        points = max(sides) - 6
        st.data["score"][winner] += points
        for i, p in enumerate(st.players):
            p.score = st.data["score"][i % 2]
        st.say(f"{'You and North' if winner == 0 else 'West and East'} take {max(sides)} tricks: +{points}.")

    def is_game_over(self, st: GameState) -> list[int] | None:
        score = st.data["score"]
        if max(score) < self.target:
            return None
        side = 0 if score[0] > score[1] else 1
        return [i for i in range(4) if i % 2 == side]

    def choose_card(self, st: GameState, player: int, legal: list[Card]) -> Card:
        """Simple AI: win cheaply if partner isn't already winning, otherwise play low."""
        winning = TrickGame.current_winning(st, self)
        if winning is None:
            return by_rank(legal)[-1]              # lead high
        if winning[0] == (player + 2) % 4:
            return by_rank(legal)[0]               # partner has it: play low
        trump = self.trump(st)

        def beats(c: Card) -> bool:
            w = winning[1]
            if c.suit == w.suit:
                return c.rank.high > w.rank.high
            return c.suit == trump

        winners = [c for c in legal if beats(c)]
        return by_rank(winners)[0] if winners else by_rank(legal)[0]

    def view(self, st: GameState, viewer: int):
        v = super().view(st, viewer)
        trump = self.trump(st)
        score = st.data.get("score", [0, 0])
        v.status = [f"[bold]Trumps[/]  {trump.symbol} {trump.label}" if trump else "",
                    f"You + North  {score[0]}", f"West + East  {score[1]}", f"[dim]first to {self.target}[/]"]
        return v


whist = register(Whist())

if __name__ == "__main__":
    if "--sim" in sys.argv:
        wins = 0
        for seed in range(200):
            st = whist.new_game(seed=seed)
            for p in st.players:
                p.is_human = False
            whist.play_out(st)
            wins += 0 in st.winners
        print(f"You + North won {wins}/200")
    else:
        from hearthglyph.cards import ui
        ui.run(whist)
