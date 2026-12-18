"""Ember Arena: hold the hearth against waves from the deep with six of Ashen Deep's spells.

The showcase for 0.11's effects and sound. Every spell is the RPG's own ability (its name, MP,
power and element from :data:`~hearthglyph.realm.rpg.ABILITIES`) with its look from
:func:`~hearthglyph.realm.looks.look_for`, played by a
:class:`~hearthglyph.term.abilityfx.Cast` into one particle system, with shake, hit-stop,
flashes and sound. The foes are Ashen Deep's monsters, with their own weaknesses: fire heals an
Ember Slime, holy burns the dead.

Give it a folder (``hearthglyph arena my-looks``) and the spells' looks are written there the
first time, then read from there: change them in ``hearthglyph fxedit my-looks/ember.json`` and
play again.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import HearthglyphException
from ..realm.bestiary import BESTIARY
from ..realm.looks import look_for, save_looks
from ..realm.rpg import ABILITIES, ELEMENT_COLOR
from ..term import Key, Scene, Surface, key_hints
from ..term.abilityfx import AbilityFX, Cast, Phase
from ..term.motion import Flash, HitStop, Popups, Shake
from ..term.particles import ParticleSystem
from ..term.store import Store, data_dir
from . import options

#: The six spells, on keys 1 to 6: the RPG's abilities.
SPELLBOOK = ("ember", "frost", "spark", "smite", "inferno", "mend")

#: Which monsters each wave brings on (each wave also brings the ones before).
WAVES = (("slime", "bat"), ("goblin", "fungus"), ("skeleton", "wisp"), ("shade", "shaman"),
         ("golem", "ogre"), ("wraith", "abomination"))

LANES = 5
HEARTH_HP = 100
MAX_MP = 40
MP_PER_SECOND = 2.5
COOLDOWN = 0.45            # seconds between casts
FOE_HP = 0.5               # the arena's foes have this share of their battle HP
SLOW = 3.0                 # seconds frost slows a foe for
STUN = 0.7                 # seconds lightning stops a foe for
UNDEAD = {"skeleton", "shade", "wraith"}

#: What a foe looks like when it falls: dust in its own colour.
FALL = AbilityFX("fall", [Phase("fall", 0.5, [
    {"particles": "dust", "at": "target", "changes": {"burst": 24, "colors": ["#e8e0d4", "#a89a8a", "#6a5e52",
                                                                             "#2a241e"]}}])])


@dataclass(eq=False)
class Foe:
    """One of the deep's monsters, walking along a lane towards the hearth."""
    key: str
    name: str
    glyph: str
    color: str
    hp: float
    max_hp: float
    speed: float               # cells a second
    atk: float
    affinities: dict
    lane: int
    x: float
    y: float = 0.0
    slow: float = 0.0
    stun: float = 0.0
    cool: float = 0.0

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass(eq=False)
class Mage:
    """The one holding the hearth: moves between lanes and casts."""
    lane: int = LANES // 2
    x: float = 7.0
    y: float = 0.0


class ArenaScores:
    """The best run: the most waves held, and the most foes beaten.

    :param folder: where to keep it (hearthglyph's data folder by default)
    """

    def __init__(self, folder: Any = None):
        self.store = Store("hearthglyph", kind="arena-scores",
                           folder=folder if folder is not None else data_dir("hearthglyph") / "arena")
        try:
            raw = self.store.load("best", {})
        except HearthglyphException:
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        self.waves = _count(raw.get("waves"))
        self.beaten = _count(raw.get("beaten"))

    def record(self, waves: int, beaten: int) -> bool:
        """Count a run; True when it's a new best."""
        better = (waves, beaten) > (self.waves, self.beaten)
        if better:
            self.waves, self.beaten = waves, beaten
            try:
                self.store.save("best", {"waves": waves, "beaten": beaten})
            except HearthglyphException:
                pass                           # a full disk shouldn't stop the game
        return better


