"""Visual novels: stories as plain text, read with portraits, backgrounds and choices."""
import pytest

from hearthglyph.engine.novel import (Choice, Ending, Line, NovelArt, NovelScene, Reading, StoryError, check_story,
                                      condition_holds, load_story, parse_story)
from hearthglyph.term import App, Key
from hearthglyph.term.store import Store

STORY = """title: The Lantern
cast keeper = The Keeper, #ffd27a, elder
cast wren = Wren, #8ad0ff, child

# a comment
== door
bg hall
music crypt
show keeper calm left
The lamp in the hall gutters.
keeper: You came back.
show wren right
wren (worried): It nearly did.
sound thud
shake
set courage += 1
? What does Wren do?
* Tell the truth -> truth {set honest; set courage += 2}
* Say nothing -> quiet
* Show the key -> key [if found_key]

== truth
keeper: Then sit, {courage} brave steps and all.
if honest and courage >= 3 -> warm
-> quiet

== key
-> warm

== warm
flash #ffd27a
end warm By the fire

== quiet
hide all
wait 0.5
wren: ...
end cold The cold hall
"""


def read_all(r: Reading, picks=()):
    picks = list(picks)
    seen = []
    x = r.next()
    while not isinstance(x, Ending):
        seen.append(x)
        x = r.choose(picks.pop(0)) if isinstance(x, Choice) else r.next()
    return seen, x


def test_a_story_reads_its_header_scenes_and_endings():
    st = parse_story(STORY)
    assert st.title == "The Lantern" and st.start == "door" and list(st.scenes) == ["door", "truth", "key", "warm", "quiet"]
    assert st.cast["wren"].name == "Wren" and st.cast["keeper"].voice == "elder"
    assert st.endings == {"warm": "By the fire", "cold": "The cold hall"} and st.words() > 10
    assert check_story(STORY) == []


def test_reading_walks_lines_stage_choices_flags_and_endings():
    r = Reading(parse_story(STORY))
    seen, end = read_all(r, [0])
    assert seen[0] == Line("", "The lamp in the hall gutters.") and seen[1] == Line("keeper", "You came back.")
    choice = seen[3]
    assert isinstance(choice, Choice) and choice.prompt == "What does Wren do?"
    assert [o.text for o in choice.options] == ["Tell the truth", "Say nothing"]           # no key yet
    assert seen[4] == Line("keeper", "Then sit, 3 brave steps and all.")
    assert end == Ending("warm", "By the fire") and r.flags == {"courage": 3, "honest": True} and r.over
    assert r.stage["bg"] == "hall" and r.stage["shown"]["wren"] == ["worried", "right"]
    assert r.stage["shown"]["keeper"] == ["calm", "left"]
    kinds = [c[0] for c in r.take_cues()]
    assert kinds[:3] == ["bg", "music", "sound"] and "shake" in kinds and "flash" in kinds and r.take_cues() == []
    r2 = Reading(parse_story(STORY), flags={"found_key": True})
    seen, end = read_all(r2, [2])
    assert len(seen[3].options) == 3 and end.name == "warm"
    r3 = Reading(parse_story(STORY))
    seen, end = read_all(r3, [1])
    assert end.name == "cold" and r3.stage["shown"] == {} and ("wait", 0.5) in r3.take_cues()
    assert r3.backlog[-1] == Line("wren", "...") and any(ln.text == "» Say nothing" for ln in r3.backlog)


def test_conditions():
    flags = {"a": True, "n": 3, "who": "wren"}
    assert condition_holds("a", flags) and not condition_holds("b", flags) and condition_holds("not b", flags)
    assert condition_holds("n >= 3 and a", flags) and not condition_holds("n > 3", flags)
    assert condition_holds("b or who == wren", flags) and condition_holds("n != 2", flags)
    assert not condition_holds("who > 2", flags)                                  # a word and a number: no


@pytest.mark.parametrize("text, words", [
    ("no scenes", "before the first scene"),
    ("== a\n* go -> nowhere", "no scene called 'nowhere'"),
    ("== a\nbob: hi", "isn't in the cast"),
    ("== a\n? Which?\n== b\n-> a", "no choices"),
    ("== a\n* go", "somewhere to go"),
    ("== a\n== a", "already a scene"),
    ("cast x = X, red\n== a", "#rrggbb"),
    ("== a\nif -> a", "if is"),
    ("== a\nset 3", "can't read"),
    ("== a\nwait soon", "seconds"),
    ("== a\n* go -> a [when x]", "[if ...]"),
])
def test_mistakes_name_their_line(text, words):
    with pytest.raises(StoryError) as e:
        parse_story(text)
    assert words in str(e.value)
    assert check_story(text)


def test_check_finds_scenes_nothing_reaches_and_scenes_that_stop():
    problems = check_story("== a\nhello\n-> b\n== b\nbye\n== lost\nend x")
    assert any("nothing leads to the scene 'lost'" in p for p in problems)
    assert any("'b' doesn't end" in p for p in problems)


def test_saving_and_loading_a_place():
    st = parse_story(STORY)
    r = Reading(st)
    r.next()
    r.next()
    data = r.save()
    assert data["scene"] == "door" and data["stage"]["bg"] == "hall"
    again = Reading(st)
    assert again.load(data) == Line("keeper", "You came back.")
    assert [ln.text for ln in again.backlog] == ["The lamp in the hall gutters.", "You came back."]
    with pytest.raises(StoryError):
        again.load({"scene": "elsewhere"})
    with pytest.raises(StoryError):
        Reading(st).choose(0)                                    # no choice yet


def test_a_story_that_loops_with_nothing_to_read_says_so():
    with pytest.raises(StoryError):
        Reading(parse_story("== a\n-> b\n== b\n-> a")).next()


