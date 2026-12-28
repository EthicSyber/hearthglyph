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


def test_the_later_settings_stay_out_of_older_sounds():
    from hearthglyph.term.sound import EXTRAS
    plain = Sound(wave="square", freq=330)
    assert not set(EXTRAS) & set(plain.to_data())                              # older sounds keep their keys
    full = Sound(wave="sine", fm=(2, 0.5), drop=(12, 0.05), decay=0.1, level=0.4, tremolo=(0.5, 6), resonance=0.5,
                 bandpass=900, sweep=3000, duty_slide=0.5)
    assert Sound.from_data(full.to_data()) == full and full.to_data()["fm"] == [2.0, 0.5]
    assert list(render(Sound(wave="sine", fm=(3, 0)))) == list(render(Sound(wave="sine")))   # no depth: no change
    for bad in ({"level": 1.5}, {"resonance": 1.0}, {"tremolo": (2, 3)}, {"decay": -1}, {"bandpass": -5}):
        with pytest.raises(HearthValueError):
            Sound(**bad)


def _crossings(samples) -> int:
    return sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))


def test_noise_colours_drops_and_decays():
    white, pink, brown = (render(Sound(wave=w, freq=11000, sustain=1, release=0)) for w in ("noise", "pink", "brown"))
    assert _crossings(white) > _crossings(pink) > _crossings(brown)              # each one deeper than the last
    assert all(-1 <= v <= 1 for v in pink) and list(pink) == list(render(Sound(wave="pink", freq=11000, sustain=1,
                                                                                release=0)))
    kick = render(Sound(wave="sine", freq=55, drop=(36, 0.1), sustain=0.3, release=0))
    rate = 22050
    assert _crossings(kick[:int(0.05 * rate)]) > 3 * _crossings(kick[int(0.15 * rate):int(0.2 * rate)])
    held = render(Sound(wave="square", attack=0, sustain=1, release=0, decay=0.2, level=0.25, volume=1))
    assert abs(held[100]) > 0.9 and abs(abs(held[int(0.6 * rate)]) - 0.25) < 0.02
    wobble = render(Sound(wave="square", sustain=1, release=0, tremolo=(1, 4), volume=1))
    peaks = [max(abs(v) for v in wobble[i:i + 200]) for i in range(0, rate, 200)]
    assert min(peaks) < 0.1 and max(peaks) > 0.9


