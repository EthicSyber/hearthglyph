"""Sprite files and the sprite editor."""
import json

import pytest

from hearthglyph import errors as E
from hearthglyph.realm import art
from hearthglyph.realm import spriteedit as se
from hearthglyph.realm.spriteedit import SpriteEditor
from hearthglyph.term import App


def _app(editor, size=(100, 30)):
    app = App(editor, headless=size)
    app.step()
    return app


def _type(app, text):
    for ch in text:
        app.feed("space" if ch == " " else ch)
    app.feed("enter")
    app.step()


# ------------------------------------------------------------------ the format
def test_a_sprite_file_round_trips_and_reads_like_a_picture(tmp_path):
    data = se.blank_sprite(4, 3, key="lamp")
    data["frames"] = [[".kk.", "kssk", ".SS."], [".kk.", "kSSk", ".ss."]]
    data["glow"] = "s"
    assert se.check_sprite(data) == []
    path = se.save_sprite(tmp_path / "lamp.json", data)
    text = path.read_text(encoding="utf-8")
    assert '"kssk",' in text and text.count("\n") >= 8                  # one row per line
    again = se.load_sprite(path)
    assert again["frames"] == data["frames"] and again["palette"] == data["palette"] and again["glow"] == "s"


def test_sprite_problems_are_explained():
    bad = se.blank_sprite(3, 2)
    bad["frames"] = [["..q", "..."], ["....", "...."]]
    bad["palette"]["!"] = "orange"
    bad["key"] = "Bad Key"
    problems = se.check_sprite(bad)
    assert any("'q'" in p and "palette" in p for p in problems)
    assert any("frame 2 is 4×2" in p for p in problems)
    assert any("#ff8c42" in p for p in problems) and any("one letter" in p for p in problems)
    assert any("lower-case" in p for p in problems)
    uneven = se.blank_sprite(3, 2)
    uneven["frames"] = [["...", ".."]]
    assert any("same width" in p for p in se.check_sprite(uneven))
    with pytest.raises(E.CorruptSaveError):
        se.parse_sprite({"format": "hearthglyph-map"})
    with pytest.raises(E.SaveVersionError):
        se.parse_sprite({**se.blank_sprite(), "version": 99})
    with pytest.raises(E.HearthErrorGroup) as info:
        se.parse_sprite(bad, "bad.json")
    assert "bad.json has" in str(info.value)


