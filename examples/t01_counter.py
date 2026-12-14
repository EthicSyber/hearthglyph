"""Tutorial 1 - your first app: a counter.

    python examples/t01_counter.py

Keys: + / - (or ↑ ↓) change the number, r resets, q quits.
"""
from hearthglyph.term import App, Key, Scene, Surface, panel


class Counter(Scene):
    def __init__(self) -> None:
        self.count = 0

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev in ("+", "=", "up"):
            self.count += 1
        elif ev in ("-", "down"):
            self.count -= 1
        elif ev == "r":
            self.count = 0
            self.app.toast("Reset!")
        elif ev in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        box = panel(s, s.bounds.centered(34, 7), "Counter", focus=True)
        colour = "green" if self.count > 0 else ("red" if self.count < 0 else "white")
        box.aligned(1, f"[bold {colour}]{self.count}[/]", markup=True)
        box.aligned(3, "[dim]+/- change · r reset · q quit[/]", markup=True)


def make_scene() -> Scene:
    return Counter()


if __name__ == "__main__":
    App(make_scene(), title="Counter").run()
