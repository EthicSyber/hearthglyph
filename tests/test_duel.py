"""Ember Duel: its files, its fighters, and every mode on its menu."""
from __future__ import annotations

import json

import pytest

from hearthglyph.engine.arcade import ArcadeScene
from hearthglyph.engine.fight import TRAINEE, Character, Intent
from hearthglyph.engine.online import OnlineFight
from hearthglyph.engine.select import SelectScene
from hearthglyph.engine.settings import Stats
from hearthglyph.engine.training import TrainingScene
from hearthglyph.engine.trials import TrialsScene
from hearthglyph.engine.versus import SOUNDS, Cpu, Match, VersusScene
from hearthglyph.games.duel import DuelMenu, boss, endings, fighters, stages
from hearthglyph.term import App, Key
from hearthglyph.term.sound import Player, read_wav

from test_trials_replays import land


def test_the_files():
    roster = fighters()
    assert [c.name for c in roster] == ["Kindle", "Hollis", "Pip", "The Lamplighter"]
    assert boss().name == "Cinder Warden" and boss().hp == 1500
    assert [s.name for s in stages()] == ["The Hearth", "Ember Mine", "Ash Peak", "Lamplit Harbour", "Lantern Shrine"]
    ends = endings()
    assert set(ends) == {c.name for c in roster} | {"*"}
    for c in roster:
        assert c.art.posed and len(c.art.costumes) == 2 and set(c.art.frames) >= set(c.art.poses)
    pip, hollis = roster[2], roster[1]
    assert pip.hp < roster[0].hp < hollis.hp and pip.walk > hollis.walk
    assert pip.stand_hurt[0].h < roster[3].stand_hurt[0].h       # small and tall


def test_softer_sounds_in_the_duel_alone(tmp_path):
    heard = []
    player = Player(command=heard.append, enabled=True, folder=tmp_path)
    menu = DuelMenu(sounds=player, stats=Stats("duel", folder=tmp_path))
    assert menu.sounds.prepare(*SOUNDS) == len(SOUNDS)
    ready = set(tmp_path.glob("*.wav"))
    for name in SOUNDS:
        assert menu.sounds.play(name)
    assert player.played == list(SOUNDS)                          # by the names captions know them by
    assert {*heard} == ready == set(tmp_path.glob("*.wav"))       # none made while playing

    def loudness(path):
        samples = read_wav(path)[0]
        return sum(s * s for s in samples)
    soft, heard[:] = list(heard), []
    for name in SOUNDS:
        player.play(name)                                         # as any other game would
    assert len({*soft, *heard}) == 2 * len(SOUNDS)
    for quiet, usual in zip(soft, heard):
        assert 0.3 < loudness(quiet) / loudness(usual) < 0.75


def test_compact_fighter_files(tmp_path):
    path = tmp_path / "t.json"
    TRAINEE.save(path, compact=True)
    small = path.stat().st_size
    TRAINEE.save(path)
    assert small * 5 < path.stat().st_size
    TRAINEE.save(path, compact=True)
    back = Character.load(path)
    assert back.art.frames == TRAINEE.art.frames and back.to_data() == TRAINEE.to_data()
    assert "frames" not in json.loads(path.read_text(encoding="utf-8"))["art"] or \
        not json.loads(path.read_text(encoding="utf-8"))["art"]["frames"]


@pytest.mark.parametrize("index", range(4), ids=["Kindle", "Hollis", "Pip", "Lamplighter"])
def test_every_fighter_can_clear_every_trial(index):
    you = fighters()[index]
    scene = TrialsScene(you, mode="quadrant", seed=1)
    App(scene, headless=(100, 30))
    assert len(scene.trials) == 6
    for i, trial in enumerate(scene.trials):
        scene.go(i)
        assert land(scene, trial), trial.name


def test_every_fighter_wins_some():
    """At the same level, every fighter beats some of the others: nobody's hopeless."""
    roster = fighters()
    wins = {c.name: 0 for c in roster}
    for i, a in enumerate(roster):
        for j, b in enumerate(roster):
            if i == j:
                continue
            m = Match(a, b, rounds=1)
            cpus = [Cpu(0, 6, 10 * i + j), Cpu(1, 6, 10 * j + i + 100)]
            for _ in range(60 * 60 * 3):
                if m.over:
                    break
                on = m.phase == "fight"
                m.step(*(c.intent(m.fight) if on else Intent() for c in cpus))
            if m.winner is not None:
                wins[a.name if m.winner == 0 else b.name] += 1
    assert all(n >= 1 for n in wins.values()), wins


def test_the_menu(tmp_path):
    menu = DuelMenu(mode="quadrant", stats=Stats("duel", folder=tmp_path), replays=tmp_path / "replays", seed=1)
    app = App(menu, headless=(100, 30))
    app.step(dt=0)
    keys = lambda *ks: [(app.feed(Key(k)), app.step(dt=0)) for k in ks]
    text = app.screen.front.text()
    assert "Kindle · Hollis · Pip · The Lamplighter" in text and "Arcade" in text
    keys("enter")                                           # arcade: choose, then the ladder
    select = app.scene
    assert isinstance(select, SelectScene) and select.solo
    keys("z")
    climb = app.scene
    assert isinstance(climb, ArcadeScene) and climb.plan.rungs[-1].opponent.name == "Cinder Warden"
    assert climb.plan.ending("Pip") == endings()["Pip"]
    climb.leave()
    keys("escape")
    assert app.scene is menu
    keys("down", "right", "right")
    assert menu.level == 5 and "level 5" in menu.menu.items[1].hint
    keys("enter")
    assert isinstance(app.scene, SelectScene) and app.scene.level == 5 and not app.scene.two
    assert [s.name for s in app.scene.stages][0] == "The Hearth"
    keys("escape")
    keys("down", "enter")
    assert app.scene.two
    keys("escape", "down", "enter")
    assert isinstance(app.scene, OnlineFight)
    keys("escape", "down", "enter", "z")
    assert isinstance(app.scene, TrainingScene) and app.scene.stage.name == "The Hearth"
    app.scene.leave()
    keys("escape", "down", "enter", "z")
    assert isinstance(app.scene, TrialsScene)
    app.scene.leave()
    keys("escape", "down", "enter")                         # no replays yet: says so
    assert "No replays yet" in app.screen.front.text() or app.scene is not menu
    keys("escape")
    while app.scene is not menu:
        app.pop(app.scene)
    fight = VersusScene(fighters()[0], fighters()[1], level=8, left_level=8, mode="quadrant", seed=1,
                        replays=tmp_path / "replays")
    App(fight, headless=(100, 30))
    for _ in range(200):
        fight.step()
    fight.save_replay()
    keys("enter")
    assert app.scene.__class__.__name__ == "FilePicker"
    app.pop(app.scene)
    keys("down", "enter")
    assert menu.lanes and "Sidesteps: on" in menu.menu.items[7].label


def test_duel_from_the_title_and_the_command_line():
    from hearthglyph.__main__ import _scene, build_parser
    from hearthglyph.games.title import TitleScene
    scene, _ = _scene("duel", build_parser().parse_args(["duel"]))
    assert isinstance(scene, DuelMenu)
    title = TitleScene()
    app = App(title, headless=(100, 30))
    app.step(dt=0)
    title.menu.index = [i.value for i in title.menu.items].index("duel")
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, DuelMenu)
    app.scene.leave()
    assert app.scene is title
