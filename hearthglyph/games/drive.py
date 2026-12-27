"""Ember Drive: a road racer at night, in a black car with ember lights.

The road winds and climbs towards a glowing horizon, braziers burning beside it. Steer with the
arrows, hold ↑ for more speed (or leave the throttle on: ``a``) and ↓ to brake, and get as far
as you can before the clock runs out. Every lap of the course puts time back on the clock.
Passing other cars and running flat out stoke the kindle meter; when it's full, space burns it
for a boost, flames pouring out behind. Run into the scenery and you spin out; run into the
back of a car and you're slowed. The best distance is kept::

    hearthglyph drive

``DriveGame`` holds the race without the screen (the road, the cars, the clock and the boost);
``DriveScene`` draws it.
"""
from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from typing import Any

from ..errors import HearthglyphException, HearthValueError
from ..term import Key, Scene, Surface, key_hints, panel, Rect
from ..term import current_theme as theme
from ..term.motion import Shake, reduce_motion
from ..term.pixels import PixelCanvas, pixel_mode
from ..term.road import Road, RoadCar, RoadView, Sprite
from ..term.store import Store, data_dir
from . import options
from .fall import FLAME
from ..term.words import translated

MAX_SPEED = 12000.0                 # road units a second
BOOST_SPEED = 1.35                  # how much faster a boost goes
BOOST_TIME = 2.5                    # how long a boost lasts, in seconds
START_TIME = 50.0                   # on the clock at the start
LAP_TIME = 40.0                     # put back on the clock for each lap
COUNTDOWN = 2.4                     # 3, 2, 1, go
KM = 12000.0 * 3.6 / 240            # road units to a metre-ish, so top speed reads 240 km/h

# The car, from behind: metallic black, a shine along the roof, ember tail lights and an ember
# strip between them. ``r`` is the rear window's reflection, which slides as the car leans.
CAR = ["....bssssssb....",
       "...bwwrwwwwwb...",
       "..baaaaaaaaaab..",
       ".bsaaaaaaaaaasb.",
       "bTttaeeeeeeattTb",
       "baaaaaaaaaaaaaab",
       "dd.axx....xxa.dd",
       "dd............dd"]
CAR_PALETTE = {"a": "#16161c", "b": "#34343e", "s": "#8a8a9c", "w": "#08080c", "r": "#2e3646",
               "T": "#ffc070", "t": "#ff6a1a", "e": "#a8361a", "x": "#4a4a52", "d": "#050506"}
EXHAUST = (4.5, 10.5)               # where the flames come out, across the car's pixels

RIVAL = ["...aaaaaaaa...", "..abbbbbbbba..", ".aaaaaaaaaaaa.", "acaaaaaaaaaaca", "aaaaaaaaaaaaaa",
         "dd.eeeeeeee.dd", "dd..........dd"]
RIVAL_COLOURS = ("#5a5a66", "#6a4a3a", "#3a4a5a", "#7a6a5a", "#4a3a4a", "#5a6a5a", "#8a8070", "#3a3a3a")

BRAZIER = ["..f..", ".fgf.", "fgggf", ".fgf.", "aaaaa", ".aba.", "..a..", "..a..", "..a.."]
DEAD_TREE = ["a...a.a", ".a.a.a.", "..aaa..", "a..a..a", ".a.a.a.", "..aaa..", "...a...", "...a...",
             "...a...", "...a..."]
TREE_PALETTE = {"a": "#2e221c"}
ROCK = ["..aaa..", ".abbaa.", "aabbaaa", "aaaaaaa"]
ROCK_PALETTE = {"a": "#2a201c", "b": "#3e2e26"}
COLOURS = {"grass": ("#1c1410", "#17100d"), "kerb": ("#ff7a2a", "#2a1a14"), "road": ("#26242c", "#222029"),
           "lane": ("#ffb060", None), "sky": ("#07040c", "#6a2410")}


PIECES = ("straight", "curve", "hill", "level")
SCENERY = ("braziers", "trees", "rocks")


