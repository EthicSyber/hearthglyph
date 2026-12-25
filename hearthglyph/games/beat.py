"""Ember Beat: a rhythm game played to the games' own songs.

    hearthglyph beat                 # choose a song and how hard
    hearthglyph beat march hard      # straight in

Notes fall down four lanes in time with the song; press the lane's key (``d f j k``, or the
arrows) as each one reaches the line. Right on the beat is *perfect*, a little off *good*,
further off *ok*, and a note let past is a *miss*. Hits in a row build a combo that multiplies
the score; at the end the accuracy gives a grade, and the best for each song and difficulty is
kept.

The notes come from the song itself: the kick drum down the left lane, the snare and toms
down the right, and the tune in the two middle lanes, lower notes left and higher right.
*Easy* keeps the notes on the beat, *normal* adds the off-beats, *hard* everything. If the
notes feel early or late on your computer (sound takes a moment to come out of some
speakers), ``-`` and ``=`` in the menu move them, ten milliseconds at a time.

Without sound it still plays, by the clock, and the border throbs on each beat.
"""
from __future__ import annotations

import statistics
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from ..errors import HearthglyphException
from ..term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.music import Music, Song, parse_cell
from ..term.soundview import draw_spectrum
from ..term.store import Store, data_dir
from ..term.width import truncate

__all__ = ["Note", "chart", "Judge", "BeatScene", "BeatMenu", "beat", "SONGS", "DIFFICULTIES", "LANE_KEYS",
           "WINDOWS", "grade"]

#: The songs to play, as (file name, title shown).
SONGS = (("title", "Ember"), ("march", "The white banners"), ("front", "The front"), ("climb", "The climb"),
         ("crypt", "Down in the crypt"), ("cards", "The card table"))
DIFFICULTIES = ("easy", "normal", "hard")
#: Each lane's keys.
LANE_KEYS = {"d": 0, "f": 1, "j": 2, "k": 3, "left": 0, "down": 1, "up": 2, "right": 3}
#: Seconds off the beat for each judgement, and what each is worth.
WINDOWS = (("perfect", 0.05, 300), ("good", 0.1, 150), ("ok", 0.15, 50))
LEAD_IN = 2.0                   # seconds of notes falling before the song starts
COLOURS = ("#ff7a5a", "#ffd27a", "#6ad0ff", "#b48cff")


@dataclass
class Note:
    """A note to hit: ``at`` seconds into the song, in ``lane`` 0 to 3; ``hit`` is its
    judgement once it has one (``"perfect"``, ``"good"``, ``"ok"`` or ``"miss"``)."""
    at: float
    lane: int
    hit: str | None = None


