"""Developer tools: the overlay's numbers and boxes, the screen's redraw counts, system timings,
hot reload of levels and sprites (and of broken files), and the files they read."""
from __future__ import annotations

import os
import time

import pytest

from hearthglyph.engine import (Box, Camera, DevOverlay, GameScene, HotReload, Look, Position, Sprite,
                                Tiles, World, load_look, save_look)
from hearthglyph.engine.devtools import draw_box
from hearthglyph.engine.sample import kindle
from hearthglyph.errors import CorruptSaveError, HearthValueError, StateError, StorageError
from hearthglyph.term import App, Scene


class Game(GameScene):
    def __init__(self):
        self.world = World()
        self.hero = self.world.spawn(Position(3, 2), Box(4, 3), Sprite("@"))
        self.world.spawn(Position(10, 1), Sprite("*"))
        self.camera = Camera(self.hero, view=(30, 10))

    def fixed_update(self, dt):
        self.world.step(dt)
        self.camera.update(dt)

    def draw(self, s):
        self.world.draw(s, self.alpha, origin=self.camera.origin(self.alpha, s))


def ticking(start=0.0, step=1 / 30):
    t = [start]

    def clock():
        t[0] += step
        return t[0]
    return clock


# --------------------------------------------------------------------------- toolkit bits
def test_the_screen_counts_what_each_frame_redraws_and_apps_draw_overlays():
    seen = []

    class Still(Scene):
        word = "hello"

        def draw(self, s):
            s.text(0, 0, self.word)
    scene = Still()
    app = App(scene, headless=(20, 4))
    app.overlays.append(lambda s: (seen.append(s.width), s.text(0, 3, "over")))
    app.step()
    assert app.screen.last_cells == 80 and app.screen.last_bytes > 0   # the first frame: everything
    app.step()
    assert app.screen.last_cells == 0                         # nothing changed
    scene.word = "help!"
    app.step()
    assert app.screen.last_cells == 2                         # "p!" over "lo"
    assert seen == [20, 20, 20] and app.frame_ms >= 0 and "over" in app.snapshot()


def test_world_timings_only_when_profiling():
    w = World()
    w.spawn(Position(0, 0))
    w.step(0.1)
    assert w.timings == {}
    w.profile = True
    w.step(0.1)
    w.step(0.1)
    assert set(w.timings) == {"brains", "movement", "animations", "lifetimes"}
    assert all(ms >= 0 for ms in w.timings.values())


# ------------------------------------------------------------------------------ overlay
def test_the_overlay_reports_and_toggles():
    scene = Game()
    app = App(scene, headless=(70, 16), fps=30)
    dev = DevOverlay(world=scene.world, camera=scene.camera, scene=scene).attach(app)
    dev.clock = ticking()
    dev.watch("hero", lambda: scene.hero[Position]).watch("oops", lambda: 1 / 0)
    assert scene.world.profile
    app.step(frames=40)
    assert dev.fps == pytest.approx(30, rel=0.01) and dev.steps_per_second == pytest.approx(60, rel=0.05)
    assert "fps" not in app.snapshot()                        # hidden until F3
    app.feed("f3")
    app.step()
    text = app.snapshot()
    assert "30.0 fps" in text and "logic" in text and "2 entities" in text and "camera" in text
    assert "hero: Position(3, 2)" in text and "<ZeroDivisionError" in text and "keys (timed)" in text
    assert "movement" in text and "redrew" in text
    app.feed("f3")
    app.step()
    assert "fps" not in app.snapshot()
    with pytest.raises(StateError):
        dev.attach(app)
    with pytest.raises(HearthValueError):
        dev.watch("x", 5)
    dev.detach()
    dev.detach()
    assert app.overlays == [] and "f3" not in app.global_keys


def test_the_overlay_warns_about_slow_frames_and_pauses():
    scene = Game()
    app = App(scene, headless=(70, 16), fps=30)
    dev = DevOverlay(scene=scene, shown=True).attach(app)
    dev.clock = ticking(step=0.1)                             # 10 frames a second: slow
    app.step(frames=5, dt=0.5)                                # long frames drop time
    scene.paused = True
    app.step()
    lines = dict(dev.lines())
    assert any("10.0 fps" in t for t in lines) and dev.lines()[0][1] == "#e07060"
    assert any("paused" in t for t in lines) and any("dropped" in t for t in lines)


def test_boxes_outline_entities_where_they_are_drawn():
    scene = Game()
    app = App(scene, headless=(30, 10), fps=30)
    dev = DevOverlay(world=scene.world, camera=scene.camera, scene=scene).attach(app)
    app.step()
    app.feed("f4")
    app.step()
    rows = app.snapshot().splitlines()
    ox, oy = scene.camera.origin(1.0)
    x, y = 3 - ox, 2 - oy
    assert rows[y][x:x + 4] == "┌┄┄┐" and rows[y + 2][x:x + 4] == "└┄┄┘" and rows[y + 1][x] == "┆"
    assert dev.boxes
    assert "*" in app.snapshot()                              # a 1×1 box is tinted, not hidden

    class V(Scene):
        def draw(self, s):
            draw_box(s, -1, -1, 3, 3)                         # partly off screen
            draw_box(s, 50, 50, 3, 3)                         # off screen
    rows = App(V(), headless=(5, 3)).step().splitlines()
    assert rows[0] == " ┆" and rows[1] == "┄┘"


