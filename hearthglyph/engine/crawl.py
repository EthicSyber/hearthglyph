"""The first-person game layer: creatures that see you and come for you, things to pick up, a
hand that swings and casts, and a run of dungeons one after another.

:class:`Crawl` plays dungeons made with :mod:`hearthglyph.engine.dungeon` (and painted in the
dungeon editor). Creatures and pickups are characters in the dungeon like everything else:
``r`` a rat, ``g`` a ghoul, ``w`` a wisp that throws sparks, ``h`` a heart, ``p`` an ember flask.
You swing with ``x`` (close up) and cast an ember bolt with ``z`` (it costs embers, which come
back slowly). Creatures are :class:`Kind` s in :data:`CREATURES`; add your own there or pass
``creatures=`` to :class:`Crawl`.

    Crawl([CELLAR, CRYPT, HALL], on_finish=lambda seconds, stats: ...)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from ..errors import HearthValueError
from ..term import Key, Surface, key_hints
from ..term.pixels import PixelCanvas
from .dungeon import (GHOUL_DEAD, GHOUL_HIT, GHOUL_PAL, GHOUL_WALK, RAT_BITE, RAT_DEAD, RAT_PAL, RAT_WALK, WARDEN_PAL, WISP_DEAD,
                      WISP_FLOAT, WISP_PAL, WISP_THROW, Dungeon, DungeonWalk, LevelFile)
from .sector import Level, Mover, Thing


# ------------------------------------------------------------------------------- seeing
def can_see(level: Level, a: tuple[float, float, float], b: tuple[float, float, float], near: int | None = None,
            step: float = 0.25) -> bool:
    """Is there a clear line from point ``a`` to point ``b`` (``(x, y, z)``)? Walls, closed doors,
    floors and ceilings in the way block it. ``near`` is ``a``'s sector, if known."""
    (x0, y0, z0), (x1, y1, z1) = a, b
    dist = math.hypot(x1 - x0, y1 - y0)
    n = max(1, int(dist / step))
    s = level.sector_at(x0, y0, near)
    for i in range(1, n + 1):
        f = i / n
        x, y, z = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, z0 + (z1 - z0) * f
        s = level.sector_at(x, y, s)
        if s is None:
            return False
        sec = level.sectors[s]
        if not sec.floor < z < (math.inf if sec.sky else sec.ceil):
            return False
    return True


# ---------------------------------------------------------------------------- creatures
@dataclass(frozen=True)
class Kind:
    """A kind of creature.

    :param frames: pictures for each state: ``"walk"`` (also used standing), ``"attack"``,
        ``"dead"``; each a list of frames (rows of palette letters, ``.`` see-through)
    :param hp: how much it takes
    :param speed: how fast it walks (units a second)
    :param damage: how much each hit (or spark) does
    :param reach: how close it must be to hit (0 for creatures that only throw)
    :param sight: how far it sees you
    :param cooldown: seconds between attacks
    :param throws: how fast its sparks fly, or 0 for none
    :param keep_away: how close a thrower likes to come
    :param fly: how high it floats
    """
    name: str
    frames: Mapping[str, Sequence[Sequence[str]]]
    palette: Mapping[str, str]
    width: float = 1.0
    hp: int = 30
    speed: float = 2.5
    damage: int = 10
    reach: float = 1.3
    sight: float = 14.0
    cooldown: float = 1.0
    throws: float = 0.0
    keep_away: float = 4.0
    fly: float = 0.0
    fps: float = 5.0
    radius: float = 0.35


#: The creatures dungeons know: ``r`` rat, ``g`` ghoul, ``w`` wisp, ``W`` the crypt warden.
CREATURES: dict[str, Kind] = {
    "rat": Kind("rat", {"walk": RAT_WALK, "attack": RAT_BITE, "dead": RAT_DEAD}, RAT_PAL, width=0.8, hp=20,
                speed=3.4, damage=7, reach=1.1, cooldown=0.7, fps=8.0, radius=0.3),
    "ghoul": Kind("ghoul", {"walk": GHOUL_WALK, "attack": GHOUL_HIT, "dead": GHOUL_DEAD}, GHOUL_PAL, width=1.1,
                  hp=60, speed=2.2, damage=15, reach=1.4, sight=16.0, cooldown=1.1, fps=4.0),
    "wisp": Kind("wisp", {"walk": WISP_FLOAT, "attack": WISP_THROW, "dead": WISP_DEAD}, WISP_PAL, width=0.7,
                 hp=25, speed=2.4, damage=10, reach=0.0, cooldown=1.3, throws=8.5, keep_away=4.5, fly=0.9,
                 fps=6.0),
    "warden": Kind("warden", {"walk": GHOUL_WALK, "attack": GHOUL_HIT, "dead": GHOUL_DEAD}, WARDEN_PAL, width=1.9,
                   hp=180, speed=1.9, damage=20, reach=1.8, sight=20.0, cooldown=1.2, fps=3.0, radius=0.5),
}

