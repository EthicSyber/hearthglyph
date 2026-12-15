# 13. A notes app

**You'll build** a small Markdown notes app. It has a preview and an editor, opens files with
a file picker, saves them safely, remembers recent files, and puts every action in a
command palette. The finished program is
[`examples/t13_notes.py`](../../examples/t13_notes.py).

![The notes app](../images/t13-notes.svg)

```sh
python examples/t13_notes.py ~/notes
```

## The pieces

| Piece | From | Does |
|---|---|---|
| `Markdown` | `hearthglyph.term` | renders the note: headings, lists, emphasis, links, tables, code |
| `TextArea` | `hearthglyph.term` | the editor, with line numbers and undo |
| `pick_file` | `hearthglyph.term` | browse folders to open a file or choose a name to save as |
| `open_palette`, `Command` | `hearthglyph.term` | ctrl+p: find any action by typing part of its name |
| `atomic_write`, `Settings` | `hearthglyph.term` | safe saves, and recent files kept between runs ([tutorial 12](12-saving.md)) |

## Showing Markdown

```python
self.preview = Markdown(text, on_link=lambda url: self.app.toast(url))
self.preview.draw(box)              # it wraps to whatever width it's given
self.preview.set_text(new_text)     # back to the top
```

The keys work when it has focus: ↑↓ and pageup/pagedown scroll, and `]` and `[` jump between
headings. `headings` lists them as `(level, text, row)` for a table of contents, and
`scroll_to("saving-data")` jumps to one by its anchor. Fenced code blocks are highlighted.
Links are underlined, open from a terminal that supports clickable links, and call `on_link`
when clicked.

## Choosing files

```python
pick_file(self.app, self.folder, patterns=["*.md", "*.txt"], on_pick=self.open)
pick_file(self.app, self.folder, mode="save", name="untitled.md", on_pick=self.save_as)
```

The picker opens over your scene and calls `on_pick` with a `pathlib.Path`, or `on_cancel` if
it's closed. Typing filters the list (fuzzily, so `tdo` finds `todo.md`). enter opens a folder
or picks a file, and backspace with an empty filter goes up a level. `ctrl+h` shows hidden
files, and pasting a path jumps to it. In `"save"` mode, tab moves to the name box, and an
existing file gets an "already exists" question. `mode="folder"` picks a folder instead.

Folders it can't read show their error inside the picker. Nothing is raised into your app.

## The command palette

Give each action a `Command`, then open the palette on ctrl+p:

```python
def commands(self) -> list[Command]:
    return [
        Command("Open file…", self.choose, key="ctrl+o", group="File"),
        Command("Save", self.save, key="ctrl+s", group="File", enabled=self.dirty),
        Command("Edit" if not self.editing else "Preview", self.toggle, key="ctrl+e", group="View"),
    ] + [Command(Path(p).name, ..., group="Recent") for p in self.prefs["recent"]]

open_palette(self.app, self.commands)
```

Passing the *method*, not its result, means the list is rebuilt each time the palette opens,
so labels, `enabled` and recent files are always current. `key` is only shown for reference;
your scene still handles the shortcut itself. Commands you run often move to the top while
the search box is empty.

Matching is fuzzy: the letters must appear in order, and matches at the start of words or in
a row score higher. `fuzzy_match` and `fuzzy_filter` are there for your own lists too.

## Unsaved changes

The app compares the editor's text to what was last saved:

```python
@property
def dirty(self) -> bool:
    return self.editor.text != self.saved_text

def unless_dirty(self, action):
    if self.dirty:
        confirm(self.app, "Unsaved changes", "Discard your changes?", action,
                yes="Discard", no="Keep editing")
    else:
        action()
```

Opening another file, starting a new note and quitting all go through `unless_dirty`.

## Also new: code and dates

`CodeView` shows source code with line numbers and highlighting for Python, JSON, TOML/INI and
shell. The language comes from `language=` or the file name:

```python
CodeView(path.read_text(), path=path.name)
```

`DatePicker` is a month calendar: arrows move, pageup/pagedown change month, enter picks.
`min_date`, `max_date` and `marked` dates are supported.

The showcase uses all of these. Its Reader tab shows Markdown beside highlighted code, the
Layout tab has a calendar, and ctrl+p opens its palette:

```sh
hearthglyph showcase
```
