# 9. A tiny roguelike

**You'll build** a dungeon crawler. It has a generated dungeon, a dark map that you reveal as you
explore, monsters that chase you, fights resolved by the battle engine, and stairs to escape.
**Finished code:** [`examples/t09_crawler.py`](../../examples/t09_crawler.py)

![The crawler](../images/t09-crawler.svg)

## Generate a dungeon

```python
import random
from hearthglyph.realm import bsp_dungeon

rng = random.Random(3)
dungeon = bsp_dungeon(60, 24, rng)
dungeon.map           # a TileMap: walls, floors and doors
dungeon.rooms         # the rooms (each with .center, .random_cell(rng)...)
dungeon.start         # the centre of a room at one end
dungeon.exit          # the centre of the room farthest (by walking) from the start
```

`bsp_dungeon` splits the space recursively, puts a room in each piece and joins sibling pieces
with corridors, so every room is always reachable. `cave()` makes organic caves instead. Both use
the engine's generators ([procedural generation](../ENGINE.md#procedural-generation)) and turn
what they make into a realm map.

Tiles are plain data looked up by key. Set one by assigning to the map:

```python
area.map[dungeon.exit] = "stairs_down"
```

`tile()` registers your own: `tile("moss", "moss", "\"", "#5e9a4a", walkable=True)`.

## Areas and entities

An `Area` is one map plus the things on it. **Positions live on the entities, never in the map**,
so moving something is a single assignment and the two can never disagree:

```python
from hearthglyph.realm import Entity
from hearthglyph.realm.world import Area, Chase

area = Area("crawl", "The Crawl", dungeon.map, kind="dungeon", dark=True)
for room in dungeon.rooms[1:]:
    area.entities.append(Entity("goblin", "g", "#8fd06a", room.random_cell(rng), "monster",
                                brain=Chase(sight=6, fakeout=0.2)))
```

A **brain** decides where an entity moves. `Chase` heads for the player along an A* path when it
can see them, and sometimes "fakes out" with a random step. If it loses sight of them, it goes to
where it last saw them before giving up. `Wander` drifts, and `Guard` waits
until you come close. A brain is a class with one method, `step(entity, area, target, rng)`, that
returns a direction or `None`.

## Seeing in the dark

```python
visible = area.map.fov(x, y, radius=6)    # symmetric shadowcasting field of view
area.map.explore(visible)                 # remember what has been seen
```

`draw_area()` from `hearthglyph.realm.ui` draws an area. It shows visible cells in full colour,
remembered cells dimmed, and hides everything else:

```python
from hearthglyph.realm.ui import draw_area
from hearthglyph.realm import Vec

draw_area(surface, area, camera_top_left, visible, player_pos)
```

## Moving, bumping and fighting

Movement keys come from `KEY_DIRS`, which maps arrows, WASD and hjkl to directions:

```python
from hearthglyph.realm.geometry import KEY_DIRS

d = KEY_DIRS.get(str(ev))
target = self.pos + d
monster = self.area.entity_at(target, blocking_only=True)
if monster:
    self.fight(monster)
elif self.area.map.walkable(*target):
    self.pos = target
```

Fights use the real battle engine: the same damage formulas, criticals, evasion and elemental
affinities as the full active-time battles in `hearthglyph realm`:

```python
from hearthglyph.realm import Battle, Command, default_party, roll_encounter

foe = roll_encounter("meadow", rng)[0]
battle = Battle(party, [foe], rng)
while not battle.over:
    for ev in battle.execute(Command("attack", hero, [foe])):
        log.add(ev.text)
    if not battle.over:
        battle.execute(Command("attack", foe, [hero]))
```

`execute` returns `BattleEvent`s (damage, misses, knockouts…), each with a ready-made sentence in
`.text`.

## Monsters act in real time

The scene sets `animated = True` and moves monsters in `update`, each on its brain's own timer:

```python
def update(self, dt):
    for e in list(self.area.entities):
        e.timer += dt
        if e.brain and e.timer >= e.brain.interval:
            e.timer = 0
            step = e.brain.step(e, self.area, self.pos, self.rng)
            if step:
                new = e.pos + step
                if new == self.pos:
                    self.fight(e)
                elif self.area.monster_can_enter(new):
                    e.pos = new
```

## Going further

The full adventure, `hearthglyph realm`, is built from the same pieces plus a few more:

- **Overworld screens** that slide when you walk off an edge (`World.screen_at`, `overworld_screen`).
- **Links** between areas for stairs and cave mouths (`World.link`).
- **Keys and locked doors** (`Party.use_key`, the `locked` tile tag).
- A **party** with jobs, levels, equipment and items (`rpg.py`).
- **Active-time battles** with menus, targeting, statuses and rewards (`BattleScene`).
- **People and quests**: `npc(..., quest="key")` gives quests registered with `quest()`; a `QuestLog`
  tracks kills and turn-ins (`quests.py`).
- **Named foes**: `elite(pos, name, glyph, colour, ["goblin", "shaman"], tier)` leads that group into battle.
- **Pixel art**: register a sprite with `sprite("key", rows...)` and give a monster `sprite="key"` (`art.py`),
  or draw a sheet and convert it with `scripts/import_sprites.py`.

Read `hearthglyph/realm/world.py`'s `ashen_deep()` for a complete world definition.

**Next:** [Testing your app](10-testing.md).
