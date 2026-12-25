"""The tracker: write chiptune songs for the synth, a row at a time.

    hearthglyph tracker [song.json]

Without a file it starts a new song. The middle shows the pattern being written: rows down, a
column for each channel (a lead, a harmony, a bass and drums to start with); the left shows the
order the patterns play in, and the right the instruments.

Writing: the keyboard is a piano. ``z s x d c v g b h n j m`` are an octave from C, ``q 2 w 3 e
r 5 t 6 y 7 u`` the one above; a key puts that note in the cell under the cursor, on the chosen
instrument (a channel's own when you move to it), and moves down a row. ``1`` stops the note before (``off``), backspace clears the
cell, ``-`` and ``=`` change the octave, ``9`` and ``0`` choose the instrument (``k`` makes it
this channel's own), and ``,`` and ``.`` make the note under the cursor quieter or louder. The
arrows move (shift for a beat at a time), tab goes to the next channel, and a click puts the
cursor in a cell.

Playing: space plays the song from the start (and stops it), enter plays from the cursor on.

The order: ``o`` goes to it and back. There, ↑↓ choose a place, ←→ change which pattern plays
there, ``i`` puts a new empty pattern after it, ``k`` a copy of this one, and ``x`` takes the
place away.

Editing: ``M`` marks the row under the cursor; the rows from the mark to the cursor are then the
block (without a mark, just the cursor's row). ``C`` copies the block, ``X`` cuts it, ``V`` pastes
at the cursor, every channel. ``[`` and ``]`` move the block's notes (or the note under the cursor,
without a mark) a semitone down or up, ``{`` and ``}`` an octave. ``;`` sets the effects on the note
under the cursor: ``/7`` slides up 7 semitones (``\\7`` down), ``~`` adds vibrato, ``+4,7`` a chord.
``I`` opens the instrument chosen in the sound maker, and keeps what you make there in the song.

The song: ``p`` sets the tempo, ``l`` the pattern's length in rows, ``a`` the title, ``f`` brings
in an instrument from a sound file (the sound maker's: ``hearthglyph sounds``), ctrl+e writes the
song as a WAV file, ``W`` as a MIDI file any music program opens, ``F`` brings in a MIDI file
in place of the song (ctrl+z takes it back), ctrl+s saves, ctrl+z undoes, and Esc leaves. Opening
a ``.mid`` file (``hearthglyph tracker tune.mid``) reads it as a song, saved beside it as JSON.
"""
from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Mouse, Scene, Surface, alert, ask_text, key_hints
from ..term.music import EFFECT_MARKS, INSTRUMENTS, Song, load_song, parse_cell, save_song, transpose
from ..term.sound import Player, Sound, wav

#: The piano: each key's semitone above C in the octave chosen (12 and up: the one above).
PIANO = {k: i for i, k in enumerate("zsxdcvgbhnjm")} | {k: 12 + i for i, k in enumerate("q2w3er5t6y7u")}
NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
LEFT = 16                       # the order and patterns column
CELL = 13                       # a channel's column
STARTER = {"A": [["C5", "E4", "C3", "kick"], ["", "", "", "hat"], ["E5", "", "", "snare"], ["", "", "", "hat"],
                 ["G5", "G4", "G2", "kick"], ["", "", "", "hat"], ["E5", "", "", "snare"], ["", "", "", "hat"],
                 ["A5", "F4", "F2", "kick"], ["", "", "", "hat"], ["G5", "", "", "snare"], ["E5", "", "", "hat"],
                 ["D5", "B3", "G2", "kick"], ["", "", "", "hat"], ["off", "off", "", "snare"], ["", "", "", "hat"]]}


def note_name(semitones: int, octave: int) -> str:
    """``C4`` and the like: ``semitones`` above C in ``octave``."""
    octave += semitones // 12
    return f"{NAMES[semitones % 12]}{max(0, min(8, octave))}"


