"""The sound maker: make a sound effect by ear, sfxr-style.

    hearthglyph sounds [FILE.json]

↑↓ choose a setting · ←→ change it (shift for big steps, or [ and ]) · space plays it ·
1-9 a new random coin, laser, explosion, powerup, hit, jump, blip, alien or beam · r another of the same
kind · m a little different · l a ready-made sound to start from · ctrl+z undoes ·
ctrl+s saves (JSON) · ctrl+o opens · c copies the Python · a plays on every change (on) · q quits.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..errors import HearthglyphException
from ..term import Command, Key, Rect, Scene, Surface, alert, confirm, key_hints, open_palette, panel, pick_file
from ..term import current_theme as theme
from ..term.sound import RANDOM_KINDS, SOUNDS, TONES, WAVES, Player, Sound, mutate, random_sound
from ..term.soundview import draw_spectrum, spectrum
from ..term.store import atomic_write
from ..term.width import truncate


@dataclass(frozen=True)
class Knob:
    """One setting on the panel: its label, its range, its step, and how it's read and set."""
    key: str
    label: str
    lo: float
    hi: float
    step: float
    unit: str = ""
    log: bool = False
    off_at_zero: bool = False


KNOBS = (
    Knob("wave", "Wave", 0, len(WAVES) - 1, 1),
    Knob("freq", "Pitch", 20, 4000, 0.03, "Hz", log=True),
    Knob("slide", "Slide", -12000, 12000, 100, "Hz/s"),
    Knob("min_freq", "Lowest pitch", 20, 2000, 10, "Hz"),
    Knob("jump_at", "Jump at", 0, 1, 0.01, "s", off_at_zero=True),
    Knob("jump_by", "Jump by", 0.25, 4, 0.05, "×"),
    Knob("vib_depth", "Vibrato", 0, 1, 0.01, off_at_zero=True),
    Knob("vib_speed", "Vibrato speed", 0, 80, 1, "/s"),
    Knob("duty", "Pulse width", 0.05, 0.95, 0.05),
    Knob("attack", "Attack", 0, 2, 0.01, "s"),
    Knob("sustain", "Sustain", 0, 3, 0.01, "s"),
    Knob("release", "Release", 0, 3, 0.01, "s"),
    Knob("punch", "Punch", 0, 1, 0.05),
    Knob("volume", "Volume", 0, 1, 0.05),
    Knob("lowpass", "Low-pass", 0, 10000, 100, "Hz", off_at_zero=True),
    Knob("highpass", "High-pass", 0, 6000, 50, "Hz", off_at_zero=True),
    Knob("crush", "Crush", 0, 1, 0.05, off_at_zero=True),
    Knob("fm_depth", "FM depth", 0, 3, 0.05, "cycles", off_at_zero=True),
    Knob("fm_ratio", "FM ratio", 0, 12, 0.25, "×"),
    Knob("drop_semis", "Pitch drop", -48, 48, 1, "st", off_at_zero=True),
    Knob("drop_time", "Drop time", 0, 1, 0.01, "s"),
    Knob("decay", "Decay", 0, 3, 0.01, "s", off_at_zero=True),
    Knob("level", "Held level", 0, 1, 0.05),
    Knob("trem_depth", "Tremolo", 0, 1, 0.05, off_at_zero=True),
    Knob("trem_speed", "Tremolo speed", 0, 40, 0.5, "/s"),
    Knob("resonance", "Resonance", 0, 0.95, 0.05, off_at_zero=True),
    Knob("bandpass", "Band-pass", 0, 8000, 100, "Hz", off_at_zero=True),
    Knob("sweep", "Filter sweep", 0, 12000, 100, "Hz", off_at_zero=True),
    Knob("duty_slide", "Pulse slide", -3, 3, 0.1, "/s", off_at_zero=True),
    Knob("wave2", "Second wave", 0, len(TONES), 1),
    Knob("osc2_semis", "Second pitch", -24, 24, 1, "st"),
    Knob("osc2_mix", "Second mix", 0, 1, 0.05, off_at_zero=True),
    Knob("unison_voices", "Unison", 1, 7, 1),
    Knob("unison_cents", "Unison spread", 0, 100, 1, "¢"),
    Knob("chord", "Chord", 0, 6, 1),
    Knob("drive", "Drive", 0, 1, 0.05, off_at_zero=True),
    Knob("ring_freq", "Ring", 0, 3000, 10, "Hz", off_at_zero=True),
    Knob("ring_mix", "Ring mix", 0, 1, 0.05),
    Knob("echo_time", "Echo", 0, 1, 0.01, "s", off_at_zero=True),
    Knob("echo_feedback", "Echo feedback", 0, 0.9, 0.05),
)
#: The chords the Chord knob steps through: ``(name, semitones)``.
CHORDS = (("one note", ()), ("octave", (0, 12)), ("fifth", (0, 7)), ("power", (0, 7, 12)), ("major", (0, 4, 7)),
          ("minor", (0, 3, 7)), ("sus4", (0, 5, 7)))
