"""The atlas: generated names, an overworld with its towns and roads, and each town's streets.

    hearthglyph atlas

1. **names**: ←→ choose a style (towns, people, dwarves, elves, beasts), space makes more, ``o``
   changes how closely they follow the examples;
2. **world**: an island with towns joined by roads and bridges; ↑↓ or tab choose a town,
   enter (or 3) walks into it, space makes another world;
3. **town**: the chosen town's square, streets and buildings; ↑↓ choose a building to light it
   up, space lays the town out again.

``c`` copies the Python for what's shown; ``q`` quits.
"""
from __future__ import annotations

from ..engine.places import NAME_STYLES, Names, overworld, town
from ..term import Key, Scene, Surface, key_hints
from .genlab import COLOURS

PAGES = ("names", "world", "town")
STYLES = tuple(NAME_STYLES)
LAND = dict(COLOURS)
LAND.update({".": "#6a9a4a on #4a7a3a", "=": "bold #d8b878 on #6a5a3a", "H": "bold #d8b878 on #3a5a8a",
             "o": "bold #ffffff on #8a4a2a", "O": "bold #ffffff on #b03a2a"})
STREETS = {"#": "#2a2420 on #8a6a4a", ".": "#4a3a30 on #c8a878", "+": "bold #ffd27a on #5a3a20",
           ":": "#8a7a60 on #a89878", '"': "#4a7a3a on #3a6a2a", ",": "#9a8a70 on #b8a888",
           "o": "bold #5a8ac0 on #b8a888"}


