"""Tutorial 23: a roguelike of your own, the Candle Warrens.

Pell the chandler goes down into the warrens under the chandlery, three floors of rooms and
caves made new each game, after the Last Candle, which the Wax King keeps on the bottom floor.
Pell's candle burns down a little every turn, and the less wax there is, the less Pell sees.
Candle stubs found on the way make it tall again. Bring the Last Candle back up out of the first
floor to win.

    python examples/t23_warrens.py                  # play (--seed N for the same floors again)
    python examples/t23_warrens.py --odds           # how a fight with each monster tends to go
    python examples/t23_warrens.py --save warrens   # the game as files, for the editors
    python examples/t23_warrens.py --folder warrens # play from those files
"""
from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass
from pathlib import Path

from hearthglyph.engine.loot import AFFIXES, PREFIX, SUFFIX, Affix, Base, Forge, Gold, LootTable
from hearthglyph.engine.rogue import Hero, Kind, RogueGame, RogueScene, Run, fight_odds, load_game, save_loot, save_monsters
from hearthglyph.term import App

TITLE = "The Candle Warrens"
PRIZE = "the Last Candle"
STORY = "The lamps are dying. Fetch the Last Candle from the Wax King below."

# ----------------------------------------------------------------------- the monsters
#            key       name             glyph colour     hp atk def speed sight depths   weight loot      xp brave pack
KINDS = (
    Kind("moth", "dusk moth", "m", "#c8b8e0", 3, 2, 0, 2.0, 9, (1, 3), 3.0, "", 1),
    Kind("tallow", "tallow slime", "t", "#e8d8a0", 9, 3, 1, 0.5, 5, (1, 3), 2.0, "pockets", 2),
    Kind("thief", "candle thief", "c", "#a07a5a", 7, 4, 0, 1.0, 8, (2, 3), 2.0, "pockets", 3, 0.4, 2),
    Kind("king", "the Wax King", "K", "#fff0b0", 50, 8, 2, 1.0, 9, (99, 99), 0.0, "king", 25, boss=True),
)

# --------------------------------------------------------------------- the things
BASES = (
    Base("snuffer", "Snuffer", "weapon", {"attack": 4}, ("melee",), 1, 15, "/"),
    Base("knife", "Wick Knife", "weapon", {"attack": 4, "crit": 10}, ("blade", "melee"), 1, 25, "-"),
    Base("poker", "Kiln Poker", "weapon", {"attack": 7}, ("melee",), 2, 40, "|"),
    Base("apron", "Wax Apron", "armour", {"defence": 2}, ("body",), 1, 20, "["),
    Base("lantern", "Lantern", "trinket", {"light": 2}, ("light",), 1, 30, '"'),
    Base("cake", "Honey Cake", "potion", {"heal": 15}, (), 1, 8, "%", stack=5),
    Base("stub", "Candle Stub", "wax", {}, (), 1, 2, "i", stack=9),
)
OWN_AFFIXES = (
    Affix("bright", "Bright", PREFIX, {"light": (1, 2)}, ("light",)),
    Affix("waxed", "Waxed", PREFIX, {"defence": (1, 3)}, ("armour",)),
    Affix("tallow", "of Tallow", SUFFIX, {"health": (3, 8)}, ()),
) + tuple(a for a in AFFIXES if a.key in ("flaming", "keen"))       # two of the sample affixes too


def forge() -> Forge:
    return Forge(BASES, OWN_AFFIXES)            # the usual five rarities


def tables() -> dict[str, LootTable]:
    gear = LootTable([("snuffer", 2), ("knife", 2), ("poker", 2), ("apron", 3), ("lantern", 2)], name="gear")
    return {
        "gear": gear,
        "chest": LootTable([(gear, 4), ("stub", 4), ("cake", 2, (1, 2)), (Gold(5, 20), 3)], rolls=(1, 3), name="chest"),
        "pockets": LootTable([(None, 4), (Gold(1, 6), 3), ("stub", 2)], name="pockets"),
        "king": LootTable([(gear, 1)], rolls=2, always=[(Gold(40, 80), 1)], name="king", luck=1.5),
    }


def game() -> RogueGame:
    """The game as data: what the editors read and write."""
    return RogueGame(TITLE, KINDS, forge(), tables(), depth=3, prize=PRIZE,
                     start=[["snuffer", "common"], ["cake", 2], ["stub", 1]], story=STORY)


# ---------------------------------------------------------------- rules of its own
WAX, MOST, STUB = 100, 150, 40       # wax to start with, the most a candle holds, a stub's worth


