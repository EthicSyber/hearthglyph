"""Tutorial 7 - make your own card game with the GameBuilder.

    python examples/t07_higher.py          # play it
    python examples/t07_higher.py --sim    # let the AI play 1000 games

"Higher!" - play a card higher than the top of the table, or pick the whole
table up. First to empty their hand wins. ~40 lines including the rulebook.
"""
import sys

from hearthglyph.cards import GameBuilder, register
from hearthglyph.cards.card import Rank

g = (GameBuilder("Higher!", key="higher")
     .players(2, 4, default=3)
     .hands(6)
     .stock()
     .pile("table", label="Table", layout="fan")
     .rules("Climb the ranks - or eat the pile.",
            Your_turn="""
                Play one card that is [bold]higher[/] than the top card on the table (Aces are high),
                or pick up every card on the table. A 2 can always be played and resets the climb.
                After playing, draw back up to 6 cards while the stock lasts.
            """,
            Winning="The first player with no cards left wins."))


def top_value(ctx):
    top = ctx.top("table")
    return 0 if top is None or top.rank == Rank.TWO else top.rank.high


@g.move("play")
def play(ctx):
    for c in ctx.hand:
        if c.rank == Rank.TWO or c.rank.high > top_value(ctx):
            yield ctx.option(f"Play {c}", cards=[c])


@play.effect
def _(ctx, action):
    ctx.move(action.cards[0], ctx.hand, "table")
    ctx.say(f"{ctx.does('play')} {action.cards[0]}.")
    while len(ctx.hand) < 6 and ctx.pile("stock").cards:
        ctx.draw(1)


@g.move("pick_up")
def pick_up(ctx):
    if ctx.top("table"):
        yield ctx.option(f"Pick up the table ({len(ctx.pile('table'))} cards)", hotkey="u")


@pick_up.effect
def _(ctx, action):
    n = len(ctx.move_all("table", ctx.hand))
    ctx.hand.sort()
    ctx.say(f"{ctx.does('pick')} up {n} cards.")


@g.ai
def _(ctx, actions):
    plays = [a for a in actions if a.kind == "play"]
    return min(plays, key=lambda a: a.cards[0].rank.high) if plays else actions[0]   # play the lowest that fits


@g.end_when
def _(ctx):
    return [i for i in ctx.players_idx if not ctx.hand_of(i).cards] or None


higher = register(g.build())

if __name__ == "__main__":
    if "--sim" in sys.argv:
        from collections import Counter
        wins = Counter()
        for seed in range(1000):
            st = higher.new_game(higher.make_players("A", 2), seed)
            for p in st.players:
                p.is_human = False
            higher.play_out(st)
            wins.update(st.players[w].name for w in st.winners)
        print(dict(wins))
    else:
        from hearthglyph.cards import ui
        ui.run(higher)