class Clip:
    """Part of a song to play: the song from row ``start`` of ``order`` (what a :class:`Player`
    needs: a key and the samples)."""

    def __init__(self, song: Song, order: list[str], start: int = 0):
        self.song, self.order, self.start = song, order, start
        self.name = song.title or "song"

    def key(self) -> str:
        return f"{self.song.key()}-{len(self.order)}-{hash(tuple(self.order)) & 0xffff:04x}-{self.start}"

    def render(self):
        return self.song.render(order=self.order, start=self.start)

    @property
    def length(self) -> float:
        return len(self.song.rows(self.order)[self.start:]) * self.song.row_seconds


class Tracker(Scene):
    """The tracker (see the module's notes).

    :param path: a song file to open (and save to); without one, a new song
    :param back: called to leave, when another scene opened this one
    :param player: what plays it (a one-voice :class:`Player` unless given)
    :param clock: the time in seconds, for the play head (``time.monotonic`` unless given)
    """

    @property
    def animated(self) -> bool:
        """Redraw every tick while the play head runs."""
        return self.playing is not None

    mouse_moves = False

    def __init__(self, path: Any = None, back: Callable[[], Any] | None = None, player: Player | None = None,
                 clock: Callable[[], float] | None = None):
        self.path, self.back = path, back
        if path is not None and Path(path).suffix.lower() in (".mid", ".midi") and Path(path).exists():
            self.song = self._midi(Path(path))
            self.path = Path(path).with_suffix(".json")
        elif path is not None and Path(path).exists():
            self.song = load_song(path)
        else:
            self.song = Song(title="", patterns=copy.deepcopy(STARTER), order=["A", "A"])
        self.player = player if player is not None else Player(voices=1)
        self.clock = clock or time.monotonic
        self.at = 0                     # the place in the order being written
        self.row, self.channel = 0, 0
        self.octave, self.step = 4, 1
        self.instrument = self.song.defaults[0]
        self.focus = "pattern"          # or "order"
        self.undo: list[Song] = []
        self.dirty = False
        self.playing: tuple[float, list[tuple[str, int]], float] | None = None   # started, rows, length
        self.screen = (100, 30)
        self.mark: tuple[str, int] | None = None          # (pattern, row)
        self.clip: list[list[str]] | None = None

    # ------------------------------------------------------------------ reading
    @property
    def pattern(self) -> str:
        return self.song.order[self.at]

    @property
    def rows(self) -> list[list[str]]:
        return self.song.patterns[self.pattern]

    def instruments(self) -> list[str]:
        return list(self.song.kit)

    # ------------------------------------------------------------------ changes
    def change(self, fn: Callable[[], Any]) -> bool:
        before = copy.deepcopy(self.song)
        try:
            fn()
            self.song.check()
        except HearthValueError as e:
            self.song = before
            self.note(str(e))
            return False
        self.undo.append(before)
        del self.undo[:-200]
        self.dirty = True
        self.at = min(self.at, len(self.song.order) - 1)
        self.row = min(self.row, len(self.rows) - 1)
        return True

    def put(self, text: str, advance: bool = True) -> None:
        """Write ``text`` in the cell under the cursor (and move down by the step)."""
        p, r, c = self.pattern, self.row, self.channel
        if self.change(lambda: self.song.patterns[p][r].__setitem__(c, text)) and advance:
            self.row = min(len(self.rows) - 1, self.row + self.step)

    def play_key(self, semitones: int) -> None:
        name = note_name(semitones, self.octave)
        ins = "" if self.instrument == self.song.defaults[self.channel] else f" {self.instrument}"
        self.put(name + ins)
        self.audition(name)

    def audition(self, note: str) -> None:
        """Play one note on the chosen instrument, as it's written."""
        try:
            cell = parse_cell(f"{note} {self.instrument}", self.instrument, self.song.kit)
        except HearthValueError:
            return
        ins = self.song.kit[self.instrument]
        sound = ins.with_(sustain=0.25 if ins.sustain == 0 else ins.sustain)
        if cell.freq is not None:
            sound = sound.with_(freq=cell.freq)
        if self.playing is None:
            self.player.play(sound)

    def louder(self, by: int) -> None:
        text = self.rows[self.row][self.channel]
        cell = parse_cell(text, self.song.defaults[self.channel], self.song.kit)
        if cell.kind != "note":
            self.note("Put the cursor on a note first.")
            return
        words = [w for w in text.split() if w[0] not in EFFECT_MARKS]
        effects = [w for w in text.split() if w[0] in EFFECT_MARKS]
        if words and words[-1].isdigit():
            words = words[:-1]
        vol = max(1, min(9, cell.volume + by))
        self.put(" ".join(words + ([] if vol == 9 else [str(vol)]) + effects), advance=False)

    # -------------------------------------------------------------- the block
    def block(self) -> tuple[int, int]:
        """The rows from the mark to the cursor (the cursor's row alone without a mark here)."""
        if self.mark is None or self.mark[0] != self.pattern:
            return self.row, self.row
        a = min(self.mark[1], len(self.rows) - 1)
        return min(a, self.row), max(a, self.row)

    def set_mark(self) -> None:
        here = (self.pattern, self.row)
        self.mark = None if self.mark == here else here
        self.note("Marked: move to choose the block." if self.mark else "Mark taken away.")

    def copy_block(self, cut: bool = False) -> None:
        lo, hi = self.block()
        self.clip = copy.deepcopy(self.rows[lo:hi + 1])
        n = hi - lo + 1
        if cut:
            p, width = self.pattern, len(self.song.channels)
            self.change(lambda: self.song.patterns[p].__setitem__(slice(lo, hi + 1), [[""] * width for _ in range(n)]))
        self.mark = None
        self.note(f"{'Cut' if cut else 'Copied'} {n} row{'s' * (n != 1)}.")

    def paste(self) -> None:
        if not self.clip:
            self.note("Copy (C) or cut (X) some rows first.")
            return
        p, r, clip = self.pattern, self.row, copy.deepcopy(self.clip)

        def do():
            rows = self.song.patterns[p]
            for i, row in enumerate(clip[:len(rows) - r]):
                rows[r + i] = (row + [""] * len(rows[r + i]))[:len(rows[r + i])]
        if self.change(do):
            self.note(f"Pasted {min(len(clip), len(self.rows) - r)} rows.")

    def shift_notes(self, semitones: int) -> None:
        """Move the block's notes (the note under the cursor without a mark) up or down."""
        p = self.pattern
        if self.mark is not None and self.mark[0] == p:
            lo, hi = self.block()
            cells = [(r, c) for r in range(lo, hi + 1) for c in range(len(self.song.channels))]
        else:
            cells = [(self.row, self.channel)]

        def do():
            rows = self.song.patterns[p]
            for r, c in cells:
                rows[r][c] = transpose(rows[r][c], semitones)
        self.change(do)

    def set_effects(self, text: str) -> None:
        cell_text = self.rows[self.row][self.channel]
        words = [w for w in cell_text.split() if w[0] not in EFFECT_MARKS]
        if parse_cell(cell_text, self.song.defaults[self.channel], self.song.kit).kind != "note":
            self.note("Put the cursor on a note first.")
            return
        self.put(" ".join(words + text.split()), advance=False)

    def edit_instrument(self) -> None:
        """Open the chosen instrument in the sound maker; what's made there is kept in the song."""
        from .soundmaker import SoundMaker
        name = self.instrument
        start = self.song.kit[name]

        def keep(sound: Sound) -> None:
            sound = sound.with_()
            sound.name = name
            self.change(lambda: self.song.instruments.__setitem__(name, sound))
            self.note(f"{name} kept in the song.")
        self.app.push(SoundMaker(player=Player(command=self.player.command, enabled=self.player.enabled,
                                               folder=self.player.folder), sound=start, done=keep))

    def new_pattern(self, copy_this: bool) -> None:
        """A new pattern (empty, or a copy of this one) after this place in the order."""
        name = next(n for n in (chr(c) for c in range(ord("A"), ord("Z") + 1)) if n not in self.song.patterns) \
            if len(self.song.patterns) < 26 else f"P{len(self.song.patterns)}"
        rows = copy.deepcopy(self.rows) if copy_this else self.song.blank(len(self.rows))

        def do():
            self.song.patterns[name] = rows
            self.song.order.insert(self.at + 1, name)
        if self.change(do):
            self.at += 1

    def cycle_pattern(self, by: int) -> None:
        names = list(self.song.patterns)
        i = (names.index(self.pattern) + by) % len(names)
        at = self.at
        self.change(lambda: self.song.order.__setitem__(at, names[i]))

    def drop_place(self) -> None:
        if len(self.song.order) < 2:
            self.note("A song plays at least one pattern.")
            return
        at = self.at

        def do():
            gone = self.song.order.pop(at)
            if gone not in self.song.order and gone not in self.song.intro:     # nothing plays it now: let it go
                del self.song.patterns[gone]
        self.change(do)

    def set_length(self, text: str) -> None:
        try:
            n = int(text)
        except ValueError:
            self.note("A pattern's length is a number of rows.")
            return
        if not 1 <= n <= 256:
            self.note("A pattern is 1 to 256 rows.")
            return
        p, width = self.pattern, len(self.song.channels)
        self.change(lambda: self.song.patterns.__setitem__(
            p, (self.song.patterns[p] + [[""] * width for _ in range(n)])[:n]))

    def set_tempo(self, text: str) -> None:
        try:
            bpm = float(text)
        except ValueError:
            self.note("The tempo is beats a minute: 120, say.")
            return
        old = self.song.bpm
        if not self.change(lambda: setattr(self.song, "bpm", bpm)):
            self.song.bpm = old

    def bring_in(self, text: str) -> None:
        """Add an instrument from a sound file (the sound maker's), named after the file."""
        path = Path(text.strip())
        try:
            sound = Sound.from_data(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, HearthglyphException) as e:
            self.note(f"Not a sound: {e}")
            return
        name = path.stem.replace(" ", "-")
        sound.name = name
        if self.change(lambda: self.song.instruments.__setitem__(name, sound)):
            self.instrument = name
            self.note(f"{name} is an instrument now" + ("" if sound.sustain == 0 else
                                                       " (it plays its own length: sustain 0 holds it)"))

    def note(self, text: str) -> None:
        if getattr(self, "app", None) is not None:
            self.app.toast(text[:90], "info", 2.5)

    # ------------------------------------------------------------------ playing
    def play(self, from_cursor: bool) -> bool:
        """Play the song from the start, or from the cursor on; again stops it."""
        if self.playing is not None:
            self.stop()
            return False
        order = self.song.order
        start = sum(len(self.song.patterns[p]) for p in order[:self.at]) + self.row if from_cursor else 0
        clip = Clip(self.song, order, start)
        rows = self.song.rows(order)[start:]
        self.playing = (self.clock(), rows, clip.length)
        self.player.play(clip)
        return True

    def stop(self) -> None:
        self.player.stop()
        self.playing = None

    def head(self) -> tuple[str, int] | None:
        """The ``(pattern, row)`` sounding now, or None."""
        if self.playing is None:
            return None
        started, rows, length = self.playing
        gone = self.clock() - started
        if gone >= length or not rows:
            return None
        return rows[min(len(rows) - 1, int(gone / self.song.row_seconds))]

    def update(self, dt: float) -> None:
        if self.playing is not None and self.head() is None:
            self.playing = None

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.click(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k == "escape":
            if self.focus == "order":
                self.focus = "pattern"
            else:
                self.leave()
        elif k == "ctrl+s":
            self.save()
        elif k == "ctrl+z":
            if self.undo:
                self.song = self.undo.pop()
                self.at = min(self.at, len(self.song.order) - 1)
                self.row = min(self.row, len(self.rows) - 1)
        elif k == "ctrl+e":
            ask_text(self.app, "Write a WAV file", "where", lambda t: self.export(t.strip()) if t.strip() else None,
                     value=f"{(self.song.title or 'song').lower().replace(' ', '-')}.wav")
        elif k == "W":
            ask_text(self.app, "Write a MIDI file", "where",
                     lambda t: self.export_midi(t.strip()) if t.strip() else None, value=f"{(self.song.title or 'song').lower().replace(' ', '-')}.mid")
        elif k == "F":
            ask_text(self.app, "Bring in a MIDI file", "a .mid file, in place of this song",
                     lambda t: self.bring_in_midi(t.strip()) if t.strip() else None)
        elif k == " ":
            self.play(False)
        elif k == "enter" and self.focus == "pattern":
            self.play(True)
        elif k == "o":
            self.focus = "order" if self.focus == "pattern" else "pattern"
        elif self.focus == "order":
            return self.order_key(k)
        else:
            return self.pattern_key(k)
        return True

    def order_key(self, k: str) -> bool:
        if k in ("up", "down"):
            self.at = (self.at + (1 if k == "down" else -1)) % len(self.song.order)
            self.row = min(self.row, len(self.rows) - 1)
        elif k in ("left", "right"):
            self.cycle_pattern(1 if k == "right" else -1)
        elif k == "i":
            self.new_pattern(False)
        elif k == "k":
            self.new_pattern(True)
        elif k == "x":
            self.drop_place()
        elif k == "enter":
            self.focus = "pattern"
        else:
            return False
        return True

    def pattern_key(self, k: str) -> bool:
        n = len(self.rows)
        beat = self.song.rows_per_beat
        if k in PIANO:
            self.play_key(PIANO[k])
        elif k in ("up", "down"):
            self.row = (self.row + (1 if k == "down" else -1)) % n
        elif k in ("shift+up", "shift+down"):
            self.row = max(0, min(n - 1, self.row + (beat if k == "shift+down" else -beat)))
        elif k in ("left", "right", "tab", "shift+tab"):
            by = 1 if k in ("right", "tab") else -1
            self.channel = (self.channel + by) % len(self.song.channels)
            self.instrument = self.song.defaults[self.channel]          # each channel starts on its own
        elif k == "1":
            self.put("off")
        elif k in ("backspace", "delete"):
            self.put("")
        elif k in ("-", "="):
            self.octave = max(0, min(7, self.octave + (1 if k == "=" else -1)))
        elif k in ("9", "0"):
            names = self.instruments()
            i = names.index(self.instrument) if self.instrument in names else 0
            self.instrument = names[(i + (1 if k == "0" else -1)) % len(names)]
        elif k == "k":
            c, ins = self.channel, self.instrument
            self.change(lambda: self.song.defaults.__setitem__(c, ins))
        elif k in (",", "."):
            self.louder(1 if k == "." else -1)
        elif k == "p":
            ask_text(self.app, "Tempo", "beats a minute", lambda t: self.set_tempo(t.strip()), value=f"{self.song.bpm:g}")
        elif k == "l":
            ask_text(self.app, "Length", "rows in this pattern", lambda t: self.set_length(t.strip()), value=str(n))
        elif k == "a":
            ask_text(self.app, "Title", "what the song is called",
                     lambda t: self.change(lambda: setattr(self.song, "title", t.strip())), value=self.song.title)
        elif k == "f":
            ask_text(self.app, "An instrument", "a sound file, from the sound maker", lambda t: self.bring_in(t))
        elif k == "M":
            self.set_mark()
        elif k in ("C", "X"):
            self.copy_block(cut=k == "X")
        elif k == "V":
            self.paste()
        elif k in ("[", "]", "{", "}"):
            self.shift_notes({"[": -1, "]": 1, "{": -12, "}": 12}[k])
        elif k == ";":
            current = " ".join(w for w in self.rows[self.row][self.channel].split() if w[0] in EFFECT_MARKS)
            ask_text(self.app, "Effects", "/7 slide up, \\7 down, ~ vibrato, +4,7 a chord", self.set_effects,
                     value=current)
        elif k == "I":
            self.edit_instrument()
        else:
            return False
        return True

    def click(self, ev: Mouse) -> bool:
        if ev.action in ("scroll_up", "scroll_down"):
            self.row = max(0, min(len(self.rows) - 1, self.row + (3 if ev.action == "scroll_down" else -3)))
            return True
        if ev.action != "press" or ev.button != "left":
            return False
        top = 3
        if ev.x < LEFT and top <= ev.y < top + len(self.song.order):
            self.at, self.focus = ev.y - top, "order"
            self.row = min(self.row, len(self.rows) - 1)
            return True
        c = (ev.x - LEFT - 4) // CELL
        r = ev.y - top + self._first()
        if 0 <= c < len(self.song.channels) and top <= ev.y and 0 <= r < len(self.rows):
            self.channel, self.row, self.focus = c, r, "pattern"
            return True
        return False

    # -------------------------------------------------------------------- files
    def save(self) -> None:
        if self.path is None:
            ask_text(self.app, "Save as", "a .json file", lambda t: self._save(t.strip()) if t.strip() else None)
        else:
            self._save(self.path)

    def _save(self, path: Any) -> None:
        try:
            save_song(path, self.song)
        except HearthglyphException as e:
            alert(self.app, "Not saved", e.describe())
            return
        self.path, self.dirty = path, False
        self.note(f"Saved {Path(path).name}")

    @staticmethod
    def _midi(path: Path) -> Song:
        from ..term.midi import midi_to_song
        from ..errors import StorageError
        try:
            data = path.read_bytes()
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        return midi_to_song(data, title=path.stem.replace("-", " ").replace("_", " "))

    def bring_in_midi(self, text: str) -> None:
        """Read a MIDI file in place of the song (undoable)."""
        try:
            song = self._midi(Path(text))
        except HearthglyphException as e:
            self.note(f"Not brought in: {e}")
            return
        self.undo.append(copy.deepcopy(self.song))
        self.song, self.at, self.row, self.dirty = song, 0, 0, True
        self.instrument = song.defaults[self.channel % len(song.defaults)]
        self.note(f"{Path(text).name}: {len(song.order)} patterns, {song.length:.0f} s")

    def export_midi(self, path: Any) -> None:
        """Write the song as a MIDI file."""
        from ..term.midi import song_to_midi
        try:
            Path(path).write_bytes(song_to_midi(self.song))
        except OSError as e:
            self.note(f"Not written: {e}")
            return
        self.note(f"Wrote {Path(path).name}")

    def export(self, path: Any) -> None:
        """Write the song, one time through, as a WAV file."""
        try:
            Path(path).write_bytes(wav(self.song.render()))
        except OSError as e:
            self.note(f"Not written: {e}")
            return
        self.note(f"Wrote {Path(path).name} ({self.song.length:.0f} s)")

    def leave(self) -> None:
        self.stop()
        if self.back is not None:
            self.back()
        elif len(self.app.stack) > 1:
            self.app.pop(self)
        else:
            self.app.quit()

    # --------------------------------------------------------------------- draw
    def _first(self) -> int:
        """The first row in view."""
        H = self.screen[1]
        view = max(1, H - 5)
        return max(0, min(self.row - view // 2, len(self.rows) - view))

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        self.screen = (W, H)
        song = self.song
        bg = "on #10141c"
        s.text(0, 0, " " * W, bg)
        mark = " •" if self.dirty else ""
        s.text(1, 0, (f"Tracker: {song.title or 'untitled'}{mark} · {song.bpm:g} bpm · {song.length:.0f} s · "
                      f"octave {self.octave} · {self.instrument}")[:W - 2], f"#c8c0b0 {bg}")
        head = self.head()
        self._order(s, H)
        self._pattern(s, H, head)
        self._side(s, W, H)
        if self.focus == "order":
            hints = [("↑↓", "place"), ("←→", "pattern"), ("i", "new"), ("k", "copy"), ("x", "remove"), ("o", "back")]
        else:
            hints = [("z-m q-u", "notes"), ("1", "off"), ("-=", "octave"), ("90", "instr"), ("space", "play"),
                     ("⏎", "here"), ("M C X V", "block"), ("[ ]", "move"), ("o", "order"), ("^s", "save"),
                     ("esc", "leave")]
        key_hints(s, H - 1, hints, 1)

    def _order(self, s: Surface, H: int) -> None:
        s.text(1, 2, "order", "bold #ffd27a" if self.focus == "order" else "#8a8278")
        for i, p in enumerate(self.song.order[:max(0, H - 8)]):
            on = i == self.at
            style = ("bold #10141c on #ffd27a" if self.focus == "order" else "bold #f0e0c0 on #2a3040") if on else "#a8a090"
            s.text(1, 3 + i, f"{i:02d} {p:<3} {len(self.song.patterns[p]):>3}"[:LEFT - 2], style)

    def _pattern(self, s: Surface, H: int, head: tuple[str, int] | None) -> None:
        song, x0 = self.song, LEFT
        s.text(x0, 2, f"{self.pattern:>3}", "bold #ffd27a")
        for c, name in enumerate(song.channels):
            s.text(x0 + 4 + c * CELL, 2, name[:CELL - 1].ljust(CELL - 1),
                   "bold #f0e0c0" if c == self.channel else "#8a8278")
        first = self._first()
        lo, hi = self.block() if self.mark is not None and self.mark[0] == self.pattern else (-1, -2)
        for i in range(max(0, H - 5)):
            r = first + i
            if r >= len(self.rows):
                break
            y = 3 + i
            beat = r % song.rows_per_beat == 0
            here = head is not None and head == (self.pattern, r)
            row_bg = "on #3a2a10" if here else ("on #24345a" if lo <= r <= hi else ("on #161b26" if beat else ""))
            s.text(x0, y, f"{r:>3} ", f"{'#ffd27a' if beat else '#6a6a6a'} {row_bg}".strip())
            for c in range(len(song.channels)):
                text = self.rows[r][c]
                shown = self._shown(text, c)
                on = r == self.row and c == self.channel and self.focus == "pattern"
                colour = "#6ad0ff" if text.startswith("off") else ("#f0e0c0" if text else "#4a4f5a")
                style = "bold #10141c on #ffd27a" if on else f"{colour} {row_bg}".strip()
                s.text(x0 + 4 + c * CELL, y, shown.ljust(CELL - 1)[:CELL - 1], style)

    def _shown(self, text: str, channel: int) -> str:
        if not text:
            return "···"
        words = text.split()
        if words[0] == "off":
            return "off"
        return " ".join(words)

    def _side(self, s: Surface, W: int, H: int) -> None:
        x = LEFT + 4 + len(self.song.channels) * CELL + 1
        if x >= W - 10:
            return
        width = W - x - 1
        s.text(x, 2, "instruments", "#8a8278")
        line = 3
        for name in self.instruments():
            if line >= H - 3:
                break
            ins = self.song.kit[name]
            on = name == self.instrument
            kind = "held" if ins.sustain == 0 else "hit"
            own = "" if name in INSTRUMENTS and name not in self.song.instruments else " ✦"
            s.text(x, line, f"{name}{own} · {ins.wave} · {kind}"[:width], "bold #10141c on #ffd27a" if on else "#a8a090")
            line += 1
        line += 1
        c = self.channel
        for text, style in ((f"{self.song.channels[c]}: own {self.song.defaults[c]}", "#f0e0c0"),
                            ("k makes the chosen its own", "#6a6a6a"), (", . quieter, louder", "#6a6a6a"),
                            ("; effects  I edit instrument", "#6a6a6a"), ("[ ] { } move notes", "#6a6a6a"),
                            ("p tempo  l length  a title", "#6a6a6a"), ("f a sound file  ^e WAV", "#6a6a6a"),
                            ("W write MIDI  F bring one in", "#6a6a6a")):
            if line < H - 2:
                s.text(x, line, text[:width], style)
            line += 1


__all__ = ["Clip", "PIANO", "Tracker", "note_name"]
