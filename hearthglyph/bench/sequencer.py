"""The step sequencer: a beat on a grid, made by switching steps on and off.

    hearthglyph sequencer [beat.json]

Each row is an instrument (drums, then a bass, a lead, a bell and power chords) and each column
a sixteenth of a bar. The arrows move, space switches a step on or off, ``a`` makes a step that's
on louder (an accent), and enter plays the bar round and round (a change is heard from the next
time round, so the beat never stops). ``[`` and ``]`` move a tuned row's note a semitone,
``{`` and ``}`` an octave; ``-`` and ``=`` change the tempo; ``r`` makes a random beat, ``x``
clears the row and ``X`` everything. ctrl+s saves it as a song, which the tracker opens too
(``hearthglyph tracker beat.json``), and ``q`` leaves.
"""
from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthglyphException
from ..term import Key, Rect, Scene, Surface, ask_text, key_hints, panel
from ..term import current_theme as theme
from ..term.music import Music, Song, load_song, parse_cell, save_song, transpose
from ..term.sound import Player
from ..term.width import truncate

__all__ = ["Sequencer", "ROWS", "STEPS", "beat_song"]

STEPS = 16
#: The rows: ``(name, instrument, note or None for a drum)``.
ROWS = (("kick", "kick", None), ("snare", "snare", None), ("hat", "hat", None), ("tom", "tom", None),
        ("bass", "bass", "C3"), ("lead", "lead", "C5"), ("bell", "bell", "G5"), ("power", "power", "E3"))


def beat_song(grid: list[list[int]], notes: list[str | None], bpm: float, title: str = "beat") -> Song:
    """The song a grid plays: a row a channel, a step a row of the pattern (1 on, 2 accented),
    each tuned note stopped at the next empty step."""
    channels = [name for name, _, _ in ROWS]
    patterns: list[list[str]] = [[""] * len(ROWS) for _ in range(STEPS)]
    for r, (name, ins, _) in enumerate(ROWS):
        note = notes[r]
        for c in range(STEPS):
            on = grid[r][c]
            if on:
                vol = "" if on == 2 else " 6"
                patterns[c][r] = (name if note is None else note) + vol
            elif note is not None and grid[r][c - 1] and c > 0:
                patterns[c][r] = "off"
    return Song(title=title, bpm=bpm, rows_per_beat=4, channels=channels, defaults=[i for _, i, _ in ROWS],
                patterns={"A": patterns}, order=["A"])


