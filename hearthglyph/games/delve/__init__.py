"""Ember Delve: a roguelike under a town, made only with the engine.

The hearths of the town have gone cold since the Cinder Warden carried the Ember Heart down the
old well. Climb down, floor by floor (rooms on some, caves on others, all new each game), past
rats, bats, slimes, goblin packs, skeletons and wisps; take the Heart from the Warden on the
sixth floor, and carry it back up. The townsfolk keep to their day above, and some of them have
jobs for you: walk into someone to talk. Rest at the inn and buy potions at the shop.

    hearthglyph delve
"""
from __future__ import annotations

from typing import Any

from ...engine import Achievement, Achievements, AchievementsScene, Stats
from ...engine.generate import Map
from ...engine.loot import sample_tables
from ...engine.places import town
from ...engine.questgen import Ingredients, Progress, QuestBoard, Template
from ...engine.rogue import KINDS, Floor, Run, RogueScene
from ...engine.townlife import TownLife
from ...term.sound import Player

GAME = "delve"
DEPTH = 6
REST, POTION = 10, 15

#: The jobs the townsfolk give: hunts below and errands about town.
JOBS = (
    Template("hunt", ("monsters", "places"), ("Trouble on {place}", "The {monster} problem"),
             ("{monster}s on {place} have been climbing up the well at night. Beat {count} of them, would you?",
              "My lad saw {monster}s down on {place}. Beat {count} and I'll pay you."),
             (("reach", "place", "", "Go down to {place}"), ("beat", "monster", "count", "Beat {count} {monster}s")),
             "That's a weight off. Here, for your trouble.", (15, 40), (2, 4)),
    Template("deliver", ("people",), ("A parcel for {other}", "{giver}'s errand"),
             ("Would you take this to {other}? I can't leave just now.",
              "This needs to reach {other}. They'll be about town somewhere."),
             (("talk", "other", "", "Take the parcel to {other}"),),
             "Thank you kindly.", (5, 15)),
)


