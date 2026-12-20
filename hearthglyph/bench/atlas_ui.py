"""The atlas: generated names, an overworld with its towns and roads, and each town's streets.

    hearthglyph atlas

1. **names**: ←→ choose a style (towns, people, dwarves, elves, beasts), space makes more, ``o``
   changes how closely they follow the examples;
2. **world**: an island with towns joined by roads and bridges; ↑↓ or tab choose a town,
   enter (or 3) walks into it, space makes another world;
3. **town**: the chosen town's square, streets and buildings; ↑↓ choose a building to light it
   up, space lays the town out again;
4. **life**: the town's people going about their day: the clock runs (space stops it, ←→ how
   fast), ↑↓ choose someone to follow and see their day;
5. **quests**: the town's notice board: ↑↓ choose, enter takes it on, ``d`` pretends you've done
   the next step, ``t`` hands it in.

``c`` copies the Python for what's shown; ``q`` quits.
"""
from __future__ import annotations

from ..engine.loot import sample_forge, sample_tables
from ..engine.places import NAME_STYLES, Names, overworld, town
from ..engine.questgen import Ingredients, Progress, QuestBoard
from ..engine.townlife import TownLife, clock_text
from ..term import Key, Scene, Surface, key_hints
from .genlab import COLOURS

PAGES = ("names", "world", "town", "life", "quests")
SPEEDS = (5, 15, 30, 60, 120)          # minutes of town time a second
MONSTERS = ("rat", "wolf", "ember slime", "bandit", "cave bat")
THINGS = ("firewood", "iron ore", "candles", "herbs", "flour", "lamp oil")
STYLES = tuple(NAME_STYLES)
LAND = dict(COLOURS)
LAND.update({".": "#6a9a4a on #4a7a3a", "=": "bold #d8b878 on #6a5a3a", "H": "bold #d8b878 on #3a5a8a",
             "o": "bold #ffffff on #8a4a2a", "O": "bold #ffffff on #b03a2a"})
STREETS = {"#": "#2a2420 on #8a6a4a", ".": "#4a3a30 on #c8a878", "+": "bold #ffd27a on #5a3a20",
           ":": "#8a7a60 on #a89878", '"': "#4a7a3a on #3a6a2a", ",": "#9a8a70 on #b8a888",
           "o": "bold #5a8ac0 on #b8a888"}


