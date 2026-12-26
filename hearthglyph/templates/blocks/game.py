"""__TITLE__: a falling-block puzzle, made with hearthglyph.

Full rows burn away; cinders in them blast the cells around them, and what's left settles and
can burn again in a chain. The pieces are yours: they're in pieces.json, so change them, add
some, take some away::

    python game.py                  # play
    python game.py --pieces         # draw every piece, to check them as you change them
    python game.py --seed 7         # the same pieces in the same order every time

←→ move, ↑ or z turn, ↓ faster, space drops, c holds a piece for later, p pauses, esc leaves.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hearthglyph.errors import HearthglyphException
from hearthglyph.games.fall import FallGame, FallScene
from hearthglyph.term import App

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
PIECES = HERE / "pieces.json"


def pieces(path: Path = PIECES) -> dict:
    """The pieces from pieces.json, as ``shapes``, ``brands`` and ``cinders`` for a FallGame."""
    data = json.loads(path.read_text("utf-8"))

    def forms(group: dict) -> dict:
        return {name: ([tuple(c) for c in p["cells"]], p["size"], p["colour"]) for name, p in group.items()}
    return {"shapes": forms(data.get("shapes", {})), "brands": forms(data.get("brands", {})),
            "cinders": float(data.get("cinders", 0.2))}


def make(seed: int | None = None) -> FallGame:
    """A new game with the pieces from pieces.json."""
    return FallGame(seed, **pieces())


def drawing() -> str:
    """Every piece drawn in text, as it first appears."""
    out = []
    for group, forms in (("shapes", pieces()["shapes"]), ("brands", pieces()["brands"])):
        for name, (cells, n, colour) in forms.items():
            rows = [["·"] * n for _ in range(n)]
            for x, y in cells:
                rows[y][x] = "█"
            out.append(f"{name} ({group[:-1]}, {colour})")
            out += ["  " + " ".join(r) for r in rows] + [""]
    return "\n".join(out)


def scene(seed: int | None = None) -> FallScene:
    return FallScene(make=lambda: make(seed), title=TITLE, name=GAME)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--pieces", action="store_true", help="draw every piece and stop")
    ap.add_argument("--seed", type=int, help="the same pieces in the same order every time")
    args = ap.parse_args(argv)
    try:
        if args.pieces:
            print(drawing())
            return 0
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
