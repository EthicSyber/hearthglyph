"""Ability effects as data: what a spell or a blow looks like, as a timeline you can save, load
and edit, played between a caster and a target.

An :class:`AbilityFX` is phases in order (usually wind-up, cast, travel, impact, linger), each
lasting a while and holding cues that fire as it starts (or ``after`` a moment):

* ``{"particles": "flame", "at": "caster", "changes": {"width": 3}}``: a ready-made particle
  (:data:`~hearthglyph.term.particles.PRESETS`) at the caster, the target, the projectile or
  between them; ``"keep": true`` lets it outlive its phase. ``changes`` can change any emitter
  setting, give it a ``"shape"`` (``{"Ring": {"radius": 3}}``) and ``"behaviours"`` (in place
  of the preset's) or ``"add_behaviours"`` (on top), such as ``{"Attract": {"target":
  "caster", "strength": 30}}``
* ``{"projectile": {"glyph": "●", "color": "#ffcf5a", "speed": 30, "arc": 2}}``: something flying
  from caster to target (the phase lasts as long as the flight)
* ``{"beam": {"colors": ["#ffffff", "#5aa8ff"], "glyph": null}}``: a line from caster to target
* ``{"shake": 0.4}``, ``{"hitstop": 0.06}``, ``{"flash": {"who": "screen", "color": "#ffffff",
  "seconds": 0.1}}``, ``{"tint": {"who": "target", "color": "#6ab8ff", "seconds": 1.2}}`` (a
  longer wash: frozen, burning), ``{"sound": "zap"}`` (one of :data:`~hearthglyph.term.sound.SOUNDS`, played by the cast's
  ``sounds`` player) and ``{"event": "hit"}`` (your game's
  callback, for the damage)

A :class:`Cast` plays one::

    fx = ParticleSystem()
    cast = Cast(ELEMENT_FX["fire"]["bolt"], caster=hero, target=wolf, particles=fx,
                shake=self.shake, flash=self.flash, hitstop=self.hitstop, on_event=self.cue)
    cast.update(dt); fx.update(dt)          # each step
    fx.draw(s, origin); cast.draw(s, origin) # each frame

Casters and targets are points ``(x, y)``, anything with ``x`` and ``y``, or functions giving a
point, in the same cells as the particles. :func:`element_fx` makes the ready-made ones: nine
elements (fire, ice, lightning, earth, wind, water, light, shadow, poison) in five kinds (a
``bolt`` that flies, a ``beam``, a ``burst`` on the target, a melee ``strike``, an ``aura`` on
the caster), all in :data:`ELEMENT_FX`. With reduced motion on there's no shake, hit-stop or
screen flash; everything else plays.
"""
from __future__ import annotations

import copy
import json
import math
import random
from pathlib import Path
from typing import Any, Callable, Sequence

from ..errors import CorruptSaveError, HearthValueError, StorageError
from .color import Color, Style
from .motion import Flash, HitStop, Shake, reduce_motion
from .particles import PRESETS, Emitter, ParticleSystem, _target, changes_from_data

__all__ = ["AbilityFX", "Phase", "Cast", "ELEMENTS", "KINDS", "ELEMENT_FX", "element_fx", "CUE_KINDS", "PLACES"]

#: What a cue can be.
CUE_KINDS = ("particles", "projectile", "beam", "shake", "hitstop", "flash", "tint", "sound", "event")
#: Where a particle cue can be: at the caster, the target, the flying projectile, or anywhere on
#: the line between caster and target.
PLACES = ("caster", "target", "projectile", "between")


class Phase:
    """One part of an ability: ``name``, ``seconds`` it lasts, and its ``cues`` (dicts)."""

    def __init__(self, name: str, seconds: float = 0.3, cues: Sequence[dict] = ()):
        if seconds < 0:
            raise HearthValueError(f"a phase can't last {seconds} seconds", value=seconds)
        self.name, self.seconds = name, float(seconds)
        self.cues = [dict(c) for c in cues]
        for c in self.cues:
            _check_cue(c)

    def to_data(self) -> dict:
        return {"name": self.name, "seconds": self.seconds, "cues": copy.deepcopy(self.cues)}