def road_from(pieces: "Sequence[Sequence[object]]") -> Road:
    """A road from a list of pieces, as a course file holds them: ``["straight", 30]``,
    ``["curve", 60, 4]`` (negative bends left; a fourth number climbs or dips as it bends),
    ``["hill", 50, 20]`` (negative dips) and ``["level", 30]`` (back to flat ground).

    :raises HearthValueError: for an unknown piece, a length that isn't 1 to 500 segments, or no pieces
    """
    road = Road()
    if not pieces:
        raise HearthValueError("a road needs at least one piece", hint="for example [\"straight\", 40]")
    for p in pieces:
        try:
            kind, n, *rest = p
            n = int(n)
            rest = [float(v) for v in rest]
        except (TypeError, ValueError):
            raise HearthValueError(f"a piece of road is [kind, length, ...], got {p!r}") from None
        if kind not in PIECES:
            raise HearthValueError(f"there's no {kind!r} piece of road", hint=", ".join(PIECES))
        if not 1 <= n <= 500:
            raise HearthValueError(f"a piece of road is 1 to 500 segments long, got {n}")
        if kind == "straight":
            road.straight(n)
        elif kind == "level":
            road.level(n)
        elif kind == "hill":
            road.hill(n, *(rest[:1] or [20.0]))
        else:
            road.curve(n, *(rest[:1] or [4.0]), hill=(rest[1] if len(rest) > 1 else 0.0))
    return road


def course() -> Road:
    """Ember Drive's road: bends and hills towards the horizon, braziers, dead trees and rocks
    beside it, looping."""
    r = Road()
    r.straight(30).curve(50, 3).hill(70, 30).curve(80, -4, hill=-12).straight(20)
    r.curve(60, 5, hill=18).curve(50, -6).hill(80, -20).curve(70, 3.5, hill=10).level(40)
    r.curve(40, -3).hill(60, 25).straight(30)
    return r


