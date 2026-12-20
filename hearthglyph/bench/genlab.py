"""The generator lab: make dungeons, caves, terrain and maps from an example, flipping seeds.

    hearthglyph genlab

1–4 choose the generator (rooms, caves, terrain, from an example); ↑↓ choose a setting and
←→ change it; space or ``n`` makes the next seed's map, ``b`` goes back a seed, ``s`` types a
seed; ``p`` shows the walk from start to exit; ctrl+s saves the map as text; ``c`` copies the
Python that makes it; ``q`` quits.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..engine import generate as gen
from ..engine.paths import Grid, astar
from ..errors import HearthglyphException
from ..term import Key, Scene, Surface, alert, ask_text, key_hints, pick_file
from ..term.store import atomic_write

#: Example drawings for wave function collapse.
EXAMPLES = {
    "islands": ["~~~~~~~~~~~~", "~~~::::~~~~~", "~~:....:~~~~", "~:..TT..:~~~", "~:..TT...:~~", "~~:.....::~~",
                "~~~::::::~~~", "~~~~~~~~~~~~"],
    "town": ["##########", "#..#.....#", "#..#.....#", "#..+.....#", "####..####", "#........#", "#..####..#",
             "#..#..#..#", "#..#..+..#", "##########"],
    "river": ["..T...~~...T", ".....~~.....", "....~~...T..", "...~~.......", "...~~...TT..", "....~~..TT..",
              ".....~~.....", "T.....~~...."],
    "maze": ["#.#####", "#.....#", "###.#.#", "#...#.#", "#.###.#", "#.....#", "#####.#"],
}

#: Settings per generator: (name, low, high, step).
SETTINGS = {
    "rooms": (("smallest", 3, 10, 1), ("largest", 4, 20, 1), ("split", 5, 14, 1), ("doors", 0.0, 1.0, 0.1),
              ("loops", 0.0, 0.6, 0.05), ("bent", 0.0, 1.0, 0.1)),
    "caves": (("fill", 0.3, 0.6, 0.01), ("steps", 0, 10, 1), ("birth", 3, 8, 1), ("survive", 2, 7, 1),
              ("keep", ("largest", "join", "all"), None, None)),
    "terrain": (("scale", 4.0, 60.0, 2.0), ("octaves", 1, 7, 1), ("roughness", 0.2, 0.8, 0.05),
                ("sea", -0.2, 0.3, 0.02), ("island", 0.0, 1.0, 0.1)),
    "wfc": (("example", tuple(EXAMPLES), None, None), ("n", 2, 3, 1)),
}
KINDS = tuple(SETTINGS)
DEFAULTS = {"rooms": {"smallest": 4, "largest": 12, "split": 8, "doors": 0.6, "loops": 0.1, "bent": 0.5},
            "caves": {"fill": 0.45, "steps": 5, "birth": 5, "survive": 4, "keep": "largest"},
            "terrain": {"scale": 18.0, "octaves": 5, "roughness": 0.5, "sea": 0.0, "island": 0.0},
            "wfc": {"example": "islands", "n": 3}}
COLOURS = {"#": "#4a4058 on #2a2434", ".": "#5a5048 on #1a1614", ",": "#4a4038 on #1a1614", "+": "bold #c08a40 on #1a1614",
           "~": "#3a5a9a on #1a2a4a", "-": "#5a8ac0 on #2a4a6a", ":": "#c8b070 on #8a7a4a", "T": "#2a6a3a on #3a6a2a",
           "n": "#8a8a5a on #6a6a3a", "grass": "#6a9a4a on #4a7a3a", "^": "#c8c0b0 on #7a7468", "*": "#ffffff on #c8d0d8"}


class GenLab(Scene):
    """The generator lab (see the module's notes)."""
    animated = False

    def __init__(self, seed: int = 1):
        self.kind = 0
        self.values = {k: dict(v) for k, v in DEFAULTS.items()}
        self.row = 0
        self.seed = seed
        self.show_path = False
        self.error = ""
        self.map: gen.Map | None = None
        self.size = (60, 22)

    @property
    def name(self) -> str:
        return KINDS[self.kind]

    def make(self) -> gen.Map | None:
        """The map for the current generator, settings and seed."""
        w, h = self.size
        v = self.values[self.name]
        try:
            if self.name == "rooms":
                m = gen.rooms(w, h, self.seed, **v)
            elif self.name == "caves":
                m = gen.caves(w, h, self.seed, **v)
            elif self.name == "terrain":
                m = gen.terrain(w, h, self.seed, **v)
            else:
                m = gen.wfc(EXAMPLES[v["example"]], min(w, 48), min(h, 16), self.seed, n=v["n"])
        except HearthglyphException as e:
            self.error, self.map = e.describe(), None
            return None
        self.error, self.map = "", m
        return m

    def python(self) -> str:
        """The call that makes this map."""
        w, h = self.size
        v = self.values[self.name]
        if self.name == "wfc":
            return f"wfc(EXAMPLE, {min(w, 48)}, {min(h, 16)}, seed={self.seed}, n={v['n']})   # EXAMPLE: the {v['example']} drawing"
        args = ", ".join(f"{k}={x!r}" for k, x in v.items() if x != DEFAULTS[self.name][k])
        return f"{self.name}({w}, {h}, seed={self.seed}{', ' + args if args else ''})"

    # ------------------------------------------------------------------ input
    def fit(self, width: int, height: int) -> None:
        """Size maps to a screen ``width`` × ``height`` (the settings panel beside them)."""
        size = (max(20, min(100, width - 27)), max(10, min(40, height - 3)))
        if size != self.size or (self.map is None and not self.error):
            self.size = size
            self.make()

    def nudge(self, by: int) -> None:
        spec = SETTINGS[self.name][self.row]
        name, low, high, step = spec
        v = self.values[self.name]
        if step is None:
            options = low
            v[name] = options[(options.index(v[name]) + by) % len(options)]
        else:
            x = v[name] + by * step
            x = max(low, min(high, x))
            v[name] = round(x, 3) if isinstance(step, float) else int(x)
        self.make()

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("1", "2", "3", "4"):
            self.kind, self.row = int(k) - 1, 0
            self.make()
        elif k == "tab":
            self.kind, self.row = (self.kind + 1) % len(KINDS), 0
            self.make()
        elif k in ("up", "down"):
            n = len(SETTINGS[self.name])
            self.row = (self.row + (1 if k == "down" else -1)) % n
        elif k in ("left", "right"):
            self.nudge(1 if k == "right" else -1)
        elif k in ("space", "n"):
            self.seed += 1
            self.make()
        elif k == "b":
            self.seed -= 1
            self.make()
        elif k == "s":
            ask_text(self.app, "Seed", "A number", self._seed, value=str(self.seed))
        elif k == "p":
            self.show_path = not self.show_path
        elif k == "c":
            self.app.copy(self.python())
            self.app.toast("Copied the Python", "good", 1.5)
        elif k == "ctrl+s":
            if self.map is not None:
                pick_file(self.app, Path.cwd(), mode="save", name=f"{self.name}-{self.seed}.txt", on_pick=self.save)
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def _seed(self, text: str) -> None:
        try:
            self.seed = int(text.strip())
        except ValueError:
            self.app.toast("A seed is a whole number", "warn", 2)
            return
        self.make()

    def save(self, path: Any) -> None:
        try:
            atomic_write(path, self.map.text() + "\n")
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.app.toast(f"Saved {Path(path).name}", "good", 2)

    # ------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        self.fit(W, H)
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"{i + 1} {k}" for i, k in enumerate(KINDS))
        s.text(1, 0, f"Generator lab · {tabs} · seed {self.seed}"[:W - 2], "#c8c0b0 on #10141c")
        m = self.map
        if m is not None:
            route = set()
            if self.show_path and m.start and m.exit:
                way = astar(Grid.from_rows(m.rows), m.start, m.exit)
                route = set(way or [])
            for y, row in enumerate(m.rows[:H - 3]):
                for x, ch in enumerate(row[:W - 26]):
                    style = COLOURS["grass" if ch == "." and m.kind in ("terrain", "wfc") and self._green() else ch] \
                        if ch in COLOURS else "#c8c0b0 on #1a1614"
                    shown = ch if ch not in "#" else " "
                    if (x, y) in route:
                        shown, style = "·", "bold #ffd27a on #3a2a14"
                    if (x, y) == m.start:
                        shown, style = "@", "bold #ffffff on #2a5a2a"
                    elif (x, y) == m.exit:
                        shown, style = ">", "bold #ffffff on #5a2a2a"
                    s.text(x + 1, y + 2, shown, style)
        elif self.error:
            s.text(2, 3, self.error[: W - 30], "#ff8a7a")
        self.draw_side(s, W - 24, 2, 23, H - 4)
        key_hints(s, H - 1, [("1-4", "kind"), ("↑↓ ←→", "settings"), ("space", "new seed"), ("b", "back"),
                             ("s", "seed"), ("p", "path"), ("c", "copy"), ("^s", "save"), ("q", "quit")], 1)

    def _green(self) -> bool:
        """Whether ``.`` is grass here (terrain, and examples drawn as land)."""
        return self.name == "terrain" or self.values["wfc"]["example"] in ("islands", "river")

    def draw_side(self, s: Surface, x: int, y: int, width: int, height: int) -> None:
        s.text(x, y, self.name, "bold #ffd27a")
        for i, (name, *_rest) in enumerate(SETTINGS[self.name]):
            on = i == self.row
            v = self.values[self.name][name]
            s.text(x, y + 1 + i, (("› " if on else "  ") + f"{name:<10}{_show(v)}")[:width],
                   "bold #f0e0c0" if on else "#c8c0b0")
        m = self.map
        if m is None:
            return
        r = y + 2 + len(SETTINGS[self.name])
        lines = [f"{m.width} × {m.height}"]
        if m.rooms:
            lines.append(f"{len(m.rooms)} rooms")
        floor = sum(ch not in "#~-" for row in m.rows for ch in row)
        lines.append(f"{floor * 100 // max(1, m.width * m.height)}% open")
        parts = gen.regions(m.rows, None if self.name != "terrain" else ".:TnT^*")
        lines.append(f"{len(parts)} area{'s' * (len(parts) != 1)}")
        if m.start and m.exit:
            way = astar(Grid.from_rows(m.rows), m.start, m.exit)
            lines.append(f"to the exit: {len(way) - 1 if way else '—'}")
        for i, line in enumerate(lines):
            s.text(x, r + i, line[:width], "#a8a090")
        if self.name == "wfc":                                 # the example it learned from
            ex = EXAMPLES[self.values["wfc"]["example"]]
            top = r + len(lines) + 1
            s.text(x, top, "from:", "#a8a090")
            for j, row in enumerate(ex[: max(0, height - (top - y) - 1)]):
                for i, ch in enumerate(row[:width]):
                    style = COLOURS["grass" if ch == "." and self._green() else ch] if ch in COLOURS else "#c8c0b0"
                    s.text(x + i, top + 1 + j, " " if ch == "#" else ch, style)


def _show(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v)


__all__ = ["EXAMPLES", "GenLab", "KINDS", "SETTINGS"]
