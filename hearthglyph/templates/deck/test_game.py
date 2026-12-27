"""Tests for __TITLE__: the deck is sound, every picture is there, and a whole climb plays through."""
from backdrop import wood
from game import check, deck, game, pictures

from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas


def test_the_deck_reads_and_every_picture_is_there():
    assert check() == []
    cat = deck()
    assert cat.starter and cat.encounters["boss"]


def test_every_picture_uses_its_own_colours():
    for name, frames in pictures().items():
        for rows, palette in frames:
            assert rows, name
            assert all(k == "." or k in palette for row in rows for k in row), name


def test_the_backdrop_draws_at_any_size():
    for w, h in ((0, 0), (1, 1), (30, 10), (200, 90)):
        wood(PixelCanvas(w, h), 2.5)


def test_a_whole_climb_plays_through(tmp_path):
    scene = game(seed=3, folder=tmp_path, music=False)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)

    def press(key):
        app.feed(Key(key))
        app.step(dt=0.05)
    press("enter")                                   # begin
    for _ in range(4000):
        if scene.state == "end":
            break
        if scene.state == "battle":
            b = scene.run.battle
            if scene.queue:
                press("enter")
            elif b.over:
                app.step(dt=0.4)
            else:
                playable = [i for i in range(len(b.hand)) if b.can_play(i)]
                if playable:
                    scene.sel = playable[0]
                    press("enter")
                    if scene.target is not None:
                        press("enter")
                else:
                    press("e")
        elif scene.state in ("shop", "forge", "shrine"):
            press("escape")                          # walk on
        else:
            press("enter")
    assert scene.state == "end" and scene.result in ("won", "lost")
