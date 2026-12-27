"""Metroidvanias (hearthglyph.engine.vania), with no screen, and on one."""
import copy

import pytest

from hearthglyph.engine.vania import Controls, Vania, VaniaScene, check_world, load_world
from hearthglyph.errors import HearthValueError
from hearthglyph.term import App, Key

E = "." * 16
WORLD = {
    "title": "Test deep", "screen": [16, 10], "hearts": 3, "start": {"room": "hall", "x": 2, "y": 8},
    "gates": {"C": "edge"}, "areas": {"halls": "The halls", "deep": "The deep"}, "final": "brute",
    "rooms": {
        "hall": {"area": "halls", "at": [0, 0], "name": "The hall", "tiles": [
            "################",
            "#...............",
            "#...............",
            "#...............",
            "#...............",
            "#..........=====",
            "#...............",
            "#...............",
            "#...............",
            "################"],
            "things": [{"kind": "shrine", "x": 4, "y": 8}, {"kind": "power", "power": "double", "x": 13, "y": 4}]},
        "east": {"area": "halls", "at": [1, 0], "tiles": [
            "################",
            "...............#",
            "...............#",
            "...............#",
            "...............#",
            "...............#",
            "..........C....#",
            "..........C....#",
            "....^.....C....#",
            "#######.########"],
            "things": [{"kind": "heart", "x": 13, "y": 8}, {"kind": "foe", "foe": "crawler", "x": 7, "y": 8}]},
        "pit": {"area": "deep", "at": [1, 1], "dark": True, "tiles": [
            "#######.########",
            "#..............#",
            "#..............#",
            "#..............#",
            "#..............#",
            "#..............#",
            "#..............#",
            "#..BBB.........#",
            "#>.............#",
            "################"],
            "things": [{"kind": "boss", "foe": "brute", "x": 10, "y": 8}, {"kind": "power", "power": "edge", "x": 3, "y": 8}]},
    },
    "foes": {"crawler": {"hp": 2, "move": "walk", "speed": 2},
             "brute": {"hp": 3, "move": "boss", "size": [1.2, 2], "damage": 1}},
}


def world(**changes):
    data = copy.deepcopy(WORLD)
    data.update(changes)
    return load_world(data)


def run(g, seconds, **held):
    out = []
    for i in range(int(seconds / 0.02)):
        c = Controls(**{k: (v(i) if callable(v) else v) for k, v in held.items()})
        g.step(0.02, c)
        out += g.events
    return out


def test_a_world_reads_and_names_its_mistakes():
    w = world()
    assert set(w.rooms) == {"hall", "east", "pit"} and w.screen == (16, 10) and w.start == ("hall", 2.0, 8.0)
    assert w.room_at(1, 1).key == "pit" and w.room_at(5, 5) is None and w.powers() == ["double", "edge"]
    assert check_world(w) == []
    bad = copy.deepcopy(WORLD)
    bad["rooms"]["hall"]["tiles"][3] = "#...."
    with pytest.raises(HearthValueError, match="room hall: tiles are 10 rows of 16"):
        load_world(bad)
    for change, words in (({"screen": [4, 4]}, "screen"), ({"start": {"room": "nowhere"}}, "nowhere"),
                          ({"gates": {"#": "edge"}}, "gate"), ({"final": "ghost"}, "ghost"),
                          ({"hearts": 0}, "hearts")):
        with pytest.raises(HearthValueError, match=words):
            world(**change)
    bad = copy.deepcopy(WORLD)
    bad["rooms"]["pit"]["at"] = [1, 0]
    with pytest.raises(HearthValueError, match="overlaps"):
        load_world(bad)
    bad = copy.deepcopy(WORLD)
    bad["rooms"]["east"]["tiles"][2] = "......Q........#"
    with pytest.raises(HearthValueError, match="'Q' isn't a tile"):
        load_world(bad)
    bad = copy.deepcopy(WORLD)
    bad["rooms"]["east"]["things"].append({"kind": "foe", "foe": "ghost", "x": 2, "y": 2})
    with pytest.raises(HearthValueError, match="no foe called 'ghost'"):
        load_world(bad)


