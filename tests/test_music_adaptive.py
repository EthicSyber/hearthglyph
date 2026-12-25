"""Music that follows a game: intros, layers, changes on the beat or bar, and stingers."""
import pytest

from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term.music import Music, Song
from hearthglyph.term.sound import RATE, Player, Sound, read_wav


def adaptive(**kw):
    """Four channels, 120 bpm: a bar is 2 seconds, a pattern of 8 rows (2 a beat) one bar."""
    row = ["C5", "E4", "C3", "kick"]
    return Song(title=kw.pop("title", "a"), bpm=120, rows_per_beat=2,
                patterns={"I": [["G5", "", "", "snare"]] + [["", "", "", ""]] * 7,
                          "A": [row] + [["", "", "", "hat"]] * 7},
                order=["A", "A"], intro=kw.pop("intro", ["I"]),
                layers={"calm": ["lead", "bass"], "full": ["lead", "harmony", "bass", "drums"]}, **kw)


def rig(tmp_path):
    now = [0.0]
    played, stung = [], []
    m = Music(Player(command=played.append, enabled=True, folder=tmp_path), clock=lambda: now[0],
              stings=Player(command=stung.append, enabled=True, folder=tmp_path / "st"))
    return m, now, played, stung


def test_intros_beats_and_layers_are_part_of_a_song(tmp_path):
    s = adaptive()
    assert s.length == 4 and s.intro_length == 2 and s.bar_seconds == 2 and s.beat_seconds == 0.5
    assert s.opening().order == ["I", "A", "A"] and s.opening().length == 6 and not s.opening().loop
    calm = s.only("calm")
    assert all(row[1] == "" and row[3] == "" for row in calm.patterns["A"]) and calm.patterns["A"][0][0] == "C5"
    assert s.only(None) is s and s.only(["drums"]).patterns["A"][0] == ["", "", "", "kick"]
    back = Song.from_data(s.to_data())
    assert back == s and back.key() == s.key()
    plain = Song(title="p", patterns={"A": [["C4", "", "", ""]]})
    assert not {"intro", "beats", "layers"} & set(plain.to_data())             # older songs keep their keys
    for bad in ({"intro": ["Z"]}, {"layers": {"x": ["tuba"]}}, {"beats": 0}):
        with pytest.raises(HearthValueError):
            Song(patterns={"A": [["", "", "", ""]]}, **bad)
    with pytest.raises(HearthValueError):
        s.only("loud")
    with pytest.raises(CorruptSaveError):
        Song.from_data({**s.to_data(), "intro": ["nowhere"]})


def test_the_intro_plays_once_then_the_loop(tmp_path):
    m, now, played, _ = rig(tmp_path)
    s = adaptive()
    m.play(s)
    assert len(read_wav(played[0])[0]) == 6 * RATE                               # intro and the order
    now[0] = 5.9
    m.update()
    assert len(played) == 1
    now[0] = 6.0
    m.update()
    assert len(played) == 2 and len(read_wav(played[1])[0]) == 4 * RATE and m.rounds == 2
    now[0] = 10.0
    m.update()
    assert len(played) == 3 and played[2] == played[1]                           # the loop, kept


def test_layers_come_and_go_from_where_the_song_is(tmp_path):
    m, now, played, _ = rig(tmp_path)
    s = adaptive()
    m.play(s, layer="calm")
    assert m.current.patterns["A"][0][3] == ""                                   # no drums yet
    now[0] = 2.25
    m.layer("full")
    assert len(played) == 2 and m.at() == pytest.approx(2.25) and m.layer_name == "full"
    assert len(read_wav(played[1])[0]) == pytest.approx((6 - 2.25) * RATE, abs=2)
    m.layer("full")
    assert len(played) == 2
    m.layer("calm", on="bar")
    now[0] = 3.0
    m.update()
    assert len(played) == 2 and m.layer_name == "full"                           # waiting for the bar
    now[0] = 4.0
    m.update()
    assert len(played) == 3 and m.layer_name == "calm" and m.at() == pytest.approx(4.0)
    with pytest.raises(HearthValueError):
        m.layer("loud")


def test_changing_song_on_the_beat_bar_or_end(tmp_path):
    m, now, played, _ = rig(tmp_path)
    first, second = adaptive(), adaptive(title="b", intro=[])
    m.play(first)
    now[0] = 0.7
    assert m.next("beat") == 1.0 and m.next("bar") == 2.0 and m.next("end") == 6.0 and m.next("now") == 0.7
    with pytest.raises(HearthValueError):
        m.next("soon")
    m.play(second, on="bar")
    m.update()
    assert m.song is first and len(played) == 1
    now[0] = 2.0
    m.update()
    assert m.song is second and len(played) == 2 and m.at() == 0
    m.play(first, on="end")
    now[0] = 5.99
    m.update()
    assert m.song is second
    now[0] = 6.0
    m.update()
    assert m.song is first and m.rounds == 1                                     # its intro again
    m.play(second, on="bar")
    m.stop()
    now[0] = 9
    m.update()
    assert not m.playing                                                         # stop forgets what was waiting


def test_stingers_land_on_the_beat_with_the_music_ducked(tmp_path):
    m, now, played, stung = rig(tmp_path)
    m.play(adaptive())
    fanfare = Sound(wave="square", freq=880, sustain=0.6, release=0.2, name="fanfare")
    now[0] = 0.2
    m.sting(fanfare)
    assert stung == []
    now[0] = 0.5
    m.update()
    assert len(stung) == 1 and m.share() == 0.5                                  # on the beat, music under it
    m.update()
    assert len(played) == 2 and m.at() == pytest.approx(0.5)                     # the duck heard from where it was
    now[0] = 1.31
    m.update()
    assert m.share() == 1 and len(played) == 3
    m.sting(fanfare, on="now", duck=1)
    assert len(stung) == 2 and m.share() == 1
    m.stop()
    m.sting("coin", on="bar")                                                    # nothing playing: at once
    assert len(stung) == 3