def chart(song: Song, difficulty: str = "normal") -> list[Note]:
    """The notes to play for ``song`` (one time through its order) at ``difficulty``."""
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty is one of {', '.join(DIFFICULTIES)}")
    spr, per_beat = song.row_seconds, song.rows_per_beat
    kit = song.kit
    rows = song.rows()
    drums = [c for c, d in enumerate(song.defaults)
             if song.channels[c] == "drums" or d in ("kick", "snare", "hat", "tom")]
    lead = 0 if song.channels and 0 not in drums else None
    pitches = [parse_cell(song.patterns[p][r][lead], song.defaults[lead], kit).freq for p, r in rows] \
        if lead is not None else []
    middle = statistics.median([f for f in pitches if f]) if any(pitches) else 0
    gap = {"easy": per_beat, "normal": max(1, per_beat // 2), "hard": 1}[difficulty]
    notes: list[Note] = []
    last = [-10 ** 9] * 4
    for i, (p, r) in enumerate(rows):
        if difficulty == "easy" and i % per_beat:
            continue
        lanes = []
        for c in drums:
            cell = parse_cell(song.patterns[p][r][c], song.defaults[c], kit)
            if cell.kind == "note" and cell.freq is None:
                if cell.instrument == "kick":
                    lanes.append(0)
                elif cell.instrument in ("snare", "tom"):
                    lanes.append(3)
        if lead is not None:
            cell = parse_cell(song.patterns[p][r][lead], song.defaults[lead], kit)
            if cell.kind == "note" and cell.freq:
                lanes.append(1 if cell.freq < middle else 2)
        if difficulty == "easy":
            lanes = lanes[-1:]                      # one note a beat: the tune's if it has one
        for lane in sorted(set(lanes)):
            if i - last[lane] >= gap:
                notes.append(Note(round(i * spr, 4), lane))
                last[lane] = i
    return notes


def grade(accuracy: float) -> str:
    """The grade for an accuracy of 0 to 1."""
    for mark, least in (("S", 0.95), ("A", 0.88), ("B", 0.75), ("C", 0.6), ("D", 0.0)):
        if accuracy >= least:
            return mark
    return "D"


class Judge:
    """Keeps score: judges presses against the notes, counts the combo and the accuracy."""

    def __init__(self, notes: list[Note]):
        self.notes = notes
        self.score = 0
        self.combo = 0
        self.best_combo = 0
        self.counts = {"perfect": 0, "good": 0, "ok": 0, "miss": 0}
        self.last: tuple[str, int] | None = None          # the latest judgement and its lane

    def press(self, lane: int, t: float) -> str | None:
        """A press in ``lane`` at ``t`` seconds: judges the nearest note waiting there, or None
        if none is near enough (a stray press costs nothing)."""
        waiting = [n for n in self.notes if n.hit is None and n.lane == lane and abs(n.at - t) <= WINDOWS[-1][1]]
        if not waiting:
            return None
        note = min(waiting, key=lambda n: abs(n.at - t))
        off = abs(note.at - t)
        for name, window, worth in WINDOWS:
            if off <= window:
                note.hit = name
                self.counts[name] += 1
                self.combo += 1
                self.best_combo = max(self.best_combo, self.combo)
                self.score += worth * (1 + min(self.combo, 50) // 10)
                self.last = (name, lane)
                return name
        return None                                         # pragma: no cover - the last window catches it

    def pass_by(self, t: float) -> int:
        """Notes let past the line by ``t`` are misses; returns how many."""
        missed = 0
        for n in self.notes:
            if n.hit is None and n.at < t - WINDOWS[-1][1]:
                n.hit = "miss"
                self.counts["miss"] += 1
                self.combo = 0
                self.last = ("miss", n.lane)
                missed += 1
        return missed

    @property
    def judged(self) -> int:
        return sum(self.counts.values())

    @property
    def accuracy(self) -> float:
        """0 to 1: perfect counts whole, good 0.7, ok 0.4, a miss nothing."""
        if not self.judged:
            return 1.0
        c = self.counts
        return (c["perfect"] + 0.7 * c["good"] + 0.4 * c["ok"]) / self.judged

    @property
    def done(self) -> bool:
        return all(n.hit is not None for n in self.notes)


def _scores(folder: Any = None) -> Store:
    return Store("hearthglyph", kind="progress", folder=folder if folder is not None else data_dir("hearthglyph"))


class BeatScene(Scene):
    """One song played. ``music`` plays it (``settings.music`` unless given); ``offset`` moves
    the notes later (+) or earlier (-), in seconds; ``clock`` is for tests."""

    def __init__(self, name: str = "title", difficulty: str = "normal", music: Music | None = None,
                 song: Song | None = None, offset: float = 0.0, folder: Any = None,
                 back: Callable[[], Any] | None = None, clock: Callable[[], float] | None = None):
        from .options import game_settings, song as load
        self.name, self.difficulty = name, difficulty
        self.song = replace(song or load(name), loop=False)
        self.music = music if music is not None else game_settings().music
        self.notes = chart(self.song, difficulty)
        self.judge = Judge(self.notes)
        self.offset = float(offset)
        self.folder = folder
        self.back = back
        self.clock = clock
        self.lead = 0.0                       # seconds of lead-in gone
        self.started = False
        self.t0 = 0.0                         # when the song began, by the music's clock
        self.finished = False
        self.best = 0
        self.flash = 0.0

    @property
    def title(self) -> str:
        return dict(SONGS).get(self.name, self.song.title or self.name)

    def on_enter(self) -> None:
        from .options import stop_music
        stop_music()
        m, song = self.music, self.song
        if m.player.available and m.volume > 0:          # made during the lead-in, not when it starts
            self.app.run_in_thread(lambda: m.player.file(song, round(m.volume * m.share(), 2)),
                                   on_error=lambda _e: None)

    def now(self) -> float:
        """Seconds into the song (negative during the lead-in), by the music."""
        if not self.started:
            return self.lead - LEAD_IN
        return self.music.clock() - self.t0 - self.offset

    def update(self, dt: float) -> None:
        if self.finished:
            return
        if not self.started:
            self.lead += dt
            if self.lead >= LEAD_IN:
                self.started = True
                self.music.play(self.song)
                self.t0 = self.music.started = self.music.clock() - (self.lead - LEAD_IN)
            return
        self.music.update()
        self.judge.pass_by(self.now())
        self.flash = max(0.0, self.flash - dt)
        if self.judge.done and self.now() >= (self.notes[-1].at if self.notes else 0) + 0.5 \
                or self.now() >= self.song.length + 0.5:
            self.finish()

    def finish(self) -> None:
        self.judge.pass_by(10 ** 9)
        self.finished = True
        self.music.stop()
        key = f"beat-{self.name}-{self.difficulty}"
        try:
            store = _scores(self.folder)
            best = store.load("beat", default={})
            self.best = max(self.judge.score, int(best.get(key, 0)))
            if self.judge.score >= int(best.get(key, 0)):
                store.save("beat", {**best, key: self.judge.score})
        except HearthglyphException:
            self.best = self.judge.score

    def leave(self) -> None:
        self.music.stop()
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("escape", "q"):
            self.leave()
        elif self.finished:
            if k in ("enter", "space", " "):
                self.leave()
            elif k == "r":
                self.app.replace(BeatScene(self.name, self.difficulty, self.music, offset=self.offset,
                                          folder=self.folder, back=self.back))
        elif k in LANE_KEYS:
            if self.judge.press(LANE_KEYS[k], self.now()):
                self.flash = 0.15
        else:
            return False
        return True

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        pulse = self.music.pulse() if self.started and not self.finished else 0.0
        lane_w = max(5, min(9, (W - 30) // 4))
        field_w = lane_w * 4 + 2
        box = panel(s, Rect(0, 0, field_w, H - 1), f"{self.title} · {self.difficulty}", focus=True)
        line_y = box.height - 3
        window = {"easy": 2.2, "normal": 1.8, "hard": 1.4}[self.difficulty]
        t = self.now()
        for lane in range(4):
            x = lane * lane_w
            for y in range(line_y):
                box.text(x + lane_w // 2, y, "·", "#2a2f3a")
            key = "dfjk"[lane]
            if self.flash and self.judge.last and self.judge.last[1] == lane:
                hit_style = f"bold #10141c on {COLOURS[lane]}"
            else:                                       # the line throbs on the beat
                hit_style = ("bold " if pulse > 0.4 else "") + COLOURS[lane]
            box.text(x, line_y, ("█" if pulse > 0.4 else "━") * lane_w, hit_style)
            box.text(x + lane_w // 2, line_y + 1, key, th.muted)
        for n in self.notes:
            if n.hit is not None:
                continue
            ahead = n.at - t
            if not -0.2 <= ahead <= window:
                continue
            y = round(line_y - ahead / window * line_y)
            if 0 <= y < line_y + 1:
                box.text(n.lane * lane_w + 1, y, "▄" * (lane_w - 2), COLOURS[n.lane])
        side = Rect(field_w + 1, 0, W - field_w - 1, H - 1)
        if side.w >= 14:
            info = panel(s, side, "Score", focus=False)
            j = self.judge
            lines = [(f"{j.score:,}", th.accent), (f"combo {j.combo}", th.text),
                     (f"accuracy {j.accuracy * 100:.0f}%", th.text), ("", th.text)]
            for name, _, _ in WINDOWS:
                lines.append((f"{name:<8}{j.counts[name]:>4}", th.muted))
            lines.append((f"{'miss':<8}{j.counts['miss']:>4}", th.muted))
            if j.last and self.flash:
                lines.append(("", th.text))
                lines.append((j.last[0].upper() + "!", "bold " + COLOURS[j.last[1]]))
            for i, (text, style) in enumerate(lines[:info.height]):
                info.text(0, i, truncate(text, info.width), style)
            if self.started and info.height > len(lines) + 5:
                draw_spectrum(info.sub(0, info.height - 4, info.width, 4), self.music.spectrum(info.width))
        if not self.started:
            count = max(1, int(LEAD_IN - self.lead) + 1)
            box.text(max(0, field_w // 2 - 4), line_y // 2, f"  {count}  ", "bold #10141c on #ffd27a")
        if self.finished:
            j = self.judge
            r = Rect(0, 0, W, H).centered(min(40, W), min(9, H))
            res = panel(s, r, "Done", focus=True)
            res.text(0, 0, f"Grade {grade(j.accuracy)}", th.accent)
            res.text(0, 1, f"Score {j.score:,}  (best {max(self.best, j.score):,})", th.text)
            res.text(0, 2, f"Accuracy {j.accuracy * 100:.1f}% · best combo {j.best_combo}", th.text)
            res.text(0, 4, "enter: back · r: again", th.muted)
        key_hints(s, H - 1, [("d f j k / ←↓↑→", "hit"), ("esc", "leave")], 1)


class BeatMenu(Scene):
    """Choose a song and how hard (and the timing)."""

    def __init__(self, folder: Any = None, music: Music | None = None, back: Callable[[], Any] | None = None):
        self.folder = folder
        self.music = music
        self.back = back
        self.difficulty = 1
        self.offset = 0.0
        try:
            saved = _scores(folder).load("beat", default={})
            self.offset = float(saved.get("offset", 0.0))
        except HearthglyphException:
            saved = {}
        self.menu = Menu(on_select=self._go)
        self._items()

    def _best(self) -> dict:
        try:
            return _scores(self.folder).load("beat", default={})
        except HearthglyphException:
            return {}

    def _items(self) -> None:
        best = self._best()
        d = DIFFICULTIES[self.difficulty]
        self.menu.set_items([MenuItem(f"{title:<22} {best.get(f'beat-{name}-{d}', 0):>7,}", name)
                             for name, title in SONGS] + [MenuItem("Back", "back")], keep=True)

    def _go(self, item: MenuItem) -> None:
        if item.value == "back":
            self.leave()
            return
        self.app.push(BeatScene(item.value, DIFFICULTIES[self.difficulty], self.music, offset=self.offset,
                                folder=self.folder, back=self._back_here))

    def _back_here(self) -> None:
        self.app.pop(self.app.scene)
        self._items()

    def _save_offset(self) -> None:
        try:
            store = _scores(self.folder)
            store.save("beat", {**store.load("beat", default={}), "offset": self.offset})
        except HearthglyphException:
            pass

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            if k in ("escape", "q"):
                self.leave()
                return True
            if k in ("left", "right"):
                self.difficulty = (self.difficulty + (1 if k == "right" else -1)) % len(DIFFICULTIES)
                self._items()
                return True
            if k in ("-", "="):
                self.offset = round(self.offset + (0.01 if k == "=" else -0.01), 3)
                self._save_offset()
                return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(48, s.width), min(16, s.height))
        inner = panel(s, r, "Ember Beat", focus=True)
        inner.text(0, 0, f"‹ {DIFFICULTIES[self.difficulty]} ›   timing {self.offset * 1000:+.0f} ms", th.accent)
        inner.text(0, 1, "Song                       best", th.muted)
        self.menu.draw(inner.sub(0, 2, inner.width, len(SONGS) + 1))
        key_hints(s, s.height - 1, [("↑↓", "song"), ("←→", "how hard"), ("-=", "timing"), ("⏎", "play"),
                                    ("esc", "back")], 1)


def beat(name: str | None = None, difficulty: str = "normal", folder: Any = None) -> Scene:
    """Ember Beat: the menu, or straight into song ``name``."""
    if name is None:
        return BeatMenu(folder)
    return BeatScene(name, difficulty, folder=folder)