@dataclass
class Chandler(Hero):
    """A hero with a candle: the more wax, the further Pell sees."""
    wax: int = WAX

    @property
    def sight(self) -> int:
        return 2 + min(6, self.wax // 20) + min(3, self.stat("light"))


class CandleRun(Run):
    """The usual rules, and a candle that burns down."""

    def act(self, command: str, *args) -> bool:
        took = super().act(command, *args)
        if took and not self.over:
            self.burn()
        return took

    def burn(self) -> None:
        h = self.hero
        if h.wax > 0:
            h.wax -= 1
            if h.wax == 20:
                self.say("Your candle gutters. Light a stub (w) before it goes out.")
            elif h.wax == 0:
                self.say("Your candle goes out. You can hardly see a thing.")
            self.look()                      # sight shrinks as the wax goes

    def do_use(self, index: int) -> bool:
        h = self.hero
        if 0 <= index < len(h.pack) and h.pack[index].base.kind == "wax":
            if h.wax >= MOST:
                self.say("Your candle is as tall as it gets.")
                return False
            h.wax = min(MOST, h.wax + STUB)
            stub = h.pack[index]
            stub.count -= 1
            if stub.count <= 0:
                h.pack.pop(index)
            self.say("You light a stub from your candle. It burns tall again.")
            self.look()
            return True
        return super().do_use(index)         # cakes, and the things you wear

    def light_stub(self) -> bool:
        stub = next((i for i, t in enumerate(self.hero.pack) if t.base.kind == "wax"), None)
        if stub is None:
            self.say("You have no stubs left.")
            return False
        return self.act("use", stub)


def new_run(seed: int, g: RogueGame | None = None) -> CandleRun:
    run = (g or game()).run(seed, rules=CandleRun, hero=Chandler("Pell"))
    run.say(STORY)
    return run


# ------------------------------------------------------------------------ the screen
class CandleScene(RogueScene):
    """The usual screen, with the candle in the side panel and ``w`` to light a stub."""

    def __init__(self, seed: int = 0, g: RogueGame | None = None, back=None):
        super().__init__(lambda s: new_run(s, g), seed, TITLE, back)

    def extra_key(self, k: str) -> bool:
        if k == "w":
            self.run.light_stub()
            return True
        return False

    def hints(self, hints: list) -> list:
        return hints if self.run.over else hints[:-1] + [("w", "light a stub"), hints[-1]]

    def draw_side(self, s, x, y, width, height) -> None:
        super().draw_side(s, x, y, width, height - 2)
        wax = self.run.hero.wax
        bar = round(10 * wax / MOST)
        color = "#ffd27a" if wax > 20 else "#ff6a5a"
        s.text(x, y + height - 1, f"i {'█' * bar}{'░' * (10 - bar)} wax {wax}"[:width], color)


# ------------------------------------------------------------------------- files
def save(folder) -> None:
    """The game as three files: open them in ``hearthglyph monsteredit`` and ``lootedit``."""
    g, base = game(), Path(folder)
    base.mkdir(parents=True, exist_ok=True)
    save_monsters(base / "monsters.json", g.kinds)
    save_loot(base / "loot.json", g.forge, g.tables)
    (base / "game.json").write_text(json.dumps({"name": g.name, "depth": g.depth, "prize": g.prize, "start": g.start,
                                                "story": g.story}, indent=1) + "\n", encoding="utf-8")


def odds() -> list[str]:
    """How a fight with each monster tends to go on each floor it lives on, alone and toe to toe,
    for Pell with what Pell sets out with, a level up for each floor down."""
    out, deepest = [], game().depth
    for floor in range(1, deepest + 1):
        run = new_run(0)
        while run.hero.level < floor:
            run.gain(run.hero.next_level() - run.hero.xp)
        for k in KINDS:
            if k.depths[0] <= floor <= k.depths[1] or (k.boss and floor == deepest):
                o = fight_odds(k, floor, run.hero)
                out.append(f"floor {floor} {k.name:<14} won {o['won']:4.0%} · {o['blows']:.1f} blows · "
                           f"costs {o['hurt']:4.0%} of Pell's health")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Tutorial 23: the Candle Warrens")
    ap.add_argument("--seed", type=int, help="play these floors (the same seed, the same warrens)")
    ap.add_argument("--odds", action="store_true", help="how a fight with each monster tends to go, and stop")
    ap.add_argument("--save", metavar="FOLDER", help="write the game as files, and stop")
    ap.add_argument("--folder", metavar="FOLDER", help="play the game from files")
    args = ap.parse_args(argv)
    if args.odds:
        print("\n".join(odds()))
        return 0
    if args.save:
        save(args.save)
        print(f"saved {args.save}: hearthglyph monsteredit {args.save}/monsters.json  (or lootedit loot.json)")
        return 0
    g = load_game(args.folder) if args.folder else None
    seed = random.SystemRandom().randrange(1 << 30) if args.seed is None else args.seed
    App(CandleScene(seed, g)).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
