from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine.novel import Ending, NovelScene, check_story, parse_story
from hearthglyph.engine.storyedit import (STARTER, Exit, StoryEditor, endings_from, path_to, read_to, scene_at,
                                          scene_lines, story_map, storyedit)
from hearthglyph.games.talos import STORY as TALOS
from hearthglyph.term import App, Key


def _editor(text=STARTER, **kw):
    ed = StoryEditor(text, **kw)
    app = App(ed, headless=(110, 34))
    app.step(dt=0)
    return app, ed


def _type(app, text):
    for ch in text:
        app.feed(Key("enter") if ch == "\n" else ch)
    app.step(dt=0)


def test_the_starter_story_reads_cleanly_and_maps():
    assert check_story(STARTER) == []
    story = parse_story(STARTER)
    paths = story_map(story)
    assert list(paths) == ["opening", "where", "road", "trusted"]
    assert paths["opening"] == [Exit("choice", "where", "Ask where you are"),
                                Exit("choice", "road", "Follow without a word")]
    assert paths["where"] == [Exit("go", "road")]
    assert paths["road"] == [Exit("if", "trusted", "trust"), Exit("end", "alone", "Walking alone")]
    assert endings_from(story, "opening") == ["alone", "together"]
    assert endings_from(story, "trusted") == ["together"]


def test_scene_lines_and_scene_at_work_on_broken_text_too():
    text = "title: x\n== one\nHello.\n== two\n* nowhere\n"
    assert scene_lines(text) == {"one": 2, "two": 4}
    assert scene_at(text, 1) is None and scene_at(text, 3) == "one" and scene_at(text, 5) == "two"


def test_the_map_follows_the_cursor_and_shows_reachable_endings():
    app, ed = _editor()
    ed.area.goto(scene_lines(STARTER)["trusted"])
    app.step(dt=0)
    assert ed.scene == "trusted"
    rows = ed.map_lines()
    assert ("trusted", "here") in rows and ("opening (start)", "scene") in rows
    assert any(kind == "end" and "Together" in line for line, kind in rows)
    screen = app.snapshot()
    assert "From trusted: Together" in screen and "4 scenes · 2 endings" in screen


def test_a_mistake_shows_up_as_you_type_and_ctrl_g_finds_it():
    app, ed = _editor()
    ed.area.goto(len(ed.area.lines) - 1)
    app.feed(Key("end"))
    _type(app, "\nstranger: Who goes there?")
    assert ed.errors and "stranger" in ed.errors[0]
    assert ed.stale and ed.story is not None                     # the map keeps the last good story
    assert "Map (as last read)" in app.snapshot()
    ed.area.goto(0)
    app.feed(Key("ctrl+g"))
    app.step(dt=0)
    assert ed.area.lines[ed.area.row] == "stranger: Who goes there?"
    assert not ed.play()                                         # can't be played until it's fixed
    assert not isinstance(app.scene, NovelScene)


def test_a_jump_to_an_unwritten_scene_is_marked_on_the_map():
    text = STARTER.replace("-> road\n\n== road", "-> road\nif trust -> later\n\n== road")
    app, ed = _editor(text)
    assert ed.errors and "later" in ed.errors[0]                 # 'later' isn't there: an error
    assert not ed.stale and ed.missing == {"later"}              # ...but the map still shows the rest
    assert ("  → later if trust", "missing") in ed.map_lines()
    assert "later" not in [line for line, kind in ed.map_lines() if kind in ("scene", "here")]
    assert not ed.play()
    _type(app, "")
    ed.area.goto(len(ed.area.lines) - 1)
    _type(app, "\n== later\nend late Too late\n")                # written: the mistake goes
    assert not ed.errors and not ed.missing and "late" in ed.story.endings
    text = STARTER + "\n== spare\nNothing leads here.\n-> road\n"
    app, ed = _editor(text)
    assert not ed.errors and any("nothing leads to the scene 'spare'" in p for p in ed.problems)