#: Knobs that step through names: what they're stepping through.
CHOICES = {"wave": WAVES, "wave2": ("same",) + TONES, "chord": tuple(n for n, _ in CHORDS)}
#: Knobs that are one half of a pair of settings: ``(setting, which half)``.
PAIRS = {"vib_depth": ("vibrato", 0), "vib_speed": ("vibrato", 1), "fm_ratio": ("fm", 0), "fm_depth": ("fm", 1),
         "drop_semis": ("drop", 0), "drop_time": ("drop", 1), "trem_depth": ("tremolo", 0),
         "trem_speed": ("tremolo", 1), "osc2_semis": ("osc2", 0), "osc2_mix": ("osc2", 1),
         "unison_voices": ("unison", 0), "unison_cents": ("unison", 1), "ring_freq": ("ring", 0),
         "ring_mix": ("ring", 1), "echo_time": ("echo", 0), "echo_feedback": ("echo", 1)}


def get(s: Sound, key: str) -> float:
    """A knob's value on a sound."""
    if key == "wave":
        return float(WAVES.index(s.wave))
    if key == "wave2":
        return float(CHOICES["wave2"].index(s.wave2 or "same"))
    if key == "chord":
        shapes = [tuple(float(c) for c in c_) for _, c_ in CHORDS]
        return float(shapes.index(s.chord)) if s.chord in shapes else 0.0
    if key == "jump_at":
        return s.jump[0] if s.jump else 0.0
    if key == "jump_by":
        return s.jump[1] if s.jump else 1.5
    if key in PAIRS:
        name, half = PAIRS[key]
        return getattr(s, name)[half]
    return float(getattr(s, key))


def put(s: Sound, key: str, v: float) -> Sound:
    """The sound with a knob set to ``v``."""
    if key == "wave":
        return s.with_(wave=WAVES[int(v) % len(WAVES)])
    if key == "wave2":
        name = CHOICES["wave2"][int(v) % len(CHOICES["wave2"])]
        return s.with_(wave2="" if name == "same" else name)
    if key == "chord":
        return s.with_(chord=list(CHORDS[int(v) % len(CHORDS)][1]))
    if key in ("jump_at", "jump_by"):
        at, by = get(s, "jump_at"), get(s, "jump_by")
        at, by = (v, by) if key == "jump_at" else (at, v)
        return s.with_(jump=[at, by] if at > 0 else None)
    if key in PAIRS:
        name, half = PAIRS[key]
        pair = list(getattr(s, name))
        pair[half] = v
        return s.with_(**{name: pair})
    return s.with_(**{key: v})


def turn(s: Sound, knob: Knob, by: float) -> Sound:
    """The sound with ``knob`` moved ``by`` steps (and kept in its range and below 10 seconds)."""
    v = get(s, knob.key)
    if knob.key in CHOICES:
        return put(s, knob.key, (v + (1 if by > 0 else -1)) % len(CHOICES[knob.key]))
    if knob.log:
        v = v * math.exp(knob.step * by)
    else:
        v = round((v + knob.step * by) / knob.step) * knob.step
    v = min(knob.hi, max(knob.lo, v))
    out = put(s, knob.key, round(v, 4))
    if out.length > 10:
        return s
    return out


