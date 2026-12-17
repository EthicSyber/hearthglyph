# Making an adventure

An adventure is your own game for the realm: maps you paint, sprites you draw, people with
something to say, a foe to beat, all played with the same party, battles and saves as
*Ashen Deep*. It's a folder, so it can be shared as one.

## Start from the sample

```sh
hearthglyph new my-quest --template adventure
hearthglyph play my-quest
```

(**New adventure…** on the Adventures list does the same.) *The Lamplighter's Cellar*, the
adventure this makes, also comes with hearthglyph, so it's always on the list to play.

That writes a small adventure that already works: the village of Wickmoor, a cellar under it
reached through a cave, the Lamplighter with a job for you, a lamp sprite, a chest, a few
monsters, and the Rat King to defeat.

```
my-quest/
  adventure.json      how it all fits together
  village.json        a map (hearthglyph mapedit village.json)
  cellar.json         another
  art/lamp.json       a sprite (hearthglyph spriteedit art/lamp.json)
  README.md
```

Change it with the adventure editor (below), the lamp with `hearthglyph spriteedit
my-quest/art/lamp.json`, or `adventure.json` by hand. `hearthglyph play my-quest` checks
everything before it starts and says exactly what's wrong and where.

## The Adventures list

`hearthglyph adventures` (or **Adventures** on the title screen) lists hearthglyph's own
adventures and every adventure folder you've played or edited, most recent first.

| Key | |
|---|---|
| `enter` | play it |
| `e` | edit it (a built-in adventure is copied to a folder of yours first) |
| `n` | a new adventure from the template, in a folder you choose, opened in the editor |
| `a` | add an adventure folder you have (choose its `adventure.json`) |
| `x` | take it off the list (the folder stays where it is) |

An adventure that can't be played says why, and `e` opens it in the editor to fix.

## The adventure editor

```sh
hearthglyph mapedit my-quest
```

Given a folder, the map editor edits the whole adventure, one area at a time. Everything in the
[map editor tutorial](tutorials/14-maps.md) works, plus:

| Key | |
|---|---|
| `[` `]` | the previous or next area (it offers to save first) |
| `ctrl+o` | go to an area by name |
| `ctrl+n` | a new area: a map file in the folder, added to the adventure |
| `o` (among things) | an exit on the square under the cursor: choose where it leads, then where it arrives |
| `x` (among things) | removes the exit (or thing) under the cursor |
| `F6` | check the whole adventure |
| `F5` | play the whole adventure from the cursor, unsaved changes included |
| `ctrl+s` | save the area's map and `adventure.json` |

Exits show on the map as `»` (or `›` for one way). If the square isn't stairs or a cave yet,
`o` offers to put stairs there first. It arrives on a stairs or cave in the other area, or
anywhere you choose as a one-way exit. **One way / both ways** in the command palette changes it.

The title, intro, start area, starting money, currency and goal are in the command palette
(`ctrl+p`, then type "adventure"). The sidebar shows the adventure's title, its areas (the one
you're in is in brackets), any exit on the square under the cursor, and the adventure's
problems above the map's own.

People can keep a shop or an inn: put the cursor on one and choose **This person sells…** or
**This person keeps an inn…** in the command palette (`"shop"` and `"inn"` in the map file). An
inn's price is in the adventure's own currency; a night restores the party and is where it
wakes if it falls. *Ashen Deep*'s Ember Mine (`hearthglyph mapedit`, then **Open the Ember
Mine**) has both.

## adventure.json

```json
{
 "format": "hearthglyph-adventure",
 "version": 1,
 "title": "The Lamplighter's Cellar",
 "intro": "Shown in a box when a new game starts.",
 "areas": {"village": "village.json", "cellar": "cellar.json"},
 "start": "village",
 "exits": [
  {"from": ["village", 22, 1], "to": ["cellar", 1, 1]}
 ],
 "currency": {"name": "pennies", "one": "penny", "symbol": "¢", "color": "#d8a060"},
 "money": 30,
 "goal": {"defeat": "The Rat King"},
 "sprites": {"lamp": "art/lamp.json"}
}
```

