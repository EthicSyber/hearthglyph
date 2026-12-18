"""__TITLE__: a platformer made with hearthglyph's game engine.

Run, jump and collect coins through a level you edit as text (level.txt), past walkers and
spikes, to the flag. Everything is the engine's public API, so it's a place to start from:

    python game.py               # play
    python game.py --dev         # with the developer tools: F3 numbers, F4 boxes, F5-F9 time,
                                 #   and level.txt or art/hero.json reloaded when you save them
    python game.py --replay replays/last.replay      # watch your last run again
    python game.py --edit        # the level editor: paint level.txt, F5 plays it, F6 from the cursor

The level's characters: # ground, = a ledge you can jump up through, @ where you start,
$ a coin, e a walker, ^ spikes, M a lift, C a checkpoint, G the flag.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from hearthglyph.engine import (PLATFORMER_BRUSHES, Achievement, Achievements, AchievementsScene, Animation, Body,
                                Box, Brain, Camera, Controls, DevOverlay, Director, GameScene, GameSettings,
                                GhostTrack, Health, HotReload, Layer, LevelEditor, LevelFile, Patrol, Physics,
                                Position, Replay, SettingsScene, Solid, Sprite, Stats, Tiles, TimeControls, Trigger,
                                Velocity, World, draw_layers, keep_best, load_look, say, spawn_ghost, wait)
from hearthglyph.engine.sample import kindle
from hearthglyph.errors import HearthglyphException
from hearthglyph.term import App, Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from hearthglyph.term.store import Store

HERE = Path(__file__).resolve().parent
TITLE = "__TITLE__"
GAME = "__SLUG__"
LEVEL = HERE / "level.txt"
HERO_ART = HERE / "art" / "hero.json"
REPLAYS = HERE / "replays"

RUN_SPEED = 9.0          # cells a second
HERO_BOX = Box(2, 3, ox=1)   # narrower than his art (4 wide), as platformers do: pits 3 wide are a danger
JUMP_SPEED = 20.0        # about 3 cells high
LEGEND = {"#": "solid", "=": "one_way"}      # every other character is open ground (and may place a thing)

CONTROLS = {"left": ["left", "a"], "right": ["right", "d"], "jump": ["up", "space", "w", "z"],
            "attack": ["x", "j"], "drop": ["down", "s"]}

HILLS = Layer(["        ▁▂▃▂▁                 ▁▂▄▅▄▂▁           ▁▃▂▁       ",
               "    ▁▂▃▅▆▆▆▅▃▂▁         ▁▂▃▅▇██████▇▅▃▂     ▁▂▄▆▇▇▆▄▂▁    "],
              style="#2e3a52", factor=0.3, at=(0, 5))
STARS = Layer(["  .        *         .      .          *        .     "], style="#556070", factor=0.05, at=(0, 1))


def read_level(path: Path = LEVEL, text: str | None = None) -> tuple[Tiles, list[tuple[str, int, int]]]:
    """The level's tiles, and the things placed in it as ``(character, column, row)``, from the
    file (or from ``text``: the level editor's playtests)."""
    rows = (LevelFile.parse(text) if text is not None else LevelFile.load(path)).rows
    things = [(ch, x, y) for y, row in enumerate(rows) for x, ch in enumerate(row) if ch not in LEGEND and ch != " "]
    return Tiles(rows, legend=LEGEND), things


def walker(e, world, dt):
    """A walker's brain: walk, and turn round at walls and edges."""
    st = e[Brain].state
    st.setdefault("dir", -1)
    x, y, w, h = world.box_of(e)
    tiles = st["tiles"]
    ahead = x + w + 0.05 if st["dir"] > 0 else x - 0.05
    if e[Body].wall or tiles.at(ahead, y + h + 0.5) is None:
        st["dir"] = -st["dir"]
    e[Velocity].dx = 3 * st["dir"]


class Game(GameScene):
    rate = 60

    def __init__(self, dev: bool = False, replay: Replay | None = None, level_text: str | None = None,
                 back=None):
        self.dev = dev
        self.replay_file = replay
        self.level_text = level_text           # a playtest from the level editor ...
        self.back = back                       # ... and how to go back to it
        self.settings = GameSettings()
        self.controls = Controls(GAME, CONTROLS)
        self.stats = Stats(GAME)
        self.store = Store(GAME)
        self.trophies = None
        self.message = ""
        self.won = False
        self.build()

    # ---------------------------------------------------------------- the level
    def build(self, keep_hero: bool = False) -> None:
        """Make the world from level.txt (again, when it's edited with --dev)."""
        where = tuple(self.hero[Position]) if keep_hero and getattr(self, "hero", None) else None
        self.tiles, things = read_level(text=self.level_text)
        self.world = World()
        self.physics = Physics(self.tiles, gravity=60, on_touch=self.touch).attach(self.world)
        self.director = Director().attach(self.world)
        self.coins_total = 0
        start = (2, 2)
        for ch, x, y in things:
            if ch == "@":
                start = (x - 1, y - 2)                # the hero's feet stand on the @
            elif ch == "$":
                self.world.spawn(Position(x, y), Trigger(), Sprite("$", "bold #ffd24a"), tags=("coin",))
                self.coins_total += 1
            elif ch == "e":
                self.world.spawn(Position(x, y), Box(2, 1), Body(), Velocity(), Health(1),
                                 Brain(walker, {"tiles": self.tiles}), Sprite("ᴥᴥ", "bold #c070e0"),
                                 tags=("foe",))
            elif ch == "^":
                self.world.spawn(Position(x, y), Trigger(), Sprite("▲", "#e05050"), tags=("spikes",))
            elif ch == "M":
                self.world.spawn(Position(x, y), Box(4, 1), Solid(one_way=True),
                                 Patrol([(x, y), (x + 6, y)], speed=3, wait=0.6), Sprite("▀▀▀▀", "#c8a060"))
            elif ch == "C":
                self.world.spawn(Position(x, y - 1), Box(1, 2), Trigger(once=True), Sprite("╽\n┃", "#7fbf7f"),
                                 tags=("checkpoint",))
            elif ch == "G":
                self.world.spawn(Position(x, y - 1), Box(1, 2), Trigger(), Sprite("⚑\n┃", "bold #ffd27a"),
                                 tags=("goal",))
        self.checkpoint = start
        anim = kindle(on_event=self.hero_event)
        try:
            anim.equip(load_look(HERO_ART, name="body"))  # the hero you can edit in the sprite editor
        except HearthglyphException:
            pass                                          # a missing or broken file: the sample hero
        self.hero_layers = list(anim.layers)
        self.hero = self.world.spawn(Position(*(where or start)), Box(HERO_BOX.w, HERO_BOX.h, HERO_BOX.ox),
                                     Body(), Velocity(), anim, Health(3))
        self.camera = Camera(self.hero, deadzone=(10, 4), lookahead=0.2, bounds=Camera.bounds_of(self.tiles))
        self.hurt_for = 0.0                           # seconds the hero is knocked back and can't be hurt
        self.elapsed = 0.0
        self.coins = 0
        self.hits = 0
        self.ghost_track = GhostTrack.recording(self.world, self.hero, self.rate)
        kept = self.store.load("ghost", default=None)
        if kept:
            try:
                spawn_ghost(self.world, GhostTrack.from_data(kept), layers=self.hero_layers)
            except HearthglyphException:
                pass
        self.apply_settings()

    def apply_settings(self) -> None:
        """The player's settings: shake, and colours for colour-blind sight."""
        self.settings.reload()
        self.camera.shake_scale = self.settings.shake_scale
        self.hero[Animation].layers = self.settings.looks(self.hero_layers)
        self.hero[Animation].changed()

    # ------------------------------------------------------------------- events
    def on_enter(self) -> None:
        self.trophies = Achievements(GAME, self.stats, [
            Achievement("coin", "Shiny", "Pick up a coin", stat="coins", goal=1),
            Achievement("hoard", "Hoarder", "Pick up 100 coins", stat="coins", goal=100),
            Achievement("foes", "Bouncer", "See off 10 walkers", stat="foes", goal=10),
            Achievement("finish", "Flag", "Reach the flag"),
            Achievement("all", "Every last one", "Reach the flag with every coin"),
            Achievement("quick", "Quick feet", "Reach the flag in under 30 seconds"),
            Achievement("unhurt", "Not a scratch", "Reach the flag without being hurt", hidden=True),
        ], app=self.app)
        if self.replay_file is not None:
            self.play(self.replay_file)
        elif self.back is None:
            self.recording_now = self.record(meta={"game": GAME})
        if self.dev:
            self.overlay = DevOverlay(world=self.world, camera=self.camera, scene=self).attach(self.app)
            TimeControls(self).attach(self.app)
            self.reload = HotReload().attach(self.app)
            self.reload.watch(LEVEL, lambda path: self.rebuild())
            self.reload.watch(HERO_ART, lambda path: self.rebuild())

    def on_resume(self) -> None:
        self.apply_settings()                          # back from the settings menu

    def rebuild(self) -> None:
        self.build(keep_hero=True)
        if self.dev:
            self.overlay.world, self.overlay.camera = self.world, self.camera

    def on_replay_end(self) -> None:
        self.message = "The replay is over: the keys are yours."

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "p"):
                self.app.push(PauseScene(self))
                return True
            if ev in ("enter",) and self.director.advance():
                return True
        return False

    def touch(self, body, other) -> None:
        if body != self.hero:
            return
        if other.tagged("coin"):
            other.destroy()
            self.coins += 1
            self.stats.add("coins")
            self.settings.play("coin")
        elif other.tagged("checkpoint"):
            if self.checkpoint != tuple(other[Position]):
                self.settings.play("select")
            self.checkpoint = tuple(other[Position])
            self.message = "Checkpoint."
        elif other.tagged("goal") and not self.won:
            self.finish()
        elif other.tagged("spikes") or other.tagged("foe"):
            self.hurt(other)

    def hero_event(self, hero, name: str) -> None:
        if name == "hit":                                     # the frame the sword lands
            x, y, w, h = self.world.box_of(hero)
            reach = x + w if hero[Animation].facing > 0 else x - 3
            for foe in self.world.within(reach, y, 3, h, tag="foe"):
                foe.destroy()
                self.stats.add("foes")
                self.camera.shake(0.2)
                self.settings.play("hit")

    def hurt(self, by) -> None:
        if self.hurt_for > 0 or self.won:
            return
        self.hits += 1
        self.hurt_for = 1.0
        self.settings.play("hurt")
        anim = self.hero[Animation]
        anim.trigger("hurt")
        self.camera.shake(0.4)
        hx = self.world.box_of(self.hero)[0]
        away = -1 if by is not None and self.world.box_of(by)[0] > hx else 1
        self.hero[Velocity].dx, self.hero[Velocity].dy = 10 * away, -12
        if self.hero[Health].damage(1) and self.hero[Health].dead:
            self.respawn(heal=True)

    def respawn(self, heal: bool = False) -> None:
        """Back to the last checkpoint (with full hearts after losing them all)."""
        self.hero[Position].jump(*self.checkpoint)
        self.hero[Velocity].dx = self.hero[Velocity].dy = 0
        if heal:
            self.hero[Health].heal(3)
            self.stats.add("falls")
        self.camera.snap()
        self.message = "Back to the checkpoint."

    def finish(self) -> None:
        self.won = True
        self.settings.play("fanfare")
        self.stats.add("finishes")
        best = self.stats.best("best_time", round(self.elapsed, 2), lower=True)
        if self.replaying or self.back is not None:          # replays and playtests keep nothing
            self.director.start(self.celebrate, False)
            return
        self.trophies.unlock("finish")
        if self.coins == self.coins_total:
            self.trophies.unlock("all")
        if self.elapsed < 30:
            self.trophies.unlock("quick")
        if self.hits == 0:
            self.trophies.unlock("unhurt")
        self.ghost_track.stop()
        if keep_best(self.store, "ghost", self.ghost_track):
            self.message = "A new best: your ghost will race you next time."
        try:
            REPLAYS.mkdir(exist_ok=True)
            self.stop_recording().save(REPLAYS / "last.replay")
        except HearthglyphException:
            pass
        self.director.start(self.celebrate, best)

    def celebrate(self, d, best: bool):
        yield say(f"Done in {self.elapsed:.1f} s" + (" — a new best!" if best else "!"), who=self.hero, seconds=2.5)
        yield wait(0.3)
        self.app.push(PauseScene(self, finished=True))

    # --------------------------------------------------------------------- step
    def fixed_update(self, dt: float) -> None:
        act = self.controls.read(self.keys)
        hero, body = self.hero, self.hero[Body]
        if self.hurt_for > 0:
            self.hurt_for -= dt                            # knocked back: no control for a moment
        if self.won:
            hero[Velocity].dx = 0
        elif self.hurt_for <= 0.7:
            busy = hero[Animation].state == "attack" and body.on_ground
            hero[Velocity].dx = 0 if busy else RUN_SPEED * act.axis("left", "right")
            if act.tapped("jump"):
                if self.physics.jump(hero, JUMP_SPEED):
                    self.settings.play("jump")
            if act.let_go("jump"):
                self.physics.cut_jump(hero)
            if act.tapped("drop"):
                self.physics.drop(hero)
            if act.tapped("attack"):
                hero[Animation].trigger("attack")
        self.world.step(dt)
        self.camera.update(dt)
        if not self.won:
            self.elapsed += dt
        if hero[Position].y > self.tiles.height + 4:          # fell into a pit
            self.hurt(None)
            if not self.hero[Health].dead:
                self.respawn()
        hero[Sprite].visible = self.hurt_for <= 0 or int(self.hurt_for * 10) % 2 == 0

    def digest(self) -> str:
        p = self.hero[Position]
        return f"{p.x:.4f},{p.y:.4f},{self.coins},{self.hits}"

    # --------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        origin = self.camera.origin(self.alpha, s)
        aid = self.settings.style
        draw_layers(s, [STARS, HILLS], origin)
        self.tiles.draw(s, origin, look={"solid": ("█", aid("#5a4c43")), "one_way": ("▔", aid("#c8a060"))})
        self.world.draw(s, self.alpha, origin=origin)
        self.director.draw_speech(s, origin)
        hearts = "♥" * int(self.hero[Health].hp) + "♡" * int(3 - self.hero[Health].hp)
        x = s.text(1, 0, f"$ {self.coins}/{self.coins_total}", aid("bold #ffd24a")) + 2
        x = s.text(x, 0, hearts, aid("bold #e05050")) + 2
        x = s.text(x, 0, f"{self.elapsed:5.1f} s", "#c8d0d8") + 2
        if self.replaying:
            s.text(x, 0, "▶ replay", "bold #7fbfff")
        if self.message:
            s.text(1, 1, self.message[: s.width - 2], "#9aa4b0")
        key_hints(s, s.height - 1, [("←→", "run"), ("↑", "jump"), ("X", "sword"), ("esc", "menu")], 1)


