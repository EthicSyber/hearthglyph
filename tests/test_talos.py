"""Hearth Kingdom: Lady Talos: every path of the story, every picture and sound it asks for."""
import pytest

from hearthglyph.engine.novel import Choice, Ending, Line, Reading, check_story
from hearthglyph.games import talos as game
from hearthglyph.games.options import SONGS
from hearthglyph.games.talos_art import BACKGROUNDS, CAST, FRAMES, H, PALETTE, TALL, W, art
from hearthglyph.term import App, Key
from hearthglyph.term.pixels import PixelCanvas
from hearthglyph.term.sound import SOUNDS
from hearthglyph.term.voice import VOICES


def every_path(story):
    found = {}

    def walk(path):
        r = Reading(story)
        x = r.next()
        i = 0
        while True:
            while isinstance(x, Line):
                x = r.next()
            if isinstance(x, Ending):
                found.setdefault(x.name, path)
                return
            if i < len(path):
                x = r.choose(path[i])
                i += 1
                continue
            for k in range(len(x.options)):
                walk(path + [k])
            return
    walk([])
    return found


def test_the_story_reads_cleanly_and_every_ending_can_be_reached():
    st = game.story()
    assert check_story(game.STORY.read_text("utf-8")) == []
    assert st.title == "Hearth Kingdom: Lady Talos" and "talos" in st.cast and "vlad" in st.cast
    found = every_path(st)
    assert set(found) == {"held", "breakout", "light", "taken"} == set(st.endings)
    assert st.endings["taken"] == "Queen of the void"
    assert 1800 < st.words() < 3500                                # ten minutes or so


def test_everything_the_story_asks_for_is_there():
    st = game.story()
    a = art()
    voices = {c.voice for c in st.cast.values()}
    assert voices <= set(VOICES)
    for steps in st.scenes.values():
        for s in steps:
            if s.kind == "bg":
                assert s.args[0] in BACKGROUNDS, s.args[0]
            elif s.kind == "sound":
                assert s.args[0] in SOUNDS, s.args[0]
            elif s.kind == "music":
                assert (SONGS / f"{s.args[0]}.json").exists(), s.args[0]
            elif s.kind == "show":
                who, mood, _ = s.args
                assert (who, mood) in a.portraits or not mood, (who, mood)
            elif s.kind == "say" and s.args[1]:
                assert (s.args[0], s.args[1]) in a.portraits, s.args[:2]


@pytest.mark.parametrize("who", sorted(CAST))
def test_every_portrait_is_drawn_full_size_in_the_palette(who):
    draw, moods = CAST[who]
    for mood in ("",) + moods:
        rows = draw(mood)
        assert len(rows) == (TALL if who == "talos" else H) and all(len(r) == W for r in rows)
        used = set("".join(rows)) - {"."}
        assert used <= set(PALETTE), used - set(PALETTE)
        assert len(used) > 6


def test_her_blade_flickers_and_vlad_wears_his_patch():
    a = art()
    frames = a.portraits[("talos", "grim")]
    assert isinstance(frames, list) and len(frames) == FRAMES
    assert len({f[0] for f in frames}) == FRAMES                          # every frame's flames differ
    assert a.portrait("talos", "grim", 0.0) != a.portrait("talos", "grim", 1 / a.fps)
    face = "".join(a.portrait("vlad", "cold")[0][11:16])
    assert "O" in face and "I" not in face                               # one violet eye; the patch, no pink


@pytest.mark.parametrize("name", sorted(BACKGROUNDS))
def test_every_background_draws_at_any_size_and_moves(name):
    for w, h in ((40, 20), (160, 70)):
        c = PixelCanvas(w, h)
        BACKGROUNDS[name](c, 0.0)
        first = list(c.px)
        assert sum(1 for p in first if p) > w * h * 0.5
        BACKGROUNDS[name](c, 2.3)


def test_the_chapter_plays_to_an_ending_and_keeps_it(tmp_path):
    scene = game.TalosScene(folder=tmp_path, music=False)
    app = App(scene, headless=(90, 28))
    app.step(dt=0.05)
    assert scene.reading.backlog[0].text.startswith("The alarms of Helms Gate")
    for _ in range(400):
        if isinstance(scene.now, Ending):
            break
        if isinstance(scene.now, Choice):
            app.feed(Key("1"))
        else:
            app.feed(Key("tab"))
        app.step(dt=0.5)
    app.step(dt=0)
    assert isinstance(scene.now, Ending) and scene.now.name in game.story().endings
    assert scene.endings_reached == [scene.now.name]
    assert "Endings found: 1 of 4" in app.snapshot()
    assert game.TalosScene.animated
