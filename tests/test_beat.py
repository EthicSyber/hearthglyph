"""Ember Beat, the rhythm game, and the step sequencer."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.sequencer import ROWS, STEPS, Sequencer, beat_song
from hearthglyph.errors import HearthValueError
from hearthglyph.games.beat import (DIFFICULTIES, LEAD_IN, SONGS, WINDOWS, BeatMenu, BeatScene, Judge, Note, chart,
                                    grade)
from hearthglyph.games.options import song
from hearthglyph.term import App, Key
from hearthglyph.term.music import Music, Song, load_song
from hearthglyph.term.sound import Player


def quiet_music(now):
    return Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0])


def test_charts_come_from_the_songs():
    for name, _ in SONGS:
        s = song(name)
        easy, normal, hard = (chart(s, d) for d in DIFFICULTIES)
        assert 0 < len(easy) <= len(normal) <= len(hard), name
        assert all(0 <= n.lane < 4 and 0 <= n.at < s.length for n in hard)
        assert len({round(n.at / s.beat_seconds) for n in easy}) == len(easy)        # one note a beat at most
        assert all(abs(n.at / s.beat_seconds - round(n.at / s.beat_seconds)) < 1e-3 for n in easy)
    s = Song(patterns={"A": [["C5", "", "", "kick"], ["", "", "", "snare"], ["C4", "", "", ""], ["", "", "", "hat"]]})
    lanes = [(n.lane, round(n.at, 3)) for n in chart(s, "hard")]
    assert lanes == [(0, 0.0), (2, 0.0), (3, 0.125), (1, 0.25)]                    # kick, high, snare, low
    with pytest.raises(ValueError):
        chart(s, "brutal")


def test_the_judge_scores_combos_and_misses():
    notes = [Note(1.0, 0), Note(2.0, 1), Note(3.0, 2), Note(4.0, 3)]
    j = Judge(notes)
    assert j.press(0, 1.02) == "perfect" and j.press(0, 1.02) is None             # each note once
    assert j.press(1, 2.08) == "good" and j.press(3, 2.0) is None                  # nothing near in lane 3
    assert j.pass_by(3.2) == 1 and j.combo == 0 and notes[2].hit == "miss"
    assert j.press(3, 4.13) == "ok" and j.done
    assert j.counts == {"perfect": 1, "good": 1, "ok": 1, "miss": 1} and j.best_combo == 2
    assert j.accuracy == pytest.approx((1 + 0.7 + 0.4) / 4) and j.score == 300 + 150 + 50
    assert [grade(a) for a in (0.99, 0.9, 0.8, 0.65, 0.1)] == ["S", "A", "B", "C", "D"]
    assert Judge([]).accuracy == 1 and WINDOWS[0][0] == "perfect"


def test_a_song_played_through(tmp_path):
    now = [0.0]
    m = quiet_music(now)
    s = Song(title="t", bpm=120, patterns={"A": [["C5", "", "", "kick"], ["", "", "", ""]] * 4})
    scene = BeatScene("title", "hard", m, song=s, folder=tmp_path)
    app = App(scene, headless=(70, 24))
    app.step(dt=0)
    assert not scene.started and scene.now() == pytest.approx(-LEAD_IN)
    app.step(dt=LEAD_IN)
    assert scene.started and m.playing and not m.song.loop
    notes = list(scene.notes)
    for note in notes:
        now[0] = note.at + 0.01
        app.feed(Key("dfjk"[note.lane]))
        app.step(dt=0)
    assert scene.judge.counts["perfect"] == len(notes) and scene.judge.combo == len(notes)
    assert "perfect" in app.snapshot().lower() or "PERFECT" in app.snapshot()
    now[0] = s.length + 1
    app.step(dt=0.1)
    assert scene.finished and not m.playing and "Grade S" in app.snapshot()
    from hearthglyph.term.store import Store
    best = Store("hearthglyph", kind="progress", folder=tmp_path).load("beat", default={})
    assert best["beat-title-hard"] == scene.judge.score > 0


def test_missing_everything_and_the_timing_offset(tmp_path):
    now = [0.0]
    s = Song(title="t", bpm=120, patterns={"A": [["C5", "", "", "kick"]] * 8})
    late = BeatScene("title", "normal", quiet_music(now), song=s, offset=0.1, folder=tmp_path)
    app = App(late, headless=(70, 24))
    app.step(dt=LEAD_IN)
    now[0] = 0.1                                                                   # sound arrives 0.1 s late
    assert late.now() == pytest.approx(0.0)
    now[0] = s.length + 1
    app.step(dt=0.1)
    assert late.finished and late.judge.counts["miss"] == len(late.notes) and "Grade D" in app.snapshot()


def test_the_menu_chooses_and_keeps_the_timing(tmp_path):
    menu = BeatMenu(folder=tmp_path, music=quiet_music([0.0]))
    app = App(menu, headless=(70, 24))
    app.step(dt=0)
    app.feed(Key("right"), Key("="), Key("="), Key("-"))
    app.step(dt=0)
    assert DIFFICULTIES[menu.difficulty] == "hard" and menu.offset == pytest.approx(0.01)
    assert BeatMenu(folder=tmp_path).offset == pytest.approx(0.01)                 # kept
    assert "timing +10 ms" in app.snapshot() and "The white banners" in app.snapshot()
    app.feed(Key("down"), Key("enter"))
    app.step(dt=0)
    playing = app.stack[-1]
    assert isinstance(playing, BeatScene) and playing.name == "march" and playing.difficulty == "hard"
    app.feed(Key("escape"))
    app.step(dt=0)
    assert app.stack[-1] is menu
    scene, title = _scene("beat", build_parser().parse_args(["beat", "climb", "easy"]))
    assert isinstance(scene, BeatScene) and scene.difficulty == "easy" and title == "Ember Beat"
    for bad in (["beat", "nowhere"], ["beat", "climb", "brutal"]):
        with pytest.raises(HearthValueError):
            _scene("beat", build_parser().parse_args(bad))


def test_the_sequencer_makes_a_beat(tmp_path):
    now = [0.0]
    m = quiet_music(now)
    seq = Sequencer(music=m, seed=4)
    app = App(seq, headless=(90, 16))
    app.step(dt=0)

    def press(*keys):
        for k in keys:
            app.feed(Key(k))
        app.step(dt=0)
    press("space", "right", "right", "right", "right", "space", "a")
    assert seq.grid[0][0] == 1 and seq.grid[0][4] == 2
    press("down", "down", "down", "down", "space", "]", "}")                      # the bass, a note up an octave
    assert seq.notes[4] == "C#4" and seq.grid[4][4] == 1
    s = seq.song()
    assert s.patterns["A"][0][0] == "kick 6" and s.patterns["A"][4][0] == "kick" and s.patterns["A"][4][4] == "C#4 6"
    assert s.patterns["A"][5][4] == "off" and len(s.patterns["A"]) == STEPS and s.channels[0] == "kick"
    press("enter")
    assert seq.playing and m.song.key() == s.key()
    now[0] = 0.25
    assert seq.head() == int(0.25 / s.row_seconds) % STEPS
    press("=")
    assert seq.bpm == 116 and m.song.key() == s.key() and m._queue                  # the change waits for the end
    now[0] = s.length
    app.step(dt=0)
    assert m.song.bpm == 116
    press("r")
    assert sum(map(sum, seq.grid)) > 8 and seq.grid[0][0] == 2 and seq.grid[1][4] == 2
    press("x")
    assert seq.grid[seq.row] == [0] * STEPS
    path = tmp_path / "groove.json"
    seq._save(str(path))
    back = Sequencer(path, music=quiet_music(now))
    assert back.grid == seq.grid and back.bpm == seq.bpm
    assert all(back.notes[r] == seq.notes[r] for r in range(len(ROWS)) if any(seq.grid[r]))   # empty rows: their own
    assert load_song(path).channels == [n for n, _, _ in ROWS]                       # a song the tracker opens
    press("X")
    assert sum(map(sum, seq.grid)) == 0
    press("enter")
    assert not seq.playing and not m.playing
    assert "Sequencer" in app.snapshot()
    scene, title = _scene("sequencer", build_parser().parse_args(["sequencer"]))
    assert isinstance(scene, Sequencer) and title == "sequencer"
    assert beat_song([[0] * STEPS for _ in ROWS], [n for _, _, n in ROWS], 100).bpm == 100