def _check_cue(c: dict) -> None:
    kinds = [k for k in CUE_KINDS if k in c]
    if len(kinds) != 1:
        raise HearthValueError(f"a cue is one of {', '.join(CUE_KINDS)}, not {sorted(c)}", value=c)
    if "particles" in c:
        name = c["particles"]
        if name not in PRESETS:
            raise HearthValueError(f"no particles called {name!r}", hint=", ".join(PRESETS), value=c)
        if c.get("at", "caster") not in PLACES:
            raise HearthValueError(f"particles go at {', '.join(PLACES)}, not {c.get('at')!r}", value=c)
    for key in ("flash", "tint"):
        if key in c and c[key].get("who", "target") not in ("caster", "target", "screen"):
            raise HearthValueError(f"a {key} is on the caster, the target or the screen", value=c)


class AbilityFX:
    """What an ability looks like: a ``name``, an ``element`` (for grouping) and its
    :class:`Phase` s in order."""

    def __init__(self, name: str, phases: Sequence[Phase], element: str = ""):
        if not phases:
            raise HearthValueError("an ability effect needs at least one phase")
        self.name, self.element, self.phases = name, element, list(phases)

    @property
    def seconds(self) -> float:
        """How long the phases last (a flight takes as long as it takes)."""
        return sum(p.seconds for p in self.phases)

    def phase(self, name: str) -> Phase:
        for p in self.phases:
            if p.name == name:
                return p
        raise HearthValueError(f"{self.name} has no phase {name!r}", hint=", ".join(p.name for p in self.phases))

    def to_data(self) -> dict:
        return {"name": self.name, "element": self.element, "phases": [p.to_data() for p in self.phases]}

    @classmethod
    def from_data(cls, data: dict) -> "AbilityFX":
        """:raises CorruptSaveError: it isn't an ability effect"""
        try:
            return cls(str(data["name"]), [Phase(str(p["name"]), float(p.get("seconds", 0.3)), p.get("cues", ()))
                                           for p in data["phases"]], str(data.get("element", "")))
        except (KeyError, TypeError, ValueError, HearthValueError) as e:
            raise CorruptSaveError(f"not an ability effect: {e}", cause=e) from e

    def save(self, path: Any) -> Path:
        from .store import atomic_write
        try:
            return atomic_write(path, json.dumps(self.to_data(), indent=2, ensure_ascii=False) + "\n")
        except OSError as e:
            raise StorageError(f"couldn't save {Path(path).name}", cause=e, path=str(path)) from e

    @classmethod
    def load(cls, path: Any) -> "AbilityFX":
        path = Path(path)
        try:
            return cls.from_data(json.loads(path.read_text(encoding="utf-8")))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't JSON", cause=e, path=str(path)) from e

    def copy(self) -> "AbilityFX":
        return AbilityFX.from_data(self.to_data())

    def recolor(self, colors: Sequence[str], tint: str | None = None) -> "AbilityFX":
        """A copy in other colours: ``colors`` bright to dark (as in :data:`ELEMENTS`) for every
        particle, projectile and beam and the caster's flash, and ``tint`` (``colors[2]`` if not
        given) for tints and the coloured half of a target's flash. White flashes stay white."""
        cols = [str(c) for c in colors]
        if len(cols) < 4:
            raise HearthValueError("recolor needs four colours, bright to dark", value=cols)
        tint = tint or cols[2]
        out = self.copy()
        for ph in out.phases:
            for c in ph.cues:
                if isinstance(c.get("changes"), dict) and "colors" in c["changes"]:
                    c["changes"]["colors"] = list(cols)
                if isinstance(c.get("projectile"), dict):
                    c["projectile"]["color"] = cols[1]
                if isinstance(c.get("beam"), dict):
                    n = len(c["beam"].get("colors") or cols[:3])
                    c["beam"]["colors"] = (cols[2:] if n == 2 else cols[:3])[:n]
                if isinstance(c.get("tint"), dict):
                    c["tint"]["color"] = tint
                f = c.get("flash")
                if isinstance(f, dict):
                    if f.get("who") == "caster":
                        f["color"] = cols[1]
                    elif str(f.get("color", "")).lower() != "#ffffff":
                        f["color"] = cols[0]
                    if "alt" in f:
                        f["alt"] = tint
        return out


