# 14. Making maps

**You'll make** a dungeon for Ashen Deep in the map editor and play it straight away. Then
you'll see the pieces the editor is built from, so you can make editors of your own.

![The map editor with the Drowned Vault open](../images/mapedit.gif)

```sh
hearthglyph mapedit                     # a new map
hearthglyph mapedit my-dungeon.json     # open one
```

## The editor

The left side is the map; the right side tells you what's under the cursor and whether the map
has problems. There are two modes, and `tab` switches between them.

**Tiles.** `b` picks the tile to paint with (type a few letters: `lav` finds lava). Then:

| Key | Does |
|---|---|
| arrows (shift for 5 at a time) | move |
| `space` | paint one tile |
| `r`, move, `space` | paint a rectangle (`R` a hollow one) |
| `l`, move, `space` | paint a line |
| `c`, move, `space` | paint an ellipse (`C` a hollow one) |
| `f` | fill the connected area |
| `s` | spray a scatter of tiles round the cursor |
| `a` | replace every tile like the one under the cursor |
| `m` | mirror painting: left-right, top-bottom, both, off |
| `i` | pick up the tile under the cursor |
| `x` | erase back to floor |
| mouse | click or drag to paint, right-click to pick up, wheel to scroll |

A shape shows where it'll go as you move; `escape` or the same key again cancels it. With mirror
painting on, everything you paint (tiles, strokes, shapes, fills) is copied to the other side,
so a symmetric hall takes half the work. `ctrl+p` → **Mouse draws** chooses what dragging does:
the pencil, a shape, fill or spray.

