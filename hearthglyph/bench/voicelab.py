"""The voice lab: hear the voices, and edit a recorded one.

    hearthglyph voices              # the voices: blips as text types out, and speech
    hearthglyph voices line.wav     # edit a recording

**The voices.** ←→ choose who's speaking, space says the line aloud (speech), enter types it out
with the speaker's blips, ``a`` changes the line, and ``q`` leaves.

**A recording.** space plays it (the part between the marks). ←→ move the start mark and
shift+←→ the end mark (a twentieth of a second at a time); ``t`` trims to them and ``s`` trims the
quiet at both ends. ``n`` makes it as loud as it can be, ``[`` and ``]`` pitch it down and up a
semitone (shorter or longer, as a tape), ``r`` reverses it, ``o`` puts it on a radio, ``b`` makes
it robotic, ``e`` rings it in a hall, ``f`` fades its ends. ctrl+z undoes, ctrl+s saves it as a
new WAV, and ``q`` leaves.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..errors import HearthglyphException
from ..term import Key, Rect, Scene, Surface, ask_text, confirm, key_hints, panel
from ..term import current_theme as theme
from ..term.anim import typewriter
from ..term.sound import Player
from ..term.voice import VOICES, Sample, Speech, Talker
from ..term.width import truncate

__all__ = ["VoiceLab", "STEP"]

#: Seconds a mark moves at a press.
STEP = 0.05


class VoiceLab(Scene):
    """The voice lab (see the module's notes).

    :param path: a WAV file to edit; without one, the voices to try
    :param player: what plays (a :class:`Player` of its own unless given)
    :param back: called to leave, when another scene opened this one
    """

    @property
    def animated(self) -> bool:
        """Redraw every tick while a line types out."""
        return self.typing is not None

    def __init__(self, path: "str | Path | None" = None, player: Player | None = None,
                 back: Callable[[], Any] | None = None):
        self.player = player if player is not None else Player(voices=4)
        self.back = back
        self.path = Path(path) if path is not None else None
        self.names = list(VOICES)
        self.voice = 0
        self.line = "Halt! Who goes there? State your business, traveller."
        self.talker = Talker(self.player, VOICES[self.names[0]])
        self.typing: float | None = None          # seconds since the line began typing out
        self.sample: Sample | None = None
        self.history: list[Sample] = []
        self.start, self.end = 0.0, 0.0
        self.dirty = False
        self.error: str | None = None
        if self.path is not None:
            try:
                self.sample = Sample.load(self.path)
                self.end = self.sample.length
            except HearthglyphException as e:
                self.error = e.describe()

    # ------------------------------------------------------------------ voices
    @property
    def speaker(self) -> str:
        return self.names[self.voice]

    def choose(self, by: int) -> None:
        self.voice = (self.voice + by) % len(self.names)
        self.talker = Talker(self.player, VOICES[self.speaker])

    def say(self) -> bool:
        return self.player.play(Speech(self.line, VOICES[self.speaker]), bus="voice")

    def type_out(self) -> None:
        self.typing = 0.0
        self.talker.typed("")

    def update(self, dt: float) -> None:
        if self.typing is None:
            return
        self.typing += dt
        shown = typewriter(self.line, self.typing, cps=28, cursor="")
        self.talker.typed(shown)
        if shown == self.line:
            self.typing = None

    # --------------------------------------------------------------- recording
    def edit(self, change: Callable[[Sample], Sample]) -> bool:
        """Apply an edit (undoable); the marks go back to its ends."""
        if self.sample is None:
            return False
        try:
            new = change(self.sample)
        except HearthglyphException as e:
            self.note(str(e))
            return False
        self.history.append(self.sample)
        del self.history[:-50]
        self.sample, self.dirty = new, True
        self.start, self.end = 0.0, new.length
        return True

    def undo(self) -> None:
        if self.history:
            self.sample = self.history.pop()
            self.start, self.end = 0.0, self.sample.length
            self.dirty = bool(self.history)

    def move_mark(self, which: str, by: float) -> None:
        if self.sample is None:
            return
        if which == "start":
            self.start = max(0.0, min(self.end - STEP, self.start + by))
        else:
            self.end = max(self.start + STEP, min(self.sample.length, self.end + by))

    def marked(self) -> Sample | None:
        """The part between the marks."""
        if self.sample is None:
            return None
        if self.start <= 0 and self.end >= self.sample.length:
            return self.sample
        return self.sample.trimmed(self.start, self.end)

    def play(self) -> bool:
        part = self.marked()
        return part is not None and self.player.play(part, bus="voice")

    def save(self) -> None:
        if self.sample is None:
            return
        default = (self.path.with_name(self.path.stem + "-edited.wav") if self.path else Path("voice.wav"))
        ask_text(self.app, "Save as", "a .wav file", lambda t: self._save(t.strip()) if t.strip() else None,
                 value=str(default))

    def _save(self, path: str) -> None:
        try:
            self.sample.save(path)
        except OSError as e:
            self.note(f"Not saved: {e}")
            return
        self.dirty = False
        self.note(f"Saved {Path(path).name}")

    def note(self, text: str) -> None:
        if getattr(self, "app", None) is not None:
            self.app.toast(text[:90], "info", 2.5)

    def leave(self) -> None:
        def go():
            self.player.stop()
            if self.back is not None:
                self.back()
            elif self.app.stack[0] is self:
                self.app.quit()
            else:
                self.app.pop(self)
        if self.dirty:
            confirm(self.app, "Unsaved", "Leave without saving the edits?", go, yes="Leave", no="Stay")
        else:
            go()

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("q", "escape"):
            self.leave()
            return True
        if self.sample is None:
            return self._voice_key(k)
        return self._sample_key(k)

    def _voice_key(self, k: str) -> bool:
        if k in ("left", "right"):
            self.choose(1 if k == "right" else -1)
        elif k in ("space", " "):
            self.say()
        elif k == "enter":
            self.type_out()
        elif k == "a":
            ask_text(self.app, "The line", "what they say", lambda t: setattr(self, "line", t.strip() or self.line),
                     value=self.line)
        else:
            return False
        return True

    def _sample_key(self, k: str) -> bool:
        s = self.sample
        if k in ("space", " "):
            self.play()
        elif k in ("left", "right"):
            self.move_mark("start", STEP if k == "right" else -STEP)
        elif k in ("shift+left", "shift+right"):
            self.move_mark("end", STEP if k == "shift+right" else -STEP)
        elif k == "t":
            start, end = self.start, self.end
            self.edit(lambda x: x.trimmed(start, end))
        elif k == "s":
            self.edit(lambda x: x.trim_silence())
        elif k == "n":
            self.edit(lambda x: x.normalised())
        elif k in ("[", "]"):
            self.edit(lambda x: x.pitched(1 if k == "]" else -1))
        elif k == "r":
            self.edit(lambda x: x.reversed())
        elif k == "o":
            self.edit(lambda x: x.radio())
        elif k == "b":
            self.edit(lambda x: x.robot(0.8))
        elif k == "e":
            self.edit(lambda x: x.in_room("hall"))
        elif k == "f":
            self.edit(lambda x: x.faded(0.02, min(0.3, s.length / 3)))
        elif k == "ctrl+z":
            self.undo()
        elif k == "ctrl+s":
            self.save()
        else:
            return False
        return True

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        if self.sample is None:
            self._draw_voices(s, W, H)
        else:
            self._draw_sample(s, W, H)

    def _draw_voices(self, s: Surface, W: int, H: int) -> None:
        th = theme()
        title = "Voices" + (f" · {self.error}" if self.error else "")
        left = panel(s, Rect(0, 0, min(24, W // 3), H - 1), title, focus=True)
        for i, name in enumerate(self.names[:left.height]):
            v = VOICES[name]
            on = i == self.voice
            left.text(0, i, truncate(("▶ " if on else "  ") + f"{name} · {v.pitch:g} Hz", left.width),
                      th.accent if on else th.text)
        right = panel(s, Rect(left.width + 2, 0, W - left.width - 2, H - 1), self.speaker, focus=False)
        shown = self.line if self.typing is None else typewriter(self.line, self.typing, cps=28)
        words, line, y = shown.split(" "), "", 1
        for word in words:
            if len(line) + len(word) + 1 > right.width - 2 and line:
                right.text(1, y, line, th.text)
                y, line = y + 1, ""
            line = (line + " " + word).strip()
        right.text(1, y, line, th.text)
        right.text(1, right.height - 1, truncate("" if self.player.available else "no sound here", right.width),
                   th.muted)
        key_hints(s, H - 1, [("←→", "speaker"), ("space", "say it"), ("⏎", "type it out"), ("a", "the line"),
                             ("q", "quit")], 1)

    def _draw_sample(self, s: Surface, W: int, H: int) -> None:
        th = theme()
        smp = self.sample.samples
        title = f"{self.sample.name}{' *' if self.dirty else ''} · {self.sample.length:.2f} s · " \
                f"marks {self.start:.2f}-{self.end:.2f} s"
        box = panel(s, Rect(0, 0, W, H - 1), title, focus=True)
        w, h = box.width, max(3, box.height - 1)
        mid = (h - 1) / 2
        per = max(1, len(smp) // max(1, w))
        a = int(self.start / self.sample.length * w) if self.sample.length else 0
        b = int(self.end / self.sample.length * w) if self.sample.length else w
        for x in range(w):
            chunk = smp[x * per:(x + 1) * per]
            if not chunk:
                break
            rows = max(abs(v) for v in chunk) * (h / 2)
            inside = a <= x < max(a + 1, b)
            for y in range(h):
                if abs(y - mid) <= rows:
                    box.text(x, y, "█", th.accent if inside else th.muted)
        box.text(min(w - 1, a), h, "▲", th.accent)
        box.text(max(0, min(w - 1, b - 1)), h, "▲", th.accent)
        key_hints(s, H - 1, [("space", "play"), ("←→ ⇧←→", "marks"), ("t", "trim"), ("s", "quiet"),
                             ("n", "loud"), ("[ ]", "pitch"), ("r o b e f", "effects"), ("^z", "undo"),
                             ("^s", "save"), ("q", "quit")], 1)


def run_voicelab(path: "str | None" = None, **app_options: Any) -> None:
    from ..term import App
    App(VoiceLab(path), **app_options).run()