# ----------------------------------------------------------------------------- files
def test_levels_read_from_text_and_json(tmp_path):
    txt = tmp_path / "level.txt"
    txt.write_text("#  =\n####\n", encoding="utf-8")
    t = Tiles.load(txt)
    assert (t.width, t.height) == (4, 2) and t.get(3, 0) == "one_way"
    js = tmp_path / "level.json"
    js.write_text('{"rows": ["xo"], "legend": {"x": "solid"}}', encoding="utf-8")
    assert Tiles.load(js).get(0, 0) == "solid" and Tiles.load(js, legend={"o": "solid"}).get(1, 0) == "solid"
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    assert Tiles.read(empty) == ([], None)
    for text in ("{nope", '{"rows": "##"}', '{"rows": ["#"], "legend": 5}'):
        js.write_text(text, encoding="utf-8")
        with pytest.raises(CorruptSaveError):
            Tiles.read(js)
    with pytest.raises(StorageError):
        Tiles.read(tmp_path / "missing.txt")


def test_tiles_replace_in_place():
    t = Tiles(["#  #"])
    held = t
    t.replace(["   ", "===", "###"])
    assert held.height == 3 and held.get(1, 1) == "one_way"
    t.replace(["ab"], legend={"a": "solid"})
    assert t.get(0, 0) == "solid" and t.get(1, 0) is None
    with pytest.raises(StateError):
        Tiles(ask=lambda x, y: None).replace(["#"])


def test_layers_go_to_sprite_files_and_back(tmp_path):
    body = kindle().layer("body")
    path = save_look(body, tmp_path / "kindle.json", key="kindle")
    back = load_look(path, name="body", dx=1)
    assert back.sheet == body.sheet and back.palette == body.palette and back.dx == 1
    odd = Look([["A"], ["AA", "A "]], {"A": "#ffffff"}, name="Odd Shape")
    again = load_look(save_look(odd, tmp_path / "odd.json"))
    assert again.name == "odd_shape" and again.sheet == [["A.", ".."], ["AA", "A."]]


# --------------------------------------------------------------------------- hot reload
def touch(path, text, ahead):
    path.write_text(text, encoding="utf-8")
    later = time.time() + ahead
    os.utime(path, (later, later))


def test_hot_reload_of_a_level_and_a_sprite(tmp_path):
    scene = Game()
    app = App(scene, headless=(30, 10))
    tiles = Tiles(["    ", "####"])
    level = tmp_path / "level.txt"
    level.write_text("    \n####\n", encoding="utf-8")
    anim = kindle()
    sprite = save_look(anim.layer("sword"), tmp_path / "sword.json", key="sword")
    hr = HotReload(interval=0.5).attach(app)
    assert hr.tiles(tiles, level) is tiles and hr.look(anim, "sword", sprite) is anim
    assert len(hr.files) == 2
    app.step(dt=0.6)
    app.step(dt=0.6)
    assert hr.reloads == 0                                    # nothing changed yet
    touch(level, " ## \n####\n", 5)
    app.step(dt=0.6)
    assert tiles.get(1, 0) == "solid" and hr.reloads == 1 and "reloaded level.txt" in app.snapshot()
    data = sprite.read_text(encoding="utf-8").replace("#d8e0f0", "#ff0000")
    touch(sprite, data, 10)
    app.step(dt=0.6)
    layer = anim.layer("sword")
    assert layer.palette["S"] == "#ff0000" and layer.dx == 1  # its place is kept
    assert [l.name for l in anim.layers] == ["body", "sword", "helmet"]


def test_a_broken_file_leaves_the_game_alone(tmp_path):
    hr = HotReload()
    anim = kindle()
    sprite = save_look(anim.layer("body"), tmp_path / "body.json", key="body")
    hr.look(anim, "body", sprite)
    before = anim.layer("body")
    touch(sprite, "{broken", 5)
    assert hr.check() == [sprite]
    assert anim.layer("body") is before and len(hr.errors) == 1 and "body.json" in repr(hr.errors[0][1])
    assert hr.check() == []                                   # not retried until it changes again
    good = save_look(before, tmp_path / "fixed.json", key="body").read_text(encoding="utf-8")
    touch(sprite, good, 10)
    hr.check()
    assert anim.layer("body") is not before and hr.reloads == 1
    sprite.unlink()                                           # an editor replacing the file
    assert hr.check() == []
    hr.unwatch(sprite)
    assert hr.files == [] and "0 files" in repr(hr)


def test_hot_reload_settings():
    hr = HotReload()
    with pytest.raises(HearthValueError):
        HotReload(interval=0)
    with pytest.raises(HearthValueError):
        hr.watch("x", None)
    app = App(Scene(), headless=(10, 3))
    hr.attach(app)
    with pytest.raises(StateError):
        hr.attach(app)
    hr.detach()
    hr.detach()
    assert hr.app is None
