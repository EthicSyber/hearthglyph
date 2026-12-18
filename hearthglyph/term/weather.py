"""Weather and ambience over a scene, and tiles that move: rippling water, glowing lava,
flickering torches, grass in the wind.

:class:`Weather` fills the screen with rain, a storm (with lightning and thunder), snow, a
blizzard, falling leaves or petals, rising embers, ash or fog, from the particles of
:mod:`hearthglyph.term.particles`. Changing it fades one into the next, and wind leans it all
one way. It draws over the scene and gives :mod:`hearthglyph.term.post` passes for the light (a
storm's gloom and flashes, fog thickening)::

    self.weather = Weather("rain", intensity=0.8, wind=3)
    self.weather.on_event = lambda name: play("thud") if name == "thunder" else None

    def update(self, dt):
        self.weather.update(dt, self.width, self.height)

    def draw(self, s):
        ...                                  # the scene
        self.weather.draw(s)
        self.post = self.weather.passes()

    self.weather.set("snow", fade=3)        # rain eases off as snow comes in

:class:`TileAnim` gives a tile a look that changes with time and place, so a lake ripples in
waves rather than blinking all at once. :data:`TILE_ANIMS` has water, deep water, lava, a torch,
a fire, grass, a waterfall and sparkles; they draw with an engine ``Tiles`` (``look`` takes
them) or anywhere with ``anim.look(x, y, t)``.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..errors import HearthValueError
from .buffer import Surface
from .particles import Bounce, Emitter, ParticleSystem, Rect, Wind, noise, preset

#: Every kind of weather.
WEATHER = ("clear", "rain", "storm", "snow", "blizzard", "leaves", "petals", "embers", "ash", "fog")


@dataclass(frozen=True)
class _Layer:
    preset: str
    rate: float                      # a second: per column along the top, or per 100 cells over an area
    area: str = "top"                # where they're born: the top edge, all over, or the bottom
    wind: float = 0.0                # extra wind this weather brings
    changes: dict = field(default_factory=dict)


_KINDS: dict[str, list[_Layer]] = {
    "clear": [],
    "rain": [_Layer("raindrop", 1.2, "top", 2.0)],
    "storm": [_Layer("raindrop", 2.6, "top", 8.0)],
    "snow": [_Layer("snowflake", 6.0, "all", 0.5)],
    "blizzard": [_Layer("snowflake", 22.0, "all", 9.0, {"speed": (3, 6)})],
    "leaves": [_Layer("leaf", 1.2, "all", 1.0)],
    "petals": [_Layer("petal", 1.6, "all", 1.0)],
    "embers": [_Layer("ember", 1.5, "low", 0.0, {"mode": "over", "life": (3.0, 5.5), "glyphs": "•·"})],
    "ash": [_Layer("ash", 4.0, "all", 0.3)],
    "fog": [_Layer("frost_mist", 0.6, "all", 0.4, {"colors": ("#c8d0d8", "#8a96a8", "#4a5260"), "glyphs": "·˙",
                                                    "life": (2.5, 4.5), "mode": "over"})],
}


class Weather:
    """Weather over a ``width`` × ``height`` screen (given to :meth:`update` as it changes).

    :param kind: one of :data:`WEATHER`
    :param intensity: 0 to 2 (1 is a steady shower, 2 a downpour)
    :param wind: cells a second² pushing everything sideways (negative: to the left)
    :param floor: the screen row rain splashes on (the bottom by default)
    :param seed: for repeatable weather
    """

    def __init__(self, kind: str = "clear", intensity: float = 1.0, wind: float = 0.0, floor: float | None = None,
                 seed: int = 0):
        self.fx = ParticleSystem(max_particles=4000, seed=seed)
        self.rng = random.Random(seed)
        self.width, self.height = 80, 24
        self.wind = float(wind)
        self.floor = floor
        self.on_event: Callable[[str], Any] | None = None
        self._layers: list[dict] = []           # {"layer", "emitter", "level", "target", "speed"}
        self.kind = "clear"
        self.intensity = 1.0
        self.t = 0.0
        self.flash = 0.0                          # lightning: 1 at the strike, fading
        self._next_strike = 0.0
        self._thunder: list[float] = []
        self.set(kind, intensity, fade=0)

    # ---------------------------------------------------------------- choosing
    def set(self, kind: str, intensity: float | None = None, wind: float | None = None, fade: float = 2.0) -> None:
        """Change to ``kind`` over ``fade`` seconds: what's falling now eases off as it comes in."""
        if kind not in _KINDS:
            raise HearthValueError(f"no weather {kind!r}", hint=", ".join(WEATHER))
        if intensity is not None:
            if not 0 <= intensity <= 3:
                raise HearthValueError("intensity runs from 0 to 3", value=intensity)
            self.intensity = float(intensity)
        if wind is not None:
            self.wind = float(wind)
        speed = 1.0 / fade if fade > 0 else math.inf
        for lay in self._layers:                  # the old weather eases off
            lay["target"], lay["speed"] = 0.0, speed
        for layer in _KINDS[kind]:
            e = self._make(layer)
            start = 1.0 if speed == math.inf else 0.001
            self._layers.append({"layer": layer, "emitter": e, "level": start, "target": 1.0, "speed": speed})
            self.fx.add(e)
        self.kind = kind
        self._next_strike = self.t + self.rng.uniform(2.0, 6.0)
        self._fit()

    def _make(self, layer: _Layer) -> Emitter:
        changes = dict(layer.changes)
        if layer.preset == "raindrop":
            changes["wind"] = self.wind + layer.wind
            changes["floor"] = self._floor()
        e = preset(layer.preset, (0.0, 0.0), **changes)
        if layer.preset != "raindrop":
            e.behaviours = [b for b in e.behaviours if not isinstance(b, Wind)] + \
                [Wind(self.wind + layer.wind, gusts=0.6, seed=self.rng.randrange(1000))]
        return e

    def _floor(self) -> float:
        return float(self.floor) if self.floor is not None else self.height - 0.5

    def _fit(self) -> None:
        """Lay every emitter over the screen as it is now."""
        W, H = self.width, self.height
        for lay in self._layers:
            e, layer = lay["emitter"], lay["layer"]
            if layer.area == "top":
                e.shape = Rect(W + abs(self.wind + layer.wind) * 3, 0)
                e.move(W / 2 - (self.wind + layer.wind) * 1.5, -1)
                fall = (self._floor() + 2) / (26.0 * e.aspect)          # rows fall slower than columns
                e.life = (fall * 0.9, fall * 1.15)
            elif layer.area == "low":
                e.shape = Rect(W, H / 3)
                e.move(W / 2, H * 5 / 6)
            else:
                e.shape = Rect(W + 6, H + 2)
                e.move(W / 2, H / 2)
            per = W if layer.area == "top" else W * H / 100
            e.rate = max(0.001, layer.rate * per * self.intensity * lay["level"])
            for b in e.behaviours:
                if isinstance(b, Wind):
                    b.wx = self.wind + layer.wind
                elif isinstance(b, Bounce):
                    b.floor = self._floor()

    # ---------------------------------------------------------------- time
    def update(self, dt: float, width: int | None = None, height: int | None = None) -> None:
        """Move on ``dt`` seconds over a screen of ``width`` × ``height`` cells."""
        if width is not None and height is not None and (width, height) != (self.width, self.height):
            self.width, self.height = width, height
        self.t += dt
        keep = []
        for lay in self._layers:
            step = lay["speed"] * dt
            lay["level"] = min(lay["target"], lay["level"] + step) if lay["level"] < lay["target"] \
                else max(lay["target"], lay["level"] - step)
            if lay["target"] == 0 and lay["level"] <= 0:
                lay["emitter"].stop()                 # its last particles live out their lives
                continue
            keep.append(lay)
        self._layers = keep
        self._fit()
        self.fx.update(dt)
        self.flash = max(0.0, self.flash - dt * 4)
        if self.kind == "storm" and self.t >= self._next_strike:
            self.flash = 1.0
            self._event("lightning")
            self._thunder.append(self.t + self.rng.uniform(0.3, 1.2))
            self._next_strike = self.t + self.rng.uniform(4.0, 10.0) / max(0.5, self.intensity)
        for when in [w for w in self._thunder if w <= self.t]:
            self._thunder.remove(when)
            self._event("thunder")

    def _event(self, name: str) -> None:
        if self.on_event is not None:
            self.on_event(name)

    # ---------------------------------------------------------------- drawing
    def draw(self, s: Surface, origin: tuple[float, float] = (0, 0)) -> None:
        """Draw the weather over ``s``."""
        self.fx.draw(s, origin=origin)

    def passes(self) -> list:
        """:mod:`hearthglyph.term.post` passes for the light this weather brings."""
        from .motion import reduce_motion
        from .post import Fade, Fog, Tint
        level = {lay["layer"].preset: lay["level"] for lay in self._layers}
        out: list = []
        k = self.intensity
        if self.kind in ("rain", "storm"):
            out.append(Tint("#6a7a98", (0.25 if self.kind == "rain" else 0.5) * min(1.0, k)
                            * max(level.get("raindrop", 0), 0)))
        if self.kind in ("fog", "blizzard"):
            out.append(Fog("#c8d0d8" if self.kind == "fog" else "#e8f0ff",
                           (0.45 if self.kind == "fog" else 0.3) * min(1.5, k)
                           * max(level.get("frost_mist", level.get("snowflake", 0)), 0), seed=3))
        if self.flash > 0 and not reduce_motion():
            out.append(Fade(self.flash * 0.7, "#f0f4ff"))
        return [p for p in out if getattr(p, "amount", getattr(p, "density", 1)) > 0]

    @property
    def particles(self) -> int:
        """How many particles are falling (for a status line)."""
        return len(self.fx)


