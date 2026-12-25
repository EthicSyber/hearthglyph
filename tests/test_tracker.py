import json

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.tracker import Clip, Tracker, note_name
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key, Mouse
from hearthglyph.term.music import INSTRUMENTS, MIX, Music, Song, load_song, parse_cell, save_song
from hearthglyph.term.sound import Player, Sound


def song(**kw):
    return Song(title="t", bpm=120, patterns={"A": [["C5", "E4", "C3", "kick"], ["", "", "", "hat"],
                                                     ["G4 bell 5", "", "", "snare"], ["off", "", "", "hat"]]},
                order=["A", "A"], **kw)


def test_cells_are_read():
    kit = INSTRUMENTS
    assert parse_cell("", "lead", kit).kind == "empty" and parse_cell("off", "lead", kit).kind == "off"
    c = parse_cell("C#4 bass 6", "lead", kit)
    assert c.kind == "note" and c.instrument == "bass" and c.volume == 6 and round(c.freq, 1) == 277.2
    assert parse_cell("kick", "lead", kit).freq is None and parse_cell("A4", "lead", kit).instrument == "lead"
    for bad in ("H4", "C4 tuba", "C4 bass 0", "off now", "C4 bass 5 5"):
        with pytest.raises(HearthValueError):
            parse_cell(bad, "lead", kit)


def test_a_song_plays_in_order_and_holds_its_notes():
    s = song()
    assert s.row_seconds == 0.125 and s.length == 1.0 and len(s.rows()) == 8
    notes = s.notes()
    lead = [n for n in notes if n[3] == 0]
    assert [round(n[0], 3) for n in lead] == [0.0, 0.25, 0.5, 0.75]
    assert round(lead[0][1], 3) == 0.25 and lead[0][2].sustain > 0.2        # held until the next note
    assert lead[1][2].volume == pytest.approx(INSTRUMENTS["bell"].volume * 5 / 9 * MIX)
    bass = [n for n in notes if n[3] == 2]
    assert round(bass[0][1], 3) == 0.5                                          # until the pattern comes round
    kicks = [n for n in notes if n[3] == 3 and n[2].wave == "sine"]
    assert all(k[2].sustain == INSTRUMENTS["kick"].sustain for k in kicks)     # a drum plays its own length
    samples = s.render()
    assert len(samples) == 22050 and max(abs(v) for v in samples) > 0.1
    assert len(s.render(start=4)) == 22050 // 2                               # the second time through


