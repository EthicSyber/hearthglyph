"""__TITLE__: a metroidvania, made with hearthglyph.

A miner goes down into an old mine where something has woken. Rooms join at their edges; the
Spring Boots (a second jump) and the Climbing Picks (cling to walls and climb them, and break
rubble) open places that couldn't be reached before; and the Coal Wyrm waits in its hall at the
top of the old chimney.

Everything the world is made of is in world.json: the rooms, drawn as rows of tiles, what's in
them, the foes, and which power opens which way. Each picture is a sprite in pictures/ (the hero
is hero-stand.json, hero-run.json and so on; a foe is named by its ``art``; a power's orb is
power-NAME.json), and the rock behind the rooms is drawn in backdrop.py::

    python game.py              # play
    python game.py --check      # what's wrong with world.json or the pictures, and whether it can be finished

Keys: ←→ run, space jumps (again in the air with the boots), x swings the pick, ↓ with space drops
through a ledge, tab shows the map, + and - bring the camera closer, m changes how pictures are
drawn, esc leaves (the game is kept at the last lamp).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backdrop import mine
from hearthglyph.engine.vania import SOUNDS, VaniaArt, VaniaScene, World, check_world, load_world, route
from hearthglyph.errors import HearthglyphException
from hearthglyph.games import options
from hearthglyph.realm.spriteedit import load_sprite
from hearthglyph.term import App
from hearthglyph.term.store import Store

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
WORLD = HERE / "world.json"
PICTURES = HERE / "pictures"

#: What each power is called when it's found ...
TITLES = {"double": "the Spring Boots", "climb": "the Climbing Picks"}
#: ... and how to use it, said with it.
HOW = {"double": "space again in the air jumps once more",
       "climb": "hold towards a wall to cling; jump off it and steer back to climb. x breaks rubble too"}
#: Said when a new game starts.
INTRO = "The old mine was closed for a reason. Now the lamps are lit again, and something below is warm."
#: The colour of each kind of tile (or a function that paints it), and each area's own.
TILES = {"#": "#3a2e28", "=": "#9a6a38", "^": "#c8c0b8", "B": "#5a2a1a"}
AREA_TILES = {"lower": {"#": "#2a2e36"}}
#: Each area's song (any of the games' songs: hearthglyph music lists them).
MUSIC = {"upper": "crypt", "lower": "climb"}


def rubble(c, x: int, y: int, w: int, h: int, tile: str, t: float) -> None:
    """A tile painted in code: loose stones, lighter on top. Swap in your own painters in TILES."""
    c.fill("#4a3e34", x, y, w, h)
    for i in range(max(1, w * h // 6)):
        c.set(x + (i * 7) % max(1, w), y + (i * 3) % max(1, h), "#7a6a58" if i % 3 else "#2a221c")


TILES["R"] = rubble


def world() -> World:
    """The rooms, things and foes, read (and checked) from world.json."""
    return load_world(json.loads(WORLD.read_text("utf-8")))


def pictures(folder: Path = PICTURES) -> dict[str, list]:
    """Every picture in pictures/, by file name: its frames, each (rows, palette)."""
    out = {}
    for path in sorted(folder.glob("*.json")):
        sprite = load_sprite(path)
        out[path.stem] = [(list(f), dict(sprite["palette"])) for f in sprite["frames"]]
    return out


def art() -> VaniaArt:
    """What the game looks like, from pictures/ and backdrop.py."""
    pics = pictures()

    def frame(frames, n):
        return frames[n % len(frames)]

    def hero(state: str, n: int):                # hero-run.json for running, hero-stand.json when there's none
        return frame(pics.get(f"hero-{state}") or pics["hero-stand"], n)

    def foe(name: str, n: int):
        return frame(pics.get(name) or pics["crawler"], n)

    def thing(kind: str, power: str, n: int):    # None draws a plain glowing dot
        frames = pics.get(f"power-{power}" if kind == "power" else kind)
        return frame(frames, n) if frames else None
    return VaniaArt(hero=hero, foe=foe, thing=thing, backdrop=mine, tiles=TILES, area_tiles=AREA_TILES,
                    hero_tiles=2.2, zoom=1.25)


def check() -> list[str]:
    """What's wrong, if anything: world.json's mistakes, places that can't be reached, and
    pictures it names that aren't there."""
    try:
        w = world()
    except HearthglyphException as e:
        return [str(e)]
    problems = list(check_world(w))
    way = route(w)
    for key in sorted(set(w.rooms) - way["rooms"]):
        problems.append(f"room {key!r} can't be reached")
    for thing in way["missing"]:
        problems.append(f"thing {thing} can't be reached")
    have = set(pictures())
    wanted = {"hero-stand"} | {f.art for f in w.foes.values() if f.art}
    problems += [f"there's no picture called {name!r}: add pictures/{name}.json" for name in sorted(wanted - have)]
    return problems


class Game(VaniaScene):
    """The world on screen, with the games' sounds, each area's song, and words when things happen."""

    def __init__(self, folder: Path | None = None, music: bool = True):
        self._music_on = music
        store = Store(GAME, kind="progress", folder=folder)
        super().__init__(world(), art(), sound=self._sound if music else None, music=self._song_for, store=store,
                         name="game", titles=TITLES)

    def on_new_game(self) -> None:
        self._say(INTRO, 6.0)

    def _sound(self, event: str) -> None:
        if event in SOUNDS:
            options.play(SOUNDS[event], volume=0.5)

    def _song_for(self, area: str) -> None:
        app = getattr(self, "app", None)
        if self._music_on and app is not None and area in MUSIC:
            options.play_music(app, MUSIC[area])

    def _react(self, ev: tuple) -> None:
        super()._react(ev)
        if ev[0] == "power" and ev[1] in HOW:
            self._say(f"Found {TITLES.get(ev[1], ev[1])}: {HOW[ev[1]]}", 6.0)


def game(folder: Path | None = None, music: bool = True) -> Game:
    """The game, ready to run."""
    return Game(folder=folder, music=music)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--check", action="store_true", help="say what's wrong with world.json or the pictures")
    args = ap.parse_args(argv)
    if args.check:
        problems = check()
        for p in problems:
            print(p)
        if not problems:
            print("all good: the powers are found in this order:", ", ".join(route(world())["order"]))
        else:
            print(f"{len(problems)} to fix")
        return 1 if problems else 0
    try:
        App(game()).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
