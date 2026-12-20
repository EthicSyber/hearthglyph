"""__TITLE__: a fighting game made with hearthglyph.

    python game.py                         # play: arcade, versus, two players, training, trials
    python game.py --edit fighters/1-ash.json      # a fighter: body, colours, poses, buttons, costumes
    python game.py --moves fighters/1-ash.json     # its moves, frame by frame
    python game.py --stage stages/1-the-yard.json  # a stage: sky, floor and layers
"""
from __future__ import annotations

import argparse
from pathlib import Path

from hearthglyph.engine.fightgame import FightGame
from hearthglyph.term import App

HERE = Path(__file__).parent
TITLE = "__TITLE__"


def game(**kw) -> FightGame:
    """The game's menu, over this folder's fighters, stages and endings."""
    kw.setdefault("replays", HERE / "replays")
    return FightGame(HERE, title=TITLE.upper(), subtitle="a fighting game", game="__SLUG__", **kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"{TITLE}: a fighting game")
    ap.add_argument("--edit", metavar="FIGHTER", help="edit a fighter in the fighter editor")
    ap.add_argument("--moves", metavar="FIGHTER", help="edit a fighter's moves in the move editor")
    ap.add_argument("--stage", metavar="STAGE", help="edit a stage in the stage editor")
    args = ap.parse_args(argv)
    if args.edit:
        from hearthglyph.bench.fighteredit import FighterEditor
        scene = FighterEditor(args.edit)
    elif args.moves:
        from hearthglyph.bench.moveedit import MoveEditor
        scene = MoveEditor(args.moves)
    elif args.stage:
        from hearthglyph.bench.stageedit import StageEditor
        scene = StageEditor(args.stage)
    else:
        from hearthglyph.games.options import sounds
        scene = game(sounds=sounds())
    App(scene).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
