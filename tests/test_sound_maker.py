"""Tunes, random sounds, panning, your own files, and the sound maker."""
import array
import io
import json
import wave

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.soundmaker import KNOBS, SoundMaker, get, python, turn
from hearthglyph.errors import CorruptSaveError, HearthValueError, StorageError
from hearthglyph.term import App
from hearthglyph.term.sound import (RANDOM_KINDS, RATE, SOUNDS, Player, Sound, Tune, mutate, note_freq, pan_for,
                                    random_sound, read_wav, render, wav)


def frames(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getnchannels(), array.array("h", w.readframes(w.getnframes()))


def test_notes_and_tunes():
    assert note_freq("A4") == 440 and note_freq("A5") == 880
    assert note_freq("C4") == pytest.approx(261.63, abs=0.01) and note_freq("C#4") == pytest.approx(277.18, abs=0.01)
    assert note_freq("Db4") == note_freq("C#4")
    for bad in ("H4", "C", "C9", "4C"):
        with pytest.raises(HearthValueError):
            note_freq(bad)
    t = Tune("C5:0.5 E5:0.5 | R G5 C4+E4+G4:2", tempo=120)
    ev = t.events()
    assert [round(s, 2) for s, _, _ in ev] == [0, 0.5, 1.0, 2.0, 3.0] and len(ev[4][2]) == 3 and ev[2][2] == []
    assert t.length == pytest.approx(5 * 0.5)                                      # the last beat ends after its fade
    smp = t.render()
    assert len(smp) == pytest.approx(t.length * RATE, abs=RATE * 0.05)
    assert max(abs(v) for v in smp[int(0.55 * RATE):int(0.95 * RATE)]) < 0.01          # the rest is quiet
    back = Tune.from_data(json.loads(json.dumps(t.to_data())))
    assert back == t and back.key() == t.key()
    for bad in ("C4:x", "C4:0", "Q4"):
        with pytest.raises(HearthValueError):
            Tune(bad)
    with pytest.raises(CorruptSaveError):
        Tune.from_data({"notes": "C4", "tempo": -1})


def test_random_sounds_and_nudges():
    for kind in RANDOM_KINDS:
        a, b = random_sound(kind, seed=5), random_sound(kind, seed=5)
        assert a == b and max(abs(v) for v in a.render()) > 0.1, kind
        assert random_sound(kind, seed=6) != a
    with pytest.raises(HearthValueError):
        random_sound("moo")
    coin = SOUNDS["coin"]
    near = mutate(coin, 0.1, seed=1)
    assert near != coin and near.wave == coin.wave and abs(near.freq - coin.freq) <= coin.freq * 0.11


def test_panning_left_and_right():
    smp = render(Sound(wave="square", freq=200, sustain=0.1, release=0, volume=1))
    ch, mono = frames(wav(smp))
    assert ch == 1
    ch, left = frames(wav(smp, pan=-1))
    assert ch == 2 and max(abs(v) for v in left[0::2]) > 30000 and max(abs(v) for v in left[1::2]) < 5
    ch, mid = frames(wav(smp, pan=0))
    assert max(abs(v) for v in mid[0::2]) == pytest.approx(32767 * 0.7071, abs=50)   # as loud in both
    assert pan_for(0, 80) == -1 and pan_for(40, 80) == 0 and pan_for(80, 80) == 1 and pan_for(5, 0) == 0


def test_playing_with_a_pan_and_tunes(tmp_path):
    heard = []
    p = Player(command=heard.append, enabled=True, folder=tmp_path)
    assert p.play("coin", pan=-0.5) and p.play("coin") and p.play("coin", pan=-0.5)
    assert heard[0] == heard[2] != heard[1]
    assert frames(heard[0].read_bytes())[0] == 2
    assert p.play(Tune("C5 E5 G5", tempo=300)) and len(heard) == 4


def test_your_own_files(tmp_path):
    heard = []
    p = Player(command=heard.append, enabled=True, folder=tmp_path / "cache")
    mine = tmp_path / "door.wav"
    mine.write_bytes(wav(render(SOUNDS["thud"])))
    assert p.play_file(mine)
    assert heard[-1] == mine                                               # as it is
    assert p.play_file(mine, volume=0.5, pan=1)
    made = heard[-1]
    assert made != mine and frames(made.read_bytes())[0] == 2
    _, a = frames(mine.read_bytes())
    _, b = frames(made.read_bytes())
    assert max(abs(v) for v in b[1::2]) == pytest.approx(max(abs(v) for v in a) * 0.5, rel=0.02)
    other = tmp_path / "music.mp3"
    other.write_bytes(b"ID3 not really")
    assert p.play_file(other, volume=0.3) and heard[-1] == other           # handed over as it is
    with pytest.raises(StorageError):
        p.play_file(tmp_path / "missing.wav")
    eight = tmp_path / "old.wav"
    with wave.open(str(eight), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(1)
        w.setframerate(8000)
        w.writeframes(bytes([255, 128] * 400))
    smp, rate, ch = read_wav(eight)
    assert (rate, ch) == (8000, 2) and smp[0] == pytest.approx(127 / 128) and smp[1] == 0
    assert p.play_file(eight, pan=0)
    (tmp_path / "junk.wav").write_bytes(b"not a wav")
    with pytest.raises(CorruptSaveError):
        read_wav(tmp_path / "junk.wav")
    assert not p.play_file(tmp_path / "junk.wav", volume=0.5) and p.errors == 1


def test_the_knobs():
    s = SOUNDS["coin"].with_()
    freq = next(k for k in KNOBS if k.key == "freq")
    assert turn(s, freq, 1).freq > s.freq and turn(s, freq, -500).freq == 20
    wav_knob = KNOBS[0]
    assert turn(s, wav_knob, 1).wave == "triangle" and turn(s, wav_knob, -1).wave == "sine"
    jump_at = next(k for k in KNOBS if k.key == "jump_at")
    off = turn(s, jump_at, -100)
    assert off.jump is None and get(off, "jump_at") == 0
    assert turn(off, jump_at, 5).jump == (0.05, 1.5)
    sustain = next(k for k in KNOBS if k.key == "sustain")
    assert turn(s, sustain, 10000).length <= 10                          # never longer than 10 s
    code = python(SOUNDS["zap"])
    made = eval(code, {"Sound": Sound})
    assert made.wave == "square" and made.freq == SOUNDS["zap"].freq and made.vibrato == SOUNDS["zap"].vibrato


def test_the_sound_maker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    heard = []
    sm = SoundMaker(player=Player(command=heard.append, enabled=True, folder=tmp_path / "c"), seed=3)
    app = App(sm, headless=(100, 24))
    app.step()
    assert "Pitch" in app.snapshot() and "Sound(" in app.snapshot()
    app.feed("right")
    app.step()
    assert sm.sound.freq > SOUNDS["coin"].freq and sm.dirty and len(heard) == 1      # plays on each change
    app.feed("3")
    app.step()
    assert sm.kind == "explosion" and sm.sound.wave == "noise"
    first = sm.sound
    app.feed("r", "m")
    app.step()
    assert sm.sound != first
    app.feed("ctrl+z", "ctrl+z")
    app.step()
    assert sm.sound == first
    app.feed("a", "right")
    app.step()
    n = len(heard)
    app.feed("space")
    app.step()
    assert len(heard) == n + 1 and not sm.autoplay
    sm.path = tmp_path / "boom.json"
    app.feed("ctrl+s")
    app.step()
    saved = json.loads((tmp_path / "boom.json").read_text(encoding="utf-8"))
    assert Sound.from_data(saved) == sm.sound and not sm.dirty
    again = SoundMaker(tmp_path / "boom.json", player=Player(enabled=False))
    assert again.sound == sm.sound
    app.feed("c")
    app.step()
    scene, title = _scene("sounds", build_parser().parse_args(["sounds", str(tmp_path / "boom.json")]))
    assert isinstance(scene, SoundMaker) and scene.sound == sm.sound and title == "sound maker"
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    broken = SoundMaker(tmp_path / "bad.json", player=Player(enabled=False))
    app = App(broken, headless=(100, 24))
    app.step(frames=2)
    assert "Couldn't open" in app.snapshot()


def test_the_later_knobs():
    from hearthglyph.bench.soundmaker import KNOBS, get, put, shown, turn
    knobs = {k.key: k for k in KNOBS}
    s = Sound(wave="sine")
    for key in ("fm_depth", "drop_semis", "decay", "trem_depth", "resonance", "bandpass", "sweep", "duty_slide"):
        assert shown(s, knobs[key]) == "off"
    s = turn(s, knobs["fm_depth"], 4)
    s = turn(s, knobs["fm_ratio"], 6)
    assert s.fm == (1.5, 0.2) and get(s, "fm_ratio") == 1.5
    s = put(s, "trem_depth", 0.5)
    assert s.tremolo[0] == 0.5 and "tremolo" in s.to_data()
    assert put(s, "wave", 6).wave == "pink"


def test_the_stacking_knobs():
    from hearthglyph.bench.soundmaker import KNOBS, shown, turn
    knobs = {k.key: k for k in KNOBS}
    s = Sound(wave="saw")
    assert shown(s, knobs["wave2"]) == "same" and shown(s, knobs["chord"]) == "one note"
    assert shown(s, knobs["unison_voices"]) == "off" and shown(s, knobs["echo_time"]) == "off"
    for _ in range(3):
        s = turn(s, knobs["chord"], 1)
    assert s.chord == (0, 7, 12) and shown(s, knobs["chord"]) == "power"
    s = turn(turn(s, knobs["unison_voices"], 2), knobs["unison_cents"], 15)
    assert s.unison == (3, 15) and shown(s, knobs["unison_voices"]) == "3 voices"
    s = turn(turn(s, knobs["wave2"], 1), knobs["osc2_mix"], 10)
    assert s.wave2 == "sine" and s.osc2 == (0, 0.5)
    assert shown(Sound(chord=(0, 2, 9)), knobs["chord"]) == "0 2 9"
    long = Sound(sustain=2.5, release=2)
    assert turn(turn(long, knobs["echo_feedback"], 18), knobs["echo_time"], 100).length <= 10   # kept under 10 s