class DelveRun(Run):
    """Ember Delve's rules: the :class:`~hearthglyph.engine.rogue.Run` with the town on top,
    its people, the inn and shop, and their quests."""

    def __init__(self, seed: int = 0, **kw):
        self.progress = Progress()
        self.life: TownLife | None = None
        self.board: QuestBoard | None = None
        self.talking = ""
        tables = sample_tables()
        tables["chest"].entries = [e for e in tables["chest"].entries if e.thing != "arrows"]   # no bows to fire
        super().__init__(seed, KINDS, tables=tables, depth=DEPTH, town=_make_town, **kw)
        dagger = self.forge.make("dagger", self.rng, rarity="common")      # what you set out with
        self.hero.pack += [dagger, self.forge.make("potion", self.rng, count=2)]
        self.hero.worn["weapon"] = dagger

    # ------------------------------------------------------------------ town
    def person_at(self, x: int, y: int):
        if self.depth != 0 or self.life is None:
            return None
        for p in self.life.people:
            if p.at == (x, y):
                return p
        return None

    def do_move(self, dx: int, dy: int) -> bool:
        x, y = self.hero.at[0] + dx, self.hero.at[1] + dy
        p = self.person_at(x, y)
        if p is not None:
            self.talk(p)
            return True
        return super().do_move(dx, dy)

    def talk(self, p) -> None:
        self.progress.talk(p.name)
        self.check_quests()
        for q in self.board:
            if q.giver == p.name and q.state == "ready":
                q.turn_in()
                self.hero.gold += q.gold
                self.say(f"{p.name}: “{q.thanks}” (+{q.gold} gold)")
                self.on_event("quest", q)
                return
        for q in self.board:
            if q.giver == p.name and q.state == "new":
                q.accept(self.progress)
                self.say(f"{p.name}: “{q.offer}”")
                self.say(f"New job: {q.title}.")
                return
        for q in self.board:
            if q.giver == p.name and q.state == "active":
                self.say(f"{p.name}: “How's it going? {q.current.text}.”")
                return
        self.say(f"{p.name} the {p.job} is {p.doing}.")

    def check_quests(self) -> None:
        for line in self.board.update(self.progress):
            self.say(line)

    def building_here(self):
        if self.depth != 0:
            return None
        for b in self.town.buildings:
            if b.room.contains(*self.hero.at):
                return b
        return None

    def rest(self) -> bool:
        b = self.building_here()
        if b is None or b.kind != "inn":
            self.say("You can rest at the inn.")
            return False
        if self.hero.gold < REST:
            self.say(f"A bed costs {REST} gold.")
            return False
        self.hero.gold -= REST
        self.hero.hp = self.hero.max_hp
        self.life.advance(8 * 60)
        self.say(f"You sleep at {b.name} and wake rested ({self.life.clock}).")
        return True

    def buy(self) -> bool:
        b = self.building_here()
        if b is None or b.kind != "shop":
            self.say("Potions are sold at the shop.")
            return False
        if self.hero.gold < POTION:
            self.say(f"A potion costs {POTION} gold.")
            return False
        if len(self.hero.pack) >= 20:
            self.say("Your pack is full.")
            return False
        self.hero.gold -= POTION
        stack = next((i for i in self.hero.pack if i.base.key == "potion"), None)
        if stack is not None:
            stack.count += 1
        else:
            self.hero.pack.append(self.forge.make("potion", self.rng))
        self.say(f"You buy a healing potion at {b.name}.")
        return True

    def stepped(self, at: tuple[int, int]) -> None:
        b = self.building_here()
        if b is not None and at == b.door:
            hint = {"inn": f" (r to rest, {REST} gold)", "shop": f" (b to buy a potion, {POTION} gold)"}.get(b.kind, "")
            self.say(f"{b.name[:1].upper() + b.name[1:]}{hint}.")

    def act(self, command: str, *args) -> bool:
        took = super().act(command, *args)
        if took and self.depth == 0 and self.life is not None:
            self.life.advance(2)
            taken = {p.at for p in self.life.people}
            if self.hero.at in taken:                       # someone walked into you: step aside
                for p in self.life.people:
                    if p.at == self.hero.at and p.route:
                        p.route.insert(0, p.at)
        return took

    def enter(self, depth: int, how: str) -> None:
        super().enter(depth, how)
        if depth > 0:
            self.progress.reach(f"floor {depth}")
            if self.board is not None:
                self.check_quests()


def _make_town(run: DelveRun) -> Floor:
    t = town("Emberwell", run.seed, 2, width=48, height=18)
    run.town = t
    run.life = TownLife(t, run.seed, minute=8 * 60, folk=2)
    m = Map(list(t.map.rows), run.seed, "town", start=t.gate)
    well = next((x, y) for y, row in enumerate(m.rows) for x, ch in enumerate(row) if ch == "o")
    f = Floor(0, m, up=t.gate, down=well, lit=True)
    f.special[well] = ">"
    names = [p.name for p in run.life.people]
    places = [f"floor {d}" for d in range(1, DEPTH)]
    monsters = sorted({k.name for k in KINDS if not k.boss and k.depths[0] < DEPTH})
    run.board = QuestBoard(Ingredients(names, places, monsters, home="Emberwell"), min(4, len(names)), run.seed,
                           templates=JOBS)
    run.hero.at = t.gate
    return f


def trophies(stats: Stats, app: Any = None, save: bool = True) -> Achievements:
    return Achievements(GAME, stats, [
        Achievement("down3", "Into the dark", "Reach the third floor", stat="deepest", goal=3),
        Achievement("bottom", "The bottom", "Reach the sixth floor", stat="deepest", goal=DEPTH),
        Achievement("warden", "Warden's end", "Beat the Cinder Warden"),
        Achievement("won", "Hearths alight", "Bring the Ember Heart home"),
        Achievement("jobs", "Good neighbour", "Finish 5 jobs for the townsfolk", stat="jobs", goal=5),
        Achievement("foes", "Delver", "Beat 100 monsters", stat="beaten", goal=100),
    ], app=app, save=save)


