# 8. A trick-taking game: Whist

**You'll build** Whist: four players in two partnerships, a trump suit revealed by the dealer's
last card, and points for tricks over six. It's about 80 lines, because the trick-taking engine
does the heavy lifting.
**Finished code:** [`examples/t08_whist.py`](../../examples/t08_whist.py)

![Whist at the table](../images/t08-whist.svg)

## What TrickGame already does

`hearthglyph.cards.tricks.TrickGame` (the base of Hearts and Spades) handles:

- dealing the whole deck (removing low cards so it divides evenly for 3, 5 or 6 players)
- **following suit**: the legal cards are the led suit if you have it, otherwise anything
- resolving tricks: the highest trump wins, otherwise the highest card of the led suit
- showing each player's played card and trick count on the table
- dealing the next hand until someone wins the match

You fill in the hooks that make your game different:

| Hook | Default | Whist uses it to… |
|---|---|---|
| `pre_play(st)` | start playing straight away | reveal trumps |
| `trump(st)` | no trumps | return the revealed suit |
| `legal_cards(st, p)` | follow suit | (default is right for Whist) |
| `broken_suit()` | none | (Hearts and Spades use this to stop a suit being led early) |
| `score_hand(st)` | nothing | score tricks over six |
| `is_game_over(st)` | never | first side to 5 points |
| `choose_card(st, p, legal)` | random | a simple partnership AI |
| `pre_play_actions` / `apply_pre_play` | none | (Hearts passes cards, Spades bids) |

## The rules object

```python
from hearthglyph.cards import Player, Rulebook, register
from hearthglyph.cards.tricks import TrickGame


class Whist(TrickGame):
    name = "Whist"
    key = "whist"
    rulebook = Rulebook("Whist", "The classic partnership trick-taking game.")
    target = 5

    def make_players(self, human_name="You", opponents=None):
        return [Player(human_name, True), Player("West"), Player("North"), Player("East")]

    def pre_play(self, st):
        dealer = st.data["dealer"]
        last = st.hand(dealer).cards[-1]           # the dealer's last card names trumps
        st.data["trump"] = last.suit
        st.data.setdefault("score", [0, 0])
        st.phase = "play"
        st.say(f"Trumps are {last.suit.symbol} {last.suit.label}.")

    def trump(self, st):
        return st.data.get("trump")
```

Seats 0 and 2 are partners, as are 1 and 3, so `i % 2` gives a player's side.

## Scoring and the end of the match

```python
    def score_hand(self, st):
        tricks = st.data["tricks"]
        sides = [tricks[0] + tricks[2], tricks[1] + tricks[3]]
        winner = 0 if sides[0] > sides[1] else 1
        st.data["score"][winner] += max(sides) - 6

    def is_game_over(self, st):
        score = st.data["score"]
        if max(score) < self.target:
            return None
        side = 0 if score[0] > score[1] else 1
        return [i for i in range(4) if i % 2 == side]
```

## A partner-aware AI

`TrickGame.current_winning(st, self)` tells you who is winning the trick so far:

```python
    def choose_card(self, st, player, legal):
        winning = TrickGame.current_winning(st, self)
        if winning is None:
            return by_rank(legal)[-1]              # leading: lead high
        if winning[0] == (player + 2) % 4:
            return by_rank(legal)[0]               # partner is winning: play low
        ...                                        # otherwise win as cheaply as possible
```

## Side-panel status

Override `view()` to replace the status lines the table shows beside the cards:

```python
    def view(self, st, viewer):
        v = super().view(st, viewer)
        trump = self.trump(st)
        v.status = [f"[bold]Trumps[/]  {trump.symbol} {trump.label}", ...]
        return v
```

Run `python examples/t08_whist.py --sim` to watch the AI play 200 matches.

## Things to try

- Make it **Oh Hell**: everyone bids an exact number of tricks; score 10 + bid for hitting it exactly.
- Turn off trumps every fourth hand ("no-trumps" rounds).
- Use `pre_play_actions` to let the dealer *choose* trumps instead.

**Next:** [A tiny roguelike](09-roguelike.md).
