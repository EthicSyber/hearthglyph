"""Tests for __TITLE__. Run them with: pytest"""
import math

from hearthglyph.engine import Stats
from hearthglyph.engine.crawl import can_see
from hearthglyph.engine.dungeon import build_dungeon, check_dungeon
from hearthglyph.engine.leveledit import LevelFile
from hearthglyph.term import App, Key

import game


def start(**kw):
    g = game.Game(keep=False, **kw)
    app = App(g, headless=(80, 24), fps=30)
    app.step(dt=0)
    return g, app


def test_every_dungeon_builds_with_nothing_wrong():
    texts = game.levels()
    assert len(texts) >= 2
    for text in texts:
        assert check_dungeon(LevelFile.parse(text), game.BRUSHES, game.LEGEND) == []
        d = build_dungeon(text, game.LEGEND)
        assert d.keys and d.exits and d.level.check() == []


def test_the_imp_is_a_creature_of_ours():
    g, app = start()
    imps = [c for c in g.creatures if c.kind.name == "imp"]
    assert imps and imps[0].hp == game.IMP.hp


def test_imps_come_for_you_and_bite():
    g, app = start()
    imp = next(c for c in g.creatures if c.kind.name == "imp")
    g.you.x, g.you.y = imp.x - 3, imp.y
    g.you.sector = g.dungeon.level.sector_at(g.you.x, g.you.y)
    for _ in range(90):
        g.update(1 / 30)
    assert g.hp < g.hp_max


def test_falling_and_trying_again():
    g, app = start()
    g.hurt(500, "imp")
    assert g.dead
    app.feed(Key("enter"))
    app.step(dt=0)
    assert not g.dead and g.hp == g.hp_max


def walk_to(g, goal, ok=lambda cell: True, limit=4000):
    """Head for a grid cell, turning at each step, opening doors, fighting what's in sight."""
    d, you = g.dungeon, g.you
    for _ in range(limit):
        if g.finished:
            return True
        foes = [c for c in g.creatures if c.alive and math.hypot(c.x - you.x, c.y - you.y) < 8
                and can_see(d.level, (you.x, you.y, you.z + 1.4), (c.x, c.y, c.z), you.sector)]
        here = d.cell_of(you.x, you.y)
        if foes:
            c = min(foes, key=lambda c: math.hypot(c.x - you.x, c.y - you.y))
            tx, ty = c.x, c.y
        else:
            gx, gy = d.centre(*goal)
            if here == goal and math.hypot(gx - you.x, gy - you.y) < 0.6:
                return True
            prev, todo = {here: None}, [here]
            for cell in todo:
                for n in ((cell[0] + 1, cell[1]), (cell[0] - 1, cell[1]), (cell[0], cell[1] + 1),
                          (cell[0], cell[1] - 1)):
                    if n in d.cells and n not in prev and ok(n):
                        prev[n] = cell
                        todo.append(n)
            step = goal
            while prev.get(step) not in (None, here):
                step = prev[step]
            tx, ty = d.centre(*step)
        want = math.degrees(math.atan2(tx - you.x, -(ty - you.y))) % 360
        diff = (want - you.angle + 540) % 360 - 180
        you.turn(max(-9, min(9, diff)))
        if foes and abs(diff) < 12:
            if math.hypot(tx - you.x, ty - you.y) < 1.9:
                g.strike()
            else:
                g.bolt()
        elif not foes and abs(diff) < 30 and not you.walk(0.13, 0):
            you.walk(0.05, 0.1)
        g.machines.use(you, keys=g.keys)
        g.update(1 / 30)
    return False


def test_the_first_dungeon_can_be_got_out_of():
    g, app = start()
    d = g.dungeon
    locked = {cell for door in d.doors.values() if door["key"] for cell in door["cells"]}
    key = d.keys[0]
    assert walk_to(g, d.cell_of(key.x, key.y), ok=lambda c: c not in locked) and g.keys
    out = next(cell for cell, s in d.cells.items() if s == d.exits[0])
    assert walk_to(g, out) and g.finished


def test_the_editor_offers_the_imp_and_plays_in_this_game():
    ed = game.editor()
    assert "i" in ed.by_char and ed.problems == []
    app = App(ed, headless=(110, 30))
    app.step(dt=0)
    app.feed(Key("f5"))
    app.step(dt=0)
    assert isinstance(app.scene, game.Game) and not app.scene.keep


def test_records_are_kept():
    g, app = start()
    g.records = Stats(game.GAME, save=False)
    g.left(0, 12.5, g.stats)
    assert g.records["time-1"] == 12.5