class Sequencer(Scene):
    """The step sequencer (see the module's notes)."""

    @property
    def animated(self) -> bool:
        """Redraw every tick while the beat plays (the head moves)."""
        return self.playing

    def __init__(self, path: Any = None, music: Music | None = None, back: Callable[[], Any] | None = None,
                 seed: int | None = None):
        self.path = Path(path) if path is not None else None
        self.music = music if music is not None else Music(Player(voices=1))
        self.back = back
        self.rng = random.Random(seed)
        self.grid = [[0] * STEPS for _ in ROWS]
        self.notes = [n for _, _, n in ROWS]
        self.bpm = 112.0
        self.row = self.step = 0
        self.playing = False
        self.dirty = False
        self.error: str | None = None
        if self.path is not None and self.path.exists():
            try:
                self.load(load_song(self.path))
            except HearthglyphException as e:
                self.error = e.describe()

    def song(self) -> Song:
        title = self.path.stem.replace("-", " ") if self.path else "beat"
        return beat_song(self.grid, self.notes, self.bpm, title)

    def load(self, song: Song) -> None:
        """Read a song saved here back onto the grid (rows it doesn't have stay empty; a tuned row
        with no steps on keeps its own note, as the song has none for it)."""
        names = [n for n, _, _ in ROWS]
        rows = song.patterns[song.order[0]]
        self.bpm = song.bpm
        for c, channel in enumerate(song.channels):
            if channel not in names:
                continue
            r = names.index(channel)
            for step, row in enumerate(rows[:STEPS]):
                cell = parse_cell(row[c], song.defaults[c], song.kit)
                if cell.kind == "note":
                    self.grid[r][step] = 2 if cell.volume == 9 else 1
                    if self.notes[r] is not None and row[c].split():
                        self.notes[r] = row[c].split()[0]

    # ------------------------------------------------------------------ edits
    def changed(self) -> None:
        self.dirty = True
        if self.playing:
            self.music.play(self.song(), on="end")          # heard from the next time round

    def toggle(self) -> None:
        cur = self.grid[self.row][self.step]
        self.grid[self.row][self.step] = 0 if cur else 1
        self.changed()

    def accent(self) -> None:
        cur = self.grid[self.row][self.step]
        self.grid[self.row][self.step] = 2 if cur == 1 else 1 if cur == 2 else 0
        if cur:
            self.changed()

    def shift(self, semitones: int) -> None:
        note = self.notes[self.row]
        if note is None:
            return
        self.notes[self.row] = transpose(note, semitones)
        self.changed()

    def clear(self, everything: bool = False) -> None:
        for r in (range(len(ROWS)) if everything else [self.row]):
            self.grid[r] = [0] * STEPS
        self.changed()

    def randomise(self) -> None:
        """A random beat that still sounds like one: kick on the downbeats, snare on two and
        four, hats on the eighths, a bass line and a few lead notes."""
        r = self.rng
        g = [[0] * STEPS for _ in ROWS]
        for c in range(STEPS):
            g[0][c] = 2 if c % 8 == 0 else (1 if c % 4 == 0 and r.random() < 0.5 or r.random() < 0.08 else 0)
            g[1][c] = 2 if c % 8 == 4 else (1 if r.random() < 0.06 else 0)
            g[2][c] = 1 if c % 2 == 0 and r.random() < 0.9 else 0
            g[3][c] = 1 if c >= 12 and r.random() < 0.3 else 0
            g[4][c] = (2 if c % 4 == 0 else 1) if r.random() < (0.7 if c % 4 == 0 else 0.25) else 0
            g[5][c] = 1 if r.random() < 0.2 else 0
        self.grid = g
        self.changed()

    def set_tempo(self, by: float) -> None:
        self.bpm = max(60.0, min(220.0, self.bpm + by))
        self.changed()

    def play(self) -> None:
        if self.playing:
            self.music.stop()
            self.playing = False
        else:
            self.playing = True
            self.music.play(self.song())

    def update(self, dt: float) -> None:
        if self.playing:
            self.music.update()
            if self.music.song is None:                       # it was stopped elsewhere
                self.playing = False

    def head(self) -> int | None:
        """The step playing now, or None."""
        if not self.playing or self.music.song is None:
            return None
        return int(self.music.at() / self.music.song.row_seconds) % STEPS

    # ------------------------------------------------------------------ files
    def save(self) -> None:
        default = str(self.path) if self.path else "beat.json"
        ask_text(self.app, "Save as", "a .json song (the tracker opens it too)",
                 lambda t: self._save(t.strip()) if t.strip() else None, value=default)

    def _save(self, path: str) -> None:
        try:
            save_song(path, self.song())
        except (HearthglyphException, OSError) as e:
            self.note(f"Not saved: {e}")
            return
        self.path, self.dirty = Path(path), False
        self.note(f"Saved {Path(path).name}")

    def note(self, text: str) -> None:
        if getattr(self, "app", None) is not None:
            self.app.toast(text[:90], "info", 2.5)

    def leave(self) -> None:
        self.music.stop()
        if self.back is not None:
            self.back()
        elif self.app.stack[0] is self:
            self.app.quit()
        else:
            self.app.pop(self)

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("up", "down"):
            self.row = (self.row + (1 if k == "down" else -1)) % len(ROWS)
        elif k in ("left", "right"):
            self.step = (self.step + (1 if k == "right" else -1)) % STEPS
        elif k in ("space", " "):
            self.toggle()
        elif k == "a":
            self.accent()
        elif k == "enter":
            self.play()
        elif k in ("[", "]", "{", "}"):
            self.shift({"[": -1, "]": 1, "{": -12, "}": 12}[k])
        elif k in ("-", "="):
            self.set_tempo(-4 if k == "-" else 4)
        elif k == "r":
            self.randomise()
        elif k == "x":
            self.clear()
        elif k == "X":
            self.clear(everything=True)
        elif k == "ctrl+s":
            self.save()
        elif k in ("q", "escape"):
            self.leave()
        else:
            return False
        return True

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        name = (self.path.name if self.path else "new beat") + (" *" if self.dirty else "")
        title = f"Sequencer · {name} · {self.bpm:g} bpm" + (" · playing" if self.playing else "")
        box = panel(s, Rect(0, 0, W, H - 1), title + (f" · {self.error}" if self.error else ""), focus=True)
        cell_w = max(2, min(4, (box.width - 14) // STEPS))
        head = self.head()
        for c in range(STEPS):
            mark = "▼" if c == head else ("│" if c % 4 == 0 else " ")
            box.text(12 + c * cell_w, 0, mark, th.accent if c == head else th.muted)
        for r, (row_name, _, _) in enumerate(ROWS):
            y = 1 + r
            if y >= box.height:
                break
            label = row_name if self.notes[r] is None else f"{row_name} {self.notes[r]}"
            box.text(0, y, truncate(label, 11), th.accent if r == self.row else th.text)
            for c in range(STEPS):
                on = self.grid[r][c]
                here = r == self.row and c == self.step
                glyph = "██" if on == 2 else "▓▓" if on == 1 else ("··" if c % 4 else "┊·")
                style = ("#ffd27a" if on == 2 else "#c89040" if on else "#3a3f4a")
                if c == head:
                    style = "#f0e0c0" if on else "#6a6f7a"
                if here:
                    style = f"bold #10141c on {'#ffd27a' if on else '#6ad0ff'}"
                box.text(12 + c * cell_w, y, glyph if cell_w >= 3 else glyph[0], style)
        key_hints(s, H - 1, [("←↑↓→", "move"), ("space", "step"), ("a", "accent"), ("⏎", "play"),
                             ("[ ] { }", "note"), ("-=", "tempo"), ("r", "random"), ("^s", "save"),
                             ("q", "quit")], 1)


def run_sequencer(path: "str | None" = None, **app_options: Any) -> None:
    from ..term import App
    App(Sequencer(path), **app_options).run()
