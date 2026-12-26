"""__TITLE__: a shoot-'em-up, made with hearthglyph.

Waves of drones sweep, dive and weave down the screen, gunships fire back, rocks tumble through,
and a warden ship comes every few waves. Catch the sparks that fall from what you shoot for more
lasers or a shield. The game is yours: the waves, the ships, the wardens and the colours of your
ship and lasers are in waves.json::

    python game.py                  # play
    python game.py --seed 7         # the same game every time

The arrows fly; it fires by itself at first (f switches that, then space fires); esc leaves.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hearthglyph.errors import HearthglyphException
from hearthglyph.games.wing import WingGame, WingScene
from hearthglyph.term import App

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
WAVES = HERE / "waves.json"
SHIP_KEYS = {"hull": "h", "trim": "g", "lights": "cn"}     # waves.json's names for the ship's colours


def waves(path: Path = WAVES) -> dict:
    """waves.json, read."""
    return json.loads(path.read_text("utf-8"))


def make(seed: int | None = None) -> WingGame:
    """A new game with the waves in waves.json."""
    w = waves()
    return WingGame(seed, waves=w.get("waves", ["sweep", "dive", "weave", "rocks"]), lives=int(w.get("lives", 3)),
                    warden_every=int(w.get("warden_every", 5)), gunships_from=int(w.get("gunships_from", 3)))


def scene(seed: int | None = None) -> WingScene:
    w = waves()
    ship = {key: colour for name, colour in w.get("ship", {}).items() for key in SHIP_KEYS.get(name, "")}
    return WingScene(make=lambda: make(seed), title=TITLE, name=GAME, ship=ship, laser=w.get("laser", "#ff2a2a"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--seed", type=int, help="the same game every time")
    args = ap.parse_args(argv)
    try:
        make(args.seed)                     # a mistake in waves.json shows before the screen changes
        App(scene(args.seed), title=TITLE).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"waves.json: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
