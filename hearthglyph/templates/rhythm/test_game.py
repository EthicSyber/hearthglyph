"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.games.beat import DIFFICULTIES, BeatScene, chart
from hearthglyph.term import App, Key
from hearthglyph.term.music import Music
from hearthglyph.term.sound import Player


def test_every_song_can_be_played():
    found = game.songs()
    assert len(found) >= 2
    for s in found:
        counts = [len(chart(s, d)) for d in DIFFICULTIES]
        assert 0 < counts[0] <= counts[1] <= counts[2], s.title
        assert max(abs(v) for v in s.render()) < 1, s.title              # nothing clips


def test_a_perfect_play_gets_an_s():
    now = [0.0]
    music = Music(Player(command=lambda p: None, enabled=True), clock=lambda: now[0])
    path = game.song_files()[0]
    scene = BeatScene(f"{game.GAME}-{path.stem}", "normal", music, song=game.songs()[0])
    app = App(scene, headless=(80, 26))
    app.step(dt=2.0)                                                     # the lead-in
    for note in list(scene.notes):
        now[0] = note.at
        app.feed(Key("dfjk"[note.lane]))
        app.step(dt=0)
    now[0] = scene.song.length + 1
    app.step(dt=0.1)
    assert scene.finished and scene.judge.counts["miss"] == 0 and "Grade S" in app.snapshot()
    assert game.best(path, "normal") == scene.judge.score                # the best is kept


def test_the_menu_plays_a_song_and_opens_the_tracker():
    t = game.Title()
    app = App(t, headless=(80, 26))
    app.step(dt=0)
    assert "First light" in app.snapshot()
    app.feed(Key("right"))
    app.step(dt=0)
    assert DIFFICULTIES[t.difficulty] == "hard"
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, BeatScene) and app.scene.difficulty == "hard"
    app.feed(Key("escape"))
    app.step(dt=0)
    assert app.scene is t
    app.feed(Key("t"))
    app.step(dt=0)
    assert type(app.scene).__name__ == "Tracker"
