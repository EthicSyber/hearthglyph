"""__TITLE__: a roguelike made with hearthglyph.

    python game.py                 # play
    python game.py --monsters      # edit the monsters (monsters.json), with the odds of a fight
    python game.py --loot          # edit the things, affixes and rarities (loot.json)

The game is three files beside this one: game.json (its name, how deep it goes, the prize,
what you set out with), monsters.json and loot.json. Change them in the editors or by hand.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from hearthglyph.engine.rogue import RogueGame, RogueScene, load_game
from hearthglyph.term import App

HERE = Path(__file__).parent


def game() -> RogueGame:
    """The game, read from this folder's files."""
    return load_game(HERE)


def scene(seed: int | None = None) -> RogueScene:
    import random
    g = game()
    scene = g.scene(random.SystemRandom().randrange(1 << 30) if seed is None else seed)
    if g.story:
        scene.run.say(g.story)
    return scene


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="__TITLE__: a roguelike")
    ap.add_argument("--monsters", action="store_true", help="edit the monsters")
    ap.add_argument("--loot", action="store_true", help="edit the things, affixes and rarities")
    ap.add_argument("--seed", type=int, help="play this dungeon (the same seed, the same floors)")
    args = ap.parse_args(argv)
    if args.monsters:
        from hearthglyph.bench.monsteredit import MonsterEditor
        App(MonsterEditor(HERE / "monsters.json")).run()
    elif args.loot:
        from hearthglyph.bench.lootedit import LootEditor
        App(LootEditor(HERE / "loot.json")).run()
    else:
        App(scene(args.seed)).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
