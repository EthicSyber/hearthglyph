"""Ember Climb, the platformer showcase: its levels, foes, lifts, the Warden, and that every
level can be finished (runs found by a search, played back as replays)."""
import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine import Animation, Brain, Health, Patrol, Position, Replay
from hearthglyph.errors import CorruptSaveError
from hearthglyph.games import climb
from hearthglyph.games.title import TitleScene
from hearthglyph.term import App
from hearthglyph.term.held import KeyFrame

# Runs that reach each flag, in chunks of 9 steps (0.15 s): R right, RJ right and jump,
# Rj right with a short jump, N nothing, L left, J jump. (Ash Peak's is without the Warden.)
RUNS = {
    "1-hearth": ("R R RJ RJ R R RJ RJ R R R RJ R R RJ RJ R R RJ RJ R R R RJ RJ R R RJ R R R J RJ R R RJ RJ R "
                 "RJ RJ R R RJ RJ R R R R RJ RJ R RJ R R R Rj R R RJ R R R RJ RJ RJ R RJ RJ R RJ R R R RJ R R"),
    "2-mine": ("Rj R R RJ RJ R R RJ RJ R R RJ RJ R RJ R R R RJ R R RX Rj R R RJ R R R RJ RJ R R RJ RJ R RJ R "
                 "R RJ RJ R R R R RJ R R R R R RJ RJ R R R RJ RJ R R RJ RJ R R RJ R R R RJ RJ R R RJ RJ R R RJ "
                 "RJ R R R RJ RJ R R RJ R R RJ R R RJ RJ R R RJ R R RJ R R R RJ RJ R LJ RX R R R R R R RJ RJ R "
                 "R R R R R Rj R"),
    "3-peak": ("RJ RJ R R R RJ RJ R R RJ RJ R R R RJ RJ R R R R RJ RJ R R RJ R R R RJ R R RJ RJ R R R RJ RJ "
                 "R R R R R RJ RJ R R RJ RJ R R RJ R R R RJ RJ R R RJ RJ R R"),
}
CHUNK = 9
HOLD = {"R": {"right"}, "RJ": {"right", "up"}, "Rj": {"right", "up"}, "N": set(), "L": {"left"},
        "LJ": {"left", "up"}, "J": {"up"}, "RX": {"right"}}


def replay_of(run: str) -> Replay:
    rep = Replay(seed=1)
    prev: set = set()
    tick = 0
    for chunk in run.split():
        for i in range(CHUNK):
            held = set(HOLD[chunk])
            if chunk == "Rj" and i >= 3:
                held.discard("up")
            if chunk == "RX" and i == 0:
                held.add("x")
            rep.add(tick, KeyFrame(frozenset(held), frozenset(held - prev), frozenset(prev - held)))
            prev, tick = held, tick + 1
    return rep


def level(key):
    return next(lv for lv in climb.levels() if lv.key == key)


def start(key="1-hearth", talk=False):
    g = climb.Climb(level(key))
    app = App(g, headless=(80, 20), fps=60)
    app.term.feed("\x1b[?27u")                         # as if the terminal sends key releases
    if not talk:
        g.director.stop("intro")                       # before its first line: the runs start at step 0
    return g, app


def test_three_levels_in_order_each_with_a_start_a_flag_and_a_par():
    levels = climb.levels()
    assert [lv.name for lv in levels] == ["The Hearth", "The Ember Mine", "Ash Peak"]
    for lv in levels:
        kinds = {ch for ch, _, _ in lv.things}
        assert {"@", "G", "$"} <= kinds and lv.par > 0 and lv.intro
    assert "W" in {ch for ch, _, _ in levels[2].things}


def test_a_level_without_a_flag_is_refused():
    with pytest.raises(CorruptSaveError):
        climb.parse_level("; name: Oops\n@   \n####\n")
    lv = climb.parse_level("; name: Tiny\n; par: x\n; intro: Kindle: hi | Elder: bye\n@  G\n####\n", "tiny")
    assert lv.name == "Tiny" and lv.par == 60 and lv.intro == [("Kindle", "hi"), ("Elder", "bye")]


def test_the_intro_holds_the_hero_until_it_is_read():
    g, app = start(talk=True)
    app.step()
    assert g.director.talking
    app.term.feed("\x1b[1;1:1C")                       # hold right: nothing yet
    app.step(frames=30)
    assert g.hero[Position].x < 3 and g.elapsed == 0
    for _ in range(8):
        app.feed("enter")
        app.step(frames=5)
    assert not g.director.talking
    app.step(frames=40)
    assert g.hero[Position].x > 5


@pytest.mark.parametrize("key", list(RUNS))
def test_every_level_can_be_finished(key):
    g, app = start(key)
    if g.warden is not None:                           # the fight is tested on its own
        g.warden.entity.destroy()
        g.warden.awake = True
        g.gate.destroy()
        g.warden = None
    g.play(replay_of(RUNS[key]))
    app.step(frames=len(RUNS[key].split()) * CHUNK + 30)
    assert g.won and g.hits == 0 and g.elapsed <= g.level.par
    assert g.trophies.has(f"done-{key}") and g.trophies.has(f"par-{key}")
    assert g.stats.get(f"time-{key}") == pytest.approx(g.elapsed, abs=0.01)
    assert key in g.store.load("finished")
    assert g.store.load(f"ghost-{key}")


