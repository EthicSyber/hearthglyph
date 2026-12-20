"""Character select: the roster, portraits, costumes, stages, and on to the fight."""
from __future__ import annotations

from hearthglyph.engine.roster import ROSTER, portrait
from hearthglyph.engine.select import SelectScene
from hearthglyph.engine.versus import VersusScene
from hearthglyph.term import App, Key


def start(**kw):
    scene = SelectScene(mode="quadrant", seed=1, **kw)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    return scene, app


def keys(app, *names):
    for n in names:
        app.feed(Key(n))
        app.step(dt=0.05)


def test_the_roster_and_portraits():
    names = [c.name for c in ROSTER]
    assert names == ["Trainee", "Swift", "Bulwark"]
    swift, bulwark = ROSTER[1], ROSTER[2]
    assert swift.hp < ROSTER[0].hp < bulwark.hp and swift.walk > bulwark.walk
    assert swift.moves["jab"].startup < bulwark.moves["jab"].startup
    for c in ROSTER:
        pic = portrait(c)
        assert len(pic) == 18 and {len(r) for r in pic} == {18} and set("".join(pic)) - {"."} <= set(c.art.palette)
        assert len(c.art.costumes) == 2


def test_choosing_against_the_computer():
    picked = []
    scene, app = start(start=lambda a, b, st: picked.append((a, b, st)))
    keys(app, "right", "c", "z")                           # Swift, in its first costume
    assert scene.chosen == [True, False] and scene.picking == 1
    assert "CHOOSE WHO YOU FACE" in app.screen.front.text()
    keys(app, "c", "z")                                    # Swift in the same costume: the next one
    assert scene.on_stage and scene.cursor == [1, 1] and scene.costume == [1, 2]
    keys(app, "right", "right")
    assert scene.stage_i == 2
    keys(app, "x")                                         # back to choosing who you face
    assert not scene.on_stage and scene.chosen == [True, False]
    keys(app, "z", "z")
    a, b, st = picked[0]
    assert a.name == b.name == "Swift" and a.art.palette != b.art.palette and st is scene.stages[scene.stage_i]
    assert a.art.palette["b"] == ROSTER[1].art.costumes["costume 1"]["b"]


def test_two_players_and_on_to_the_fight():
    scene, app = start(two=True)
    keys(app, "d", "d", "f")                              # left: Bulwark
    keys(app, "left", "i")                                 # right: at random
    assert scene.chosen == [True, True] and scene.on_stage and scene.cursor[0] == 2
    keys(app, "f")
    fight = app.scene
    assert isinstance(fight, VersusScene) and fight.cpus == [None, None]
    assert fight.match.characters[0].name == "Bulwark"
    fight.leave()                                         # back here to choose again
    assert app.scene is scene and scene.chosen == [False, False] and not scene.on_stage
    keys(app, "escape")


def test_fight_from_the_command_line(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser
    from hearthglyph.engine.fight import TRAINEE
    path = tmp_path / "extra.json"
    TRAINEE.save(path)
    scene, _ = _scene("fight", build_parser().parse_args(["fight", str(path), "--level", "6", "--lanes"]))
    assert isinstance(scene, SelectScene) and len(scene.roster) == 4 and scene.level == 6 and scene.lanes
