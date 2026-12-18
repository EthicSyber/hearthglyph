"""Tests for __TITLE__. Run them with: pytest"""
from hearthglyph.engine import Animation, Health, Position, Replay
from hearthglyph.term import App
from hearthglyph.term.sound import Player

import game


def start(**kw):
    g = game.Game(**kw)
    app = App(g, headless=(60, 14), fps=30)
    app.term.feed("\x1b[?27u")                     # as if the terminal sends key releases
    app.step()
    return g, app


def press(app, key_code):
    app.term.feed(f"\x1b[{key_code}u\x1b[{key_code};1:3u")


def test_the_level_has_a_start_a_flag_and_coins():
    tiles, things = game.read_level()
    kinds = {ch for ch, _, _ in things}
    assert {"@", "G", "$"} <= kinds and tiles.width > 40


def test_running_right_picks_up_the_first_coins():
    g, app = start()
    app.term.feed("\x1b[1;1:1C")                   # hold right
    app.step(frames=40)
    assert g.hero[Position].x > 8 and g.coins >= 1 and g.stats["coins"] >= 1


def test_jumping_and_coins_make_sounds(tmp_path):
    g, app = start()
    heard = []
    g.settings.sounds = Player(command=heard.append, enabled=True, folder=tmp_path)   # listens, plays nothing
    press(app, 32)                                  # space: jump
    app.term.feed("\x1b[1;1:1C")                    # hold right
    app.step(frames=30)
    assert "jump" in g.settings.sounds.played and "coin" in g.settings.sounds.played and heard


def test_spikes_hurt_and_the_checkpoint_brings_you_back():
    g, app = start()
    spikes = next(e for e in g.world.tagged("spikes"))
    x, y = tuple(spikes[Position])
    g.hero[Position].jump(x - 1, y - 2)
    app.step(frames=2)
    assert g.hits == 1 and g.hero[Health].hp == 2
    g.hero[Health].hp = 1
    g.hurt_for = 0
    g.hurt(None)
    assert g.hero[Health].hp == 3 and tuple(g.hero[Position]) == g.checkpoint


def test_the_sword_sees_off_a_walker():
    g, app = start()
    foe = g.world.tagged("foe")[0]
    fx, fy = tuple(foe[Position])
    g.hero[Position].jump(fx - 5, fy - 2)
    g.hero[Animation].face(1)
    press(app, 120)                                # x
    app.step(frames=10)
    assert not foe.alive and g.stats["foes"] == 1


def test_falling_into_a_pit_costs_a_heart():
    g, app = start()
    g.hero[Position].jump(38, 6)                   # over the first pit (columns 38 to 40)
    app.step(frames=40)
    assert g.hero[Health].hp == 2 and g.hero[Position].x < 39


def test_reaching_the_flag_wins_and_keeps_a_ghost_and_a_replay(tmp_path, monkeypatch):
    monkeypatch.setattr(game, "REPLAYS", tmp_path)
    g, app = start()
    flag = g.world.tagged("goal")[0]
    g.hero[Position].jump(flag[Position].x - 4, flag[Position].y - 1)   # standing, just short of it
    app.term.feed("\x1b[1;1:1C")
    app.step(frames=30)
    assert g.won and g.trophies.has("finish") and g.store.load("ghost")
    assert Replay.load(tmp_path / "last.replay").length > 0
    app.step(frames=120)                           # the celebration, then the menu
    assert "Well run!" in app.snapshot()


def test_the_menu_opens_settings_and_achievements():
    g, app = start()
    app.feed("escape")
    app.step()
    assert "Paused" in app.snapshot()
    app.feed("down", "down", "enter")              # Settings
    app.step()
    assert "Colour aid" in app.snapshot()
    app.feed("escape", "down", "enter")            # back, then Achievements
    app.step()
    assert "Achievements" in app.snapshot()


def test_the_hero_art_can_be_edited():
    from hearthglyph.engine import load_look
    look = load_look(game.HERO_ART, name="body")
    assert len(look.sheet) == 12                    # every frame the clips use


def test_the_level_editor_plays_the_level_and_comes_back():
    ed = game.editor()
    app = App(ed, headless=(100, 24), fps=30)
    app.step()
    assert not ed.problems                         # level.txt has a start and a flag
    app.feed("f5")
    app.step()
    assert isinstance(app.scene, game.Game)
    app.feed("escape")
    app.step()
    app.feed("down", "down", "down", "enter")      # Carry on, Play again, Settings, Back to the editor
    app.step()
    assert app.scene is ed