class DriveGame:
    """The race, without the screen: the road, your car, the other cars, the clock and the boost.

    ``update(dt, steer, gas, brake)`` drives for a moment and returns what happened:
    ``"go"``, ``"crash"``, ``"bump"``, ``"grass"``, ``"road"``, ``"lap"``, ``"pass"``,
    ``"kindled"`` (the meter is full), ``"boost"``, ``"boost-out"``, ``"warning"`` (ten seconds
    left) and ``"over"``. ``state`` is ``"countdown"``, ``"racing"`` or ``"over"``.
    """

    def __init__(self, seed: int | None = None, rivals: int = len(RIVAL_COLOURS), road: Road | None = None,
                 scenery: "Sequence[str]" = SCENERY, start_time: float = START_TIME, lap_time: float = LAP_TIME):
        if not 0 <= rivals <= len(RIVAL_COLOURS):
            raise HearthValueError(f"there can be 0 to {len(RIVAL_COLOURS)} other cars, got {rivals}")
        unknown = [s for s in scenery if s not in SCENERY]
        if unknown:
            raise HearthValueError(f"there's no {unknown[0]!r} scenery", hint=", ".join(SCENERY))
        if start_time <= 0 or lap_time < 0:
            raise HearthValueError("the clock starts above 0, and a lap puts 0 seconds or more back")
        rng = random.Random(seed)
        self.rng = rng
        self.road = road if road is not None else course()
        self.start_time, self.lap_bonus = float(start_time), float(lap_time)
        self.palette = dict(BRAZIER_PALETTE)          # shared by every brazier, so they flicker together
        if "braziers" in scenery:
            self.road.scenery(BRAZIER, self.palette, every=10, side=-1.5, width=500, name="brazier")
            self.road.scenery(BRAZIER, self.palette, every=10, side=1.5, width=500, start=5, name="brazier")
        if "trees" in scenery:
            self.road.scenery(DEAD_TREE, TREE_PALETTE, every=7, side=-2.1, width=1300, start=3, name="tree")
        if "rocks" in scenery:
            self.road.scenery(ROCK, ROCK_PALETTE, every=9, side=2.2, width=900, start=2, name="rock")
        self.car = RoadCar(self.road, max_speed=MAX_SPEED, name="you")
        self.rivals: list[RoadCar] = []
        L = self.road.segment_length
        for i, colour in enumerate(RIVAL_COLOURS[:rivals]):
            z = (i + 1) * self.road.length / (rivals + 1)
            rival = RoadCar(self.road, z=z + rng.uniform(-L, L), x=rng.choice((-0.55, 0.0, 0.55)),
                            max_speed=rng.uniform(0.4, 0.62) * MAX_SPEED, centrifugal=0.0, name=colour)
            rival.speed = rival.max_speed
            rival.sprite = Sprite(0, RIVAL, {"a": colour, "b": "#1a1c24", "c": "#e0301a", "d": "#0a0a0a",
                                             "e": "#2a2a2a"}, width=700)
            self.rivals.append(rival)
        self.state = "countdown"
        self.clock = COUNTDOWN
        self.time = self.start_time
        self.distance = 0.0                           # road units, all laps together
        self.kindle = 0.0                             # 0 to 1: full, and a boost is ready
        self.boost = 0.0                              # seconds of boost left
        self.passed = 0
        self.warned = False
        self._gaps = {id(r): self._gap(r) for r in self.rivals}

    @property
    def km(self) -> float:
        """How far, in kilometres."""
        return self.distance / KM / 1000

    @property
    def kmh(self) -> int:
        """How fast, in km/h."""
        return int(self.car.speed / MAX_SPEED * 240)

    def _gap(self, rival: RoadCar) -> float:
        return (rival.z - self.car.z) % self.road.length

    def burn(self) -> bool:
        """Burn a full kindle meter for a boost (False if it isn't full, or you can't now)."""
        if self.kindle < 1 or self.boost > 0 or self.state != "racing" or self.car.crashed:
            return False
        self.kindle, self.boost = 0.0, BOOST_TIME
        self.car.max_speed = MAX_SPEED * BOOST_SPEED
        self.car.speed = max(self.car.speed, MAX_SPEED)
        return True

    def update(self, dt: float, steer: float = 0.0, gas: bool = False, brake: bool = False) -> list[str]:
        events: list[str] = []
        for rival in self.rivals:
            rival.update(dt, gas=True)
        if self.state == "countdown":
            self.clock -= dt
            if self.clock <= 0:
                self.state = "racing"
                events.append("go")
            return events
        if self.state == "over":
            self.car.update(dt, brake=True)
            return events
        if self.boost > 0:
            self.boost -= dt
            gas, brake = True, False
            self.car.speed = min(self.car.max_speed, self.car.speed + MAX_SPEED * dt)
            if self.boost <= 0 or self.car.crashed:
                self.boost = 0.0
                self.car.max_speed = MAX_SPEED
                events.append("boost-out")
        before = self.car.z
        for e in self.car.update(dt, steer, gas, brake, traffic=self.rivals):
            events.append(e)
            if e == "crash":
                if self.boost > 0:
                    events.append("boost-out")                        # a crash puts the fire out
                self.boost = 0.0
                self.car.max_speed = MAX_SPEED
                self.kindle = max(0.0, self.kindle - 0.25)
            elif e == "lap":
                self.time += self.lap_bonus
        self.distance += (self.car.z - before) % self.road.length
        was = self.kindle
        if self.boost <= 0 and self.car.speed >= MAX_SPEED * 0.95:
            self.kindle = min(1.0, self.kindle + dt / 12)            # flat out stokes it slowly
        L = self.road.segment_length
        for rival in self.rivals:
            gap = self._gap(rival)
            old = self._gaps[id(rival)]
            if old < L * 3 and gap > self.road.length - L * 3:        # it was just ahead, now behind
                self.passed += 1
                events.append("pass")
                if self.boost <= 0:
                    self.kindle = min(1.0, self.kindle + 0.2)
            self._gaps[id(rival)] = gap
        if was < 1 <= self.kindle:
            events.append("kindled")
        self.time -= dt
        if self.time <= 10 and not self.warned:
            self.warned = True
            events.append("warning")
        if self.time > 10:
            self.warned = False
        if self.time <= 0:
            self.time = 0.0
            self.state = "over"
            self.boost = 0.0
            self.car.max_speed = MAX_SPEED
            events.append("over")
        return events


