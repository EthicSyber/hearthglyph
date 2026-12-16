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


# ------------------------------------------------------------------ shading
def _shaded():
    data = se.blank_sprite(4, 2)
    data["palette"] = {"g": "#3e9a3a", "k": "#1a1210"}
    data["frames"] = [["gggg", "kggk"]]
    ed = SpriteEditor(data=data)
    app = _app(ed)
    ed.grid.brush = "g"
    return ed, app


def test_tones_add_a_family_of_shades_round_a_colour():
    ed, app = _shaded()
    app.feed("t")
    app.step()
    dark, mid, light = ed.ramp_of("g")
    assert mid == "g" and list(ed.palette)[:3] == [dark, "g", light]         # in order, round it
    assert ed.palette[dark] != ed.palette[light] and ed.palette["g"] == "#3e9a3a"
    data = ed.data()
    assert data["ramps"] == [dark + "g" + light] and se.check_sprite(data) == []
    five = ed.add_tones(5)
    assert len(five) == 5 and five[2] == "g" and ed.ramp_of("g") == "".join(five)   # replaces the old ramp
    ed.grid.history.undo()
    assert ed.ramp_of("g") == dark + "g" + light


def test_shading_steps_pixels_along_their_ramp():
    ed, app = _shaded()
    dark, _, light = ed.add_tones(3)
    app.feed("+")                                                              # the pixel under the cursor
    app.step()
    assert ed.data()["frames"][0][0][0] == light
    app.feed("+")                                                              # already the lightest
    app.step()
    assert ed.data()["frames"][0][0][0] == light
    app.feed("-", "-")
    app.step()
    assert ed.data()["frames"][0][0][0] == dark
    assert ed.shade_of("k", 1) == "k" and ed.shade_of(".", 1) == "."           # nothing to step to
    ed.shading_brush(-1)                                                       # a shading brush: a line of it
    app.feed("down", "l", "right", "right", "right", "space")
    app.step()
    assert ed.data()["frames"][0][1] == "k" + dark * 2 + "k" and "shading darker" in ed.grid.status()
    app.feed(".")                                                              # choosing a colour paints again
    app.step()
    assert ed.grid.brush_fn is None


def test_shading_guesses_the_family_in_hand_made_palettes():
    ed = SpriteEditor(key="kindle")
    assert [ed.shade_of("R", d) for d in (-1, 1)] == ["r", "H"]                 # her tunic
    assert [ed.shade_of("s", d) for d in (-1, 1)] == ["S", "l"]                 # skin
    assert [ed.shade_of("W", d) for d in (-1, 1)] == ["m", "W"]                 # steel (already its lightest)


def test_mouse_shading_goes_over_a_pixel_once_per_stroke():
    from hearthglyph.term import Mouse
    ed, app = _shaded()
    ed.add_tones(5)
    ed.shading_brush(1)
    ramp = ed.ramp_of("g")
    ed.grid.handle(Mouse(*_cell_on_screen(ed, 1, 0), "left", "press"))
    ed.grid.handle(Mouse(*_cell_on_screen(ed, 2, 0), "left", "drag"))
    ed.grid.handle(Mouse(*_cell_on_screen(ed, 1, 0), "left", "drag"))          # back over the first
    ed.grid.handle(Mouse(*_cell_on_screen(ed, 1, 0), "left", "release"))
    row = ed.data()["frames"][0][0]
    assert row[1] == row[2] == ramp[3]                                          # one step, not two
    ed.grid.history.undo()
    assert ed.data()["frames"][0][0] == "gggg"


def _cell_on_screen(ed, x, y):
    g = ed.grid
    r = g._surface.rect
    return r.x + (x - g.ox) * 2, r.y + (y - g.oy)


def test_colours_can_be_adjusted_in_place():
    ed, app = _shaded()
    before = ed.palette["g"]
    for how in ("lighten", "darken", "saturate", "desaturate", "warm", "cool"):
        ed.adjust_colour(how)
    assert ed.palette["g"] != before and ed.data()["frames"][0][0] == "gggg"   # pixels keep their letter
    for _ in range(6):
        ed.grid.history.undo()
    assert ed.palette["g"] == before


def test_onion_skin_and_colour_blind_preview():
    from hearthglyph.term.export import to_svg
    data = se.blank_sprite(2, 1)
    data["palette"] = {"r": "#ff0000"}
    data["frames"] = [["r."], [".."]]
    ed = SpriteEditor(data=data)
    app = _app(ed)
    app.feed("]")                                                              # frame 2 is empty
    app.step()
    plain = ed._render(".", 0, 0)[1]
    app.feed("u")
    app.step()
    assert ed._render(".", 0, 0)[1] != plain and ed._render(".", 1, 0)[1] == ed._render(".", 1, 0)[1]
    assert "onion" in app.snapshot()
    next(c for c in ed.commands() if c.label.startswith("Preview as")).action()
    app.step(dt=0.1)
    assert ed.vision == "protanopia" and "protanopia" in app.snapshot()
    from hearthglyph.term import chroma
    svg = to_svg(app.screen.front)
    assert chroma.simulate("#ff0000", "protanopia") in svg                       # the preview, as they see it


