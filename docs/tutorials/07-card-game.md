# 7. Your own card game: "Higher!"

**You'll build** a shedding game. Each player either plays a card higher than the one on the
table or picks the whole table up, and the first to empty their hand wins. It comes with computer
opponents, a rulebook, mouse play and every card size, without writing any UI code.
**Finished code:** [`examples/t07_higher.py`](../../examples/t07_higher.py)

## How card games work here

A card game is a **rules object** that never touches the screen. It answers four questions:

1. **setup** – who's playing, and where are the cards?
2. **actions** – what can the player to act do right now?
3. **apply** – do one of those actions.
4. **view** – what can a given player see?

The card table, the AI, the tests and `play_out()` simulations all work through those four
questions. So a game written once is playable in the terminal, by computer players and in tests.

You can write a `CardGame` subclass directly (Hold'em, Blackjack and the solitaires do), but the
**GameBuilder** is quicker for most games.

## Describe the table

```python
from hearthglyph.cards import GameBuilder

g = (GameBuilder("Higher!", key="higher")
     .players(2, 4, default=3)        # allowed player counts
     .hands(6)                        # deal 6 cards to each player
     .stock()                         # the rest, face down
     .pile("table", label="Table", layout="fan")
     .rules("Climb the ranks - or eat the pile.",
            Your_turn="""
                Play one card that is [bold]higher[/] than the top card on the table (Aces are high),
                or pick up every card on the table. A 2 can always be played and resets the climb.
            """,
            Winning="The first player with no cards left wins."))
```

`.rules()` writes the **rulebook**. The summary comes first, each keyword becomes a section
(underscores turn into spaces), and markup is allowed. It's what players see when they press `?`,
and it also ends up in the [games reference](../GAMES.md) if you register the game.

Pile layouts decide how a pile is drawn: `row`, `fan` (overlapping), `stack` (top card and a
count), `cascade` (solitaire columns), `hidden` (a card back and a count) and `mini` (one line).

## Moves: options and effects

A move is a **generator** that yields every legal option for the player to act, paired with an
**effect** that performs one:

```python
from hearthglyph.cards.card import Rank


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
```

`ctx` is a helper view of the game. `ctx.hand`, `ctx.top(pile)` and `ctx.pile(name)` read the
table. `ctx.move`, `ctx.move_all` and `ctx.draw` change it. `ctx.say` writes to the log, and
`ctx.does("play")` gives "You play" or "Ash plays".

Passing `cards=[c]` to `option` is what lets the table highlight (and raise) the card a move would
play, and lets players click a card to choose that move.

After an effect, the turn passes to the next player automatically. Call `ctx.stay()` to keep the
turn, or `ctx.give_turn(i)` to choose who's next.

```python
@g.move("pick_up")
def pick_up(ctx):
    if ctx.top("table"):
        yield ctx.option(f"Pick up the table ({len(ctx.pile('table'))} cards)", hotkey="u")


@pick_up.effect
def _(ctx, action):
    n = len(ctx.move_all("table", ctx.hand))
    ctx.hand.sort()
    ctx.say(f"{ctx.does('pick')} up {n} cards.")
```

If no move yields anything, the player passes automatically, so a game can't get stuck.

## Winning, and the computer players

```python
@g.end_when
def _(ctx):
    return [i for i in ctx.players_idx if not ctx.hand_of(i).cards] or None


@g.ai
def _(ctx, actions):
    plays = [a for a in actions if a.kind == "play"]
    return min(plays, key=lambda a: a.cards[0].rank.high) if plays else actions[0]


higher = register(g.build())
```

`end_when` returns the winner indexes, or `None` while the game is still going. The AI receives
the same legal actions a human would, so it can never cheat. Without an `@g.ai`, computer players
pick randomly, preferring anything other than drawing or passing.

`register()` adds the game to the launcher. To open it straight away:

```python
from hearthglyph.cards import ui
ui.run(higher)
```

## Balance it with simulations

Because games don't need a screen, the computer can play thousands of rounds in seconds:

```python
from collections import Counter

wins = Counter()
for seed in range(1000):
    st = higher.new_game(higher.make_players("A", 2), seed)
    for p in st.players:
        p.is_human = False
    higher.play_out(st)
    wins.update(st.players[w].name for w in st.winners)
print(wins)        # roughly even: seat order doesn't decide the game
```

## Checked play

`game.play(state, action)` refuses anything that isn't currently legal with an
`IllegalActionError`, and its hint lists the legal moves. The table always uses `play()`. Use it
too when actions come from outside, such as a network or a replay file.

## Saving and statistics come free

The card table saves an unfinished game after each of your moves and keeps your record in every
game, yours included. A saved game is only the seed and the moves made; resuming deals again from
the seed and replays them. That works for any game whose randomness all comes from `state.rng`
(or `ctx.rng` in a builder game), the way "Higher!" does. Use `random.random()` or the clock
anywhere in a game and a replay comes out differently, so the table drops that save and deals a
new game.

**Next:** [A trick-taking game](08-trick-taking.md).