def test_check_world_finds_open_edges_and_lost_powers():
    data = copy.deepcopy(WORLD)
    data["rooms"]["east"]["tiles"][1] = "................"
    data["gates"]["D"] = "sky"
    data["rooms"]["east"]["tiles"][3] = "..D............#"
    problems = check_world(load_world(data))
    assert any("right edge is open" in p for p in problems) and any("'sky'" in p for p in problems)


def test_running_jumping_and_walking_into_the_next_room():
    g = Vania(world())
    run(g, 0.3)
    assert g.hero.ground and g.hero.y == 9.0
    low = 9.0
    g.step(0.02, Controls(jump=True, jumped=True))
    for _ in range(60):
        g.step(0.02, Controls(jump=True))
        low = min(low, g.hero.y)
    assert 5.2 < 9.0 - low < 5.9                              # about five and a half tiles
    g = Vania(world())
    run(g, 0.3)
    g.step(0.02, Controls(jumped=True))                      # let go at once: a short hop
    low = 9.0
    for _ in range(60):
        g.step(0.02, Controls())
        low = min(low, g.hero.y)
    assert 9.0 - low < 2.0
    events = run(g, 3.0, right=True)
    assert ("room", "east") in events and g.room.key == "east"


def test_powers_double_jump_dash_and_climb():
    g = Vania(world())
    run(g, 0.3)
    run(g, 0.1, dash=True)
    assert g.hero.state != "dash"                             # no dash without the power
    g.powers += ["double", "dash", "climb"]
    tall = load_world({"screen": [16, 20], "start": {"room": "a", "x": 4, "y": 18},
                       "rooms": {"a": {"at": [0, 0], "tiles": ["#" * 16] + ["#" + "." * 14 + "#"] * 18 + ["#" * 16]}}})
    t = Vania(tall)
    t.powers.append("double")
    run(t, 0.3)
    low = 18.0
    for i in range(80):
        t.step(0.02, Controls(jump=True, jumped=i in (0, 18)))
        low = min(low, t.hero.y)
    assert 18.0 - low > 8                                     # the second jump goes higher
    run(g, 1.0)
    x = g.hero.x
    events = run(g, 0.3, right=True, dash=lambda i: i == 0)
    assert ("dash",) in events and g.hero.x - x > 8 * 0.3 + 1
    g.hero.x, g.hero.y = 2.0, 9.0
    run(g, 0.2)
    g.step(0.02, Controls(left=True, jump=True, jumped=True))   # up against the left wall
    run(g, 0.5, left=True, jump=True)
    assert g.hero.cling == -1 and g.hero.state == "cling"
    g.step(0.02, Controls(left=True, jumped=True, jump=True))   # and off it
    assert g.hero.vx > 0 and g.hero.cling == 0


def test_ledges_spikes_traps_and_the_shield():
    g = Vania(world())
    g.hero.x, g.hero.y = 13.5, 5.0                            # on the ledge
    run(g, 0.3)
    assert g.hero.ground and g.hero.y == 5.0
    run(g, 0.4, down=True, jumped=lambda i: i == 0)          # down through it
    assert g.hero.y > 5.5
    g = Vania(world())
    g._enter(g.world.rooms["east"], 2.5, 9.0)
    run(g, 0.2)
    events = run(g, 0.4, right=True)
    assert ("hurt", 1) in events and g.hero.x < 4 and g.hero.hp == 2   # spikes, and back to where she stood
    g = Vania(world())
    g._enter(g.world.rooms["pit"], 6.0, 9.0)
    g.foes = []
    g.hero.face = -1
    hurt = run(g, 2.6)
    assert ("hurt", 1) in hurt                                # the trap's bolt
    g.powers.append("shield")
    g.hero.hurt_left = 0
    blocked = run(g, 2.6, shield=True, left=lambda i: i == 0)
    assert ("block",) in blocked and ("hurt", 1) not in blocked


