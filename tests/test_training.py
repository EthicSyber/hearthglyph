"""Training mode: the dummy's settings, health and meter, recordings, and what's shown."""
from __future__ import annotations

from hearthglyph.engine.fight import METER, TRAINEE
from hearthglyph.engine.training import DUMMY, REFILL, TrainingScene
from hearthglyph.term import App, Key


def start(**kw):
    scene = TrainingScene(mode="quadrant", seed=1, **kw)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    you, it = scene.match.fighters
    you.x = it.x - 26                                     # close enough for anything to reach
    return scene, app


def press(app, scene, key, frames=1):
    app.feed(Key(key))
    app.step(dt=0)
    for _ in range(frames):
        scene.step()


def outcome(dummy: str, attack: str = "kick") -> list[str]:
    """What happens to two of ``attack`` in a row, each as soon as both can act."""
    scene, app = start()
    scene.dummy = DUMMY.index(dummy)
    you, it = scene.match.fighters
    seen = []
    for _ in range(2):
        while not (you.actionable and it.actionable):
            scene.step()
        you.start(attack)
        events = []
        for _ in range(60):
            events += scene.step()
        seen.append(next((e[0] for e in events if e[0] in ("hit", "block")), "none"))
    return seen


def test_what_the_dummy_does():
    assert outcome("stand") == ["hit", "hit"]
    assert outcome("block") == ["block", "block"]
    assert outcome("block", "sweep") == ["block", "block"]      # crouches for the low
    assert outcome("block low", "overhead") == ["hit", "hit"]
    assert outcome("block after a hit") == ["hit", "block"]
    assert outcome("crouch", "jab") == ["none", "none"]          # a jab goes over someone crouching
    assert outcome("crouch") == ["hit", "hit"]


def test_health_meter_and_no_knockouts():
    scene, app = start()
    you, it = scene.match.fighters
    you.meter = 0
    scene.step()
    assert you.meter == METER                             # meter stays full
    it.hp = 1
    you.start("heavy")
    for _ in range(30):
        scene.step()
    assert scene.match.phase == "fight" and it.hp >= 1 and not scene.match.over
    for _ in range(REFILL + 60):
        scene.step()
    assert it.hp == TRAINEE.hp                            # health back once it's quiet
    press(app, scene, "3")
    you.start("jab")
    for _ in range(REFILL + 60):
        scene.step()
    assert it.hp < TRAINEE.hp and not scene.refill
    press(app, scene, "4")
    you.meter = 5
    scene.step()
    assert you.meter == 5


def test_the_result_combo_and_inputs():
    scene, app = start()
    press(app, scene, "z", 40)
    assert scene.result == "jab hit: +4" and scene.combo_text == "1 hit · 30 damage"
    app.dirty = True
    app.step(dt=0)
    text = app.screen.front.text()
    assert "jab hit: +4" in text and "training" in text and "1 dummy: stand" in text and "round" not in text


def test_recording_and_playing_back():
    scene, app = start()
    press(app, scene, "7", 0)
    assert scene.keys[1] is not None and scene.recording == []
    press(app, scene, "z", 30)                            # you drive the dummy: it jabs
    press(app, scene, "7")
    assert [i.button for i in scene.recorded if i.button] == ["z"]
    assert len(scene.recorded) >= 30 and scene.recording is None and scene.keys[0] is not None
    for _ in range(60):
        scene.step()
    press(app, scene, "8")
    jabs = 0
    for _ in range(200):
        scene.step()
        jabs += scene.match.fighters[1].state == "attack" and scene.match.fighters[1].frame == 1
    assert jabs >= 3                                       # over and over
    press(app, scene, "8")
    assert scene.playing == -1


def test_reset_and_the_corner():
    scene, app = start()
    press(app, scene, "R")
    you, it = scene.match.fighters
    assert it.x == scene.match.width - it.character.push.w / 2 and you.x < it.x
    press(app, scene, "r")
    assert (you.x, it.x) == (scene.match.width / 2 - 40, scene.match.width / 2 + 40)
    press(app, scene, "1")
    assert scene.dummy == 1
    press(app, scene, "b")
    assert scene.boxes


def test_training_from_the_command_line(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser
    path = tmp_path / "me.json"
    TRAINEE.save(path)
    scene, _ = _scene("training", build_parser().parse_args(["training", str(path), "--stage", "peak", "--lanes"]))
    assert isinstance(scene, TrainingScene) and scene.stage.name == "Snow Peak" and scene.match.lanes
