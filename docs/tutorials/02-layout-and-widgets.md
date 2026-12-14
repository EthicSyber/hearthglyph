# 2. Layout and widgets: a task list

**You'll build** a task list with a list of tasks, an activity log and an input box. Space marks
a task done, `a` adds one, `d` deletes, and `tab` moves between panes.
**Finished code:** [`examples/t02_tasks.py`](../../examples/t02_tasks.py)

![The task list](../images/t02-tasks.svg)

## Splitting the screen

`Rect.split_rows` and `split_cols` divide a rectangle. Each size can be:

| Size | Means |
|---|---|
| `3` | exactly 3 cells |
| `0.45` | 45% of the space |
| `None` or `"*"` | an equal share of whatever is left |
| `"2*"` | twice the share of a `"*"` |

```python
from hearthglyph.term import Rect

body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)   # everything, then 1 row
main, bottom = body.split_rows(None, 3)                            # list area, 3-row input box
left, right = main.split_cols(0.45, None, gap=1)                   # 45% | the rest
```

Pass a rect to `panel()` and you get a framed box there, plus its inside as a surface.

## Widgets

Widgets are objects you keep in your scene. Each frame you hand each one a surface to draw into,
and you pass it events. This app uses three:

```python
from hearthglyph.term import LogView, Menu, MenuItem, TextInput

self.menu = Menu(on_select=lambda item: self.toggle())         # enter/space/click selects
self.entry = TextInput(placeholder="new task title", on_submit=self.add)
self.log = LogView()                                            # newest lines at the bottom
```

A `Menu` holds `MenuItem`s, which pair a label (markup allowed) with a value:

```python
items = [MenuItem(("[green]✔[/] " if t.done else "[dim]·[/] ") + t.title, t) for t in self.tasks]
self.menu.set_items(items, keep=True)   # keep=True: stay on the same task after a refresh
```

Drawing is one line per widget:

```python
self.menu.draw(panel(s, left, "Tasks", focus=self.menu.focused))
self.log.draw(panel(s, right, "Activity").sub(1, 0))   # .sub(1, 0) leaves a margin
self.entry.draw(panel(s, bottom, "Add a task (a)", focus=self.entry.focused).sub(1, 0))
```

## Focus

With more than one widget that takes keys, use a **FocusGroup**. It sends keys to the focused
widget, `tab`/`shift+tab` move focus, and a click focuses whatever was clicked:

```python
from hearthglyph.term import FocusGroup

self.focus = FocusGroup(self.menu, self.entry)
```

Your `handle` deals with its own shortcuts first and passes everything else on. The detail that
matters is not treating letters as shortcuts while the user is typing:

```python
def handle(self, ev):
    typing = self.focus.current is self.entry
    if isinstance(ev, Key) and not typing:
        if ev == "q":
            self.app.quit()
            return True
        if ev == "a":
            self.focus.focus(self.entry)
            return True
        if ev == "d":
            self.delete()
            return True
    if isinstance(ev, Key) and typing and ev == "escape":
        self.focus.focus(self.menu)
        return True
    return self.focus.handle(ev)
```

Every widget's `.focused` flag is kept up to date by the group, and that's what the panels above
use to highlight the active frame.

## The finished app

The model is a list of `Task` dataclasses. The actions are short methods that update the model,
write to the log and refresh the menu:

```python
def add(self, title: str) -> None:
    if title.strip():
        self.tasks.append(Task(title.strip()))
        self.log.add(f"Added [bold]{title.strip()}[/]")
        self.entry.value, self.entry.cursor = "", 0
        self.refresh()
        self.menu.index = len(self.tasks) - 1
    self.focus.focus(self.menu)
```

See [`examples/t02_tasks.py`](../../examples/t02_tasks.py) for the rest. It's about 110 lines.

## Things to try

- Add a `Pager` that shows a task's notes, and give it a place in the focus group.
- Use `key_hints(s, y, [("a", "add"), ...])` to show different hints depending on focus.
- Put a `confirm(self.app, "Delete", "Really delete it?", on_yes)` dialog in front of delete.

**Next:** [Forms and validation](03-forms.md).
