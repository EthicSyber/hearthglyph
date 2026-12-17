"""Walking: feet that move, glides between tiles, a camera that follows, and the walk preview."""
from __future__ import annotations

from hearthglyph.realm import art, mapart
from hearthglyph.realm.geometry import Vec
from hearthglyph.realm.ui import Adventure, ExploreScene
from hearthglyph.realm.walking import STEP, Walker
from hearthglyph.term import App
from hearthglyph.term.motion import set_reduce_motion
from hearthglyph.term.pixels import PixelCanvas


def test_a_walk_cycle_lifts_one_foot_then_the_other():
    stand = ("..hh..", ".hssh.", ".CCCC.", ".CCCC.", ".b..b.", ".B..BB")
    left, still, right, still2 = art.walk_cycle(stand)
    assert still == still2 == stand
    assert left[-1] == "....BB" and left[-2] == ".B..b."               # the left boot leaves the ground
    assert right[-1] == ".B...." and right[-2] == ".b..BB"
    assert left[:4] == right[:4] == stand[:4]                          # the body stays put
    assert all(len(r) == len(stand[0]) for f in (left, right) for r in f)


def test_figures_without_feet_hop_and_every_drawing_walks():
    blob = ("......", ".oooo.", "oooooo", "oooooo")
    frames = art.walk_cycle(blob)
    assert frames[0] == blob and frames[2] != blob and len(frames[2]) == len(blob)
    drawings = [mapart.PLAYER[n] for n in mapart.ZOOMS] + [mapart.PERSON[n] for n in mapart.PERSON]
    drawings += [d for _, sizes in mapart.PEOPLE.values() for d in sizes.values()]
    for rows in drawings:
        left, _, right, _ = art.walk_cycle(tuple(rows))
        assert left != tuple(rows) and right != tuple(rows) and left != right, rows


def test_the_walker_glides_one_tile_and_jumps_further():
    w = Walker()
    w.track("me", Vec(3, 3), "town")
    assert w.state("me", 8) == (0, 0, -1)
    w.track("me", Vec(4, 3), "town")
    assert w.state("me", 8) == (-8, 0, 2)                              # still on the tile before
    w.update(STEP * 0.5)
    dx, dy, f = w.state("me", 8)
    assert -6 <= dx <= -2 and dy == 0 and f == 2
    w.update(STEP * 0.3)
    assert w.state("me", 8)[2] == 3                                   # feet together again
    w.update(STEP)
    assert w.state("me", 8) == (0, 0, -1)
    w.track("me", Vec(4, 4), "town")
    assert w.state("me", 8)[:2] == (0, -8) and w.state("me", 8)[2] == 0   # the other foot this time
    w.track("me", Vec(9, 9), "town")
    assert not w.walking("me")
    w.track("me", Vec(9, 10), "cave")                                 # next door, but somewhere else
    assert not w.walking("me")
    w.forget({"you"})
    assert not w.places


def test_reduced_motion_steps_without_gliding():
    set_reduce_motion(True)
    w = Walker()
    w.track(1, Vec(0, 0))
    w.track(1, Vec(1, 0))
    assert w.state(1, 8) == (0, 0, 2)


def test_the_map_draws_walkers_off_their_tile():
    adv = Adventure(7)
    a = adv.area
    still, moved = PixelCanvas(80, 60), PixelCanvas(80, 60)
    cam = Vec(adv.pos.x * 8 - 36, adv.pos.y * 8 - 28)
    mapart.render(still, a, cam, 8, 0.0, None, adv.pos)
    mapart.render(moved, a, cam, 8, 0.0, None, adv.pos, player_walk=(-4, 0, 0))
    assert still.px != moved.px


def test_kindle_glides_and_the_camera_follows():
    sc = ExploreScene(Adventure(7))
    sc.zoom = 8
    app = App(sc, headless=(100, 30))
    app.step(dt=1 / 30)
    cam0 = sc._pix[0]
    start = sc.adv.pos
    sc.try_move(Vec(1, 0))
    assert sc.adv.pos == start + Vec(1, 0)
    app.step(dt=1 / 60)                                                # still where she was
    assert sc.walker.state("player", 8)[0] == -8 and sc._pix[0] == cam0
    app.step(dt=1 / 30)
    dx, _, frame = sc.walker.state("player", 8)
    assert dx < 0 and frame >= 0
    assert 0 < sc._pix[0].x - cam0.x < 8                               # part way there
    for _ in range(10):
        app.step(dt=1 / 30)
    assert sc.walker.state("player", 8) == (0, 0, -1) and sc._pix[0].x - cam0.x in (0, 8)


def test_the_sprite_editor_previews_a_walk():
    from hearthglyph.realm.spriteedit import SpriteEditor
    ed = SpriteEditor()
    app = App(ed, headless=(100, 34))
    app.step()
    app.feed("w")
    app.step(dt=0.13)
    assert ed.walk and ed.playing and "walking" in app.snapshot()
    stand = tuple(ed.frames[ed.cur])
    assert tuple(ed.preview_frame()) in art.walk_cycle(stand)
