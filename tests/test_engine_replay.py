"""Replays: recorded and played back exactly (at any frame rate, through a file), with seeds,
deferred events, held times in steps and desync checks; ghosts of a run, faded, kept if best."""
from __future__ import annotations

import random

import pytest

from hearthglyph.engine import (Animation, Body, Box, GameScene, Ghost, GhostTrack, Physics, Position, Replay,
                                Sprite, Tiles, Velocity, World, fade_palette, keep_best, spawn_ghost)
from hearthglyph.engine.sample import kindle
from hearthglyph.errors import CorruptSaveError, HearthValueError, StateError, StorageError
from hearthglyph.term import App
from hearthglyph.term.held import KeyFrame
from hearthglyph.term.keys import Key, KeyRelease, Mouse
from hearthglyph.term.store import Store

LEVEL = [" " * 60] * 6 + ["#" * 60]


class Run(GameScene):
    """Kindle runs and jumps; coins drop at random places; a charge builds while space is held;
    the m key (deferred) marks the map."""

    def __init__(self):
        self.world = World()
        self.physics = Physics(Tiles(LEVEL)).attach(self.world)
        self.hero = self.world.spawn(Position(2, 3), Box(4, 3), Body(), Velocity(), kindle())
        self.marks = []
        self.charge = 0.0
        self.coins = 0
        self.ended = False

    def handle(self, ev):
        if ev == "m":
            self.defer(ev)
            return True
        return False

    def on_input(self, ev):
        self.marks.append((self.tick, str(ev)))

    def fixed_update(self, dt):
        self.hero[Velocity].dx = 8 * self.keys.axis("left", "right")
        if self.keys.tapped("up"):
            self.physics.jump(self.hero, 18)
        if self.keys.let_go("space"):
            self.charge = max(self.charge, self.keys.held_for("space") or self.charge)
        if "space" in self.keys:
            self.charge = self.keys.held_for("space")
        if self.tick % 20 == 0:
            self.coins += self.rng.randrange(10)
        self.world.step(dt)

    def digest(self):
        p = self.hero[Position]
        return f"{p.x:.6f},{p.y:.6f},{self.coins},{self.charge:.4f}"

    def on_replay_end(self):
        self.ended = True
        self.at_end = (self.tick, self.digest(), list(self.marks))


def play_live(fps=30, seconds=4.0, seed=7):
    scene = Run()
    scene.seed = seed
    app = App(scene, headless=(40, 8), fps=fps)
    app.term.feed("\x1b[?27u")
    rep = scene.record(meta={"level": 1})
    script = {5: "\x1b[1;1:1C", 30: "\x1b[1;1:1A", 33: "\x1b[1;1:3A", 40: "\x1b[109u\x1b[109;1:3u",
              50: "\x1b[32;1:1;32u", 70: "\x1b[32;1:3u", 80: "\x1b[1;1:3C\x1b[1;1:1D", 100: "\x1b[1;1:3D"}
    for i in range(round(seconds * fps)):
        if i in script:
            app.term.feed(script[i])
        app.step()
    scene.stop_recording()
    return scene, rep


def test_a_replay_plays_the_game_back_exactly_at_any_frame_rate(tmp_path):
    live, rep = play_live(fps=30)
    assert rep.length == live.tick == 240 and rep.seed == 7 and rep.meta == {"level": 1}
    assert live.marks and live.charge > 0.3 and live.coins > 0 and len(rep.digests) == 4
    path = rep.save(tmp_path / "run.replay")
    loaded = Replay.load(path)
    for fps in (30, 60, 17):
        again = Run()
        app = App(again, headless=(40, 8), fps=fps)
        again.play(loaded)
        assert again.replaying and again.seed == 7
        for _ in range(round(4.5 * fps)):
            app.step()
        assert again.ended and not again.replaying and again.desync is None
        assert again.at_end == (239, live.digest(), live.marks)   # the same game, to the last step


def test_live_keys_wait_during_a_replay_and_take_over_after():
    live, rep = play_live(seconds=1.0)
    again = Run()
    app = App(again, headless=(40, 8), fps=30)
    again.play(rep)
    app.feed("m")                                              # ignored while playing back
    app.step(frames=30)
    assert again.marks == live.marks and again.ended
    app.feed("m")
    app.step()
    assert again.marks[-1][1] == "m" and len(again.marks) == len(live.marks) + 1


def test_desync_is_found_when_a_game_isnt_deterministic():
    class Sloppy(Run):
        def fixed_update(self, dt):
            super().fixed_update(dt)
            self.coins += random.random() < 0.5                # the random module, not self.rng

    live, rep = play_live(seconds=2.0)
    again = Sloppy()
    app = App(again, headless=(40, 8), fps=30)
    again.play(rep)
    app.step(frames=70)
    assert again.desync is not None and again.desync % 60 == 0


def test_replay_rules():
    scene = Run()
    with pytest.raises(StateError):
        scene.stop_recording()
    with pytest.raises(HearthValueError):
        scene.play(Replay(1, rate=30))
    with pytest.raises(HearthValueError):
        scene.seed = "lucky"
    assert isinstance(scene.seed, int) and scene.rng is scene.rng
    scene.seed = 5
    first = scene.rng.random()
    scene.seed = 5
    assert scene.rng.random() == first
    r = Replay()
    r.add(0, KeyFrame(frozenset({"a"})))
    with pytest.raises(HearthValueError):
        r.add(0, KeyFrame())
    scene.play(r)
    scene.stop_replay()
    assert scene.ended and not scene.replaying


