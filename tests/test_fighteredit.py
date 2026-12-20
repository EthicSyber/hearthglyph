"""The fighter editor: body, colours and build, poses, buttons, costumes, files and the lab."""
from __future__ import annotations

from dataclasses import replace

from hearthglyph.bench.fighteredit import TABS, FighterEditor
from hearthglyph.bench.frames_ui import FramesScene
from hearthglyph.bench.moveedit import MoveEditor
from hearthglyph.engine.fight import TRAINEE, Character
from hearthglyph.engine.fightart import Art, sample_art
from hearthglyph.term import App, Key


def start(**kw):
    ed = FighterEditor(mode="quadrant", **kw)
    app = App(ed, headless=(110, 30))
    app.step(dt=0)
    return ed, app


def keys(app, *names):
    for n in names:
        app.feed(Key(n))
        app.step(dt=0)


def go(ed, tab, label):
    ed.tab = TABS.index(tab)
    ed.row = [r[1] for r in ed.rows()].index(label)


def test_art_keeps_its_poses_and_costumes():
    art = sample_art()
    assert art.posed
    again = Art.from_data(art.to_data())
    assert again.poses == art.poses and again.look == art.look and again.frames == art.frames
    art.costumes["night"] = {"b": "#202030"}
    assert art.costume("night").palette["b"] == "#202030" and art.costume(None).palette["b"] == art.palette["b"]
    hand = Art(art.frames, art.palette)                      # drawn by hand: colours only
    assert not hand.posed and Art.from_data(hand.to_data()).poses == {}


def test_body_and_undo():
    ed, app = start()
    go(ed, "body", "health")
    keys(app, "right", "shift+right")
    assert ed.character.hp == 1300 and ed.dirty
    keys(app, "down", "left")
    assert ed.character.walk == 1.5
    keys(app, "ctrl+z", "ctrl+z", "ctrl+z")
    assert ed.character.to_data() == TRAINEE.to_data()
    assert TRAINEE.hp == 1000


def test_colours_build_and_poses_draw_again():
    ed, app = start()
    go(ed, "look", "belt")
    keys(app, "right")
    assert ed.art.palette["d"] != TRAINEE.art.palette["d"] and ed.art.look.belt == ed.art.palette["d"]
    assert TRAINEE.art.palette["d"] == "#c03a2a"            # (the sample is left alone)
    before = ed.art.frames["idle"]
    go(ed, "look", "thigh")
    keys(app, "shift+right")
    assert ed.art.look.thigh == 14.5 and ed.art.frames["idle"] != before
    go(ed, "poses", "front arm")
    ed.pose_i = ed.pose_names.index("jab")
    jab = ed.art.frames["jab"]
    keys(app, "left", "left")
    assert ed.art.poses["jab"].f_arm == 85 and ed.art.frames["jab"] != jab
    keys(app, "]")
    assert ed.pose_names[ed.pose_i] == "kick_ready"
    text = app.screen.front.text()
    assert "front arm" in text and "kick_ready" in text


def test_buttons_and_commands():
    ed, app = start()
    go(ed, "buttons", "z standing")
    keys(app, "right")
    assert ed.character.normals["z"] != "jab"
    go(ed, "buttons", "v crouching")
    keys(app, "right")
    assert ed.character.crouch_normals["v"] == "jab"
    keys(app, "left")
    assert "v" not in ed.character.crouch_normals
    n = len(ed.character.commands)
    keys(app, "n")
    assert len(ed.character.commands) == n + 1 and ed.rows()[ed.row][0] == "command"
    assert ed.set_command(n, "214 x") and ed.character.commands[n].motion == "214"
    assert not ed.set_command(n, "2a4 x")                    # not a motion: refused
    keys(app, "x")
    assert len(ed.character.commands) == n
    go(ed, "buttons", "throw button")
    keys(app, "right")
    assert ed.character.throw_button is None


def test_costumes_files_and_the_lab(tmp_path):
    path = tmp_path / "trainee.json"
    TRAINEE.save(path)
    ed, app = start(character=path)
    keys(app, "ctrl+n")
    assert ed.worn == "costume 1" and "costume 1" in ed.art.costumes
    go(ed, "look", "gi")
    keys(app, "shift+left")
    assert ed.art.costumes["costume 1"]["b"] != ed.art.palette["b"]
    keys(app, "ctrl+s")
    back = Character.load(path)
    assert "costume 1" in back.art.costumes and back.art.posed and not ed.dirty
    keys(app, "f5")
    assert isinstance(app.scene, FramesScene)
    assert app.scene.character.art.palette["b"] == ed.art.costumes["costume 1"]["b"]
    keys(app, "escape")
    assert app.scene is ed
    keys(app, "m")
    assert isinstance(app.scene, MoveEditor)
    app.scene.change(lambda m: replace(m, damage=99))
    keys(app, "escape")
    assert app.scene is ed and ed.character.moves["jab"].damage == 99
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("fighteredit", build_parser().parse_args(["fighteredit", str(path)]))
    assert isinstance(scene, FighterEditor) and scene.path == path
