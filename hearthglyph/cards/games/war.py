"""War - the simplest possible builder game (no decisions, all rules)."""
from __future__ import annotations

from ..builder import GameBuilder

g = (GameBuilder("War", key="war")
     .players(2)
     .hands("all", layout="hidden", private=False, sort=False, face_up=False)
     .pile("battle0", label="Your card", layout="row")
     .pile("battle1", label="Their card", layout="row")
     .rules(
         "Two players, no decisions, pure luck — the card game every child learns first. "
         "It is included as the smallest example of a game written with the GameBuilder.",
         players="2 (you vs. the computer)",
         How_it_plays="""
             The whole deck is dealt out face down. Each battle, both players turn over their top card;
             the higher card (Aces high) wins both and they go to the bottom of the winner's pile.
         """,
         War="""
             If the two cards tie, it's [bold]war[/]: each player places three cards face down and one face up.
             The higher new face-up card wins every card on the table. Ties repeat the war.
             A player who can't finish a war loses.
         """,
         Winning="Collect all 52 cards. After 600 battles the player holding more cards wins.",
     ))


def _sweep(ctx):
    w = ctx.data.get("pending")
    if w is None:
        return
    pot = []
    for i in (0, 1):
        pot += ctx.pile(f"battle{i}").clear()
    ctx.rng.shuffle(pot)  # random return order prevents endless loops
    hand = ctx.hand_of(w)
    for c in pot:
        hand.cards.insert(0, c)
        hand.face_up.insert(0, False)
    ctx.data["pending"] = None


@g.on_setup
def _setup(ctx):
    ctx.data.update(pending=None, battles=0)


@g.move("battle", "Flip!")
def battle(ctx):
    if ctx.player == 0:
        yield ctx.option("Flip!", hotkey="enter")


@battle.effect
def _battle(ctx, action):
    _sweep(ctx)
    ctx.data["battles"] += 1
    hands = [ctx.hand_of(0), ctx.hand_of(1)]
    piles = [ctx.pile("battle0"), ctx.pile("battle1")]
    wars = 0
    while True:
        if not hands[0].cards or not hands[1].cards:
            loser = 0 if not hands[0].cards else 1
            ctx.data["pending"] = 1 - loser
            break
        cards = [hands[i].draw_to(piles[i], 1, True)[0] for i in (0, 1)]
        a, b = cards[0].rank.high, cards[1].rank.high
        if a != b:
            w = 0 if a > b else 1
            ctx.data["pending"] = w
            n = len(piles[0]) + len(piles[1])
            ctx.say(f"{cards[0]} vs {cards[1]} — {ctx.players[w].name} take{'s' if w else ''} {n} cards"
                    + (f" after {wars} war{'s' if wars > 1 else ''}!" if wars else "."))
            break
        wars += 1
        ctx.say("WAR!")
        for i in (0, 1):
            hands[i].draw_to(piles[i], min(3, max(0, len(hands[i]) - 1)), False)
    ctx.give_turn(0)


@g.end_when
def _end(ctx):
    counts = [len(ctx.hand_of(i)) + (len(ctx.pile("battle0")) + len(ctx.pile("battle1"))
                                      if ctx.data.get("pending") == i else 0) for i in (0, 1)]
    if counts[0] == 0 or counts[1] == 0:
        return [0 if counts[0] else 1]
    if ctx.data["battles"] >= 600:
        return [0 if counts[0] >= counts[1] else 1]
    return None


@g.status
def _status(ctx, viewer):
    return [f"[dim]Your cards[/]  {len(ctx.hand_of(0))}", f"[dim]Their cards[/] {len(ctx.hand_of(1))}",
            f"[dim]Battles[/]     {ctx.data['battles']}"]


War = g.build()
