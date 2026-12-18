"""The level editor and text level files (hearthglyph.engine.leveledit), and Ember Climb's
editor and playtests."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine import (PLATFORMER_BRUSHES, Brush, LevelEditor, LevelFile, Position, Tiles, blank_level,
                                check_level)
from hearthglyph.errors import HearthValueError, StorageError
from hearthglyph.games import climb
from hearthglyph.term import App, Scene

LEVEL = "; name: Tiny\n; par: 20\n\n@   $   G\n=====\n#########\n\n\n"


def test_a_level_file_reads_and_writes_its_details_and_rows(tmp_path):
    lf = LevelFile.parse(LEVEL.replace("\n", "\r\n"))
    assert lf.meta == {"name": "Tiny", "par": "20"}
    assert lf.rows == ["", "@   $   G", "=====", "#########"]          # a blank row inside is kept
    assert lf.width == 9 and lf.find("G") == [(8, 1)]
    assert lf.grid()[2] == list("=====    ")
    path = lf.save(tmp_path / "tiny.txt")
    assert path.read_text(encoding="utf-8") == "; name: Tiny\n; par: 20\n\n@   $   G\n=====\n#########\n"
    assert LevelFile.load(path) == lf
    with pytest.raises(StorageError):
        LevelFile.load(tmp_path / "missing.txt")


def test_tiles_read_skips_the_details(tmp_path):
    (tmp_path / "l.txt").write_text(LEVEL, encoding="utf-8")
    rows, legend = Tiles.read(tmp_path / "l.txt")
    assert rows[-1] == "#########" and legend is None and not any(r.startswith(";") for r in rows)


def test_checking_a_level():
    assert check_level(blank_level(40, 8), PLATFORMER_BRUSHES) == []
    problems = check_level(LevelFile(["@ @  Q", "####"]), PLATFORMER_BRUSHES)
    assert "error: no the flag (G)" in problems
    assert any(p.startswith("error: 2 of the start") for p in problems)
    assert any(p.startswith("warning: 'Q' at 5,0") for p in problems)
    with pytest.raises(HearthValueError):
        Brush("ab", "two")
    with pytest.raises(HearthValueError):
        blank_level(4, 4)


def start(**kw):
    ed = LevelEditor(**kw)
    app = App(ed, headless=(100, 24))
    app.step()
    return ed, app


def test_painting_with_the_number_keys_and_undo():
    ed, app = start(level=blank_level(30, 8))
    assert ed.grid.brush == "#"
    ed.grid.move_to(5, 3)
    app.feed("5", "space")                              # the fifth brush: a coin
    app.step()
    assert ed.level().rows[3][5] == "$" and ed.dirty
    app.feed("]", "space")                              # the next brush: a walker
    app.step()
    assert ed.level().rows[3][5] == "e"
    app.feed("ctrl+z")
    app.step()
    assert ed.level().rows[3][5] == "$"
    app.feed("x")
    app.step()
    assert ed.grid.get(5, 3) == " " and ed.level().rows[3] == ""


def test_the_start_moves_rather_than_doubling():
    ed, app = start(level=blank_level(30, 8))
    old = ed.level().find("@")
    ed.grid.move_to(10, 2)
    app.feed("3", "space")                              # the start
    app.step()
    assert ed.level().find("@") == [(10, 2)]
    app.feed("ctrl+z")                                  # one undo puts it back
    app.step()
    assert ed.level().find("@") == old
    ed.grid.brush = "@"                                 # a mouse stroke or shape: kept to the newest one
    ed.grid.paint_many([(20, 1)], "@")
    app.step()
    assert ed.level().find("@") == [(20, 1)] and not ed.problems


def test_details_resizing_and_saving(tmp_path):
    path = tmp_path / "mine.txt"
    ed, app = start(path=path, fields=(("name", "Name"), ("sky", "Sky", ("night", "mine"))))
    assert ed.meta["name"] == "New level" and not path.exists()
    ed.set_detail("name", "Deep Run")
    ed.set_detail("sky", "mine")
    ground = ed.level().rows[-1]
    ed.resize_to(120, 18)
    lv = ed.level()
    assert len(lv.rows) == 18 and lv.rows[-1] == ground and ed.grid.width == 120     # rows added at the top
    ed.grid.history.undo()
    assert ed.grid.height == 14
    app.feed("ctrl+s")
    app.step()
    saved = LevelFile.load(path)
    assert saved.meta == {"name": "Deep Run", "sky": "mine"} and not ed.dirty
    ed.set_detail("sky", "")
    assert "sky" not in ed.meta
    ed.grid.history.undo()
    assert ed.meta["sky"] == "mine"
    other = LevelEditor(path)
    assert other.meta["name"] == "Deep Run" and other.level().rows == saved.rows


class Played(Scene):
    def __init__(self, text, back):
        self.text, self.back = text, back


def test_playing_from_the_start_or_the_cursor_and_coming_back():
    ed, app = start(level=blank_level(30, 8), playtest=Played)
    app.feed("f5")
    app.step()
    assert isinstance(app.scene, Played) and LevelFile.parse(app.scene.text).find("@") == [(2, 5)]
    app.scene.back()
    app.step()
    assert app.scene is ed and not ed.playing
    ed.grid.move_to(12, 4)
    app.feed("f6")
    app.step()
    assert LevelFile.parse(app.scene.text).find("@") == [(12, 4)]
    app.push(Scene())                                  # whatever the game pushed on top
    app.scene.app = app
    app.stack[-2].back()
    assert app.scene is ed
    assert ed.level().find("@") == [(2, 5)]            # the level itself didn't change


def test_a_level_that_cant_be_played_says_why():
    ed, app = start(level=LevelFile(["@", "#"]), playtest=Played)
    app.feed("f5")
    app.step()
    assert not isinstance(app.scene, Played) and "flag" in app.snapshot()


def test_ember_climb_in_the_editor():
    ed = climb.editor()
    assert {"The Hearth", "The Ember Mine", "Ash Peak"} <= set(ed.starters)
    assert {b.char for b in ed.brushes} >= set("#=@G$e^MChbVWX")
    app = App(ed, headless=(100, 24))
    app.step()
    ed.start_from("Ash Peak")
    assert ed.meta["sky"] == "peak" and not ed.problems
    ed.grid.move_to(ed.level().find("G")[0][0] - 4, ed.level().find("G")[0][1])
    app.feed("f6")                                     # right by the flag
    app.step()
    game = app.scene
    assert isinstance(game, climb.Climb) and game.practice
    game.director.stop("intro")
    app.term.feed("\x1b[?27u\x1b[1;1:1C")              # hold right
    app.step(frames=60)
    assert game.won
    assert game.stats.get("time-playtest") is None and game.store.load("ghost-playtest", default=None) is None
    app.step(frames=150)
    snap = app.snapshot()
    assert "Back to the editor" in snap and "Achievements" not in snap
    app.feed("down", "down", "enter")                  # Play again, Settings, Back to the editor
    app.step()
    assert app.scene is ed


def test_climb_plays_a_level_file_and_leveledit_opens_one(tmp_path):
    path = tmp_path / "hop.txt"
    blank_level(40, 8).save(path)
    scene, title = _scene("climb", build_parser().parse_args(["climb", str(path)]))
    assert isinstance(scene, climb.Climb) and scene.level.key == "custom-hop" and not scene.practice
    app = App(scene, headless=(80, 20))
    scene.director.stop("intro")
    flag = scene.world.tagged("goal")[0]
    scene.hero[Position].jump(flag[Position].x - 4, flag[Position].y - 1)
    app.term.feed("\x1b[?27u\x1b[1;1:1C")
    app.step(frames=40)
    assert scene.won and scene.stats.get("time-custom-hop") is not None   # no achievements for it, no error
    scene, title = _scene("leveledit", build_parser().parse_args(["leveledit", str(path)]))
    assert isinstance(scene, LevelEditor) and scene.path == path and title == "level editor"
