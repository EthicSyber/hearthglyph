"""Light in the realm: which tiles and things give off light, how bright each kind of place is,
and what the party can see by it.

Dungeons marked ``dark`` start black. Kindle lights the tiles around her (further with the
lantern), braziers and campfires throw warm, flickering light, lava and ember vents glow red,
and so does anything with a ``light`` of its own (a prop or a person in a map file can have one:
``"light": {"radius": 4, "color": "#ffcc66"}``). The party sees what's lit *and* in its line
of sight, so a lit room can be seen from across a dark hall. Outdoors it's daylight, and fires
only warm the tiles near them.

Flames, lava and Kindle herself shine whatever the light around them (:data:`EMISSIVE`).
"""
from __future__ import annotations

from typing import Any

from ..term.light import Light, LightMap
from .geometry import Vec

#: What each tile gives off: ``(radius, colour, intensity, flicker, pulse)``.
TILE_LIGHTS: dict[str, tuple[float, str, float, float, float]] = {
    "brazier": (5.5, "#ffb050", 1.15, 0.45, 0.0),
    "campfire": (6.5, "#ff9a48", 1.2, 0.5, 0.0),
    "lava": (2.6, "#ff5a1a", 0.75, 0.0, 0.35),
    "ember_vent": (2.2, "#ff7a2a", 0.6, 0.0, 0.6),
    "sealed": (2.0, "#ff6a2a", 0.5, 0.0, 0.5),
    "stairs_up": (1.6, "#ffcf5a", 0.35, 0.0, 0.0),
}

#: Colours that shine whatever the light: flames, lava, glowing seams, Kindle's fire.
EMISSIVE = frozenset({
    "#fff0b0", "#ffcf5a", "#ff8c42", "#e04a1a", "#d8501c",     # flames (and Kindle's)
    "#a02000", "#e04a10", "#ffc040",                           # lava
    "#ffb000", "#ff6a2a", "#c03a1a",                           # ember vents, sealed doors
})

KINDLE_LIGHT = "#ffd29a"
SIGHT = 16                                                     # how far the party can see lit tiles
DARK_AMBIENT = 0.0
DAY_AMBIENT = 1.0
DAY_GLOW = 0.3                                                 # how strong lights are in daylight


def ambient(area) -> float:
    """How much light there is in ``area`` before any source: none in a dark place, daylight
    everywhere else."""
    return DARK_AMBIENT if getattr(area, "dark", False) else DAY_AMBIENT


def tile_lights(area) -> list[Light]:
    """A light for every tile that gives one off (worked out once per area)."""
    cached = getattr(area, "_tile_lights", None)
    if cached is not None:
        return cached
    m = area.map
    out = []
    for y in range(m.height):
        for x in range(m.width):
            spec = TILE_LIGHTS.get(m.tiles[y * m.width + x])
            if spec:
                r, col, k, flick, pulse = spec
                out.append(Light(x, y, r, col, k, flicker=flick, pulse=pulse, seed=x * 31 + y * 17))
    try:
        area._tile_lights = out
    except AttributeError:
        pass
    return out


def thing_lights(area) -> list[Light]:
    """Lights carried by things in the area (``entity.data["light"]``)."""
    out = []
    for e in area.entities:
        spec = e.data.get("light") if isinstance(getattr(e, "data", None), dict) else None
        if not spec:
            continue
        if not isinstance(spec, dict):
            spec = {}
        out.append(Light(e.pos.x, e.pos.y, float(spec.get("radius", 4)), str(spec.get("color", "#ffd8a8")),
                         float(spec.get("intensity", 1.0)), flicker=float(spec.get("flicker", 0.3)),
                         seed=e.pos.x * 7 + e.pos.y))
    return out


def kindle_light(pos: Vec, radius: int) -> Light:
    """The light Kindle gives off: a warm flame that flickers a little."""
    return Light(pos.x, pos.y, radius + 0.75, KINDLE_LIGHT, 1.1, flicker=0.2, falloff="soft", seed=1)


class AreaLight:
    """The light in one area, kept between frames: ``update`` it as time passes and the party
    moves, then ask what can be seen, or :meth:`shade` a canvas."""

    def __init__(self, area):
        self.area = area
        m = area.map
        self.map = LightMap(m.width, m.height, ambient(area))
        self.opaque = lambda x, y: not m.transparent(x, y)

    def update(self, t: float, player: Vec | None, radius: int) -> None:
        a = self.area
        self.map.clear(ambient(a))
        key = id(a.map)
        lights = tile_lights(a) + thing_lights(a)
        if not a.dark:                                  # by day a fire only warms what's near it, steadily
            lights = [Light(lt.x, lt.y, lt.radius * 0.7, lt.color, lt.intensity * DAY_GLOW, 0.0, 0.0,
                            lt.speed, lt.cone, lt.falloff, lt.seed) for lt in lights]
        for light in lights:
            self.map.add(light, t, self.opaque, key)
        if player is not None and a.dark:
            self.map.add(kindle_light(player, radius), t, self.opaque, (key, "kindle"))
        elif player is not None:
            self.map.add(Light(player.x, player.y, 2.5, KINDLE_LIGHT, 0.35, seed=1), t)

    def visible(self, player: Vec, radius: int) -> set:
        """What the party sees in a dark area: everything Kindle's own light reaches, and
        anything lit that's in their line of sight."""
        m = self.area.map
        own = m.fov(player.x, player.y, radius)
        sight = m.fov(player.x, player.y, SIGHT)
        lm = self.map
        lit = {p for p in sight if lm.level(p.x, p.y) >= 0.14}
        return own | lit

    def shade(self, canvas, cell: int, cam: Vec, visible: set | None = None) -> None:
        """Light a canvas drawn by :func:`~hearthglyph.realm.mapart.render` with ``cam`` at its
        top-left pixel. In a dark area only the tiles in view are lit (remembered ones keep
        their faded look)."""
        only: Any = None
        if visible is not None:
            vis = {(p.x, p.y) for p in visible}
            only = lambda x, y: (x, y) in vis           # noqa: E731
        self.map.shade(canvas, cell, -cam.x, -cam.y, only=only, emissive=EMISSIVE)


__all__ = ["TILE_LIGHTS", "EMISSIVE", "AreaLight", "ambient", "tile_lights", "thing_lights", "kindle_light", "SIGHT"]