def test_the_sword_sees_off_a_walker_and_a_bat():
    g, app = start("2-mine")
    app.step()
    for bat in (True, False):
        foe = next(e for e in g.world.tagged("foe") if e.tagged("bat") == bat)
        foe.remove(Brain)                              # hold still, just ahead of the hero
        hx, hy = tuple(g.hero[Position])
        foe[Position].jump(hx + 4, hy + 2)
        g.hero[Animation].face(1)
        g.hurt_for = 0.6                               # a moment safe from it, still in control
        app.term.feed("\x1b[120u\x1b[120;1:3u")         # x down and up
        app.step(frames=20)
        assert not foe.alive
    assert g.stats["foes"] == 2


def test_a_bat_flutters_about_its_roost():
    g, app = start("2-mine")
    bat = g.world.tagged("bat")[0]
    seen = set()
    for _ in range(40):
        app.step(frames=6)
        seen.add(round(bat[Position].x))
    assert len(seen) > 4


def test_the_rising_lift_carries_the_hero_up():
    g, app = start("2-mine")
    lift = next(e for e in g.world.entities if Patrol in e and e[Patrol].points[0][0] == e[Patrol].points[1][0])
    x, y = tuple(lift[Position])
    g.hero[Position].jump(x, y - 4)
    app.step(frames=20)
    low = g.hero[Position].y
    app.step(frames=150)
    assert g.hero[Position].y < low - 3


def test_hearts_heal_and_falling_costs_one():
    g, app = start()
    g.hero[Health].hp = 2
    heart = g.world.tagged("heart")[0]
    x, y = tuple(heart[Position])
    g.hero[Position].jump(x - 1, y - 2)
    app.step(frames=3)
    assert g.hero[Health].hp == 3 and not heart.alive
    g.hero[Position].jump(30, 2)                       # over the first pit
    app.step(frames=60)
    assert g.hero[Health].hp == 2 and tuple(g.hero[Position]) == g.checkpoint


def test_the_warden_wakes_in_its_arena_and_falls_to_three_strikes():
    g, app = start("3-peak")
    w = g.warden
    assert not w.awake
    g.hero[Position].jump(w.arena + 2, 9)
    app.step(frames=2)
    assert w.awake
    g.hurt_for = 99                                    # the sparks don't matter here
    w.struck()                                         # not resting: no harm done
    assert w.entity[Health].hp == 3
    for left in (2, 1):
        w.resting = True
        w.struck()
        assert w.entity[Health].hp == left and not w.resting
        app.step(frames=10)
    gate = g.gate
    w.resting = True
    w.struck()
    assert not w.entity.alive and not gate.alive
    assert g.trophies.has("warden") and g.trophies.has("flawless")      # never hurt


def test_the_warden_rests_after_its_sparks():
    g, app = start("3-peak")
    g.seed = 3
    g.hurt_for = 99
    g.hero[Position].jump(g.warden.arena + 2, 9)
    rested = sparks = 0
    for _ in range(150):
        app.step(frames=6)
        g.hurt_for = 99
        rested += g.warden.resting
        sparks = max(sparks, len(g.world.tagged("spark")))
    assert rested and sparks >= 3


def test_levels_open_one_after_another():
    app = App(climb.LevelSelect(), headless=(80, 24))
    app.step()
    items = app.scene.menu.items
    assert [i.enabled for i in items[:3]] == [True, False, False]
    assert "locked" in app.snapshot()
    climb.LevelSelect().store.save("finished", ["1-hearth"])
    app = App(climb.LevelSelect(), headless=(80, 24))
    app.step()
    assert [i.enabled for i in app.scene.menu.items[:3]] == [True, True, False]
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, climb.Climb) and app.scene.level.key == "1-hearth"


def test_the_finish_menu_goes_on_to_the_next_level():
    g, app = start()
    flag = g.world.tagged("goal")[0]
    g.hero[Position].jump(flag[Position].x - 4, flag[Position].y - 1)
    app.term.feed("\x1b[1;1:1C")
    app.step(frames=40)
    assert g.won
    app.step(frames=240)
    assert "Well climbed!" in app.snapshot() and "On to The Ember Mine" in app.snapshot()
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, climb.Climb) and app.scene.level.key == "2-mine"


def test_the_pause_menu_opens_settings_and_achievements():
    g, app = start()
    app.feed("escape")
    app.step()
    assert "Paused" in app.snapshot()
    app.feed("down", "down", "down", "enter")          # Carry on, Play again, Levels, Settings
    app.step()
    assert "Settings" in app.snapshot()


def test_climb_from_the_command_line_and_the_title_menu():
    scene, title = _scene("climb", build_parser().parse_args(["climb"]))
    assert isinstance(scene, climb.LevelSelect) and title == "Ember Climb"
    app = App(TitleScene(), headless=(90, 30))
    app.step()
    values = [it.value for it in app.scene.menu.items]
    app.scene.menu.index = values.index("climb")
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, climb.LevelSelect)
