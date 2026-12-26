"""__TITLE__: a visual novel, made with hearthglyph.

The story is a plain text file, story.story: who's in it, the scenes, what they say, the choices
and where each one goes, and the endings. Each person's look is a sprite in portraits/ (one file
for each mood), and the backgrounds are drawn in backgrounds.py::

    python game.py              # read it
    python game.py --edit       # write it: a map of the scenes, mistakes as you type, ctrl+t plays it
    python game.py --check      # what's wrong with it, if anything

Reading: enter goes on, the arrows and enter choose, b reads back, a reads on by itself, tab
skips to the next choice, h hides the words, s saves, l loads, m changes how pictures are drawn,
esc leaves.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from backgrounds import BACKGROUNDS
from hearthglyph.engine.novel import NovelArt, NovelScene, Story, check_story, load_story
from hearthglyph.engine.storyedit import StoryEditor
from hearthglyph.errors import HearthglyphException
from hearthglyph.games import options
from hearthglyph.realm.spriteedit import load_sprite
from hearthglyph.term import App
from hearthglyph.term.store import Store

TITLE = "__TITLE__"
GAME = "__SLUG__"
HERE = Path(__file__).resolve().parent
STORY = HERE / "story.story"
PORTRAITS = HERE / "portraits"


def story() -> Story:
    """The story, read from story.story."""
    return load_story(STORY)


def portraits(folder: Path = PORTRAITS) -> dict[tuple[str, str], object]:
    """Everyone's looks from portraits/: ``wren.json`` is Wren in any mood, ``wren-glad.json``
    Wren when glad. A sprite with several frames plays them in turn (a blink)."""
    out: dict[tuple[str, str], object] = {}
    for path in sorted(folder.glob("*.json")):
        key, _, mood = path.stem.partition("-")
        sprite = load_sprite(path)
        frames = [(list(f), dict(sprite["palette"])) for f in sprite["frames"]]
        out[(key, mood)] = frames if len(frames) > 1 else frames[0]
    return out


def art() -> NovelArt:
    """What the story looks like: the backgrounds and the portraits."""
    return NovelArt(backgrounds=dict(BACKGROUNDS), portraits=portraits())


class Reader(NovelScene):
    """The story on screen, with sounds, music and saves."""

    def __init__(self, folder: Path | None = None, music: bool = True):
        self._music_on, self._pending = music, ""
        super().__init__(story(), art(), sounds=options.sounds() if music else None, music=self._song,
                         store=Store(GAME, kind="progress", folder=folder), name=GAME)

    def _song(self, name: str) -> None:
        if not self._music_on:
            return
        app = getattr(self, "app", None)
        if not name:
            options.stop_music()
        elif app is not None:
            options.play_music(app, name)
        else:
            self._pending = name                       # before it's on screen

    def on_enter(self) -> None:
        if self._pending:
            options.play_music(self.app, self._pending)
            self._pending = ""


def editor() -> StoryEditor:
    """The story editor on story.story, played with this story's art."""
    return StoryEditor(STORY.read_text("utf-8"), STORY, art=art())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--edit", action="store_true", help="write the story in the story editor")
    ap.add_argument("--check", action="store_true", help="say what's wrong with the story, if anything")
    args = ap.parse_args(argv)
    try:
        if args.check:
            problems = check_story(STORY.read_text("utf-8"))
            for p in problems:
                print(p)
            print("Nothing wrong." if not problems else f"{len(problems)} to look at.")
            return 1 if problems else 0
        if args.edit:
            App(editor(), title=f"{TITLE}: the story").run()
            return 0
        art()                                  # a mistake in a file shows before the screen changes
        App(Reader(), title=TITLE).run()
    except HearthglyphException as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
