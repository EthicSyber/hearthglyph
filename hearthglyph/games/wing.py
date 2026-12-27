"""Ember Wing: a shoot-'em-up through the ash fields, in a sci-fi ember ship.

Your ship is dark gunmetal with orange running lights and an engine that burns orange; it
fires red lasers. Waves of ash drones sweep, dive and weave down the screen, gunships fire
slow embers back, cinder rocks tumble through, and every fifth wave a warden ship comes with
a shield and three ways of firing. Shoot what comes, catch the sparks that fall from it (more
lasers, a shield), and get as far as you can on three ships. The best score is kept::

    hearthglyph wing

``WingGame`` holds the game without the screen (the ship, the waves, the shots, the score);
``WingScene`` draws it. The playfield is ``WIDTH`` × ``HEIGHT`` units, scaled to the window.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Rect, Scene, Surface, key_hints, panel
from ..term import current_theme as theme
from ..term.motion import Shake, reduce_motion
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.store import Store, data_dir
from . import options
from .fall import FLAME, tint
from ..term.words import translated

WIDTH, HEIGHT = 64.0, 96.0          # the playfield, in units (a unit is about a pixel at 32 cells wide)
SHIP_SPEED = 48.0                   # units a second
FIRE_EVERY = 0.16                   # seconds between shots
LASER_SPEED = 120.0
LIVES = 3
INVULNERABLE = 2.0                  # seconds after a ship is lost
BOSS_EVERY = 5                      # a warden every fifth wave

# Your ship: gunmetal hull, a cockpit, orange running lights on the wings and the nose, and the
# engine's mouths at the back.
SHIP = [".....nn.....",
        "....hcch....",
        "....hcch....",
        "...hhhhhh...",
        "o..hhgghh..o",
        "h.hhhgghhh.h",
        "hhhhhhhhhhhh",
        "hhohh..hhohh",
        ".hh.e..e.hh."]
SHIP_PALETTE = {"h": "#3a3e48", "g": "#5c6270", "c": "#ffb060", "n": "#ff8a3a", "o": "#ff8a3a", "e": "#ff6a1a"}

DRONE = ["a.....a", "aa.r.aa", ".aaaaa.", "..aaa..", "...a..."]
DRONE_PALETTE = {"a": "#6a6470", "r": "#ff3a2a"}
GUNSHIP = ["aa.....aa", "aaa.r.aaa", "aaaaaaaaa", ".abbbbba.", "..a.a.a.."]
GUNSHIP_PALETTE = {"a": "#5a4a4a", "b": "#8a7a70", "r": "#ff3a2a"}
ROCK = [".aab.", "abbaa", "aabba", ".aaa."]
ROCK_PALETTE = {"a": "#3a2a24", "b": "#ff6a1a"}
WARDEN = ["..aaaaaaaaaaa..",
          ".aabbbbbbbbbaa.",
          "aabbccrrrccbbaa",
          "aabbbbbbbbbbbaa",
          ".aab.a.a.a.baa.",
          "..aa.......aa.."]
WARDEN_PALETTE = {"a": "#4a4048", "b": "#7a6a70", "c": "#ff8a3a", "r": "#ff2a1a"}

#: The kinds of wave, taken in turn: a line sweeping across, a V diving, pairs weaving down, rocks.
WAVES = ("sweep", "dive", "weave", "rocks")

KINDS = {          # art, palette, hit points, score, how wide and tall (units)
    "drone": (DRONE, DRONE_PALETTE, 1, 100, 7, 5),
    "gunship": (GUNSHIP, GUNSHIP_PALETTE, 4, 300, 9, 5),
    "rock": (ROCK, ROCK_PALETTE, 3, 150, 5, 4),
    "warden": (WARDEN, WARDEN_PALETTE, 120, 5000, 15, 6),
}


@dataclass(eq=False)
class Foe:
    """Something to shoot: ``kind`` (a :data:`KINDS` name), where it is, its hit points and how
    it moves (``path`` and the time on it)."""
    kind: str
    x: float
    y: float
    hp: int
    path: str = "fall"
    t: float = 0.0
    x0: float = 0.0
    vx: float = 0.0
    vy: float = 18.0
    cool: float = 1.5           # until it next fires
    flash: float = 0.0          # lit up after a hit

    @property
    def size(self) -> tuple[float, float]:
        _, _, _, _, w, h = KINDS[self.kind]
        return w, h


@dataclass(eq=False)
class Shot:
    """A laser (yours, going up) or an ember (theirs)."""
    x: float
    y: float
    vx: float
    vy: float
    mine: bool = True
    py: float | None = None     # where it was a moment ago (hits check the whole way between)


@dataclass(eq=False)
class Spark:
    """Something that falls from a foe for you to catch: ``"laser"`` or ``"shield"``."""
    x: float
    y: float
    kind: str
    t: float = field(default=0.0)


class WingGame:
    """The game, without the screen. ``update(dt, dx, dy, fire)`` flies for a moment (``dx``
    and ``dy`` −1 to 1) and returns what happened: ``"fire"``, ``"hit"``, ``"kill"`` (with the
    foe), ``"hurt"``, ``"shield-hit"``, ``"spark"`` (with its kind), ``"wave"``, ``"warden"``,
    ``"over"``. ``state`` is ``"playing"`` or ``"over"``.

    Your own game: ``waves`` is the kinds of wave in the order they come round (from
    :data:`WAVES`), ``lives`` how many ships, ``warden_every`` how many waves to each warden (0 for
    none) and ``gunships_from`` the first wave gunships join (0 for never).

    :raises HearthValueError: for no waves or an unknown one, or lives outside 1 to 9
    """

    def __init__(self, seed: int | None = None, waves: "Sequence[str]" = WAVES, lives: int = LIVES,
                 warden_every: int = BOSS_EVERY, gunships_from: int = 3):
        waves = tuple(waves)
        if not waves or any(w not in WAVES for w in waves):
            bad = next((w for w in waves if w not in WAVES), None)
            raise HearthValueError(f"there's no {bad!r} wave" if bad else "a game needs at least one kind of wave",
                                   hint=", ".join(WAVES))
        if not 1 <= lives <= 9:
            raise HearthValueError(f"lives are 1 to 9, got {lives}")
        if warden_every < 0 or gunships_from < 0:
            raise HearthValueError("warden_every and gunships_from are 0 (never) or more")
        self.waves, self.warden_every, self.gunships_from = waves, int(warden_every), int(gunships_from)
        self.rng = random.Random(seed)
        self.x, self.y = WIDTH / 2, HEIGHT - 10
        self.lives = lives
        self.score = 0
        self.wave = 0
        self.power = 1                  # how many lasers at once: 1 to 3
        self.shield = 0.0               # seconds of shield
        self.safe = 0.0                 # seconds still invulnerable after losing a ship
        self.foes: list[Foe] = []
        self.shots: list[Shot] = []
        self.sparks: list[Spark] = []
        self.cool = 0.0
        self.state = "playing"
        self.pause = 1.0                # before the next wave comes in
        self.events: list[tuple] = []

    # ------------------------------------------------------------------ waves
    def _next_wave(self) -> None:
        self.wave += 1
        r = self.rng
        w = self.wave
        every = self.warden_every
        if every and w % every == 0:
            hp = KINDS["warden"][2] + 40 * (w // every - 1)
            self.foes.append(Foe("warden", WIDTH / 2, -8, hp, path="warden", vy=10, cool=1.2))
            self.events.append(("warden",))
            return
        self.events.append(("wave", w))
        n = w - (w // every if every else 0)                   # waves so far, not counting wardens
        pattern = WAVES.index(self.waves[(n - 1) % len(self.waves)])
        count = 5 + min(5, w // 2)
        speed = 16 + 2 * min(10, w)
        if pattern == 0:                # a line sweeping across
            for i in range(count):
                self.foes.append(Foe("drone", -6 - i * 9, 14, 1, path="sweep", vx=22, vy=0, x0=1))
        elif pattern == 1:              # a V diving down
            for i in range(count):
                off = (i - count // 2) * 7
                self.foes.append(Foe("drone", WIDTH / 2 + off, -6 - abs(off) * 0.8, 1, path="fall", vy=speed))
        elif pattern == 2:              # weaving down in two columns
            for i in range(count):
                x = WIDTH * (0.3 if i % 2 else 0.7)
                self.foes.append(Foe("drone", x, -6 - i * 7, 1, path="weave", vy=speed * 0.8, x0=x,
                                     t=i * 0.4))
        else:                           # rocks tumbling and gunships holding the top
            for i in range(count // 2):
                self.foes.append(Foe("rock", r.uniform(6, WIDTH - 6), -6 - i * 12, 3, path="fall",
                                     vx=r.uniform(-6, 6), vy=speed * 0.7))
        if self.gunships_from and w >= self.gunships_from:
            for i in range(1 + w // 4):
                x = WIDTH * (i + 1) / (2 + w // 4)
                self.foes.append(Foe("gunship", x, -10 - i * 6, KINDS["gunship"][2], path="hold", vy=14,
                                     x0=x, cool=1.0 + i * 0.5))

    # ------------------------------------------------------------------ time
    def update(self, dt: float, dx: float = 0.0, dy: float = 0.0, fire: bool = False) -> list[tuple]:
        self.events = []
        if self.state == "over":
            self._move_shots(dt)
            return self.events
        self.x = max(5, min(WIDTH - 5, self.x + dx * SHIP_SPEED * dt))
        self.y = max(HEIGHT * 0.35, min(HEIGHT - 5, self.y + dy * SHIP_SPEED * dt))
        self.shield = max(0.0, self.shield - dt)
        self.safe = max(0.0, self.safe - dt)
        self.cool -= dt
        if fire and self.cool <= 0:
            self.cool = FIRE_EVERY
            spread = {1: (0.0,), 2: (-2.5, 2.5), 3: (-4.0, 0.0, 4.0)}[self.power]
            for off in spread:
                self.shots.append(Shot(self.x + off, self.y - 5, off * 2, -LASER_SPEED))
            self.events.append(("fire",))
        self._move_foes(dt)
        self._move_shots(dt)
        self._hits()
        for s in self.sparks:
            s.t += dt
            s.y += 16 * dt
            s.x += math.sin(s.t * 4) * 6 * dt
            if abs(s.x - self.x) < 5 and abs(s.y - self.y) < 5:
                s.y = HEIGHT + 99
                if s.kind == "laser":
                    self.power = min(3, self.power + 1)
                    self.score += 250 if self.power == 3 else 0
                else:
                    self.shield = 6.0
                self.events.append(("spark", s.kind))
        self.sparks = [s for s in self.sparks if s.y < HEIGHT + 5]
        if not self.foes:
            self.pause -= dt
            if self.pause <= 0:
                self.pause = 1.5
                self._next_wave()
        return self.events

    def _move_foes(self, dt: float) -> None:
        for f in self.foes:
            f.t += dt
            f.flash = max(0.0, f.flash - dt)
            if f.path == "sweep":                    # across, then back a row lower, and so on
                f.x += f.vx * dt
                if (f.vx > 0 and f.x > WIDTH - 4) or (f.vx < 0 and f.x < 4):
                    if f.x0 > 0 and -6 < f.x < WIDTH + 6:
                        f.vx = -f.vx
                        f.y += 10
            elif f.path == "weave":
                f.y += f.vy * dt
                f.x = f.x0 + math.sin(f.t * 2.5) * 12
            elif f.path == "hold":                   # comes down to the top and drifts
                f.y = min(18.0, f.y + f.vy * dt)
                f.x = f.x0 + math.sin(f.t * 0.8) * 10
            elif f.path == "warden":
                f.y = min(16.0, f.y + f.vy * dt)
                f.x = WIDTH / 2 + math.sin(f.t * 0.5) * (WIDTH / 2 - 10)
            else:
                f.x += f.vx * dt
                f.y += f.vy * dt
            if f.kind in ("gunship", "warden") and f.y > 0:
                f.cool -= dt
                if f.cool <= 0:
                    self._fire_back(f)
        self.foes = [f for f in self.foes if f.y < HEIGHT + 8 and -40 < f.x < WIDTH + 80]

    def _fire_back(self, f: Foe) -> None:
        aim = math.atan2(self.y - f.y, self.x - f.x)
        if f.kind == "gunship":
            f.cool = 1.8
            self.shots.append(Shot(f.x, f.y + 3, math.cos(aim) * 30, math.sin(aim) * 30, mine=False))
            return
        f.cool = 1.1
        way = int(f.t / 4) % 3                       # the warden: aimed, a fan, a ring
        if way == 0:
            for d in (-0.15, 0.0, 0.15):
                self.shots.append(Shot(f.x, f.y + 4, math.cos(aim + d) * 34, math.sin(aim + d) * 34, mine=False))
        elif way == 1:
            for i in range(7):
                a = math.pi / 2 + (i - 3) * 0.28
                self.shots.append(Shot(f.x, f.y + 4, math.cos(a) * 26, math.sin(a) * 26, mine=False))
        else:
            for i in range(12):
                a = i * math.tau / 12 + f.t
                self.shots.append(Shot(f.x, f.y, math.cos(a) * 22, math.sin(a) * 22, mine=False))

    def _move_shots(self, dt: float) -> None:
        for s in self.shots:
            s.py = s.y
            s.x += s.vx * dt
            s.y += s.vy * dt
        self.shots = [s for s in self.shots if -6 < s.y < HEIGHT + 6 and -6 < s.x < WIDTH + 6]

    def _hits(self) -> None:
        spent: set[int] = set()
        for s in self.shots:
            if not s.mine:
                continue
            for f in self.foes:
                w, h = f.size
                was = s.y if s.py is None else s.py
                lo, hi = min(was, s.y), max(was, s.y)              # the stretch it covered
                if f.hp > 0 and abs(s.x - f.x) < w / 2 and lo < f.y + h / 2 + 2 and hi > f.y - h / 2 - 2:
                    spent.add(id(s))
                    f.hp -= 1
                    f.flash = 0.08
                    if f.hp <= 0:
                        self._killed(f)
                    else:
                        self.events.append(("hit", f))
                    break
        self.foes = [f for f in self.foes if f.hp > 0]
        for s in self.shots:
            if not s.mine and abs(s.x - self.x) < 2.5 and abs(s.y - self.y) < 3:
                spent.add(id(s))
                self._hurt()
        for f in self.foes:
            w, h = f.size
            if f.kind != "warden" and abs(f.x - self.x) < w / 2 + 3 and abs(f.y - self.y) < h / 2 + 3:
                f.hp = 0
                self._killed(f, by_ship=True)
                self._hurt()
        self.foes = [f for f in self.foes if f.hp > 0]
        self.shots = [s for s in self.shots if id(s) not in spent]

    def _killed(self, f: Foe, by_ship: bool = False) -> None:
        self.score += KINDS[f.kind][3] * (1 if by_ship else 1 + self.wave // 5)
        self.events.append(("kill", f))
        r = self.rng
        chance = 1.0 if f.kind == "warden" else 0.25 if f.kind == "gunship" else 0.06
        if not by_ship and r.random() < chance:
            kind = "shield" if (self.power >= 3 or r.random() < 0.3) else "laser"
            self.sparks.append(Spark(f.x, f.y, kind))
        if f.kind == "warden":
            self.shots = [s for s in self.shots if s.mine]          # its embers go out with it

    def _hurt(self) -> None:
        if self.safe > 0:
            return
        if self.shield > 0:
            self.shield = 0.0
            self.safe = 0.6
            self.events.append(("shield-hit",))
            return
        self.lives -= 1
        self.power = max(1, self.power - 1)
        self.safe = INVULNERABLE
        self.shots = [s for s in self.shots if s.mine]
        self.events.append(("hurt",))
        if self.lives <= 0:
            self.state = "over"
            self.events.append(("over",))


def _lighter(colour: str) -> str:
    """``colour`` halfway to white: a laser's hot core."""
    r, g, b = (int(colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple((v + 255) // 2 for v in (r, g, b))


class WingScene(Scene):
    """Ember Wing, played. ``seed`` fixes the waves; ``folder`` keeps the best score."""

    animated = True
    key_releases = True                 # exact held keys where the terminal can say when one is let go
    key_latch = 0.2                     # elsewhere, an arrow silenced by another key is let go soon

    def __init__(self, seed: int | None = None, folder: Any = None, back: Callable[[], Any] | None = None,
                 music: bool = True, mode: str | None = None, make: Callable[[], WingGame] | None = None,
                 title: str = "Ember Wing", name: str = "wing", ship: "dict | None" = None,
                 laser: str = "#ff2a2a"):
        # ``make`` makes the game (waves of your own); ``title`` and ``name`` (its best kept under);
        # ``ship`` colours over SHIP_PALETTE (h hull, g trim, c cockpit, n nose; o and e burn);
        # ``laser`` the lasers' colour
        self.make, self.title, self.name = make, title, name
        self.ship_colours, self.laser = dict(ship or {}), laser
        self.game = make() if make is not None else WingGame(seed)
        self.folder = folder
        self.back = back
        self.music = music
        self.mode = mode or pixel_mode()
        self.auto = True                          # fire held on by itself
        self.shake = Shake(max_x=2, max_y=1, decay=3.0)
        self.rng = random.Random(seed)
        self.bits: list[list] = []                # explosion bits: x, y, vx, vy, life, colour
        self.stars = [(self.rng.uniform(0, WIDTH), self.rng.uniform(0, HEIGHT), self.rng.choice((6, 12, 24)))
                      for _ in range(70)]
        self.t = 0.0
        self.flash = ""
        self.flash_time = 0.0
        self.best = self._best()
        self.saved = False

    # ------------------------------------------------------------------ keeping the best
    def _store(self) -> Store:
        return Store("hearthglyph", kind="progress", folder=self.folder if self.folder is not None
                     else data_dir("hearthglyph"))

    def _best(self) -> int:
        try:
            return int(self._store().load(self.name, default={}).get("best", 0))
        except HearthglyphException:
            return 0

    def _finish(self) -> None:
        if self.saved:
            return
        self.saved = True
        if self.game.score > self.best:
            self.best = self.game.score
            try:
                store = self._store()
                store.save(self.name, {**store.load(self.name, default={}), "best": self.best})
            except HearthglyphException:
                pass

    # ------------------------------------------------------------------ input
    def on_enter(self) -> None:
        if self.music:
            options.play_music(self.app, "climb")

    def leave(self) -> None:
        if self.back is not None:
            self.back()
        else:
            self.app.pop(self)

    def held(self, name: str) -> bool:
        held = getattr(self.app, "held", None)
        return bool(held and held.is_held(name))

    def _turn(self, k: str) -> None:
        """An arrow went down: where the terminal never says when a key is let go, the one
        opposite it is let go now, so turning round is at once, never a stand-off."""
        held = getattr(self.app, "held", None)
        opposite = {"left": "right", "right": "left", "up": "down", "down": "up"}.get(k)
        if held is not None and opposite and not held.releases:
            held.release(opposite)

    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        if k == "escape":
            self.leave()
        elif self.game.state == "over":
            if k in ("enter", "space", " "):
                self.app.replace(WingScene(folder=self.folder, back=self.back, music=False, mode=self.mode,
                                           make=self.make, title=self.title, name=self.name,
                                           ship=self.ship_colours, laser=self.laser))
        elif k == "f":
            self.auto = not self.auto
            self._say("firing by itself" if self.auto else "space fires")
        elif k in ("left", "right", "up", "down"):
            self._turn(k)                                          # then read as held keys
        elif k not in ("space", " "):
            return False
        return True

    def _say(self, text: str, seconds: float = 1.6) -> None:
        self.flash, self.flash_time = translated(text), seconds

    # ------------------------------------------------------------------ time
    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.t += dt
        dx = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        dy = (1 if self.held("down") else 0) - (1 if self.held("up") else 0)
        fire = self.auto or self.held("space")
        for ev in self.game.update(dt, dx, dy, fire):
            self._react(ev)
        self.shake.update(dt)
        self.flash_time = max(0.0, self.flash_time - dt)
        for b in self.bits:
            b[0] += b[2] * dt
            b[1] += b[3] * dt
            b[2] *= 0.96
            b[3] *= 0.96
            b[4] -= dt
        self.bits = [b for b in self.bits if b[4] > 0]

    def _burst(self, x: float, y: float, n: int, speed: float = 30.0) -> None:
        if reduce_motion():
            n = max(1, n // 4)
        for _ in range(n):
            a = self.rng.uniform(0, math.tau)
            v = self.rng.uniform(0.3, 1.0) * speed
            self.bits.append([x, y, math.cos(a) * v, math.sin(a) * v, self.rng.uniform(0.25, 0.7),
                              self.rng.choice(FLAME[:4])])

    def _react(self, ev: tuple) -> None:
        g = self.game
        kind = ev[0]
        if kind == "fire":
            options.play("laser", volume=0.15)
        elif kind == "hit":
            self._burst(ev[1].x, ev[1].y + 2, 2, 12)
        elif kind == "kill":
            f = ev[1]
            big = f.kind == "warden"
            options.play("explosion", volume=0.8 if big else 0.4)
            self._burst(f.x, f.y, 60 if big else 12, 50 if big else 26)
            self.shake.add(0.6 if big else 0.08)
            if big:
                self._say("The warden falls!", 2.0)
        elif kind == "hurt":
            options.play("hurt")
            self._burst(g.x, g.y, 30, 36)
            self.shake.add(0.5)
        elif kind == "shield-hit":
            options.play("clash", volume=0.5)
            self.shake.add(0.2)
        elif kind == "spark":
            options.play("powerup", volume=0.5)
            self._say("More lasers!" if ev[1] == "laser" else "Shield up!", 1.2)
        elif kind == "wave":
            self._say(f"Wave {ev[1]}", 1.4)
        elif kind == "warden":
            options.play("alien", volume=0.6)
            self._say("A warden comes!", 2.0)
        elif kind == "over":
            self._finish()

    # ------------------------------------------------------------------ draw
    def draw(self, s: Surface) -> None:
        th = theme()
        g = self.game
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#020103")
        k = min(c.width / WIDTH, c.height * c.aspect / HEIGHT)      # units to pixels, across
        ky = k / c.aspect
        dx, dy = self.shake.offset()
        ox = (c.width - WIDTH * k) / 2 + dx
        oy = (c.height - HEIGHT * ky) / 2 + dy
        left, right = int(ox), int(ox + WIDTH * k)
        top, bottom = int(oy), int(oy + HEIGHT * ky)
        glow = ("#07050c", "#08050b", "#0a050a", "#0c0609", "#0f0708", "#130807", "#170906")
        for yy in range(max(0, top), min(c.height, bottom)):        # the ash fields, a faint glow below
            q = (yy - top) / max(1, bottom - top)
            colour = glow[min(len(glow) - 1, int(q * q * len(glow)))]
            c.fill(colour, max(0, left), yy, min(c.width, right) - max(0, left), 1)
        for yy in range(max(0, top), min(c.height, bottom)):        # the edges of the field
            for xx, hue in ((left - 1, "#2a1410"), (right, "#2a1410")):
                if 0 <= xx < c.width:
                    c.set(xx, yy, hue)

        def at(x: float, y: float) -> tuple[int, int]:
            return int(ox + x * k), int(oy + y * ky)

        scroll = 0 if reduce_motion() else self.t
        for sx, sy, speed in self.stars:                           # stars, nearer ones faster
            px, py = at(sx, (sy + scroll * speed) % HEIGHT)
            c.set(px, py, "#2e2630" if speed < 10 else "#5a4c4c" if speed < 20 else "#a08a78")
        art = max(0.5, k * 0.9)
        for sp in g.sparks:                                         # sparks to catch, pulsing
            px, py = at(sp.x, sp.y)
            hue = FLAME[int(self.t * 8) % 3] if sp.kind == "laser" else "#6ad0ff"
            c.circle(px, py, max(1, int(k * 1.6)), hue, fill=True)
            c.set(px, py, "#ffffff")
        for f in g.foes:
            pixels, palette, *_ = KINDS[f.kind]
            if f.flash > 0:
                palette = {key: "#ffffff" for key in palette}
            elif f.kind == "warden":
                palette = {**palette, "c": FLAME[int(self.t * 6) % 3]}
            px, py = at(f.x, f.y)
            c.blit_transformed(px, py, pixels, palette, angle=(f.t * 90 if f.kind == "rock" else 0),
                               scale=art * (1.4 if f.kind == "warden" else 1.0), square=True)
        core, tail = _lighter(self.laser), tint(self.laser, 0.45)
        for sh in g.shots:
            px, py = at(sh.x, sh.y)
            if sh.mine:                                             # red lasers, a hot core
                n = max(3, int(5 * ky))
                for i in range(n):
                    c.set(px, py + i, core if i < n // 3 else self.laser if i < n - 1 else tail)
                c.set(px - 1, py + 1, "#6a1010")
                c.set(px + 1, py + 1, "#6a1010")
            else:                                                   # their embers
                c.set(px, py, "#fff2b0")
                for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    c.set(px + ddx, py + ddy, FLAME[2])
        for x, y, _, _, life, colour in self.bits:
            px, py = at(x, y)
            c.set(px, py, colour if life > 0.15 else FLAME[4])
        if g.state != "over" and (g.safe <= 0 or int(self.t * 12) % 2):
            px, py = at(g.x, g.y)
            flick = 0 if reduce_motion() else int(self.t * 18) % 3
            pal = {**SHIP_PALETTE, "o": FLAME[1] if flick else FLAME[2], "e": FLAME[1 + flick % 2],
                   **self.ship_colours}
            c.blit_transformed(px, py, SHIP, pal, scale=art * 1.2, square=True)
            ex = art * 1.8                                          # the engine burning orange
            base = py + int(len(SHIP) * art * 1.2 / c.aspect / 2)
            for side in (-1, 1):
                fx = px + int(side * ex)
                for i in range(2 + flick):
                    c.set(fx, base + i, FLAME[min(3, 1 + i)])
            if g.shield > 0:
                r = int(k * 7)
                hue = "#6ad0ff" if g.shield > 1.5 or int(self.t * 8) % 2 else "#2a6a8a"
                c.circle(px, py, r, hue)
        c.draw(s, 0, 1)
        # the bar along the top
        s.text(0, 0, " " * W, "on #120a08")
        ships = "▲" * max(0, g.lives)
        bits = [(f" {g.score:,}", "bold #ffd27a"), (f"best {max(self.best, g.score):,}", "#a08070"),
                (f"wave {g.wave}", "#e8d0b0"), ("lasers " + "▮" * g.power + "▯" * (3 - g.power), "#ff6a4a"),
                (ships, "#ff8a3a")]
        x = 1
        for text, style in bits:
            if x + len(text) < W:
                s.text(x, 0, text, f"{style} on #120a08")
            x += len(text) + 3
        if self.flash_time > 0 and g.state != "over":
            s.text((W - len(self.flash)) // 2, 2, self.flash, "bold #ffd27a")
        if g.state == "over":
            r = Rect(0, 0, W, H).centered(min(W, 32), 6)
            box = panel(s, r, "The last ship is down" if self.title == "Ember Wing" else f"{self.title}: game over",
                        focus=True)
            box.text(1, 0, f"score {g.score:,}", th.accent)
            box.text(1, 1, f"best  {self.best:,}   wave {g.wave}", th.text)
            box.text(1, 3, "enter again · esc leave", th.muted)
        key_hints(s, s.height - 1, [("←→↑↓", "fly"), ("space", "fire"),
                                    ("f", "firing by itself" if not self.auto else "stop firing by itself"),
                                    ("esc", "leave")], 1)


def wing(seed: int | None = None, folder: Any = None) -> WingScene:
    """Ember Wing, ready to run: ``App(wing()).run()``."""
    return WingScene(seed=seed, folder=folder)


__all__ = ["WingGame", "WingScene", "Foe", "Shot", "Spark", "wing", "KINDS", "WAVES", "WIDTH", "HEIGHT", "LIVES",
           "BOSS_EVERY"]