def test_resonant_filters_sweeps_and_the_pulse_slide():
    rate = 22050
    low_band, high_band = (_crossings(render(Sound(wave="noise", freq=11000, sustain=1, release=0, bandpass=f,
                                                    resonance=0.8))) for f in (400, 3000))
    assert 2 * low_band < high_band                                            # the band sets the pitch
    rising = render(Sound(wave="noise", freq=11000, sustain=1, release=0, lowpass=200, sweep=8000, resonance=0.3))
    assert _crossings(rising[-rate // 4:]) > 4 * _crossings(rising[:rate // 4])
    wah = render(Sound(wave="pulse", freq=100, duty=0.1, duty_slide=0.8, sustain=1, release=0, volume=1))
    high = lambda part: sum(1 for v in part if v > 0) / len(part)               # noqa: E731
    assert high(wah[:rate // 10]) < 0.2 and high(wah[-rate // 10:]) > 0.75
    ring = render(Sound(wave="saw", freq=110, lowpass=900, resonance=0.9, sustain=0.5, release=0))
    flat = render(Sound(wave="saw", freq=110, lowpass=900, sustain=0.5, release=0))
    assert max(abs(v) for v in ring) > max(abs(v) for v in flat)                 # the peak rings


def test_stacking_settings_stay_out_of_older_sounds_and_check_their_ranges():
    full = Sound(wave="saw", wave2="sine", osc2=(-12, 0.5), unison=(3, 20), chord=(0, 7, 12), drive=0.4,
                 ring=(60, 0.5), echo=(0.1, 0.4))
    assert Sound.from_data(json.loads(json.dumps(full.to_data()))) == full
    assert not {"wave2", "osc2", "unison", "chord", "drive", "ring", "echo"} & set(Sound().to_data())
    for bad in ({"wave2": "noise"}, {"osc2": (0, 2)}, {"unison": (8, 10)}, {"unison": (2.5, 10)},
                {"chord": (0, 4, 7, 11, 14, 17)}, {"drive": 1.5}, {"ring": (-1, 0.5)}, {"echo": (0.2, 0.95)}):
        with pytest.raises(HearthValueError):
            Sound(**bad)


def test_a_chord_of_one_note_is_the_plain_sound_and_more_notes_are_not():
    for shape in ("sine", "saw", "pulse"):
        plain = Sound(wave=shape, freq=330, sustain=0.2)
        assert list(render(plain.with_(chord=[0]))) == list(render(plain))
        assert list(render(plain.with_(chord=[0, 7, 12]))) != list(render(plain))
    one = render(Sound(wave="saw", freq=220, sustain=0.2, volume=0.3))
    two = render(Sound(wave="saw", freq=220, sustain=0.2, volume=0.3, osc2=(0, 1)))
    assert all(abs(b - a * 2 / 2 ** 0.75) < 1e-5 for a, b in zip(one, two))    # the same wave, twice: louder


def test_unison_shimmers_drive_squares_ring_multiplies_and_echo_repeats():
    rate = 22050

    def loudness(samples, size=441):
        return [max(abs(v) for v in samples[i:i + size]) for i in range(0, len(samples) - size, size)]
    plain = loudness(render(Sound(wave="saw", freq=220, sustain=1, release=0, volume=1)))
    thick = loudness(render(Sound(wave="saw", freq=220, sustain=1, release=0, volume=1, unison=(3, 30))))
    assert max(plain) - min(plain) < 0.05 < max(thick) - min(thick)             # the voices beat against each other
    soft, driven = (render(Sound(wave="sine", freq=200, sustain=0.5, release=0, volume=1, drive=d)) for d in (0, 1))
    assert sum(abs(v) > 0.9 for v in driven) > 3 * sum(abs(v) > 0.9 for v in soft)
    ringed = render(Sound(wave="sine", freq=441, sustain=0.3, release=0, volume=1, ring=(441, 1)))
    assert min(ringed) > -1e-3 and max(ringed) > 0.9                            # a sine times itself: never below 0
    blip = Sound(wave="square", freq=440, sustain=0.05, release=0, volume=0.5, echo=(0.2, 0.5))
    assert abs(blip.length - (0.05 + blip.tail)) < 1e-9 and blip.tail == pytest.approx(0.2 * 6)
    out = render(blip)
    repeats = [max(abs(v) for v in out[int((0.2 * k) * rate):int((0.2 * k + 0.05) * rate)]) for k in range(4)]
    assert repeats[0] == pytest.approx(0.5) and repeats[1] == pytest.approx(0.25, abs=0.01)
    assert repeats[0] > repeats[1] > repeats[2] > repeats[3] > 0
    assert max(abs(v) for v in out[int(0.06 * rate):int(0.19 * rate)]) == 0       # silence between the repeats


def test_the_new_sound_pack_and_the_power_instrument():
    from hearthglyph.term.music import INSTRUMENTS
    from hearthglyph.term.sound import RANDOM_KINDS, random_sound
    for name in ("alien", "beam", "plasma", "phase_in", "phase_out", "cloak", "clash", "bolt"):
        out = render(SOUNDS[name])
        assert SOUNDS[name].name == name and 0.1 < max(abs(v) for v in out) <= 1
    assert INSTRUMENTS["power"].chord == (0, 7, 12) and INSTRUMENTS["power"].sustain == 0
    assert {"alien", "beam"} <= set(RANDOM_KINDS)
    for kind in ("alien", "beam"):
        for seed in range(5):
            s = random_sound(kind, seed)
            assert max(abs(v) for v in render(s)) > 0.05 and random_sound(kind, seed) == s


def test_sounds_made_ready_beforehand(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from hearthglyph.engine.versus import SOUNDS as FIGHT
    from hearthglyph.engine.versus import VersusScene
    from hearthglyph.term import App
    heard = []
    player = Player(volume=0.5, command=heard.append, enabled=True, folder=tmp_path)
    assert player.prepare("coin", "no such sound") == 1 and heard == [] and player.played == []
    made = set(tmp_path.iterdir())
    assert player.play("coin") and set(tmp_path.iterdir()) == made == set(heard)      # the very same file
    assert Player(command=heard.append, enabled=False).prepare("coin") == 0
    with ThreadPoolExecutor(4) as pool:                                 # several at once don't trip over
        assert list(pool.map(lambda _: Player(command=heard.append, enabled=True, folder=tmp_path)
                             .prepare("jump", "victory"), range(4))) == [2] * 4
    assert not list(tmp_path.glob("*.tmp"))

    player = Player(command=heard.append, enabled=True, folder=tmp_path / "fight")
    scene = VersusScene(sounds=player, mode="quadrant", seed=1)
    app = App(scene, headless=(80, 24))
    assert app.wait_until(lambda: len(player._files) == len(FIGHT))
    before = set(player._files)
    for name in FIGHT:
        scene._play(name)
    assert set(player._files) == before and player.played == list(FIGHT)
    app.close()