class AtlasScene(Scene):
    """The atlas (see the module's notes)."""

    @property
    def animated(self) -> bool:
        return PAGES[self.page] == "life" and self.running

    def __init__(self, seed: int = 3):
        self.page = 0
        self.seed = seed
        self.style, self.order, self.batch = 0, 3, seed
        self.chosen, self.building = 0, 0
        self.town_seed = 0
        self.running, self.speed, self.person, self.quest = True, 1, 0, 0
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
        self.life = TownLife(self.town, t.seed, folk=2)
        self.person = 0
        others = [o.name for o in self.world.towns if o is not t]
        self.ingredients = Ingredients([p.name for p in self.life.people if "'s " not in p.name],
                                       others + ["the old mill", "the north woods"], list(MONSTERS), list(THINGS),
                                       home=t.name)
        self.board = QuestBoard(self.ingredients, 5, t.seed, t.size, sample_tables()["rat"], sample_forge())
        self.progress = Progress()
        self.quest = 0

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
        if k in ("1", "2", "3", "4", "5"):
            self.page = int(k) - 1
        elif page in ("life", "quests") and self.town is None:
            return False
        elif page == "life" and k in ("space", "left", "right", "up", "down", "tab"):
            if k == "space":
                self.running = not self.running
            elif k in ("left", "right"):
                self.speed = max(0, min(len(SPEEDS) - 1, self.speed + (1 if k == "right" else -1)))
            else:
                self.person = (self.person + (-1 if k == "up" else 1)) % len(self.life.people)
        elif page == "quests" and k in ("up", "down", "tab", "enter", "d", "t"):
            self.quest_key(k)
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

    def quest_key(self, k: str) -> None:
        qs = self.board.quests
        if k in ("up", "down", "tab"):
            self.quest = (self.quest + (-1 if k == "up" else 1)) % len(qs)
            return
        q = qs[self.quest]
        if k == "enter" and q.state == "new":
            q.accept(self.progress)
        elif k == "d" and q.state == "active":           # pretend the next step is done
            s, p = q.current, self.progress
            if s.goal == "have":
                p.got(s.target, s.count)
            elif s.goal == "beat":
                p.beat(s.target, s.count)
            elif s.goal == "reach":
                p.reach(s.target)
            elif s.goal == "talk":
                p.talk(s.target)
                p.follow(s.target)
            else:
                p.follow(s.target.partition("@")[0])
                p.reach(s.target.partition("@")[2])
            self.board.update(p)
        elif k == "t" and q.state == "ready":
            q.turn_in()

    def update(self, dt: float) -> None:
        if PAGES[self.page] == "life" and self.running and self.town is not None:
            self.life.advance(min(dt, 0.1) * SPEEDS[self.speed])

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
        key_hints(s, H - 1, [("1-5", "page"), ("←→", "style"), ("space", "more"), ("o", "order"), ("c", "copy"),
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
        key_hints(s, H - 1, [("1-5", "page"), ("↑↓", "town"), ("enter", "walk in"), ("space", "new world"),
                             ("c", "copy"), ("q", "quit")], 1)

    def draw_map(self, s: Surface, ox: int, oy: int, width: int, height: int, lit: set = frozenset(),
                 night: bool = False) -> None:
        for y, row in enumerate(self.town.map.rows[:height]):
            for x, ch in enumerate(row[:width]):
                style = STREETS.get(ch, "#c8c0b0")
                if night:
                    style = style.replace("on #3a6a2a", "on #1a2a1a").replace("on #a89878", "on #4a4438") \
                        .replace("on #b8a888", "on #4a4438").replace("on #8a6a4a", "on #3a2a20")
                glyph = {'"': " ", ",": " ", ":": " "}.get(ch, ch)
                if (x, y) in lit:
                    style = "bold #10141c on #ffd27a" if ch != "+" else "bold #ffffff on #b03a2a"
                s.text(ox + x, oy + y, glyph, style)

    def draw_life(self, s: Surface, W: int, H: int) -> None:
        if self.town is None:
            return self.draw_town(s, W, H)
        life, side = self.life, W - 34
        hour = (life.minute % 1440) / 60
        night = hour < 6 or hour >= 21
        s.text(1, 2, f"{self.town.name} · {life.clock} · ×{SPEEDS[self.speed]} min/s"
               + ("" if self.running else " · stopped"), "bold #ffd27a")
        self.draw_map(s, 1, 3, side - 2, H - 5, night=night)
        chosen = life.people[self.person]
        for p in life.people:
            x, y = p.at
            if x < side - 2 and y < H - 5:
                on = p is chosen
                glyph = p.name[0] if "'s " not in p.name else p.name.split("'s ")[1][0]
                s.text(1 + x, 3 + y, glyph, ("bold #10141c on #ffd27a" if on else
                                            "bold #ffffff" + ("" if not p.walking else " underline")))
        s.text(side, 2, f"{chosen.name}"[:33], "bold #ffd27a")
        s.text(side, 3, f"{chosen.job} · {chosen.doing}"[:33], "#f0e0c0")
        s.text(side, 4, life.where(chosen)[:33], "#a8a090")
        now = chosen.schedule.at(life.minute)
        for i, a in enumerate(chosen.schedule.activities):
            if 6 + i >= H - 2:
                break
            on = a is now
            s.text(side, 6 + i, f"{'›' if on else ' '} {clock_text(a.start)} {a.doing} ({a.place})"[:33],
                   "bold #ffd27a" if on else "#a8a090")
        key_hints(s, H - 1, [("1-5", "page"), ("space", "stop/go"), ("←→", "speed"), ("↑↓", "who"), ("q", "quit")], 1)

    def draw_quests(self, s: Surface, W: int, H: int) -> None:
        if self.town is None:
            return self.draw_town(s, W, H)
        s.text(1, 2, f"The notice board in {self.town.name}", "bold #ffd27a")
        colours = {"new": "#c8c0b0", "active": "#ffd27a", "ready": "#6ad06a", "done": "#6a6258", "failed": "#a05a50"}
        for i, q in enumerate(self.board):
            on = i == self.quest
            s.text(1, 4 + i, f"{'›' if on else ' '} {q.title} ({q.kind}, {q.state})"[:W // 2 - 2],
                   ("bold " if on else "") + colours[q.state])
        q = self.board.quests[self.quest]
        x, r = W // 2, 4
        s.text(x, 2, q.title[:W - x - 1], "bold #ffd27a")
        for line in _wrap(f"{q.giver}: “{q.offer}”", W - x - 1):
            s.text(x, r, line, "#f0e0c0")
            r += 1
        r += 1
        for i, st in enumerate(q.stages):
            done = i < q.stage or q.state in ("ready", "done")
            here = i == q.stage and q.state == "active"
            got = ""
            if here and st.count > 1:
                n, of = q.done_so_far(self.progress)
                got = f" ({n}/{of})"
            s.text(x, r, f"{'✓' if done else '›' if here else '·'} {st.text}{got}"[:W - x - 1],
                   "#6ad06a" if done else "bold #ffd27a" if here else "#a8a090")
            r += 1
        reward = ", ".join([f"{q.gold} gold"] + q.reward)
        s.text(x, r + 1, f"Reward: {reward}"[:W - x - 1], "#c8c0b0")
        for i, line in enumerate(q.log[-(H - r - 6):] if H - r - 6 > 0 else []):
            s.text(x, r + 3 + i, line[:W - x - 1], "#6a6258")
        key_hints(s, H - 1, [("1-5", "page"), ("↑↓", "quest"), ("enter", "take on"), ("d", "do the next step"),
                             ("t", "hand in"), ("q", "quit")], 1)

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
        self.draw_map(s, ox, oy, side - 2, H - 5, lit)
        s.text(side, 2, "Buildings", "bold #ffd27a")
        for i, b in enumerate(tw.buildings):
            if 3 + i >= H - 2:
                break
            on = i == self.building
            s.text(side, 3 + i, f"{'›' if on else ' '} {b.kind:<8} {b.name}"[:33], "bold #ffd27a" if on else "#c8c0b0")
        key_hints(s, H - 1, [("1-5", "page"), ("↑↓", "building"), ("space", "lay out again"), ("esc", "world"),
                             ("c", "copy"), ("q", "quit")], 1)


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return out + ([line] if line else [])


__all__ = ["AtlasScene", "PAGES"]
