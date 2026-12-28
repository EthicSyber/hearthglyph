"""Tests for __TITLE__. Run them with: pytest"""
from hearthglyph.engine.arcade import ArcadeScene
from hearthglyph.engine.fight import Intent
from hearthglyph.engine.fightgame import endings, fighters, stages
from hearthglyph.engine.online import OnlineFight, check_fighter, check_stage
from hearthglyph.engine.select import SelectScene
from hearthglyph.engine.trials import TrialsScene, trials_for
from hearthglyph.engine.versus import Cpu, Match
from hearthglyph.term import App, Key

import game


def test_the_files_load():
    roster = fighters(game.HERE)
    assert len(roster) >= 2 and stages(game.HERE)
    for fighter in roster:
        assert fighter.art is not None and fighter.moves
    assert "*" in endings(game.HERE)


def test_a_match_between_two_computers_ends():
    a, b = fighters(game.HERE)[:2]
    match = Match(a, b, rounds=1)
    cpus = [Cpu(0, 5, 1), Cpu(1, 5, 2)]
    for _ in range(60 * 60 * 3):
        if match.over:
            break
        on = match.phase == "fight"
        match.step(*(c.intent(match.fight) if on else Intent() for c in cpus))
    assert match.over


def test_every_trial_can_be_landed():
    """Each fighter's trials, played move by move: each as soon as it can be."""
    for fighter in fighters(game.HERE):
        scene = TrialsScene(fighter, mode="quadrant", seed=1)
        App(scene, headless=(100, 30))
        assert trials_for(fighter)
        for i, trial in enumerate(scene.trials):
            scene.go(i)
            you, it = scene.match.fighters
            you.x = it.x - 26
            step = [0]

            def play(side, dummy=scene.intent):
                if side == 1:
                    return dummy(1)
                k = step[0]
                if k >= len(trial.moves) or scene.match.fight.hitstop:
                    return Intent()
                if k == 0 and you.actionable or k and (you.actionable or you.connected and you.can_cancel(trial.moves[k])):
                    step[0] += 1
                    return Intent(attack=trial.moves[k])
                return Intent()
            scene.intent = play
            for _ in range(240):
                scene.step()
                if scene.just_cleared:
                    break
            del scene.intent
            assert scene.just_cleared, f"{fighter.name}: {trial.name}"


def test_the_menu_opens_arcade(tmp_path):
    menu = game.game(replays=tmp_path)
    app = App(menu, headless=(100, 30))
    app.step(dt=0)
    assert "Arcade" in app.screen.front.text() and menu.title == game.TITLE.upper()
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, SelectScene)
    app.feed(Key("z"))
    app.step(dt=0)
    assert isinstance(app.scene, ArcadeScene)


def test_the_fighters_and_stages_can_play_online():
    """What's sent to the other player is checked there: these would pass."""
    for fighter in fighters(game.HERE):
        assert check_fighter(fighter.to_data(compact=True)).name == fighter.name
    for stage in stages(game.HERE):
        assert check_stage(stage.to_data()).name == stage.name


def test_hosting_shows_what_to_run(tmp_path):
    app = App(game.game(replays=tmp_path, online={"host": True, "port": 0, "name": "Ada"}), headless=(100, 30))
    app.step(dt=0)
    assert isinstance(app.scene, OnlineFight)
    assert f"--key {app.scene.link.key}" in app.screen.front.text() and "python game.py --join" in app.screen.front.text()
    app.close()