# ------------------------------------------------------------------------------ tiles
@dataclass(frozen=True)
class TileAnim:
    """A tile whose look changes with time: ``glyphs`` and ``colors`` cycle at ``speed``, offset
    across the map so neighbours aren't in step (``wave``: a slow ripple travelling across;
    ``flicker``: each tile on its own, quickly).

    ``look(x, y, t)`` gives ``(glyph, style)``; ``bg`` colours behind it, if any.
    """
    glyphs: str
    colors: Sequence[str]
    speed: float = 1.0
    wave: float = 0.35
    flicker: bool = False
    bg: str | None = None
    bold: bool = False

    def look(self, x: int, y: int, t: float) -> tuple[str, str]:
        from .motion import reduce_motion
        if reduce_motion():
            t = 0.0
        if self.flicker:
            n = noise(x * 3.1 + t * self.speed * 4, y * 2.7 - t * self.speed * 3, 11)
        else:
            n = (math.sin(t * self.speed * 2 - x * self.wave - y * self.wave * 0.6) + 1) / 2
            n = 0.7 * n + 0.3 * noise(x * 0.4 + t * 0.3, y * 0.5, 7)
        n = max(0.0, min(0.9999, n))
        ch = self.glyphs[int(n * len(self.glyphs))]
        col = _ramp(self.colors, n)
        st = ("bold " if self.bold else "") + col + (f" on {self.bg}" if self.bg else "")
        return ch, st

    def __call__(self, x: int, y: int, t: float) -> tuple[str, str]:
        return self.look(x, y, t)


