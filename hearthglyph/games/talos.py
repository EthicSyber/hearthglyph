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

from ..engine.novel import NovelScene, Story, StoryError, load_story
from ..engine.translation import load_translation, translate, translation_path
from ..term.store import Store, data_dir
from . import options
from .talos_art import art

STORY = Path(__file__).resolve().parent / "stories" / "talos.story"


def story(lang: str | None = None) -> Story:
    """The chapter, read from its file, in ``lang`` if given: from a translation beside the
    story, or in this folder (``talos.es.story``, as ``hearthglyph translate talos es`` makes).
    Without ``lang`` it's in the games' language (Options → Language) if it has a translation
    into it, else as written.

    :raises StoryError: if there's no translation into ``lang``
    """
    base = load_story(STORY)
    if not lang:
        from ..term.words import language
        here = language()
        if here and any(p.exists() for p in (translation_path(STORY, here), Path.cwd() / f"talos.{here}.story")):
            return story(here)
        return base
    for path in (translation_path(STORY, lang), Path.cwd() / f"talos.{lang}.story"):
        if path.exists():
            return translate(base, load_translation(path))
    raise StoryError(f"there's no {lang} translation of Lady Talos yet",
                     hint=f"make one with: hearthglyph translate talos {lang}")


class TalosScene(NovelScene):
    """The chapter on screen, with the games' sounds, music and saves."""

    def __init__(self, folder: Any = None, back: Callable[[], Any] | None = None, music: bool = True,
                 mode: str | None = None, lang: str | None = None):
        store = Store("hearthglyph", kind="progress", folder=folder if folder is not None else data_dir("hearthglyph"))
        self._music_on = music
        super().__init__(story(lang), art(), sounds=options.sounds() if music else None, music=self._song, store=store,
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


def talos(folder: Any = None, lang: str | None = None) -> TalosScene:
    """Hearth Kingdom: Lady Talos, ready to run: ``App(talos()).run()`` (``lang`` for a translation)."""
    return TalosScene(folder=folder, lang=lang)


__all__ = ["TalosScene", "talos", "story", "STORY"]