def test_gates_bosses_and_the_end():
    g = Vania(world())
    g._enter(g.world.rooms["east"], 9.0, 9.0)
    g.foes = []
    g.hero.face = 1
    events = run(g, 0.1, strike=lambda i: i == 0)
    assert any(e[0] == "clang" for e in events) and g.solid(10.5, 8.5)
    g.powers.append("edge")
    run(g, 0.5)
    events = run(g, 0.1, strike=lambda i: i == 0)
    assert any(e[0] == "break" for e in events) and not g.solid(10.5, 8.5)
    g._enter(g.world.rooms["pit"], 6.0, 9.0)
    assert g.solid(3.5, 7.5)                                  # the boss's walls stand
    brute = g.foes[0]
    for _ in range(3):
        brute.hp -= 1
    g._kill(brute)
    assert g.won and ("won",) in g.events and not g.solid(3.5, 7.5)


def test_shrines_death_saving_and_loading():
    g = Vania(world())
    events = run(g, 0.6, right=True)
    assert events.count(("shrine",)) == 1                     # once, on arriving
    assert g.shrine[0] == "hall"
    g._enter(g.world.rooms["east"], 6.0, 9.0)
    g.taken.add("hall:1")
    g.powers.append("double")
    g.broken.add(("east", 10, 8))
    g.hero.hp = 1
    g.hero.hurt_left = 0
    g._hurt(1, None)
    g.step(0.02)
    assert g.deaths == 1 and g.room.key == "hall" and g.hero.hp == g.hero.max_hp
    data = g.save()
    again = Vania.load(g.world, data)
    assert again.powers == ["double"] and again.broken == {("east", 10, 8)} and again.room.key == "hall"
    assert again.deaths == 1 and "east" in again.seen
    with pytest.raises(HearthValueError):
        Vania.load(g.world, {"shrine": ["nowhere", 1, 1]})


def test_hearts_dark_rooms_and_the_map():
    g = Vania(world())
    g._enter(g.world.rooms["east"], 12.0, 9.0)
    g.foes = []
    events = run(g, 0.5, right=True)
    assert ("heart",) in events and g.hero.max_hp == 4
    assert [r.key for r, seen in g.map_rooms()] == ["hall", "east"]
    g.powers.append("map")
    assert ("pit", False) not in [(r.key, s) for r, s in g.map_rooms()]   # the map shows areas you've been in
    g._enter(g.world.rooms["pit"], 6.0, 9.0)
    assert g.dark()
    g.powers.append("light")
    assert not g.dark()


def test_the_scene_plays_draws_and_keeps_the_game(tmp_path):
    from hearthglyph.term.store import Store
    store = Store("vania-test", kind="progress", folder=tmp_path)
    played = []
    scene = VaniaScene(world(), sound=played.append, store=store, name="test")
    for size in ((40, 12), (100, 30), (160, 50)):
        app = App(scene, headless=size)
        app.step(dt=0.05)
    app.feed(Key("right"))
    for _ in range(20):
        app.step(dt=0.05)
    assert "shrine" in played and store.load("test", default=None)        # rested and kept
    app.feed(Key("x"))
    app.step(dt=0.05)
    assert "strike" in played
    app.feed(Key("tab"))
    app.step(dt=0.05)
    assert scene.showing_map
    app.feed(Key("escape"))
    app.step(dt=0.05)
    assert not scene.showing_map
    scene.game._enter(scene.world.rooms["pit"], 6.0, 9.0)                  # a dark room draws
    app.step(dt=0.05)
    again = VaniaScene(world(), store=store, name="test")
    assert again.game.shrine[0] == "hall"


def test_a_running_jump_carries_on_without_key_releases(tmp_path):
    scene = VaniaScene(world())
    app = App(scene, headless=(100, 30))
    app.step(dt=0.05)
    assert not app.held.releases                      # like Apple Terminal: no word of keys let go
    for _ in range(5):
        app.step(dt=0.05)
    dt = 1 / 30
    app.feed(Key("right"))                            # held: after half a second it repeats
    for i in range(18):
        if i >= 15:
            app.feed(Key("right"))
        app.step(dt=dt)
    x0 = scene.game.hero.x
    app.feed(Key("space"))                            # the arrow stops repeating: it looks let go
    for _ in range(15):                               # half a second, well past the arrow's latch
        app.step(dt=dt)
    assert not scene.game.hero.ground
    assert scene.game.hero.x - x0 > 3.2               # but the jump carries her on, all the way up
    app.feed(Key("c"))
    app.step(dt=0.05)
    assert "Not yet" in scene.flash                   # a power not found yet says so