SPARK = [[".a.", "aba", ".a."], ["a.a", ".b.", "a.a"]]
SPARK_PAL = {"a": "#ff8a2a", "b": "#fff0a0"}
ICE_SPARK_PAL = {"a": "#6ab0ff", "b": "#f0ffff"}


def _whiter(palette: Mapping[str, str]) -> dict[str, str]:
    return {k: "#ffffff" for k in palette}


class Creature:
    """One creature in the dungeon: a :class:`Kind`, a :class:`Mover` to walk the level and a
    :class:`Thing` to be seen."""

    def __init__(self, kind: Kind, level: Level, x: float, y: float):
        self.kind = kind
        self.mover = Mover(level, x, y, height=1.0 if kind.fly else 1.6, radius=kind.radius, step=0.6)
        self.thing = Thing(x, y, frames=[list(f) for f in kind.frames["walk"]], palette=dict(kind.palette),
                           width=kind.width, z=kind.fly, fps=kind.fps, name=kind.name, data={"creature": kind.name})
        self.hp = kind.hp
        self.state = "idle"                       # idle, chase, attack, dead
        self.timer = 0.0
        self.cooldown = 0.0
        self.flash = 0.0
        self.seen_at: tuple[float, float] | None = None
        self.lost = 0.0

    @property
    def alive(self) -> bool:
        """Still standing."""
        return self.state != "dead"

    @property
    def x(self) -> float:
        """Where it is across."""
        return self.mover.x

    @property
    def y(self) -> float:
        """Where it is down the map."""
        return self.mover.y

    @property
    def z(self) -> float:
        """Its middle's height."""
        return self.mover.z + self.kind.fly + 0.5

    def hurt(self, amount: int) -> bool:
        """Take a hit; True if it dies of it."""
        if not self.alive:
            return False
        self.hp -= amount
        self.flash = 0.15
        if self.state == "idle":
            self.state = "chase"
        if self.hp <= 0:
            self.state = "dead"
            self.thing.frames = [list(f) for f in self.kind.frames["dead"]]
            self.thing.z = 0.0
            self.thing.palette = dict(self.kind.palette)
            return True
        return False

    def _look(self, state: str) -> None:
        frames = self.kind.frames.get(state) or self.kind.frames["walk"]
        self.thing.frames = [list(f) for f in frames]

    def update(self, dt: float, game: "Crawl") -> None:
        """Look for you, come for you, strike or throw when it can."""
        if not self.alive:
            return
        k, m, hero = self.kind, self.mover, game.you
        self.cooldown = max(0.0, self.cooldown - dt)
        self.flash = max(0.0, self.flash - dt)
        dist = math.hypot(hero.x - m.x, hero.y - m.y)
        sees = dist <= k.sight and can_see(m.level, (m.x, m.y, self.z), (hero.x, hero.y, hero.z + 1.4), m.sector)
        if sees:
            self.seen_at = (hero.x, hero.y)
            self.lost = 0.0
            if self.state == "idle":
                self.state = "chase"
                game.play("hiss" if k.throws else "bump")
        elif self.state != "idle":
            self.lost += dt
            if self.lost > 4.0:
                self.state = "idle"
        if self.state == "attack":
            self.timer += dt
            if self.timer >= 0.35:                                   # the wind-up's over: strike
                self.state, self.timer, self.cooldown = "chase", 0.0, k.cooldown
                self._look("walk")
                if k.throws:
                    game.throw(self, (hero.x, hero.y, hero.z + 1.2))
                elif dist <= k.reach + 0.3 and sees:
                    game.hurt(k.damage, k.name)
        elif self.state == "chase":
            target = (hero.x, hero.y) if sees else self.seen_at
            if target is not None:
                want = math.degrees(math.atan2(target[0] - m.x, -(target[1] - m.y))) % 360
                m.angle = want
                if k.throws:
                    if sees and dist <= k.sight * 0.7 and self.cooldown <= 0:
                        self.state, self.timer = "attack", 0.0
                        self._look("attack")
                    elif dist > k.keep_away or not sees:
                        m.walk(k.speed * dt, 0)
                    elif dist < k.keep_away - 1.5:
                        m.walk(-k.speed * dt * 0.6, 0)
                elif sees and dist <= k.reach:
                    if self.cooldown <= 0:
                        self.state, self.timer = "attack", 0.0
                        self._look("attack")
                elif dist > hero.radius + k.radius + 0.2:
                    m.walk(k.speed * dt, 0)
        m.update(dt)
        self.thing.x, self.thing.y = m.x, m.y
        self.thing.palette = _whiter(k.palette) if self.flash > 0 else dict(k.palette)
        if k.fly:
            self.thing.z = k.fly + 0.15 * math.sin(game.clock * 3 + m.x)


