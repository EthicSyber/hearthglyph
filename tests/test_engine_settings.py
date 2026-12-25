"""Shared game settings, colour aids, controls (rebinding, reading actions, replays), the settings
menu, stats and achievements."""
from __future__ import annotations

import math

import pytest

from hearthglyph.errors import HearthglyphException

from hearthglyph.engine import (Achievement, Achievements, AchievementsScene, Camera, Controls, GameScene,
                                GameSettings, Replay, SettingsScene, Stats)
from hearthglyph.errors import HearthValueError, RegistryError
from hearthglyph.games import options
from hearthglyph.term import App, motion
from hearthglyph.term.chroma import aid_palette, boost_contrast, confusable, daltonize, simulate, to_oklab
from hearthglyph.term.held import KeyFrame


@pytest.fixture(autouse=True)
def still_motion():
    yield
    motion.set_reduce_motion(False)


# ------------------------------------------------------------------------------- colour aids
def test_daltonize_separates_a_confused_pair():
    red, green = "#c84030", "#5a9a30"                          # confused in green-blind sight
    before = math.dist(to_oklab(simulate(red, "deuteranopia")), to_oklab(simulate(green, "deuteranopia")))
    after = math.dist(to_oklab(simulate(daltonize(red, "deuteranopia"), "deuteranopia")),
                      to_oklab(simulate(daltonize(green, "deuteranopia"), "deuteranopia")))
    assert before < 0.08 and after > before * 1.5                 # on its own: better; aid_palette: apart
    assert daltonize(red, "protanopia", 0) == red and daltonize("#808080", "deuteranopia") == "#808080"
    assert boost_contrast("#808080") != "#808080" and boost_contrast("#808080", 0) == "#808080"
    for bad in (lambda: daltonize(red, "achromatopsia"), lambda: daltonize(red, "protanopia", 2),
                lambda: boost_contrast(red, -1), lambda: aid_palette({}, "achromatopsia")):
        with pytest.raises(HearthValueError):
            bad()


def test_aid_palette_parts_confused_colours_and_leaves_the_rest():
    pal = {"danger": "#c84030", "safe": "#5a9a30", "leaf": "#4a8a3a", "sea": "#3070c0", "snow": "#f0f0f0"}
    for vision in ("protanopia", "deuteranopia", "tritanopia"):
        aided = aid_palette(pal, vision)
        assert confusable(aided, vision, 0.08) == []
        untouched = {k for k in pal if not any(k in pair for pair in confusable(pal, vision, 0.08))}
        assert all(aided[k] == pal[k] for k in untouched)
    as_list = aid_palette(list(pal.values()), "deuteranopia")
    assert isinstance(as_list, list) and as_list == list(aid_palette(pal, "deuteranopia").values())
    assert aid_palette({}, "tritanopia") == {}


# ------------------------------------------------------------------------------- settings
def test_settings_are_shared_with_the_title_options(tmp_path):
    s = GameSettings(folder=tmp_path)
    assert s["volume"] == 80 and s.volume() == pytest.approx(0.8) and s.volume("music") == pytest.approx(0.56)
    title = options.settings(tmp_path)
    title["theme"] = "moss"                                    # the title screen changes its option...
    s.set("color_aid", "deuteranopia")                         # ...and a game changes its own
    assert options.settings(tmp_path)["theme"] == "moss"       # neither loses the other's change
    assert GameSettings(folder=tmp_path)["color_aid"] == "deuteranopia"
    s.set("reduce_motion", "on")
    assert motion.reduce_motion() and s.shake_scale == 0 and not s.flashes
    s.set("reduce_motion", "off")
    s.set("shake", "half")
    s.set("flashes", "off")
    assert s.shake_scale == 0.5 and not s.flashes
    assert s.step("volume", 3) == 100 and s.step("volume", -20) == 0 and s.step("color_aid", 1) == "tritanopia"
    s.reset()
    assert s["volume"] == 80 and s["color_aid"] == "off" and options.settings(tmp_path)["theme"] == "moss"
    for key, value in (("volume", 101), ("volume", True), ("shake", "lots"), ("nope", 1)):
        with pytest.raises((HearthValueError, RegistryError)):
            s.set(key, value)
    with pytest.raises(RegistryError):
        s["nope"]
    assert s.get("nope", 3) == 3 and "volume" in repr(s)
    with pytest.raises(HearthValueError):
        s.volume("loud")