class DelveScene(RogueScene):
    """Ember Delve on screen: the town's people drawn, ``r`` rest and ``b`` buy in town,
    ``t`` the achievements."""

    def __init__(self, seed: int = 0, stats: Stats | None = None, save: bool = True, sounds: Player | None = None,
                 back: Any = None):
        self.stats = stats if stats is not None else Stats(GAME, save=save)
        self.save = save
        self.sounds = sounds
        self.trophies = trophies(self.stats, None, save)
        super().__init__(self.new_run, seed, "Ember Delve", back)

    def new_run(self, seed: int) -> DelveRun:
        run = DelveRun(seed, on_event=self.event)
        return run

    def on_enter(self) -> None:
        self.trophies.app = self.app

    def event(self, name: str, data: Any) -> None:
        sound = {"hit": "hit", "hurt": "hurt", "beaten": "thud", "gold": "coin", "pickup": "select", "drink": "chime",
                 "level": "powerup", "floor": "step", "quest": "coin", "won": "fanfare", "dead": "defeat"}.get(name)
        if sound and self.sounds is not None:
            self.sounds.play(sound)
        if name == "floor":
            self.stats.most("deepest", data)
        elif name == "beaten":
            self.stats.add("beaten")
            if data.kind.boss:
                self.trophies.unlock("warden")
        elif name == "quest":
            self.stats.add("jobs")
        elif name == "won":
            self.stats.add("wins")
            self.trophies.unlock("won")

    def extra_key(self, k: str) -> bool:
        run = self.run
        if k == "r":
            run.rest()
        elif k == "b":
            run.buy()
        elif k == "t" and self.app is not None:
            self.app.push(AchievementsScene(self.trophies))
        else:
            return False
        return True

    def hints(self, hints: list) -> list:
        if self.run.depth == 0 and not self.run.over:
            return hints[:-1] + [("r", "rest"), ("b", "buy"), ("t", "trophies"), ("q", "quit")]
        return hints

    def draw_more(self, s, ox, oy, mw, mh) -> None:
        run = self.run
        if run.depth != 0 or run.life is None:
            return
        for p in run.life.people:
            x, y = p.at[0] - ox, p.at[1] - oy
            if 0 <= x < mw and 0 <= y < mh:
                busy = any(q.giver == p.name and q.state in ("new", "ready") for q in run.board)
                s.text(1 + x, 1 + y, "!" if busy else p.name[0], "bold #ffd27a" if busy else "bold #a8d0ff")

    def draw_side(self, s, x, y, width, height) -> None:
        super().draw_side(s, x, y, width, height - 6)
        run = self.run
        jobs = [q for q in run.board if q.state in ("active", "ready")]
        r = y + height - 6
        if run.depth == 0 and run.life is not None:
            s.text(x, r - 1, f"{run.life.clock} in Emberwell", "#6a6258")
        for q in jobs[:5]:
            text = f"Back to {q.giver}" if q.state == "ready" else q.current.text
            n, of = q.done_so_far(run.progress)
            s.text(x, r, f"• {text}{f' ({n}/{of})' if of > 1 else ''}"[:width], "#6ad06a" if q.state == "ready" else "#c8c0b0")
            r += 1


def delve(seed: int | None = None, sounds: Player | None = None, save: bool = True, back: Any = None) -> DelveScene:
    """The game, ready to push (a new seed each time unless one is given)."""
    import random as _random
    return DelveScene(_random.SystemRandom().randrange(1 << 30) if seed is None else seed, save=save, sounds=sounds,
                      back=back)


__all__ = ["DEPTH", "DelveRun", "DelveScene", "JOBS", "delve", "trophies"]
