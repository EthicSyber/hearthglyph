"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.engine.novel import Choice, Ending, Reading, check_story
from hearthglyph.term import App


def _every_ending(story):
    """Read every path through the story; the endings reached."""
    found, todo = set(), [Reading(story)]
    while todo:
        r = todo.pop()
        now = r.next() if r.current is None else r.current
        while not isinstance(now, (Choice, Ending)):
            now = r.next()
        if isinstance(now, Ending):
            found.add(now.name)
            continue
        here = r.save()
        for i in range(len(now.options)):
            branch = Reading(story)
            branch.load(here)
            branch.choose(i)
            todo.append(branch)
    return found


def test_the_story_reads_cleanly_and_every_ending_can_be_reached():
    assert check_story(game.STORY.read_text("utf-8")) == []
    story = game.story()
    assert _every_ending(story) == set(story.endings)


def test_the_spanish_translation_is_complete_and_reads_to_every_ending():
    from hearthglyph.engine.translation import check_translation, load_translation
    tr = load_translation(game.HERE / "story.es.story")
    assert tr.language == "es"
    assert check_translation(game.story(), tr) == []        # every line translated, every {flag} kept
    es = game.story("es")
    assert list(es.scenes) == list(game.story().scenes) and _every_ending(es) == set(es.endings)
    assert es.cast["wren"].name and es.endings["keeper"] != game.story().endings["keeper"]


def test_everything_the_story_names_is_drawn():
    story, art = game.story(), game.art()
    for steps in story.scenes.values():
        for s in steps:
            if s.kind == "bg":
                assert s.args[0] in art.backgrounds, f"no background called {s.args[0]!r}"
            elif s.kind == "show":
                who, mood, _ = s.args
                assert art.portrait(who, mood or ""), f"no portrait for {who} {mood}".strip()


def test_every_background_draws_at_any_size():
    from hearthglyph.term.pixels import PixelCanvas
    for name, draw in game.BACKGROUNDS.items():
        for w, h in ((20, 10), (90, 44), (161, 61)):
            c = PixelCanvas(w, h)
            for t in (0.0, 1.3, 7.9):
                draw(c, t)
            assert any(c.get(x, y) for x in range(w) for y in range(h)), name


def test_the_story_plays_to_an_ending(tmp_path):
    reader = game.Reader(folder=tmp_path, music=False)
    app = App(reader, headless=(90, 28))
    app.step(dt=0)
    assert game.story().cast["wren"].name in app.snapshot() or reader.now is not None
    for _ in range(200):
        if isinstance(reader.now, Ending):
            break
        reader.shown_chars = 1e9
        if isinstance(reader.now, Choice):
            reader.choose(0)
        else:
            reader.advance()
        app.step(dt=0.1)
    assert isinstance(reader.now, Ending)