class AtlasScene(Scene):
    """The atlas (see the module's notes)."""
    animated = False

    def __init__(self, seed: int = 3):
        self.page = 0
        self.seed = seed
        self.style, self.order, self.batch = 0, 3, seed
        self.chosen, self.building = 0, 0
        self.town_seed = 0
        self.names: list[str] = []
        self.make_names()
        self.make_world()

    # ------------------------------------------------------------------ making
    def make_names(self) -> None:
        self.names = Names.style(STYLES[self.style], order=self.order).many(24, self.batch)

    def make_world(self) -> None:
        self.world = overworld(64, 24, self.seed, towns=7)
        self.chosen = min(self.chosen, max(0, len(self.world.towns) - 1))
        self.town_seed = 0
        self.make_town()

    def make_town(self) -> None:
        if not self.world.towns:
            self.town = None
            return
        t = self.world.towns[self.chosen]
        self.town = town(t.name, t.seed + self.town_seed, t.size, **self.fit(t.size))
        self.building = 0

    def python(self) -> str:
        if PAGES[self.page] == "names":
            return f"Names.style({STYLES[self.style]!r}, order={self.order}).many(24, {self.batch})"
        if PAGES[self.page] == "world":
            return f"overworld(64, 24, {self.seed}, towns=7)"
        t = self.world.towns[self.chosen]
        size = "".join(f", {k}={v}" for k, v in self.fit(t.size).items())
        return f"town({t.name!r}, {t.seed + self.town_seed}, {t.size}{size})"

    @staticmethod
    def fit(size: int) -> dict:
        """Town sizes that fit a 100 × 28 screen beside the list of buildings."""
        return {1: {}, 2: {"height": 22}, 3: {"width": 60, "height": 22}}[size]

    # ------------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k, page = str(ev), PAGES[self.page]
        if k in ("1", "2", "3"):
            self.page = int(k) - 1
        elif k in ("space", "n"):
            if page == "names":
                self.batch += 1
                self.make_names()
            elif page == "world":
                self.seed += 1
                self.make_world()
            else:
                self.town_seed += 1
                self.make_town()
        elif page == "names" and k in ("left", "right"):
            self.style = (self.style + (1 if k == "right" else -1)) % len(STYLES)
            self.make_names()
        elif page == "names" and k == "o":
            self.order = 2 if self.order == 3 else 3
            self.make_names()
        elif page == "world" and k in ("up", "down", "tab") and self.world.towns:
            self.chosen = (self.chosen + (-1 if k == "up" else 1)) % len(self.world.towns)
            self.town_seed = 0
            self.make_town()
        elif page == "world" and k == "enter" and self.town is not None:
            self.page = 2
        elif page == "town" and k in ("up", "down", "tab") and self.town and self.town.buildings:
            self.building = (self.building + (-1 if k == "up" else 1)) % len(self.town.buildings)
        elif page == "town" and k == "escape":
            self.page = 1
        elif k == "c":
            self.app.copy(self.python())
            self.app.toast("Copied the Python", "good", 1.5)
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    # -------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"[{i + 1} {p}]" if i == self.page else f"{i + 1} {p}" for i, p in enumerate(PAGES))
        s.text(1, 0, f"Atlas · {tabs}"[:W - 2], "#c8c0b0 on #10141c")
        getattr(self, "draw_" + PAGES[self.page])(s, W, H)

    def draw_names(self, s: Surface, W: int, H: int) -> None:
        s.text(1, 2, f"◀ {STYLES[self.style]} ▶   order {self.order}", "bold #ffd27a")
        examples = NAME_STYLES[STYLES[self.style]]
        s.text(1, 3, ("from: " + ", ".join(examples[:8]) + ", …")[:W - 2], "#6a6258")
        per = max(1, (W - 2) // 18)
        for i, name in enumerate(self.names):
            r, c = 5 + i // per, 1 + (i % per) * 18
            if r < H - 2:
                s.text(c, r, name[:17], "#f0e0c0")
        key_hints(s, H - 1, [("1-3", "page"), ("←→", "style"), ("space", "more"), ("o", "order"), ("c", "copy"),
                             ("q", "quit")], 1)

    def draw_world(self, s: Surface, W: int, H: int) -> None:
        m = self.world.map
        ox, oy = 1, 2
        for y, row in enumerate(m.rows[:H - 4]):
            for x, ch in enumerate(row[:W - 30]):
                s.text(ox + x, oy + y, " " if ch in "~-" else ch, LAND.get(ch, "#c8c0b0"))
        for i, t in enumerate(self.world.towns):
            x, y = t.at
            if x < W - 30 and y < H - 4:
                on = i == self.chosen
                label = f" {t.name} "
                lx = max(ox, min(ox + x - len(label) // 2, ox + W - 31 - len(label)))
                ly = oy + y - 1 if y > 0 else oy + y + 1
                s.text(lx, ly, label, "bold #10141c on #ffd27a" if on else "#f0e0c0 on #2a2420")
        side = W - 28
        s.text(side, 2, "Towns", "bold #ffd27a")
        for i, t in enumerate(self.world.towns):
            if 3 + i >= H - 2:
                break
            on = i == self.chosen
            s.text(side, 3 + i, f"{'›' if on else ' '} {t.name:<14} {t.kind}"[:27], "bold #ffd27a" if on else "#c8c0b0")
        r = 4 + len(self.world.towns)
        s.text(side, r, f"{len(self.world.roads)} roads, {sum(len(w) for w in self.world.roads)} steps"[:27], "#a8a090")
        s.text(side, r + 1, f"seed {self.seed}", "#6a6258")
        key_hints(s, H - 1, [("1-3", "page"), ("↑↓", "town"), ("enter", "walk in"), ("space", "new world"),
                             ("c", "copy"), ("q", "quit")], 1)

    def draw_town(self, s: Surface, W: int, H: int) -> None:
        tw = self.town
        if tw is None:
            s.text(2, 3, "No towns on this world: space on the world page makes another.", "#a8a090")
            return
        side = W - 34
        chosen = tw.buildings[self.building] if tw.buildings else None
        lit = set(chosen.room.cells()) if chosen else set()
        ox, oy = 1, 3
        s.text(1, 2, f"{tw.name} · {self.world.towns[self.chosen].kind}", "bold #ffd27a")
        for y, row in enumerate(tw.map.rows[:H - 5]):
            for x, ch in enumerate(row[:side - 2]):
                style = STREETS.get(ch, "#c8c0b0")
                glyph = {'"': " ", ",": " ", ":": " "}.get(ch, ch)
                if (x, y) in lit:
                    style = "bold #10141c on #ffd27a" if ch != "+" else "bold #ffffff on #b03a2a"
                s.text(ox + x, oy + y, glyph, style)
        s.text(side, 2, "Buildings", "bold #ffd27a")
        for i, b in enumerate(tw.buildings):
            if 3 + i >= H - 2:
                break
            on = i == self.building
            s.text(side, 3 + i, f"{'›' if on else ' '} {b.kind:<8} {b.name}"[:33], "bold #ffd27a" if on else "#c8c0b0")
        key_hints(s, H - 1, [("1-3", "page"), ("↑↓", "building"), ("space", "lay out again"), ("esc", "world"),
                             ("c", "copy"), ("q", "quit")], 1)


__all__ = ["AtlasScene", "PAGES"]
