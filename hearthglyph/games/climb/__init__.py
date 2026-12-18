"""Ember Climb: Kindle climbs from the hearth to the dark beacon on Ash Peak.

The platformer showcase, built only on :mod:`hearthglyph.engine`'s public API: three levels kept
as text (the hearth, the ember mine, the peak), walkers, bats, lifts that go across and up,
spikes, hearts, checkpoints, a cutscene to open each level, and the Cinder Warden at the top, a
boss whose patterns are scripts. Best times, ghosts and achievements are kept; the settings and
controls are the shared ones every game has.

``hearthglyph climb`` opens the level select, ``hearthglyph climb FILE.txt`` plays a level of
your own, and ``hearthglyph leveledit`` (or "Make a level") edits levels with :func:`editor`. A level file is rows of text after a few ``; key:
value`` lines (name, sky, par time in seconds, and the intro lines, ``Who: what`` split by ``|``):
``#`` ground, ``=`` a ledge, ``@`` the start, ``$`` a coin, ``h`` a heart, ``e`` a walker, ``b`` a
bat, ``^`` spikes, ``M`` a lift that goes across, ``V`` one that goes up, ``C`` a checkpoint, ``G``
the flag, ``W`` the Cinder Warden and ``X`` the gate it keeps shut.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from ...engine import (PLATFORMER_BRUSHES, Achievement, Achievements, AchievementsScene, Animation, Body, Box, Brain, Camera, Controls,
                       Director, GameScene, GameSettings, GhostTrack, Health, Layer, Lifetime, Patrol, Physics, Position,
                       SettingsScene, Solid, Sprite, Stats, Tiles, Trigger, Velocity, World, draw_layers, keep_best,
                       Brush, LevelEditor, LevelFile,
                       move_to, say, spawn_ghost, wait)
from ...engine.sample import kindle
from ...errors import CorruptSaveError, HearthglyphException, StorageError
from ...term import Key, Menu, MenuItem, Rect, Scene, Surface, key_hints, panel
from ...term import current_theme as theme
from ...term.motion import Clip
from ...term.store import Store

HERE = Path(__file__).resolve().parent
GAME = "climb"
LEGEND = {"#": "solid", "=": "one_way"}
RUN_SPEED = 9.0
JUMP_SPEED = 20.0
CONTROLS = {"left": ["left", "a"], "right": ["right", "d"], "jump": ["up", "space", "w", "z"],
            "attack": ["x", "j"], "drop": ["down", "s"]}

SKIES = {
    "night": (Layer(["  .        *         .      .          *        .     "], style="#556070", factor=0.05, at=(0, 1)),
              Layer(["        ▁▂▃▂▁                 ▁▂▄▅▄▂▁           ▁▃▂▁       ",
                     "    ▁▂▃▅▆▆▆▅▃▂▁         ▁▂▃▅▇██████▇▅▃▂     ▁▂▄▆▇▇▆▄▂▁    "],
                    style="#2e3a52", factor=0.3, at=(0, 7))),
    "mine": (Layer(["   ╷        ╷            ╷      ╷              ╷     ", "   ┆        ┆            ┆      ┆              ┆     "],
                   style="#3a2e28", factor=0.4, at=(0, 2)),
             Layer(["     ·    ✦        ·         ·      ✦     ·          "], style="#a05a30", factor=0.2, at=(0, 9))),
    "peak": (Layer(["      ~~~             ~~          ~~~~             ~~    "], style="#4a5060", factor=0.1, at=(0, 1)),
             Layer(["          ▲                    ▲▲                  ▲     ",
                    "        ▲███▲      ▲         ▲████▲             ▲███▲    "],
                   style="#3a3440", factor=0.25, at=(0, 10))),
}
TILE_LOOKS = {"night": ("#5a4c43", "#c8a060"), "mine": ("#4a3a32", "#a07a50"), "peak": ("#5a5560", "#b0a8b8")}


# ------------------------------------------------------------------------------- levels
@dataclass
class Level:
    """A level read from its file."""
    key: str
    name: str
    rows: list[str]
    sky: str = "night"
    par: float = 60.0
    intro: list[tuple[str, str]] = field(default_factory=list)

    @property
    def things(self) -> list[tuple[str, int, int]]:
        return [(ch, x, y) for y, row in enumerate(self.rows) for x, ch in enumerate(row)
                if ch not in LEGEND and ch != " "]

    def tiles(self) -> Tiles:
        return Tiles(self.rows, legend=LEGEND)


def parse_level(text: str, key: str = "level") -> Level:
    """A level from its text (``; key: value`` lines, then the rows).

    :raises CorruptSaveError: it has no start or no flag
    """
    lf = LevelFile.parse(text)
    meta, rows = lf.meta, lf.rows
    joined = "".join(rows)
    if "@" not in joined or "G" not in joined:
        raise CorruptSaveError(f"level {key} needs a start (@) and a flag (G)")
    intro = []
    for part in meta.get("intro", "").split("|"):
        who, _, line = part.partition(":")
        if line.strip():
            intro.append((who.strip(), line.strip()))
    try:
        par = float(meta.get("par", 60))
    except ValueError:
        par = 60.0
    return Level(key, meta.get("name", key), rows, meta.get("sky", "night"), par, intro)


def load_level(path: "str | Path") -> Level:
    """A level of your own from its file (its key is ``custom-`` and the file's name).

    :raises StorageError: it can't be read
    :raises CorruptSaveError: it has no start or no flag
    """
    path = Path(path)
    return parse_level(LevelFile.load(path).text(), f"custom-{path.stem}")


#: The characters Ember Climb's levels hold, for the level editor.
BRUSHES = PLATFORMER_BRUSHES + (
    Brush("h", "a heart", "♥", "bold #e05050"),
    Brush("b", "a bat", "ʌ", "#b08ad0"),
    Brush("V", "a lift that goes up", "▀", "#e0b070"),
    Brush("W", "the Cinder Warden", "W", "bold #ff8c42", unique=True),
    Brush("X", "the Warden's gate", "▓", "#8a6a40"),
)
#: The details the level editor offers.
FIELDS = (("name", "Name"), ("sky", "Sky", tuple(SKIES)), ("par", "Par time in seconds"),
          ("intro", "Opening lines (Who: what | Who: what)"))


def playtest(text: str, back) -> "Climb":
    """A scene playing a level's text, for the level editor: nothing is saved, and the menu goes
    ``back`` to the editor."""
    return Climb(parse_level(text, "playtest"), back=back)


def editor(path: "str | Path | None" = None) -> LevelEditor:
    """The level editor, set up for Ember Climb: its characters, its details, playing in place,
    and its own levels to start from."""
    starters = {}
    for p in sorted(HERE.glob("*.txt")):
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        starters[LevelFile.parse(text).meta.get("name", p.stem)] = text
    return LevelEditor(path, brushes=BRUSHES, playtest=playtest, fields=FIELDS, starters=starters,
                       title="Ember Climb levels")


def levels() -> list[Level]:
    """The game's levels, in order."""
    out = []
    for path in sorted(HERE.glob("*.txt")):
        try:
            out.append(parse_level(path.read_text(encoding="utf-8"), path.stem))
        except (OSError, CorruptSaveError) as e:
            raise StorageError(f"the level {path.name} couldn't be read", cause=e) from e
    return out


# ------------------------------------------------------------------------------ brains
def walker(e, world, dt):
    """Walk, and turn round at walls and edges."""
    st = e[Brain].state
    x, y, w, h = world.box_of(e)
    ahead = x + w + 0.05 if st["dir"] > 0 else x - 0.05
    if e[Body].wall or st["tiles"].at(ahead, y + h + 0.5) is None:
        st["dir"] = -st["dir"]
    e[Velocity].dx = 3 * st["dir"]


def bat(e, world, dt):
    """Flutter back and forth along a wave."""
    st = e[Brain].state
    st["t"] += dt
    home_x, home_y = st["home"]
    pos = e[Position]
    pos.x = home_x + math.sin(st["t"] * 1.3) * 6
    pos.y = home_y + math.sin(st["t"] * 2.7) * 1.5
    e[Animation].face(1 if math.cos(st["t"] * 1.3) > 0 else -1)


# --------------------------------------------------------------------------------- game
class Climb(GameScene):
    """One level of Ember Climb."""

    rate = 60

    def __init__(self, level: Level, store: Store | None = None, settings: GameSettings | None = None,
                 controls: Controls | None = None, stats: Stats | None = None, back=None):
        self.level = level
        self.back = back                       # from the level editor: nothing is kept, the menu goes back
        self.practice = back is not None
        self.store = store if store is not None else Store(GAME)
        self.settings = settings if settings is not None else GameSettings()
        self.controls = controls if controls is not None else Controls(GAME, CONTROLS)
        self.stats = stats if stats is not None else Stats(GAME)
        self.trophies: Achievements | None = None
        self.message = ""
        self.won = False
        self.elapsed = 0.0
        self.coins = 0
        self.hits = 0
        self.hurt_for = 0.0
        self.warden = None
        self.build()

    def build(self) -> None:
        lv = self.level
        self.tiles = lv.tiles()
        self.world = World()
        self.physics = Physics(self.tiles, gravity=60, on_touch=self.touch).attach(self.world)
        self.director = Director().attach(self.world)
        self.coins_total = 0
        self.gate = None
        start = (2, 2)
        for ch, x, y in lv.things:
            if ch == "@":
                start = (x - 1, y - 2)
            elif ch == "$":
                self.world.spawn(Position(x, y), Trigger(), Sprite("$", "bold #ffd24a"), tags=("coin",))
                self.coins_total += 1
            elif ch == "h":
                self.world.spawn(Position(x, y), Trigger(), Sprite("♥", "bold #e05050"), tags=("heart",))
            elif ch == "e":
                self.world.spawn(Position(x, y), Box(2, 1), Body(), Velocity(), Health(1),
                                 Brain(walker, {"tiles": self.tiles, "dir": -1}), Sprite("ᴥᴥ", "bold #c070e0"),
                                 tags=("foe",))
            elif ch == "b":
                flap = Animation({"fly": Clip(["╲o╱", "╱o╲"], fps=6)}, flip=False)
                self.world.spawn(Position(x, y), Box(3, 1), Trigger(), flap, Health(1), Sprite(style="#b08ad0"),
                                 Brain(bat, {"t": x * 0.37, "home": (x, y)}), tags=("foe", "bat"))
            elif ch == "^":
                self.world.spawn(Position(x, y), Trigger(), Sprite("▲", "#e05050"), tags=("spikes",))
            elif ch == "M":
                self.world.spawn(Position(x, y), Box(4, 1), Solid(one_way=True),
                                 Patrol([(x, y), (x + 6, y)], speed=3, wait=0.6), Sprite("▀▀▀▀", "#c8a060"))
            elif ch == "V":
                self.world.spawn(Position(x, y), Box(4, 1), Solid(one_way=True),
                                 Patrol([(x, y), (x, y - 6)], speed=2.5, wait=0.8), Sprite("▀▀▀▀", "#c8a060"))
            elif ch == "C":
                self.world.spawn(Position(x, y - 1), Box(1, 2), Trigger(once=True), Sprite("╽\n┃", "#7fbf7f"),
                                 tags=("checkpoint",))
            elif ch == "G":
                self.world.spawn(Position(x, y - 1), Box(1, 2), Trigger(), Sprite("⚑\n┃", "bold #ffd27a"),
                                 tags=("goal",))
            elif ch == "X":
                self.gate = self.world.spawn(Position(x, 0), Box(1, y + 3), Solid(),
                                             Sprite("\n".join("▓" * (y + 3)), "#8a6a40"))
            elif ch == "W":
                self.warden = Warden(self, x, y)
        self.checkpoint = start
        self.hero_layers = list(kindle().layers)
        anim = kindle(on_event=self.hero_event)
        self.hero = self.world.spawn(Position(*start), Box(2, 3, ox=1), Body(), Velocity(), anim, Health(3))
        self.camera = Camera(self.hero, deadzone=(10, 4), lookahead=0.2, bounds=Camera.bounds_of(self.tiles))
        self.ghost_track = GhostTrack.recording(self.world, self.hero, self.rate)
        kept = None if self.practice else self.store.load(f"ghost-{self.level.key}", default=None)
        if kept:
            try:
                spawn_ghost(self.world, GhostTrack.from_data(kept), layers=self.hero_layers)
            except HearthglyphException:
                pass
        self.apply_settings()

    def count(self, stat: str) -> None:
        """Add one to a stat (not in a playtest: those don't count)."""
        if not self.practice:
            self.stats.add(stat)

    def apply_settings(self) -> None:
        self.settings.reload()
        self.camera.shake_scale = self.settings.shake_scale
        self.hero[Animation].layers = self.settings.looks(self.hero_layers)
        self.hero[Animation].changed()

    # ------------------------------------------------------------------- scenes
    def on_enter(self) -> None:
        self.trophies = trophies(self.stats, self.app)
        if not self.practice:                    # a playtest goes straight to playing
            self.director.start(self.intro, name="intro")

    def on_resume(self) -> None:
        self.apply_settings()

    def intro(self, d):
        self.camera.snap()
        for who, line in self.level.intro:
            if who == "Kindle":
                yield say(line, who=self.hero, seconds=None)
            else:
                yield say(f"{who}: {line}", seconds=None)

    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            if ev in ("escape", "p"):
                self.app.push(PauseScene(self))
                return True
            if ev in ("enter", "space") and self.director.advance():
                return True
        return False

    # ------------------------------------------------------------------- events
    def touch(self, body, other) -> None:
        if body != self.hero:
            return
        if other.tagged("coin"):
            other.destroy()
            self.coins += 1
            self.count("coins")
            self.settings.play("coin")
        elif other.tagged("heart"):
            if self.hero[Health].heal(1):
                other.destroy()
                self.settings.play("powerup")
        elif other.tagged("checkpoint"):
            self.settings.play("select")
            self.checkpoint = (other[Position].x - 1, other[Position].y - 1)
            self.message = "Checkpoint."
        elif other.tagged("goal") and not self.won:
            self.finish()
        elif other.tagged("warden"):
            if not self.warden.resting:                       # resting, it's only warm
                self.hurt(other)
        elif other.tagged("spikes") or other.tagged("foe") or other.tagged("spark"):
            self.hurt(other)

    def hero_event(self, hero, name: str) -> None:
        if name != "hit":
            return
        x, y, w, h = self.world.box_of(hero)
        reach = x + w if hero[Animation].facing > 0 else x - 3
        for foe in self.world.within(reach, y - 1, 3, h + 1):
            if foe.tagged("foe"):
                foe.destroy()
                self.count("foes")
                self.camera.shake(0.2)
                self.settings.play("hit")
            elif foe.tagged("warden") and self.warden is not None:
                self.warden.struck()

    def hurt(self, by) -> None:
        if self.hurt_for > 0 or self.won:
            return
        self.hits += 1
        self.hurt_for = 1.0
        self.settings.play("hurt")
        self.hero[Animation].trigger("hurt")
        self.camera.shake(0.4)
        hx = self.world.box_of(self.hero)[0]
        away = -1 if by is not None and by.alive and self.world.box_of(by)[0] > hx else 1
        self.hero[Velocity].dx, self.hero[Velocity].dy = 10 * away, -12
        if self.hero[Health].damage(1) and self.hero[Health].dead:
            self.respawn(heal=True)

    def respawn(self, heal: bool = False) -> None:
        self.hero[Position].jump(*self.checkpoint)
        self.hero[Velocity].dx = self.hero[Velocity].dy = 0
        if heal:
            self.hero[Health].heal(3)
            self.count("falls")
        self.camera.snap()
        self.message = "Back to the checkpoint."

    def finish(self) -> None:
        self.won = True
        self.settings.play("fanfare")
        key = self.level.key
        self.ghost_track.stop()
        if self.practice:
            self.director.start(self.celebrate, False)
            return
        self.stats.add("finishes")
        best = self.stats.best(f"time-{key}", round(self.elapsed, 2), lower=True)
        if key in {lv.key for lv in levels()}:             # the game's own levels have achievements
            self.trophies.unlock(f"done-{key}")
            if self.coins == self.coins_total:
                self.trophies.unlock(f"coins-{key}")
            if self.elapsed <= self.level.par:
                self.trophies.unlock(f"par-{key}")
            done = set(self.store.load("finished", default=[]) or [])
            self.store.save("finished", sorted(done | {key}))
        if self.hits == 0:
            self.trophies.unlock("unhurt")
        keep_best(self.store, f"ghost-{key}", self.ghost_track)
        self.director.start(self.celebrate, best)

    def celebrate(self, d, best: bool):
        line = f"Done in {self.elapsed:.1f} s" + (" — a new best!" if best else "!")
        if self.warden is not None:
            line = "The beacon burns again. " + line
        yield say(line, who=self.hero, seconds=2.5)
        yield wait(0.3)
        self.app.push(PauseScene(self, finished=True))

    # --------------------------------------------------------------------- step
    def fixed_update(self, dt: float) -> None:
        act = self.controls.read(self.keys)
        hero, body = self.hero, self.hero[Body]
        talking = self.director.running("intro")
        if self.hurt_for > 0:
            self.hurt_for -= dt
        if self.won or talking:
            hero[Velocity].dx = 0
        elif self.hurt_for <= 0.7:
            busy = hero[Animation].state == "attack" and body.on_ground
            hero[Velocity].dx = 0 if busy else RUN_SPEED * act.axis("left", "right")
            if act.tapped("jump") and self.physics.jump(hero, JUMP_SPEED):
                self.settings.play("jump")
            if act.let_go("jump"):
                self.physics.cut_jump(hero)
            if act.tapped("drop"):
                self.physics.drop(hero)
            if act.tapped("attack"):
                hero[Animation].trigger("attack")
        if self.warden is not None and not self.warden.awake and hero[Position].x >= self.warden.arena:
            self.warden.wake()
        self.world.step(dt)
        self.camera.update(dt)
        if not self.won and not talking:
            self.elapsed += dt
        if hero[Position].y > self.tiles.height + 4:
            self.hurt(None)
            if not hero[Health].dead:
                self.respawn()
        hero[Sprite].visible = self.hurt_for <= 0 or int(self.hurt_for * 10) % 2 == 0

    def digest(self) -> str:
        p = self.hero[Position]
        return f"{p.x:.4f},{p.y:.4f},{self.coins},{self.hits}"

    # --------------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        origin = self.camera.origin(self.alpha, s)
        aid = self.settings.style
        draw_layers(s, SKIES.get(self.level.sky, SKIES["night"]), origin)
        ground, ledge = TILE_LOOKS.get(self.level.sky, TILE_LOOKS["night"])
        self.tiles.draw(s, origin, look={"solid": ("█", aid(ground)), "one_way": ("▔", aid(ledge))})
        self.world.draw(s, self.alpha, origin=origin)
        self.director.draw_speech(s, origin)
        hearts = "♥" * int(self.hero[Health].hp) + "♡" * int(3 - self.hero[Health].hp)
        x = s.text(1, 0, self.level.name, "bold #c8d0d8") + 2
        x = s.text(x, 0, f"$ {self.coins}/{self.coins_total}", aid("bold #ffd24a")) + 2
        x = s.text(x, 0, hearts, aid("bold #e05050")) + 2
        x = s.text(x, 0, f"{self.elapsed:5.1f} s", "#c8d0d8") + 2
        if self.warden is not None and self.warden.entity.alive:
            hp = self.warden.entity[Health].hp
            s.text(x, 0, "Warden " + "◆" * int(hp) + "◇" * int(3 - hp), aid("bold #ff8c42"))
        if self.message:
            s.text(1, 1, self.message[: s.width - 2], "#9aa4b0")
        hints = [("enter", "go on")] if self.director.talking else \
            [("←→", "run"), ("↑", "jump"), ("X", "sword"), ("esc", "menu")]
        key_hints(s, s.height - 1, hints, 1)


class Warden:
    """The Cinder Warden: hovers and spits sparks, swoops across the arena, then rests on the
    ground, glowing, the only time the sword can reach it. Three hits put it out; the gate opens."""

    def __init__(self, game: Climb, x: int, y: int):
        self.game = game
        self.home = (float(x), float(y))
        look = Animation({"hover": Clip([" ▄█▄ \n▀█◉█▀\n ╹ ╹ ", " ▄█▄ \n▀█◎█▀\n ╹ ╹ "], fps=3),
                          "rest": Clip([" ▄▄▄ \n▐█◉█▌\n▀▀▀▀▀"], fps=1)}, flip=False)
        self.entity = game.world.spawn(Position(x, y), Box(5, 3), Trigger(), look, Health(3),
                                       Sprite(style="bold #ff8c42"), tags=("warden",))
        self.resting = False
        self.awake = False
        self.arena = x - 14                     # it wakes when the hero comes this far

    def wake(self) -> None:
        self.awake = True
        self.game.director.start(self.taunt, name="warden")

    def taunt(self, d):
        self.game.settings.play("hum")
        yield say("No flame climbs my peak.", who=self.entity, seconds=2.0)
        yield from self.pattern(d)

    def pattern(self, d):
        game, e = self.game, self.entity
        hx, hy = self.home
        floor_y = hy + 6
        while e.alive:
            for volley in range(3):                               # spit sparks at the hero
                yield move_to(e, hx + game.rng.uniform(-9, 9), hy, seconds=0.8)
                self.spit(volley)
                yield wait(0.5)
            side = 1 if game.rng.random() < 0.5 else -1           # swoop across the arena
            yield move_to(e, hx - 11 * side, hy, seconds=0.6)
            yield move_to(e, hx + 11 * side, floor_y, seconds=1.2)
            self.resting = True                                    # rest, glowing: strike now
            e[Animation].play("rest")
            e[Sprite].style = "bold #ffd27a"
            yield wait(2.2)
            self.resting = False
            e[Animation].play("hover")
            e[Sprite].style = "bold #ff8c42"
            yield move_to(e, e[Position].x, hy, seconds=0.7)       # straight up first, then home
            yield move_to(e, hx, hy, seconds=0.6)

    #: Each volley's sparks, as angles from straight at the hero: one at him, two either side of
    #: him (standing still is safe), then a fan of three.
    VOLLEYS = ((0.0,), (-0.4, 0.4), (-0.45, 0.0, 0.45))
    SPARK_SPEED = 8.0

    def spit(self, volley: int = 2) -> None:
        game = self.game
        x, y, w, h = game.world.box_of(self.entity)
        hx, hy, hw, hh = game.world.box_of(game.hero)
        dx, dy = hx + hw / 2 - (x + w / 2), hy + hh / 2 - (y + h)
        ang = math.atan2(dy, dx)
        speed = self.SPARK_SPEED
        game.settings.play("zap", volume=0.5)
        for spread in self.VOLLEYS[volley % len(self.VOLLEYS)]:
            game.world.spawn(Position(x + w / 2, y + h), Velocity(math.cos(ang + spread) * speed,
                             math.sin(ang + spread) * speed), Box(1, 1), Trigger(), Lifetime(3.0),
                             Sprite("•", "bold #ffcf5a"), tags=("spark",))

    def struck(self) -> None:
        if not self.resting or not self.entity.alive:
            return
        game = self.game
        hp = self.entity[Health]
        hp.damage(1)
        game.camera.shake(0.6)
        game.settings.play("thud")
        self.resting = False
        if hp.dead:
            game.settings.play("explosion")
            self.entity.destroy()
            game.director.stop("warden")
            if not game.practice:
                game.stats.add("wardens")
                if game.hits == 0:
                    game.trophies.unlock("flawless")
                game.trophies.unlock("warden")
            if game.gate is not None:
                game.gate.destroy()
            game.director.start(self.fall)
        else:
            game.director.stop("warden")
            game.director.start(self.recover, name="warden")

    def fall(self, d):
        yield say("No... the flame... climbs...", seconds=2.0)
        self.game.message = "The gate is open."

    def recover(self, d):
        e = self.entity
        e[Animation].play("hover")
        e[Sprite].style = "bold #ff8c42"
        yield move_to(e, e[Position].x, self.home[1], seconds=0.6)
        yield move_to(e, *self.home, seconds=0.5)
        yield from self.pattern(d)


def trophies(stats: Stats, app=None) -> Achievements:
    """Ember Climb's achievements."""
    names = {lv.key: lv.name for lv in levels()}
    pars = {lv.key: lv.par for lv in levels()}
    found = []
    for key, name in names.items():
        found += [Achievement(f"done-{key}", f"{name}", f"Reach the flag in {name}"),
                  Achievement(f"coins-{key}", f"{name}: every coin", f"Every coin in {name}"),
                  Achievement(f"par-{key}", f"{name}: quick", f"Finish {name} in {pars[key]:g} s or less")]
    found += [Achievement("warden", "Lamplighter", "Put out the Cinder Warden on Ash Peak"),
              Achievement("flawless", "Untouched", "Beat the Warden without being hurt", hidden=True),
              Achievement("unhurt", "Not a scratch", "Finish a level without being hurt"),
              Achievement("foes", "Bouncer", "See off 25 walkers and bats", stat="foes", goal=25),
              Achievement("hoard", "Hoarder", "Pick up 100 coins", stat="coins", goal=100)]
    return Achievements(GAME, stats, found, app=app)


# --------------------------------------------------------------------------------- menus
class PauseScene(Scene):
    opaque = False
    app_keys = False

    def __init__(self, game: Climb, finished: bool = False):
        self.game = game
        self.finished = finished
        items = [] if finished else [MenuItem("Carry on", "resume")]
        nxt = next_level(game.level.key)
        if game.back is not None:
            items += [MenuItem("Play again", "again"), MenuItem("Settings", "settings"),
                      MenuItem("Back to the editor", "editor")]
        else:
            if finished and nxt is not None:
                items.append(MenuItem(f"On to {nxt.name}", "next"))
            items += [MenuItem("Play again", "again"), MenuItem("Levels", "levels"), MenuItem("Settings", "settings"),
                      MenuItem("Achievements", "trophies"), MenuItem("Quit", "quit")]
        self.menu = Menu(items, on_select=self.choose)

    def choose(self, item: MenuItem) -> None:
        g = self.game
        if item.value == "resume":
            self.app.pop(self)
        elif item.value == "editor":
            g.back()
        elif item.value in ("again", "next"):
            level = g.level if item.value == "again" else next_level(g.level.key)
            self.app.pop(self)
            self.app.replace(Climb(level, g.store, g.settings, g.controls, g.stats, back=g.back))
        elif item.value == "levels":
            g.stats.save()
            self.app.pop(self)
            self.app.replace(LevelSelect(g.store, g.settings, g.controls, g.stats))
        elif item.value == "settings":
            self.app.push(SettingsScene(g.settings, g.controls, title="Ember Climb · Settings"))
        elif item.value == "trophies":
            self.app.push(AchievementsScene(g.trophies))
        else:
            g.stats.save()
            self.app.quit()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "p") and not self.finished:
            self.app.pop(self)
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        r = Rect(0, 0, s.width, s.height).centered(min(36, s.width), min(len(self.menu.items) + 2, s.height))
        inner = panel(s, r, "Well climbed!" if self.finished else "Paused", focus=True)
        self.menu.draw(inner)


