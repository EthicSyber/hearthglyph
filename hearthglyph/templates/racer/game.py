"""__TITLE__: a road racer, made with hearthglyph.

Get as far as you can before the clock runs out; every lap puts time back. Passing cars and
running flat out fill the boost meter, and space burns it. The course is yours: the road, the
clock, the other cars, the colours and your car are in course.json::

    python game.py                  # race
    python game.py --seed 7         # the other cars in the same places every time

←→ steer, ↑ faster and ↓ brake (the throttle stays on by itself at first: a switches it),
space boosts, esc leaves.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hearthglyph.errors import HearthglyphException
from hearthglyph.games.drive import DriveGame, DriveScene, road_from
from hearthglyph.term import App

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
COURSE = HERE / "course.json"
CAR_KEYS = {"body": "a", "shine": "s", "lights": "t"}      # course.json's names for the car's colours


def course(path: Path = COURSE) -> dict:
    """course.json, read."""
    return json.loads(path.read_text("utf-8"))


def make(seed: int | None = None) -> DriveGame:
    """A new race on the course in course.json."""
    c = course()
    return DriveGame(seed, rivals=int(c.get("rivals", 6)), road=road_from(c["road"]),
                     scenery=c.get("scenery", ["trees", "rocks"]), start_time=float(c.get("start_time", 45)),
                     lap_time=float(c.get("lap_time", 35)))


def scene(seed: int | None = None) -> DriveScene:
    c = course()
    colours = {k: (tuple(v) if isinstance(v, list) else v) for k, v in c.get("colours", {}).items()}
    car = {CAR_KEYS[k]: v for k, v in c.get("car", {}).items() if k in CAR_KEYS}
    return DriveScene(make=lambda: make(seed), title=TITLE, name=GAME, colours=colours, car=car)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--seed", type=int, help="the other cars in the same places every time")
    args = ap.parse_args(argv)
    try:
        make(args.seed)                     # a mistake in course.json shows before the screen changes
        App(scene(args.seed), title=TITLE).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"course.json: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
