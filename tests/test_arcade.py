"""Arcade mode: the ladder, scores, continues, the boss and endings."""
from __future__ import annotations

import pytest

from hearthglyph.engine.arcade import ENDINGS, ArcadeScene, arcade, ladder, score
from hearthglyph.engine.roster import BOSS, ROSTER
from hearthglyph.engine.select import SelectScene
from hearthglyph.engine.settings import Stats
from hearthglyph.engine.versus import VersusScene
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key


def test_the_ladder_and_scores():
    plan = ladder(ROSTER[0], seed=3)
    names = [r.opponent.name for r in plan.rungs]
    assert sorted(names[:-1]) == ["Bulwark", "Swift"] and names[-1] == BOSS.name and plan.rungs[-1].boss
    assert [r.level for r in plan.rungs] == [2, 6, 7]
    assert len({r.stage.name for r in plan.rungs}) == 3
    assert ladder(ROSTER[0], ROSTER * 2, boss=None, start=1, top=5).rungs[-1].level == 5
    assert plan.ending("Swift") == ENDINGS["Swift"] and plan.ending("Nobody") == ENDINGS["*"]
    with pytest.raises(HearthValueError):
        ladder(ROSTER[0], [], boss=None)
    assert score(False, 500, 1000, 50, False) == 0
    assert score(True, 500, 1000, 50, False) == 1000 + 500 + 1000
    assert score(True, 1000, 1000, None, True) == 1000 + 1000 + 5000
    assert BOSS.moves["inferno"].meter == 50 and BOSS.hp > max(c.hp for c in ROSTER)


def win(scene: ArcadeScene, won: bool = True) -> None:
    fight = scene.fight
    m = fight.match
    m.phase, m.winner = "over", 0 if won else 1
    if not won:
        m.fighters[0].hp = 0
    scene.finished(m.winner)


def test_climbing_continuing_and_the_ending(tmp_path):
    stats = Stats("arcade", folder=tmp_path)
    left = []
    scene = ArcadeScene(ROSTER[1], ladder(ROSTER[1], seed=1), mode="quadrant", stats=stats, back=left.append, seed=1)
    app = App(scene, headless=(100, 30))
    app.step(dt=0.5)
    assert "fight 1 of 3" in app.screen.front.text()
    keys = lambda *ks: [(app.feed(Key(k)), app.step(dt=0)) for k in ks]
    keys("enter")
    assert isinstance(app.scene, VersusScene) and app.scene.cpus[1].level == 2
    win(scene)
    assert app.scene is scene and scene.state == "won" and scene.total > 1000
    keys("enter", "enter")
    assert scene.rung == 1 and isinstance(app.scene, VersusScene)
    before = scene.total
    win(scene, won=False)
    assert scene.state == "continue"
    keys("enter")
    assert scene.continues == 1 and scene.total == before // 2 and scene.rung == 1
    keys("enter")
    win(scene)
    keys("enter", "enter")
    assert scene.current.boss and app.scene.match.characters[1].name == BOSS.name
    win(scene)
    assert scene.state == "ending" and scene.best and stats["best-swift"] == scene.total
    app.step(dt=0.5)
    keys("enter")                                          # the ending typed at once
    assert scene.text.done
    keys("enter", "enter")
    assert left == [scene.total]


def test_giving_up_and_arcade_from_the_start():
    left = []
    scene = ArcadeScene(ROSTER[0], mode="quadrant", back=left.append, seed=2)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    app.feed(Key("enter"))
    app.step(dt=0)
    win(scene, won=False)
    for k in ("escape", "enter"):
        app.feed(Key(k))
        app.step(dt=0)
    assert left == [0] and scene.state == "over"

    select = arcade(mode="quadrant", seed=1)
    app = App(select, headless=(100, 30))
    app.step(dt=0)
    assert isinstance(select, SelectScene) and select.solo
    for k in ("right", "right", "z"):
        app.feed(Key(k))
        app.step(dt=0)
    climb = app.scene
    assert isinstance(climb, ArcadeScene) and climb.you.name == "Bulwark"
    assert "CHOOSE WHO YOU FACE" not in app.screen.front.text()
    climb.leave()
    assert app.scene is select and not any(select.chosen)


def test_arcade_from_the_command_line():
    from hearthglyph.__main__ import _scene, build_parser
    scene, _ = _scene("arcade", build_parser().parse_args(["arcade", "--lanes"]))
    assert isinstance(scene, SelectScene) and scene.solo
