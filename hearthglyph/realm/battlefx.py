"""What a fight looks like: every attack, ability and item gets an effect of
:mod:`hearthglyph.term.fx` on the battle stage, and elites and bosses make an entrance.

:class:`BattleFX` keeps where each fighter stands on the stage (in canvas pixels; the battle
screen tells it with :meth:`BattleFX.place` as it draws) and runs the effects. :meth:`BattleFX.play`
starts the effect for one action and says, for each target, how many seconds until the blow
lands there, so the damage numbers can wait for the fireball.

Which effect an ability gets comes from :data:`ABILITY_FX` when it's named there, otherwise from
what it is (:func:`style_for`): physical hits slash, fire flies and bursts, bolt is lightning,
ice shatters, holy comes down as light, healing rises, buffs glow in their status colour. So an
ability you add gets a fitting effect without asking.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from ..term.fx import (FX, Aura, Delay, Entrance, Explosion, Lightning, Projectile, Rays, Shockwave, Slash,
                       emitter)
from ..term.light import LightMap
from ..term.motion import reduce_motion
from .rpg import ABILITIES, ELEMENT_COLOR, ITEMS, STATUSES, Combatant

#: Effects named for particular abilities (the rest are worked out by :func:`style_for`).
ABILITY_FX: dict[str, str] = {
    "power_strike": "heavy", "maul": "heavy", "flurry": "flurry", "cleave": "sweep", "tail_sweep": "sweep",
    "tempest": "storm", "inferno": "inferno", "ember_breath": "breath", "cinder_storm": "meteors",
    "screech": "wail", "dread_wail": "wail", "wing_gale": "gale", "spores": "spores", "kindle": "rekindle",
    "smite": "holy", "purify": "cleanse", "swipe": "steal", "venom_edge": "venom", "bite": "bite",
    "bone_rattle": "rattle", "dark_mend": "dark_heal",
    "hearthfire": "meteors", "starfall": "holy", "sanctuary": "rekindle", "thousand_cuts": "flurry",
    "twin_flame": "inferno",
}

#: Every style :meth:`BattleFX.play` knows.
STYLES = ("slash", "heavy", "flurry", "sweep", "bite", "venom", "fireball", "inferno", "breath", "meteors",
          "ice", "blizzard", "bolt", "storm", "holy", "arcane", "poison", "spores", "heal", "dark_heal",
          "cleanse", "rekindle", "buff", "sleep", "blind", "slow", "curse", "wail", "gale", "rattle", "steal",
          "throw", "defend")

#: How strongly effects flash the battle stage (they come every few seconds, so gently).
FLASH = 0.3

BUFFS = ("protect", "shell", "haste", "regen", "defend")


def style_for(cause: str) -> str | None:
    """The effect style for an event's cause (``"attack"``, ``"ability:ember"``,
    ``"item:potion"``, ``"defend"``), or None when it has none."""
    if cause == "attack":
        return "slash"
    if cause == "defend":
        return "defend"
    kind, _, key = cause.partition(":")
    if kind == "ability" and key in ABILITIES:
        if key in ABILITY_FX:
            return ABILITY_FX[key]
        ab = ABILITIES[key]
        many = ab.target in ("enemies", "allies")
        if ab.kind in ("physical", "drain"):
            if ab.status == "poison":
                return "venom"
            if ab.element != "none":
                return _element_style(ab.element, many)
            return "sweep" if many else ("heavy" if ab.power >= 1.5 else "slash")
        if ab.kind == "magic":
            return _element_style(ab.element, many)
        if ab.kind == "heal":
            return "heal" if ab.power else "cleanse"
        if ab.kind == "revive":
            return "rekindle"
        if ab.kind == "steal":
            return "steal"
        if ab.kind == "status":
            return _status_style(ab.status)
        return "arcane"
    if kind == "item" and key in ITEMS:
        it = ITEMS[key]
        if getattr(it, "damage", 0):
            return "throw"
        if getattr(it, "revive", 0):
            return "rekindle"
        if getattr(it, "heal", 0) or getattr(it, "mp", 0):
            return "heal"
        if getattr(it, "cures", ()):
            return "cleanse"
        return "buff" if getattr(it, "status", None) else None
    return None


def _element_style(element: str, many: bool) -> str:
    return {"fire": "inferno" if many else "fireball", "ice": "blizzard" if many else "ice",
            "bolt": "storm" if many else "bolt", "holy": "holy", "poison": "poison"}.get(element, "arcane")


def _status_style(status: str | None) -> str:
    if status in BUFFS:
        return "buff"
    return {"poison": "poison", "sleep": "sleep", "blind": "blind", "slow": "slow"}.get(status or "", "curse")


def _status_of(cause: str) -> str | None:
    kind, _, key = cause.partition(":")
    if kind == "ability" and key in ABILITIES:
        return ABILITIES[key].status
    if kind == "item" and key in ITEMS:
        return getattr(ITEMS[key], "status", None)
    return None


def _element_of(cause: str) -> str:
    kind, _, key = cause.partition(":")
    if kind == "ability" and key in ABILITIES:
        return ABILITIES[key].element
    if kind == "item" and key in ITEMS:
        return getattr(ITEMS[key], "element", "none") or "none"
    return "none"


@dataclass
class Spot:
    """Where a fighter stands on the stage, in canvas pixels: its box's top-left, width and height."""
    x: float
    y: float
    w: float
    h: float

    @property
    def centre(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2

    @property
    def feet(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h - 1


class BattleFX:
    """The effects on one battle's stage (see the module docs)."""

    def __init__(self, seed: int | None = None):
        self.fx = FX()
        self.spots: dict[int, Spot] = {}
        self.rng = random.Random(seed)
        self.width = self.height = 0
        self.entrance: Entrance | None = None

    # -------------------------------------------------------------- the stage
    def place(self, c: Combatant, x: float, y: float, w: float, h: float) -> None:
        """Say where ``c`` is drawn now (canvas pixels)."""
        self.spots[id(c)] = Spot(x, y, w, h)

    def spot(self, c: Combatant | None) -> Spot | None:
        return self.spots.get(id(c)) if c is not None else None

    def __len__(self) -> int:
        return len(self.fx)

    def update(self, dt: float) -> None:
        self.fx.update(dt)
        ent = self.entrance
        if ent is not None and ent.t >= ent.duration:      # its last motes can fade while the fight goes on
            self.entrance = None

    def draw(self, canvas) -> None:
        """Light the fighters with the effects, then draw the effects and any flash."""
        self.width, self.height = canvas.width, canvas.height
        if canvas.width <= 0 or canvas.height <= 0:
            return
        if self.fx.lights():
            lm = LightMap((canvas.width + 3) // 4, (canvas.height + 3) // 4, ambient=1.0)
            self.fx.light(lm, cell=4, strength=0.5)
            back = canvas.px[0]                    # the backdrop isn't lit: only the fighters catch it
            lm.shade(canvas, cell=4, emissive=frozenset({back}) if back else frozenset())
        self.fx.draw(canvas)
        self.fx.flash_canvas(canvas, scale=FLASH)

    def take_trauma(self) -> float:
        return self.fx.take_trauma()

    def seed(self) -> int:
        return self.rng.randrange(1 << 30)

    # --------------------------------------------------------------- actions
    def play(self, cause: str, actor: Combatant | None, targets: list[Combatant]) -> dict[int, float]:
        """Start the effect for ``actor`` doing ``cause`` to ``targets``. Returns, by ``id`` of each
        target, the seconds until it's hit (0 when there's no effect or no stage yet)."""
        style = style_for(cause)
        delays = {id(t): 0.0 for t in targets}
        a = self.spot(actor)
        spots = [(t, self.spot(t)) for t in targets]
        spots = [(t, s) for t, s in spots if s is not None]
        if style is None or (not spots and style != "defend"):
            return delays
        make = getattr(self, "_" + style, None)
        if make is None:
            return delays
        color = ELEMENT_COLOR.get(_element_of(cause), "#ffffff")
        status = _status_of(cause)
        if status in STATUSES:
            color = STATUSES[status][1]
        got = make(a, spots, color, status, actor)
        if got:
            delays.update(got)
        return delays

    def knocked_out(self, c: Combatant) -> None:
        """A fighter falls: a puff of dust and, for monsters, embers drifting up where it stood."""
        s = self.spot(c)
        if s is None:
            return
        x, y = s.centre
        self.fx.add(emitter("dust", x, s.y + s.h * 0.75, burst=40, area=(s.w * 0.8, s.h * 0.4), seed=self.seed()))
        if not c.is_hero:
            self.fx.add(emitter("embers", x, y, rate=30, duration=0.6, area=(s.w * 0.7, s.h * 0.6),
                                seed=self.seed()))

    def phase(self, c: Combatant) -> None:
        """A foe reaches a new phase: a ring of light, shafts of it, and embers thrown up."""
        s = self.spot(c)
        if s is None:
            return
        x, y = s.centre
        self.fx.add(Shockwave(x, y, radius=max(s.w, s.h) * 1.4, color="#ffb070", duration=0.7))
        self.fx.add(Rays(x, y, angle=-90, spread=120, length=max(s.w, s.h) * 1.2, count=6, color="#ffd890",
                         duration=1.0, seed=self.seed()))
        self.fx.add(emitter("embers", x, y, burst=50, area=(s.w * 0.6, s.h * 0.6), seed=self.seed()))

    def make_entrance(self, c: Combatant, title: str, subtitle: str = "", boss: bool = False) -> Entrance | None:
        """A dramatic entrance for ``c`` (darken, spotlight, light, title card). Bosses get
        lightning and a red light too. Shorter and calmer with reduced motion."""
        s = self.spot(c)
        if s is None or not self.width:
            return None
        x, y = s.centre
        calm = reduce_motion()
        ent = Entrance(x, y, self.width, self.height, title, subtitle,
                       color="#ff7a4a" if boss else "#ffd890", duration=1.8 if calm else 3.2, seed=self.seed())
        self.fx.add(ent)
        self.entrance = ent
        if boss and not calm:
            for i, dx in enumerate((-0.3, 0.25)):
                self.fx.add(Delay(0.9 + i * 0.25, Lightning((x + s.w * dx * 2, 0), (x + s.w * dx, s.y + s.h * 0.6),
                                                             color="#ffb08a", branches=2, strikes=2, seed=self.seed())))
            self.fx.add(Delay(0.9, emitter("embers", x, s.y + s.h, rate=50, duration=2.0, area=(s.w * 2, 4),
                                           seed=self.seed())))
        return ent

    # ----------------------------------------------------------------- styles
    # each: (actor spot, [(target, spot)], colour, status, actor) → {id(target): delay}
    def _slash(self, a, spots, color, status, actor, heavy=False):
        for t, s in spots:
            x, y = s.centre
            ang = self.rng.uniform(-50, -25) if (actor is None or not actor.is_hero) else self.rng.uniform(-155, -130)
            self.fx.add(Slash(x, y, ang, length=max(10, s.h * (1.1 if heavy else 0.8)),
                              color="#ffd890" if heavy else "#e8f0ff", width=3 if heavy else 2))
            self.fx.add(emitter("sparks", x, y, burst=30 if heavy else 12, seed=self.seed()))
            if heavy:
                self.fx.add(Shockwave(x, s.y + s.h - 1, radius=s.w * 1.4, squash=0.35, color="#ffd890"))
                self.fx.add(emitter("dust", x, s.y + s.h - 1, burst=18, area=(s.w, 2), seed=self.seed()))
        return {id(t): 0.05 for t, _ in spots}

    def _heavy(self, *args):
        return self._slash(*args, heavy=True)

    def _bite(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            for k, dy in enumerate((-3, 3)):
                self.fx.add(Delay(k * 0.06, Slash(x, y + dy, 180 * k, length=s.w * 0.7, color="#ff8a7a", width=2,
                                                  curve=0.4, duration=0.22)))
        return {id(t): 0.08 for t, _ in spots}

    def _venom(self, a, spots, color, status, actor):
        out = self._slash(a, spots, color, status, actor)
        for t, s in spots:
            self.fx.add(emitter("poison", *s.centre, rate=30, duration=0.5, area=(s.w * 0.6, s.h * 0.5),
                                seed=self.seed()))
        return out

    def _flurry(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            for i, ang in enumerate((-30, -150, -90, 20)):
                self.fx.add(Delay(i * 0.09, Slash(x + self.rng.uniform(-2, 2), y + self.rng.uniform(-2, 2), ang,
                                                  length=s.h * 0.8, color="#c8e8ff", duration=0.2)))
                self.fx.add(Delay(i * 0.09, emitter("sparks", x, y, burst=8, seed=self.seed())))
        return {id(t): 0.3 for t, _ in spots}

    def _sweep(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            x, y = s.centre
            d = i * 0.08
            self.fx.add(Delay(d, Slash(x, y, -8, length=s.w * 1.3, color="#ffe0b0", width=2, curve=0.3)))
            self.fx.add(Delay(d, emitter("sparks", x, y, burst=10, seed=self.seed())))
            out[id(t)] = d + 0.05
        return out

    def _from(self, a, s) -> tuple[float, float]:
        """Where something cast at ``s`` sets off: the actor, or off the stage's far side."""
        if a is not None:
            return a.centre
        x, y = s.centre
        return (x + 40 if x < self.width / 2 else x - 40), y - 10

    def _fireball(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            end = s.centre
            r = max(6.0, s.w * 0.45)

            def boom(x, y, r=r):
                return [Explosion(x, y, radius=r, seed=self.seed())]
            self.fx.add(Delay(i * 0.1, Projectile(self._from(a, s), end, "#ff9a3a", 0.32, 2.0, "fire", arc=4,
                                                  then=boom, seed=self.seed())))
            out[id(t)] = i * 0.1 + 0.32
        return out

    def _inferno(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            x, y = s.centre
            d = 0.25 + i * 0.12
            self.fx.add(Delay(d - 0.25, emitter("fire", x, s.y + s.h - 1, rate=90, duration=0.9,
                                                 area=(s.w, 3), seed=self.seed())))
            self.fx.add(Delay(d, Explosion(x, y, radius=max(6.0, s.w * 0.4), smoke=False, seed=self.seed())))
            out[id(t)] = d
        return out

    def _breath(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            start = self._from(a, s)
            for k in range(3):
                self.fx.add(Delay(k * 0.07, Projectile(start, (s.centre[0], s.centre[1] + (k - 1) * 3), "#ff8a3a",
                                                       0.3, 1.5, "fire", seed=self.seed())))
            self.fx.add(Delay(0.3, emitter("fire", *s.feet, rate=70, duration=0.6, area=(s.w, 2),
                                           seed=self.seed())))
            out[id(t)] = 0.32
        return out

    def _meteors(self, a, spots, color, status, actor):
        out = {}
        self.fx.add(Rays(self.width / 2, -4, angle=90, spread=70, length=self.height + 8, count=5,
                         color="#ff7a4a", duration=1.6, seed=self.seed()))
        for i, (t, s) in enumerate(spots):
            x, y = s.centre
            d = 0.15 + i * 0.18

            def boom(bx, by, s=s):
                return [Explosion(bx, by, radius=max(7.0, s.w * 0.5), seed=self.seed()),
                        Shockwave(bx, s.y + s.h - 1, radius=s.w * 1.5, squash=0.35, color="#ffb070")]
            self.fx.add(Delay(i * 0.18, Projectile((x + 18, -6), (x, y), "#ffb050", 0.15 + 0.2, 3.0, "fire",
                                                   then=boom, seed=self.seed())))
            out[id(t)] = d + 0.2
        return out

    def _ice(self, a, spots, color, status, actor, many=False):
        out = {}
        for i, (t, s) in enumerate(spots):
            x, y = s.centre

            def shatter(bx, by, s=s):
                return [emitter("frost", bx, by, burst=40, seed=self.seed()),
                        Shockwave(bx, by, radius=s.w * 0.7, color="#c8f0ff", duration=0.35, thickness=1)]
            start = (x + self.rng.uniform(-6, 6), -4) if many else self._from(a, s)
            self.fx.add(Delay(i * 0.12, Projectile(start, (x, y), "#a8e0ff", 0.28, 1.5, None,
                                                   then=shatter, seed=self.seed())))
            out[id(t)] = i * 0.12 + 0.28
        return out

    def _blizzard(self, a, spots, color, status, actor):
        if spots:
            mid = sum(s.centre[0] for _, s in spots) / len(spots)
            self.fx.add(emitter("snow", mid, 0, rate=120, duration=1.0, area=(self.width * 0.8, 2),
                                speed=(40, 70), seed=self.seed()))
        return self._ice(a, spots, color, status, actor, many=True)

    def _bolt(self, a, spots, color, status, actor, stagger=0.0):
        out = {}
        for i, (t, s) in enumerate(spots):
            x, y = s.centre
            top = (x + self.rng.uniform(-10, 10), 0)
            d = i * stagger
            self.fx.add(Delay(d, Lightning(top, (x, y), color="#c8d8ff", branches=2, strikes=2, duration=0.5,
                                           seed=self.seed())))
            self.fx.add(Delay(d + 0.04, emitter("sparks", x, y, burst=16, colors=("#ffffff", "#c8d8ff", "#5a7aff"),
                                                seed=self.seed())))
            out[id(t)] = d + 0.05
        return out

    def _storm(self, a, spots, color, status, actor):
        return self._bolt(a, spots, color, status, actor, stagger=0.16)

    def _holy(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            self.fx.add(Rays(x, -4, angle=90, spread=10, length=s.y + s.h + 4, count=3, color="#fff2c0",
                             duration=0.8, width=3, seed=self.seed()))
            self.fx.add(Delay(0.25, emitter("magic", x, y, burst=30, rate=0, duration=0.0,
                                            colors=("#ffffff", "#fff2c0", "#ffd24a"), seed=self.seed())))
            self.fx.add(Delay(0.25, Shockwave(x, y, radius=s.w * 0.8, color="#fff2c0", duration=0.4)))
        return {id(t): 0.25 for t, _ in spots}

    def _arcane(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            def pop(bx, by, s=s, color=color):
                return [emitter("magic", bx, by, burst=30, rate=0, duration=0.0, area=(s.w * 0.6, s.h * 0.6),
                                colors=("#ffffff", color, "#2a1a6a"), seed=self.seed())]
            self.fx.add(Delay(i * 0.1, Projectile(self._from(a, s), s.centre, color, 0.3, 1.5, "magic",
                                                  then=pop, seed=self.seed())))
            out[id(t)] = i * 0.1 + 0.3
        return out

    def _rise(self, spots, preset, colors=None, aura=None, d=0.0):
        for t, s in spots:
            x, y = s.centre
            kw: dict[str, Any] = {"rate": 50, "duration": 0.7, "area": (s.w, s.h * 0.6), "seed": self.seed()}
            if colors:
                kw["colors"] = colors
            self.fx.add(Delay(d, emitter(preset, x, s.y + s.h * 0.7, **kw)))
            if aura:
                self.fx.add(Delay(d, Aura(x, y, radius=max(s.w, s.h) * 0.55, color=aura, duration=0.9,
                                          motes=8, seed=self.seed())))
        return {id(t): d + 0.15 for t, _ in spots}

    def _heal(self, a, spots, color, status, actor):
        return self._rise(spots, "heal", aura="#7ccf6b")

    def _dark_heal(self, a, spots, color, status, actor):
        return self._rise(spots, "heal", colors=("#e0c8ff", "#8a5aff", "#3a1a6a"), aura="#8a5aff")

    def _cleanse(self, a, spots, color, status, actor):
        return self._rise(spots, "magic", colors=("#ffffff", "#c8f0ff", "#6ab8ff"), aura="#c8f0ff")

    def _rekindle(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            self.fx.add(Rays(x, -4, angle=90, spread=8, length=s.y + s.h + 2, count=2, color="#ffd890",
                             duration=1.0, width=3, seed=self.seed()))
        return self._rise(spots, "embers", aura="#ffb040", d=0.3)

    def _buff(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            self.fx.add(Shockwave(x, y, radius=max(s.w, s.h) * 0.6, color=color, duration=0.4, thickness=1))
        return self._rise(spots, "magic", colors=("#ffffff", color, "#2a2a2a"), aura=color)

    def _defend(self, a, spots, color, status, actor):
        if a is None:
            return {}
        x, y = a.centre
        self.fx.add(Shockwave(x, y, radius=max(a.w, a.h) * 0.55, color="#e8e0d4", duration=0.35, thickness=1))
        return {}

    def _debuff(self, spots, preset, colors, d=0.0, wave=None):
        for t, s in spots:
            x, y = s.centre
            self.fx.add(Delay(d, emitter(preset, x, y, rate=40, duration=0.6, area=(s.w * 0.8, s.h * 0.6),
                                         colors=colors, seed=self.seed())))
            if wave:
                self.fx.add(Delay(d, Shockwave(x, y, radius=s.w * 0.6, color=wave, duration=0.35, thickness=1)))
        return {id(t): d + 0.1 for t, _ in spots}

    def _poison(self, a, spots, color, status, actor):
        return self._debuff(spots, "poison", ("#d8ff7a", "#7aca3a", "#2a5a1a"), wave="#7aca3a")

    def _spores(self, a, spots, color, status, actor):
        if a is not None:
            self.fx.add(emitter("poison", *a.centre, rate=60, duration=0.4, area=(a.w, a.h * 0.5),
                                speed=(10, 30), angle=(150, 210) if a.centre[0] > self.width / 2 else (-30, 30),
                                seed=self.seed()))
        return self._debuff(spots, "poison", ("#d8ff7a", "#a8ca3a", "#3a5a1a"), d=0.3)

    def _sleep(self, a, spots, color, status, actor):
        return self._debuff(spots, "bubbles", ("#e0d8ff", "#8a7aff"), wave="#b98cff")

    def _blind(self, a, spots, color, status, actor):
        return self._debuff(spots, "smoke", ("#4a4440", "#2a2624", "#1a1614"))

    def _slow(self, a, spots, color, status, actor):
        return self._debuff(spots, "magic", ("#ffffff", "#8ab4e8", "#2a3a6a"), wave="#8ab4e8")

    def _curse(self, a, spots, color, status, actor):
        return self._debuff(spots, "magic", ("#ffffff", color, "#1a1a1a"), wave=color)

    def _wail(self, a, spots, color, status, actor):
        if a is not None:
            x, y = a.centre
            for k in range(3):
                self.fx.add(Delay(k * 0.12, Shockwave(x, y, radius=self.width * 0.5, color="#c8a0ff",
                                                      duration=0.6, thickness=1)))
        st = {"blind": self._blind, "slow": self._slow, "sleep": self._sleep}.get(status or "", self._curse)
        return {k: v + 0.25 for k, v in st(a, spots, color, status, actor).items()}

    def _gale(self, a, spots, color, status, actor):
        for t, s in spots:
            self.fx.add(emitter("leaves", *s.centre, rate=60, duration=0.6, area=(s.w * 1.5, s.h),
                                speed=(30, 60), seed=self.seed()))
            self.fx.add(emitter("dust", *s.feet, burst=20, area=(s.w, 2), seed=self.seed()))
        return {id(t): 0.15 for t, _ in spots}

    def _rattle(self, a, spots, color, status, actor):
        if a is not None:
            self.fx.add(emitter("dust", *a.centre, burst=30, area=(a.w, a.h * 0.6), colors=("#e8e0d4", "#8a8178"),
                                seed=self.seed()))
        return self._slow(a, spots, color, status, actor)

    def _steal(self, a, spots, color, status, actor):
        for t, s in spots:
            x, y = s.centre
            self.fx.add(Slash(x, y, 160, length=s.w * 0.6, color="#ffd24a", width=1, duration=0.2))
            self.fx.add(emitter("sparks", x, y, burst=14, colors=("#ffffff", "#ffe08a", "#ffd24a", "#a07000"),
                                seed=self.seed()))
        return {id(t): 0.1 for t, _ in spots}

    def _throw(self, a, spots, color, status, actor):
        out = {}
        for i, (t, s) in enumerate(spots):
            def hit(bx, by, s=s, color=color):
                return [Explosion(bx, by, radius=max(5.0, s.w * 0.35), smoke=False,
                                  colors=("#ffffff", color, color, "#2a2a2a", "#101010"), seed=self.seed())]
            self.fx.add(Delay(i * 0.08, Projectile(self._from(a, s), s.centre, color, 0.4, 1.0, None, arc=12,
                                                   then=hit, seed=self.seed())))
            out[id(t)] = i * 0.08 + 0.4
        return out