def test_replays_keep_held_keys_presses_and_events():
    r = Replay(3, 60)
    r.add(0, KeyFrame(frozenset({"right"}), frozenset({"right"})), [Key.parse("m")])
    r.add(1, KeyFrame(frozenset({"right"})))
    r.add(2, KeyFrame(frozenset({"right", "up"}), frozenset({"up"})),
          [Key("x", repeat=True), KeyRelease("q"), Mouse(3, 4, "left", "press"), "not an event"])
    r.add(5, KeyFrame(frozenset(), frozenset(), frozenset({"right", "up"})))
    assert r.frame(1).held == {"right"} and r.frame(1).pressed == frozenset()
    assert r.frame(4).held == {"right", "up"} and r.frame(5).released == {"right", "up"}
    back = Replay.from_data(r.to_data())
    assert [back.frame(t) for t in range(7)] == [r.frame(t) for t in range(7)]
    evs = back.events(2)
    assert evs[0] == "x" and evs[0].repeat and evs[1] == KeyRelease("q") and evs[2] == Mouse(3, 4, "left", "press")
    assert len(evs) == 3 and back.events(0) == [Key.parse("m")] and back.length == 6 and "6 steps" in repr(back)


@pytest.mark.parametrize("data", [None, {"format": "other"}, {"format": "hearthglyph-replay", "version": 99},
                                  {"format": "hearthglyph-replay", "seed": 1},
                                  {"format": "hearthglyph-replay", "seed": 1, "rate": 60, "length": 1, "held": [],
                                   "steps": [[0, [], [], [{"what": 1}]]]},
                                  {"format": "hearthglyph-replay", "seed": 1, "rate": 60, "length": 1,
                                   "held": [[5, []], [2, []]], "steps": []}])
def test_damaged_replays_are_refused(data):
    with pytest.raises(CorruptSaveError):
        Replay.from_data(data)


def test_replay_files(tmp_path):
    with pytest.raises(StorageError):
        Replay.load(tmp_path / "missing.replay")
    bad = tmp_path / "bad.replay"
    bad.write_text("{nope", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        Replay.load(bad)
    bad.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(CorruptSaveError):
        Replay.load(bad)


# ------------------------------------------------------------------------------------- ghosts
def ghost_run(speed=8.0, steps=90):
    w = World()
    Physics(Tiles(LEVEL)).attach(w)
    hero = w.spawn(Position(2, 3), Box(4, 3), Body(), Velocity(speed, 0), kindle())
    track = GhostTrack.recording(w, hero, meta={"who": "me"})
    for _ in range(steps):
        w.step(1 / 60)
    return w, hero, track.stop()


def test_a_ghost_follows_the_track_with_its_frames_faded():
    w, hero, track = ghost_run()
    assert len(track) == 90 and track.seconds == 1.5
    assert track.at(89)[:2] == pytest.approx(tuple(hero[Position]), abs=1e-4)   # kept to 4 places
    assert track.at(500) == track.at(89) and track.at(-5) == track.at(0)
    assert {f for _, f, _ in track._looks} >= {2, 3}            # run frames were kept
    w2 = World()
    ghost = spawn_ghost(w2, GhostTrack.from_data(track.to_data()), layers=hero[Animation].layers)
    assert ghost.tagged("ghost") and "ghosts" in w2.systems
    w2.step(1 / 60)
    sp = ghost[Sprite]
    assert sp.pixels and all(c != "#d8501c" for c in sp.palette.values())     # faded
    for _ in range(200):
        w2.step(1 / 60)
    assert ghost[Ghost].done and tuple(ghost[Position]) == pytest.approx(tuple(hero[Position]), abs=1e-4)


def test_text_ghosts_mirror_and_loop():
    w = World()
    t = GhostTrack()
    dot = w.spawn(Position(0, 0), Sprite("o>"))
    for x in range(3):
        dot[Position].x = x
        t.record(dot)
    g = spawn_ghost(w, t, loop=True)
    xs = []
    for _ in range(5):
        w.step(1 / 60)
        xs.append(g[Position].x)
    assert xs == [0, 1, 2, 0, 1] and g[Sprite].glyph == "o>"
    t._looks[0] = (0, "o>", -1)
    w.step(1 / 60)
    assert g[Sprite].glyph == "<o"
    with pytest.raises(HearthValueError):
        GhostTrack().at(0)


def test_keep_best_saves_only_faster_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("HEARTHGLYPH_DATA_DIR", str(tmp_path))
    store = Store("ghost-test")
    _, _, slow = ghost_run(steps=120)
    _, _, fast = ghost_run(steps=80)
    assert keep_best(store, "lap", slow) and not keep_best(store, "lap", ghost_run(steps=150)[2])
    assert keep_best(store, "lap", fast)
    assert len(GhostTrack.from_data(store.load("lap"))) == 80
    store.save("lap", {"format": "broken"})
    assert keep_best(store, "lap", slow)                       # a damaged ghost is beaten by anything


def test_ghost_files_and_fading(tmp_path):
    _, _, track = ghost_run(steps=10)
    back = GhostTrack.load(track.save(tmp_path / "g.ghost"))
    assert back.points == track.points and back.meta == {"who": "me"} and "10 steps" in repr(back)
    for bad in ({"format": "x"}, {"format": "hearthglyph-ghost", "rate": 60}):
        with pytest.raises(CorruptSaveError):
            GhostTrack.from_data(bad)
    assert fade_palette({"a": "#ffffff"}, 0) == {"a": "#ffffff"} and fade_palette({"a": "#ffffff"}, 1)["a"] == "#101418"
    with pytest.raises(HearthValueError):
        fade_palette({}, 2)