def shown(s: Sound, knob: Knob) -> str:
    """A knob's value as text."""
    v = get(s, knob.key)
    if knob.key in CHOICES:
        if knob.key == "chord" and s.chord and CHOICES["chord"][int(v)] == "one note":
            return " ".join(f"{c:g}" for c in s.chord)          # a chord of its own
        return CHOICES[knob.key][int(v)]
    if knob.key == "unison_voices":
        return "off" if v == 1 else f"{v:.0f} voices"
    if knob.off_at_zero and v == 0:
        return "off"
    if knob.key == "jump_by" and not s.jump:
        return "—"
    if abs(v) >= 100:
        text = f"{v:,.0f}"
    elif abs(v) >= 10:
        text = f"{v:.1f}"
    else:
        text = f"{v:.2f}"
    return f"{text} {knob.unit}".strip()


def _tidy(v: float) -> float:
    """A number rounded the way a person would write it."""
    return float(round(v)) if abs(v) >= 100 else round(v, 1) if abs(v) >= 10 else round(v, 3)


def python(s: Sound) -> str:
    """The Python that makes ``s`` (only what differs from a plain Sound)."""
    plain = Sound().to_data()
    parts = []
    for k, v in s.to_data().items():
        if k in ("name", "seed") or v == plain.get(k):
            continue
        if isinstance(v, float):
            v = _tidy(v)
        if isinstance(v, list):
            v = tuple(_tidy(x) for x in v)
        parts.append(f"{k}={v!r}")
    return "Sound(" + ", ".join(parts) + ")"