class PauseScene(Scene):
    """The menu: carry on, settings, achievements, start again, quit."""

    opaque = False
    app_keys = False

    def __init__(self, game: Game, finished: bool = False):
        self.game = game
        self.finished = finished
        items = [] if finished else [MenuItem("Carry on", "resume")]
        items += [MenuItem("Play again", "again"), MenuItem("Settings", "settings")]
        if game.back is not None:
            items.append(MenuItem("Back to the editor", "editor"))
        else:
            items += [MenuItem("Achievements", "trophies"), MenuItem("Quit", "quit")]
        self.menu = Menu(items, on_select=self.choose)

    def choose(self, item: MenuItem) -> None:
        if item.value == "resume":
            self.app.pop(self)
        elif item.value == "editor":
            self.game.back()
        elif item.value == "again":
            self.app.pop(self)
            self.app.replace(Game(dev=self.game.dev, level_text=self.game.level_text, back=self.game.back))
        elif item.value == "settings":
            self.app.push(SettingsScene(self.game.settings, self.game.controls))
        elif item.value == "trophies":
            self.app.push(AchievementsScene(self.game.trophies))
        else:
            self.game.stats.save()
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "p") and not self.finished:
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(34, s.width), min(10, s.height))
        title = "Well run!" if self.finished else "Paused"
        inner = panel(s, r, title, focus=True)
        self.menu.draw(inner)


def editor() -> LevelEditor:
    """The level editor on level.txt, playing it in this game. Add a Brush to
    PLATFORMER_BRUSHES for each new thing your levels hold."""
    return LevelEditor(LEVEL, brushes=PLATFORMER_BRUSHES,
                       playtest=lambda text, back: Game(level_text=text, back=back), title=TITLE)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=TITLE)
    ap.add_argument("--dev", action="store_true", help="the developer tools, and reloading edited files")
    ap.add_argument("--replay", metavar="FILE", help="watch a saved run")
    ap.add_argument("--edit", action="store_true", help="edit level.txt in the level editor")
    args = ap.parse_args(argv)
    if args.edit:
        App(editor(), title=f"{TITLE} · level editor").run()
        return 0
    replay = None
    if args.replay:
        try:
            replay = Replay.load(args.replay)
        except HearthglyphException as e:
            print(f"{TITLE}: {e}", file=sys.stderr)
            return 1
    GameSettings().apply()
    App(Game(dev=args.dev, replay=replay), fps=30, title=TITLE).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