def test_broken_files_are_reported_not_raised_in_the_editor(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{nope", encoding="utf-8")
    with pytest.raises(E.CorruptSaveError):
        se.load_sprite(path)
    ed = SpriteEditor(path)
    app = _app(ed)
    app.step()
    assert "Couldn't open" in app.snapshot() and ed.size == (12, 16)


@pytest.mark.parametrize("key", sorted(art.SPRITES) + ["people:bram", "people:orla"])
def test_every_game_sprite_opens_as_a_valid_sprite_file(key):
    data = se.sprite_data(key)
    assert se.check_sprite(data) == [], key
    assert set(data["glow"]) <= set(data["palette"])


def test_the_large_battle_sprites_open_too():
    for key in art.LARGE:
        assert se.check_sprite(se.sprite_data(key, large=True)) == [], key


def test_registered_sprites_join_the_game_art_and_python_source_rebuilds_them():
    data = se.blank_sprite(2, 2, key="test_spark")
    data["frames"] = [["rr", "kr"]]
    data["glow"] = "r"
    try:
        assert se.register_sprite(data) == "test_spark"
        assert art.SPRITES["test_spark"][0] == ["rr", "kr"] and art.GLOW["test_spark"] == "r"
        ns = {"sprite": art.sprite, "GLOW": {}}
        exec(se.python_source({**data, "key": "test_spark2"}), ns)
        assert art.SPRITES["test_spark2"][0] == ["rr", "kr"] and ns["GLOW"]["test_spark2"] == "r"
        assert art.palette("test_spark2")["r"] == data["palette"]["r"]
    finally:
        for k in ("test_spark", "test_spark2"):
            art.SPRITES.pop(k, None)
            art.PALETTES.pop(k, None)
            art.GLOW.pop(k, None)


# ------------------------------------------------------------------ the editor
def test_painting_and_colours():
    ed = SpriteEditor(data=se.blank_sprite(4, 4))
    app = _app(ed)
    app.feed("n")
    _type(app, "q #ff8800")
    assert ed.palette["q"] == "#ff8800" and ed.grid.brush == "q"
    app.feed("space", "right", "space")
    app.step()
    assert ed.data()["frames"][0][0] == "qq.."
    app.feed("e", *["backspace"] * 7)                   # change it: the box opens holding #ff8800
    _type(app, "0f0")
    assert ed.palette["q"] == "#00ff00"
    ed.remove_colour("q")
    assert "q" not in ed.palette and ed.data()["frames"][0][0] == "...."
    ed.grid.history.undo()
    assert ed.palette["q"] == "#00ff00" and ed.data()["frames"][0][0] == "qq.."


def test_frames_share_one_undo_history():
    ed = SpriteEditor(data=se.blank_sprite(3, 2))
    app = _app(ed)
    ed.grid.brush = "k"
    app.feed("space")                                   # frame 1: a pixel at 0,0
    app.feed("d")                                       # copy it to frame 2, which becomes current
    app.feed("right", "space")                          # frame 2: another pixel
    app.step()
    assert len(ed.frames) == 2 and ed.cur == 1 and ed.data()["frames"][1][0] == "kk."
    assert ed.data()["frames"][0][0] == "k.."
    app.feed("[")                                       # back to frame 1
    app.step()
    assert ed.cur == 0 and ed.grid.rows()[0] == ["k", ".", "."]
    ed.grid.history.undo()                              # undoes the frame change first
    assert ed.cur == 1 and "".join(ed.grid.rows()[0]) == "kk."
    ed.grid.history.undo()                              # then the paint on frame 2
    assert ed.cur == 1 and "".join(ed.grid.rows()[0]) == "k.."
    ed.grid.history.undo()                              # then the copied frame
    assert len(ed.frames) == 1 and ed.cur == 0
    ed.grid.history.redo()
    assert len(ed.frames) == 2


def test_flips_shifts_and_resizes_change_every_frame():
    data = se.blank_sprite(3, 2)
    data["frames"] = [["k..", "..."], ["kk.", "..."]]
    ed = SpriteEditor(data=data)
    _app(ed)
    ed.flip()
    assert ed.data()["frames"] == [["..k", "..."], [".kk", "..."]]
    ed.shift(1, 1)                                        # what falls off one side comes back on the other
    assert ed.data()["frames"] == [["...", "k.."], ["...", "k.k"]]
    ed.resize(5, 3)                                       # the drawing keeps its feet on the ground
    assert ed.data()["frames"][1] == [".....", ".....", ".k.k."]
    ed.resize(1, 1)
    assert ed.size == (1, 1) and len(ed.frames) == 2
    ed.grid.history.undo()
    assert ed.size == (5, 3)


def test_saving_new_files_and_unsaved_changes(tmp_path):
    path = tmp_path / "torch.json"
    ed = se.editor_for(str(path))                         # doesn't exist yet: a new sprite saved there
    app = _app(ed)
    assert ed.path == path and ed.meta["key"] == "torch" and not ed.dirty
    ed.grid.brush = "r"
    app.feed("space")
    app.step()
    assert ed.dirty and " *" in app.snapshot()
    app.feed("ctrl+s")
    app.step()
    assert not ed.dirty and se.load_sprite(path)["frames"][0][0].startswith("r")
    app.feed("right", "space", "q")                       # paint again, then try to quit
    app.step()
    assert "Unsaved changes" in app.snapshot()


def test_the_command_line_opens_files_and_game_sprites(tmp_path):
    assert se.editor_for(None).size == (12, 16)
    ed = se.editor_for("kindle")
    assert ed.meta["key"] == "kindle" and len(ed.frames) == 2 and ed.meta["glow"] == "FfOo"
    assert se.editor_for("people:wynn").meta["key"] == "wynn"
    path = se.save_sprite(tmp_path / "k.json", ed.data())
    assert se.editor_for(str(path)).data()["frames"] == ed.data()["frames"]
    from hearthglyph.__main__ import TARGETS
    assert "spriteedit" in TARGETS


def test_the_preview_shows_the_sprite_outlined_on_its_ground():
    ed = SpriteEditor(key="kindle")
    app = _app(ed)
    from hearthglyph.term.export import to_svg
    svg = to_svg(app.screen.front)
    assert art.palette("kindle")["F"] in svg and se.GROUNDS[0][1] in svg
    app.feed("o", "g")
    app.step(dt=0.1)
    svg = to_svg(app.screen.front)
    assert art.OUTLINE_PALETTE["%"] in svg and se.GROUNDS[1][1] in svg
    assert "outline" in app.snapshot() and "grass" in app.snapshot()


def test_copy_as_python_uses_the_clipboard():
    ed = SpriteEditor(key="sera")
    app = _app(ed)
    app.feed("ctrl+e")
    app.step()
    assert 'sprite("sera"' in app.clipboard
    assert json.loads(json.dumps(ed.data()))["key"] == "sera"
