"""Stages for fighting games: a sky, layers that scroll at their own speed, and a floor.

A :class:`Stage` is data: a sky (colours from top to the horizon), a floor (colours and a
pattern), and :class:`Layer` s drawn back to front. Each layer has a ``depth``: 1 moves with the
fighters, 0 stays still, and the numbers between scroll slower the further away they are
(parallax). Kinds of layer:

- ``sun``: a disc (a sun or a moon) at ``x``, ``y`` above the floor, ``size`` its radius;
- ``stars``: ``count`` points scattered over the sky, twinkling;
- ``hills``: a line of hills ``size`` tall (``seed`` picks their shape);
- ``band``: a strip across the whole stage from ``y`` up, ``size`` tall (water, a wall, a fence),
  plain or with a ``style``: ``waves``, ``planks``, ``paper`` or ``bricks``;
- ``prop``: a picture from :data:`PROPS` (a lantern, a gate, a tree, a house, a boat, a banner)
  at ``x``, ``y``, ``size`` times its size, again every ``gap`` pixels if ``gap`` is set.

Positions and sizes are in the stage's pixels, the fighters' pixels: the floor is ``y = 0``, and
a fighter stands about 60 tall. Stages save as JSON (:meth:`Stage.save`, :meth:`Stage.load`);
:data:`STAGES` holds the built-in ones, and ``hearthglyph stageedit`` edits them.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Mapping

from ..errors import CorruptSaveError, HearthValueError, StorageError

KINDS = ("sun", "stars", "hills", "band", "prop")
BAND_STYLES = ("plain", "waves", "planks", "paper", "bricks")
FLOORS = ("boards", "tiles", "stone", "grass", "none")


# ----------------------------------------------------------------------------- props
def _grid(w: int, h: int) -> list[list[str]]:
    return [["."] * w for _ in range(h)]


def _rows(g: list[list[str]]) -> list[str]:
    return ["".join(r) for r in g]


def _lantern() -> list[str]:
    return ["...k...", "...k...", ".rrrrr.", "rryyyrr", "ryyyyyr", "ryyyyyr", "ryyyyyr", "rryyyrr", ".rrrrr.",
            "...k...", "..kkk.."]


def _gate() -> list[str]:
    w, h = 36, 30
    g = _grid(w, h)
    for x in range(w):
        g[0][x] = "k"
        g[1][x] = "r" if 0 < x < w - 1 else "k"
        g[2][x] = "r" if 1 < x < w - 2 else "."
    for x in range(3, w - 3):
        g[7][x] = "r"
        g[8][x] = "s"
    for y in range(3, h):
        for x in (6, 7, 8, w - 9, w - 8, w - 7):
            g[y][x] = "r" if x not in (8, w - 7) else "s"
    for x in range(w // 2 - 1, w // 2 + 1):
        for y in (3, 4, 5, 6):
            g[y][x] = "k"
    for x in (5, 6, 7, 8, 9, w - 10, w - 9, w - 8, w - 7, w - 6):
        g[h - 1][x] = "k"
    return _rows(g)


def _tree() -> list[str]:
    w, h = 17, 26
    g = _grid(w, h)
    for y in range(h - 5, h):
        for x in (7, 8, 9):
            g[y][x] = "b"
    for tier, (top, bottom) in enumerate(((0, 8), (5, 14), (10, 21))):
        for y in range(top, bottom):
            half = 1 + (y - top) * (3 + tier) // max(1, bottom - top) + tier
            for x in range(8 - half, 9 + half):
                if 0 <= x < w:
                    g[y][x] = "g" if x >= 8 else "h"
    return _rows(g)


def _house() -> list[str]:
    w, h = 28, 22
    g = _grid(w, h)
    for y in range(9):                                  # the roof
        half = 4 + y * 10 // 8
        for x in range(w // 2 - half, w // 2 + half):
            if 0 <= x < w:
                g[y][x] = "k" if y == 8 or x in (w // 2 - half, w // 2 + half - 1) else "t"
    for y in range(9, h):
        for x in range(3, w - 3):
            g[y][x] = "c"
    for y in range(12, 17):                             # a lit window, a door
        for x in range(6, 11):
            g[y][x] = "y" if y not in (14,) and x != 8 else "b"
    for y in range(13, h):
        for x in range(16, 22):
            g[y][x] = "b"
    return _rows(g)


def _boat() -> list[str]:
    w, h = 32, 26
    g = _grid(w, h)
    for y in range(0, 18):                              # the mast and a sail
        g[y][15] = "b"
        for x in range(16, 16 + max(0, 13 - abs(y - 9) * 13 // 10)):
            if 1 < y < 17:
                g[y][x] = "c"
    for y in range(18, h):
        for x in range(1 + (y - 18), w - 1 - (y - 18)):
            g[y][x] = "b" if y > 18 else "k"
    return _rows(g)


def _banner() -> list[str]:
    w, h = 9, 40
    g = _grid(w, h)
    for y in range(h):
        g[y][1] = "b"
    for y in range(2, 22):
        for x in range(2, w - 1):
            g[y][x] = "r" if not (y in (6, 7) or (9 < y < 18 and x == 5)) else "y"
    for x in range(2, w - 1, 2):
        g[22][x] = "r"
    g[0][0] = g[0][2] = "y"
    return _rows(g)


#: Pictures a ``prop`` layer can show: rows of palette letters and their colours.
PROPS: dict[str, tuple[list[str], dict[str, str]]] = {
    "lantern": (_lantern(), {"k": "#2a1a10", "r": "#c03a2a", "y": "#f0b050"}),
    "gate": (_gate(), {"k": "#1a1010", "r": "#c0402a", "s": "#80281a"}),
    "tree": (_tree(), {"b": "#4a3020", "g": "#2a5a3a", "h": "#1e4430"}),
    "house": (_house(), {"k": "#2a1a14", "t": "#5a3a2a", "c": "#8a7a64", "y": "#f0c060", "b": "#3a2a20"}),
    "boat": (_boat(), {"b": "#4a3020", "c": "#d8d0b8", "k": "#2a1a10"}),
    "banner": (_banner(), {"b": "#3a2a20", "r": "#8a2030", "y": "#e0c050"}),
}


# ----------------------------------------------------------------------------- layers
@dataclass
class Layer:
    """One layer of a stage (see the module's notes for the kinds and what each field means
    to them)."""
    kind: str
    depth: float = 0.5
    color: str = "#2a1428"
    x: float = 160.0
    y: float = 0.0
    size: float = 20.0
    seed: int = 0
    count: int = 60
    prop: str = "lantern"
    gap: float = 0.0
    style: str = "plain"

    def __post_init__(self):
        if self.kind not in KINDS:
            raise HearthValueError(f"a layer is one of {', '.join(KINDS)}, not {self.kind!r}", value=self.kind)
        if self.kind == "prop" and self.prop not in PROPS:
            raise HearthValueError(f"there's no prop {self.prop!r}", hint=f"try one of {', '.join(PROPS)}",
                                   value=self.prop)
        if self.style not in BAND_STYLES:
            raise HearthValueError(f"a band's style is one of {', '.join(BAND_STYLES)}", value=self.style)
        if not 0 <= self.depth <= 2:
            raise HearthValueError("a layer's depth is from 0 (still) to 2", value=self.depth)
        if self.size <= 0 or self.gap < 0 or self.count < 0:
            raise HearthValueError("a layer's size is above 0, and its gap and count 0 or more")

    def to_data(self) -> dict:
        """Only what this kind uses (and differs from the defaults)."""
        out: dict[str, Any] = {"kind": self.kind}
        default = Layer(self.kind)
        for name in USES[self.kind]:
            if getattr(self, name) != getattr(default, name) or name in ("depth", "color"):
                out[name] = getattr(self, name)
        return out

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> "Layer":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})


#: The fields each kind of layer uses (what the stage editor offers).
USES = {"sun": ("depth", "color", "x", "y", "size"),
        "stars": ("depth", "color", "count", "seed"),
        "hills": ("depth", "color", "size", "seed"),
        "band": ("depth", "color", "y", "size", "style"),
        "prop": ("depth", "prop", "x", "y", "size", "gap")}


def _hill(x: float, tall: float, seed: int) -> float:
    a, b, c = (seed * 1.7) % 6.28, (seed * 2.9) % 6.28, (seed * 0.7) % 6.28
    return tall * (0.55 + 0.25 * math.sin(x * 0.031 + a) + 0.15 * math.sin(x * 0.083 + 1.7 + b)
                   + 0.08 * math.sin(x * 0.19 + 0.4 + c))


def _shade(colour: str, by: float) -> str:
    from ..term.chroma import darken, lighten
    return lighten(colour, by) if by > 0 else darken(colour, -by)


# ----------------------------------------------------------------------------- stages
@dataclass
class Stage:
    """A fighting stage: sky, layers and floor, ``width`` pixels across.

    :param sky: colours from the top of the sky to the horizon
    :param floor: the floor's colour; ``edge`` its front edge; ``lines`` its pattern's lines
    :param pattern: one of :data:`FLOORS`
    """
    name: str = "Dusk Road"
    width: float = 320.0
    sky: tuple[str, ...] = ("#140c28", "#3a1a48", "#8a3448", "#e07850")
    floor: str = "#3a2a24"
    edge: str = "#6a5048"
    lines: str = "#2a1c18"
    pattern: str = "boards"
    layers: list[Layer] = field(default_factory=list)

    def __post_init__(self):
        self.sky = tuple(self.sky)
        if not self.sky:
            raise HearthValueError("a stage needs at least one sky colour")
        if self.pattern not in FLOORS:
            raise HearthValueError(f"a floor's pattern is one of {', '.join(FLOORS)}", value=self.pattern)
        if self.width < 120:
            raise HearthValueError("a stage is at least 120 pixels wide", value=self.width)

    # ------------------------------------------------------------------- drawing
    def draw(self, c, ox: float, k: float, floor: int, t: float = 0.0, sky: tuple[str, ...] | None = None) -> None:
        """Draw the stage on canvas ``c``: the view's left edge at stage x ``ox``, ``k`` canvas
        pixels a stage pixel across, the floor's top on canvas row ``floor``, ``t`` seconds in
        (stars twinkle, water moves). ``sky`` swaps the sky's colours (a flash)."""
        for y, col in enumerate(_gradient(sky or self.sky, floor + 1)):
            c.line(0, y, c.width - 1, y, col)
        for layer in self.layers:
            _draw_layer(c, layer, ox, k, floor, t, self.width)
        self.draw_floor(c, ox, k, floor)

    def draw_floor(self, c, ox: float, k: float, floor: int) -> None:
        c.rect(0, floor + 1, c.width, c.height - floor, self.floor, fill=True)
        depth = c.height - floor
        if self.pattern == "boards":
            for i in range(-1, int(c.width / k / 20) + 3):
                x = int((i * 20 - ox % 20) * k)
                c.line(x, floor + 1, x - 6, c.height - 1, self.lines)
        elif self.pattern == "tiles":
            for i in range(-1, int(c.width / k / 24) + 3):
                x = int((i * 24 - ox % 24) * k)
                c.line(x, floor + 1, x - 10, c.height - 1, self.lines)
            c.line(0, floor + 1 + depth // 2, c.width - 1, floor + 1 + depth // 2, self.lines)
        elif self.pattern == "stone":
            for row in range(0, depth, 3):
                shift = 9 if row // 3 % 2 else 0
                for i in range(-1, int(c.width / k / 18) + 3):
                    x = int((i * 18 + shift - ox % 18) * k)
                    c.line(x, floor + 1 + row, x, floor + row + 3, self.lines)
                c.line(0, floor + 1 + row, c.width - 1, floor + 1 + row, self.lines)
        elif self.pattern == "grass":
            for i in range(-1, int(c.width / k / 5) + 3):
                x = int((i * 5 - ox % 5) * k)
                c.line(x, floor + 1, x + 1, floor + 1 + (i * 7) % 3, self.lines)
        c.line(0, floor + 1, c.width - 1, floor + 1, self.edge)

    # ----------------------------------------------------------------------- files
    def to_data(self) -> dict:
        return {"name": self.name, "width": self.width, "sky": list(self.sky), "floor": self.floor,
                "edge": self.edge, "lines": self.lines, "pattern": self.pattern,
                "layers": [layer.to_data() for layer in self.layers]}

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> "Stage":
        """:raises CorruptSaveError: it isn't a stage"""
        try:
            names = {f.name for f in fields(cls)} - {"layers"}
            kw = {k: v for k, v in data.items() if k in names}
            return cls(**kw, layers=[Layer.from_data(layer) for layer in data.get("layers", [])])
        except (TypeError, ValueError, AttributeError, HearthValueError) as e:
            raise CorruptSaveError(f"not a stage: {e}", cause=e) from e

    def copy(self) -> "Stage":
        return Stage.from_data(self.to_data())

    def save(self, path: Any) -> Path:
        """Write it as JSON, safely.

        :raises StorageError: it can't be written
        """
        from ..term.store import atomic_write
        return atomic_write(path, json.dumps(self.to_data(), indent=1, ensure_ascii=False) + "\n")

    @classmethod
    def load(cls, path: Any) -> "Stage":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a stage"""
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't a stage", cause=e, path=str(path)) from e
        return cls.from_data(data)


_GRADIENTS: dict = {}


def _gradient(stops: tuple[str, ...], n: int) -> list[str]:
    key = (stops, n)
    if key not in _GRADIENTS:
        from ..term.chroma import gradient
        _GRADIENTS[key] = gradient(list(stops) * (2 if len(stops) == 1 else 1), max(2, n))
        if len(_GRADIENTS) > 64:
            _GRADIENTS.pop(next(iter(_GRADIENTS)))
    return _GRADIENTS[key]


def _draw_layer(c, layer: Layer, ox: float, k: float, floor: int, t: float, width: float) -> None:
    d = layer.depth
    aspect = c.aspect

    def sx(x: float) -> float:
        return (x - ox * d) * k

    def sy(y: float) -> float:
        return floor - y * k / aspect
    if layer.kind == "sun":
        c.circle(sx(layer.x), sy(layer.y), max(1.0, layer.size * k), layer.color, fill=True)
    elif layer.kind == "stars":
        state = layer.seed * 2654435761 % 4294967296 or 1
        for i in range(layer.count):
            state = state * 1103515245 + 12345 & 0x7FFFFFFF
            wx = state % 1000 / 1000 * (width + c.width / k)
            state = state * 1103515245 + 12345 & 0x7FFFFFFF
            wy = state % 1000 / 1000
            x = int(sx(wx)) % max(1, c.width)
            y = int(wy * floor * 0.7)
            if (math.sin(t * 2.3 + i * 1.7) > -0.6) or i % 3:
                c.set(x, y, layer.color if i % 4 else _shade(layer.color, -0.25))
    elif layer.kind == "hills":
        for x in range(c.width):
            h = _hill(ox * d + x / k, layer.size, layer.seed)
            c.line(x, int(sy(h)), x, floor, layer.color)
    elif layer.kind == "band":
        top, bottom = int(sy(layer.y + layer.size)), int(sy(layer.y))
        c.rect(0, top, c.width, max(1, bottom - top + 1), layer.color, fill=True)
        line = _shade(layer.color, 0.08 if layer.style != "paper" else -0.25)
        if layer.style == "waves":
            for y in range(top + 1, bottom, 2):
                for x in range(c.width):
                    wx = ox * d + x / k
                    if math.sin(wx * 0.4 + y * 1.3 + t * 2.0) > 0.75:
                        c.set(x, y, line)
        elif layer.style == "planks":
            for i in range(-1, int(c.width / k / 14) + 3):
                x = int(sx(i * 14 + (ox * d) // 14 * 14))
                c.line(x, top, x, bottom, _shade(layer.color, -0.1))
            c.line(0, top, c.width - 1, top, line)
        elif layer.style in ("paper", "bricks"):
            step_x, step_y = (12, 8) if layer.style == "paper" else (10, 5)
            rows = max(1, int((bottom - top) / max(1, step_y * k / aspect)))
            for r in range(rows + 1):
                y = int(top + r * step_y * k / aspect)
                c.line(0, y, c.width - 1, y, line)
                shift = step_x / 2 if layer.style == "bricks" and r % 2 else 0
                for i in range(-1, int(c.width / k / step_x) + 3):
                    x = int(sx(i * step_x + shift + (ox * d) // step_x * step_x))
                    c.line(x, y, x, int(y + step_y * k / aspect), line)
    elif layer.kind == "prop":
        rows, palette = PROPS[layer.prop]
        w, h = len(rows[0]) * layer.size / 20, len(rows) * layer.size / 20
        span = c.width / k + w + 1
        xs = [layer.x]
        if layer.gap > 0:
            first = layer.x - math.ceil((layer.x - ox * d + w) / layer.gap) * layer.gap
            xs = [first + i * layer.gap for i in range(int(span / layer.gap) + 3)]
        for x in xs:
            left, right = sx(x - w / 2), sx(x + w / 2)
            if right < 0 or left > c.width:
                continue
            top, bottom = sy(layer.y + h), sy(layer.y)
            c.blit_scaled(int(left), int(top) + 1, rows, palette, max(1, int(right - left)),
                          max(1, int(bottom - top)))


def _stage(name: str, sky, floor, edge, lines, pattern, *layers: Layer) -> Stage:
    return Stage(name, 320.0, tuple(sky), floor, edge, lines, pattern, list(layers))


#: The built-in stages, by key.
STAGES: dict[str, Stage] = {
    "dusk": _stage("Dusk Road", ("#140c28", "#3a1a48", "#8a3448", "#e07850"), "#3a2a24", "#6a5048", "#2a1c18",
                   "boards",
                   Layer("sun", 0.1, "#f0a050", x=190, y=55, size=10),
                   Layer("hills", 0.25, "#4a2440", size=34),
                   Layer("hills", 0.55, "#2a1428", size=22, seed=3)),
    "shrine": _stage("Lantern Shrine", ("#0c1428", "#2a2a50", "#5a3a5a", "#a05a50"), "#5a5450", "#8a8478",
                     "#3a3634", "stone",
                     Layer("stars", 0.05, "#e8e0c0", count=50, seed=4),
                     Layer("hills", 0.2, "#2a2440", size=40, seed=7),
                     Layer("prop", 0.45, prop="tree", x=60, y=6, size=34, gap=130),
                     Layer("prop", 0.6, prop="gate", x=180, y=0, size=44),
                     Layer("band", 0.9, "#3a3030", y=0, size=8, style="bricks"),
                     Layer("prop", 0.95, prop="lantern", x=40, y=44, size=26, gap=70)),
    "harbour": _stage("Night Harbour", ("#04060e", "#0c1428", "#1a2a48", "#2a3a5a"), "#4a3a2a", "#7a6448",
                      "#2a2018", "boards",
                      Layer("stars", 0.05, "#f0f0e0", count=90, seed=2),
                      Layer("sun", 0.08, "#e8e4d0", x=70, y=62, size=7),
                      Layer("hills", 0.15, "#101a2a", size=24, seed=5),
                      Layer("band", 0.3, "#1a3048", y=0, size=20, style="waves"),
                      Layer("prop", 0.4, prop="boat", x=100, y=12, size=30, gap=170),
                      Layer("prop", 0.9, prop="lantern", x=20, y=48, size=24, gap=110)),
    "peak": _stage("Snow Peak", ("#5a7aa8", "#8aa8c8", "#c0d4e4", "#e4ecf0"), "#c8ccd0", "#f0f4f8", "#9aa0a8",
                   "stone",
                   Layer("sun", 0.08, "#fff4d0", x=250, y=70, size=8),
                   Layer("hills", 0.18, "#9aaac0", size=52, seed=11),
                   Layer("hills", 0.4, "#e8eef4", size=30, seed=2),
                   Layer("prop", 0.6, prop="tree", x=30, y=4, size=30, gap=55),
                   Layer("prop", 0.85, prop="banner", x=150, y=0, size=24, gap=160)),
    "village": _stage("Ember Village", ("#2a4a7a", "#5a7aa0", "#a0b4c4", "#e0d0a8"), "#4a6a2a", "#6a8a3a",
                      "#3a5a20", "grass",
                      Layer("hills", 0.2, "#5a7a5a", size=30, seed=9),
                      Layer("prop", 0.45, prop="tree", x=20, y=2, size=26, gap=90),
                      Layer("prop", 0.6, prop="house", x=70, y=0, size=36, gap=140),
                      Layer("band", 0.85, "#6a4a2a", y=0, size=10, style="planks"),
                      Layer("prop", 0.9, prop="banner", x=110, y=0, size=22, gap=200)),
}


def stage(name_or_path: "str | Path | Stage | None") -> Stage:
    """A built-in stage by key (:data:`STAGES`), a stage file, or the stage given (a copy).

    :raises HearthValueError: no such stage, and no such file
    """
    if isinstance(name_or_path, Stage):
        return name_or_path.copy()
    if name_or_path is None:
        return STAGES["dusk"].copy()
    if str(name_or_path) in STAGES:
        return STAGES[str(name_or_path)].copy()
    path = Path(name_or_path)
    if path.suffix == ".json" or path.exists():
        return Stage.load(path)
    raise HearthValueError(f"there's no stage {name_or_path!r}", hint=f"try one of {', '.join(STAGES)}, "
                           "or a stage file", value=str(name_or_path))


__all__ = ["BAND_STYLES", "FLOORS", "KINDS", "Layer", "PROPS", "STAGES", "Stage", "USES", "stage"]