BRAZIER_PALETTE = {"f": "#ff8a3a", "g": "#ffd27a", "a": "#3a2a24", "b": "#ff6a1a"}


class DriveScene(Scene):
    """Ember Drive, played. ``seed`` fixes the traffic; ``folder`` keeps the best distance."""

    animated = True
    key_releases = True                 # exact held keys where the terminal can say when one is let go
    key_latch = 0.2                     # elsewhere, an arrow silenced by another key is let go soon

    def __init__(self, seed: int | None = None, folder: Any = None, back: Callable[[], Any] | None = None,
                 music: bool = True, mode: str | None = None, make: Callable[[], DriveGame] | None = None,
                 title: str = "Ember Drive", name: str = "drive", colours: "dict | None" = None,
                 car: "dict | None" = None):
        # ``make`` makes the race (a road of your own); ``title`` and ``name`` (its best kept under);
        # ``colours`` for the road as term.road's COLOURS, with "fog"; ``car`` over CAR_PALETTE
        self.seed = seed
        self.make, self.title, self.name = make, title, name
        self.colours, self.car_colours = dict(colours or {}), dict(car or {})
        self.game = make() if make is not None else DriveGame(seed)
        look = {**COLOURS, **self.colours}
        self.view = RoadView(self.game.road, fog=look.pop("fog", "#3a140c"), colours=look)
        self.folder = folder
        self.back = back
        self.music = music
        self.mode = mode or pixel_mode()
        self.auto = True
        self.shake = Shake(max_x=2, max_y=1, decay=3.0)
        self.embers: list[list[float]] = []      # x, y, vx, vy, life, in canvas pixels
        self.rng = random.Random(seed)
        self.t = 0.0
        self.flash = ""
        self.flash_time = 0.0
        self.best = self._best()
        self.saved = False

    # ------------------------------------------------------------------ keeping the best
    def _store(self) -> Store:
        return Store("hearthglyph", kind="progress", folder=self.folder if self.folder is not None
                     else data_dir("hearthglyph"))

    def _best(self) -> float:
        try:
            return float(self._store().load(self.name, default={}).get("best", 0.0))
        except HearthglyphException:
            return 0.0

    def _finish(self) -> None:
        if self.saved:
            return
        self.saved = True
        if self.game.km > self.best:
            self.best = self.game.km
            try:
                store = self._store()
                store.save(self.name, {**store.load(self.name, default={}), "best": round(self.best, 3)})
            except HearthglyphException:
                pass

    # ------------------------------------------------------------------ input
    def on_enter(self) -> None:
        if self.music:
            options.play_music(self.app, "front")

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
        g = self.game
        if k == "escape":
            self.leave()
        elif g.state == "over":
            if k in ("enter", "space", " "):
                self.app.replace(DriveScene(folder=self.folder, back=self.back, music=False, mode=self.mode,
                                            make=self.make, title=self.title, name=self.name,
                                            colours=self.colours, car=self.car_colours))
        elif k in ("space", " "):
            if g.burn():
                self._said("boost")
        elif k == "a":
            self.auto = not self.auto
            self._say("throttle on by itself" if self.auto else "throttle on ↑")
        elif k in ("left", "right", "up", "down"):
            self._turn(k)                                          # then read as held keys
        else:
            return False
        return True

    def _say(self, text: str, seconds: float = 1.6) -> None:
        self.flash, self.flash_time = translated(text), seconds

    # ------------------------------------------------------------------ time
    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.t += dt
        g = self.game
        steer = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        gas = self.auto or self.held("up")
        brake = self.held("down")
        p = self.palette_flicker()
        g.palette.update(p)
        for e in g.update(dt, steer, gas, brake):
            self._said(e)
        self.shake.update(dt)
        self.flash_time = max(0.0, self.flash_time - dt)
        for e in self.embers:
            e[0] += e[2] * dt
            e[1] += e[3] * dt
            e[4] -= dt
        self.embers = [e for e in self.embers if e[4] > 0]

    def palette_flicker(self) -> dict[str, str]:
        """The braziers' flames this moment."""
        if reduce_motion():
            return dict(BRAZIER_PALETTE)
        k = int(self.t * 10)
        return {"f": FLAME[1 + k % 3], "g": FLAME[(k // 2) % 2], "b": FLAME[2 + (k // 3) % 2]}

    def _said(self, e: str) -> None:
        """React to something that happened in the race."""
        if e == "go":
            options.play("powerup", volume=0.5)
            self._say("Go!", 1.0)
        elif e == "crash":
            options.play("explosion", volume=0.6)
            self.shake.add(0.5)
        elif e == "bump":
            options.play("bump")
            self.shake.add(0.2)
        elif e == "lap":
            options.play("chime")
            self._say(f"Lap {self.game.car.lap - 1}!  +{self.game.lap_bonus:.0f} seconds", 2.0)
        elif e == "pass":
            options.play("blip", volume=0.25)
        elif e == "kindled":
            options.play("charge", volume=0.5)
            self._say("Kindled: space to burn it", 2.0)
        elif e == "boost":
            options.play("whoosh")
            self._say("Burning!", 1.0)
            self.shake.add(0.2)
        elif e == "warning":
            options.play("hurt", volume=0.4)
            self._say("Ten seconds!", 1.5)
        elif e == "over":
            options.play("hurt")
            self._finish()

    # ------------------------------------------------------------------ draw
    def _car(self, c: PixelCanvas, steer: int) -> None:
        """Your car at the bottom of the road, its ember lights and the fire behind it."""
        g = self.game
        car = g.car
        k = c.width / 3.4 / len(CAR[0])
        rows = list(CAR)
        if steer and not car.crashed:                              # the reflection slides as it leans
            rows[1] = "...bwwwwrwwwb..." if steer > 0 else "...bwrwwwwwwb..."
        dx, dy = self.shake.offset()
        cx = c.width / 2 + dx * 2
        half = len(CAR) * k / c.aspect / 2
        room = max(2, int(c.height * 0.08))                         # space under it for the flames
        cy = c.height - half - room + car.rumble + dy
        flicker = 0 if reduce_motion() else int(self.t * 20) % 3
        pal = {**CAR_PALETTE, **self.car_colours}
        if g.boost > 0:
            pal["e"] = FLAME[1 + flicker % 2]
            pal["t"] = FLAME[1]
        elif g.kindle >= 1:
            pal["e"] = FLAME[2 + flicker % 2]                        # the strip glows when it's ready
        c.blit_transformed(cx, cy, rows, pal, angle=car.angle + steer * 4, scale=k, square=True)
        if car.crashed:
            return
        speed = car.speed / MAX_SPEED
        boosting = g.boost > 0
        w = len(CAR[0])
        pipe = cy - half + 6.5 * k / c.aspect                        # the exhaust row of the art
        under = cy + half                                            # the bottom of the tyres
        reach = (under - pipe) + room * (0.4 + 0.6 * speed) * (1.6 if boosting else 1.0)
        for ex in EXHAUST:
            x = cx + (ex - w / 2) * k
            wob = 0 if reduce_motion() else self.rng.uniform(-0.25, 0.25)
            n = max(1, int(reach * (0.75 + wob)))
            for i in range(n):                                       # white at the pipe, red at the tip
                q = i / n
                colour = FLAME[0 if q < 0.2 else 1 if q < 0.45 else 2 if q < 0.75 else 3]
                half_w = (1.0 if boosting else 0.6) * k * (1 - q * 0.8)
                for j in range(-int(half_w), int(half_w) + 1):
                    c.set(int(x + j), int(pipe + i), colour)
        if reduce_motion() or speed < 0.25:
            return
        rate = 1 if not boosting else 5
        for _ in range(rate if self.rng.random() < speed else 0):     # embers drifting back off the flames
            ex = self.rng.choice(EXHAUST)
            self.embers.append([cx + (ex - w / 2) * k + self.rng.uniform(-k, k), pipe + reach * 0.7,
                                self.rng.uniform(-10, 10), self.rng.uniform(2, 8), self.rng.uniform(0.3, 0.7)])
        if boosting:                                                 # and fire licking off the back corners
            for side in (-1, 1):
                for _ in range(2):
                    self.embers.append([cx + side * (w / 2 - 0.5) * k, cy + self.rng.uniform(-half, half) * 0.6,
                                        side * self.rng.uniform(4, 16), self.rng.uniform(-14, -4),
                                        self.rng.uniform(0.15, 0.35)])

    def draw(self, s: Surface) -> None:
        th = theme()
        g = self.game
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        traffic = [(r.z, Sprite(r.x, r.sprite.pixels, r.sprite.palette, r.sprite.width)) for r in g.rivals]
        self.view.draw(c, g.car.z, g.car.x, traffic=traffic)
        steer = (1 if self.held("right") else 0) - (1 if self.held("left") else 0)
        for x, y, _, _, life in self.embers:
            c.set(int(x), int(y), FLAME[0 if life > 0.4 else (1 if life > 0.25 else 3)])
        self._car(c, steer)
        c.draw(s, 0, 1)
        # the bar along the top: the clock, the speed, how far and the kindle meter
        s.text(0, 0, " " * W, "on #120a08")
        clock = f" {g.time:4.1f}s "
        hot = g.time <= 10 and int(self.t * 4) % 2
        s.text(1, 0, clock, "bold #120a08 on #ff6a1a" if hot else "bold #ffd27a on #3a1a10")
        x = len(clock) + 2
        bits = [f"{g.kmh:3d} km/h", f"{g.km:5.2f} km", f"lap {g.car.lap}"]
        for b in bits:
            s.text(x, 0, b, "#e8d0b0 on #120a08")
            x += len(b) + 3
        meter = 10
        if x + meter + 9 <= W:
            s.text(x, 0, "kindle ", "#a08070 on #120a08")
            full = int(g.kindle * meter)
            for i in range(meter):
                lit = i < full or g.boost > 0
                hue = FLAME[(i + int(self.t * 8)) % 3] if (g.kindle >= 1 or g.boost > 0) else FLAME[2]
                s.text(x + 7 + i, 0, "▮" if lit else "▯", hue if lit else "#4a2a20")
        if g.state == "countdown":
            n = math.ceil(g.clock / (COUNTDOWN / 3))
            word = str(max(1, n))
            s.text((W - len(word)) // 2, H // 3, word, "bold #ffd27a")
        if self.flash_time > 0 and g.state != "over":
            s.text((W - len(self.flash)) // 2, 2, self.flash, "bold #ffd27a")
        if g.state == "over" and abs(g.car.speed) < 1:
            r = Rect(0, 0, W, H).centered(min(W, 34), 7)
            box = panel(s, r, "Out of time" if self.title == "Ember Drive" else f"{self.title}: out of time",
                        focus=True)
            box.text(1, 0, f"distance {g.km:.2f} km", th.accent)
            box.text(1, 1, f"best     {self.best:.2f} km", th.text)
            box.text(1, 2, f"laps {g.car.lap - 1}   passed {g.passed}", th.text)
            box.text(1, 4, "enter again · esc leave", th.muted)
        key_hints(s, s.height - 1, [("←→", "steer"), ("↑↓", "gas · brake"), ("space", "burn the kindle"),
                                    ("a", "throttle off" if self.auto else "throttle on"), ("esc", "leave")], 1)


def drive(seed: int | None = None, folder: Any = None) -> DriveScene:
    """Ember Drive, ready to run: ``App(drive()).run()``."""
    return DriveScene(seed=seed, folder=folder)


__all__ = ["DriveGame", "DriveScene", "drive", "course", "road_from", "PIECES", "SCENERY", "CAR", "CAR_PALETTE", "MAX_SPEED", "BOOST_TIME",
           "START_TIME", "LAP_TIME"]
