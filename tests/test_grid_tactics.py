import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.bench.tactics_ui import TacticsScene
from hearthglyph.engine.tactics import (JOBS, SAMPLE, Battle, Board, Placed, TacticsMap, Unit, job_from_data,
                                        job_to_data, jobs_from_data, jobs_to_data, load_tactics, save_tactics,
                                        side_struck)
from hearthglyph.errors import CorruptSaveError, HearthValueError
from hearthglyph.term import App, Key

FLAT = ["." * 10 for _ in range(6)]


def battle(units, rows=FLAT, heights=None, **kw):
    return Battle(Board(rows, heights), units, **kw)


def test_the_board_and_where_a_unit_can_go():
    with pytest.raises(HearthValueError):
        Board(["..?"])
    with pytest.raises(HearthValueError):
        Board(["..."], ["0x0"])
    rows = ["..T...", "..~...", "......"]
    heights = ["000300", "000000", "000000"]
    b = battle([Unit("knight", 1, 0, 0), Unit("flier", 1, 0, 2), Unit("fighter", 2, 1, 2)], rows, heights)
    knight, flier, foe = b.units
    reach = b.reach(knight)
    assert (3, 0) not in reach and (1, 1) in reach                      # a knight jumps 1: not up 3
    assert reach[(2, 0)] == 3                                            # forest costs 2
    assert (2, 1) not in reach                                           # water
    fly = b.reach(flier)
    assert (2, 1) in fly and (3, 0) in fly                               # fliers go over water and height
    assert (1, 2) not in fly and (2, 2) not in b.reach(knight)           # nobody passes an enemy... or stops on one
    assert b.path(knight, (1, 1))[0] == (0, 0) and b.path(knight, (1, 1))[-1] == (1, 1) and b.path(knight, (3, 0)) == []
    b.move(knight, (1, 0))
    assert knight.facing == "e" and knight.moved and b.reach(knight) == {(1, 0): 0}
    with pytest.raises(HearthValueError):
        b.move(foe, (2, 2))                                              # not their phase


def test_facing_height_ground_and_weapons_in_the_forecast():
    assert side_struck((5, 4), (5, 5), "n") == "front"
    assert side_struck((5, 6), (5, 5), "n") == "back"
    assert side_struck((6, 5), (5, 5), "n") == "side"
    rows = [".........", "....F...."]
    heights = ["000000000", "002000000"]
    b = battle([Unit("swordsman", 1, 1, 0), Unit("fighter", 2, 2, 0, "w"), Unit("archer", 1, 2, 1),
                Unit("flier", 2, 5, 1, "w"), Unit("soldier", 2, 4, 1, "w")], rows, heights)
    sword, axe, archer, flier, lance = b.units
    front = b.forecast(sword, axe)
    assert front.side == "front" and front.answer is not None
    axe.facing = "e"
    back = b.forecast(sword, axe)
    assert back.side == "back" and back.damage > front.damage and back.crit > front.crit and back.answer is None
    assert b.forecast(archer, flier).damage > b.forecast(archer, lance).damage * 1.5   # arrows bring fliers down
    assert b.in_reach(archer, (5, 1)) and not b.in_reach(archer, (3, 1))               # bows can't reach beside them
    assert b.in_reach(archer, (6, 1))                                                  # from 2 up: a tile further
    on_fort = b.forecast(sword, lance, frm=(3, 1))
    lance_out = battle([Unit("swordsman", 1, 3, 0), Unit("soldier", 2, 4, 0, "w")])
    assert on_fort.damage < lance_out.forecast(*lance_out.units).damage + 1            # the fort's armour
    assert b.forecast(sword, axe).damage > battle([Unit("swordsman", 1, 1, 0), Unit("soldier", 2, 2, 0, "w")]) \
        .forecast(*battle([Unit("swordsman", 1, 1, 0), Unit("soldier", 2, 2, 0, "w")]).units).damage  # sword beats axe


