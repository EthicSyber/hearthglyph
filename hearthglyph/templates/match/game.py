"""__TITLE__: a match-three puzzle, made with hearthglyph.

Swap two pieces next to each other to make a line of three or more; lines burn away and the
pieces above tumble down. Four in a line leaves a brand that burns its row or column, an L or a
T a firepot that bursts, five a blaze that burns every piece of a kind. Fill the meter before
the moves run out and the next level starts. The pieces are yours, in pieces.json::

    python game.py                  # play
    python game.py --seed 7         # the same board every time

The arrows move, enter picks a piece up and an arrow swaps it; h shows a move; esc leaves.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hearthglyph.errors import HearthglyphException
from hearthglyph.games.hearth import HearthGame, HearthScene
from hearthglyph.term import App

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
PIECES = HERE / "pieces.json"


def kinds(path: Path = PIECES) -> list[tuple[str, str, str]]:
    """The kinds of piece from pieces.json, as ``(name, symbol, colour)``."""
    data = json.loads(path.read_text("utf-8"))
    return [(k["name"], k["symbol"], k["colour"]) for k in data["kinds"]]


def make(seed: int | None = None) -> HearthGame:
    """A new game with the pieces from pieces.json."""
    return HearthGame(seed, kinds=kinds())


def scene(seed: int | None = None) -> HearthScene:
    return HearthScene(make=lambda: make(seed), title=TITLE, name=GAME)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--seed", type=int, help="the same board every time")
    args = ap.parse_args(argv)
    try:
        make(args.seed)                     # a mistake in pieces.json shows before the screen changes
        App(scene(args.seed), title=TITLE).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"pieces.json: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
