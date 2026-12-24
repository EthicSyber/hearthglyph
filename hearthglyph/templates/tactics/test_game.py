"""Tests for __TITLE__. Run them with: pytest"""
import game
from hearthglyph.bench.jobedit import JobEditor
from hearthglyph.bench.tactics_ui import TacticsScene
from hearthglyph.term import App, Key


def test_every_battle_can_be_played():
    found = game.battles()
    assert len(found) >= 2
    for b in found:
        assert b.problems({"white", "black"}) == [], b.title
        assert any(p.leader for p in b.units if p.team == 1) and any(p.leader for p in b.units if p.team == 2)


def test_the_ranger_is_ours():
    ranger = game.jobs()["ranger"]
    assert ranger.weapon == "bow" and ranger.reach == (2, 4)
    b = game.battles()[0].battle(seed=1)
    ash = next(u for u in b.units if u.job == "ranger")
    assert b.job(ash).reach == (2, 4)                                         # the battle fights with our jobs


def test_each_battle_can_be_won():
    for b in game.battles():
        wins = 0
        for seed in range(5):
            fight = b.battle(seed=seed)
            while fight.outcome() is None and fight.turn < 40:
                fight.play_ai()                                               # the computer plays both sides
            wins += fight.outcome() == "won"
        assert wins >= 2, b.title


def test_winning_opens_the_next_battle():
    t = game.Title(keep=False)
    app = App(t, headless=(80, 30))
    app.step(dt=0)
    assert t.open(0) and not t.open(1)
    app.feed(Key("enter"))
    app.step(dt=0)
    scene = app.scene
    assert isinstance(scene, TacticsScene)
    for u in scene.battle.units:
        if u.team == 2 and u.leader:
            u.hp = 0                                                          # their captain falls
    scene.judge()
    assert scene.over == "won" and t.records["won-1"] == 1
    scene.leave()
    app.step(dt=0)
    assert app.scene is t and t.open(1)


def test_the_editors_use_these_jobs():
    ed = game.editor()
    app = App(ed, headless=(100, 30))
    app.step(dt=0)
    assert "ranger" in ed.jobs and ed.problems == []
    app.feed(Key("g"))
    app.step(dt=0)
    assert isinstance(app.scene, TacticsScene)
    jobs = game.job_editor()
    assert isinstance(jobs, JobEditor) and "ranger" in jobs.jobs()
