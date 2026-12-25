"""Tutorial 27: sound, the bonfire.

A fire burns low in the dark, a fiddle tune going round. Feed it in time with the music: press
space on the beat and it crackles and climbs; miss and it sinks. Keep it fed and the drums come
in on the next bar with a chime, and the night fills with the full tune.

    python examples/t27_bonfire.py
    python examples/t27_bonfire.py --save bonfire.json      # the song, for the tracker
"""
from __future__ import annotations

import sys

from hearthglyph.engine import Stats
from hearthglyph.term import App, Key, Scene, Surface, key_hints
from hearthglyph.term.ambience import Ambience
from hearthglyph.term.music import Music, Song, save_song
from hearthglyph.term.sound import Player, Sound
from hearthglyph.term.soundview import Captions

TITLE = "The bonfire"

# ------------------------------------------------------------------- sounds of your own
SPARK = Sound(wave="noise", freq=6000, sustain=0.01, release=0.12, highpass=1500, drop=(12, 0.03), volume=0.5,
              name="spark")
CHIME = Sound(wave="sine", freq=1320, fm=(3.5, 0.6), decay=0.6, level=0, sustain=0.6, release=0.3,
              echo=(0.18, 0.4), volume=0.4, name="chime")
FIZZLE = Sound(wave="pink", sustain=0.05, release=0.25, lowpass=900, sweep=200, volume=0.35, name="fizzle")


# ------------------------------------------------------------------------- the song
def song() -> Song:
    """A fiddle tune with an intro, and two layers: the embers (the tune and the bass) and the
    blaze (all four channels)."""
    tune = ["A5", "", "C6", "", "E6", "", "C6", "", "D6", "", "C6", "", "B5", "", "G5", ""]
    low = ["F5", "", "A5", "", "C6", "", "A5", "", "G5", "", "B5", "", "D6", "", "B5", ""]
    bass = ["A2 7", "", "", "", "E2 7", "", "", "", "G2 7", "", "", "", "E2 7", "", "", ""]
    bass2 = ["F2 7", "", "", "", "C3 7", "", "", "", "G2 7", "", "", "", "D3 7", "", "", ""]
    drums = ["kick", "", "hat 5", "", "snare", "", "hat 5", "", "kick", "", "kick", "hat 5", "snare", "", "hat 5", ""]
    harmony = ["E4 5", "", "", "", "A4 5", "", "", "", "B4 5", "", "", "", "G4 5", "", "", ""]

    def pattern(lead: list[str], bassline: list[str]) -> list[list[str]]:
        return [[lead[i], harmony[i], bassline[i], drums[i]] for i in range(16)]
    intro = [["", "", b, ""] for b in bass]
    return Song(title=TITLE, bpm=100, patterns={"I": intro, "A": pattern(tune, bass), "B": pattern(low, bass2)},
                intro=["I"], order=["A", "B", "A", "B"],
                layers={"embers": ["lead", "bass"], "blaze": ["lead", "harmony", "bass", "drums"]})


def on_beat(music: Music, within: float = 0.18) -> bool:
    """Whether now is near a beat (``within`` a fraction of a beat either side)."""
    part = music.beat() % 1.0
    return part <= within or part >= 1 - within


# ------------------------------------------------------------------------- the scene
class Bonfire(Scene):
    """Feed the fire in time. ``music``, ``player`` and ``ambience`` are made unless given."""

    animated = True                     # the flames move without a key

    def __init__(self, records: Stats | None = None, music: Music | None = None, player: Player | None = None,
                 ambience: Ambience | None = None):
        self.records = records if records is not None else Stats("bonfire")
        self.player = player if player is not None else Player()
        self.music = music if music is not None else Music(follows=self.player)
        self.ambience = ambience if ambience is not None else Ambience(follows=self.player)
        self.captions = Captions()
        self.captions.names.update({"spark": "fire crackles", "chime": "chime", "fizzle": "fire sinks"})
        self.player.captions = self.captions
        self.heat = 3                       # 0 to 12: how high the fire is
        self.streak = 0
        self.blazing = False

    def on_enter(self) -> None:
        self.captions.attach(self.app)
        self.music.play(song(), layer="embers")
        self.ambience.play("fire", fade_in=2)

    def feed(self) -> bool:
        """Space: on the beat, the fire climbs; off it, it sinks."""
        if on_beat(self.music):
            self.heat = min(12, self.heat + 1)
            self.streak += 1
            self.player.play(SPARK, pan=0.0, vary=1)
            self.records.most("streak", self.streak)      # the longest kept
            if self.streak >= 8 and not self.blazing:
                self.blazing = True
                self.music.layer("blaze", on="bar")       # the drums come in on the next bar
                self.music.sting(CHIME, on="bar", duck=0.6)
            return True
        self.heat = max(0, self.heat - 2)
        self.streak = 0
        self.player.play(FIZZLE)
        if self.blazing and self.heat < 6:
            self.blazing = False
            self.music.layer("embers", on="bar")
        return False

    def update(self, dt: float) -> None:
        self.music.update()
        self.ambience.update()
        for _ in range(self.music.new_beats()):          # the fire burns down a little every bar
            if int(self.music.beat()) % 4 == 0 and self.heat > 1 and self.streak == 0:
                self.heat -= 1

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("space", " "):
                self.feed()
                return True
            if ev in ("q", "escape"):
                self.music.stop()
                self.ambience.stop()
                self.app.quit()
                return True
        return False

    def draw(self, s: Surface) -> None:
        W, H = s.width, s.height
        s.text(1, 0, f"{TITLE} · heat {self.heat} · streak {self.streak} · best {self.records.get('streak', 0)}",
               "#c8c0b0")
        flicker = self.music.pulse()
        base = H - 4
        mid = W // 2
        tall = 2 + self.heat
        for i in range(tall):                             # the flames: wider at the bottom
            width = max(1, int((tall - i) * 1.4 + flicker * 2))
            colour = "#ffe08a" if i > tall * 0.7 else "#ff9a3a" if i > tall * 0.35 else "#d8452a"
            ch = "▲" if i == tall - 1 else "█" if i < tall * 0.35 else "▓"
            s.text(mid - width // 2, base - i, ch * width, colour)
        s.text(mid - 6, base + 1, "▄▄▀▀▄▄▀▀▄▄▀▀", "#6a4a2a")
        line = "♪ blazing" if self.blazing else "♪ embers"
        s.text(1, 1, line, "#ffd27a" if flicker > 0.5 else "#8a6a3a")
        key_hints(s, H - 1, [("space", "on the beat"), ("q", "quit")], 1)


def play(records: Stats | None = None, **kw) -> Bonfire:
    return Bonfire(records, **kw)


if __name__ == "__main__":
    if "--save" in sys.argv:
        path = sys.argv[sys.argv.index("--save") + 1]
        save_song(path, song())
        print(f"wrote {path}: hearthglyph tracker {path} opens it")
    else:
        App(play()).run()
