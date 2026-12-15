"""Crazy Eights - built entirely with the GameBuilder DSL."""
from __future__ import annotations

from collections import Counter

from ..builder import GameBuilder
from ..card import Rank, SUITS

g = (GameBuilder("Crazy Eights", key="crazy_eights")
     .players(2, 5, default=3)
     .hands(lambda n: 7 if n == 2 else 5)
     .stock()
     .pile("discard", label="Discard", layout="stack")
     .flip("stock", "discard")
     .recycle("discard", into="stock", keep_top=1)
     .rules(
         "A shedding game: match the top of the discard pile by suit or rank and be the "
         "first to get rid of all your cards. Eights are wild.",
         players="2–5 (you plus 1–4 computer players)",
         Setup="""
             Each player is dealt 7 cards (5 when three or more play). The rest form the stock and
             its top card is turned face up to start the discard pile.
         """,
         Your_turn="""
             Play one card onto the discard pile that matches the top card's [bold]suit[/] or [bold]rank[/].
             - An [bold]8[/] can be played on anything. When you play an 8 you name the suit the next player must follow.
             - If you can't (or don't want to) play, draw from the stock — up to three cards a turn. You may play a card you just drew.
             - After three draws, or when the stock is exhausted, you may pass.
             When the stock runs out, the discard pile (except its top card) is shuffled to form a new stock.
         """,
         Winning="""
             The first player to empty their hand wins the round and scores the cards left in the
             other players' hands: 50 for each 8, 10 for each K/Q/J/10, 1 for an Ace and face value for the rest.
         """,
         Strategy="""
             - Hold your eights until you really need them — they are your escape hatch.
             - When you play an eight, call the suit you hold most of.
             - Watch what suits your opponents draw on: they are probably short of them.
         """,
     ))


def _suit_to_follow(ctx):
    return ctx.data.get("suit") or ctx.top("discard").suit


@g.on_setup
def _setup(ctx):
    ctx.data["suit"] = None
    ctx.data["draws"] = 0


@g.move("play")
def play(ctx):
    top = ctx.top("discard")
    suit = _suit_to_follow(ctx)
    for c in ctx.hand:
        if c.rank == Rank.EIGHT:
            for s in SUITS:
                yield ctx.option(f"Play {c} → call {s.symbol}", cards=[c], value=s)
        elif c.suit == suit or (ctx.data.get("suit") is None and c.rank == top.rank):
            yield ctx.option(f"Play {c}", cards=[c])


@play.effect
def _play(ctx, action):
    card = ctx.move(action.cards[0], ctx.hand, "discard", True)
    ctx.data["suit"] = action.value if card.rank == Rank.EIGHT else None
    ctx.data["draws"] = 0
    extra = f" and call{'' if ctx.me.name == 'You' else 's'} {action.value.symbol}" if card.rank == Rank.EIGHT else ""
    left = len(ctx.hand)
    ctx.say(f"{ctx.does('play')} {card}{extra}." + (" Last card!" if left == 1 else ""))


@g.move("draw")
def draw(ctx):
    if ctx.data["draws"] < 3 and (ctx.pile("stock").cards or len(ctx.pile("discard")) > 1):
        yield ctx.option("Draw a card", hotkey="d", hint="d")


@draw.effect
def _draw(ctx, action):
    got = ctx.draw(1)
    ctx.data["draws"] += 1
    ctx.say(f"{ctx.does('draw')}.")
    if got:
        ctx.state.tell(ctx.player, f"You drew {got[0]}.")
    ctx.stay()


@g.move("pass")
def pass_(ctx):
    if ctx.data["draws"] >= 3 or not (ctx.pile("stock").cards or len(ctx.pile("discard")) > 1):
        yield ctx.option("Pass", hotkey="p", hint="p")


@pass_.effect
def _pass(ctx, action):
    ctx.data["draws"] = 0
    ctx.say(f"{ctx.does('pass')}.")


def card_points(c) -> int:
    if c.rank == Rank.EIGHT:
        return 50
    if int(c.rank) >= 10:
        return 10
    return int(c.rank)


@g.end_when
def _end(ctx):
    for i in ctx.players_idx:
        if not ctx.hand_of(i).cards:
            pts = sum(card_points(c) for j in ctx.players_idx if j != i for c in ctx.hand_of(j))
            ctx.score(i, pts)
            ctx.say(f"{ctx.does('go', i).replace('gos', 'goes')} out and score{'' if ctx.players[i].name == 'You' else 's'} {pts}!")
            return [i]
    return None


@g.ai
def _ai(ctx, actions):
    plays = [a for a in actions if a.kind == "play"]
    suits = Counter(c.suit for c in ctx.hand if c.rank != Rank.EIGHT)
    normal = [a for a in plays if a.cards[0].rank != Rank.EIGHT]
    if normal:
        # shed high cards in the suit we hold most of
        return max(normal, key=lambda a: (suits[a.cards[0].suit], card_points(a.cards[0])))
    eights = [a for a in plays if a.cards[0].rank == Rank.EIGHT]
    if eights:
        best = max(SUITS, key=lambda s: suits[s])
        return next(a for a in eights if a.value == best)
    for kind in ("draw", "pass", "_pass"):
        for a in actions:
            if a.kind == kind:
                return a
    return actions[0]


@g.status
def _status(ctx, viewer):
    suit = _suit_to_follow(ctx)
    called = ctx.data.get("suit")
    lines = [f"[dim]Follow[/]  [bold {'red' if suit.is_red else 'white'}]{suit.symbol} {suit.label}[/]"
             + (" [dim](called)[/]" if called else ""),
             f"[dim]Stock[/]   {len(ctx.pile('stock'))}"]
    for i in ctx.players_idx:
        if i != viewer:
            lines.append(f"[dim]{ctx.players[i].name}[/] holds {len(ctx.hand_of(i))}")
    return lines


CrazyEights = g.build()
