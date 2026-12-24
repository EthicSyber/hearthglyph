import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.tactics_ui import TacticsScene
from hearthglyph.engine import Stats
from hearthglyph.engine.tactics import STATS
from hearthglyph.errors import HearthValueError
from hearthglyph.games.banners import AFTER, BannersMenu, Campaign, CampaignScene, PracticeMenu, battles, trophies
from hearthglyph.games.title import TitleScene
from hearthglyph.term import App, Key


def game(tmp_path=None):
    menu = BannersMenu(stats=Stats("banners", save=False), save=False)
    app = App(menu, headless=(100, 30))
    app.step(dt=0)
    return menu, app


def press(app, *keys):
    for k in keys:
        app.feed(Key(k))
        app.step(dt=0)


def finish(scene, app, boost=0):
    """Let the computer play both sides of the lab's battle to the end."""
    b = scene.battle
    for u in b.units:
        if u.team == 1 and boost:
            u.gains = {s: u.gains.get(s, 0) + boost for s in STATS}
            u.hp = b.stat(u, "hp")
    while b.outcome() is None and b.turn < 40:
        b.play_ai()
    scene.judge()
    app.step(dt=0)
    return b.outcome()


def test_the_battles_are_ready_and_winnable():
    found = battles()
    assert [b.title for b in found] == ["The ford", "The hill fort", "The marsh road", "The black gate"]
    assert len(AFTER) == len(found) and len(trophies(Stats("banners", save=False), save=False).list) == 9
    for b in found:
        assert not b.problems({"white", "black"}) and b.goal == "leader" and b.factions == {1: "white", 2: "black"}
        assert any(p.name == "Hale" and p.leader for p in b.units)
        wins = 0
        for seed in range(6):
            s = b.battle(seed=seed)
            for u in s.units:
                if u.team == 1:
                    u.gains = {k: 1 for k in STATS}                           # a few levels, as a campaign would bring
                    u.hp = s.stat(u, "hp")
            while s.outcome() is None and s.turn < 40:
                s.play_ai()
            wins += s.outcome() == "won"
        assert wins >= 2, b.title


def test_levels_carry_and_the_fallen_stay_fallen(tmp_path):
    c = Campaign(folder=tmp_path)
    first = battles()[0]
    b = c.ready(first).battle(seed=1)
    c.prepare(b)
    hale = next(u for u in b.units if u.name == "Hale")
    rook = next(u for u in b.units if u.name == "Rook")
    hale.level, hale.xp, hale.gains = 3, 40, {"atk": 2}
    rook.hp = 0
    assert c.won(b) == ["Rook"] and c.next == 1 and c.last is not None
    again = Campaign(folder=tmp_path)                                         # kept between plays
    assert again.roster["Hale"] == {"level": 3, "xp": 40, "gains": {"atk": 2}} and again.fallen == ["Rook"]
    second = again.ready(battles()[1])
    assert not any(p.name == "Rook" for p in second.units) and again.joining(second) == ["Tamsin"]
    b2 = second.battle(seed=2)
    again.prepare(b2)
    hale2 = next(u for u in b2.units if u.name == "Hale")
    assert hale2.level == 3 and hale2.gains == {"atk": 2} and hale2.hp == b2.stat(hale2, "hp")
    assert again.again() and again.next == 0 and again.fallen == [] and again.last is None
    assert not again.again()
    again.start_over()
    assert Campaign(folder=tmp_path).next == 0


def test_playing_the_campaign_through(tmp_path):
    menu, app = game()
    press(app, "enter")
    scene = app.scene
    assert isinstance(scene, CampaignScene) and "Hale" in app.screen.front.text()
    for i in range(len(battles())):
        fight = scene.fight()
        app.step(dt=0)
        assert isinstance(app.scene, TacticsScene) and fight.again is False
        outcome = finish(fight, app, boost=3)
        assert outcome == "won", i
        press(app, "q")
        assert app.scene is scene
        if menu.campaign.last is not None and i < 3:                          # someone fell: fight it again
            press(app, "a")
            assert menu.campaign.next == i and isinstance(app.scene, TacticsScene)
            assert finish(app.scene, app, boost=3) == "won"
            press(app, "q")
    assert menu.campaign.done and menu.stats.get("won-4")
    assert "Every battle is won" in app.screen.front.text()
    press(app, "enter")
    assert app.scene is menu


def test_starting_over_and_practice():
    menu, app = game()
    menu.campaign.next = 2
    menu.refresh()
    assert "Continue" in app.screen.front.text() or menu.menu.items[0].label.startswith("Continue")
    press(app, "enter")
    press(app, "n")
    assert menu.campaign.next == 2                                            # asks first
    press(app, "n")
    assert menu.campaign.next == 0
    press(app, "escape", "down", "enter")
    assert isinstance(app.scene, PracticeMenu)
    press(app, "down", "enter")
    assert isinstance(app.scene, TacticsScene) and app.scene.map.title == "The hill fort" and app.scene.again


def test_the_command_and_the_title_screen():
    scene, title = _scene("banners", build_parser().parse_args(["banners"]))
    assert isinstance(scene, BannersMenu) and title == "Ember Banners"
    with pytest.raises(HearthValueError):
        _scene("banners", build_parser().parse_args(["banners", "9"]))
    scene, _ = _scene("banners", build_parser().parse_args(["banners", "3"]))
    scene.campaign.store = None
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert isinstance(app.scene, TacticsScene) and app.scene.map.title == "The marsh road"
    t = TitleScene()
    app = App(t, headless=(84, 30))
    app.step(dt=0)
    t.menu.index = [i.value for i in t.menu.items].index("banners")
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, BannersMenu)