def test_songs_are_checked_and_kept(tmp_path):
    with pytest.raises(HearthValueError):
        Song(patterns={"A": [["C4", ""]]})                                       # a cell for each channel
    with pytest.raises(HearthValueError):
        Song(patterns={"A": [["C4", "", "", ""]]}, order=["B"])
    with pytest.raises(HearthValueError):
        Song(bpm=1000)
    s = song(instruments={"buzz": Sound(wave="saw", sustain=0, release=0.1)})
    s.patterns["A"][1][1] = "D4 buzz"
    s.check()
    path = tmp_path / "s.json"
    save_song(path, s)
    back = load_song(path)
    assert back == s and back.key() == s.key() and back.instruments["buzz"].wave == "saw"
    path.write_text(json.dumps({"format": "hearthglyph-song", "channels": ["a"], "defaults": ["lead"],
                                "patterns": {"A": [["Q9"]]}, "order": ["A"]}), encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        load_song(path)


def test_music_loops_under_a_game():
    now = [0.0]
    played = []
    m = Music(Player(command=played.append, enabled=True), clock=lambda: now[0])
    s = song()
    assert m.play(s) and m.playing and len(played) == 1
    m.play(s)
    assert len(played) == 1                                                      # the same song carries on
    now[0] = 0.5
    m.update()
    assert len(played) == 1 and m.at() == 0.5
    now[0] = 1.0
    m.update()
    assert len(played) == 2 and m.rounds == 2                                    # round again
    s2 = song()
    s2.loop = False
    m.play(s2.__class__(**{**s2.__dict__, "title": "other"}))
    now[0] = 5.0
    m.update()
    assert not m.playing
    m.play(s)
    m.stop()
    assert not m.playing


def test_writing_with_the_piano():
    played = []
    t = Tracker(player=Player(command=played.append, enabled=True), clock=lambda: 0.0)
    app = App(t, headless=(100, 30))
    app.step(dt=0)
    assert note_name(0, 4) == "C4" and note_name(13, 4) == "C#5"
    for k in ("z", "x", "q"):
        app.feed(Key(k))
        app.step(dt=0)
    assert [r[0] for r in t.rows[:3]] == ["C4", "D4", "C5"] and t.row == 3 and len(played) == 3
    app.feed(Key("1"))
    app.step(dt=0)
    assert t.rows[3][0] == "off"
    t.row = 0
    for k in ("0", "0", "0"):                                                    # lead → square → soft → bell
        app.feed(Key(k))
    app.feed(Key("c"))
    app.step(dt=0)
    assert t.instrument == "bell" and t.rows[0][0] == "E4 bell"
    t.row = 0
    app.feed(Key(","))
    app.step(dt=0)
    assert t.rows[0][0] == "E4 bell 8"
    app.feed(Key("backspace"))
    app.step(dt=0)
    assert t.rows[0][0] == ""
    app.feed(Key("ctrl+z"))
    app.feed(Key("ctrl+z"))
    app.step(dt=0)
    assert t.rows[0][0] == "E4 bell"
    app.feed(Key("tab"))
    app.step(dt=0)
    assert t.instrument == "soft"                                                # the harmony's own
    app.feed(Key("0"))
    app.feed(Key("k"))
    app.step(dt=0)
    assert t.song.defaults[1] == "bell"
    app.feed(Mouse(16 + 4 + 2 * 13 + 1, 3 + 5, "left", "press"))                 # the bass, row 5
    app.step(dt=0)
    assert (t.channel, t.row) == (2, 5)


def test_the_order_and_playing():
    now = [10.0]
    played = []
    t = Tracker(player=Player(command=played.append, enabled=True), clock=lambda: now[0])
    app = App(t, headless=(100, 30))
    app.step(dt=0)
    app.feed(Key("o"))
    app.feed(Key("k"))                                                           # a copy of A after it
    app.step(dt=0)
    assert t.song.order == ["A", "B", "A"] and t.at == 1 and t.song.patterns["B"] == t.song.patterns["A"]
    app.feed(Key("i"))
    app.step(dt=0)
    assert t.song.order == ["A", "B", "C", "A"] and not any(c for r in t.song.patterns["C"] for c in r)
    app.feed(Key("x"))
    app.step(dt=0)
    assert t.song.order == ["A", "B", "A"] and "C" not in t.song.patterns
    app.feed(Key("left"))
    app.step(dt=0)
    assert t.song.order == ["A", "B", "B"]                                     # the last place now plays B
    app.feed(Key("o"))
    t.at, t.row = 1, 2
    app.feed(Key("enter"))                                                       # from here on
    app.step(dt=0)
    assert t.playing is not None and len(played) == 1
    assert t.head() == ("B", 2)
    now[0] += t.song.row_seconds * 3
    assert t.head() == ("B", 5)
    app.feed(Key(" "))
    app.step(dt=0)
    assert t.playing is None
    clip = Clip(t.song, t.song.order, 4)
    assert clip.length == pytest.approx((48 - 4) * t.song.row_seconds)


def test_saving_writing_a_wav_and_the_command(tmp_path):
    path = tmp_path / "tune.json"
    t = Tracker(path, player=Player(command=lambda p: None, enabled=True))
    app = App(t, headless=(100, 30))
    app.step(dt=0)
    t.set_tempo("150")
    t.set_length("8")
    t.set_tempo("nonsense")
    assert t.song.bpm == 150 and len(t.rows) == 8
    sound = tmp_path / "zap.json"
    sound.write_text(json.dumps(Sound(wave="saw", sustain=0, release=0.1).to_data()), encoding="utf-8")
    t.bring_in(str(sound))
    assert "zap" in t.song.instruments and t.instrument == "zap"
    t._save(path)
    assert load_song(path).bpm == 150 and not t.dirty
    t.export(tmp_path / "tune.wav")
    assert (tmp_path / "tune.wav").read_bytes()[:4] == b"RIFF"
    scene, name = _scene("tracker", build_parser().parse_args(["tracker", str(path)]))
    assert isinstance(scene, Tracker) and name == "tracker" and scene.song.bpm == 150


def test_the_games_songs_and_their_music(tmp_path, monkeypatch):
    from hearthglyph.engine.settings import GameSettings
    from hearthglyph.games import options
    from hearthglyph.games.title import TitleScene
    for name in set(options.SONG_FOR.values()):
        s = options.song(name)
        assert 15 < s.length < 60 and s.loop, name
        samples = s.render()
        assert max(abs(v) for v in samples) < 0.999, name                    # nothing clips
    played = []
    settings = GameSettings(folder=tmp_path)
    now = [0.0]
    settings.music = Music(Player(command=played.append, enabled=True), clock=lambda: now[0])
    monkeypatch.setattr(options, "_shared", settings)
    t = TitleScene()
    app = App(t, headless=(84, 30))
    app.step(dt=0)
    app.wait_until(lambda: played, timeout=10)
    m = settings.music
    assert m.playing and m.song.title == "Ember" and len(played) == 1
    assert m.volume == settings.volume("music")
    t.menu.index = [i.value for i in t.menu.items].index("banners")
    app.feed(Key("enter"))
    app.step(dt=0)
    app.wait_until(lambda: len(played) == 2, timeout=10)
    assert m.song.title == "The white banners"
    now[0] = m.song.length + 0.1
    app.wait_until(lambda: len(played) == 3, timeout=5)                         # round again
    m.set_volume(0.2)
    assert len(played) == 4 and m.volume == 0.2                                 # again, quieter
    options.stop_music()
    assert not m.playing


def test_effects_in_cells():
    from hearthglyph.term.music import effect_text, parse_effect, transpose
    c = parse_cell("C4 bass 6 /12 ~3 +4,7", "lead", INSTRUMENTS)
    assert c.volume == 6 and c.effects == (("slide", 12), ("vibrato", 3), ("chord", (4, 7)))
    assert parse_cell("E4 \\5 ~", "lead", INSTRUMENTS).effects == (("slide", -5), ("vibrato", 5))
    for word in ("/7", "\\5", "~", "~3", "+4,7"):
        assert effect_text(parse_effect(word)) == word
    for bad in ("C4 /30", "C4 ~0", "C4 +", "C4 +1,2,3,4,5", "/7", "kick ~x"):
        with pytest.raises(HearthValueError):
            parse_cell(bad, "lead", INSTRUMENTS)
    s = Song(patterns={"A": [["C4 /12", "E4 ~", "C3 +7,12", "kick \\12"], ["", "", "", ""]]})
    notes = {ch: note for _, _, note, ch in s.notes()}
    assert notes[0].slide > 0 and notes[1].vibrato[0] > 0 and notes[2].chord == (0, 7, 12) and notes[3].slide < 0
    held = notes[0]
    end = held.freq + held.slide * held.length
    assert end == pytest.approx(2 * held.freq, rel=0.01)                          # an octave up by the end
    assert transpose("Eb3 bass 6 /2", 13) == "E4 bass 6 /2" and transpose("B8", 3) == "B8"
    assert transpose("kick", 2) == "kick" and transpose("off", 1) == "off" and transpose("", 5) == ""
    plain = Song(patterns={"A": [["C4", "", "", ""]]})
    assert plain.key() == Song(patterns={"A": [["C4", "", "", ""]]}).key()


def test_the_block_paste_transpose_and_effects_keys(monkeypatch):
    t = Tracker(player=Player(command=lambda p: None, enabled=True), clock=lambda: 0.0)
    app = App(t, headless=(110, 30))
    app.step(dt=0)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
        app.step(dt=0)
    first = [list(r) for r in t.rows[:4]]
    press("M", "down", "down", "down")
    assert t.block() == (0, 3)
    press("C")
    assert t.clip == first and t.mark is None and t.block() == (3, 3)
    t.row = 8
    press("V")
    assert t.rows[8:12] == first
    t.row = 14
    press("V")
    assert t.rows[14:16] == first[:2] and len(t.rows) == 16                       # cut off at the end
    t.row = 8
    press("]")
    assert t.rows[8][0] == "C#5" and t.rows[8][1] == "E4"                         # only the cursor's note
    press("M", "down", "}")
    assert t.rows[8][0] == "C#6" and t.rows[9][3] == "hat" and t.rows[8][2] == "C4"
    press("M", "X")                                                               # a mark, the row cut
    assert t.rows[9] == ["", "", "", ""] and t.clip == [["", "", "", "hat"]]
    t.row, t.channel = 0, 0
    asked = {}
    monkeypatch.setattr("hearthglyph.bench.tracker.ask_text", lambda app, title, hint, then, value="": asked.update(
        title=title, then=then, value=value))
    press(";")
    asked["then"]("/7 ~")
    assert t.rows[0][0] == "C5 /7 ~"
    press(";")
    assert asked["value"] == "/7 ~"
    asked["then"]("+4,7")
    assert t.rows[0][0] == "C5 +4,7"
    press(",")
    assert t.rows[0][0] == "C5 8 +4,7"                                            # quieter, the effect kept
    asked["then"]("/99")
    assert t.rows[0][0] == "C5 8 +4,7"                                            # not an effect: unchanged
    t.row = 1
    asked["then"]("~")
    assert t.rows[1][0] == ""                                                     # no note here


def test_editing_an_instrument_in_the_sound_maker():
    from hearthglyph.bench.soundmaker import SoundMaker
    t = Tracker(player=Player(command=lambda p: None, enabled=True), clock=lambda: 0.0)
    app = App(t, headless=(110, 30))
    app.step(dt=0)
    app.feed(Key("I"))
    app.step(dt=0)
    maker = app.stack[-1]
    assert isinstance(maker, SoundMaker) and maker.sound.wave == INSTRUMENTS["lead"].wave
    maker.set(maker.sound.with_(wave="saw"), play=False)
    app.feed(Key("q"))
    app.step(dt=0)
    assert app.stack[-1] is t and t.song.instruments["lead"].wave == "saw" and t.dirty
    assert t.song.kit["lead"].wave == "saw" and t.song.instruments["lead"].name == "lead"
    app.feed(Key("I"))
    app.step(dt=0)
    app.feed(Key("q"))                                                            # nothing changed: nothing kept
    app.step(dt=0)
    assert len(t.undo) == 1
