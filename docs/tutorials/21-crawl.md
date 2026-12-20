# 21. A first-person crawl of your own

**You'll build** the Lamplit Cellar. The cellar under the lamp office has gone dark. You walk it
in first person, find its three lamps and light them, and each one brightens its room. When the
last is lit, the iron gate to the stair grinds open. Moths come for the light. Along the way,
you use:
- a dungeon drawn as text;
- characters of your own, with their own pictures;
- a creature of your own;
- a door that only the game can open;
- a best time kept between plays;
- the dungeon editor, playing what you paint.

The finished program is [`examples/t21_cellar.py`](../../examples/t21_cellar.py).

```sh
python examples/t21_cellar.py
python examples/t21_cellar.py --edit
```

Everything here comes from `hearthglyph.engine`: [First person](../ENGINE.md#first-person-sectors)
in the engine's guide covers it in more depth. For a whole game to start from,
`hearthglyph new my-crawl --template dungeon` makes one with two dungeons and achievements, and
Ember Crypt (`hearthglyph crypt`) is a bigger one, with a boss. This tutorial builds a smaller
game from the pieces, so you can see what each one does.

## Keys in first person

You walk with ↑ ↓ and turn with ← →, so walking and turning at once means holding two keys.
Terminals that send key releases (kitty, Ghostty, WezTerm, Alacritty, and iTerm2 with "Apps can
change how keys are reported" on) do that exactly. Apple Terminal only repeats the last key
pressed. There, hearthglyph keeps walking for a moment after you start turning, then stops, so
press ↑ again to walk on. [Held keys](../ENGINE.md#held-keys) says more.

## The dungeon is text

```python
LEVEL = """\
; name: The Lamplit Cellar
; light: dark
; intro: Three lamps to light, and the gate to the stair will open.
##########################
#@....#.........#....l...#
#.....D....m....D........#
#..l..#.........#......m.#
#.....#..o...o..####D#####
###D###.........#........#
#.....######G####...m....#
#.h...#.........#........#
#.....#....E....#...l....#
##########################
"""
```

Each character is a square of the cellar seen from above, two paces across. `#` is wall and `.`
floor, `D` a door, `o` a barrel, `h` a heart, `@` where you start and `E` the way out. The `;`
lines on top are details:
- the name;
- how much `light` there is (bright, dim or dark), which also sets how far you can see;
- an `intro` shown as you start.

`l`, `m` and `G` aren't the engine's own characters. They're this game's, and they come next.

`build_dungeon(LEVEL)` turns the text into rooms with floors and ceilings, doors that open, a
lift if there is one, and the things standing about. `check_dungeon` says what's wrong. It warns
if the way out can't be reached, if a locked door has no key, or if a lift has nowhere to go.

## Characters of your own

A character's meaning is an entry in a *legend*. The engine's is `DUNGEON_LEGEND`, and a game
copies it and adds its own:

```python
LEGEND = {
    **DUNGEON_LEGEND,
    "l": {"thing": "lamp", "under": ".", "data": {"lamp": True}, "look": (LAMP_DARK, LAMP_PALETTE, 0.5, 0.6, 4.0)},
    "m": {"thing": "moth", "under": ".", "data": {"creature": "moth"},
          "look": (MOTH_FRAMES["walk"], MOTH_PALETTE, 0.6, 1.0, 10.0)},
    "G": {**DUNGEON_LEGEND["."], "name": "gate", "door": True, "shut": True, "wall_texture": "iron"},
}
```

A **thing** (`"thing"`) stands on a floor:
- `"under"` says which floor it stands on, though a thing among other floors stands on theirs, so
  a key surrounded by ledge is up on the ledge.
- `"look"` gives its pictures: frames of rows of palette letters (`.` is see-through), the
  palette, its width, how high it floats and how fast its frames turn.
- `"data"` is whatever the game wants to find it by later.

The gate is a **room** made from a floor's entry (`**DUNGEON_LEGEND["."]`) with `"door": True`.
On its own that's a door anyone can open with space. `"shut": True` makes it one only the game
can open. (`"key": "gold"` would make it a locked door that opens for whoever carries the gold
key, which is what `d` is.)

The dungeon editor shows a `Brush` for each character, so the new ones get theirs:

```python
BRUSHES = DUNGEON_BRUSHES + (Brush("l", "a lamp to light", "ı", "bold #ffd040"),
                             Brush("m", "a moth", "m", "bold #c8b890"),
                             Brush("G", "the gate (opens when every lamp is lit)", "▦", "#9a9aa8"))
```

## A creature of your own

```python
MOTH = Kind("moth", MOTH_FRAMES, MOTH_PALETTE, width=0.6, hp=12, speed=3.6, damage=5, reach=1.2, sight=12,
            cooldown=0.8, fly=1.0, fps=10, radius=0.25)
```

A `Kind` is everything about a creature:
- its pictures for walking, attacking and lying dead;
- its hit points, speed and damage;
- how close it has to be to strike (`reach`);
- how far it sees, and how long it takes between strikes;
- how high it flies.

A creature that throws sparks instead has `throws=` (how fast they fly) and `keep_away=`.
Creatures only come for you when they can *see* you: walls, closed doors, floors and ceilings get
in the way (`can_see`). After a while out of sight, they give up.

## The game

```python
class Cellar(Crawl):
    def __init__(self, text=LEVEL, back=None, stats=None):
        self.best = stats if stats is not None else Stats("lamplit-cellar", save=back is None)
        super().__init__(text, back=back, legend=LEGEND, creatures={**CREATURES, "moth": MOTH},
                         on_finish=self.out)
```

`Crawl` is the whole first-person game:
- walking, turning and looking;
- doors (space) and lifts;
- a swing (x) and ember bolts (z), which cost embers that come back slowly;
- hearts and ember flasks;
- falling and trying again;
- a run of dungeons one after another, if you give it a list.

You hand it your legend and your creatures. `back` is set when the editor plays the cellar; then
the game goes back to the editor when you leave instead of closing.

`restart` runs at the start, and again if you fall, so that's where the lamps are found:

```python
def restart(self):
    super().restart()
    self.lamps = [t for t in self.dungeon.things if t.data.get("lamp")]
    self.lit = 0
```

## Lighting the lamps

Space opens doors, and here it lights lamps first:

```python
def handle(self, ev):
    if str(ev) in ("space", "e") and self.light():
        return True
    return super().handle(ev)

def light(self):
    you = self.you
    for lamp in self.lamps:
        ...                                   # a dark lamp near you and in front of you
            lamp.data["lit"] = True
            lamp.frames, lamp.fps = [list(f) for f in LAMP_LIT], 6.0
            room = self.dungeon.level.sector_at(lamp.x, lamp.y)
            for s in [room, *self.dungeon.level.neighbours(room)]:
                sec = self.dungeon.level.sectors[s]
                sec.light = min(1.0, sec.light + 0.35)
            if self.lit == len(self.lamps):
                self.machines.start("gate 1")
```

A thing is a `Thing`, so lighting a lamp swaps its frames. Every square of the dungeon is a
*sector* with its own `light`, so brightening the lamp's sector and the ones beside it lights
the room around it. The gate's tag is `"gate 1"`: doors are named from their legend `name`
and numbered in reading order, and touching cells of one door move together.
`self.machines.start` opens it.

Trying the gate before then says whatever `locked` gives back:

```python
def locked(self, key):
    return "The gate won't move. Light the lamps first." if key is None else super().locked(key)
```

## A best time

```python
def out(self, seconds, run):
    if self.best.best("time", round(seconds, 2), lower=True):
        self.say(f"Out in {seconds:.1f} s: your best yet!")
    self.best.save()
```

`on_finish` hears the time and the run's numbers: what you put down, how much you were hurt, and
how many bolts you cast. `Stats` keeps records between plays. They're only kept when you play the
cellar itself, not when the editor plays a copy.

## Painting the cellar

```python
def editor(path="lamplit-cellar.txt"):
    level = LevelFile.load(path) if Path(path).exists() else LevelFile.parse(LEVEL)
    return DungeonEditor(path, level=level, legend=LEGEND, brushes=BRUSHES,
                         playtest=lambda text, back: Cellar(text, back=back))
```

`python examples/t21_cellar.py --edit` opens the dungeon editor on a copy of the cellar. It has
every tool the level editor has:
- number keys to choose what to paint, and space to paint;
- the mouse to draw;
- `r` and `f` for rectangles and fills, and Ctrl+Z to undo.

Beside the map is the view from inside, from the square under the cursor, built again as you
paint, and `v` turns it. F5 plays the cellar in `Cellar` and F6 plays it from the cursor. Esc, or
getting out, brings you back. Try moving a lamp somewhere harder, or adding a moth or two.

## Testing it

The tests in `tests/test_examples.py` play the cellar without a screen. They walk to each lamp,
face it, call `light()`, check that the gate opened, and then walk out:

```python
g = Cellar(stats=Stats("lamplit-cellar", save=False))
app = App(g, headless=(80, 24))
...
assert g.light() and g.lit == 3
assert g.machines.doors[gate].state in ("opening", "open")
```

Ember Crypt's own tests do the same with a bot that fights what it sees and fetches keys, in
`tests/test_crawl.py`.