def test_the_scene_types_chooses_reads_back_saves_and_finds_endings(tmp_path):
    played = []

    class Sounds:
        def play(self, sound, **kw):
            played.append(sound)
            return True

    drawn = []
    art = NovelArt(backgrounds={"hall": lambda c, t: drawn.append(t) or c.fill("#2a1a14")},
                   portraits={("keeper", ""): (["aa", "aa"], {"a": "#ffd27a"})})
    music = []
    ended = []
    store = Store("hearthglyph", kind="progress", folder=tmp_path)
    scene = NovelScene(parse_story(STORY), art, sounds=Sounds(), music=music.append, store=store, name="lantern",
                       on_end=ended.append)
    app = App(scene, headless=(70, 22))
    app.step(dt=0.05)
    assert drawn and music == ["crypt"] and "Th" in app.snapshot()
    assert scene._typing()
    app.feed(Key("enter"))                                     # finishes the line
    app.step(dt=0)
    assert not scene._typing() and "gutters." in app.snapshot()
    app.feed(Key("enter"))
    for _ in range(40):
        app.step(dt=0.05)
    assert "The Keeper" in app.snapshot() and "You came back." in app.snapshot()
    app.feed(Key("s"))
    app.step(dt=0)
    assert store.load("lantern")["save"]["scene"] == "door"
    app.feed(Key("tab"))                                       # skip to the choice
    for _ in range(5):
        app.step(dt=0.05)
    assert isinstance(scene.now, Choice) and "Tell the truth" in app.snapshot() and "thud" in played
    app.feed(Key("b"))
    app.step(dt=0)
    assert "Read back" in app.snapshot() and "It nearly did." in app.snapshot()
    app.feed(Key("b"))
    app.feed(Key("down"))
    app.feed(Key("enter"))                                     # say nothing
    for _ in range(80):
        app.feed(Key("enter"))
        app.step(dt=0.1)
        if isinstance(scene.now, Ending):
            break
    app.step(dt=0)
    assert scene.now.name == "cold" and "The cold hall" in app.snapshot() and "1 of 2" in app.snapshot()
    assert ended and store.load("lantern")["endings"] == ["cold"]
    app.feed(Key("l"))                                         # back to the save
    app.step(dt=0)
    assert scene.now == Line("keeper", "You came back.") and not scene.ended
    app.feed(Key("h"))
    app.step(dt=0)
    assert "You came back." not in app.snapshot()
    assert NovelScene.animated


def test_a_story_file_and_the_command(tmp_path, monkeypatch, capsys):
    path = tmp_path / "lantern.story"
    path.write_text(STORY, "utf-8")
    assert load_story(path).title == "The Lantern"
    with pytest.raises(StoryError):
        load_story(tmp_path / "missing.story")
    from hearthglyph.__main__ import main
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(SystemExit):
        main(["novel"])
    assert "needs a story file" in capsys.readouterr().err


def test_a_tall_portrait_is_shrunk_to_fit_the_picture():
    tall = (["b" * 60] * 20 + ["a" * 60] * 180, {"a": "#ff0000", "b": "#00ff00"})
    st = parse_story("cast x = X, #ffffff\n== a\nshow x\nx: hi\nend e E")
    scene = NovelScene(st, NovelArt(portraits={("x", ""): tall}), mode="half")
    app = App(scene, headless=(40, 20))
    app.step(dt=0)
    shot = app.screenshot("svg")
    assert "#ff0000" in shot.lower() and "#00ff00" in shot.lower()    # its head too, not lost above the top


def test_a_portrait_can_be_frames_that_play_in_turn():
    one, two = (["a"], {"a": "#ff0000"}), (["a"], {"a": "#00ff00"})
    art = NovelArt(portraits={("x", ""): [one, two]}, fps=4)
    assert art.portrait("x", "calm", 0.0) == one and art.portrait("x", "", 0.3) == two
    assert art.portrait("x", "", 0.5) == one and art.portrait("y", "") is None
    assert NovelArt(portraits={("x", ""): one}).portrait("x", "", 9.9) == one


def test_m_draws_the_pictures_in_the_next_pixel_mode():
    from hearthglyph.term.pixels import pixel_modes
    scene = NovelScene(parse_story(STORY), mode="half")
    app = App(scene, headless=(60, 20))
    app.step(dt=0)
    app.feed(Key("m"))
    app.step(dt=0)
    modes = list(pixel_modes())
    assert scene.mode == modes[(modes.index("half") + 1) % len(modes)] if "half" in modes else scene.mode != "half"
    assert "pixels:" in app.snapshot()


def test_portraits_keep_their_shape_in_every_pixel_mode(monkeypatch):
    from hearthglyph.term.pixels import PixelCanvas
    drawn = []
    real = PixelCanvas.blit_scaled

    def spy(self, x, y, pixels, palette, width, height, bottom=None):
        drawn.append((self.aspect, width, height))
        return real(self, x, y, pixels, palette, width, height, bottom)
    monkeypatch.setattr(PixelCanvas, "blit_scaled", spy)
    story = parse_story("cast wren = Wren, #8ad0ff\n== a\nshow wren\nwren: Hello.\nend e E")
    art = NovelArt(portraits={("wren", ""): (["aaaa"] * 8, {"a": "#8ad0ff"})})
    for mode in ("half", "quadrant", "sextant"):
        app = App(NovelScene(story, art, mode=mode), headless=(60, 24))
        app.step(dt=0)
    for aspect, width, height in drawn:              # 4 wide, 8 tall: half as wide as tall, on screen
        assert abs(width / (height * aspect) - 0.5) < 0.01
    assert {round(a, 2) for a, _w, _h in drawn} == {1.0, 2.0, 1.33}
