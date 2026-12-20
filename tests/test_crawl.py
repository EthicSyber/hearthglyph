"""The first-person game layer (creatures, fighting, pickups, a run of dungeons) and Ember Crypt,
played through by a bot."""
from __future__ import annotations

import math

import pytest

from hearthglyph.__main__ import _scene, build_parser
from hearthglyph.engine import Stats
from hearthglyph.engine.crawl import CREATURES, Crawl, can_see
from hearthglyph.engine.dungeon import build_dungeon
from hearthglyph.errors import HearthValueError
from hearthglyph.games import crypt
from hearthglyph.games.title import TitleScene
from hearthglyph.term import App, Key


# ------------------------------------------------------------------------------- the bot
def route(d, a, b, ok):
    """A way across the grid from cell a to b that a walker can take (up only by lift)."""
    lifts = {s for tag in d.lifts for s in d.level.tagged(tag)}

    def floor(c):
        s = d.cells[c]
        return 0.0 if s in lifts else d.level.sectors[s].floor
    prev = {a: None}
    todo = [a]
    for c in todo:
        if c == b:
            break
        x, y = c
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if n in d.cells and n not in prev and ok(n) and (floor(n) - floor(c) <= 0.6 or d.cells[c] in lifts):
                prev[n] = c
                todo.append(n)
    if b not in prev:
        return None
    path, c = [], b
    while c:
        path.append(c)
        c = prev[c]
    return path[::-1]


def face(you, x, y, most=9.0):
    want = math.degrees(math.atan2(x - you.x, -(y - you.y))) % 360
    diff = (want - you.angle + 540) % 360 - 180
    you.turn(max(-most, min(most, diff)))
    return abs(diff)


def fight(sc):
    """Turn to the nearest creature in sight: swing close up, cast further off."""
    you = sc.you
    foes = [c for c in sc.creatures if c.alive and math.hypot(c.x - you.x, c.y - you.y) < 9
            and can_see(you.level, (you.x, you.y, you.z + 1.4), (c.x, c.y, c.z), you.sector)]
    if not foes:
        return False
    c = min(foes, key=lambda c: math.hypot(c.x - you.x, c.y - you.y))
    d = math.hypot(c.x - you.x, c.y - you.y)
    big = c.kind.hp > 50                                      # keep away from the big ones
    if face(you, c.x, c.y) < 12:
        if big and d < c.kind.reach + 1.2 and sc.embers >= sc.bolt_cost:
            you.walk(-0.16, 0)                                # back off and cast
            sc.bolt()
        elif d < 1.9:
            sc.strike()
        elif sc.embers >= sc.bolt_cost:
            sc.bolt()
        elif d > 2.0 and not big:
            you.walk(0.1, 0)
    return True


def go(sc, goal, ok=lambda n: True, limit=6000):
    for _ in range(limit):
        if sc.dead or sc.finished:
            return sc.finished
        d, you = sc.dungeon, sc.you
        if not fight(sc):
            here = d.cell_of(you.x, you.y)
            gx, gy = d.centre(*goal)
            if here == goal and math.hypot(gx - you.x, gy - you.y) < 0.6:
                return True
            path = route(d, here, goal, ok)
            if path is None:
                return False
            if face(you, *d.centre(*(path[1] if len(path) > 1 else goal))) < 30 and not you.walk(0.13, 0):
                you.walk(0.05, 0.1 if (you.x + you.y) % 2 < 1 else -0.1)   # caught on a corner: edge round it
            sc.machines.use(you, keys=sc.keys)
        sc.update(1 / 30)
    return False


def play_level(sc):
    """Fetch each key (without going through locked doors), then make for the way out."""
    d = sc.dungeon
    locked = {p for door in d.doors.values() if door["key"] for p in door["cells"]}
    for k in d.keys:
        if not go(sc, d.cell_of(k.x, k.y), ok=lambda n: n not in locked):
            return False
    out = next(c for c, s in d.cells.items() if s == d.exits[0])
    return go(sc, out) and sc.finished


ARENA = """; name: Pit
########
#@.....#
#......#
#.....E#
########
"""


def put(sc, name, x, y):
    """Add a creature to a running crawl."""
    from hearthglyph.engine.crawl import Creature
    c = Creature(sc.kinds[name], sc.dungeon.level, x, y)
    sc.creatures.append(c)
    sc.dungeon.things.append(c.thing)
    return c


# ------------------------------------------------------------------------------- tests
def test_seeing_through_rooms_and_doors():
    d = build_dungeon("#########\n#@..D...#\n#...#..E#\n#########")
    lv = d.level
    eye = (*d.centre(1, 1), 1.6)
    assert can_see(lv, eye, (*d.centre(3, 2), 1.0))
    assert can_see(lv, eye, (*d.centre(6, 1), 1.0))               # the door's open in the level...
    m = d.machines()                                               # ...until it's a door: shut
    assert not can_see(lv, eye, (*d.centre(6, 1), 1.0))
    m.start("door 1")
    for _ in range(40):
        m.update(0.05)
    assert can_see(lv, eye, (*d.centre(6, 1), 1.0))
    assert not can_see(lv, eye, (*d.centre(6, 2), 1.0))           # round the corner