# ------------------------------------------------------------------------------ playing
class Cast:
    """One ability effect playing out between ``caster`` and ``target``.

    :param particles: the :class:`~hearthglyph.term.particles.ParticleSystem` its particles go into
    :param shake: a :class:`~hearthglyph.term.motion.Shake` for ``shake`` cues (its own if not)
    :param flash: a :class:`~hearthglyph.term.motion.Flash`; ``flash`` and ``tint`` cues light the
        caster or target objects themselves as keys (and ``"screen"``)
    :param hitstop: a :class:`~hearthglyph.term.motion.HitStop` for ``hitstop`` cues
    :param on_event: ``fn(name, cast)`` for ``event`` and ``sound`` cues (sounds as ``"sound:zap"``)
    :param sounds: a :class:`~hearthglyph.term.sound.Player` that plays the ``sound`` cues by name
    :param speed: how fast it plays (2: twice as fast)
    """

    def __init__(self, fx: AbilityFX, caster: Any, target: Any = None, particles: ParticleSystem | None = None,
                 shake: Shake | None = None, flash: Flash | None = None, hitstop: HitStop | None = None,
                 on_event: Callable[[str, "Cast"], Any] | None = None, speed: float = 1.0, seed: int = 0,
                 sounds: Any = None):
        if speed <= 0:
            raise HearthValueError("speed must be more than 0", value=speed)
        self.fx, self.caster, self.target = fx, caster, target if target is not None else caster
        self.particles = particles if particles is not None else ParticleSystem(seed=seed)
        self.shake = shake if shake is not None else Shake()
        self.flash = flash if flash is not None else Flash()
        self.hitstop = hitstop if hitstop is not None else HitStop()
        self.on_event, self.speed, self.sounds = on_event, float(speed), sounds
        self.rng = random.Random(seed)
        self.index = -1
        self.t = 0.0
        self.length = 0.0
        self.events: list[str] = []
        self.emitters: list[tuple[Emitter, str, bool]] = []     # (emitter, where, keep past the phase)
        self.projectile: dict | None = None
        self.beam: dict | None = None
        self.pending: list[tuple[float, dict]] = []
        self.finished = False
        self._next()

    # ------------------------------------------------------------------ where
    def where(self, place: str) -> tuple[float, float]:
        """The point ``"caster"``, ``"target"``, ``"projectile"`` or ``"between"`` stands for now."""
        if place == "caster":
            return _target(self.caster)
        if place == "target":
            return _target(self.target)
        if place == "projectile":
            return self.projectile_at()
        a, b = _target(self.caster), _target(self.target)
        return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2

    def projectile_at(self) -> tuple[float, float]:
        """Where the projectile is (the caster before it flies, the target after)."""
        a, b = _target(self.caster), _target(self.target)
        p = self.projectile
        if p is None:
            return b if self.index > 0 and any(
                "projectile" in c for ph in self.fx.phases[:self.index] for c in ph.cues) else a
        k = min(1.0, self.t / self.length) if self.length else 1.0
        x, y = a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k
        return x, y - p.get("arc", 0.0) * 4 * k * (1 - k)

    @property
    def phase(self) -> Phase | None:
        return self.fx.phases[self.index] if 0 <= self.index < len(self.fx.phases) else None

    @property
    def phase_name(self) -> str:
        p = self.phase
        return p.name if p else ""

    @property
    def done(self) -> bool:
        """Every phase played and its particles gone."""
        return self.finished and all(e.done for e, _, _ in self.emitters)

    # ---------------------------------------------------------------- phases
    def _next(self) -> None:
        for e, _, keep in self.emitters:
            if not keep:
                e.stop()
        self.projectile = self.beam = None
        self.pending = []
        self.index += 1
        self.t = 0.0
        ph = self.phase
        if ph is None:
            self.finished = True
            for e, _, _ in self.emitters:
                e.stop()
            return
        self.length = ph.seconds
        for c in ph.cues:
            if "projectile" in c:
                a, b = _target(self.caster), _target(self.target)
                dist = math.hypot(b[0] - a[0], (b[1] - a[1]) * 2)
                self.length = max(0.05, dist / max(1.0, float(c["projectile"].get("speed", 30))))
        for c in ph.cues:
            after = float(c.get("after", 0.0))
            if after > 0:
                self.pending.append((after, c))
            else:
                self._cue(c)

    def _cue(self, c: dict) -> None:
        calm = reduce_motion()
        if "particles" in c:
            place = c.get("at", "caster")
            x, y = self.where(place)
            dx, dy = c.get("offset", (0, 0))
            changes = changes_from_data(dict(c.get("changes", {})), self.where)
            if c["particles"] == "energy_arc" and "to" not in changes and place != "between":
                a, b = _target(self.caster), _target(self.target)
                changes["to"] = (b[0] - a[0], b[1] - a[1])
            e = self.particles.add(PRESETS[c["particles"]]((x + dx, y + dy), **changes))
            self.emitters.append((e, place, bool(c.get("keep", False))))
        elif "projectile" in c:
            self.projectile = dict(c["projectile"])
        elif "beam" in c:
            self.beam = dict(c["beam"])
        elif "shake" in c:
            if not calm:
                self.shake.add(float(c["shake"]))
        elif "hitstop" in c:
            self.hitstop.freeze(float(c["hitstop"]))
        elif "flash" in c or "tint" in c:
            kind = "flash" if "flash" in c else "tint"
            f = c[kind]
            who = f.get("who", "target")
            if who == "screen" and calm:
                return
            key = who if who == "screen" else (self.caster if who == "caster" else self.target)
            seconds = float(f.get("seconds", 0.12 if kind == "flash" else 1.0))
            self.flash.hit(key, f.get("color", "#ffffff"), seconds, f.get("alt") if kind == "flash" else None)
        elif "sound" in c:
            if self.sounds is not None:
                self.sounds.play(str(c["sound"]), float(c.get("volume", 1.0)))
            self._event("sound:" + str(c["sound"]))
        elif "event" in c:
            self._event(str(c["event"]))

    def _event(self, name: str) -> None:
        self.events.append(name)
        if self.on_event is not None:
            self.on_event(name, self)

    # ---------------------------------------------------------------- update
    def update(self, dt: float) -> None:
        """Move the effect on (call it each step, before updating the particles)."""
        if self.finished:
            return
        dt *= self.speed
        self.t += dt
        for item in list(self.pending):
            if self.t >= item[0]:
                self.pending.remove(item)
                self._cue(item[1])
        for e, place, _ in self.emitters:             # particles follow what they're on
            if place in ("caster", "target", "projectile") and e.running:
                e.move(*self.where(place))
        while not self.finished and self.t >= self.length:
            over = self.t - self.length
            for _, c in self.pending:
                self._cue(c)
            self._next()
            self.t = over if not self.finished else 0.0

    # ------------------------------------------------------------------ draw
    def draw(self, s, origin: tuple[float, float] = (0, 0)) -> None:
        """Draw the projectile and beam (the particles are the system's to draw)."""
        ox, oy = origin
        if self.beam is not None:
            self._draw_beam(s, ox, oy)
        if self.projectile is not None:
            x, y = self.projectile_at()
            p = self.projectile
            s.text(round(x - ox), round(y - oy), p.get("glyph", "●"), Style(fg=Color.parse(p.get("color", "#ffffff"))))

    def _draw_beam(self, s, ox: float, oy: float) -> None:
        b = self.beam
        (ax, ay), (bx, by) = _target(self.caster), _target(self.target)
        colors = b.get("colors") or ["#ffffff"]
        dx, dy = bx - ax, by - ay
        steps = max(1, int(max(abs(dx), abs(dy))))
        a = math.degrees(math.atan2(dy * 2, dx)) % 180
        glyph = b.get("glyph") or "─╲│╱"[int((a + 22.5) // 45) % 4]
        fade = 1.0 - min(1.0, self.t / self.length) if self.length else 1.0
        seen = set()
        for i in range(1, steps):
            k = i / steps
            cx, cy = round(ax + dx * k - ox), round(ay + dy * k - oy)
            if (cx, cy) in seen:
                continue
            seen.add((cx, cy))
            col = colors[self.rng.randrange(len(colors))] if fade > 0.15 else colors[-1]
            s.text(cx, cy, glyph, Style(fg=Color.parse(col)))


# ---------------------------------------------------------------------------- elements
#: Each element's look: its colours (bright to dark), and the particles for its wind-up, its
#: trail, its impact and what lingers.
ELEMENTS: dict[str, dict[str, Any]] = {
    "fire": {"colors": ["#fff6c8", "#ffcf5a", "#ff8c42", "#a02000"], "windup": "ember", "trail": "ember",
             "impact": ["spark", "smoke"], "linger": "flame", "tint": "#ff8c42", "glyph": "●", "sound": "whoosh"},
    "ice": {"colors": ["#ffffff", "#c8f0ff", "#6ab8ff", "#1a3a6a"], "windup": "frost_mist", "trail": "frost_mist",
            "impact": ["ice_shard", "frost_mist"], "linger": "snowflake", "tint": "#6ab8ff", "glyph": "❄",
            "sound": "chime"},
    "lightning": {"colors": ["#ffffff", "#e8f4ff", "#8ac8ff", "#3a6aff"], "windup": "energy_arc",
                  "trail": "hit_spark", "impact": ["spark", "hit_spark"], "linger": "energy_arc",
                  "tint": "#c8e8ff", "glyph": "ϟ", "sound": "zap"},
    "earth": {"colors": ["#e0c8a0", "#b0906a", "#7a6040", "#3a2a1a"], "windup": "dust", "trail": "dust",
              "impact": ["debris", "dust"], "linger": "dust", "tint": "#b0906a", "glyph": "◆", "sound": "thud"},
    "wind": {"colors": ["#ffffff", "#e0fff0", "#a8e8c8", "#5a9a7a"], "windup": "leaf", "trail": "frost_mist",
             "impact": ["dust", "leaf"], "linger": "leaf", "tint": "#c8ffe0", "glyph": "≈", "sound": "whoosh"},
    "water": {"colors": ["#e0f4ff", "#8ac8f0", "#3a78b0", "#1a3a6a"], "windup": "bubble", "trail": "splash",
              "impact": ["splash", "bubble"], "linger": "bubble", "tint": "#5a9ad0", "glyph": "◉", "sound": "splash"},
    "light": {"colors": ["#ffffff", "#fff6c8", "#ffe08a", "#c8a040"], "windup": "magic_mote", "trail": "magic_mote",
              "impact": ["shockwave", "hit_spark"], "linger": "heal_glow", "tint": "#fff6c8", "glyph": "✦",
              "sound": "chime"},
    "shadow": {"colors": ["#c8a0ff", "#7a4ac8", "#3a1a6a", "#140a24"], "windup": "smoke", "trail": "smoke",
               "impact": ["shockwave", "smoke"], "linger": "smoke", "tint": "#7a4ac8", "glyph": "◐", "sound": "hum"},
    "poison": {"colors": ["#e8ff9a", "#a8e04a", "#5a9a2a", "#1a3a0a"], "windup": "bubble", "trail": "bubble",
               "impact": ["splash", "smoke"], "linger": "bubble", "tint": "#a8e04a", "glyph": "●", "sound": "hiss"},
}
#: The kinds of ability :func:`element_fx` makes.
KINDS = ("bolt", "beam", "burst", "strike", "aura")


_WIDE = {"ember", "flame", "ash", "frost_mist", "leaf", "petal", "snowflake", "raindrop"}
_BURSTS = {"spark", "dust", "debris", "splash", "ice_shard", "shockwave", "hit_spark"}


def _p(name: str, at: str, colors: list[str], keep: bool = False, **changes: Any) -> dict:
    if name in _WIDE:                               # weather-sized ones, made the size of a person
        changes.setdefault("width", 5)
    if name not in _BURSTS:                         # what lingers doesn't hang about for long
        changes.setdefault("life", [0.4, 1.0])
    cue: dict = {"particles": name, "at": at, "changes": {"colors": colors, **changes}}
    if keep:
        cue["keep"] = True
    return cue


def element_fx(element: str, kind: str = "bolt") -> AbilityFX:
    """A ready-made ability effect: ``element`` from :data:`ELEMENTS`, ``kind`` from :data:`KINDS`.
    The result is plain data: change it, save it, load it."""
    if element not in ELEMENTS:
        raise HearthValueError(f"no element {element!r}", hint=", ".join(ELEMENTS))
    if kind not in KINDS:
        raise HearthValueError(f"no kind of ability {kind!r}", hint=", ".join(KINDS))
    el = ELEMENTS[element]
    cols, tint, sound = el["colors"], el["tint"], el["sound"]
    impact = [_p(n, "target", cols) for n in el["impact"]]
    windup = Phase("wind-up", 0.35, [_p(el["windup"], "caster", cols), {"sound": "charge"},
                                     {"flash": {"who": "caster", "color": cols[1], "seconds": 0.3}}])
    hit = [{"event": "hit"}, {"sound": sound}, {"shake": 0.35}, {"hitstop": 0.05},
           {"flash": {"who": "target", "color": "#ffffff", "seconds": 0.15, "alt": cols[2]}}]
    linger = Phase("linger", 0.8, [_p(el["linger"], "target", cols),
                                   {"tint": {"who": "target", "color": tint, "seconds": 0.8}}])
    if kind == "bolt":
        phases = [windup, Phase("cast", 0.1, [{"sound": "cast"}]),
                  Phase("travel", 0.3, [{"projectile": {"glyph": el["glyph"], "color": cols[1], "speed": 32,
                                                        "arc": 1.5}},
                                        _p(el["trail"], "projectile", cols)]),
                  Phase("impact", 0.25, impact + hit), linger]
    elif kind == "beam":
        phases = [windup, Phase("cast", 0.45, [{"beam": {"colors": cols[:3]}}, *impact, *hit,
                                               {"flash": {"who": "screen", "color": cols[0], "seconds": 0.08}}]),
                  Phase("impact", 0.2, [{"beam": {"colors": cols[2:]}}]), linger]
    elif kind == "burst":
        phases = [windup, Phase("cast", 0.15, [{"sound": "cast"}, _p("rune", "target", cols)]),
                  Phase("impact", 0.35, [_p("shockwave", "target", cols), *impact, *hit,
                                         {"shake": 0.3}, {"flash": {"who": "screen", "color": cols[0],
                                                                    "seconds": 0.1}}]), linger]
    elif kind == "strike":
        phases = [Phase("wind-up", 0.15, [{"flash": {"who": "caster", "color": cols[1], "seconds": 0.15}}]),
                  Phase("impact", 0.25, [_p("hit_spark", "target", cols), _p(el["impact"][0], "target", cols),
                                         *hit]),
                  Phase("linger", 0.4, [{"tint": {"who": "target", "color": tint, "seconds": 0.4}}])]
    else:
        phases = [Phase("wind-up", 0.3, [_p(el["windup"], "caster", cols), {"sound": "charge"}]),
                  Phase("cast", 0.2, [_p("shockwave", "caster", cols, radius=0.5, speed=[10, 12]),
                                      {"event": "buff"}, {"sound": sound}]),
                  Phase("linger", 1.6, [_p("magic_mote", "caster", cols),
                                        {"tint": {"who": "caster", "color": tint, "seconds": 1.6}}])]
    return AbilityFX(f"{element} {kind}", phases, element)


#: Every element in every kind: ``ELEMENT_FX["ice"]["beam"]`` (copy one before changing it).
ELEMENT_FX: dict[str, dict[str, AbilityFX]] = {el: {k: element_fx(el, k) for k in KINDS} for el in ELEMENTS}
