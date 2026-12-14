"""Tutorial 9 - a tiny roguelike from the realm pieces.

    python examples/t09_crawler.py

A generated dungeon, field of view with remembered tiles, monsters that chase
you, bump-to-fight with the battle formulas, and stairs to win. Arrows/WASD
move, q quits.
"""
from __future__ import annotations

import random

from hearthglyph.realm import Battle, Command, Entity, Vec, bsp_dungeon, default_party, roll_encounter
from hearthglyph.realm.geometry import KEY_DIRS
from hearthglyph.realm.ui import draw_area
from hearthglyph.realm.world import Area, Chase
from hearthglyph.term import App, Key, LogView, Rect, Scene, Surface, gauge, key_hints, panel


class Crawler(Scene):
    animated = True

    def __init__(self, seed: int = 3) -> None:
        self.rng = random.Random(seed)
        dungeon = bsp_dungeon(60, 24, self.rng)
        self.area = Area("crawl", "The Crawl", dungeon.map, kind="dungeon", dark=True)
        self.area.map[dungeon.exit] = "stairs_down"
        for room in dungeon.rooms[1:]:
            spot = room.random_cell(self.rng)
            if self.area.map.walkable(*spot):
                self.area.entities.append(Entity("goblin", "g", "#8fd06a", spot, "monster",
                                                 brain=Chase(sight=6, fakeout=0.2), tier="meadow"))
        self.party = default_party()
        self.hero = self.party.members[0]          # one hero is enough here
        self.pos = dungeon.start
        self.log = LogView()
        self.visible: set = set()
        self.over = False
        self.look()
        self.log.add("Find the [bold #ffcf5a]>[/] stairs. Bump monsters to fight.")

    def look(self) -> None:
        self.visible = self.area.map.fov(self.pos.x, self.pos.y, 6)
        self.area.map.explore(self.visible)

    def fight(self, monster: Entity) -> None:
        """One exchange of blows using the battle engine's damage rules."""
        foe = roll_encounter("meadow", self.rng)[0]
        battle = Battle(self.party, [foe], self.rng)
        while not battle.over:
            for ev in battle.execute(Command("attack", self.hero, [foe])):
                self.log.add(ev.text)
            if not battle.over:
                for ev in battle.execute(Command("attack", foe, [self.hero])):
                    self.log.add(f"[red]{ev.text}[/]")
        if battle.outcome == "victory":
            self.area.remove(monster)
        else:
            self.over = True
            self.log.add("[bold red]You fall in the dark. Press q.[/]")

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "q":
            self.app.quit()
            return True
        d = KEY_DIRS.get(str(ev))
        if d is None or self.over:
            return False
        target = self.pos + d
        monster = self.area.entity_at(target, blocking_only=True)
        if monster:
            self.fight(monster)
        elif self.area.map.walkable(*target):
            self.pos = target
            if self.area.map.key(*target) == "stairs_down":
                self.over = True
                self.log.add("[bold #ffcf5a]You escape down the stairs. You win! Press q.[/]")
        self.look()
        return True

    def update(self, dt: float) -> None:
        if self.over:
            return
        for e in list(self.area.entities):
            e.timer += dt
            if e.brain and e.timer >= e.brain.interval:
                e.timer = 0
                step = e.brain.step(e, self.area, self.pos, self.rng)
                if step:
                    new = e.pos + step
                    if new == self.pos:
                        self.fight(e)
                    elif self.area.monster_can_enter(new):
                        e.pos = new

    def draw(self, s: Surface) -> None:
        body, footer = Rect(0, 0, s.width, s.height).split_rows(None, 1)
        view, side = body.split_cols(None, 28)
        m = panel(s, view, "The Crawl", focus=True)
        cam = Vec(max(0, min(self.area.map.width - m.width, self.pos.x - m.width // 2)),
                  max(0, min(self.area.map.height - m.height, self.pos.y - m.height // 2)))
        draw_area(m, self.area, cam, self.visible, self.pos)
        p = panel(s, side, self.hero.name)
        gauge(p, 0, 0, p.width, self.hero.hp, self.hero.max_hp, fill="#7ccf6b",
              label=f"HP {self.hero.hp}/{self.hero.max_hp}")
        self.log.draw(p.sub(0, 2, p.width, p.height - 2))
        key_hints(s, footer.y, [("arrows", "move"), ("q", "quit")])


def make_scene(seed: int = 3) -> Scene:
    return Crawler(seed)


if __name__ == "__main__":
    App(make_scene(), title="The Crawl").run()