def test_striking_healing_and_phases():
    rows = ["......", "..F..."]
    b = battle([Unit("swordsman", 1, 1, 0), Unit("cleric", 1, 0, 0), Unit("fighter", 2, 2, 0, "w"),
                Unit("thief", 2, 2, 1, "n")], rows, seed=4)
    sword, cleric, axe, thief = b.units
    heard = []
    b.on_event = lambda name, data: heard.append(name)
    strikes = b.attack(sword, axe)
    assert strikes and strikes[0].by is sword and sword.acted and sword.facing == "e"
    assert axe.facing == "w" or not axe.alive
    with pytest.raises(HearthValueError):
        b.attack(sword, axe)                                              # once a phase
    sword.hp = 5
    assert b.heal(cleric, sword) > 0 and "healed" in heard
    assert b.end_phase() == 2 and b.turn == 1
    thief.hp = 3
    b.end_phase()
    assert b.phase == 1 and b.turn == 2 and not sword.acted
    b.phase = 2
    b.end_phase()                                                         # the next turn: the thief's in the fort...
    b.end_phase()
    assert thief.hp > 3 and "phase" in heard                              # ...and heals there


def test_winning_and_losing():
    b = battle([Unit("knight", 1, 0, 0, leader=True), Unit("archer", 1, 0, 1), Unit("fighter", 2, 5, 0, leader=True),
                Unit("soldier", 2, 5, 1)], goal="leader")
    assert b.outcome() is None
    b.units[2].hp = 0
    assert b.outcome() == "won"
    b.units[2].hp = 5
    b.units[0].hp = 0
    assert b.outcome() == "lost"
    r = battle([Unit("knight", 1, 0, 0), Unit("fighter", 2, 5, 0)])
    r.units[1].hp = 0
    assert r.outcome() == "won"
    with pytest.raises(HearthValueError):
        battle([Unit("knight", 1, 0, 0)], goal="flag")


def test_the_computer_takes_the_kill_and_comes_on():
    b = battle([Unit("fighter", 1, 0, 0), Unit("soldier", 1, 0, 3), Unit("fighter", 2, 3, 0, "w"),
                Unit("fighter", 2, 3, 3, "w")], seed=2)
    b.units[0].hp = 2                                                     # one of ours nearly down
    b.phase = 2
    to, target, facing = b.plan(b.units[2])
    assert target is b.units[0] and b.in_reach(b.units[2], target.at, to)
    far = battle([Unit("knight", 1, 0, 0), Unit("fighter", 2, 9, 5)])
    far.phase = 2
    to, target, _ = far.plan(far.units[1])
    assert target is None and abs(to[0]) + abs(to[1]) < 14              # it closes in
    results = set()
    for seed in range(4):
        s = SAMPLE.battle(seed=seed)
        while s.outcome() is None and s.turn < 40:
            s.play_ai()
        results.add(s.outcome())
    assert "won" in results                                               # the sample can be won


