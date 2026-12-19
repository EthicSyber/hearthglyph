# 20. A desktop-style app

**You'll build** the Lamp Office: two windows on a desktop, one with the night's rounds (lamps
still to light, dragged across to Lit as you go) and one with a log to write in. It has a menu
bar, a toolbar with tooltips, right-click menus and a status bar, all made from one list of
commands. Text in the log can be selected and cut, copied and pasted, lamps can be dragged into
the log too, and a file dropped on the terminal opens in a window of its own.

The finished program is [`examples/t20_desk.py`](../../examples/t20_desk.py).

```sh
python examples/t20_desk.py         # F10 or a click for the menus; ctrl+q quits
hearthglyph ui                      # the notepad: the same pieces, with more of them
```

## The pieces

UI 2.0 added these to the toolkit:

| | |
|---|---|
| `hearthglyph.term.chrome` | a menu bar, toolbar and right-click menus from a list of `Command`s |
| `hearthglyph.term.windows` | a `Desktop` of `Window`s to drag, resize, stack, minimise and tile |
| `hearthglyph.term.dragdrop` | `DragDrop` between widgets, and `dropped_paths` for files dropped on the terminal |
| `hearthglyph.term.toolbar` | `StatusBar` and `Section`s (and the `Toolbar` and `Tooltip` that `Chrome` uses) |
| `SortableList`, `TextArea` | a list to sort by dragging; the editor, with selection, cut, copy and paste |

## One list of commands

Everything the app can do is a `Command` with a label, what it runs, a key, and a `group`:

```python
def commands(self) -> list[Command]:
    sel = self.log.selection is not None
    return [
        Command("Save the log", self.save, key="ctrl+s", group="File", hint=str(self.log_file)),
        Command("Quit", lambda: self.app.quit(), key="ctrl+q", group="File"),
        Command("Cut", self.cut, key="ctrl+x", group="Edit", enabled=sel),
        Command("Copy", lambda: self.app.copy(self.log.copy()), key="ctrl+g", group="Edit", enabled=sel),
        Command("Select all", self.log.select_all, key="ctrl+l", group="Edit"),
        Command("Light the next lamp", self.light_next, key="f5", group="Rounds"),
        Command("Tile", self.desk.tile, group="Window"),
        ...
    ]
```

It's a function, not a list, because it changes: Cut and Copy are greyed out (`enabled=False`)
until something is selected. Copy is ctrl+g ("grab") because ctrl+c quits, and terminals can't
send the Mac's Cmd+C to an app.

`Chrome` turns the list into the menu bar (a menu per group, in the `order` you give), a
toolbar of the commands you pick by label, and right-click menus:

```python
self.chrome = Chrome(self.commands, order=["File", "Edit", "Rounds", "Window"],
                     tools=[("Save the log", "↓"), "|", ("Cut", "✂"), ("Copy", "◫"), ("Paste", "▣"), "|",
                            ("Light the next lamp", "✦"), ("Start again", "↺"), "|", ("Tile", "▦")],
                     context=self.right_click)

def right_click(self, x, y):
    if self.log.contains(x, y):
        return self.chrome.entries("Edit")       # in the log: cut, copy, paste
    return self.chrome.entries("Rounds")         # anywhere else
```

The keys are yours to run; the menus only show them. One loop does it for every command:

```python
if isinstance(ev, Key):
    for c in self.commands():
        if c.key == str(ev) and c.enabled:
            c.action()
            return True
```

The toolbar's tooltips need to know where the mouse is. Terminals only report it while a button
is held unless asked for more, so the scene asks:

```python
class Office(Scene):
    mouse_moves = True
```

## Windows

A `Desktop` holds the windows. Each `Window` has a title, a widget inside, a place and a size;
the desktop does the dragging (by the title), resizing (by the ◢ corner), stacking and the
─ □ × buttons:

```python
self.desk = Desktop()
self.desk.add(Window("Rounds", self.rounds, 1, 0, 46, 11, closable=False))
self.desk.add(Window("Log", self.log, 24, 7, 50, 12, closable=False))
```

The window on top gets the keys. Clicks go to whichever window they land on, and bring it up.

## Dragging lamps

The rounds are two `SortableList`s with the same `group`, so items drag between them (and
shift+↑↓ reorders with the keys). A `DragDrop` in front of the windows does the dragging; `at`
tells it which widgets are under the mouse, which here means the window there, or the lists
inside it:

```python
self.dnd = DragDrop(at=self.under, on_drop=self.dropped)

def under(self, x, y):
    win = self.desk.window_at(x, y)
    return [] if win is None else list(getattr(win.content, "lists", [win.content]))

def dropped(self, data, target):
    if target is self.rounds.lit:
        self.write(f"lit {data.value}")
```

It goes first in `handle`, since once a drag starts it takes the mouse. The desktop is told to
forget the press, as the drop took the release it was waiting for:

```python
def handle(self, ev):
    if self.dnd.handle(ev):
        self.desk.let_go()
        return True
    ...
```

The log is a `TextArea`, which takes dragged text: drag a lamp onto it and its name is written
where you let go. Selected text in the log drags too, to move it.

## Files from the desktop

Drag a file from Finder (or Explorer) onto the terminal and the terminal pastes its path.
`dropped_paths` turns that paste back into paths, and gives None for ordinary text:

```python
if isinstance(ev, Paste) and (paths := dropped_paths(ev.text)):
    for path in paths:
        if path.is_file():
            self.open_file(path)
    return True
```

## Drawing

The bars take the top two rows; `chrome.draw` gives back the room below them. The status bar and
key hints go at the bottom, and the dragged lamp and the tooltip last, over everything:

```python
def draw(self, s):
    full = s
    s = self.chrome.draw(s)
    self.desk.draw(s.sub(0, 0, s.width, s.height - 2))
    self.status.draw(s.sub(0, s.height - 2, s.width, 1))
    key_hints(s, s.height - 1, [("f10", "menus"), ("f5", "light"), ...], 1)
    self.dnd.draw(full)
    self.chrome.draw_tips(full)
```

## Testing it

Drags are mouse events, so a test presses, drags and lets go. Lay the screen out first with a
step, so the lists know where they are:

```python
def test_lamps_drag_to_lit():
    sc = Office(tmp_path / "log.txt")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    dark, lit = sc.rounds.dark._rows, sc.rounds.lit._rows
    app.feed(Mouse(dark.x + 2, dark.y, "left", "press"), Mouse(dark.x + 2, dark.y + 2, "left", "drag"),
             Mouse(lit.x + 2, lit.y, "left", "drag"), Mouse(lit.x + 2, lit.y, "left", "release"))
    app.step(dt=0)
    assert sc.rounds.lit.items == ["North Bridge"] and "lit North Bridge" in sc.log.text
```

## Where next

- `hearthglyph ui` has more of everything: many notes, a task board, the smaller widgets, themes.
- The map, level, sprite and FX editors use `Chrome` with their long command lists; their
  `hide=` keeps a long group (the FX editor's 45 starting looks) off the bar.
- The cookbook has a recipe for each piece: menus from commands, windows, drag and drop,
  toolbars and status bars, and selection with the clipboard.
