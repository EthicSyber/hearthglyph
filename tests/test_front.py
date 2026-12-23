import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.rts_ui import RtsScene
from hearthglyph.engine import Stats
from hearthglyph.engine.rts import KINDS, save_map
from hearthglyph.errors import HearthValueError
from hearthglyph.games.front import CampaignMenu, FrontMenu, SkirmishMenu, maps, missions, thumbnail, trophies
from hearthglyph.games.title import TitleScene
from hearthglyph.term import App, Key, Surface
from hearthglyph.term.buffer import Buffer


def home():
    menu = FrontMenu(stats=Stats("front", save=False), save=False)
    return menu, App(menu, headless=(110, 34))


def test_the_campaign_and_maps_are_sound():
    found = missions()
    assert [m.title for m in found] == ["1. First light", "2. The ford", "3. Cold iron", "4. Storm over Ashfall"]
    for m in found:
        assert m.player == 1 and m.briefing
        assert {t.kind for t in m.battle.things} <= set(KINDS)
        bad = [p for p in m.battle.problems() if p not in ("side 1 has no buildings", "there's nothing to harvest")]
        assert bad == [], m.title
    kinds = {t.kind for m in found for t in m.battle.things}
    assert {"medic", "apc", "hacker", "rocketeer", "spire"} <= kinds                   # each brings in something new
    assert found[3].computer == {2: 3} and any(t.tag == "spire" for t in found[3].battle.things)
    every = maps()
    assert [m.title for m in every][:3] == ["The river crossing", "Frost pass", "Ashfall"]
    for m in every:
        assert m.problems() == [] and m.teams == [1, 2], m.title
    assert len(trophies(Stats("front", save=False), save=False).list) >= 9


def test_the_campaign_opens_a_mission_at_a_time():
    menu, app = home()
    app.step(dt=0)
    assert "Ember Front" in app.screen.front.text()
    app.feed(Key("enter"))
    app.step(dt=0)
    campaign = app.scene
    assert isinstance(campaign, CampaignMenu)
    assert [i.enabled for i in campaign.menu.items][:4] == [True, False, False, False]
    assert "raiders' camp" in app.screen.front.text()                                  # the briefing shows
    app.feed(Key("enter"))
    app.step(dt=0)
    battle = app.scene
    assert isinstance(battle, RtsScene) and battle.briefing and not battle.lab and battle.run is not None
    app.feed(Key("enter"))
    app.feed(Key.parse("x"))
    app.step(dt=0)
    assert "lab's tools" in battle.message                                             # no free soldiers in a game
    battle.field.time = 400.0
    battle.run.end("won", "The camp's burned out.")
    app.step(dt=1 / 30)
    assert battle.over == "won" and menu.stats["won-1"] == 1 and menu.stats["time-1"] == 400.0
    app.feed(Key("escape"))                                                            # nothing chosen: leave
    app.step(dt=0)
    assert app.scene is campaign and campaign.menu.items[1].enabled
    assert "won · best 6.7 min" == campaign.menu.items[0].hint


def test_a_skirmish_is_set_up_and_won():
    menu, app = home()
    app.step(dt=0)
    app.feed(Key("down"))
    app.feed(Key("enter"))
    app.step(dt=0)
    sk = app.scene
    assert isinstance(sk, SkirmishMenu) and sk.chosen.title == "The river crossing"
    app.feed(Key("right"))                                                             # the next map
    app.feed(Key("down"))
    app.feed(Key("right"))                                                             # the other side
    app.feed(Key("down"))
    app.feed(Key("left"))                                                              # level 1
    app.step(dt=0)
    assert sk.chosen.title == "Frost pass" and sk.side == 2 and sk.level == 1
    assert "red, from the east" in app.screen.front.text()
    battle = sk.start()
    app.step(dt=0)
    assert app.scene is battle and battle.sel.team == 2 and battle.them is not None and battle.them.team == 1
    assert battle.them.level == 1
    for u in battle.field.units:
        if u.team == 1 and u.kind.building:
            u.hp = 0
    for _ in range(3):
        app.step(dt=1 / 30)
    assert battle.over == "won" and menu.stats["skirmish-won"] == 1 and menu.stats["best-level"] == 1
    assert menu.stats["map-Frost pass"] == 1
    battle.leave()
    app.step(dt=0)
    assert app.scene is sk


def test_your_own_maps_and_the_thumbnail(tmp_path):
    save_map(tmp_path / "mine.json", maps()[1])
    (tmp_path / "notes.json").write_text("{\"not\": \"a map\"}", encoding="utf-8")
    assert len(maps(tmp_path)) == len(maps()) + 1
    s = Surface(Buffer(40, 12))
    cols, rows = thumbnail(s, 0, 0, maps()[0], 40, 12)
    assert 0 < cols <= 40 and 0 < rows <= 12 and s.buffer.get(0, 0)[0] == "▀"
    assert thumbnail(s, 0, 0, maps()[0], 0, 5) == (0, 0)


def test_the_command_and_the_launcher():
    scene, title = _scene("front", build_parser().parse_args(["front"]))
    assert isinstance(scene, FrontMenu) and title == "Ember Front"
    with pytest.raises(HearthValueError):
        _scene("front", build_parser().parse_args(["front", "9"]))
    scene, _ = _scene("front", build_parser().parse_args(["front", "2"]))
    app = App(scene, headless=(110, 34))
    app.step(dt=0)
    assert isinstance(app.scene, RtsScene) and app.scene.mission.title == "2. The ford"
    t = TitleScene()
    app = App(t, headless=(84, 30))
    app.step(dt=0)
    t.menu.index = [i.value for i in t.menu.items].index("front")
    app.feed(Key("enter"))
    app.step(dt=0)
    assert isinstance(app.scene, FrontMenu)
