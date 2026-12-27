"""Lady Talos: The Northern Deep, a metroidvania. Down into the void's black-glass halls, where Vlad
Wilhelmson's power came from.

    hearthglyph deep

Under the moor the void goes down and down: the Black Glass Halls, the Drowned Vaults, and at the
bottom the Throne of Stolen Light, where the Hollow Crown waits, the thing the void grew around.
Twenty-six rooms in three places; eight powers to find, each opening the way somewhere you
couldn't go before (the map, a dash, wall climbing, the tourmaline lantern, a tempered edge that
breaks crystal, a double leap, the holo-shield and the plasma core); hearts hidden for those who
come back with the power to reach them; three great foes guarding the way and the Crown at the end.

Keys: ←→ run, space jumps (hold it to go higher), x strikes, c dashes, s raises the shield, ↓
with space drops through a ledge, tab shows the map, + and - bring the camera closer or further,
m changes the picture's pixels, esc leaves (the game is kept at the last shrine). The world is ``hearthglyph/games/deep/world.json``
(:mod:`hearthglyph.engine.vania` plays it); its pictures are drawn in
:mod:`hearthglyph.games.deep_art`.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine.vania import SOUNDS, VaniaScene, World, load_world
from ..term.store import Store, data_dir
from ..term.words import known
from . import options
from .deep_art import MUSIC, art

__all__ = ["WORLD", "TITLES", "DeepScene", "world", "deep"]

WORLD = Path(__file__).resolve().parent / "deep" / "world.json"

#: What each power is called when it's found, and on the line along the top.
TITLES = dict(zip(("map", "dash", "climb", "light", "edge", "double", "shield", "core"), known(
    "the map of the deep", "the void-dash", "wall climb", "the tourmaline lantern", "the tempered edge",
    "the double leap", "the holo-shield", "the plasma core")))
#: How to use each power, said when it's found.
HOW = dict(zip(("map", "dash", "climb", "light", "edge", "double", "shield", "core"), known(
    "tab shows the rooms of every place you've been", "c dashes, in the air too",
    "hold towards a wall to cling; jump off it and steer back to climb, then up over the top", "dark rooms can be seen",
    "x breaks the pink crystal", "space again in the air leaps once more", "hold s to stop bolts and blows in front",
    "x breaks the void's seals")))
INTRO = known("Under the moor the void goes down and down. Somewhere at the bottom is what Vlad's power came "
              "from. Talos goes down to end it.")[0]


def world(path: "str | Path | None" = None) -> World:
    """The Northern Deep, read from world.json (or ``path``)."""
    return load_world(json.loads(Path(path or WORLD).read_text("utf-8")))


class DeepScene(VaniaScene):
    """The Northern Deep on screen, with the games' sounds and each place's song, kept at shrines."""

    def __init__(self, folder: Any = None, back: Callable[[], Any] | None = None, music: bool = True,
                 mode: str | None = None, seed: Any = None):
        store = Store("hearthglyph", kind="progress", folder=folder if folder is not None else data_dir("hearthglyph"))
        self._music_on = music
        super().__init__(world(), art(), sound=self._sound if music else None, music=self._song_for, store=store,
                         name="deep", back=back, mode=mode, titles=TITLES, seed=seed)
        if not self.game.seen - {self.game.room.key}:          # a new game: say what's happening
            self._say(INTRO, 7.0)

    def _sound(self, event: str) -> None:
        if event in SOUNDS:
            options.play(SOUNDS[event], volume=0.5)

    def _song_for(self, area: str) -> None:
        app = getattr(self, "app", None)
        if self._music_on and app is not None and area in MUSIC:
            options.play_music(app, MUSIC[area])

    def _react(self, ev: tuple) -> None:
        super()._react(ev)
        if ev[0] == "shrine" and self.game.time < 0.5 and self.game.deaths == 0 and len(self.game.seen) == 1:
            self._say(INTRO, 7.0)                              # the first shrine is where she starts: the story first
        if ev[0] == "power" and ev[1] in HOW:
            from ..term.words import tr
            self._say(f"{tr('Found: {power}', power=tr(TITLES.get(ev[1], ev[1])))}: {tr(HOW[ev[1]])}", 6.0)


def deep(folder: Any = None) -> DeepScene:
    """Lady Talos: The Northern Deep, ready to run: ``App(deep()).run()``."""
    return DeepScene(folder=folder)