def test_ramps_in_files_are_checked():
    data = se.blank_sprite(2, 2)
    data["ramps"] = ["kS", "kz", "k"]
    problems = se.check_sprite(data)
    assert sum("ramp" in p for p in problems) == 2
    data["ramps"] = "kS"
    assert any("list of strings" in p for p in se.check_sprite(data))


# ------------------------------------------------------------------ PNG
def test_sprites_go_to_png_and_come_back_exactly(tmp_path):
    from hearthglyph.term.image import load_image
    for key in ("kindle", "golem", "wren"):
        data = se.sprite_data(key)
        w, h = len(data["frames"][0][0]), len(data["frames"][0])
        sheet = se.export_png(data, tmp_path / f"{key}.png")
        img = load_image(sheet)
        assert (img.width, img.height) == (w * len(data["frames"]), h)
        back = se.import_png(sheet, frame_width=w, max_colors=62)
        assert se.check_sprite(back) == [] and len(back["frames"]) == len(data["frames"])
        assert se.sprite_image(back) == se.sprite_image(data)
        # one frame, eight times as big, comes back at its own size
        big = se.export_png(data, tmp_path / f"{key}-8.png", frame=1, scale=8)
        assert load_image(big).width == w * 8
        again = se.import_png(big, max_colors=62)
        assert again["frames"] == [list(f) for f in [back["frames"][1]]] or \
            se.sprite_image(again) == se.sprite_image(data, frame=1)
    assert se.import_png(tmp_path / "kindle.png")["key"] == "kindle"


def test_importing_reduces_colours_cuts_frames_and_shrinks_big_pictures(tmp_path):
    from hearthglyph.term.image import Image
    rows = [[(x * 3, y * 3, 200, 255 if x != y else 0) for x in range(80)] for y in range(40)]
    img = Image.from_rows(rows)
    data = se.sprite_from_image(img, "Sky Big!", max_colors=8)
    assert data["key"] == "sky_big" and len(data["palette"]) == 8 and se.check_sprite(data) == []
    assert max(len(data["frames"][0][0]), len(data["frames"][0])) <= se.MAX_SIZE
    assert data["frames"][0][0][0] == "."                         # the clear diagonal stays clear
    two = se.sprite_from_image(img.crop(0, 0, 40, 20), frame_width=20, max_colors=4)
    assert len(two["frames"]) == 2 and len(two["frames"][0][0]) == 20
    with pytest.raises(E.HearthValueError, match="doesn't split"):
        se.sprite_from_image(img, frame_width=33)
    with pytest.raises(E.HearthValueError, match="bigger than a sprite"):
        se.sprite_from_image(img, shrink=False)
    with pytest.raises(E.HearthValueError, match="at most"):
        se.sprite_from_image(Image.new(17, 1, "#fff"), frame_width=1)
    with pytest.raises(E.HearthValueError):
        se.export_png(se.blank_sprite(), tmp_path / "x.png", scale=40)


def test_a_gifs_frames_become_the_sprites_frames(tmp_path):
    import base64
    from tests.test_image import ANIMATED
    path = tmp_path / "blink.gif"
    path.write_bytes(base64.b64decode(ANIMATED))
    data = se.import_png(path)
    assert len(data["frames"]) == 3 and data["fps"] == 20.0 and se.check_sprite(data) == []
    assert se.import_png(path, frame_width=3)["frames"].__len__() == 2      # or cut the first picture instead


def test_the_editor_exports_and_imports_pngs(tmp_path):
    from hearthglyph.term.dialogs import FilePicker
    from hearthglyph.term.image import load_image
    ed = SpriteEditor(key="golem")
    app = _app(ed)
    ed.export_png()
    app.step()
    assert "Export what?" in app.snapshot()
    _type(app, "Every frame")
    app.feed("backspace")
    _type(app, "2")                                          # each pixel 2×2
    picker = app.scene
    assert isinstance(picker, FilePicker)
    picker.on_pick(tmp_path / "golem.png")
    app.pop(picker)
    img = load_image(tmp_path / "golem.png")
    assert (img.width, img.height) == (14 * 2 * 2, 15 * 2)

    ed.import_png()
    picker = app.scene
    assert isinstance(picker, FilePicker)
    picker.on_pick(tmp_path / "golem.png")
    app.pop(picker)
    app.step()
    _type(app, "28")                                         # two frames, each 28 wide (then shrunk ×2)
    assert len(ed.frames) == 2 and ed.size == (14, 15)
    assert se.sprite_image(ed.data()) == se.sprite_image(se.sprite_data("golem"))
    # the command line opens a PNG as a new sprite
    opened = se.editor_for(str(tmp_path / "golem.png"))
    assert opened.path is None and opened.size == (28, 15)