@dataclass
class Bolt:
    """Something flying: your ember bolts and a wisp's sparks."""
    x: float
    y: float
    z: float
    dx: float
    dy: float
    dz: float
    damage: int
    mine: bool
    sector: int | None
    thing: Thing
    life: float = 3.0


@dataclass
class Stats:
    """How a run went."""
    beaten: int = 0
    hurt: int = 0
    bolts: int = 0
    picked: int = 0
    deaths: int = 0
    levels: list[float] = field(default_factory=list)


#: What the pickups do: ``name → (what it fills, how much, the sound)``.
PICKUPS = {"heart": ("hp", 25, "powerup"), "flask": ("embers", 30, "chime")}

HAND = [["......aa", ".....aba", "....abca", "....aba.", "...dd...", "..dee...", ".deee...", "deee...."],
        ["......bb", ".....bcb", "....bcfb", "....bcb.", "...dd...", "..dee...", ".deee...", "deee...."]]
HAND_PAL = {"a": "#ff8a2a", "b": "#ffd040", "c": "#fff4c0", "f": "#ffffff", "d": "#7a5634", "e": "#c89a70"}


# ------------------------------------------------------------------------------- the game
class Crawl(DungeonWalk):
    """Dungeons one after another, with creatures, pickups, a swing and a bolt.

    :param levels: the dungeons, in order (texts, :class:`LevelFile` s or :class:`Dungeon` s)
    :param back: called to leave (the editor's playtest)
    :param on_finish: ``fn(seconds, stats)`` when the last way out is reached
    :param on_level: ``fn(index, seconds, stats)`` as each dungeon is left
    :param creatures: the creature kinds by name (:data:`CREATURES` unless given)
    :param start: which dungeon to start in
    """
    hp_max = 100
    embers_max = 60
    bolt_cost = 12
    bolt_damage = 20
    swing_damage = 18
    embers_back = 1.5                                  # a second

    def __init__(self, levels: "Sequence[str | LevelFile | Dungeon] | str", back: Callable[[], None] | None = None,
                 on_finish: Callable[[float, Stats], Any] | None = None,
                 on_level: Callable[[int, float, Stats], Any] | None = None, sounds=None, mode: str | None = None,
                 legend=None, creatures: Mapping[str, Kind] | None = None, start: int = 0):
        self.levels = [levels] if isinstance(levels, (str, LevelFile, Dungeon)) else list(levels)
        if not self.levels:
            raise HearthValueError("a crawl needs at least one dungeon")
        if not 0 <= start < len(self.levels):
            raise HearthValueError(f"there's no dungeon {start}", value=start)
        self.index = start
        self.kinds = dict(CREATURES if creatures is None else creatures)
        self.on_done = on_finish
        self.on_level = on_level
        self.stats = Stats()
        self.total = 0.0
        self.hp = self.hp_max
        self.embers = float(self.embers_max)
        super().__init__(self.levels[start], back=back, sounds=sounds, mode=mode, legend=legend)

    # ---------------------------------------------------------- the level
    def restart(self) -> None:
        """This dungeon from its start (after falling, or to try again)."""
        self.source = self.levels[self.index]
        super().restart()
        d = self.dungeon
        self.creatures: list[Creature] = []
        self.pickups: list[Thing] = []
        for t in list(d.things):
            name = t.data.get("creature")
            if name:
                if name not in self.kinds:
                    raise HearthValueError(f"no creature called {name!r}", value=name)
                c = Creature(self.kinds[name], d.level, t.x, t.y)
                d.things.remove(t)
                d.things.append(c.thing)
                self.creatures.append(c)
            elif t.data.get("pickup"):
                self.pickups.append(t)
        self.bolts: list[Bolt] = []
        self.dead = False
        self.hurt_flash = 0.0
        self.swing = 0.0
        self.cast = 0.0
        self.next_in = 0.0
        if self.hp <= 0:
            self.hp = self.hp_max
        self.embers = max(self.embers, self.embers_max / 2)

    @property
    def foes(self) -> int:
        """Creatures still standing."""
        return sum(c.alive for c in self.creatures)

    def finish(self) -> None:
        if self.finished or self.dead:
            return
        self.finished = True
        self.total += self.time
        self.stats.levels.append(self.time)
        if self.on_level is not None:
            self.on_level(self.index, self.time, self.stats)
        if self.index + 1 < len(self.levels):
            self.say(f"Out in {self.time:.1f} s. Deeper…")
            self.play("select")
            self.next_in = 2.0
        else:
            self.say(f"Out of the last of them, in {self.total:.1f} s!")
            self.play("fanfare")
            if self.on_done is not None:
                self.on_done(self.total, self.stats)

    def next_level(self) -> None:
        """On to the next dungeon (you keep your hearts and embers, and get a few back)."""
        self.index += 1
        self.hp = min(self.hp_max, self.hp + 25)
        self.restart()

    # ------------------------------------------------------------- fighting
    def hurt(self, amount: int, by: str = "") -> None:
        """You're hit."""
        if self.dead or self.finished:
            return
        self.hp = max(0, self.hp - amount)
        self.stats.hurt += amount
        self.hurt_flash = 0.35
        self.play("hurt")
        if self.hp <= 0:
            self.dead = True
            self.stats.deaths += 1
            self.say(f"The {by or 'dark'} gets you. Enter to try again.")
            self.play("defeat")

    def strike(self) -> Creature | None:
        """Swing at what's in front of you (close up); gives back what was hit."""
        if self.swing > 0 or self.dead or self.finished:
            return None
        self.swing = 0.35
        self.play("whoosh")
        you = self.you
        best, best_d = None, 2.0
        for c in self.creatures:
            if not c.alive:
                continue
            d = math.hypot(c.x - you.x, c.y - you.y)
            ang = math.degrees(math.atan2(c.x - you.x, -(c.y - you.y))) % 360
            off = abs((ang - you.angle + 540) % 360 - 180)
            if d < best_d and off < 40 and can_see(you.level, (you.x, you.y, you.z + 1.2), (c.x, c.y, c.z),
                                                   you.sector):
                best, best_d = c, d
        if best is not None:
            self._hit(best, self.swing_damage)
        return best

    def bolt(self) -> bool:
        """Cast an ember bolt where you're looking (it costs embers)."""
        if self.cast > 0 or self.dead or self.finished or self.embers < self.bolt_cost:
            if self.embers < self.bolt_cost and not self.dead:
                self.say("Not enough embers.")
            return False
        self.embers -= self.bolt_cost
        self.cast = 0.4
        self.stats.bolts += 1
        you = self.you
        a, p = math.radians(you.angle), math.radians(you.pitch)
        speed = 14.0
        self._fly(you.x + math.sin(a) * 0.4, you.y - math.cos(a) * 0.4, you.z + 1.3,
                  math.sin(a) * math.cos(p) * speed, -math.cos(a) * math.cos(p) * speed, math.sin(p) * speed,
                  self.bolt_damage, True, SPARK_PAL)
        self.play("cast")
        return True

    def throw(self, c: Creature, at: tuple[float, float, float]) -> None:
        """A creature throws a spark at a point."""
        dx, dy, dz = at[0] - c.x, at[1] - c.y, at[2] - c.z
        n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        v = c.kind.throws
        self._fly(c.x, c.y, c.z, dx / n * v, dy / n * v, dz / n * v, c.kind.damage, False, ICE_SPARK_PAL)
        self.play("zap")

    def _fly(self, x, y, z, dx, dy, dz, damage, mine, palette) -> None:
        lv = self.dungeon.level
        s = lv.sector_at(x, y, self.you.sector)
        t = Thing(x, y, frames=[list(f) for f in SPARK], palette=dict(palette), width=0.35, fps=12.0, name="bolt")
        self.bolts.append(Bolt(x, y, z, dx, dy, dz, damage, mine, s, t))
        self.dungeon.things.append(t)

    def _hit(self, c: Creature, amount: int) -> None:
        self.play("hit")
        if c.hurt(amount):
            self.stats.beaten += 1
            self.play("thud")
            if not self.foes:
                self.say("All quiet now.")

    def _move_bolts(self, dt: float) -> None:
        lv = self.dungeon.level
        you = self.you
        keep = []
        for b in self.bolts:
            b.life -= dt
            gone = b.life <= 0
            steps = max(1, int(math.hypot(b.dx, b.dy) * dt / 0.2) + 1)
            for _ in range(steps if not gone else 0):
                b.x += b.dx * dt / steps
                b.y += b.dy * dt / steps
                b.z += b.dz * dt / steps
                b.sector = lv.sector_at(b.x, b.y, b.sector)
                if b.sector is None:
                    gone = True
                    break
                sec = lv.sectors[b.sector]
                if not sec.floor < b.z < (math.inf if sec.sky else sec.ceil):
                    gone = True
                    break
                if b.mine:
                    hit = next((c for c in self.creatures if c.alive and math.hypot(c.x - b.x, c.y - b.y) < 0.6
                                and abs(c.z - b.z) < 1.0), None)
                    if hit is not None:
                        self._hit(hit, b.damage)
                        gone = True
                        break
                elif math.hypot(you.x - b.x, you.y - b.y) < 0.5 and you.z - 0.2 < b.z < you.z + 2.0:
                    self.hurt(b.damage, "wisp")
                    gone = True
                    break
            if gone:
                if b.thing in self.dungeon.things:
                    self.dungeon.things.remove(b.thing)
                continue
            b.thing.x, b.thing.y = b.x, b.y
            b.thing.z = b.z - lv.sectors[b.sector].floor - 0.2
            keep.append(b)
        self.bolts = keep

    # ---------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Key):
            k = str(ev)
            if k == "x":
                self.strike()
                return True
            if k == "z":
                self.bolt()
                return True
            if k == "enter" and self.dead:
                self.restart()
                return True
            if k == "enter" and self.finished and self.index + 1 < len(self.levels) and self.back is None:
                self.next_level()
                return True
            if k == "enter" and self.finished and self.index + 1 >= len(self.levels) and self.back is None:
                self.index, self.total, self.stats, self.hp = 0, 0.0, Stats(), self.hp_max
                self.restart()
                return True
        return super().handle(ev)

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        if self.dead:
            self.clock += dt
            self.hurt_flash = max(0.0, self.hurt_flash - dt)
            return
        self.swing = max(0.0, self.swing - dt)
        self.cast = max(0.0, self.cast - dt)
        self.hurt_flash = max(0.0, self.hurt_flash - dt)
        self.embers = min(float(self.embers_max), self.embers + self.embers_back * dt)
        super().update(dt)
        for c in self.creatures:
            c.update(dt, self)
        self._move_bolts(dt)
        you = self.you
        for t in self.pickups:
            if t.visible and math.hypot(t.x - you.x, t.y - you.y) < 1.0:
                what, amount, sound = PICKUPS.get(t.data["pickup"], ("hp", 0, "coin"))
                full = self.hp >= self.hp_max if what == "hp" else self.embers >= self.embers_max
                if full:
                    continue
                t.visible = False
                self.stats.picked += 1
                if what == "hp":
                    self.hp = min(self.hp_max, self.hp + amount)
                else:
                    self.embers = min(float(self.embers_max), self.embers + amount)
                self.play(sound)
        if self.next_in > 0 and self.back is None:
            self.next_in -= dt
            if self.next_in <= 0:
                self.next_level()

    # ----------------------------------------------------------------- draw
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 3)
        c = PixelCanvas.for_cells(W, H, self.mode, fill="#000000")
        self.view.draw(c, self.you.camera, self.dungeon.things, self.clock)
        if self.map:
            self.draw_map(c)
        else:
            self._crosshair(c)
            self._hand(c)
        if self.hurt_flash > 0 or self.dead:
            k = 0.55 if self.dead else self.hurt_flash
            self._tint(c, "#c01818", min(0.6, k))
        c.draw(s, 0, 1)
        self._hud(s, W)

    @staticmethod
    def _crosshair(c: PixelCanvas) -> None:
        mx, my = c.width // 2, c.height // 2
        for dx in (-2, -1, 1, 2):
            c.set(mx + dx, my, "#f0e0c0")
        for dy in (-1, 1):
            c.set(mx, my + dy, "#f0e0c0")

    def _hand(self, c: PixelCanvas) -> None:
        """The hand with its ember wand, bobbing as you walk, thrust out as you swing or cast."""
        scale = max(1, c.height // 16)
        frame = HAND[1 if self.cast > 0 or int(self.clock * 4) % 2 else 0]
        w, h = len(frame[0]) * scale, len(frame) * scale
        bob = int(math.sin(self.clock * 8) * scale) if self.held("up") or self.held("down") else 0
        push = 0
        if self.swing > 0:
            push = int(math.sin((0.35 - self.swing) / 0.35 * math.pi) * w * 0.8)
        elif self.cast > 0:
            push = int(self.cast / 0.4 * scale * 3)
        x0 = c.width * 2 // 3 - push
        y0 = c.height - h + bob + scale + (-push // 3)
        for ry, row in enumerate(frame):
            for rx, ch in enumerate(row):
                col = HAND_PAL.get(ch)
                if col is None:
                    continue
                for py in range(scale):
                    for px in range(scale):
                        c.set(x0 + rx * scale + px, y0 + ry * scale + py, col)

    @staticmethod
    def _tint(c: PixelCanvas, colour: str, amount: float) -> None:
        from ..term.post import Fade, apply
        apply(c, [Fade(amount, colour)])

    def _hud(self, s: Surface, W: int) -> None:
        s.text(0, 0, " " * W, "on #10141c")
        place = f"{self.dungeon.name}" + (f" · {self.index + 1} of {len(self.levels)}" if len(self.levels) > 1 else "")
        s.text(1, 0, f"{place} · {self.time:5.1f} s · foes {self.foes}", "#e0d0b0 on #10141c")
        y = s.height - 2
        s.text(0, y, " " * W, "on #10141c")
        hp = max(0, self.hp)
        bar = 12
        full = round(hp / self.hp_max * bar)
        s.text(1, y, "♥ ", "bold #ff5a5a on #10141c")
        s.text(3, y, "█" * full, "#e04040 on #10141c")
        s.text(3 + full, y, "░" * (bar - full), "#4a2020 on #10141c")
        s.text(4 + bar, y, f"{hp:3d}", "#f0d0d0 on #10141c")
        x = 9 + bar
        emb = round(self.embers / self.embers_max * bar)
        s.text(x, y, "✦ ", "bold #ffb040 on #10141c")
        s.text(x + 2, y, "█" * emb, "#ff9a2a on #10141c")
        s.text(x + 2 + emb, y, "░" * (bar - emb), "#4a3010 on #10141c")
        x += bar + 4
        keys = "  ".join("⚷ " + k for k in sorted(self.keys))
        if keys:
            s.text(x, y, keys, "bold #ffd24a on #10141c")
            x += len(keys) + 2
        if self.message:
            s.text(x + 1, y, self.message[: max(0, W - x - 2)], "#f0e0c0 on #10141c")
        if self.dead:
            key_hints(s, s.height - 1, [("enter", "try again"), ("esc", "back" if self.back else "leave")], 1)
        elif self.finished and self.index + 1 >= len(self.levels) and self.back is None:
            key_hints(s, s.height - 1, [("enter", "from the start"), ("q", "leave")], 1)
        else:
            key_hints(s, s.height - 1, [("↑↓", "walk"), ("←→", "turn"), ("a d", "aside"), ("x", "swing"),
                                        ("z", "bolt"), ("space", "open"), ("r f", "look"), ("tab", "map"),
                                        ("esc", "back" if self.back else "leave")], 1)


__all__ = ["CREATURES", "Bolt", "Crawl", "Creature", "Kind", "PICKUPS", "Stats", "can_see"]
