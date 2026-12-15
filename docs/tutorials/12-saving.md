# 12. Saving and undo

**You'll build** a pixel sketchpad that remembers your drawing and your colour between runs,
has unlimited undo and redo, warns before you quit with unsaved changes, and upgrades files
saved by an older version of itself. The finished program is
[`examples/t12_sketch.py`](../../examples/t12_sketch.py).

![The sketchpad](../images/t12-sketch.svg)

Three pieces do the work, all in `hearthglyph.term`:

| Piece | Does |
|---|---|
| `Store` | named JSON saves in the app's folder, written safely, versioned and checked |
| `Settings` | preferences with defaults, saved as they change |
| `History` | undo and redo for any change you can describe as "do" and "undo" |

## Where files go

`data_dir("my-app")` is the right per-user folder on each system: `~/Library/Application
Support/my-app` on macOS, `~/.local/share/my-app` on Linux (or `$XDG_DATA_HOME`), and
`%APPDATA%\my-app` on Windows. `Store` uses it unless you pass `folder=`.

Set `HEARTHGLYPH_DATA_DIR` to send everything somewhere else. hearthglyph's own tests do this,
so they never touch your real saves.

## Saving and loading

```python
store = Store("hearthglyph-sketch", version=2, migrations={1: upgrade_1_to_2})
store.save("drawing", {"title": "untitled", "pixels": self.pixels})
data = store.load("drawing", default=None)       # None if there isn't one yet
```

Data is anything JSON can hold: dicts, lists, strings, numbers, booleans and `None`. Anything
else (a set, an object, `nan`) raises `HearthTypeError` when you save, not when you load.

Every save is **atomic**: the new file is written next to the old one, flushed to disk, then
swapped in with a single rename. If the program crashes or the disk fills up halfway through,
you still have the previous save. `atomic_write(path, data)` does the same for any file.

Each file also carries a checksum. If it's damaged (cut short, edited, overwritten), `load`
falls back to the previous copy (`drawing.json.bak`), repairs the save from it, and keeps the
damaged file as `drawing.json.damaged` so nothing is lost. Only if there's no usable backup
does it raise `CorruptSaveError`.

`store.list()` describes every save without loading it: name, time, version and the `meta`
dict you passed to `save` (a title, a level, a play time). Damaged ones are listed with
`ok=False`, so your load screen can show them instead of crashing.

## Versions and migrations

Your data's shape will change. Give the store a `version`, and for each older version a
function that upgrades data by one step:

```python
def upgrade_1_to_2(data):
    """Version 1 stored only the pixels; version 2 adds a title."""
    return {"title": "untitled", "pixels": data}
```

Loading a version-1 file runs `upgrade_1_to_2` and rewrites it as version 2. A file from a
*newer* version raises `SaveVersionError` instead of being misread, and so does a gap in the
migrations.

## Settings

```python
self.prefs = Settings(self.store, {"colour": 0})
self.prefs["colour"] = 3        # saved now
self.prefs.reset()              # everything back to the defaults
```

Only values you've changed are written, so a new default reaches people who never changed it.
A value that doesn't match its default's type (someone edited the file by hand) is ignored and
noted in `settings.problems`, instead of crashing the app.

## Undo and redo

Describe each change as two functions, then let `History` keep track:

```python
def paint(self, colour):
    x, y, old = self.x, self.y, self.pixels[self.y][self.x]

    def put(c):
        self.pixels[y][x] = c
    self.history.do("paint", lambda: put(colour), lambda: put(old))
```

`undo()` and `redo()` return the change's label (or `None`), and `undo_label` tells you what
the next undo would do, for a menu item like "Undo paint". `limit=` caps how many steps are
kept.

Changes made inside `history.group("label")` become a single step, and if the block raises,
the ones it already made are taken back:

```python
with self.history.group("new picture"):
    for each pixel:
        self.history.do(...)
```

### Unsaved changes

Call `mark_saved()` after saving. `dirty` is then True whenever the current state differs from
what's on disk, including after undoing past the save:

```python
title = "Sketch" + (" *" if self.history.dirty else "")
...
if self.history.dirty:
    confirm(self.app, "Quit", "Quit without saving your changes?", self.app.quit)
```

## Errors to expect

| Error | When |
|---|---|
| `HearthKeyError` | `load` of a save that doesn't exist (pass `default=` to avoid it) |
| `CorruptSaveError` | damaged, with no usable backup |
| `SaveVersionError` | from a newer version, or no migration path |
| `StorageError` | the folder can't be written (read-only disk, a file in the way) |

All four are `HearthglyphException`s, and the last three are `StorageError`s, so one
`except StorageError` covers everything that can go wrong on disk.

## How Ashen Deep saves

The realm uses the same pieces (`hearthglyph/realm/save.py`). Its world comes from a seed, so a
save holds only what play changed: the party, quests, position, and for each area the tiles
that differ from a fresh world, what's been explored, and which creatures and chests remain.
A whole game is a few kilobytes. Things that no longer fit the world when it's loaded (an area
that's gone, a position inside a wall) are dropped or put somewhere safe instead of failing the
load.
