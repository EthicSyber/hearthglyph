"""The minds gallery: guards run by behaviour trees, goblins weighing their needs.

    hearthglyph minds

You're the ``@``; arrows move (everyone else takes a turn when you do, or in real time with
``t``), ``.`` waits, walking into a creature hits it. Pages:

1. **tree**: three guards (``g``) on a behaviour tree: patrol from room to room, chase you
   when they see you, hit you when they're next to you, search where they last saw you, run
   off to lick their wounds when hurt;
2. **utility**: four goblins (``o``) who get hungry and greedy and scared: each turn every
   choice (eat ``%``, grab gold ``$``, fight, flee, wander, rest) is scored from what the goblin
   feels and sees, and the best wins.

``tab`` or a click chooses whose mind is shown on the right; ``r`` starts again with the next
map, ``q`` quits.
"""
from __future__ import annotations

import random

from ..engine.generate import rooms
from ..engine.minds import (FAILURE, RUNNING, SUCCESS, Blackboard, Choice, Consideration, Curve, Reasoner, Tree,
                            build)
from ..engine.paths import DijkstraMap, Grid, astar
from ..term import Key, Mouse, Scene, Surface, key_hints
from ..term.fov import line_of_sight

PAGES = ("tree", "utility")
SIGHT = 8
YOU_HP = 30

#: The guards' behaviour tree, as data.
GUARD_TREE = ["selector",
              ["sequence", {"name": "wounded"}, "hurt?", "lick wounds"],
              ["sequence", {"name": "fight", "memory": False}, "sees you?", "remember you",
               ["selector", ["sequence", "next to you?", "hit"], "chase"]],
              ["sequence", {"name": "search"}, "remembers you?", ["timeout", {"seconds": 12}, "go where seen"],
               ["wait", {"seconds": 3, "name": "look round"}], "forget"],
              ["sequence", {"name": "patrol"}, "walk to next room", ["wait", {"seconds": [1, 3], "name": "stand"}]]]


class Creature:
    def __init__(self, kind: str, at: tuple[int, int], hp: int, seed: int):
        self.kind, self.at, self.hp, self.max_hp = kind, at, hp, hp
        self.rng = random.Random(seed)
        self.bb = Blackboard(me=self)
        self.tree: Tree | None = None
        self.mind: Reasoner | None = None
        self.hunger = self.rng.uniform(0.1, 0.5)
        self.greed = self.rng.uniform(0.3, 0.9)
        self.said = ""
        self.gold = 0

    @property
    def alive(self) -> bool:
        return self.hp > 0