def test_creatures_come_bite_and_fall():
    sc = Crawl(ARENA, mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    rat = put(sc, "rat", 9.0, 3.0)
    for _ in range(60):
        sc.update(1 / 30)
    assert rat.state in ("chase", "attack") and math.hypot(rat.x - sc.you.x, rat.y - sc.you.y) < 1.6
    for _ in range(60):
        sc.update(1 / 30)
    assert sc.hp < 100 and sc.stats.hurt > 0
    for _ in range(200):
        if not rat.alive:
            break
        fight(sc)
        sc.update(1 / 30)
    assert not rat.alive and sc.stats.beaten == 1 and rat.thing.frames[0] == list(CREATURES["rat"].frames["dead"][0])
    hurt = sc.stats.hurt
    for _ in range(60):
        sc.update(1 / 30)
    assert sc.stats.hurt == hurt                                    # the dead don't bite


def test_wisps_throw_and_bolts_cost_embers():
    sc = Crawl(ARENA, mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    wisp = put(sc, "wisp", 11.0, 5.0)
    for _ in range(120):
        sc.update(1 / 30)
    assert sc.stats.hurt > 0 and wisp.alive                         # its sparks found you
    face(sc.you, wisp.x, wisp.y, 360)
    sc.embers = 30
    assert sc.bolt() and sc.embers == 30 - sc.bolt_cost and sc.bolts
    sc.update(1 / 30)
    assert not sc.bolt()                                            # still casting
    for _ in range(30):
        sc.update(1 / 30)
    assert wisp.hp < CREATURES["wisp"].hp
    sc.embers = 3
    sc.cast = 0
    assert not sc.bolt() and "embers" in sc.message


def test_pickups_falling_and_trying_again():
    sc = Crawl(ARENA.replace("#@.....#", "#@h....#"), mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    heart = sc.pickups[0]
    sc.you.walk(2.0, 0)                                             # over the heart: full, so left
    sc.update(1 / 30)
    assert heart.visible
    sc.hurt(30, "rat")
    sc.update(1 / 30)
    assert not heart.visible and sc.hp == 95
    sc.hurt(200, "ghoul")
    assert sc.dead and "ghoul" in sc.message and sc.stats.deaths == 1
    x = sc.you.x
    app.feed(Key("up"))
    app.step(dt=0.5)
    assert sc.you.x == x                                            # the dead don't walk
    app.feed(Key("enter"))
    app.step(dt=0)
    assert not sc.dead and sc.hp == 100 and sc.pickups[0].visible


def test_a_run_of_dungeons():
    done = []
    texts = [ARENA, ARENA.replace("Pit", "Deeper Pit")]
    sc = Crawl(texts, on_finish=lambda s, st: done.append((s, st)), mode="quadrant")
    app = App(sc, headless=(80, 24))
    app.step(dt=0)
    out = next(c for c, s in sc.dungeon.cells.items() if s == sc.dungeon.exits[0])
    assert go(sc, out)
    assert sc.finished and sc.index == 0 and "Deeper" in sc.message
    for _ in range(70):
        sc.update(1 / 30)
    assert sc.index == 1 and sc.dungeon.name == "Deeper Pit" and not sc.finished
    assert go(sc, out) and done and done[0][0] == pytest.approx(sum(done[0][1].levels))
    with pytest.raises(HearthValueError):
        Crawl([])
    with pytest.raises(HearthValueError):
        Crawl(ARENA.replace("#......#", "#..r...#"), creatures={})  # a rat, and no rats known


def test_ember_crypt_can_be_played_through():
    stats = Stats(crypt.GAME, save=False)
    sc = crypt.EmberCrypt(stats=stats, save=False, mode="quadrant")
    app = App(sc, headless=(90, 28))
    app.step(dt=0)
    sc.trophies = crypt.trophies(stats, app, save=False)
    assert [crypt.LevelFile.parse(t).meta["name"] for t in sc.levels] == crypt.names() == [
        "The Cellar Stair", "The Drowned Crypt", "The Warden's Hall"]
    for i in range(3):
        assert sc.index == i
        assert play_level(sc), f"stuck in {sc.dungeon.name}"
        for _ in range(70):
            sc.update(1 / 30)
    assert not any(c.alive for c in sc.creatures if c.kind.name == "warden")
    assert {"done-1", "done-2", "done-3", "warden", "out"} <= set(sc.trophies.unlocked)
    assert stats["time-all"] > 0 and stats["beaten"] >= 5
    app.feed(Key("enter"))                                          # from the start again
    app.step(dt=0)
    assert sc.index == 0 and not sc.finished


def test_crypt_from_the_command_line_and_the_title_menu(tmp_path):
    from hearthglyph.engine.dungeonedit import DungeonEditor
    scene, title = _scene("crypt", build_parser().parse_args(["crypt"]))
    assert isinstance(scene, crypt.EmberCrypt) and title == "Ember Crypt" and len(scene.levels) == 3
    path = tmp_path / "pit.txt"
    path.write_text(ARENA, encoding="utf-8")
    scene, _ = _scene("crypt", build_parser().parse_args(["crypt", str(path)]))
    assert len(scene.levels) == 1 and not scene.own
    scene, _ = _scene("dungeon", build_parser().parse_args(["dungeon"]))
    assert isinstance(scene, Crawl)
    ed, _ = _scene("dungeonedit", build_parser().parse_args(["dungeonedit"]))
    assert isinstance(ed, DungeonEditor) and "The Warden's Hall" in ed.starters
    app = App(TitleScene(), headless=(90, 30))
    app.step()
    values = [it.value for it in app.scene.menu.items]
    app.scene.menu.index = values.index("crypt")
    app.feed("enter")
    app.step()
    assert isinstance(app.scene, crypt.EmberCrypt)
    app.feed(Key("t"))
    app.step()
    assert type(app.scene).__name__ == "AchievementsScene"
