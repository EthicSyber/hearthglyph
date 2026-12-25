"""__TITLE__: a rhythm game, made with hearthglyph's synth, songs and rhythm engine.

Notes fall down four lanes in time with each song; hit them as they reach the line. The songs
are tracker files in ``songs/``, and the notes are charted from them, so a song you write is a
song you can play:

    python game.py                       # the menu: the songs, how hard, the best scores
    python game.py --song 2 --hard       # straight into the second song
    python game.py --tracker 1           # write the first song in the tracker
    python game.py --beat                # make a new beat in the step sequencer, saved in songs/

The README lists the keys.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hearthglyph.bench.sequencer import Sequencer
from hearthglyph.bench.tracker import Tracker
from hearthglyph.errors import HearthglyphException
from hearthglyph.games.beat import DIFFICULTIES, BeatScene, chart
from hearthglyph.term import App, Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term import current_theme as theme
from hearthglyph.term.music import Song, load_song
from hearthglyph.term.store import Store, data_dir

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
SONGS = HERE / "songs"


def song_files() -> list[Path]:
    """The songs, in the order of their file names."""
    return sorted(SONGS.glob("*.json"), key=lambda p: p.name)


def songs() -> list[Song]:
    """The songs, read from their files."""
    return [load_song(p) for p in song_files()]


def best(path: Path, difficulty: str) -> int:
    """The best score kept for a song at a difficulty (0 if none)."""
    try:
        kept = Store("hearthglyph", kind="progress", folder=data_dir("hearthglyph")).load("beat", default={})
    except HearthglyphException:
        return 0
    return int(kept.get(f"beat-{GAME}-{path.stem}-{difficulty}", 0))


def play(path: Path, difficulty: str = "normal", back=None) -> BeatScene:
    """A song to play."""
    return BeatScene(f"{GAME}-{path.stem}", difficulty, song=load_song(path), back=back)


class Title(Scene):
    """The menu: each song with its best score at the difficulty chosen."""

    def __init__(self):
        self.difficulty = 1
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    def refresh(self) -> None:
        d = DIFFICULTIES[self.difficulty]
        items = []
        for path in song_files():
            s = load_song(path)
            items.append(MenuItem(f"{s.title or path.stem:<24} {best(path, d):>7,}", ("song", path),
                                  hint=f"{len(chart(s, d))} notes · {s.length:.0f} s"))
        items += [MenuItem("Make a beat", ("beat", None), hint="the step sequencer"),
                  MenuItem("Quit", ("quit", None))]
        self.menu.set_items(items, keep=True)

    def back_here(self) -> None:
        self.app.pop(self.app.scene)
        self.refresh()

    def choose(self, item: MenuItem) -> None:
        kind, path = item.value
        if kind == "song":
            self.app.push(play(path, DIFFICULTIES[self.difficulty], back=self.back_here))
        elif kind == "beat":
            self.app.push(Sequencer(new_beat_path(), back=self.back_here))
        else:
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("left", "right"):
                self.difficulty = (self.difficulty + (1 if ev == "right" else -1)) % len(DIFFICULTIES)
                self.refresh()
                return True
            if ev == "t" and self.menu.current is not None and self.menu.current.value[0] == "song":
                self.app.push(Tracker(self.menu.current.value[1], back=self.back_here))
                return True
            if ev in ("q", "escape"):
                self.app.quit()
                return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(56, s.width), min(16, s.height))
        inner = panel(s, r, TITLE, focus=True)
        inner.text(0, 0, f"‹ {DIFFICULTIES[self.difficulty]} ›", th.accent)
        inner.text(0, 1, "Song                       best", th.muted)
        self.menu.draw(inner.sub(0, 2, inner.width, inner.height - 2))
        key_hints(s, s.height - 1, [("↑↓", "song"), ("←→", "how hard"), ("⏎", "play"), ("t", "tracker"),
                                    ("q", "quit")], 1)


def new_beat_path() -> Path:
    """A file name for a new beat, after the songs there are."""
    n = len(song_files()) + 1
    return SONGS / f"{n}-beat-{n}.json"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--song", type=int, help="play this song (1 is the first)")
    ap.add_argument("--easy", action="store_true")
    ap.add_argument("--hard", action="store_true")
    ap.add_argument("--tracker", type=int, metavar="N", help="write song N in the tracker")
    ap.add_argument("--beat", action="store_true", help="make a new beat in the step sequencer")
    args = ap.parse_args(argv)
    files = song_files()
    difficulty = "easy" if args.easy else "hard" if args.hard else "normal"
    try:
        if args.tracker:
            scene: Scene = Tracker(files[args.tracker - 1])
        elif args.beat:
            scene = Sequencer(new_beat_path())
        elif args.song:
            scene = play(files[args.song - 1], difficulty)
        else:
            scene = Title()
    except IndexError:
        print(f"there are {len(files)} songs", file=sys.stderr)
        return 2
    App(scene).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