def test_hand_edited_values_fall_back(tmp_path):
    from hearthglyph.term.store import Settings
    from hearthglyph.engine.settings import DEFAULTS, _store
    raw = Settings(_store(tmp_path), {})
    raw.update(volume=500, shake="wobbly", color_aid="tritanopia")
    s = GameSettings(folder=tmp_path)
    assert s["volume"] == 80 and s["shake"] == "full" and s["color_aid"] == "tritanopia"
    s.reload()
    assert s["color_aid"] == "tritanopia" and DEFAULTS["volume"] == 80


def test_colour_aid_changes_palettes_styles_layers_and_shake(tmp_path):
    s = GameSettings(folder=tmp_path)
    pal = {"R": "#c84030", "G": "#5a9a30"}
    assert s.palette(pal) == pal and s.style("bold #c84030 on #101418") == "bold #c84030 on #101418"
    s.set("color_aid", "deuteranopia")
    aided = s.palette(pal)
    assert aided != pal and aided == aid_palette(pal, "deuteranopia") and s.palette(pal) == aided
    assert s.color("#c84030") == daltonize("#c84030", "deuteranopia")
    assert s.style("bold #c84030") == f"bold {s.color('#c84030')}" and s.style(None) is None
    assert s.color("red") == "red"
    s.set("color_aid", "high_contrast")
    assert s.color("#808080") == boost_contrast("#808080")
    from hearthglyph.engine.sample import kindle
    anim = kindle()
    before = dict(anim.layer("body").palette)
    cam = Camera(view=(10, 5))
    s.set("shake", "half")
    s.apply_to(camera=cam, animation=anim)
    assert cam.shake_scale == 0.5 and anim.layer("body").palette != before
    s.set("shake", "off")
    s.apply_to(camera=cam)
    cam.shake(1.0)
    assert cam.shaker.trauma == 0


# ------------------------------------------------------------------------------- controls
ACTIONS = {"left": ["left", "a"], "right": ["right", "D"], "jump": ["up", "space"], "attack": ["x"]}


def test_controls_rebind_take_keys_and_remember(tmp_path):
    c = Controls("demo", ACTIONS, folder=tmp_path, labels={"attack": "Swing"})
    assert c.keys("right") == ("right", "d") and c.label("right") == "Right: → / D" and c.label("attack") == "Swing: X"
    assert c.action_for("space") == "jump" and c.action_for("q") is None
    assert c.bind("attack", "space", "K") == [("space", "jump")]
    assert c.keys("jump") == ("up",) and c.keys("attack") == ("space", "k")
    c.add_key("jump", "w")
    again = Controls("demo", ACTIONS, folder=tmp_path)
    assert again.keys("attack") == ("space", "k") and again.keys("jump") == ("up", "w")
    again.reset("attack")
    assert again.keys("attack") == ("x",) and again.keys("jump") == ("up", "w")
    again.reset()
    assert Controls("demo", ACTIONS, folder=tmp_path).keys("jump") == ("up", "space")
    assert Controls("other", ACTIONS, folder=tmp_path).keys("attack") == ("x",)     # per game
    with pytest.raises(RegistryError):
        c.keys("fly")
    with pytest.raises(HearthValueError):
        Controls("x", {})
    assert c.actions == ["left", "right", "jump", "attack"] and "4 actions" in repr(c)


