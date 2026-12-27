# __TITLE__

A deckbuilder made with [hearthglyph](https://github.com/EthicSyber/hearthglyph). The warden
goes into the Thorn Wood with nine cards and a lantern, climbs a branching path to the Briar King,
and builds her deck along the way.

```sh
python game.py              # play
python game.py --check      # what's wrong with deck.json or the pictures, if anything
pytest                      # the tests: the deck, the pictures, and a whole climb played through
```

Keys: ←→ pick a card (or a foe), enter plays it, `e` ends the turn, `d` shows your deck, `m`
changes how pictures are drawn, esc leaves (the climb is kept between places).

## How it plays

Each turn you have three energy and five cards. Attacks hurt, skills guard and help, and powers
stay with you for the rest of the fight. The foes show what they'll do next. Win a fight and
take one of three cards; beat an elite and take one of two arms as well, things carried into
every fight. Rests heal or upgrade a card, shops sell cards and arms, shrines upgrade a card or
take one out for free, and forges upgrade cards (twice) and temper arms for coin.

## The deck: deck.json

Everything the game is made of is in `deck.json`:

- `title`, `hp` and `gold` to start with, `energy` a turn, `hand` size, `floors` to climb, and
  `deeper` (how much tougher foes get each floor: 0.05 adds a twentieth of their health).
- `starter`: the cards you start with, by key; `starter_arms`: the arms.
- `cards`: each has a `key`, `name`, `cost`, `kind` (attack, skill or power), `rarity`
  (starter, common, uncommon, rare), `art` (its picture), `effects`, and `upgrade` (what
  changes when it's upgraded; a second upgrade grows it again, or give `upgrade2`). `exhaust`
  makes it go for the rest of the fight once played.
- `arms`: each has `when` it acts (`fight`, `turn` or `win`) and up to three `tiers`.
- `foes`: `hp` (a number, or [least, most]), `moves` taken in turn (or `"pattern": "random"`).
- `encounters`: the `battle`, `elite` and `boss` fights, each a list of foe keys.

A card's effects (and a move's, or an arm's) are a list of small steps:

| step | what it does |
|------|--------------|
| `{"do": "damage", "n": 6}` | hits for 6 (`"times": 3` three times; `"to": "all"` or `"random"`) |
| `{"do": "block", "n": 5}` | 5 block, taken off damage before health until your next turn |
| `{"do": "draw", "n": 2}`, `{"do": "energy", "n": 1}` | more cards, more energy |
| `{"do": "heal", "n": 4}`, `{"do": "lose", "n": 2}`, `{"do": "gold", "n": 10}` | health back, health lost, coin |
| `{"do": "status", "status": "burn", "n": 3}` | a status (`"to": "self"`, `"all"`) |

The statuses: `charge` (+1 damage a hit), `exposed` (takes half as much again), `drained`
(deals a quarter less), `burn` (loses that much at the end of its turn, then one less), and
`spikes` (whoever hits it takes that much back). Run `python game.py --check` after a change:
it names any mistake and where it is.

## The pictures: pictures/

Each card, arm and foe names its picture with `art`, a sprite in `pictures/`
(`"art": "wolf"` is `pictures/wolf.json`), and `warden.json` is the hero. Several can share a
picture. Draw or change one in the sprite editor:

```sh
hearthglyph spriteedit pictures/wolf.json
```

A sprite with several frames plays them in turn (the wisp flickers). Foes are drawn facing left,
towards the warden. The wood behind the fights is drawn in code in `backdrop.py`.

## The words

The start screen, the map's name, the places and the endings are the `WORDS` in `game.py`.
