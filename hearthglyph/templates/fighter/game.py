"""__TITLE__: a fighting game made with hearthglyph.

    python game.py                         # play: arcade, versus, two players, online, training, trials
    python game.py --host                  # wait for a friend to join from another computer
    python game.py --join ADDRESS --key KEY        # join one, with what the host's screen shows
    python game.py --edit fighters/1-ash.json      # a fighter: body, colours, poses, buttons, costumes
    python game.py --moves fighters/1-ash.json     # its moves, frame by frame
    python game.py --stage stages/1-the-yard.json  # a stage: sky, floor and layers
"""
from __future__ import annotations

import argparse
from pathlib import Path

from hearthglyph.engine.fightgame import FightGame
from hearthglyph.term import App
from hearthglyph.term.net import DEFAULT_PORT

HERE = Path(__file__).parent
TITLE = "__TITLE__"


def game(**kw) -> FightGame:
    """The game's menu, over this folder's fighters, stages and endings."""
    kw.setdefault("replays", HERE / "replays")
    kw.setdefault("command", "python game.py")          # shown to whoever hosts, for the other player to run
    return FightGame(HERE, title=TITLE.upper(), subtitle="a fighting game", game="__SLUG__", **kw)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=f"{TITLE}: a fighting game")
    ap.add_argument("--edit", metavar="FIGHTER", help="edit a fighter in the fighter editor")
    ap.add_argument("--moves", metavar="FIGHTER", help="edit a fighter's moves in the move editor")
    ap.add_argument("--stage", metavar="STAGE", help="edit a stage in the stage editor")
    ap.add_argument("--host", action="store_true", help="host a fight for someone on another computer")
    ap.add_argument("--join", metavar="ADDRESS", help="join the fight hosted there")
    ap.add_argument("--key", default="", help="with --join, the key the host was given")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"the port to host on (default {DEFAULT_PORT})")
    ap.add_argument("--name", help="your name online")
    args = ap.parse_args(argv)
    if args.host and args.join:
        ap.error("--host or --join, not both")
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
        online = None
        if args.host or args.join:
            online = {"host": args.host, "join": args.join, "key": args.key, "port": args.port, "name": args.name}
        scene = game(sounds=sounds(), online=online)
    App(scene).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