def test_reading_actions_from_a_steps_keys():
    c = Controls("demo", ACTIONS, save=False)
    f = KeyFrame(frozenset({"a", "right", "space"}), frozenset({"space"}), frozenset({"x"}),
                 (("a", 0.5), ("right", 0.1), ("space", 0.0)))
    act = c.read(f)
    assert act.down("left") and "jump" in act and act.tapped("jump") and not act.tapped("left")
    assert act.axis("left", "right") == 1                      # right was pressed last
    assert act.let_go("attack") and act.held_for("left") == 0.5 and act.held_for("attack") == 0
    still = c.read(KeyFrame(frozenset({"up"}), released=frozenset({"space"})))
    assert not still.let_go("jump")                            # up is still holding it


def test_controls_drive_a_game_and_replay():
    class Hop(GameScene):
        def __init__(self, controls):
            self.controls = controls
            self.x = 0
            self.jumps = 0

        def fixed_update(self, dt):
            act = self.controls.read(self.keys)
            self.x += act.axis("left", "right")
            self.jumps += act.tapped("jump")

    controls = Controls("hop", ACTIONS, save=False)
    controls.bind("jump", "k")
    live = Hop(controls)
    app = App(live, headless=(10, 3), fps=30)
    app.term.feed("\x1b[?27u\x1b[100u")                        # d: right
    rec = live.record()
    app.step(frames=10)
    app.term.feed("\x1b[107u\x1b[107;1:3u\x1b[100;1:3u")       # k tapped, d let go
    app.step(frames=10)
    live.stop_recording()
    assert live.jumps == 1 and live.x == 20
    again = Hop(controls)
    app2 = App(again, headless=(10, 3), fps=60)
    again.play(Replay.from_data(rec.to_data()))
    app2.step(frames=40)
    assert (again.x, again.jumps) == (live.x, live.jumps)


# ------------------------------------------------------------------------------- the menu
def test_the_settings_menu_changes_and_rebinds(tmp_path):
    s = GameSettings(folder=tmp_path)
    c = Controls("demo", ACTIONS, folder=tmp_path)
    scene = SettingsScene(s, c)
    app = App(scene, headless=(70, 24))
    app.feed("right")                                          # volume up
    app.step()
    assert s["volume"] == 90 and "█████████░  90" in app.snapshot()
    app.feed("down", "down", "down", "left")                   # colour aid back round
    app.step()
    assert s["color_aid"] == "high_contrast" and "stronger contrast" in app.snapshot()
    for _ in range(8):
        app.feed("down")                                       # past captions and mono to Jump
    app.feed("enter")
    app.step()
    assert scene.binding == "jump" and "Press the new key" in app.snapshot()
    app.feed("x")                                              # taken from attack
    app.step()
    assert c.keys("jump") == ("x",) and c.keys("attack") == () and "taken from Attack" in app.snapshot()
    app.feed("enter", "escape")
    app.step()
    assert c.keys("jump") == ("x",) and scene.message == "Unchanged."
    app.feed("enter", "backspace", "w")
    app.step()
    assert c.keys("jump") == ("x", "w") and "Added W" in scene.message
    app.feed("down", "down", "enter")                          # past Attack to Reset
    app.step()
    assert s["volume"] == 80 and c.keys("jump") == ("up", "space")
    app.feed("escape")
    app.step()
    assert app.scene is not scene or not app.running


# --------------------------------------------------------------------------- stats, trophies
def test_stats_count_and_keep_records(tmp_path):
    st = Stats("demo", folder=tmp_path, save_every=0)
    assert st.add("coins") == 1 and st.add("coins", 4) == 5 and st["missing"] == 0
    assert st.best("lap", 41.2, lower=True) and not st.best("lap", 45, lower=True) and st.best("lap", 40, lower=True)
    assert st.most("combo", 3) and not st.most("combo", 2)
    st.set("level", 2)
    again = Stats("demo", folder=tmp_path)
    assert again["coins"] == 5 and again["lap"] == 40 and again.get("combo") == 3 and again.get("x") is None
    again.reset()
    assert Stats("demo", folder=tmp_path).values == {} and "demo" in repr(again)


