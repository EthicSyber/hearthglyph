"""Hearth Kingdom: Lady Talos, a visual novel. Chapter one: the siege at Helms Gate.

The void knights were once her father's own; their commander, Vlad Wilhelmson of the Honor Guard,
crowned himself in the void and stole the colour of her birthstone for its light. Now he wants
the heir of Hearth, and twenty knights are all that stand between him and Helms Gate. Four
endings, and the endings found are kept::

    hearthglyph talos

The story is a plain text file, ``hearthglyph/games/stories/talos.story``
(:mod:`hearthglyph.engine.novel` reads it), and its pictures are drawn in
:mod:`hearthglyph.games.talos_art`.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..engine.novel import NovelScene, Story, load_story
from ..term.store import Store, data_dir
from . import options
from .talos_art import art

STORY = Path(__file__).resolve().parent / "stories" / "talos.story"


def story() -> Story:
    """The chapter, read from its file."""
    return load_story(STORY)


class TalosScene(NovelScene):
    """The chapter on screen, with the games' sounds, music and saves."""

    def __init__(self, folder: Any = None, back: Callable[[], Any] | None = None, music: bool = True,
                 mode: str | None = None):
        store = Store("hearthglyph", kind="progress", folder=folder if folder is not None else data_dir("hearthglyph"))
        self._music_on = music
        super().__init__(story(), art(), sounds=options.sounds() if music else None, music=self._song, store=store,
                         name="talos", back=back, mode=mode)

    def _song(self, name: str) -> None:
        if not self._music_on:
            return
        app = getattr(self, "app", None)
        if not name:
            options.stop_music()
        elif app is not None:
            options.play_music(app, name)
        else:
            self._pending = name                       # before the scene is on screen

    def on_enter(self) -> None:
        pending = getattr(self, "_pending", "")
        if pending:
            self._pending = ""
            options.play_music(self.app, pending)


def talos(folder: Any = None) -> TalosScene:
    """Hearth Kingdom: Lady Talos, ready to run: ``App(talos()).run()``."""
    return TalosScene(folder=folder)


__all__ = ["TalosScene", "talos", "story", "STORY"]
