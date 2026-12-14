"""Tutorial 2 - layout and widgets: a task list.

    python examples/t02_tasks.py

Keys: ↑↓ move · space toggles done · a adds a task · d deletes · tab switches panes · q quits.
"""
from dataclasses import dataclass, field

from hearthglyph.term import (App, FocusGroup, Key, LogView, Menu, MenuItem, Rect, Scene, Surface, TextInput,
                              key_hints, panel)


@dataclass
class Task:
    title: str
    done: bool = False
    notes: list[str] = field(default_factory=list)


class Tasks(Scene):
    def __init__(self) -> None:
        self.tasks = [Task("Write the README", True), Task("Record a demo"), Task("Tag the first release")]
        self.menu = Menu(on_select=lambda item: self.toggle())
        self.entry = TextInput(placeholder="new task title, enter to add", on_submit=self.add)
        self.log = LogView()
        self.focus = FocusGroup(self.menu, self.entry)
        self.adding = False
        self.refresh()

    # --- model -----------------------------------------------------------
    def refresh(self) -> None:
        items = [MenuItem(("[green]✔[/] " if t.done else "[dim]·[/] ") + t.title, t) for t in self.tasks]
        self.menu.set_items(items or [MenuItem("(nothing to do!)", None, enabled=False)], keep=True)

    @property
    def current(self) -> Task | None:
        item = self.menu.current
        return item.value if item else None

    def toggle(self) -> None:
        if self.current:
            self.current.done = not self.current.done
            self.log.add(f"{'Finished' if self.current.done else 'Reopened'} [bold]{self.current.title}[/]")
            self.refresh()

    def add(self, title: str) -> None:
        if title.strip():
            self.tasks.append(Task(title.strip()))
            self.log.add(f"Added [bold]{title.strip()}[/]")
            self.entry.value, self.entry.cursor = "", 0
            self.refresh()
            self.menu.index = len(self.tasks) - 1
        self.focus.focus(self.menu)

    def delete(self) -> None:
        if self.current:
            self.log.add(f"Deleted [bold]{self.current.title}[/]")
            self.tasks.remove(self.current)
            self.refresh()

    # --- input -------------------------------------------------------------
    def handle(self, ev) -> bool:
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

    # --- drawing -------------------------------------------------------------
    def draw(self, s: Surface) -> None:
        body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)
        main, bottom = body.split_rows(None, 3)
        left, right = main.split_cols(0.45, None, gap=1)
        done = sum(t.done for t in self.tasks)
        self.menu.draw(panel(s, left, f"Tasks · {done}/{len(self.tasks)} done", focus=self.menu.focused))
        self.log.draw(panel(s, right, "Activity").sub(1, 0))
        self.entry.draw(panel(s, bottom, "Add a task (a)", focus=self.entry.focused).sub(1, 0))
        key_hints(s, footer.y, [("space", "done"), ("a", "add"), ("d", "delete"), ("tab", "switch"), ("q", "quit")])


def make_scene() -> Scene:
    return Tasks()


if __name__ == "__main__":
    App(make_scene(), title="Tasks").run()