def test_ctrl_o_follows_the_arrow_on_the_line():
    app, ed = _editor()
    row = next(i for i, line in enumerate(ed.area.lines) if line.startswith("* Ask where"))
    ed.area.goto(row)
    app.feed(Key("ctrl+o"))
    app.step(dt=0)
    assert ed.area.lines[ed.area.row] == "== where" and ed.scene == "where"


def test_play_from_the_start_and_from_the_scene_you_are_in():
    app, ed = _editor()
    app.feed(Key("ctrl+t"))
    app.step(dt=0)
    reader = app.scene
    assert isinstance(reader, NovelScene) and reader.story.start == "opening"
    reader.leave()
    app.step(dt=0)
    assert app.scene is ed
    ed.area.goto(scene_lines(STARTER)["road"])
    app.feed(Key("ctrl+p"))
    app.step(dt=0)
    reader = app.scene
    assert isinstance(reader, NovelScene) and reader.reading.scene == "road"
    assert reader.reading.stage["bg"] == "dawn" and "guide" in reader.reading.stage["shown"]   # set on the way
    assert reader.now.text.startswith("The road runs on")
    for _ in range(20):
        if isinstance(reader.now, Ending):
            break
        reader.shown_chars = 1e9
        reader.advance()
    assert isinstance(reader.now, Ending)
    assert ed.story.start == "opening"                           # playing didn't change the story


def test_read_to_chooses_the_way_and_keeps_the_flags():
    story = parse_story(STARTER)
    assert path_to(story, "opening", "trusted") == ["opening", "road", "trusted"]
    assert path_to(story, "trusted", "opening") is None
    place = read_to(story, "trusted")              # only following without a word sets trust
    assert place["scene"] == "trusted" and place["flags"] == {"trust": 1}
    assert read_to(story, "where")["flags"] == {}
    talos = parse_story(TALOS.read_text("utf-8"))
    for name in talos.scenes:                      # every scene of Lady Talos can be played from,
        place = read_to(talos, name)               # even those only a condition leads to
        assert place is not None and place["scene"] == name
    assert read_to(talos, "voice")["stage"]["bg"]
    assert read_to(talos, "taken")["flags"].get("alone")


def test_ctrl_s_keeps_it_to_the_file(tmp_path):
    path = tmp_path / "new.story"
    ed = storyedit(path)
    assert ed.text == STARTER.rstrip("\n") or ed.text == STARTER
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    _type(app, "# my story\n")
    assert ed.changed
    app.feed(Key("ctrl+s"))
    app.step(dt=0)
    assert path.read_text("utf-8").startswith("# my story\n") and not ed.changed
    assert storyedit(path).text.startswith("# my story")


def test_on_save_and_leaving():
    kept = []
    app, ed = _editor(on_save=kept.append)
    _type(app, "# note\n")
    assert ed.save() and kept and kept[0].startswith("# note")
    app.feed(Key("escape"))                                      # nothing changed since: it just goes
    app.step(dt=0)
    assert app.scene is not ed


def test_storyedit_from_the_command_line(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ed, title = _scene("storyedit", build_parser().parse_args(["storyedit"]))
    assert isinstance(ed, StoryEditor) and title == "story editor" and ed.path.name == "story.story"
    ed, _ = _scene("storyedit", build_parser().parse_args(["storyedit", "talos"]))
    assert (tmp_path / "talos.story").exists() and ed.art is not None
    assert ed.story.title.startswith("Hearth Kingdom") and len(ed.story.endings) == 4
    assert not ed.errors


def test_the_guides_story_editor_example(monkeypatch, capsys):
    import re
    from pathlib import Path
    md = Path(__file__).resolve().parent.parent / "docs" / "ENGINE.md"
    code = next(c for c in re.findall(r"```python\n(.*?)```", md.read_text(encoding="utf-8"), re.S)
                if "StoryEditor(STARTER" in c)
    ran = []
    monkeypatch.setattr(App, "run", lambda self, *a, **k: ran.append(self.scene))
    exec(compile(code, "ENGINE.md", "exec"), {})
    out = capsys.readouterr().out
    assert "['alone', 'together']" in out and "'opening': 6" in out and "Exit(kind='choice'" in out
    assert "{'trust': 1}" in out
    assert isinstance(ran[0], StoryEditor)
