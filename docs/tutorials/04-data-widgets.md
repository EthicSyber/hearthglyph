# 4. Data widgets: a file explorer

**You'll build** a file explorer with a folder tree that loads as you expand it, a sortable and
filterable table of files, a chart of the largest files, and a divider you can drag.
**Finished code:** [`examples/t04_explorer.py`](../../examples/t04_explorer.py)

![The file explorer](../images/t04-explorer.svg)

## A tree that loads lazily

A `TreeNode` can take a `loader`: a function called the first time the node is expanded. That
lets a tree represent a whole disk without reading it up front:

```python
from pathlib import Path
from hearthglyph.term import TreeNode


def folder_node(path: Path) -> TreeNode:
    def load(node: TreeNode) -> list[TreeNode]:
        return [folder_node(p) for p in sorted(path.iterdir())
                if p.is_dir() and not p.name.startswith(".")]
    return TreeNode(path.name, data=path, loader=load)
```

`Tree(root, on_select=...)` gives the keyboard and mouse behaviour: `→` expands, `←` collapses or
goes to the parent, and enter or a click selects. `node.data` can carry anything, here the path.

## Reading the disk safely

Reading a folder can fail: permission denied, or it was deleted while you looked. `converting()`
turns standard exceptions raised inside it into hearthglyph exceptions, keeping the original:

```python
import os
from hearthglyph.errors import HearthOSError, converting


def list_dir(path):
    with converting(f"can't read {path}"):
        with os.scandir(path) as it:
            return sorted(it, key=lambda e: (not e.is_dir(), e.name.lower()))
```

The rest of the app then needs only one `except HearthOSError`, which covers `PermissionError`,
`FileNotFoundError` and the rest of the OS family. The error's `.cause` is the original exception,
if you want the details.

## A table of files

A `Table` takes `Column`s and rows. Rows can be dicts, tuples or objects. Each column can have a
width, an alignment and a formatter:

```python
from hearthglyph.term import Column, Table

table = Table([
    Column("name", "Name", "3*"),
    Column("size", "Size", 11, "right", fmt=human),
    Column("modified", "Modified", 17, fmt=lambda t: time.strftime("%Y-%m-%d %H:%M", time.localtime(t))),
])
table.set_rows([dict(name=e.name, size=e.stat().st_size, modified=e.stat().st_mtime) for e in files])
table.sort_by("size", reverse=True)
```

Sorting uses the raw value, not the formatted text, so `1.2 KB` sorts before `30 MB`. Users sort
with `s` (on the column picked with `←→`) or by clicking a header, and clicking again reverses.
`table.filter("text")` keeps rows where any cell contains the text, and it keeps the current
selection if that row survives the filter.

Hook a `TextInput` to the filter and it updates as you type:

```python
self.filter = TextInput(placeholder="/ to filter files", on_change=lambda v: self.table.filter(v))
```

## Split panes and charts

`SplitPane.draw(s)` draws the divider and returns the two halves. Users drag the divider with the
mouse, or use `alt+←→` when it has focus:

```python
self.split = SplitPane(vertical=True, ratio=0.35)
left, right = self.split.draw(s.sub(body))
```

`BarChart` takes label/value pairs. `Sparkline` (and the plain `sparkline()` function) draws
values as `▁▂▅▇` on one line:

```python
from hearthglyph.term import BarChart

biggest = sorted(self.table.rows, key=lambda r: -r["size"])[:5]
BarChart([(r["name"], r["size"]) for r in biggest], fmt="{:,.0f}").draw(chart_surface)
```

## Wiring focus

Put every interactive widget in one `FocusGroup`, including the split pane so it can take
`alt+arrows`:

```python
self.focus = FocusGroup(self.tree, self.filter, self.table, self.split)
```

Mouse events reach whatever was clicked, so the wheel scrolls the table and tree under the pointer
even when they don't have focus.

## Things to try

- Show hidden files when the user presses `.`.
- Add a "Kind" column (by file extension) and a `BarChart` of total size per kind.
- Open the selected file in a `Pager` (or a read-only `TextArea`) with `on_select`.

**Next:** [Inline script tools](05-inline-tools.md).