**Things.** `c` places a chest (choose what's in it), `m` a monster, `e` a named foe that
leads a fight of your choosing, `n` a person with something to say, `t` a sign, and `s`
moves the start, the `@` where you arrive. `p` places a prop and `g` gives the creature or prop
under the cursor one of the map's own sprites (see below). `x` removes whatever is under the
cursor.

**People.** Put the cursor on a person and open `ctrl+p`: **This person looks like…** dresses
them as one of the townsfolk (their portrait in conversation too), **This person sells…** gives
them a shop to keep (Mara's remedies, Orla's forge or Pip's pack), and **This person keeps an
inn…** sets the price of a night: the party wakes up restored, and that's where they come back
if they fall. In the file these are `"look"`, `"shop"` and `"inn"`:

```json
{"type": "npc", "x": 9, "y": 2, "name": "Hollis", "look": "hollis", "inn": 25}
```

**Write this person's conversation…** gives them answers that branch and do things (give, take,
pay, set flags, take on quests, open their shop, start a fight). See
[Conversations](../ADVENTURES.md#conversations) in the adventures guide. **Write this map's
events…** says what happens when the party steps somewhere, arrives, opens a chest, a flag is set
or a named foe falls: lines said, walls opened, a fight ([Events](../ADVENTURES.md#events)).

`ctrl+z` and `ctrl+y` undo and redo everything: painting, placing, the start, the map's name.
`ctrl+p` lists every command, including **Open the Drowned Vault**, **Open the Ember Mine** and **Import** for each area
of Ashen Deep, so you can take an existing map apart.

**F5 plays the map.** You start at the `@` with a fresh party (and a lantern, if the map is
dark). Saving is off, and **Quit to title** in the pause menu brings you back to the editor.

## Problems

The editor checks the map as you go. **Errors** stop it saving: a start inside a wall, a chest
holding an item that doesn't exist, a named foe with no fight. **Warnings** don't: a chest
nobody can reach, a monster on top of another. Locked doors count as passable when checking
what can be reached, since a key opens them.

## The map file

`ctrl+s` saves a JSON file that reads like a picture, one row per line:

```json
{"format": "hearthglyph-map", "version": 1, "key": "vault", "name": "The Drowned Vault",
 "kind": "dungeon", "dark": true, "tier": "deep1", "start": [1, 1],
 "legend": {"#": "wall", ".": "floor", "<": "stairs_up", "~": "water", "H": "bridge"},
 "rows": [
  "############",
  "#<..~~HH~~.#",
  "############"
 ],
 "things": [
  {"type": "chest", "x": 10, "y": 1, "item": "ember_charm"},
  {"type": "monster", "x": 3, "y": 1, "look": "skeleton"}
 ]
}
```

Hand-editing is fine: `hearthglyph.realm.maps.load_map` reports every problem at once, as a
`HearthErrorGroup` of `ValidationError`s. The map format's reference is the docstring of
[`realm/maps.py`](../../hearthglyph/realm/maps.py).

## Your own sprites

Draw something with the sprite editor and save it next to your map:

```sh
hearthglyph spriteedit lamp.json
```

In the map editor, `ctrl+p` → **Add a sprite file…** lists it in the map's `"sprites"` (by its
path from the map's folder, so the two can move together). Then, among things:

- `p` places a **prop**: the sprite just stands there, a lamp on the wall or a statue in a hall.
  Give it words and bumping into it shows them. Props block the way; set `"solid": false` in the
  file for one you can walk over, like a rug.
- `g` on a monster, a named foe or a person draws them with the sprite instead. A monster or
  foe also leads its battle looking like that, so a goblin can become your own imp.

```json
 "things": [
  {"type": "prop", "x": 4, "y": 1, "sprite": "lamp", "text": "The lamp is warm."},
  {"type": "monster", "x": 6, "y": 3, "look": "goblin", "sprite": "imp"}
 ],
 "sprites": {"lamp": "lamp.json", "imp": "art/imp.json"}
```

A sprite can also be written into the map itself (`"imp": {"palette": {...}, "frames": [[...]]}`),
for a map that's one file. The map's sprites join the game's art under the map's name
(`map_vault_lamp`), so a map can never replace the game's own goblin.

## Your own tiles

A sprite can be a tile, too: mossy stone, a rug, a statue, glowing runes. Draw it 8×8 (it's
scaled to each zoom), then in the map editor `b` → **A new tile from a sprite…**: pick the
sprite, name the tile, and say whether it can be walked on. It's at the top of the tile list from
then on, and paints like any other. **This tile joins its neighbours** gives it a dark edge where
it meets other tiles, so a patch of moss reads as one patch, its corners rounded.

```json
"tiles": {"moss": {"sprite": "moss", "name": "Mossy stone", "joins": true},
          "statue": {"sprite": "statue.json", "walkable": false, "glyph": "&"}}
```

A sprite with more than one frame is an animated tile, at its `fps`. Where the sprite is
see-through, its `ground` shows (floor, unless you say otherwise), so a statue stands on the
floor. `see_through: false` makes a tile block sight, and `glyph` and `color` are how it looks on
the character map. The game's own water, lava and bog join up the same way: foam along the shore,
a crust and a glowing rim round lava.

## The Drowned Vault

Ashen Deep's second dungeon was made this way:
[`realm/maps/vault.json`](../../hearthglyph/realm/maps/vault.json). Its entrance is a cave
somewhere on Mirror Lake, marked by a sign. Bring the lantern. Somewhere inside there's a key
for the vault's locked door, and a knight who never left.

The world adds it with a few lines (`_add_vault` in `realm/world.py`): load the map, turn it
into an `Area`, put a cave on the lake, and link the two. It has its own random numbers, so
adding it changed nothing else about the world, or about anyone's saves.

## The Ember Mine

The third dungeon, [`realm/maps/mine.json`](../../hearthglyph/realm/maps/mine.json), was made the
same way and goes in the same way (`_add_mine`, with its own random numbers): a cave in the
Ashen Foothills. At the top is Hollis's waystation, where an innkeeper and a peddler are two
people with an `"inn"` and a `"shop"`. Below are the mine's own monsters (the `mine` tier, with
the Slag Golem), a lava river with one bridge, a key, a strongroom, and the Foreman.

## Your own editors: GridEditor

The editor's map is a `GridEditor`, a toolkit widget for any grid of values: a level, a pixel
sprite, a seating plan.

```python
from hearthglyph.term import GridEditor

grid = GridEditor(32, 16, fill=".", render=lambda v, x, y: (v, "#7ccf6b" if v == "♣" else None))
grid.brush = "♣"
grid.draw(panel(s, None, "Garden"))      # cursor, scrolling, painting and undo are built in
grid.rows()                              # the values, to save however you like
```

| Piece | Does |
|---|---|
| `render(value, x, y)` | `(char, style)` for each cell |
| `overlay(x, y)` | optional: draw something over a cell (the editor shows things this way), or `None` |
| `brush`, `fill` | what painting and erasing put down |
| `set`, `paint_many`, `rect`, `line`, `ellipse`, `flood`, `replace`, `spray`, `resize`, `load` | changes from code, all undoable |
| `mirror`, `tool`, `brush_fn` | mirror painting, what the mouse draws, and a brush that depends on what's there |
| `paint_commands()`, `status()` | every tool as commands for your palette, and a line saying what's in use |
| `history` | its `History`: share one to undo other changes alongside painting |
| `on_change(cells)`, `on_cursor(x, y)` | hooks, for live checks and status lines |
| `cell_width=2` | two columns per cell, for square-looking grids |

Dragging with the mouse paints as you go and becomes a single undo step when you let go.

`ask_text(app, title, prompt, on_submit, validate=...)` is the one-line question the editor uses
for names and signs. A `validate` function that raises a `HearthValueError` keeps the prompt
open with the message shown.
