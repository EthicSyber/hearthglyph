"""Voices: blips, the made voice, recordings edited, and the voice lab."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.voicelab import STEP, VoiceLab
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key
from hearthglyph.term.sound import RATE, Player, Sound, muffled, read_wav, render, wav
from hearthglyph.term.voice import VOICES, Sample, Speech, Talker, Voice, blip, speak


def crossings(samples) -> int:
    return sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))


def peak(samples) -> float:
    return max(abs(v) for v in samples)


def test_voices_and_blips():
    assert blip("a") == blip("A") and blip("a").sustain > blip("t").sustain                # vowels a touch longer
    assert blip("a", VOICES["child"]).freq > blip("a", VOICES["beast"]).freq
    assert len({blip(c).freq for c in "abcdefgh"}) > 2 and blip("a").name == "blip"
    for bad in ({"pitch": 10}, {"speed": 5}, {"size": 3}, {"robot": 2}):
        with pytest.raises(HearthValueError):
            Voice(**bad)


def test_a_talker_blips_as_the_text_types_out():
    heard = []
    now = [0.0]
    t = Talker(Player(command=heard.append, enabled=True, clock=lambda: now[0]), "hero", every=2)
    assert t.typed("He") == 1 and t.typed("Hello") == 2                         # every second letter: H, l, o
    now[0] = 1
    assert t.typed("Hello, there") == 2 and t.typed("Hello, there") == 0          # h and r of "there"
    assert t.typed("New") == 2                                                    # a new line starts again: N, w
    assert t.say("Hi") and len(heard) == 8


def test_the_made_voice_speaks():
    hi = speak("Hello there.", "hero")
    assert 0.5 * RATE < len(hi) < 3 * RATE and 0.3 < peak(hi) <= 1
    assert len(speak("Hello there.", Voice(speed=2))) < len(hi) * 0.7               # faster, shorter
    assert crossings(speak("ooo", "child")) > crossings(speak("ooo", "beast"))     # higher voice
    assert list(speak("Hello there.")) == list(hi)                                  # the same each time
    robot, plain = speak("Halt", "robot"), speak("Halt", Voice(110, 0.9))
    assert list(robot) != list(plain)
    asked = speak("Are you there?")
    told = speak("Are you there.")
    def tail(s):                                                                    # the last quarter second voiced
        last = max(i for i, v in enumerate(s) if abs(v) > 0.05)
        return crossings(muffled(s[last - int(0.3 * RATE):last], 200))           # the buzz's own pitch
    assert tail(asked) > tail(told)                                                 # a question rises
    assert len(speak("")) == int(0.1 * RATE) and len(speak("x" * 1000)) < 60 * RATE
    s = Speech("Halt!", "robot")
    assert s.length == pytest.approx(len(s.render()) / RATE) and s.key() != Speech("Halt!").key()
    heard = []
    assert Player(command=heard.append, enabled=True).play(s) and read_wav(heard[0])[0]


def recording(tmp_path, stereo=False):
    tone = render(Sound(wave="sine", freq=330, attack=0, sustain=0.5, release=0, volume=0.4))
    quiet = [0.0] * int(0.2 * RATE)
    path = tmp_path / "line.wav"
    path.write_bytes(wav(quiet + list(tone) + quiet, pan=0.0 if stereo else None))
    return path


def test_a_recording_edited(tmp_path):
    s = Sample.load(recording(tmp_path))
    assert s.name == "line" and s.length == pytest.approx(0.9, abs=0.001)
    assert Sample.load(recording(tmp_path, stereo=True)).length == pytest.approx(0.9, abs=0.001)
    cut = s.trim_silence()
    assert cut.length == pytest.approx(0.5, abs=0.01)
    assert s.trimmed(0.1, 0.3).length == pytest.approx(0.2, abs=0.001)
    with pytest.raises(HearthValueError):
        s.trimmed(0.5, 0.2)
    assert peak(cut.normalised().samples) == pytest.approx(0.95, abs=0.01) and peak(cut.louder(10).samples) == 1
    up = cut.pitched(12)
    assert up.length == pytest.approx(0.25, abs=0.01) and crossings(up.samples) == pytest.approx(
        crossings(cut.samples), rel=0.05)                                           # same cycles, half the time
    assert cut.reversed().samples == cut.samples[::-1]
    assert cut.faded(0.1, 0.1).samples[0] == 0 and cut.robot(1).samples != cut.samples
    assert peak(cut.radio().samples) > 0.05 and cut.in_room("hall").length > cut.length + 0.5
    out = tmp_path / "out.wav"
    cut.normalised().save(out)
    assert Sample.load(out).length == pytest.approx(cut.length, abs=0.001)
    heard = []
    p = Player(command=heard.append, enabled=True, folder=tmp_path / "c")
    assert p.play(cut) and p.play(Sample(cut.samples, 11025, "slow"))
    assert len(read_wav(heard[1])[0]) == pytest.approx(2 * len(cut.samples), abs=2)     # made at the player's rate
    (tmp_path / "bad.wav").write_bytes(b"RIFF....nope")
    with pytest.raises(CorruptSaveError):
        Sample.load(tmp_path / "bad.wav")


def test_the_voice_lab_tries_voices(monkeypatch):
    heard = []
    lab = VoiceLab(player=Player(command=heard.append, enabled=True))
    app = App(lab, headless=(80, 20))
    app.step(dt=0)
    app.feed(Key("right"))
    app.feed(Key("space"))
    app.step(dt=0)
    assert lab.speaker == "elder" and len(heard) == 1
    app.feed(Key("enter"))
    for _ in range(30):
        app.step(dt=0.1)
    assert lab.typing is None and len(heard) > 5                                 # blips as it typed out
    assert "elder" in app.snapshot()
    asked = {}
    monkeypatch.setattr("hearthglyph.bench.voicelab.ask_text",
                        lambda app, title, hint, then, value="": asked.update(then=then))
    app.feed(Key("a"))
    app.step(dt=0)
    asked["then"]("Well met.")
    assert lab.line == "Well met."


def test_the_voice_lab_edits_a_recording(tmp_path, monkeypatch):
    path = recording(tmp_path)
    scene, title = _scene("voices", build_parser().parse_args(["voices", str(path)]))
    assert isinstance(scene, VoiceLab) and title == "voice lab" and scene.sample is not None
    heard = []
    lab = VoiceLab(path, player=Player(command=heard.append, enabled=True, folder=tmp_path / "c"))
    app = App(lab, headless=(80, 20))
    app.step(dt=0)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
        app.step(dt=0)
    press("right", "right", "shift+left")
    assert lab.start == pytest.approx(2 * STEP) and lab.end == pytest.approx(0.9 - STEP)
    press("space")
    assert len(read_wav(heard[0])[0]) == pytest.approx((0.9 - 3 * STEP) * RATE, abs=2)
    press("t")
    assert lab.sample.length == pytest.approx(0.9 - 3 * STEP, abs=0.001) and lab.start == 0 and lab.dirty
    press("s", "n", "]")
    assert lab.sample.length == pytest.approx(0.5 / 2 ** (1 / 12), abs=0.01)
    for k in ("r", "o", "b", "e", "f"):
        press(k)
    assert len(lab.history) == 9
    press("ctrl+z")
    assert len(lab.history) == 8
    asked = {}
    monkeypatch.setattr("hearthglyph.bench.voicelab.ask_text",
                        lambda app, title, hint, then, value="": asked.update(then=then, value=value))
    press("ctrl+s")
    assert asked["value"].endswith("line-edited.wav")
    asked["then"](str(tmp_path / "done.wav"))
    assert (tmp_path / "done.wav").exists() and not lab.dirty
    assert "marks" in app.snapshot()
    bad = VoiceLab(tmp_path / "missing.wav")
    assert bad.sample is None and bad.error
