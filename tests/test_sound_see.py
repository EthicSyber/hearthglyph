"""Sound you can see: waveforms, spectra, levels, beats, captions and mono."""
import pytest

from hearthglyph.engine.settings import GameSettings
from hearthglyph.term import App, Scene, Surface
from hearthglyph.term.buffer import Buffer
from hearthglyph.term.music import Music, Song
from hearthglyph.term.sound import Player, Sound, render
from hearthglyph.term.soundview import CAPTIONS, Captions, draw_spectrum, draw_wave, level, peaks, spectrum
from hearthglyph.term.voice import Speech


def surface(w, h):
    return Surface(Buffer(w, h))


def text(s) -> str:
    return "\n".join("".join(s.buffer.get(x, y)[0] or " " for x in range(s.width)) for y in range(s.height))


def test_peaks_and_the_waveform():
    ramp = [i / 99 * 2 - 1 for i in range(100)]
    p = peaks(ramp, 4)
    assert len(p) == 4 and p[0][0] == -1 and p[-1][1] == 1 and peaks([], 4) == [] and peaks(ramp, 0) == []
    tone = render(Sound(wave="square", freq=200, sustain=0.2, release=0, volume=1))
    s = surface(20, 6)
    draw_wave(s, tone, at=0.5)
    shown = text(s)
    assert shown.count("█") > 60 and "│" in shown
    quiet = surface(20, 6)
    draw_wave(quiet, [0.0] * 1000)
    assert "█" not in text(quiet)


def test_the_spectrum_finds_the_pitch():
    low = render(Sound(wave="sine", freq=110, sustain=0.2, release=0, volume=1))
    high = render(Sound(wave="sine", freq=4000, sustain=0.2, release=0, volume=1))
    lo, hi = spectrum(low, 16), spectrum(high, 16)
    assert len(lo) == 16 and lo.index(max(lo)) < 4 and hi.index(max(hi)) > 11
    assert max(lo) > 0.8 and all(0 <= v <= 1 for v in lo + hi)
    assert spectrum([0.0] * 2000, 8) == [0.0] * 8 and spectrum(low, 0) == []
    s = surface(16, 4)
    draw_spectrum(s, lo)
    rows = text(s).splitlines()
    assert rows[-1][0] != " " and rows[0][15] == " "
    assert level(low, 0.1) == pytest.approx(1, abs=0.01) and level(low, 5) == 0


def test_music_keeps_time():
    now = [0.0]
    song = Song(title="beat", bpm=120, patterns={"A": [["C5", "", "", "kick"]] + [["", "", "", ""]] * 15})
    m = Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0])
    assert m.beat() == 0 and m.pulse() == 0 and m.new_beats() == 0 and m.level() == 0 and m.spectrum(4) == [0] * 4
    m.play(song)
    assert m.new_beats() == 0 and m.pulse() == 1
    now[0] = 0.75
    assert m.beat() == pytest.approx(1.5) and m.bar() == pytest.approx(0.375) and m.pulse() == 0
    now[0] = 1.01
    assert m.pulse() == pytest.approx(0.92, abs=0.01) and m.new_beats() == 2 and m.new_beats() == 0
    now[0] = 2.1                     # round again
    m.update()
    assert m.rounds == 2 and m.new_beats() == 1
    now[0] = 2.0
    m.started = 2.0
    assert m.level() > 0.2 and max(m.spectrum(8)) > 0.3                            # the kick and the note at the start


def test_captions_count_up_point_and_fade():
    now = [0.0]
    c = Captions(seconds=2, lines=3, clock=lambda: now[0])
    c.heard("step", -0.9)
    c.heard("step", -0.8)
    c.heard("explosion", 0.9)
    c.heard("mystery_box")
    c.heard("", 0)
    assert c.current() == [("footsteps ×2", -1), ("explosion", 1), ("mystery box", 0)]
    c.heard("hit", 0.1)
    assert len(c.current()) == 3 and c.current()[-1] == ("hit", 0)
    c.heard("speech", 0, "None shall pass, not while I stand.")
    assert c.current()[-1][0].startswith("“None shall pass")
    s = surface(40, 8)
    c.draw(s)
    shown = text(s)
    assert "“None shall pass" in shown and "[hit]" in shown and "[mystery box]" in shown
    assert "explosion" not in shown                                               # only the newest three
    now[0] = 2.5
    assert [t for t, _ in c.current()] == ["“None shall pass, not while I stand.”"]  # speech stays to be read
    now[0] = 9
    assert c.current() == []
    assert set(CAPTIONS) >= {"coin", "explosion", "clash", "step"}


def test_a_player_captions_what_it_plays_and_can_be_mono(tmp_path):
    heard = []
    p = Player(command=heard.append, enabled=False, folder=tmp_path)             # no sound at all here
    p.captions = Captions()
    assert not p.play("coin", pan=0.9)
    assert p.captions.current() == [("coin", 1)]                                  # still captioned
    p.play(Speech("Halt!"), volume=0)
    assert len(p.captions.current()) == 1                                         # silent: not captioned
    loud = Player(command=heard.append, enabled=True, folder=tmp_path)
    loud.mono = True
    loud.play("coin", pan=1)
    from hearthglyph.term.sound import read_wav
    assert read_wav(heard[-1])[2] == 1                                            # in the middle: one channel


def test_settings_turn_on_captions_and_mono(tmp_path):
    s = GameSettings(folder=tmp_path)
    s.sounds = Player(command=lambda p: None, enabled=True, folder=tmp_path)
    assert s.sounds.captions is None and not s.sounds.mono
    s["captions"], s["mono"] = "on", "on"
    assert s.sounds.captions is s.captions and s.sounds.mono

    class Blank(Scene):
        def draw(self, surf):
            pass
    app = App(Blank(), headless=(40, 6))
    s.captions.attach(app)
    s.captions.attach(app)
    assert app.overlays.count(s.captions.draw) == 1
    s.play("clash", pan=-1)
    assert "◀ [swords clash]" in app.step(dt=0)