def next_level(key: str) -> Level | None:
    all_levels = levels()
    keys = [lv.key for lv in all_levels]
    i = keys.index(key) if key in keys else -1
    return all_levels[i + 1] if 0 <= i < len(all_levels) - 1 else None


class LevelSelect(Scene):
    """Choose a level: each opens once the one before it is finished. Shows best times."""

    def __init__(self, store: Store | None = None, settings: GameSettings | None = None,
                 controls: Controls | None = None, stats: Stats | None = None):
        self.store = store if store is not None else Store(GAME)
        self.settings = settings if settings is not None else GameSettings()
        self.controls = controls if controls is not None else Controls(GAME, CONTROLS)
        self.stats = stats if stats is not None else Stats(GAME)
        self.levels = levels()
        try:
            self.finished = set(self.store.load("finished", default=[]) or [])
        except HearthglyphException:
            self.finished = set()
        self.menu = Menu(on_select=self.choose)
        self.refresh()

    def open(self, i: int) -> bool:
        return i == 0 or self.levels[i - 1].key in self.finished

    def refresh(self) -> None:
        items = []
        for i, lv in enumerate(self.levels):
            best = self.stats.get(f"time-{lv.key}")
            note = f"best {best:.1f} s" if best is not None else ("locked" if not self.open(i) else "new")
            items.append(MenuItem(f"{i + 1}. {lv.name}", ("level", i), hint=note, enabled=self.open(i)))
        items += [MenuItem("Make a level", ("editor", None), hint="the level editor"),
                  MenuItem("Settings", ("settings", None)), MenuItem("Achievements", ("trophies", None)),
                  MenuItem("Quit", ("quit", None))]
        self.menu.set_items(items, keep=True)

    def choose(self, item: MenuItem) -> None:
        kind, i = item.value
        if kind == "level":
            self.app.replace(Climb(self.levels[i], self.store, self.settings, self.controls, self.stats))
        elif kind == "editor":
            self.app.push(editor())
        elif kind == "settings":
            self.app.push(SettingsScene(self.settings, self.controls, title="Ember Climb · Settings"))
        elif kind == "trophies":
            self.app.push(AchievementsScene(trophies(self.stats)))
        else:
            self.stats.save()
            self.app.quit()

    def on_resume(self) -> None:
        self.refresh()

    def handle(self, ev) -> bool:
        if isinstance(ev, Key) and ev in ("escape", "q"):
            self.stats.save()
            self.app.quit()
            return True
        return self.menu.handle(ev)

    def draw(self, s: Surface) -> None:
        th = theme()
        r = Rect(0, 0, s.width, s.height).centered(min(54, s.width), min(len(self.levels) + 13, s.height))
        inner = panel(s, r, "Ember Climb", focus=True)
        inner.text(0, 0, "The beacon on Ash Peak has gone out.", th.muted)
        inner.text(0, 1, "Climb up and light it.", th.muted)
        self.menu.draw(inner.sub(0, 3, inner.width, inner.height - 3))
        key_hints(s, s.height - 1, [("↑↓", "choose"), ("enter", "play"), ("esc", "quit")], 1)
