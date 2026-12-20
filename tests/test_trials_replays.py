"""Combo trials, and fights saved as replays and watched again."""
from __future__ import annotations

import pytest

from hearthglyph.engine.fight import Intent
from hearthglyph.engine.roster import ROSTER
from hearthglyph.engine.select import SelectScene
from hearthglyph.engine.settings import Stats
from hearthglyph.engine.trials import TRIALS, Trial, TrialsScene, trials, trials_for
from hearthglyph.engine.versus import FightReplay, VersusScene
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key


def land(scene: TrialsScene, trial: Trial, frames: int = 240) -> bool:
    """Play the trial: each move as soon as it can be (a cancel once the last one connects)."""
    you, it = scene.match.fighters
    you.x = it.x - 26
    k = [0]
    dummy = scene.intent

    def bot(i: int) -> Intent:
        if i == 1:
            return dummy(1)
        ms = trial.moves
        if k[0] >= len(ms) or scene.match.fight.hitstop:
            return Intent()
        if k[0] == 0 and you.actionable or k[0] > 0 and (
                you.actionable or you.state == "attack" and you.connected and you.can_cancel(ms[k[0]])):
            k[0] += 1
            return Intent(attack=ms[k[0] - 1])
        return Intent()
    scene.intent = bot
    try:
        for _ in range(frames):
            scene.step()
            if scene.just_cleared:
                return True
        return False
    finally:
        del scene.intent


@pytest.mark.parametrize("fighter", ROSTER, ids=lambda c: c.name)
def test_every_trial_can_be_cleared(fighter):
    scene = TrialsScene(fighter, mode="quadrant", seed=1)
    App(scene, headless=(100, 30))
    assert [t.name for t in scene.trials] == [t.name for t in TRIALS]
    for i, trial in enumerate(scene.trials):
        scene.go(i)
        assert land(scene, trial), trial.name
    assert scene.cleared == set(range(len(TRIALS)))


def test_a_dropped_combo_starts_again():
    seen = []
    scene = TrialsScene(ROSTER[0], mode="quadrant", seed=1, on_clear=seen.append)
    app = App(scene, headless=(100, 30))
    you, it = scene.match.fighters
    you.x = it.x - 26
    you.start("jab")
    for _ in range(12):
        scene.step()
    assert scene.progress == 1
    for _ in range(40):                                    # nothing more: dropped
        scene.step()
    assert scene.progress == 0 and not seen
    assert land(scene, scene.trial) and seen == [0]
    app.dirty = True
    app.step(dt=0)
    text = app.screen.front.text()
    assert "trial 1/6: First chain" in text and "CLEAR" in text and "1 of 6 cleared" in text
    app.feed(Key("enter"))
    app.step(dt=0)
    assert scene.index == 1 and scene.progress == 0
    app.feed(Key("["))
    app.step(dt=0)
    assert scene.index == 0
    assert trials_for(ROSTER[0], [Trial("x", ("nothing",))]) == []
    with pytest.raises(HearthValueError):
        Trial("empty", ())


def test_trials_from_the_start(tmp_path):
    stats = Stats("trials", folder=tmp_path)
    select = trials(stats=stats, mode="quadrant", seed=1)
    app = App(select, headless=(100, 30))
    app.step(dt=0)
    for k in ("right", "z"):
        app.feed(Key(k))
        app.step(dt=0)
    scene = app.scene
    assert isinstance(scene, TrialsScene) and scene.match.characters[0].name == "Swift"
    assert land(scene, scene.trial) and stats["swift-1"] == 1
    scene.leave()
    assert app.scene is select
    app.feed(Key("z"))                                     # Swift again
    app.step(dt=0)
    assert app.scene.cleared == {0}                        # remembered


def test_a_fight_saved_and_watched_again(tmp_path):
    scene = VersusScene(level=6, left_level=3, mode="quadrant", seed=4, stage="harbour", replays=tmp_path)
    app = App(scene, headless=(100, 30))
    while not scene.match.over:
        scene.step()
    assert "save the replay" in " ".join(h[1] for h in scene.hints())
    app.feed(Key("s"))
    app.step(dt=0)
    path = scene.saved
    assert path is not None and path.parent == tmp_path
    replay = FightReplay.load(path)
    assert replay.stage.name == "Night Harbour" and len(replay.frames) == len(scene.frames)
    watch = VersusScene(replay=replay, mode="quadrant")
    app = App(watch, headless=(100, 30))
    while not watch.match.over:
        watch.step()
    assert watch.match.winner == scene.match.winner and watch.match.wins == scene.match.wins
    assert [f.hp for f in watch.match.fighters] == [f.hp for f in scene.match.fighters]
    app.dirty = True
    app.step(dt=0)
    assert "REPLAY" in app.screen.front.text() and "watch again" in app.screen.front.text()
    app.feed(Key("enter"))
    app.step(dt=0)
    assert watch.match.round == 1 and not watch.match.over
    (tmp_path / "bad.json").write_text("{}", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        FightReplay.load(tmp_path / "bad.json")


def test_trials_and_replays_from_the_command_line(tmp_path):
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("trials", build_parser().parse_args(["trials"]))
    assert isinstance(scene, SelectScene) and scene.solo
    fight = VersusScene(level=8, left_level=8, mode="quadrant", seed=1)
    App(fight, headless=(100, 30))
    for _ in range(300):
        fight.step()
    path = fight.save_replay(tmp_path / "f.json")
    scene, _ = _scene("replay", build_parser().parse_args(["replay", str(path)]))
    assert isinstance(scene, VersusScene) and scene.replay is not None and len(scene.replay.frames) == 300
    with pytest.raises(HearthValueError):
        _scene("replay", build_parser().parse_args(["replay"]))
    scene, _ = _scene("versus", build_parser().parse_args(["versus"]))
    assert scene.replays is not None and scene.replays.name == "replays"
