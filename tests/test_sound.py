"""The sound core (hearthglyph.term.sound): the synth, WAV files and the player."""
import io
import json
import sys
import wave

import pytest

from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term.abilityfx import Cast, element_fx
from hearthglyph.term.sound import RATE, SOUNDS, WAVES, Player, Sound, find_player, mix, render, sound_on, wav


def crossings(samples):
    return sum(1 for a, b in zip(samples, samples[1:]) if a < 0 <= b)


def test_every_wave_renders_in_range_and_the_same_each_time():
    for w in WAVES:
        s = Sound(wave=w, freq=440, sustain=0.1, release=0.05, volume=1.0)
        a, b = render(s), render(s)
        assert len(a) == int(0.15 * RATE) and list(a) == list(b)
        assert max(abs(v) for v in a) <= 1.0 and max(abs(v) for v in a) > 0.5
    assert abs(render(Sound(release=0.05))[-1]) < 0.05                       # fades out to nothing


def test_pitch_slides_and_jumps():
    flat = render(Sound(wave="sine", freq=400, sustain=0.5, release=0, volume=1))
    assert crossings(flat) == pytest.approx(200, abs=2)
    up = render(Sound(wave="sine", freq=400, slide=800, sustain=0.5, release=0, volume=1))
    assert crossings(up) == pytest.approx(300, abs=3)                          # 400 → 800 Hz, 600 on average
    jumped = render(Sound(wave="sine", freq=400, jump=(0.25, 2.0), sustain=0.5, release=0, volume=1))
    half = len(jumped) // 2
    assert crossings(jumped[half:]) == pytest.approx(2 * crossings(jumped[:half]), abs=3)


def test_filters_crush_and_punch():
    def peak(s):
        return max(abs(v) for v in render(s)[2000:])
    assert peak(Sound(wave="sine", freq=50, sustain=0.2, release=0, volume=1, highpass=2000)) < 0.1
    assert peak(Sound(wave="sine", freq=5000, sustain=0.2, release=0, volume=1, highpass=2000)) > 0.5
    assert peak(Sound(wave="sine", freq=6000, sustain=0.2, release=0, volume=1, lowpass=500)) < 0.2
    rough = render(Sound(wave="sine", freq=440, sustain=0.1, release=0, volume=1, crush=1.0))
    assert len({round(v, 4) for v in rough}) <= 9
    punchy = render(Sound(wave="square", freq=200, sustain=0.2, release=0, punch=1.0, volume=0.5))
    assert abs(punchy[10]) > 0.95 and abs(punchy[-10]) < 0.6


def test_a_sound_is_data_and_mistakes_are_caught():
    s = SOUNDS["coin"]
    data = s.to_data()
    assert json.loads(json.dumps(data)) == data
    back = Sound.from_data(data)
    assert back == s and back.key() == s.key()
    assert Sound.from_data({**data, "made_up": 1}) == s                      # unknown keys are ignored
    with pytest.raises(CorruptSaveError):
        Sound.from_data({"wave": "kazoo"})
    for bad in (dict(wave="kazoo"), dict(freq=0), dict(volume=2), dict(attack=-1), dict(sustain=11)):
        with pytest.raises(HearthValueError):
            Sound(**bad)


def test_wav_files_and_mixing():
    data = wav(render(SOUNDS["blip"]))
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
        assert w.getnframes() == len(render(SOUNDS["blip"]))
    both = mix([([0.5] * 100, 0.0), ([0.7] * 100, 50 / RATE)])
    assert len(both) == 150 and both[10] == 0.5 and both[60] == 1.0 and both[120] == pytest.approx(0.7)


def test_every_ready_made_sound_renders():
    for name in ("charge", "cast", "whoosh", "chime", "zap", "thud", "splash", "hum", "hiss",
                 "blip", "select", "coin", "jump", "hit", "hurt", "explosion", "laser", "powerup"):
        smp = render(SOUNDS[name])
        assert SOUNDS[name].name == name and max(abs(v) for v in smp) > 0.1, name


def test_the_player_plays_by_name_and_keeps_its_files(tmp_path):
    heard = []
    p = Player(command=heard.append, enabled=True, folder=tmp_path)
    assert p.available
    assert p.play("coin") and p.play("coin") and p.play(SOUNDS["zap"], volume=0.5)
    assert len(heard) == 3 and heard[0] == heard[1] and heard[0] != heard[2]       # made once
    assert all(f.suffix == ".wav" and f.exists() for f in heard)
    assert not p.play("kazoo") and p.played[-1] == "kazoo"
    p.volume = 0
    assert not p.play("coin")
    p.volume = 1
    p.add("boing", Sound(wave="sine", freq=200, slide=600))
    assert p.play("boing") and p.played[-1] == "boing"
    quiet = Player(command=heard.append, enabled=False, folder=tmp_path)
    assert not quiet.available and not quiet.play("coin")


def test_several_at_once_and_stop(tmp_path):
    slow = [sys.executable, "-c", "import time; time.sleep(5)"]
    p = Player(command=slow, enabled=True, voices=2, folder=tmp_path)
    for name in ("blip", "coin", "zap"):
        assert p.play(name)
    assert len(p.playing) == 2                                                   # the oldest made way
    p.stop()
    assert p.playing == []


def test_sound_is_off_in_tests_unless_asked(monkeypatch):
    assert not sound_on() and not Player().enabled
    monkeypatch.setenv("HEARTHGLYPH_SOUND", "1")
    assert sound_on()
    monkeypatch.setenv("HEARTHGLYPH_SOUND", "off")
    assert not sound_on()
    found = find_player()
    assert found is None or found == "winsound" or isinstance(found, list)


def test_an_ability_plays_its_sounds(tmp_path):
    heard = []
    p = Player(command=lambda path: heard.append(path), enabled=True, folder=tmp_path)
    cast = Cast(element_fx("lightning", "bolt"), (0, 0), (20, 0), sounds=p)
    for _ in range(60):
        cast.update(1 / 30)
    assert p.played[:3] == ["charge", "cast", "zap"] and len(heard) == 3