def test_achievements_unlock_by_stat_or_by_code_and_are_kept(tmp_path):
    app = App(AchievementsScene(Achievements("x", None, [], save=False)), headless=(70, 12))
    st = Stats("demo", folder=tmp_path, save_every=0)
    got = []
    defs = [Achievement("c1", "Shiny", "Pick up a coin", stat="coins", goal=1),
            Achievement("c100", "Hoarder", "Pick up 100 coins", stat="coins", goal=100),
            Achievement("well", "Down the well", "Find the well", hidden=True, icon="⚑")]
    ach = Achievements("demo", st, defs, app=app, on_unlock=got.append, folder=tmp_path)
    st.add("coins", 30)
    assert ach.has("c1") and not ach.has("c100") and ach.progress("c100") == 0.3 and ach.progress("well") == 0
    assert [a.id for a in got] == ["c1"] and "★ Shiny: Pick up a coin" in [t.text for t in app.toasts]
    assert ach.unlock("well") and not ach.unlock("well") and ach.count == (2, 3)
    later = Achievements("demo", Stats("demo", folder=tmp_path), defs, folder=tmp_path)
    assert later.has("well") and later.count == (2, 3)
    st2 = Stats("demo2", folder=tmp_path)
    st2.set("coins", 150)
    quiet = []
    already = Achievements("demo2", st2, defs, on_unlock=quiet.append, folder=tmp_path)
    assert already.has("c100") and quiet == []                 # earned before: no fanfare
    with pytest.raises(RegistryError):
        ach.has("nope")
    with pytest.raises(HearthValueError):
        Achievements("x", None, [defs[0], defs[0]], save=False)
    ach.reset()
    assert ach.count == (0, 3) and "0/3" in repr(ach)


def test_the_achievements_list():
    st = Stats("demo", save=False)
    defs = [Achievement("c1", "Shiny", "Pick up a coin", stat="coins", goal=1),
            Achievement("c100", "Hoarder", "Pick up 100 coins", stat="coins", goal=100),
            Achievement("well", "Down the well", "Find the well", hidden=True)]
    ach = Achievements("demo", st, defs, save=False)
    st.add("coins", 30)
    scene = AchievementsScene(ach)
    app = App(scene, headless=(70, 12))
    text = app.step()
    assert "1/3" in text and "★ Shiny" in text and "30/100" in text and "???" in text and "Down the well" not in text
    app.feed("down")
    app.step()
    assert scene.top == 1
    app.feed("escape")
    app.step()


def test_options_of_a_game_and_layouts():
    from hearthglyph.engine.settings import GameOptions
    spec = {"speed": ("Speed", (1, 2, 3), 2, "How fast."), "side": ("Side", ("left", "right"), "left", "Which hand.")}
    o = GameOptions("maze", spec)
    assert o["speed"] == 2 and o.step("speed") == 3 and o.step("speed") == 3 and o.step("side") == "right" and o.step("side") == "left"
    assert GameOptions("maze", spec)["speed"] == 3 and GameOptions("maze", spec, save=False)["speed"] == 2
    for wrong in (lambda: o.set("speed", 9), lambda: o.set("colour", 1), lambda: o["colour"], lambda: GameOptions("x", {"a": ("A", (1,), 2, "")})):
        with pytest.raises(HearthglyphException):
            wrong()
    o.reset()
    assert GameOptions("maze", spec)["speed"] == 2
    c = Controls("maze", {"go": ["up"], "hit": ["space"]}, layouts={"arrows": {"go": ["up"], "hit": ["space"]}, "wasd": {"go": ["w"], "hit": ["f"]}})
    assert c.layout == "arrows"
    c.use("wasd")
    assert c.layout == "wasd" and c.keys("go") == ("w",) and Controls("maze", {"go": ["up"], "hit": ["space"]}).keys("go") == ("w",)
    c.bind("go", "z")
    assert c.layout == "my own"
    with pytest.raises(HearthglyphException):
        c.use("dvorak")