class MindsScene(Scene):
    """The minds gallery (see the module's notes)."""
    animated = True

    def __init__(self, seed: int = 3):
        self.seed = seed
        self.page = 0
        self.realtime = False
        self.clock = 0.0
        self.chosen = 0
        self.reset()

    # ----------------------------------------------------------------- state
    def reset(self) -> None:
        m = rooms(50, 18, seed=self.seed, smallest=4, largest=9, doors=0.0, loops=0.2)
        self.map = m
        self.rows = [r.replace(",", ".") for r in m.rows]
        self.g = Grid.from_rows(self.rows)
        self.rng = random.Random(self.seed)
        self.you, self.hp = m.start, YOU_HP
        self.turns = 0
        self.log: list[str] = []
        self.creatures: list[Creature] = []
        far = [c for c in self.g.cells() if abs(c[0] - self.you[0]) + abs(c[1] - self.you[1]) > 12]
        if PAGES[self.page] == "tree":
            for i, at in enumerate(self.rng.sample(far, 3)):
                c = Creature("g", at, 8, self.seed * 10 + i)
                c.tree = build(GUARD_TREE, self.guard_leaves(c), seed=self.seed * 10 + i)
                c.bb["room"] = self.rng.randrange(len(m.rooms))
                self.creatures.append(c)
            self.food, self.gold = set(), set()
        else:
            for i, at in enumerate(self.rng.sample(far, 4)):
                c = Creature("o", at, 5, self.seed * 10 + i)
                c.mind = Reasoner(self.goblin_choices(c), stick=0.08)
                self.creatures.append(c)
            free = [c for c in self.g.cells() if c != self.you and c not in {g.at for g in self.creatures}]
            picks = self.rng.sample(free, 14)
            self.food, self.gold = set(picks[:6]), set(picks[6:])
        self.chosen = 0
        self.think_all(first=True)

    def opaque(self, x: int, y: int) -> bool:
        return not self.g.walkable(x, y)

    def sees(self, c: Creature) -> bool:
        return abs(c.at[0] - self.you[0]) + abs(c.at[1] - self.you[1]) <= SIGHT * 1.4 and \
            max(abs(c.at[0] - self.you[0]), abs(c.at[1] - self.you[1])) <= SIGHT and \
            line_of_sight(c.at, self.you, self.opaque)

    def taken(self, me: Creature) -> set[tuple[int, int]]:
        return {c.at for c in self.creatures if c is not me and c.alive} | {self.you}

    def step_to(self, c: Creature, goal: tuple[int, int]) -> bool:
        """One step along the way to ``goal``; False if there's no way (or it's there)."""
        if c.at == goal:
            return False
        route = astar(self.g, c.at, goal, blocked=self.taken(c) - {goal})
        if not route or len(route) < 2 or route[1] == self.you or route[1] in self.taken(c):
            return False
        c.at = route[1]
        return True

    def step_from(self, c: Creature) -> bool:
        away = DijkstraMap(self.g, [self.you]).flee()
        nxt = away.step(*c.at, blocked=self.taken(c))
        if nxt is None:
            return False
        c.at = nxt
        return True

    def next_to(self, c: Creature) -> bool:
        return max(abs(c.at[0] - self.you[0]), abs(c.at[1] - self.you[1])) == 1 and \
            (c.at[0] == self.you[0] or c.at[1] == self.you[1])

    def hit_you(self, c: Creature, damage: int) -> None:
        self.hp = max(0, self.hp - damage)
        self.say(f"the {'guard' if c.kind == 'g' else 'goblin'} hits you ({damage})")

    def say(self, text: str) -> None:
        self.log.append(text)
        del self.log[:-4]

    # --------------------------------------------------------------- guards
    def guard_leaves(self, c: Creature) -> dict:
        bb = c.bb

        def hurt(_):
            if c.hp <= 3:
                return True
            return bb.get("healing", False) and c.hp < c.max_hp

        def lick_wounds(_):
            bb["healing"] = True
            if self.sees(c):
                self.step_from(c)
            elif self.turns % 3 == 0:
                c.hp += 1
            if c.hp >= c.max_hp:
                bb["healing"] = False
                return SUCCESS
            return RUNNING

        def remember(_):
            bb["seen"] = self.you
            return SUCCESS

        def hit(_):
            self.hit_you(c, 2)
            return SUCCESS

        def chase(_):
            return RUNNING if self.step_to(c, self.you) else FAILURE

        def go_where_seen(_):
            seen = bb.get("seen")
            if seen is None:
                return FAILURE
            if c.at == seen:
                return SUCCESS
            return RUNNING if self.step_to(c, seen) else SUCCESS

        def forget(_):
            bb.pop("seen", None)
            return SUCCESS

        def walk_to_next_room(_):
            rooms_ = self.map.rooms
            goal = rooms_[bb["room"]].centre
            if c.at == goal or not self.step_to(c, goal):
                bb["room"] = c.rng.randrange(len(rooms_))
                return SUCCESS
            return RUNNING

        return {"hurt?": hurt, "lick wounds": lick_wounds, "sees you?": lambda _: self.sees(c),
                "remember you": remember, "next to you?": lambda _: self.next_to(c), "hit": hit, "chase": chase,
                "remembers you?": lambda _: "seen" in bb, "go where seen": go_where_seen, "forget": forget,
                "walk to next room": walk_to_next_room}

    # -------------------------------------------------------------- goblins
    def nearest(self, c: Creature, things: set) -> tuple[tuple[int, int] | None, float]:
        if not things:
            return None, 99.0
        best = min(things, key=lambda t: abs(t[0] - c.at[0]) + abs(t[1] - c.at[1]))
        return best, abs(best[0] - c.at[0]) + abs(best[1] - c.at[1])

    def goblin_choices(self, c: Creature) -> list[Choice]:
        def you_near(_):
            return abs(c.at[0] - self.you[0]) + abs(c.at[1] - self.you[1]) if self.sees(c) else 99

        def eat(_):
            spot, _d = self.nearest(c, self.food)
            if spot is None:
                return
            if c.at == spot or not self.step_to(c, spot):
                if c.at == spot:
                    self.food.discard(spot)
                    c.hunger = 0.0
                    c.hp = min(c.max_hp, c.hp + 2)

        def grab(_):
            spot, _d = self.nearest(c, self.gold)
            if spot is None:
                return
            if c.at == spot or not self.step_to(c, spot):
                if c.at == spot:
                    self.gold.discard(spot)
                    c.gold += 1
                    c.greed = max(0.0, c.greed - 0.25)

        def fight(_):
            if self.next_to(c):
                self.hit_you(c, 1)
            else:
                self.step_to(c, self.you)

        def flee(_):
            self.step_from(c)

        def wander(_):
            x, y = c.at
            opts = [(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    if self.g.walkable(x + dx, y + dy) and (x + dx, y + dy) not in self.taken(c)]
            if opts:
                c.at = c.rng.choice(opts)

        def rest(_):
            if self.turns % 4 == 0:
                c.hp = min(c.max_hp, c.hp + 1)

        health = Consideration("health", lambda _: c.hp / c.max_hp)
        return [
            Choice("eat", [Consideration("hunger", lambda _: c.hunger, Curve("power", exponent=1.6)),
                           Consideration("food near", lambda _: self.nearest(c, self.food)[1], Curve(invert=True),
                                         0, 40)], eat),
            Choice("grab gold", [Consideration("greed", lambda _: c.greed),
                                 Consideration("gold near", lambda _: self.nearest(c, self.gold)[1],
                                               Curve("power", exponent=0.6, invert=True), 0, 40)], grab, 0.9),
            Choice("fight", [Consideration("you near", you_near, Curve("logistic", middle=0.25, steep=12,
                                                                       invert=True), 0, 12),
                             Consideration("health", lambda _: c.hp / c.max_hp, Curve("logistic", middle=0.5))],
                   fight),
            Choice("flee", [Consideration("you near", you_near, Curve(invert=True), 0, 10),
                            Consideration("hurt", lambda _: c.hp / c.max_hp, Curve("power", exponent=2,
                                                                                    invert=True))], flee, 1.2),
            Choice("rest", [Consideration("hurt", lambda _: c.hp / c.max_hp, Curve(invert=True)),
                            Consideration("safe", you_near, Curve("step", middle=0.5), 0, 20)], rest, 0.7),
            Choice("wander", [health], wander, 0.15),
        ]

    # ------------------------------------------------------------------ turns
    def think_all(self, first: bool = False) -> None:
        for c in self.creatures:
            if not c.alive:
                continue
            if c.tree is not None:
                if not first:
                    c.tree.tick(c.bb, 1.0)
                c.said = c.tree.doing()
            elif c.mind is not None:
                if not first:
                    c.hunger = min(1.0, c.hunger + 0.015)
                    c.greed = min(1.0, c.greed + 0.005)
                    c.mind.act(None)
                else:
                    c.mind.decide(None)
                c.said = c.mind.current.name

    def turn(self) -> None:
        if self.hp <= 0:
            return
        self.turns += 1
        if PAGES[self.page] == "utility" and self.turns % 15 == 0:     # food grows back, gold turns up
            free = [c for c in self.g.cells() if c != self.you and c not in self.food | self.gold
                    and c not in {g.at for g in self.creatures}]
            if len(self.food) < 4:
                self.food.add(self.rng.choice(free))
            elif len(self.gold) < 4:
                self.gold.add(self.rng.choice(free))
        self.think_all()
        if self.hp <= 0:
            self.say("you fall · r to start again")

    def move_you(self, dx: int, dy: int) -> None:
        if self.hp <= 0:
            return
        x, y = self.you[0] + dx, self.you[1] + dy
        for c in self.creatures:
            if c.alive and c.at == (x, y):
                c.hp -= 2
                self.say(f"you hit the {'guard' if c.kind == 'g' else 'goblin'}" + ("" if c.alive else " · it falls"))
                self.turn()
                return
        if self.g.walkable(x, y):
            self.you = (x, y)
        self.turn()

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse) and ev.action == "press" and ev.button == "left":
            at = (ev.x - self._ox, ev.y - self._oy)
            for i, c in enumerate(self.creatures):
                if c.at == at:
                    self.chosen = i
            return True
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        moves = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
        if k in moves:
            self.move_you(*moves[k])
        elif k == ".":
            self.turn()
        elif k in ("1", "2"):
            self.page = int(k) - 1
            self.reset()
        elif k == "tab":
            alive = [i for i, c in enumerate(self.creatures) if c.alive] or [0]
            later = [i for i in alive if i > self.chosen]
            self.chosen = later[0] if later else alive[0]
        elif k == "t":
            self.realtime = not self.realtime
        elif k == "r":
            self.seed += 1
            self.reset()
        elif k in ("q", "escape"):
            self.app.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if not self.realtime:
            return
        self.clock += min(dt, 0.1)
        while self.clock >= 0.3:
            self.clock -= 0.3
            self.turn()

    # ------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(0, 0, " " * W, "on #10141c")
        tabs = "  ".join(f"{i + 1} {p}" for i, p in enumerate(PAGES))
        s.text(1, 0, f"Minds · {tabs} · turn {self.turns}", "#c8c0b0 on #10141c")
        self._ox, self._oy = 1, 2
        seen = {c.at for c in self.creatures}
        for y, row in enumerate(self.rows):
            for x, ch in enumerate(row):
                if self._ox + x >= W - 36 or self._oy + y >= H - 3:
                    continue
                if ch == "#":
                    s.text(self._ox + x, self._oy + y, " ", "on #2a2434")
                else:
                    glyph, style = "·", "#3a3430 on #14121c"
                    if (x, y) in self.food:
                        glyph, style = "%", "#7ad06a on #14121c"
                    elif (x, y) in self.gold:
                        glyph, style = "$", "bold #ffd27a on #14121c"
                    s.text(self._ox + x, self._oy + y, glyph, style)
        chosen = self.creatures[self.chosen] if self.creatures else None
        for i, c in enumerate(self.creatures):
            if c.at in seen and self._oy + c.at[1] < H - 3:
                colour = "#5a5048" if not c.alive else ("#ff6a5a" if c.kind == "g" else "#c0a050")
                bg = " on #3a3048" if c is chosen else ""
                s.text(self._ox + c.at[0], self._oy + c.at[1], c.kind if c.alive else "%", f"bold {colour}{bg}")
        s.text(self._ox + self.you[0], self._oy + self.you[1], "@", "bold #ffffff" if self.hp else "#5a5048")
        row = self._oy + len(self.rows) + 1
        s.text(1, row, f"you ♥ {self.hp}/{YOU_HP}", "#ff8a7a" if self.hp < 10 else "#c8c0b0")
        for i, line in enumerate(self.log[-2:]):
            if row + 1 + i < H - 1:
                s.text(1, row + 1 + i, line[: W - 38], "#a8a090")
        if chosen is not None:
            self.draw_mind(s, W - 35, 2, 34, H - 4, chosen)
        key_hints(s, H - 1, [("arrows", "move"), (".", "wait"), ("1-2", "page"), ("tab", "whose mind"),
                             ("t", "real time"), ("r", "new map"), ("q", "quit")], 1)

    def draw_mind(self, s: Surface, x: int, y: int, width: int, height: int, c: Creature) -> None:
        name = "guard" if c.kind == "g" else "goblin"
        n = self.creatures.index(c) + 1
        s.text(x, y, f"{name} {n} · ♥ {c.hp}/{c.max_hp}"[:width], "bold #ffd27a")
        if not c.alive:
            s.text(x, y + 1, "fallen", "#7a7468")
            return
        if c.tree is not None:
            colours = {SUCCESS: "#7ad06a", FAILURE: "#a05a50", RUNNING: "bold #ffd27a", None: "#5a5450"}
            marks = {SUCCESS: "✓", FAILURE: "✗", RUNNING: "▶", None: " "}
            for i, (depth, node, status) in enumerate(c.tree.trace()):
                if i + 2 >= height:
                    break
                label = node.name if not node.children else (node.name if node.name != node.kind else node.kind)
                s.text(x, y + 2 + i, f"{'  ' * depth}{marks[status]} {label}"[:width], colours[status])
            return
        s.text(x, y + 1, f"hunger {c.hunger:.2f} · greed {c.greed:.2f} · gold {c.gold}"[:width], "#a8a090")
        top = c.mind.scores[0][1] if c.mind.scores else 1
        for i, (choice, score, parts) in enumerate(c.mind.scores):
            r = y + 3 + i * 2
            if r + 1 >= y + height:
                break
            on = choice is c.mind.current
            bar = int(min(1.0, score / max(top, 1e-9)) * 14)
            s.text(x, r, f"{'▶' if on else ' '} {choice.name:<10}", "bold #ffd27a" if on else "#c8c0b0")
            s.text(x + 13, r, "█" * bar + "░" * (14 - bar), "#ffb36b" if on else "#6a5a48")
            s.text(x + 28, r, f"{score:.2f}", "#a8a090")
            detail = " · ".join(f"{p} {v:.1f}" for p, v in parts)
            s.text(x + 2, r + 1, detail[: width - 2], "#6a6258")


__all__ = ["GUARD_TREE", "MindsScene", "PAGES"]
