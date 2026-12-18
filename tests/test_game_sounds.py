"""Sound in the games: menus, Alien Chase, the card table, Ashen Deep's battles, Ember Climb, and
the shared volume."""
import pytest

from hearthglyph.cards.game import REGISTRY
from hearthglyph.cards.ui import TableScene
from hearthglyph.engine import GameSettings, Position
from hearthglyph.games import chase, climb, options
from hearthglyph.games.options import apply
from hearthglyph.realm.battle import BattleEvent
from hearthglyph.realm.ui import _play_event
from hearthglyph.realm.geometry import Vec
from hearthglyph.term import App, Menu, MenuItem
from hearthglyph.term.sound import TUNES, Player, set_ui_sounds, ui_sound


@pytest.fixture
def heard(monkeypatch):
    """Every sound the games ask for, by name (nothing really plays)."""
    got = []
    monkeypatch.setattr(options, "play", lambda name, **kw: got.append((name, kw.get("pan"))) or True)
    return got


def names(heard):
    return [n for n, _ in heard]


def test_tunes_render_and_play_by_name(tmp_path):
    for name, tune in TUNES.items():
        assert tune.name == name and 0.5 < tune.length < 4 and max(abs(v) for v in tune.render()) > 0.1
    got = []
    p = Player(command=got.append, enabled=True, folder=tmp_path)
    assert p.play("fanfare") and p.play("victory") and len(got) == 2


def test_menus_click_only_when_a_game_says_so(tmp_path):
    got = []
    p = Player(command=got.append, enabled=True, folder=tmp_path)
    menu = Menu([MenuItem("a"), MenuItem("b")], on_select=lambda it: None)
    menu.move(1)
    assert got == [] and not ui_sound("blip")                    # tools are quiet
    try:
        set_ui_sounds(p)
        menu.move(-1)
        menu.select()
        assert p.played == ["blip", "select"]
        set_ui_sounds(lambda: None)
        assert not ui_sound("blip")
    finally:
        set_ui_sounds(None)
    menu.move(1)
    assert p.played == ["blip", "select"]


def test_games_turn_the_menu_sounds_on_and_tools_off(tmp_path):
    from hearthglyph.term import sound
    try:
        apply(None, options.settings(tmp_path), sound=True)
        assert sound._ui is options.sounds
        apply(None, options.settings(tmp_path))
        assert sound._ui is None
    finally:
        set_ui_sounds(None)


def test_the_volume_setting_sets_the_players_volume(tmp_path):
    gs = GameSettings(tmp_path)
    assert gs.sounds.volume == pytest.approx(0.8)                 # volume 80, effects 100
    gs.set("volume", 50)
    gs.set("effects_volume", 50)
    assert gs.sounds.volume == pytest.approx(0.25)
    got = []
    gs.sounds = Player(command=got.append, enabled=True, folder=tmp_path / "w")
    assert gs.play("coin") and gs.sounds.volume == pytest.approx(0.25) and len(got) == 1
    gs.set("volume", 0)
    assert not gs.play("coin")


def test_alien_chase_sounds(heard):
    g = chase.ChaseScene(width=6, height=3, aliens=1, seed=1, intro=False)
    g.aliens = [Vec(3, 1)]
    g.player = Vec(0, 1)
    g.move(Vec(-1, 0))                                           # the wall
    assert names(heard)[-1] == "bump"
    g.aliens = [Vec(1, 1)]
    g.move(Vec(1, 0))                                            # onto the alien: caught, and won
    assert names(heard)[-2:] == ["coin", "fanfare"]


def test_the_card_table_sounds(heard):
    scene = TableScene(REGISTRY["hearts"], seed=1)
    App(scene, headless=(100, 32)).step()
    scene._act(scene.game.actions(scene.state)[0], True)
    assert "card" in names(heard)
    scene.state.finish([scene.viewer])
    scene._show_result()
    assert names(heard)[-1] == "victory"
    scene.state.winners = [scene.viewer + 1]
    scene._show_result()
    assert names(heard)[-1] == "defeat"


def test_battle_events_sound_from_their_side(heard):
    class Fighter:
        def __init__(self, hero):
            self.is_hero, self.max_hp = hero, 40
    hero, foe = Fighter(True), Fighter(False)
    _play_event(BattleEvent("damage", "Hit!", foe, amount=5))
    _play_event(BattleEvent("damage", "Critical! Burn!", hero, amount=5, element="fire"))
    _play_event(BattleEvent("heal", "Healed", hero, amount=9))
    _play_event(BattleEvent("ko", "Down", foe))
    _play_event(BattleEvent("info", "Nothing", None))
    assert heard == [("hit", -0.4), ("whoosh", 0.4), ("thud", 0.4), ("chime", 0.4), ("thud", -0.4)]


def test_ember_climb_sounds(tmp_path):
    g = climb.Climb(climb.levels()[0])
    got = []
    g.settings.sounds = Player(command=got.append, enabled=True, folder=tmp_path)
    app = App(g, headless=(80, 20), fps=60)
    g.director.stop("intro")
    app.term.feed("\x1b[?27u\x1b[32u\x1b[32;1:3u\x1b[1;1:1C")    # jump, then hold right
    app.step(frames=90)
    played = g.settings.sounds.played
    assert "jump" in played and "coin" in played and got
    flag = g.world.tagged("goal")[0]
    g.hero[Position].jump(flag[Position].x - 4, flag[Position].y - 1)
    app.step(frames=40)
    assert g.won and "fanfare" in played