def test_levels_and_jobs_as_data(tmp_path):
    b = battle([Unit("swordsman", 1, 1, 0), Unit("fighter", 2, 2, 0, "w")], seed=1)
    sword = b.units[0]
    sword.xp = 95
    heard = []
    b.on_event = lambda name, data: heard.append(name)
    b.attack(sword, b.units[1])
    assert sword.level == 2 and "level" in heard
    for j in JOBS.values():
        assert job_from_data(job_to_data(j)) == j
    assert jobs_from_data(jobs_to_data(JOBS)) == JOBS
    with pytest.raises(HearthValueError):
        job_from_data({**job_to_data(JOBS["knight"]), "weapon": "spoon"})
    with pytest.raises(CorruptSaveError):
        job_from_data({"name": "x"})
    path = tmp_path / "ford.json"
    save_tactics(path, SAMPLE)
    back = load_tactics(path)
    assert back.rows == SAMPLE.rows and back.units == SAMPLE.units and back.title == "The ford"
    own = TacticsMap(FLAT, units=[Placed("brute", 1, 0, 0), Placed("knight", 2, 5, 0)],
                     jobs=jobs_to_data({**JOBS, "brute": job_from_data({**job_to_data(JOBS["fighter"]), "name": "brute"})}))
    assert own.battle().job(own.battle().units[0]).name == "brute"
    path.write_text("{\"format\": \"something\"}", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        load_tactics(path)


def test_the_lab_plays_a_battle():
    scene = TacticsScene(seed=3)
    app = App(scene, headless=(112, 26))
    app.step(dt=0)
    assert "Hale" in app.screen.front.text() and scene.mode == "idle"
    b = scene.battle
    for _ in range(400):
        if scene.mode == "over":
            break
        if scene.mode == "idle" and b.phase == 1:
            u = scene.ready()[0]
            to, target, _ = b.plan(u)
            scene.cursor = u.at
            app.feed(Key("enter"))
            app.step(dt=0)
            scene.cursor = to
            app.feed(Key("enter"))
            app.step(dt=0)
            names = [n for _, n in scene.actions]
            if target is not None and ("attack" in names or "heal" in names):
                app.feed(Key("h" if "heal" in names else "a"))
                app.step(dt=0)
                while scene.options[scene.pick] is not target:
                    app.feed(Key("right"))
                    app.step(dt=0)
                assert "→" in app.screen.front.text()                     # the forecast
                app.feed(Key("enter"))
            else:
                app.feed(Key("w"))
            app.step(dt=0)
            if scene.mode == "face":
                app.feed(Key("up"))
                app.feed(Key("enter"))
            app.step(dt=0)
        else:
            app.step(dt=0.5)
    assert scene.over == "won"
    app.feed(Key("r"))
    app.step(dt=0)
    assert scene.over is None and scene.battle.turn == 1


def test_taking_a_move_back_and_the_command(tmp_path):
    scene = TacticsScene()
    app = App(scene, headless=(112, 26))
    app.step(dt=0)
    u = scene.ready()[0]
    start = u.at
    for k in ("enter", "up", "enter"):
        app.feed(Key(k))
    app.step(dt=0)
    assert scene.mode == "act" and u.at != start
    app.feed(Key("escape"))
    app.step(dt=0)
    assert scene.mode == "move" and u.at == start and not u.moved
    save_tactics(tmp_path / "b.json", SAMPLE)
    s, title = _scene("tactics", build_parser().parse_args(["tactics", str(tmp_path / "b.json")]))
    assert isinstance(s, TacticsScene) and title == "tactics"


def test_a_sprite_for_every_job_and_which_way_it_looks():
    from hearthglyph.bench.tactics_looks import PALETTE, SPRITES, H, W, palette_for, sprite_for
    for name in JOBS:
        front, back = SPRITES[name]
        for rows in (front, back):
            assert len(rows) == H and all(len(r) == W for r in rows)
            assert set("".join(rows)) <= set(PALETTE) | {"T", "t", "."}
    assert sprite_for("knight", (1, 1)) == (SPRITES["knight"][0], False)        # towards us, to the right
    assert sprite_for("knight", (-1, -1)) == (SPRITES["knight"][1], True)       # away, to the left
    assert sprite_for("someone new", (1, 1))[0] == SPRITES["soldier"][0]
    blue, grey = dict(palette_for("#3a7ae8")), dict(palette_for("#3a7ae8", spent=True))
    assert blue["T"] == "#3a7ae8" and grey["T"] != blue["T"]


def test_up_close_turning_zooming_and_clicking():
    from hearthglyph.term import Mouse
    scene = TacticsScene(seed=3)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert scene.look == "iso" and scene.canvas is not None
    assert scene.on_board(0, -1) == (0, -1) and scene.on_screen("e") == (1, 1)
    app.feed(Key("t"))
    app.step(dt=0)
    assert scene.iso.view.turn == 1 and scene.on_board(0, -1) != (0, -1)
    up = scene.on_board(0, -1)
    x, y = scene.cursor
    app.feed(Key("up"))
    app.step(dt=0)
    assert scene.cursor == (x + up[0], y + up[1]) or not scene.battle.board.inside((x + up[0], y + up[1]))
    for _ in range(3):
        app.feed(Key("t"))
    app.feed(Key("+"))
    app.step(dt=0)
    assert scene.iso.view.turn == 0 and scene.iso.view.tile == 16
    u = scene.ready()[1]
    col, row = scene.iso.cell_of(scene.canvas, u.x + 0.5, u.y + 0.5)
    app.feed(Mouse(col, row + 1, "left", "press"))                           # the tile it stands on
    app.step(dt=0)
    assert scene.chosen is u and scene.mode == "move"
    app.feed(Key("v"))
    app.step(dt=0)
    assert scene.look == "top" and "[" in app.screen.front.text()


def test_the_white_and_black_knights():
    from hearthglyph.bench.tactics_factions import FACTIONS, FH, FW, MW
    from hearthglyph.bench.tactics_looks import faction_palette, shrink, sprite_for
    assert set(FACTIONS) == {"white", "black"}
    for f in FACTIONS.values():
        for name in JOBS:
            for rows in f.sprites[name]:
                width = MW if name in ("cavalier", "flier") else FW
                assert len(rows) == FH and all(len(r) == width for r in rows), (f.name, name)
                assert set("".join(rows)) - {"."} <= set(f.palette), (f.name, name)
    assert FACTIONS["white"].palette["P"] != FACTIONS["black"].palette["P"]        # blue plumes, red plumes
    assert sprite_for("knight", (1, 1), "black")[0] == FACTIONS["black"].sprites["knight"][0]
    assert sprite_for("knight", (1, 1), "nobody")[0] != FACTIONS["black"].sprites["knight"][0]
    assert dict(faction_palette("white", spent=True))["P"] != FACTIONS["white"].palette["P"]
    assert {"hero", "pegasus", "griffon", "sentinel"} <= set(FACTIONS["white"].sprites)
    assert "hero" in FACTIONS["black"].sprites and FACTIONS["black"].palette["V"] != FACTIONS["white"].palette["V"]
    assert sprite_for("knight", (1, 1), "black", "hero")[0] == FACTIONS["black"].sprites["hero"][0]
    assert sprite_for("flier", (1, 1), "black", "griffon")[0] == FACTIONS["black"].sprites["flier"][0]
    assert shrink(("AAB.", "AAB.", "....", "...."), 2, 2) == ("AB", "..")       # half clear still shows
    assert shrink(("AB", "BB"), 1, 1) == ("B",) and shrink(("A.", ".."), 1, 1) == (".",)
    assert shrink(("AB",), 5, 5) == ("AB",)                                            # never bigger


def test_battles_say_how_each_side_looks(tmp_path):
    assert SAMPLE.factions == {1: "white", 2: "black"}
    path = tmp_path / "ford.json"
    save_tactics(path, SAMPLE)
    back = load_tactics(path)
    assert back.factions == {1: "white", 2: "black"} and back.units[0].look == "hero"
    assert SAMPLE.battle().units[0].look == "hero"
    assert TacticsMap.from_data({**SAMPLE.to_data(), "factions": None}).factions == {}
    with pytest.raises(CorruptSaveError):
        TacticsMap.from_data({**SAMPLE.to_data(), "factions": {"one": "white"}})
    scene = TacticsScene(seed=3)
    app = App(scene, headless=(100, 30))
    app.step(dt=0)
    assert {f.faction for f in scene.figures()} == {"white", "black"}
    app.feed(Key("f"))
    app.step(dt=0)
    assert {f.faction for f in scene.figures()} == {None} and "factions" in app.screen.front.text()