def _ramp(colors: Sequence[str], k: float) -> str:
    if len(colors) == 1:
        return colors[0]
    from .color import Color
    pos = k * (len(colors) - 1)
    i = min(int(pos), len(colors) - 2)
    f = pos - i
    a, b = Color.parse(colors[i]).rgb(), Color.parse(colors[i + 1]).rgb()
    return "#" + "".join(f"{round(p + (q - p) * f):02x}" for p, q in zip(a, b))


#: Ready-made animated tiles.
TILE_ANIMS: dict[str, TileAnim] = {
    "water": TileAnim("~≈~ ", ("#3a78b0", "#5a9ad0", "#8ac8f0"), speed=1.2, bg="#1a3a6a"),
    "deep_water": TileAnim("≈~  ", ("#2a5890", "#3a78b0"), speed=0.7, bg="#10264a"),
    "lava": TileAnim("≈~°~", ("#a02000", "#e04a1a", "#ff8c42", "#ffcf5a"), speed=0.8, wave=0.5, bg="#5a1000"),
    "torch": TileAnim("i¡i!", ("#e04a1a", "#ff8c42", "#ffcf5a", "#fff0b0"), speed=2.5, flicker=True, bold=True),
    "fire": TileAnim("^▲^'", ("#a02000", "#ff8c42", "#ffcf5a"), speed=2.0, flicker=True, bold=True),
    "grass": TileAnim("\"'\",", ("#3a6a2a", "#5a8a3a", "#7aaa4a"), speed=0.6, wave=0.25),
    "waterfall": TileAnim("│┆║┊", ("#5a9ad0", "#8ac8f0", "#e0f4ff"), speed=3.0, wave=1.4, bg="#2a5890"),
    "sparkle": TileAnim("·✦·*", ("#5a5a7a", "#c8c8ff", "#ffffff"), speed=0.9, flicker=True),
}


__all__ = ["Weather", "WEATHER", "TileAnim", "TILE_ANIMS"]
