"""The mix: buses, ducks, limits, priority, pitch, variation and fades, and music that follows them."""
import wave

import pytest

from hearthglyph.term.music import Music, Song
from hearthglyph.term.sound import RATE, Player, Sound, faded, read_wav, render, repitch


def listener(tmp_path, now, **kw):
    heard = []
    return Player(command=heard.append, enabled=True, folder=tmp_path, clock=lambda: now[0], **kw), heard


def level_of(path) -> float:
    samples, _, _ = read_wav(path)
    return max(abs(v) for v in samples)


def test_buses_set_how_loud_a_sound_starts(tmp_path):
    now = [0.0]
    p, heard = listener(tmp_path, now)
    beep = Sound(wave="square", sustain=0.05, release=0, volume=1)
    p.play(beep)
    p.set_bus("ui", 0.5)
    p.play(beep, bus="ui")
    assert level_of(heard[0]) == pytest.approx(1, abs=0.01) and level_of(heard[1]) == pytest.approx(0.5, abs=0.01)
    p.set_bus("effects", 0)
    assert not p.play(beep) and len(heard) == 2                                  # a silent bus plays nothing
    p.set_bus("thunder", 2)
    assert p.buses["thunder"] == 1                                               # a new bus, kept to 0..1


def test_ducks_wear_off_and_a_bus_can_duck_others(tmp_path):
    now = [0.0]
    p, heard = listener(tmp_path, now)
    p.duck("effects", 0.25, seconds=1)
    assert p.level("effects") == 0.25 and p.level("music") == 1
    p.duck("effects", 0.5, seconds=3)                                            # the deeper duck holds, longer
    assert p.level("effects") == 0.25
    now[0] = 3.5
    assert p.level("effects") == 1
    p.duck_under("voice", ("music", "effects"), by=0.3)
    line = Sound(wave="saw", sustain=1, release=0)
    p.play(line, bus="voice")
    assert p.level("music") == pytest.approx(0.3) and p.level("effects") == pytest.approx(0.3)
    now[0] = 4.6
    assert p.level("music") == 1                                                 # as long as the line lasted
    p.duck_under("voice", by=1)
    p.play(line, bus="voice")
    assert p.level("music") == 1


def test_limits_keep_a_sound_from_piling_up(tmp_path):
    now = [0.0]
    p, heard = listener(tmp_path, now)
    step = Sound(wave="triangle", sustain=0.1, release=0.1)
    p.add("step", step)
    p.limit("step", voices=2, gap=0.05)
    assert p.play("step") and not p.play("step")                                 # too soon
    now[0] = 0.06
    assert p.play("step")
    now[0] = 0.12
    assert not p.play("step")                                                    # two already sounding
    now[0] = 0.21
    assert p.play("step") and len(heard) == 3
    p.limit("step", 0)
    assert p.play("step") and p.play("step")


def test_priority_decides_what_stops_when_the_voices_are_full(tmp_path, monkeypatch):
    started = []

    class Proc:
        def __init__(self, cmd, **kw):
            self.name, self.done = cmd[-1], False
            started.append(self)

        def poll(self):
            return 0 if self.done else None

        def terminate(self):
            self.done = True
    monkeypatch.setattr("hearthglyph.term.sound.subprocess.Popen", Proc)
    p = Player(command=["play"], enabled=True, folder=tmp_path, voices=2)
    s = [Sound(freq=200 + 100 * i, sustain=0.5) for i in range(4)]
    p.play(s[0], priority=5)
    p.play(s[1], priority=1)
    assert p.play(s[2], priority=2) and started[1].done and not started[0].done   # the low one made room
    assert not p.play(s[3], priority=0) and len(started) == 3                    # lower than all: not played
    p.stop()
    assert all(x.done for x in started) and p.playing == []


def test_pitch_vary_and_fades(tmp_path):
    now = [0.0]
    p, heard = listener(tmp_path, now, seed=3)
    tone = Sound(wave="sine", freq=441, sustain=0.2, release=0, volume=1)
    up = repitch(render(tone), 12)
    assert len(up) == pytest.approx(len(render(tone)) / 2, abs=1)                # an octave up: half as long
    p.play(tone, pitch=12)
    with wave.open(str(heard[-1])) as w:
        assert w.getnframes() == len(up)
    for _ in range(30):
        p.play(tone, vary=1)
    names = {h.name for h in heard[1:]}
    assert 3 <= len(names) <= 9                                                  # quarter steps within a semitone
    soft = faded([1.0] * RATE, fade_in=0.5, fade_out=0.25)
    assert soft[0] == 0 and soft[RATE // 4] == pytest.approx(0.5, abs=0.01) and soft[RATE // 2] == 1
    assert soft[-1] == 0 and soft[RATE - RATE // 8] == pytest.approx(0.5, abs=0.01)
    p.play(tone, fade_in=0.1)
    samples, _, _ = read_wav(heard[-1])
    assert abs(samples[10]) < 0.01 and max(abs(v) for v in samples[-500:]) > 0.9


def tune():
    return Song(title="loop", bpm=120, patterns={"A": [["C5", "E4", "C3", "kick"], ["", "", "", "hat"]] * 4},
                order=["A"] * 4)


def test_music_ducks_fades_and_changes_volume_from_where_it_is(tmp_path):
    now = [0.0]
    played = []
    effects = Player(command=lambda p: None, enabled=True, folder=tmp_path / "fx", clock=lambda: now[0])
    m = Music(Player(command=played.append, enabled=True, folder=tmp_path), clock=lambda: now[0], follows=effects)
    s = tune()
    m.play(s)
    whole = s.render()

    def full(pos):                                         # the loudest from there on, at full volume
        return max(abs(v) for v in whole[int(pos * RATE):])
    now[0] = 0.5
    effects.duck("music", 0.5, seconds=0.5)
    m.update()
    assert len(played) == 2 and m.at() == pytest.approx(0.5)
    with wave.open(str(played[1])) as w:                                         # carries on from half a second in
        assert w.getnframes() == pytest.approx((s.length - 0.5) * RATE, abs=2)
    assert level_of(played[1]) == pytest.approx(full(0.5) / 2, abs=0.01)
    m.update()
    assert len(played) == 2                                                      # nothing new while it holds
    now[0] = 1.1
    m.update()
    assert len(played) == 3 and level_of(played[2]) == pytest.approx(full(1.1), abs=0.01)
    m.set_volume(0.5)
    assert len(played) == 4 and m.at() == pytest.approx(1.1)
    m.duck(0.5, seconds=10)
    m.update()
    assert level_of(played[4]) == pytest.approx(full(1.1) / 4, abs=0.01)
    m.fade_out(0.5)
    samples, _, _ = read_wav(played[5])
    assert len(samples) == pytest.approx(0.5 * RATE, abs=2) and abs(samples[-1]) < 0.01
    now[0] = 1.7
    m.update()
    assert not m.playing
    m.play(s, fade_in=0.25)
    samples, _, _ = read_wav(played[6])
    assert abs(samples[0]) < 0.01 and m.playing
