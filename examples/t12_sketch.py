"""Tutorial 12 - saving and undo: a pixel sketchpad that remembers your drawing.

    python examples/t12_sketch.py

Keys: arrows move, space paints, x erases, c changes colour, ctrl+z undo, ctrl+y redo,
ctrl+s save, n new picture, q quits (it asks first if there are unsaved changes).
"""
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import (App, History, Key, PixelCanvas, Scene, Settings, Store, Surface, confirm,
                              key_hints, panel)

W, H = 24, 16                                    # pixels
COLOURS = ["#ff8c42", "#ffcf5a", "#7ccf6b", "#6fb8ff", "#b48cff", "#e8e0d4", "#3a2a20"]
BLANK = "#1a1411"


def upgrade_1_to_2(data):
    """Version 1 stored only the pixels; version 2 adds a title."""
    return {"title": "untitled", "pixels": data}


class Sketch(Scene):
    def __init__(self, folder=None) -> None:
        self.store = Store("hearthglyph-sketch", version=2, migrations={1: upgrade_1_to_2}, folder=folder)
        self.prefs = Settings(self.store, {"colour": 0})
        self.history = History(limit=500)
        self.pixels = [[BLANK] * W for _ in range(H)]
        self.x = self.y = 0
        try:
            data = self.store.load("drawing", default=None)
            if data:
                self.pixels = data["pixels"]
        except HearthglyphException as e:      # damaged with no backup, or from a newer version
            self.problem = e.message
        self.history.mark_saved()

    # one reversible change: paint a pixel
    def paint(self, colour: str) -> None:
        x, y, old = self.x, self.y, self.pixels[self.y][self.x]
        if old == colour:
            return

        def put(c):
            self.pixels[y][x] = c
        self.history.do("paint", lambda: put(colour), lambda: put(old))

    def clear(self) -> None:
        old = [row[:] for row in self.pixels]
        with self.history.group("new picture"):
            for y in range(H):
                for x in range(W):
                    if old[y][x] != BLANK:
                        self.history.do("erase", lambda x=x, y=y: self.pixels[y].__setitem__(x, BLANK),
                                        lambda x=x, y=y: self.pixels[y].__setitem__(x, old[y][x]))

    def save(self) -> None:
        try:
            self.store.save("drawing", {"title": "untitled", "pixels": self.pixels})
        except HearthglyphException as e:
            self.app.toast(f"Couldn't save: {e.message}", "bad", 4)
            return
        self.history.mark_saved()
        self.app.toast("Saved ✓", "good", 1.2)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        moves = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        if ev in moves:
            dx, dy = moves[str(ev)]
            self.x, self.y = (self.x + dx) % W, (self.y + dy) % H
        elif ev == "space":
            self.paint(COLOURS[self.prefs["colour"]])
        elif ev == "x":
            self.paint(BLANK)
        elif ev == "c":
            self.prefs["colour"] = (self.prefs["colour"] + 1) % len(COLOURS)   # remembered next time
        elif ev == "ctrl+z":
            self.history.undo()
        elif ev == "ctrl+y":
            self.history.redo()
        elif ev == "ctrl+s":
            self.save()
        elif ev == "n":
            self.clear()
        elif ev in ("q", "escape"):
            if self.history.dirty:
                confirm(self.app, "Quit", "Quit without saving your changes?", self.app.quit)
            else:
                self.app.quit()
        else:
            return False
        return True

    def draw(self, s: Surface) -> None:
        title = "Sketch" + (" *" if self.history.dirty else "")
        box = panel(s, s.bounds.centered(W + 4, H // 2 + 4), title, focus=True)
        canvas = PixelCanvas(W, H, BLANK)
        for y, row in enumerate(self.pixels):
            for x, c in enumerate(row):
                canvas.set(x, y, c)
        canvas.set(self.x, self.y, "#ffffff")
        canvas.draw(box, 1, 0)
        colour = COLOURS[self.prefs["colour"]]
        box.markup(1, H // 2 + 1, f"[{colour}]██[/] colour  [dim]{len(self.history)} undo[/]")
        key_hints(s, s.height - 1, [("space", "paint"), ("c", "colour"), ("ctrl+z", "undo"),
                                    ("ctrl+s", "save"), ("q", "quit")], 1)


def make_scene(folder=None) -> Scene:
    return Sketch(folder)


if __name__ == "__main__":
    App(make_scene(), title="Sketch").run()
