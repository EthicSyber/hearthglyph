"""Go Fish - built with the GameBuilder, with an AI that remembers what you asked for."""
from __future__ import annotations

from collections import Counter

from ..builder import GameBuilder
from ..card import Rank

g = (GameBuilder("Go Fish", key="go_fish")
     .players(2, 5, default=3)
     .hands(lambda n: 7 if n <= 3 else 5)
     .stock(label="Pond")
     .rules(
         "Collect sets of four (books) by asking other players for cards. Most books wins.",
         players="2–5 (you plus 1–4 computer players)",
         Setup="Each player gets 7 cards (5 with four or more players). The rest is the pond.",
         Your_turn="""
             Ask any other player for a rank you already hold — "Ash, do you have any 7s?"
             - If they have any, they must give you [bold]all[/] of them and you ask again.
             - If not, they say [bold]Go Fish[/] and you draw from the pond. If you draw the rank you asked
               for, you show it and go again; otherwise your turn ends.
             - If your hand is empty you draw from the pond; if the pond is empty too, you're out of the round.
         """,
         Books="Whenever you hold all four cards of a rank, they are laid down as a book automatically.",
         Winning="The game ends when all 13 books are made. The player with the most books wins.",
         Strategy="""
             - Remember what others ask for — it tells you what they hold.
             - Ask for ranks you hold several of.
             - The computer players have a memory, so they will come after ranks you asked about!
         """,
     ))


def _books(ctx, i: int) -> list[Rank]:
    return ctx.data["books"][i]


def _lay_books(ctx, i: int) -> None:
    hand = ctx.hand_of(i)
    counts = Counter(c.rank for c in hand)
    for rank, n in counts.items():
        if n == 4:
            for c in [c for c in hand.cards if c.rank == rank]:
                hand.remove(c)
            ctx.data["books"][i].append(rank)
            ctx.say(f"{ctx.players[i].name} lay{'' if ctx.players[i].name == 'You' else 's'} down a book of {rank.word}s!")


@g.on_setup
def _setup(ctx):
    ctx.data["books"] = {i: [] for i in ctx.players_idx}
    ctx.data["memory"] = {i: set() for i in ctx.players_idx}   # ranks each player is known to hold
    for i in ctx.players_idx:
        _lay_books(ctx, i)


@g.move("ask")
def ask(ctx):
    ranks = sorted({c.rank for c in ctx.hand}, key=int)
    for j in ctx.opponents:
        if not ctx.hand_of(j).cards:
            continue
        for r in ranks:
            yield ctx.option(f"Ask {ctx.players[j].name} for {r.word}s", cards=[c for c in ctx.hand if c.rank == r],
                             target=f"hand{j}", value=(j, r))


@ask.effect
def _ask(ctx, action):
    j, rank = action.value
    me = ctx.player
    asker, target = ctx.me.name, ctx.players[j].name
    ctx.data["memory"][me].add(rank)
    got = [c for c in ctx.hand_of(j).cards if c.rank == rank]
    if got:
        for c in got:
            ctx.move(c, ctx.hand_of(j), ctx.hand, True)
        ctx.data["memory"][j].discard(rank)
        ctx.say(f"{asker} ask{'' if asker == 'You' else 's'} {target} for {rank.word}s — got {len(got)}!")
        ctx.hand.sort()
        _lay_books(ctx, me)
        ctx.stay()
        return
    ctx.say(f"{asker} ask{'' if asker == 'You' else 's'} {target} for {rank.word}s — Go Fish!")
    drawn = ctx.draw(1, "stock")
    ctx.hand.sort()
    if drawn and drawn[0].rank == rank:
        ctx.say(f"{asker} fished the {rank.word.lower()} and go{'es' if asker != 'You' else ''} again.")
        _lay_books(ctx, me)
        ctx.stay()
        return
    _lay_books(ctx, me)


@g.move("draw")
def draw(ctx):
    if not ctx.hand.cards and ctx.pile("stock").cards:
        yield ctx.option("Draw from the pond (empty hand)", hotkey="d")


@draw.effect
def _draw(ctx, action):
    ctx.draw(1, "stock")
    ctx.stay()


@g.move("pass")
def pass_(ctx):
    if not ctx.hand.cards and not ctx.pile("stock").cards:
        yield ctx.option("Pass (out of cards)")


@pass_.effect
def _pass(ctx, action):
    pass


@g.end_when
def _end(ctx):
    books = ctx.data["books"]
    if sum(len(b) for b in books.values()) < 13:
        return None
    most = max(len(b) for b in books.values())
    for i in ctx.players_idx:
        ctx.players[i].score = len(books[i])
    return [i for i in ctx.players_idx if len(books[i]) == most]


@g.ai
def _ai(ctx, actions):
    asks = [a for a in actions if a.kind == "ask"]
    if not asks:
        return actions[0]
    mem = ctx.data["memory"]
    counts = Counter(c.rank for c in ctx.hand)
    # someone asked for a rank we hold: they have it
    known = [a for a in asks if a.value[1] in mem[a.value[0]]]
    if known:
        return max(known, key=lambda a: counts[a.value[1]])
    best_rank = max(counts, key=lambda r: (counts[r], ctx.rng.random()))
    pool = [a for a in asks if a.value[1] == best_rank]
    return max(pool, key=lambda a: (len(ctx.hand_of(a.value[0])), ctx.rng.random()))


@g.status(replace=True)
def _status(ctx, viewer):
    books = ctx.data["books"]
    lines = []
    for i in ctx.players_idx:
        b = books[i]
        tag = " ".join(r.label for r in b)
        turn = "  ◀" if i == ctx.player and not ctx.state.over else ""
        lines.append(f"[bold]{ctx.players[i].name:<7}[/] {len(b)} book{'s' if len(b) != 1 else ''}{turn}"
                     + (f" [dim]{tag}[/]" if tag else ""))
    lines.append(f"[dim]Pond[/]    {len(ctx.pile('stock'))}")
    return lines


GoFish = g.build()