class SoundMaker(Scene):
    """Make a sound effect by ear."""

    def __init__(self, path: "str | Path | None" = None, player: Player | None = None, seed: int | None = None,
                 sound: Sound | None = None, done: Callable[[Sound], Any] | None = None):
        self.player = player if player is not None else Player()
        self.path = Path(path) if path is not None else None
        self.done = done
        self.sound = (sound or SOUNDS["coin"]).with_()
        self.kind = "coin"
        self.index = 1
        self.autoplay = True
        self.undo_stack: list[Sound] = []
        self.dirty = False
        self.seed = seed
        self._rolls = 0
        self.open_error: str | None = None
        if self.path is not None and self.path.exists():
            try:
                self.sound = self.load(self.path)
            except HearthglyphException as e:
                self.open_error = e.describe()

    # ------------------------------------------------------------------ edits
    @property
    def knob(self) -> Knob:
        return KNOBS[self.index]

    def set(self, sound: Sound, play: bool = True) -> None:
        """Change to ``sound`` (undoable), and play it if playing on every change is on."""
        if sound == self.sound:
            return
        self.undo_stack.append(self.sound)
        del self.undo_stack[:-100]
        self.sound = sound
        self.dirty = True
        if play and self.autoplay:
            self.play()

    def play(self) -> bool:
        return self.player.play(self.sound)

    def undo(self) -> None:
        if self.undo_stack:
            self.sound = self.undo_stack.pop()
            self.dirty = True
            if self.autoplay:
                self.play()

    def adjust(self, steps: float) -> None:
        self.set(turn(self.sound, self.knob, steps))

    def roll(self, kind: str | None = None) -> None:
        """A new random sound (of ``kind``, or the same kind as last time)."""
        self.kind = kind or self.kind
        self._rolls += 1
        seed = None if self.seed is None else self.seed * 1000 + self._rolls
        self.set(random_sound(self.kind, seed))

    def nudge(self) -> None:
        self._rolls += 1
        self.set(mutate(self.sound, 0.15, None if self.seed is None else self.seed * 7 + self._rolls))

    # ------------------------------------------------------------------ files
    @staticmethod
    def load(path: Path) -> Sound:
        from ..errors import CorruptSaveError, StorageError
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {Path(path).name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{Path(path).name} isn't a sound", cause=e, path=str(path)) from e
        return Sound.from_data(data)

    def save(self, then: Callable[[], Any] | None = None) -> None:
        if self.path is None:
            pick_file(self.app, Path.cwd(), mode="save", name=f"{self.kind}.json",
                      on_pick=lambda p: (setattr(self, "path", Path(p)), self.save(then)))
            return
        try:
            atomic_write(self.path, json.dumps(self.sound.to_data(), indent=2) + "\n")
        except OSError as e:
            alert(self.app, "Not saved", str(e))
            return
        self.dirty = False
        self.app.toast(f"Saved {self.path.name}", "good", 2)
        if then:
            then()

    def open(self, path: Path) -> None:
        try:
            self.set(self.load(path))
            self.path, self.dirty = Path(path), False
        except HearthglyphException as e:
            alert(self.app, "Couldn't open", e.describe())

    def _unless_dirty(self, action: Callable[[], Any]) -> None:
        if self.dirty:
            confirm(self.app, "Unsaved sound", "Discard this sound?", action, yes="Discard", no="Keep it")
        else:
            action()

    def quit(self) -> None:
        if self.done is not None:                   # opened to edit something: what's made goes back
            if self.dirty:
                self.done(self.sound)
            self._leave()
            return
        self._unless_dirty(self._leave)

    def _leave(self) -> None:
        self.player.stop()
        if self.app.stack[0] is self:
            self.app.quit()
        else:
            self.app.pop(self)

    def library(self) -> None:
        open_palette(self.app, [Command(n, (lambda n=n: (self.set(SOUNDS[n].with_()), setattr(self, "kind", n))),
                                        group="Ready-made", hint=f"{SOUNDS[n].length:.2f} s") for n in SOUNDS])

    def commands(self) -> list[Command]:
        c = [Command("Play", self.play, key="space", group="Sound"),
             Command("A little different", self.nudge, key="m", group="Sound"),
             Command("Another of the same kind", lambda: self.roll(), key="r", group="Sound"),
             Command("Undo", self.undo, key="ctrl+z", group="Sound", enabled=bool(self.undo_stack)),
             Command("Start from a ready-made sound…", self.library, key="l", group="Sound"),
             Command("Play on every change", lambda: setattr(self, "autoplay", not self.autoplay), key="a",
                     group="Sound", hint="on" if self.autoplay else "off"),
             Command("Save", self.save, key="ctrl+s", group="File"),
             Command("Open…", lambda: self._unless_dirty(lambda: pick_file(
                 self.app, Path.cwd(), patterns=["*.json"], on_pick=self.open)), key="ctrl+o", group="File"),
             Command("Copy the Python", self.copy, key="c", group="File"),
             Command("Quit", self.quit, key="q", group="File")]
        c += [Command(f"New random {k}", (lambda k=k: self.roll(k)), key=str(i + 1), group="Random")
              for i, k in enumerate(RANDOM_KINDS)]
        return c

    def copy(self) -> None:
        self.app.copy(python(self.sound))
        self.app.toast("Copied the Python", "good", 2)

    # ------------------------------------------------------------------ input
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k in ("up", "k"):
            self.index = (self.index - 1) % len(KNOBS)
        elif k in ("down", "j"):
            self.index = (self.index + 1) % len(KNOBS)
        elif k in ("left", "right", "shift+left", "shift+right", "[", "]"):
            big = k.startswith("shift") or k in "[]"
            self.adjust((-1 if k in ("left", "shift+left", "[") else 1) * (10 if big else 1))
        elif k in ("space", "enter"):
            self.play()
        elif len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(RANDOM_KINDS):
            self.roll(RANDOM_KINDS[int(k) - 1])
        elif k == "r":
            self.roll()
        elif k == "m":
            self.nudge()
        elif k == "l":
            self.library()
        elif k == "a":
            self.autoplay = not self.autoplay
            self.app.toast("Plays on every change" if self.autoplay else "Plays when you press space", "info", 2)
        elif k == "c":
            self.copy()
        elif k == "ctrl+z":
            self.undo()
        elif k == "ctrl+s":
            self.save()
        elif k == "ctrl+o":
            self._unless_dirty(lambda: pick_file(self.app, Path.cwd(), patterns=["*.json"], on_pick=self.open))
        elif k == "ctrl+p":
            open_palette(self.app, self.commands)
        elif k in ("q", "escape"):
            self.quit()
        else:
            return False
        return True

    def update(self, dt: float) -> None:
        if self.open_error and self.app is not None:
            msg, self.open_error = self.open_error, None
            alert(self.app, "Couldn't open", msg)

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        th = theme()
        W, H = s.width, s.height
        left_w = min(46, max(30, W // 2))
        name = (self.path.name if self.path else self.kind) + (" *" if self.dirty else "")
        knobs = panel(s, Rect(0, 0, left_w, H - 1), f"Sound · {name}", focus=True)
        bar_w = max(6, knobs.width - 26)
        first = max(0, min(self.index - knobs.height // 2, len(KNOBS) - knobs.height))   # scrolled to the chosen
        for i, kn in enumerate(KNOBS[first:first + knobs.height]):
            on = first + i == self.index
            knobs.text(0, i, ("▶ " if on else "  ") + kn.label, th.accent if on else th.text)
            v = get(self.sound, kn.key)
            if kn.log:
                k = math.log(v / kn.lo) / math.log(kn.hi / kn.lo)
            else:
                k = (v - kn.lo) / (kn.hi - kn.lo) if kn.hi > kn.lo else 0
            fill = round(max(0.0, min(1.0, k)) * bar_w)
            knobs.text(16, i, "━" * fill, th.accent if on else th.muted)
            knobs.text(16 + fill, i, "─" * (bar_w - fill), th.faint if hasattr(th, "faint") else th.muted)
            knobs.text(17 + bar_w, i, truncate(shown(self.sound, kn), knobs.width - 17 - bar_w), th.text)
        right = panel(s, Rect(left_w, 0, W - left_w, H - 1),
                      f"{self.sound.length:.2f} s" + ("" if self.player.available else " · no sound here"),
                      focus=False)
        tall = max(3, right.height - 3)
        spec_h = 3 if tall >= 9 else 0
        self._wave(right.sub(0, 0, right.width, tall - spec_h))
        if spec_h:                                  # its pitches, low to high, where it's loudest
            draw_spectrum(right.sub(0, tall - spec_h, right.width, spec_h), self._spectrum(right.width))
        right.text(0, right.height - 2, truncate(python(self.sound), right.width), th.muted)
        key_hints(s, H - 1, [("↑↓", "choose"), ("←→", "change"), ("space", "play"), ("1-9", "random"),
                             ("r", "again"), ("m", "nudge"), ("l", "ready-made"), ("ctrl+s", "save"),
                             ("c", "copy"), ("q", "keep" if self.done else "quit")], 1)

    def _spectrum(self, bands: int) -> list[float]:
        """The sound's spectrum where it's loudest (kept until the sound changes)."""
        key = (self.sound.key(), bands)
        if getattr(self, "_spec", (None,))[0] != key:
            smp = self.sound.render()
            loud = max(range(0, max(1, len(smp) - 1024), 256), key=lambda i: abs(smp[i]), default=0)
            self._spec = (key, spectrum(smp, bands, start=loud))
        return self._spec[1]

    def _wave(self, s: Surface) -> None:
        """The sound's shape: how loud it is along its length (an outline, top and bottom)."""
        th = theme()
        smp = self.sound.render()
        w, h = s.width, s.height
        if w <= 0 or h <= 0 or not smp:
            return
        mid = (h - 1) / 2
        per = max(1, len(smp) // w)
        blocks = " ▁▂▃▄▅▆▇█"
        for x in range(w):
            chunk = smp[x * per:(x + 1) * per]
            if not chunk:
                break
            peak = max(abs(v) for v in chunk)
            rows = peak * (h / 2)
            for y in range(h):
                d = abs(y - mid)
                fill = max(0.0, min(1.0, rows - d + 0.5))
                if fill > 0:
                    ch = blocks[min(8, max(1, round(fill * 8)))] if fill < 1 else "█"
                    s.text(x, y, ch, th.accent)


def run_soundmaker(path: "str | None" = None, **app_options: Any) -> None:
    from ..term import App
    App(SoundMaker(path), **app_options).run()