def test_a_room_can_say_what_it_needs():
    data = copy.deepcopy(WORLD)
    data["rooms"]["east"]["hint"] = {"power": "double", "text": "Too high to reach yet"}
    assert load_world(data).rooms["east"].hint == ("double", "Too high to reach yet")
    for bad in ({"power": "fly", "text": "x"}, {"power": "double"}, "double", {"power": "double", "text": " "}):
        data["rooms"]["east"]["hint"] = bad
        with pytest.raises(HearthValueError, match="hint"):
            load_world(data)
    data["rooms"]["east"]["hint"] = {"power": "double", "text": "Too high to reach yet"}
    for has, said in ((False, "Too high to reach yet"), (True, "")):
        scene = VaniaScene(load_world(data))
        app = App(scene, headless=(100, 30))
        app.step(dt=0.05)
        if has:
            scene.game.powers.add("double") if isinstance(scene.game.powers, set) else scene.game.powers.append("double")
        scene.game._enter(scene.game.world.rooms["east"], 3.0, 8.0)
        for ev in scene.game.events:
            scene._react(ev)
        assert (scene.flash == said) if said else ("Too high" not in scene.flash)


def test_spikes_read_as_teeth_even_when_small():
    from hearthglyph.engine.vania import _spikes

    class Canvas:
        def __init__(self):
            self.top = {}

        def fill(self, colour, x, y, w, h):
            for i in range(w):
                self.top[x + i] = min(self.top.get(x + i, 99), y)
    for w, h in ((3, 2), (4, 3), (8, 6), (14, 10)):
        c = Canvas()
        _spikes(c, "#c8c0d8", 0, 0, w, h)
        tops = [c.top[x] for x in range(w)]
        assert len(set(tops)) > 1 and max(tops) < h       # points and gaps, every column drawn


def test_a_kept_game_asks_to_carry_on_or_start_over(tmp_path):
    from hearthglyph.term.store import Store
    store = Store("test", folder=tmp_path)
    w = world()

    class Scene(VaniaScene):
        started = 0

        def on_new_game(self):
            self.started += 1

    fresh = Scene(w, store=store, name="game")
    assert not fresh.asking and fresh.started == 1            # nothing kept: straight in
    fresh.game.powers.add("double") if isinstance(fresh.game.powers, set) else fresh.game.powers.append("double")
    fresh._keep()
    scene = Scene(w, store=store, name="game")
    app = App(scene, headless=(100, 30))
    app.step(dt=0.05)
    assert scene.asking == "start" and scene.started == 0 and "Carry on" in app.snapshot()
    x = scene.game.hero.x
    app.feed(Key("right"))
    app.step(dt=0.3)
    assert scene.game.hero.x == x                             # nothing moves while it asks
    app.feed(Key("enter"))
    app.step(dt=0.01)                                    # carry on
    assert not scene.asking and scene.game.has("double")

    scene = Scene(w, store=store, name="game")
    app = App(scene, headless=(100, 30))
    app.step(dt=0.05)
    app.feed(Key("down"))
    app.step(dt=0.01)
    app.feed(Key("enter"))
    app.step(dt=0.01)                                    # start over ... asks again, "no" first
    assert scene.asking == "sure" and scene.choice == 0 and "will be lost" in app.snapshot()
    app.feed(Key("enter"))
    app.step(dt=0.01)                                    # no: back to the question
    assert scene.asking == "start" and scene.game.has("double")
    app.feed(Key("enter"))
    app.step(dt=0.01)
    app.feed(Key("2"))
    app.step(dt=0.01)                                        # yes
    assert not scene.asking and not scene.game.powers and scene.started == 1
    assert not store.exists("game")


def test_past_a_room_edge_the_next_room_tiles_count():
    g = Vania(world())
    g._enter(g.world.rooms["east"], 5.0, 8.0)
    assert g.tile(3, 10) == "#" and g.tile(7, 10) == "."     # the pit's own top row, below the east room
    assert g.tile(5, -1) == "#"                              # nothing above: rock
