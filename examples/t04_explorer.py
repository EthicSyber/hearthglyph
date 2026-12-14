"""Tutorial 4 - data widgets: a file explorer.

    python examples/t04_explorer.py [PATH]

A lazily loaded directory tree, a sortable and filterable table of files, a
size chart and a draggable split. Keys: tab moves between panes · → expands a
folder · enter opens it in the table · s sorts the table · / filters · q quits.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from hearthglyph.errors import HearthOSError, converting
from hearthglyph.term import (App, BarChart, Column, FocusGroup, Key, Rect, Scene, SplitPane, Surface, Table,
                              TextInput, Tree, TreeNode, key_hints, panel)


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "B" else f"{n:,.1f} {unit}"
        n /= 1024
    return str(n)


def list_dir(path: Path) -> list[os.DirEntry]:
    """Directory entries, translating OS errors into hearthglyph ones."""
    with converting(f"can't read {path}"):
        with os.scandir(path) as it:
            return sorted(it, key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.lower()))


def folder_node(path: Path) -> TreeNode:
    def load(node: TreeNode) -> list[TreeNode]:
        try:
            entries = list_dir(path)
        except HearthOSError:
            return [TreeNode("[red](no access)[/]")]
        return [folder_node(Path(e.path)) for e in entries
                if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")]
    return TreeNode(path.name or str(path), data=path, loader=load)


class Explorer(Scene):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.tree = Tree(folder_node(root), on_select=self.open)
        self.tree.root.expand()
        self.table = Table([Column("name", "Name", "3*"),
                            Column("size", "Size", 11, "right", fmt=human),
                            Column("modified", "Modified", 17, fmt=lambda t: time.strftime("%Y-%m-%d %H:%M",
                                                                                         time.localtime(t)))])
        self.filter = TextInput(placeholder="/ to filter files", on_change=lambda v: self.table.filter(v))
        self.split = SplitPane(vertical=True, ratio=0.35)
        self.focus = FocusGroup(self.tree, self.filter, self.table, self.split)
        self.folder = root
        self.open(self.tree.root)

    def open(self, node: TreeNode) -> None:
        path = node.data
        if not isinstance(path, Path):
            return
        self.folder = path
        try:
            entries = [e for e in list_dir(path) if e.is_file(follow_symlinks=False)]
            rows = [dict(name=e.name, size=e.stat().st_size, modified=e.stat().st_mtime) for e in entries]
        except HearthOSError as err:
            self.app.toast(str(err), "bad") if hasattr(self, "app") else None
            rows = []
        self.table.set_rows(rows)
        self.table.sort_by("size", reverse=True)

    def handle(self, ev) -> bool:
        typing = self.focus.current is self.filter
        if isinstance(ev, Key) and not typing:
            if ev == "q":
                self.app.quit()
                return True
            if ev == "/":
                self.focus.focus(self.filter)
                return True
        if isinstance(ev, Key) and typing and ev in ("escape", "enter"):
            self.focus.focus(self.table)
            return True
        return self.focus.handle(ev)

    def draw(self, s: Surface) -> None:
        body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)
        left, right = self.split.draw(s.sub(body))
        self.tree.draw(panel(left, None, f"Folders · {self.root}", focus=self.tree.focused))
        top, mid, chart = Rect(0, 0, right.width, right.height).split_rows(3, None, 7)
        self.filter.draw(panel(right, top, "Filter", focus=self.filter.focused).sub(1, 0))
        total = sum(r["size"] for r in self.table.rows)
        self.table.draw(panel(right, mid, f"{self.folder.name or self.folder} · {len(self.table.view)} files · "
                              f"{human(total)}", focus=self.table.focused))
        biggest = sorted(self.table.rows, key=lambda r: -r["size"])[:5]
        BarChart([(r["name"], r["size"]) for r in biggest], fmt="{:,.0f}").draw(
            panel(right, chart, "Largest files").sub(1, 0))
        key_hints(s, footer.y, [("tab", "pane"), ("→", "expand"), ("enter", "open"), ("s", "sort"),
                                ("/", "filter"), ("q", "quit")])


def make_scene(root: str | Path | None = None) -> Scene:
    return Explorer(Path(root or Path.cwd()).resolve())


if __name__ == "__main__":
    App(make_scene(sys.argv[1] if len(sys.argv) > 1 else None), title="Explorer").run()