def _count(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


@dataclass
class _Spell:
    key: str
    name: str
    mp: int
    power: float
    element: str
    target: str
    look: AbilityFX = field(repr=False)


class ArenaScene(Scene):
    """Ember Arena.

    :param seed: for the waves (random if not given)
    :param looks: a folder of ``<key>.json`` looks to use for the spells (written there first if
        they aren't)
    :param scores: where the best run is kept (:class:`ArenaScores` by default; ``None`` keeps none)
    :param sounds: the :class:`~hearthglyph.term.sound.Player` the spells play through (the
        games' own if not given)
    """
    animated = True

    def __init__(self, seed: int | None = None, looks: Any = None, scores: ArenaScores | None | Any = ...,
                 sounds: Any = None):
        self.rng = random.Random(seed)
        self.looks = Path(looks) if looks is not None else None
        if self.looks is not None:
            save_looks(SPELLBOOK, self.looks)
        self.spells = [self._spell(k) for k in SPELLBOOK]
        self.scores = ArenaScores() if scores is ... else scores
        self.sounds = sounds if sounds is not None else options.sounds()
        self.fx = ParticleSystem(seed=self.rng.randrange(1 << 30))
        self.shake, self.flash, self.hitstop = Shake(max_x=2, max_y=1, decay=1.8), Flash(), HitStop()
        self.popups = Popups(duration=0.9, rise=2)
        self.width, self.height = 80, 24
        self.reset()

    def _spell(self, key: str) -> _Spell:
        ab = ABILITIES[key]
        return _Spell(key, ab.name, ab.mp, ab.power, ab.element, ab.target, look_for(ab, folder=self.looks))

    # ------------------------------------------------------------------ the run
    def reset(self) -> None:
        self.mage = Mage()
        self.hp = float(HEARTH_HP)
        self.mp = float(MAX_MP)
        self.wave = 0
        self.beaten = 0
        self.foes: list[Foe] = []
        self.casts: list[Cast] = []
        self.to_spawn: list[str] = []
        self.spawn_in = 0.0
        self.cooldown = 0.0
        self.banner, self.banner_t = "", 0.0
        self.next_wave_in = 1.0
        self.cleared = False
        self.stage = "play"      # play | paused | over
        self.best = False
        self.message = "↑↓ to pick a lane, 1–6 to cast"
        self.t = 0.0

    def start_wave(self) -> None:
        self.wave += 1
        self.cleared = False
        pool = [k for w in WAVES[:min(self.wave, len(WAVES))] for k in w]
        newest = WAVES[min(self.wave, len(WAVES)) - 1]
        n = 3 + 2 * self.wave
        self.to_spawn = [self.rng.choice(newest if self.rng.random() < 0.4 else pool) for _ in range(n)]
        self.spawn_in = 0.5
        self.banner, self.banner_t = f"Wave {self.wave}", 1.6

    def spawn(self, key: str, lane: int | None = None, x: float | None = None) -> Foe:
        m = BESTIARY[key]
        hp = max(6.0, round(m.stats["hp"] * FOE_HP * (1 + 0.08 * max(0, self.wave - 1))))
        lane = self.rng.randrange(LANES) if lane is None else lane
        foe = Foe(key, m.name, m.glyph, m.color, hp, hp, (1.1 + m.stats["spd"] * 0.1) * (1 + 0.04 * self.wave),
                  m.stats["atk"] * 0.4, dict(m.affinities), lane, self.right if x is None else x)
        foe.y = self.lane_y(lane)
        self.foes.append(foe)
        return foe

    # --------------------------------------------------------------- the field
    @property
    def top(self) -> int:
        return 4

    @property
    def right(self) -> float:
        return float(self.width - 3)

    @property
    def wall(self) -> float:
        """Where foes stop to attack the hearth."""
        return self.mage.x + 3

    def lane_y(self, lane: int) -> float:
        gap = max(2, (self.height - self.top - 4) // LANES)
        return float(self.top + 1 + lane * gap)

    def _fit(self, w: int, h: int) -> None:
        if (w, h) != (self.width, self.height):
            self.width, self.height = w, h
            self.mage.y = self.lane_y(self.mage.lane)
            for f in self.foes:
                f.y = self.lane_y(f.lane)
                f.x = min(f.x, self.right)

    # ---------------------------------------------------------------- casting
    def target_in_lane(self) -> Foe | None:
        """The nearest foe in the mage's lane."""
        ahead = [f for f in self.foes if f.alive and f.lane == self.mage.lane]
        return min(ahead, key=lambda f: f.x) if ahead else None

    def cast(self, i: int) -> Cast | None:
        """Cast spell ``i`` (0 to 5); None, with a message, when it can't be."""
        if self.stage != "play":
            return None
        sp = self.spells[i]
        if self.cooldown > 0:
            return None
        if self.mp < sp.mp:
            self.message = f"Not enough MP for {sp.name} ({sp.mp})."
            return None
        if sp.target in ("ally", "allies", "self"):
            targets: list[Any] = [self.mage]
        elif sp.target == "enemies":
            targets = [f for f in self.foes if f.alive]
        else:
            t = self.target_in_lane()
            targets = [t] if t is not None else []
        if not targets:
            self.message = f"No foe in this lane for {sp.name}."
            return None
        self.mp -= sp.mp
        self.cooldown = COOLDOWN
        self.message = sp.name + "!"
        first = None
        for n, t in enumerate(targets):
            c = Cast(sp.look, self.mage, t, particles=self.fx, shake=self.shake, flash=self.flash,
                     hitstop=self.hitstop, sounds=self.sounds if n == 0 else None, seed=self.rng.randrange(1 << 30),
                     on_event=lambda ev, cast, sp=sp, t=t: self._landed(ev, sp, t))
            self.casts.append(c)
            first = first or c
        return first

    def affinity(self, foe: Foe, element: str) -> float:
        return float(foe.affinities.get(element if element != "none" else "physical", 1.0))

    def _landed(self, event: str, sp: _Spell, target: Any) -> None:
        if event != "hit":
            return
        if target is self.mage:
            healed = min(HEARTH_HP - self.hp, sp.power)
            self.hp += healed
            self.popups.add(self.mage, f"+{round(healed)}", "bold #7ccf6b")
            return
        foe: Foe = target
        if not foe.alive:
            return
        k = self.affinity(foe, sp.element)
        if sp.element == "holy" and foe.key in UNDEAD:
            k = max(k, 2.0)
        dmg = round(sp.power * k)
        color = ELEMENT_COLOR.get(sp.element, "#e8e0d4")
        if dmg < 0:
            foe.hp = min(foe.max_hp, foe.hp - dmg)
            self.popups.add(foe, f"+{-dmg} absorbed", "bold #7ccf6b")
            return
        foe.hp -= dmg
        text = f"-{dmg}" + (" WEAK!" if k > 1 else " resist" if 0 < k < 1 else " immune" if k == 0 else "")
        self.popups.add(foe, text, f"bold {color}", big=k > 1)
        if sp.element == "ice":
            foe.slow = SLOW
        elif sp.element == "bolt":
            foe.stun = STUN
        if not foe.alive:
            self.beaten += 1
            self.casts.append(Cast(FALL.recolor(["#ffffff", foe.color, foe.color, "#2a241e"]), foe, foe,
                                   particles=self.fx))

    # ---------------------------------------------------------------- the loop
    def handle(self, ev) -> bool:
        if not isinstance(ev, Key):
            return False
        if ev == "escape" or (ev == "q" and self.stage != "play"):
            self.sounds.stop()
            self.app.pop(self)
            return True
        if self.stage == "over":
            if ev == "enter":
                self.reset()
            return True
        if ev == "p":
            self.stage = "paused" if self.stage == "play" else "play"
            return True
        if self.stage != "play":
            return True
        if ev in ("up", "w", "k"):
            self.mage.lane = max(0, self.mage.lane - 1)
        elif ev in ("down", "s", "j"):
            self.mage.lane = min(LANES - 1, self.mage.lane + 1)
        elif str(ev) in "123456" and len(str(ev)) == 1:
            self.cast(int(str(ev)) - 1)
        else:
            return False
        self.mage.y = self.lane_y(self.mage.lane)
        return True

    def update(self, dt: float) -> None:
        self.popups.update(dt)
        self.flash.update(dt)
        self.shake.update(dt)
        dt = self.hitstop.scale(dt)
        self.t += dt
        self.banner_t = max(0.0, self.banner_t - dt)
        for c in self.casts:
            c.update(dt)
        self.casts = [c for c in self.casts if not c.done]
        self.fx.update(dt)
        if self.stage != "play":
            return
        self.mage.y = self.lane_y(self.mage.lane)
        self.cooldown = max(0.0, self.cooldown - dt)
        self.mp = min(MAX_MP, self.mp + MP_PER_SECOND * dt)
        self._walk(dt)
        self.foes = [f for f in self.foes if f.alive]
        if self.to_spawn:
            self.spawn_in -= dt
            if self.spawn_in <= 0:
                self.spawn(self.to_spawn.pop())
                self.spawn_in = max(0.6, 2.2 - 0.15 * self.wave) * self.rng.uniform(0.6, 1.3)
        elif not self.foes:
            if self.wave and not self.cleared:
                self.cleared = True
                self.banner, self.banner_t = f"Wave {self.wave} held!", 1.6
                self.hp = min(HEARTH_HP, self.hp + 10)
                self.mp = min(MAX_MP, self.mp + MAX_MP / 2)
                options.play("level_up")
                self.next_wave_in = 2.5
            self.next_wave_in = max(0.0, self.next_wave_in - dt)
            if self.next_wave_in == 0 and not self.casts:
                self.start_wave()

    def _walk(self, dt: float) -> None:
        for f in self.foes:
            f.y = self.lane_y(f.lane)
            if f.stun > 0:
                f.stun -= dt
                continue
            f.slow = max(0.0, f.slow - dt)
            if f.x > self.wall:
                f.x = max(self.wall, f.x - f.speed * dt * (0.45 if f.slow > 0 else 1.0))
                continue
            f.cool -= dt
            if f.cool <= 0:                         # at the hearth: it attacks
                f.cool = 1.5
                self.hp -= f.atk
                self.popups.add("hearth", f"-{round(f.atk)}", "bold #ff5a4a")
                self.flash.hit("hearth", "#ff5a4a", 0.25)
                self.shake.add(0.3)
                options.play("hurt", volume=0.5)
                if self.hp <= 0:
                    self._over()
                    return

    def _over(self) -> None:
        self.hp = 0
        self.stage = "over"
        held = max(0, self.wave - 1)
        self.best = self.scores.record(held, self.beaten) if self.scores is not None else False
        options.play("defeat")

    # ---------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        self._fit(s.width, s.height)
        W, H = s.width, s.height
        s.fill(" ", "on #120d0b")
        dx, dy = self.shake.offset()
        best = f"  ·  best: wave {self.scores.waves}" if self.scores is not None and self.scores.waves else ""
        s.text(2, 0, "EMBER ARENA", "bold #ffcf5a")
        s.text(15, 0, f"Wave {self.wave}  ·  beaten {self.beaten}{best}", "#9aa4b0")
        self._bar(s, 2, 1, "Hearth", self.hp, HEARTH_HP, "#ff8c42")
        self._bar(s, 2, 2, "MP    ", self.mp, MAX_MP, "#6fb8ff")
        s.text(36, 1, self.message[: max(0, W - 38)], "#c8beb0")
        for lane in range(LANES):                    # the lanes, the hearth and its wall
            y = int(self.lane_y(lane)) + dy
            here = lane == self.mage.lane
            s.text(int(self.wall) + 1 + dx, y, "·" * max(0, W - int(self.wall) - 3), "#4a3a30" if here else "#2a201a")
            flick = "▓▒"[int(self.t * 6 + lane) % 2]
            s.text(1 + dx, y, flick, self.flash.tint("hearth", "#ff8c42" if here else "#a0461a"))
            s.text(int(self.wall) + dx, y, "┊", "#6a5040")
        for p, up in self.popups.for_key("hearth"):
            s.text(1, int(self.lane_y(0)) - 1 + p.dy - up, p.text, self.popups.style(p))
        for f in self.foes:
            x, y = int(round(f.x)) + dx, int(f.y) + dy
            col = "#8fd8ff" if f.slow > 0 else "#ffe14a" if f.stun > 0 else f.color
            s.text(x, y, f.glyph, "bold " + self.flash.tint(f, col))
            s.text(x + 1, y, " ▁▂▃▄▅▆▇█"[max(1, math.ceil(8 * f.hp / f.max_hp))], "#7ccf6b" if f.hp > f.max_hp / 3 else "#ff6b5a")
        for c in self.casts:
            c.draw(s, (-dx, -dy))
        self.fx.draw(s, origin=(-dx, -dy))
        mx, my = int(self.mage.x) + dx, int(self.mage.y) + dy      # the mage stays in sight through it all
        s.text(mx, my, "@", "bold " + self.flash.tint(self.mage, "#ffd27a"))
        s.text(mx - 1, my, "▸" if self.target_in_lane() else " ", "#ffd27a")
        for key in [self.mage, *self.foes]:
            for p, up in self.popups.for_key(key):
                s.text(int(key.x) - len(p.text) // 2 + dx, int(key.y) - 1 + p.dy - up, p.text, self.popups.style(p))
        self._draw_spells(s, H - 2)
        if self.banner_t > 0 and self.banner:
            s.text((W - len(self.banner)) // 2, self.top - 1, self.banner, "bold #ffd27a")
        if self.stage == "paused":
            s.text((W - 6) // 2, H // 2, "PAUSED", "bold #ffd27a")
        if self.stage == "over":
            lines = ["The hearth has gone out.", f"Waves held: {max(0, self.wave - 1)}   Foes beaten: {self.beaten}",
                     "A new best!" if self.best else "", "enter: again  ·  esc: leave"]
            for i, line in enumerate(lines):
                s.text((W - len(line)) // 2, H // 2 - 2 + i, line, "bold #ff8c42" if i == 0 else "#e8e0d4")
            return
        key_hints(s, H - 1, [("↑↓", "lane"), ("1–6", "cast"), ("p", "pause"), ("esc", "leave")], 1)

    def _bar(self, s: Surface, x: int, y: int, label: str, v: float, most: float, color: str) -> None:
        n = 20
        k = max(0, min(n, round(n * v / most)))
        s.text(x, y, label, "#9aa4b0")
        s.text(x + 7, y, "█" * k, color)
        s.text(x + 7 + k, y, "░" * (n - k), "#2a201a")
        s.text(x + 8 + n, y, f"{max(0, math.ceil(v)):3d}", "#e8e0d4")

    def _draw_spells(self, s: Surface, y: int) -> None:
        x = 2
        for i, sp in enumerate(self.spells):
            ok = self.mp >= sp.mp
            color = ELEMENT_COLOR.get(sp.element, "#7ccf6b" if sp.target == "self" else "#e8e0d4")
            label = f"{i + 1} {sp.name} {sp.mp}"
            s.text(x, y, label, ("bold " + color) if ok else "#4a4038")
            x += len(label) + 3


def arena(path: str | None = None, seed: int | None = None) -> ArenaScene:
    """The arena for ``hearthglyph arena [FOLDER]``."""
    return ArenaScene(seed=seed, looks=path)