| Field | What it does |
|---|---|
| `title` | the name on the start screen and the victory screen (needed) |
| `intro` | shown when a new game starts |
| `areas` | each area's name and its map file, by its path from the folder (a map can also be written in) |
| `start` | the area you begin in, at that map's `start` |
| `exits` | places joined together, `[area, x, y]` to `[area, x, y]` |
| `currency`, `money` | what the party calls its money, and how much it starts with |
| `goal` | defeating this named foe wins the adventure |
| `sprites` | sprites every area can use (an area's own `sprites` take precedence) |
| `items`, `monsters`, `quests`, `shops`, `encounters` | the adventure's own (see [Your own items, monsters, quests and shops](#your-own-items-monsters-quests-and-shops)) |
| `rules` | numbers in the battle maths to change, like `{"crit_multiplier": 2.0}` ([how battles work out](DAMAGE.md)) |

### Exits

An exit joins two places, both ways unless you add `"one_way": true`. Walking onto stairs or a
cave is what takes you through, so each end must be one of those: `stairs_down` (`>`),
`stairs_up` (`<`) or `cave` (`n`). A one-way exit's far end can be any square you can stand on.

The positions are map squares, counted from 0 at the top left: the map editor shows the one under
the cursor. Arriving on stairs doesn't send you straight back; you have to step off and on again.

Areas no exit leads to get a warning (they're probably a mistake, but the adventure still plays).

### The goal

`goal` names a foe placed in one of the maps as a **named foe** (an `elite`, `e` in the map
editor). Beating them shows the victory screen. Without a goal, the adventure is played for its
own sake.

## Your own items, monsters, quests and shops

An adventure can have things the game doesn't: write them in `adventure.json` and use them by
name, as you would the game's own, in chests, shops, conversations, quests, fights and maps. In
the adventure editor, `ctrl+p` → **The adventure's items…** (and statuses, abilities, monsters,
quests, shops and encounter tables) writes each part with problems listed as you type. The sample
adventure has a Cellar Rat drawn in the sprite editor that gnaws (a wound that keeps bleeding),
Lamp Oil it sometimes drops, a quest from the Lamplighter to thin the rats out (he pays, and
teaches the party Lamplight), and his cupboard, which sells a spear once the rats are dealt with.

```json
"items": {
  "lamp_oil": {"name": "Lamp Oil", "kind": "consumable", "description": "Restores 25 HP.",
               "heal": 25, "price": 12},
  "rat_spear": {"name": "Rat Spear", "kind": "weapon", "description": "+4 ATK", "stats": {"atk": 4},
                "dtype": "pierce", "price": 90}},
"monsters": {
  "cellar_rat": {"name": "Cellar Rat", "sprite": "rat", "glyph": "r", "color": "#a08060",
                 "stats": {"hp": 28, "atk": 11, "defense": 5, "mag": 2, "res": 4, "spd": 14, "luck": 6},
                 "abilities": ["attack", "attack", "bite"], "affinities": {"blunt": "weak", "fire": "weak"},
                 "dtype": "pierce", "exp": 7, "money": 3, "drops": [["lamp_oil", 0.3]], "steal": "lamp_oil"}},
"quests": {
  "rats": {"title": "Rat Catcher", "giver": "The Lamplighter", "goal": {"defeat": "cellar_rat", "count": 3},
           "offer": "Thin out the rats…", "waiting": "Three rats.", "thanks": "Good riddance.",
           "after": "Quieter already.", "money": 20, "exp": 20, "items": [["lamp_oil", 2]]}},
"shops": {
  "lamplighter": {"name": "The Lamplighter's Cupboard", "keeper": "The Lamplighter",
                  "greeting": "Oil, wicks, and a spear I won't be needing.",
                  "stock": ["potion", "lamp_oil", ["rat_spear", "rats"]], "buys": ["consumable"],
                  "sell_rate": 0.5, "locked_note": "The spear's for whoever deals with the rats."}},
"encounters": {
  "cellar": {"scale": 1.0, "groups": [[3, ["cellar_rat"]], [2, ["cellar_rat", "cellar_rat"]]]}}
```

**Items.** `kind` is `consumable`, `weapon`, `armor`, `accessory` or `key`. Things you use can
`heal`, restore `mp`, `revive` (a share of HP, 0 to 1), cure statuses (`"cures": ["poison"]`),
do `damage` of an `element`, or cause a `status`, on their `target` (`ally`, `allies`, `enemy`,
`enemies` or `ally_dead`). Gear has `stats` (`{"atk": 4}`); a weapon's `dtype` is how it hits,
and `"ranged": true` makes it reach the back row ([rows](DAMAGE.md#rows)).
`price` is what a shop asks.

**Monsters.** `stats` gives all of hp, atk, defense, mag, res, spd and luck. `abilities` are the
game's (attack, bite, maul, ember_breath…), chosen from at random. `affinities` say `weak`,
`resist`, `immune` or `absorb` for elements, attack types and `physical`
([how battles work out](DAMAGE.md)). A monster looks like one of the game's (`"look": "bat"`)
or is drawn with one of the adventure's `sprites` (`"sprite": "rat"`); `glyph` and `color` are
how it shows on the character map. `ai` is `basic`, `healer`, `boss` or `clever` (heals a badly hurt
ally, hits a hero's weakness); `"row": "back"` stands it in the back row; `tactics`, `phases` and `reactions` say more
([How monsters fight](#how-monsters-fight)). Drops are
`[item, chance]`.

**Quests.** The goal is `{"defeat": monster, "count": n}`, `{"slay": "a named foe"}` or
`{"find": key_item}`. Someone gives it with `"quest": "rats"` on them, or in a conversation with
`{"quest": "rats"}` and hands it in with `{"quest": "rats", "do": "turn_in"}`.

**Shops.** `stock` lists what it sells, at the items' prices: an item, or `[item, quest]` for one
held back until that quest is done (`locked_note` is said meanwhile). It buys back the kinds of
item in `buys` (`consumable`, `weapon`, `armor`, `accessory`, `key`) at `sell_rate` of the
price. A person keeps it with `"shop": "lamplighter"` on them in the map (their conversation
then offers to trade, unless it opens the shop itself), or a conversation or event opens it
with `{"shop": "lamplighter"}`.

**Statuses and abilities.** Monsters can use the adventure's own abilities, and abilities, items
and tactics its own statuses:

```json
"statuses": {
  "gnawed": {"name": "Gnawed", "color": "#c86a5a", "description": "Bleeding a little each turn.",
             "hp": -0.04}},
"abilities": {
  "gnaw": {"name": "Gnaw", "kind": "physical", "target": "enemy", "scale": "light", "dtype": "pierce",
           "status": "gnawed", "chance": 0.4, "status_turns": 3},
  "lamplight": {"name": "Lamplight", "kind": "magic", "target": "enemies", "scale": "light",
                "element": "holy", "mp": 5, "description": "A lamp's glow, turned on the dark."}}
```

| A status's field | What it does |
|---|---|
| `name`, `color`, `description` | how it shows |
| `hp`, `mp` | a share of the maximum gained each turn, from −1 to 1 (−0.1 loses a tenth) |
| `stats` | multiplies stats: `{"atk": 1.3, "defense": 0.7}` (atk, defense, mag, res, spd, luck) |
| `speed` | multiplies how fast their time comes round (0.5 is as slow as Slow) |
| `skip` | they lose their turns; with `wake`, until something hits them |
| `taken` | multiplies the damage they take: `{"physical": 0.5, "magic": 1.5}` |
| `harmful` | false for a good one (it's "gained", not "afflicted"); bosses shrug off harmful `skip` |

An ability's fields are the game's own (see [what an ability can say](DAMAGE.md#what-an-ability-can-say)):
`kind` is `physical`, `magic`, `heal`, `revive`, `status` or `steal`, and `target` one of `enemy`,
`enemies`, `enemy_row`, `enemy_spread`, `ally`, `allies`, `self` or `ally_dead`. Heroes learn one
in a conversation or an event: `{"learn": "lamplight"}` teaches the whole party, and
`{"learn": "lamplight", "who": "Wren"}` one hero (or every hero with that job, like `"mage"`).

**Encounters.** A table of groups by weight is a tier: a map whose `"tier"` names it has its
wandering monsters fight with groups from it, at its `scale`. A monster on the map can name its
own fight instead: `{"type": "monster", "x": 13, "y": 2, "look": "goblin", "encounter": ["goblin", "cellar_rat"]}`.

The names are the adventure's own, so they can't be any of the game's. Everything is checked
when the adventure loads, and while you edit it.

## How monsters fight

A monster on its turn picks one of its abilities at random, unless its **tactics** say otherwise:
rules tried in order, the first whose condition holds (and whose `chance` comes up) being used.
**Phases** change it as it's worn down, and **reactions** answer when it's hit. Ashmaw has two
phases, and snaps at whoever freezes him.

```json
"tactics": [
  {"if": {"ally_hp_below": 0.3}, "use": "dark_mend", "on": "weakest_ally"},
  {"if": {"hero_weak_to": "ice"}, "use": "night_chill", "on": "weak_hero"},
  {"if": {"every": 3}, "use": "screech", "on": "random_hero", "chance": 0.7}
],
"phases": [
  {"at": 0.5, "say": "The Foreman's core glows red!", "stats": {"atk": 1.2}, "status": "haste",
   "abilities": ["attack", "maul"], "tactics": [{"use": "maul", "on": "weakest_hero"}], "summon": ["golem"]}
],
"reactions": [
  {"when": "physical", "use": "attack", "on": "attacker", "chance": 0.3, "say": "Slag sprays back!"},
  {"when": "ally_down", "use": "maul", "say": "It howls for its fallen kin."}
]
```

| Tactics condition | holds when |
|---|---|
| `{"hp_below": 0.5}`, `{"hp_above": 0.5}` | its own HP is below or above that share |
| `{"ally_hp_below": 0.3}` | one of its side (itself too) is that hurt |
| `{"hero_hp_below": 0.3}` | one of the party is |
| `{"hero_weak_to": "fire"}` | one of the party is weak to that element or attack type |
| `{"allies_below": 2}`, `{"heroes_below": 3}` | fewer than that many of its side, or of the party, still stand |
| `{"hero_lacks": "poison"}` | one of the party doesn't have that status yet |
| `{"self_has": "haste"}`, `{"self_lacks": "protect"}` | it has, or hasn't, a status |
| `{"every": 3}`, `{"turn_at_least": 4}` | every third turn of its own; from its fourth on |
| `{"phase": 1}` | it has reached that phase |

`on` picks the targets: `random_hero`, `weakest_hero` (least HP), `strongest_hero`, `weak_hero`
(weak to what the ability hits with), `all_heroes`, `self`, `weakest_ally`, `all_allies`; without
it, the ability's own targeting decides. A rule whose ability it hasn't the MP for, or has no
target for, is passed over.

A **phase** begins the first time its HP falls to `at` (a share) or below: it says `say`, gains
`status`, multiplies its `stats` (atk, defense, mag, res, spd, luck), takes the phase's
`abilities` and `tactics` instead of its own, and `summon`s monsters to its side (up to five in
all). Phases come in order, each lower than the last.

A **reaction** happens at once, outside its turn and for no MP, when it's hit (`"when": "hit"`),
hit by a physical blow or a spell (`physical`, `magic`), by an element or attack type (`fire`,
`blunt`…), or when one of its side falls (`ally_down`). `on` is `attacker` (whoever hit it, or
felled its ally) or any target above. Reactions never set off other reactions.

## Events

Things can happen when the party gets somewhere. In a map file, `"events"` lists them; in the map
editor, **Write this map's events…** (`ctrl+p`) writes them with problems listed as you type,
starting from one on the square under the cursor. The sample cellar has three: a line when you
arrive, the Rat King's taunt when you come through the door (with the screen shaking), and a
note under the potions in the chest.

```json
"events": [
  {"when": {"enter": true}, "do": {"say": "Something skitters in the dark."}},
  {"when": {"step": [10, 1, 1, 6]}, "if": {"not": {"defeated": "The Rat King"}},
   "do": [{"say": ["Who comes?", "It's MINE."], "who": "The Rat King"}, {"shake": 0.4}]},
  {"when": {"open": [3, 6]}, "do": [{"say": "A click, somewhere."}, {"tile": "floor", "at": [9, 7]}]},
  {"when": {"flag": "lever_pulled"}, "do": {"tile": "door_open", "at": [12, 2]}}
]
```

| `when` | happens |
|---|---|
| `{"step": [x, y]}` | when the party steps on that square (`[x, y, width, height]` for an area) |
| `{"enter": true}` | when the party arrives in the area (or starts there) |
| `{"open": [x, y]}` | when the chest there is opened |
| `{"flag": "name"}` | when the flag becomes set (by a conversation, or another event) |
| `{"defeated": "The Rat King"}` | when that named foe falls |

`if` takes the same conditions as conversations. An event happens once, unless it says
`"once": false`. `do` runs its actions in order; every effect a conversation has works (`set`,
`give`, `take`, `pay`, `earn`, `heal`, `quest`, and `shop`, `inn` and `fight`, which come after
the lines are read), and events have these too:

| action | does |
|---|---|
| `{"say": "text"}` or a list of lines | shows them, a box at a time; `"who"` names the speaker, whose portrait shows if they're in the area |
| `{"tile": "floor", "at": [x, y]}` | changes a square: a wall opens, a bridge appears |
| `{"remove": "name"}` | takes someone or something off the map |
| `{"teleport": [x, y]}` | moves the party in this area (`["area", x, y]` for another) |
| `{"shake": 0.5}` | shakes the screen, from 0 to 1 |

## Conversations

People can do more than say their lines: a **conversation** branches on your answers, and the
answers can do things. In the map editor put the cursor on a person and choose **Write this
person's conversation…** (`ctrl+p`). It opens with what they already say and a question with two
answers to build on; problems are listed as you type, `ctrl+t` tries it with a fresh party, and
`ctrl+s` keeps it.

```json
{"start": "hello",
 "nodes": {
   "hello": {"say": "Lost, are you, {hero}? The mine's no place for a little flame.",
             "choices": [
               {"text": "What happened down there?", "go": "story"},
               {"text": "I could use a hand. (20)", "do": [{"pay": 20}, {"give": "potion", "count": 2}],
                "go": "thanks"},
               {"text": "Back off!", "do": {"fight": ["goblin", "goblin"], "won": "beat_the_guard"}},
               {"text": "Goodbye."}]},
   "story": {"say": ["The Foreman woke.", "Nobody's come up since."], "do": {"set": "heard_story"},
             "next": "hello"},
   "thanks": {"say": "Take these. And mind the lava."}}}
```

A node `say`s a line, or a list of them as paragraphs, then offers its `choices`. A node without
choices goes on to `next` when you continue, or ends there. An answer goes where its `go` says,
or ends the conversation without one. `branch` moves you on as soon as you arrive: the first
entry whose `if` holds wins, so `"branch": [{"if": {"met": true}, "go": "again"}]` greets someone
coming back differently. `{name}`, `{hero}`, `{money}` and `{currency}` are filled in.

**Conditions** (`if`, on an answer or a branch; a dict whose every key must hold, or a list):

| condition | holds when |
|---|---|
| `{"flag": "heard_story"}` | the flag is set (`"is": value` for a particular value) |
| `{"item": "potion", "count": 2}` | the party has that many |
| `{"money": 20}` | the party has that much |
| `{"quest": "foreman", "is": "active"}` | the quest is `new`, `active`, `ready` (to hand in) or `done` |
| `{"level": 5}` | someone in the party has reached that level |
| `{"defeated": "The Rat King"}` | the party has beaten that named foe |
| `{"met": true}` | you've talked to this person before |
| `{"seen": "story"}` | you've seen that node of theirs before |
| `{"not": ...}`, `{"any": [...]}`, `{"all": [...]}` | the obvious |

An answer that pays or takes something is only offered when the party can.

**Effects** (`do`, on an answer or a node; one or a list): `{"set": "flag"}` (or
`{"set": {"flag": value}}`), `{"clear": "flag"}`, `{"give": "potion", "count": 2}`,
`{"take": "small_key"}`, `{"pay": 20}`, `{"earn": 20}`, `{"heal": true}`, `{"quest": "foreman"}`
to take one on and `{"quest": "foreman", "do": "turn_in"}` to hand it in, and `{"learn": "lamplight"}`
to teach the party an ability (`"who"` for one hero). Three end the
conversation and open something: `{"shop": true}` (their shop, or a shop's key), `{"inn": 25}`,
and `{"fight": ["goblin", "goblin"], "won": "flag"}`, which sets the flag if the party wins.
Flags are kept in the save. Someone who keeps a shop or an inn but whose conversation never opens
it offers it first thing, as people without a conversation do.

A conversation can be written in the person (`"dialogue": {...}`) or once in the map's
`"dialogues"` and named (`"dialogue": "hollis"`). Hollis, in the Ember Mine, has one: his quest,
the inn, and a round for the old miners.

## Playing and saving

```sh
hearthglyph play my-quest
```

The start screen offers Continue, New game and Load game, like *Ashen Deep*'s. Each adventure
keeps its own saves (they don't mix with *Ashen Deep*'s or with each other's), and a save
remembers which folder it came from. Saves are kept by where the folder is, so moving the folder
starts it afresh.

## From code

```python
from hearthglyph.realm.adventure import load_adventure, check_adventure, build_world
from hearthglyph.realm.ui import Adventure, run

data = load_adventure("my-quest")          # raises with every problem if it can't be played
print(check_adventure(data))               # warnings, too
adv = Adventure(seed=7, source="my-quest")  # a play-through
run(source="my-quest")                     # the start screen
```
