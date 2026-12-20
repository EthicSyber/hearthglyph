"""The move editor: numbers, boxes, pictures, names, files and trying it on the dummy."""
from __future__ import annotations

from hearthglyph.bench.frames_ui import FramesScene
from hearthglyph.bench.moveedit import FIELDS, MoveEditor
from hearthglyph.engine.fight import TRAINEE, Character
from hearthglyph.term import App, Key


def start(**kw):
    ed = MoveEditor(mode="quadrant", **kw)
    app = App(ed, headless=(110, 30))
    app.step(dt=0)
    return ed, app


def keys(app, *names):
    for n in names:
        app.feed(Key(n))
        app.step(dt=0)


def test_numbers_change_and_undo():
    ed, app = start()
    assert ed.move.name == "jab" and not ed.dirty
    keys(app, "tab")                                         # the numbers
    keys(app, "right")
    assert ed.move.startup == 5 and ed.move.total == 14 and ed.dirty
    keys(app, "shift+right")
    assert ed.move.startup == 10
    keys(app, "down", "left")                                # active can't go to 0: refused
    assert ed.move.active == 1
    keys(app, "left")
    assert ed.move.active == 1
    ed.field_i = [f[0] for f in FIELDS].index("guard")
    keys(app, "right")
    assert ed.move.guard == "low"
    ed.field_i = [f[0] for f in FIELDS].index("knockdown")
    keys(app, "enter")
    assert ed.move.knockdown
    for _ in range(10):
        ed.undo()
    assert ed.character.moves["jab"] == TRAINEE.moves["jab"]


def test_boxes_reach_or_not():
    ed, app = start()
    ed.move_i = ed.names.index("kick")
    ed.frame = ed.move.startup + 1
    assert ed.reaches()
    keys(app, "tab", "tab")                                  # the boxes
    before = ed.move.hit[0]
    keys(app, "left", "up", "]", "=")
    b = ed.move.hit[0]
    assert (b.x, b.y, b.w, b.h) == (before.x - 1, before.y + 1, before.w + 1, before.h + 1)
    for _ in range(40):
        ed.box_change(dx=-1)
    assert not ed.reaches()
    keys(app, "n")
    assert len(ed.move.hit) == 2 and ed.box_i == 1
    keys(app, "x", "x")
    assert len(ed.move.hit) == 1                             # a move that does damage keeps a box
    ed.frame = 1
    keys(app, ".", ".")
    assert ed.frame == 3
    keys(app, ",", ",", ",")
    assert ed.frame == ed.move.total


def test_pictures_names_and_copies():
    ed, app = start()
    ed.frame = ed.move.startup + 1                            # the jab's active frames
    before = ed.character.art.moves["jab"]["active"][0]
    keys(app, "p")
    assert ed.character.art.moves["jab"]["active"][0] != before
    assert TRAINEE.art.moves["jab"]["active"][0] == before   # (the original is left alone)
    ed.rename_to("palm")
    ch = ed.character
    assert "palm" in ch.moves and "jab" not in ch.moves and ch.normals["z"] == "palm"
    assert "palm" in ch.moves["palm"].cancels and "palm" in ch.art.moves
    ed.undo()
    assert "jab" in ed.character.moves


def test_save_and_try_it(tmp_path):
    path = tmp_path / "trainee.json"
    TRAINEE.save(path)
    ed, app = start(character=path)
    assert ed.path == path
    keys(app, "tab", "right")
    keys(app, "ctrl+s")
    assert Character.load(path).moves["jab"].startup == 5 and not ed.dirty
    keys(app, "f5")
    assert isinstance(app.scene, FramesScene) and app.scene.character.moves["jab"].startup == 5
    keys(app, "escape")
    assert app.scene is ed
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("moveedit", build_parser().parse_args(["moveedit", str(path)]))
    assert isinstance(scene, MoveEditor) and scene.path == path
    app.dirty = True
    app.step(dt=0)
    assert "on hit" in app.screen.front.text() and "hit boxes" in app.screen.front.text()
