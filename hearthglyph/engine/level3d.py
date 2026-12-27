"""3D levels kept in a file: blocks, rooms, ramps, stairs, doors, lifts, things and lamps, as plain
data that builds into a :class:`~hearthglyph.engine.world3d.World3D`::

    from hearthglyph.engine.level3d import Level3D, LevelWalk3D, load_level3d

    level = load_level3d("lantern-keep")            # the sample, or the path of a file of yours
    world = level.build()
    App(LevelWalk3D(level)).run()                   # walk it: find the key and the way out

    mine = Level3D("My first room")
    mine.add("room", low=(-5, 0, -5), high=(5, 4, 5), surface="brickwork")
    mine.add("hole", low=(-1, 0.4, 4), high=(1, 3, 6))
    mine.add("prop", at=(2, 0.4, 0), prop="barrel")
    mine.save("room.json")

Each item is a dict with a ``kind`` from :data:`KINDS`, which lists what else it may say and what
it means if it doesn't. ``hearthglyph worldedit`` edits these files, and ``hearthglyph world
FILE.json`` plays one.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term import Key, Mouse, Scene, Surface, key_hints
from ..term.chroma import mix
from ..term.color import Color
from ..term.mode7 import Texture
from ..term.pixels import PixelCanvas, pixel_mode, pixel_modes
from . import sector, surfaces
from .math3d import Vec3, _vec
from .props3d import PROPS, Prop
from .render3d import PointLight, Renderer3D
from .settings import Controls, GameOptions, SettingsScene
from .sky3d import SKIES
from .world3d import WAYS, Block, Mark3D, Mover3D, World3D, Zone3D, block, door3d, lift3d, ramp, stairs
from ..term.words import translated

HERE = Path(__file__).parent / "levels3d"
LEVELS = ("lantern-keep", "bone-cellar")
"""The levels that come with hearthglyph, for :func:`load_level3d`."""

#: What blocks can be faced with: a name → what makes the texture.
SURFACES: dict[str, Callable[[], Texture]] = {
    "stonework": surfaces.stonework, "brickwork": lambda: sector.brickwork(size=2.4), "cobbles": surfaces.cobbles,
    "flagstones": sector.flagstones, "planks": sector.planks, "grass": lambda: sector.grass(size=4), "rock": surfaces.rock,
    "earth": lambda: surfaces.rock("#6a5a48", 3), "plaster": surfaces.plaster, "timbered": surfaces.timbered,
    "roof_tiles": surfaces.roof_tiles, "bark": surfaces.bark, "leaves": surfaces.leaves, "iron": surfaces.iron,
    "window": surfaces.window, "panelled": surfaces.panelled,
    "water": lambda: sector.grass(("#2a5a8a", "#2e6290", "#26527e", "#4a7aa8"), 3, 9)}

FOE_NAMES = ("skeleton", "golem", "wisp")
WEAPON_NAMES = ("sword", "crossbow", "staff")
SUPPLIES = {"health": 25, "bolts": 12, "embers": 6}
"""What there is to pick up, and how much of it there is unless the level says."""
ARMOURY = "armoury.json"
"""The file beside a level with its own weapons and enemies: an :class:`~hearthglyph.engine.armoury3d.Armoury3D`."""
BOX = {"low": None, "high": None, "name": ""}
#: Every kind of item: what it may say, and what each is when it doesn't (None: it has to).
KINDS: dict[str, dict[str, Any]] = {
    "block": {**BOX, "surface": "stonework", "color": "", "solid": True},
    "room": {**BOX, "surface": "stonework", "color": "", "floor": "flagstones", "ceiling": "planks", "thick": 0.4},
    "ramp": {**BOX, "up": "north", "surface": "flagstones", "color": ""},
    "stairs": {**BOX, "up": "north", "steps": 6, "surface": "stonework", "color": ""},
    "hole": {**BOX},
    "door": {**BOX, "opens": "up", "surface": "planks", "color": "", "speed": 3.0, "wait": 3.0, "key": "", "auto": False},
    "lift": {**BOX, "rise": 3.0, "surface": "iron", "color": "", "speed": 2.0, "wait": 2.0},
    "water": {**BOX, "color": ""},
    "exit": {**BOX},
    "note": {**BOX, "text": ""},
    "prop": {"at": None, "prop": "barrel", "turn": 0.0, "scale": 1.0, "name": ""},
    "lamp": {"at": None, "reach": 7.0, "strength": 1.0, "name": ""},
    "key": {"at": None, "name": "gold"},
    "foe": {"at": None, "foe": "skeleton", "turn": 0.0, "name": "", "carries": ""},
    "weapon": {"at": None, "weapon": "crossbow", "amount": 0},
    "supply": {"at": None, "supply": "health", "amount": 0},
}
#: The kinds that fill a box between two corners; the rest stand at a point.
BOXES = tuple(k for k, v in KINDS.items() if "low" in v)
#: What some values can be.
CHOICES: dict[str, tuple[str, ...]] = {
    "surface": tuple(SURFACES), "floor": tuple(SURFACES), "ceiling": ("none", *SURFACES),
    "up": ("north", "south", "east", "west"), "opens": tuple(WAYS), "prop": tuple(n for n in PROPS if n not in ("tree", "key")),
    "foe": FOE_NAMES, "weapon": WEAPON_NAMES, "supply": tuple(SUPPLIES)}
#: How each sky lights a level: the light's direction, how bright the shade is, and the haze.
SKY_LIGHT: dict[str, tuple[tuple[float, float, float], float, str]] = {
    "day": ((-1.2, 1.4, 1), 0.42, "#a8c0d8"), "overcast": ((0, 1, 0.2), 0.6, "#a0a4a8"), "dusk": ((-1, 0.5, -0.6), 0.34, "#c08070"),
    "night": ((0.8, 0.9, -1), 0.16, "#141c38"), "none": ((-0.4, 1, 0.6), 0.22, "#08080c")}


@lru_cache(maxsize=256)
def skin(surface: str, color: str = "") -> Texture:
    """The texture for a surface's name, tinted towards ``color`` if there is one."""
    try:
        t = SURFACES[surface]()
    except KeyError:
        raise HearthValueError(f"no surface called {surface!r}", hint=", ".join(SURFACES)) from None
    if not color:
        return t
    letters: dict[str, str] = {}
    rows = []
    for row in t.grid:
        rows.append("".join("." if c is None else letters.setdefault(c, chr(0x100 + len(letters))) for c in row))
    return Texture(rows, {ch: mix(c, color, 0.5) for c, ch in letters.items()}, scale=t.scale)


def own_file(name: str) -> bool:
    """Is it an OBJ file's name, in the same folder or one inside it?"""
    return name.lower().endswith(".obj") and not (name.startswith("/") or ".." in name.split("/") or "\\" in name or ":" in name)


def check_item(item: Mapping[str, Any]) -> dict[str, Any]:
    """An item with everything it says checked, its corners the right way round and its defaults
    left out (:class:`HearthValueError` says what's wrong)."""
    kind = item.get("kind")
    if kind not in KINDS:
        raise HearthValueError(f"no kind of thing called {kind!r}", hint=", ".join(KINDS))
    spec = KINDS[kind]
    out: dict[str, Any] = {"kind": kind}
    for k, v in item.items():
        if k == "kind":
            continue
        if k not in spec:
            raise HearthValueError(f"a {kind} doesn't have a {k!r}", hint=", ".join(spec))
        want = spec[k]
        if k in ("low", "high", "at"):
            v = [round(n, 4) + 0.0 for n in _vec(v, f"{kind}'s {k}")]
        elif k == "color":
            if v:
                Color.parse(v)
        elif k in CHOICES:
            if k == "prop" and isinstance(v, str) and v.lower().endswith(".obj"):
                if not own_file(v):
                    raise HearthValueError("a level's models are in its own folder, or one inside it", hint=v)
            elif k in ("foe", "weapon"):                          # one of its own, perhaps: Level3D.build knows
                if not isinstance(v, str) or not v.strip():
                    raise HearthValueError(f"a {kind}'s {k} is a name, not {v!r}")
            elif v not in CHOICES[k]:
                raise HearthValueError(f"a {kind}'s {k} can't be {v!r}", hint=", ".join(CHOICES[k]))
        elif isinstance(want, bool):
            if not isinstance(v, bool):
                raise HearthValueError(f"a {kind}'s {k} is true or false, not {v!r}")
        elif isinstance(want, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise HearthValueError(f"a {kind}'s {k} is a number, not {v!r}")
            if v <= 0 and k in ("speed", "steps", "scale", "reach", "thick") or v < 0 and k in ("wait", "strength", "amount") or v == 0 and k == "rise":
                raise HearthValueError(f"a {kind}'s {k} can't be {v:g}")
            v = int(v) if isinstance(want, int) else round(float(v), 4)
        elif not isinstance(v, str):
            raise HearthValueError(f"a {kind}'s {k} is text, not {v!r}")
        if v != want:
            out[k] = v
    for k, want in spec.items():
        if want is None and k not in out:
            raise HearthValueError(f"a {kind} needs its {k}")
    if "low" in out:
        a, b = out["low"], out["high"]
        out["low"], out["high"] = [min(p) for p in zip(a, b)], [max(p) for p in zip(a, b)]
        if any(q - p < 0.01 for p, q in zip(out["low"], out["high"])):
            raise HearthValueError(f"a {kind} needs a size in every direction")
        if kind == "room" and any(q - p <= 2 * out.get("thick", 0.4) for p, q in zip(out["low"], out["high"])):
            raise HearthValueError("a room needs to be bigger than its walls are thick")
    return out


def value(item: Mapping[str, Any], name: str) -> Any:
    """What an item says for ``name``, or what it is by default."""
    return item.get(name, KINDS[item["kind"]].get(name))


class Level3D:
    """A level as data.

    :param sky: one of :data:`~hearthglyph.engine.sky3d.SKIES`, or ``"none"`` for indoors
    :param start: where you begin: ``x``, ``y``, ``z`` and the compass direction you face
    :param intro: what's said at the start
    :param light: how bright the shade is, 0 to 1 (None: as the sky says)
    :param fog: how far you can see
    :param items: dicts, each a kind from :data:`KINDS`
    """

    def __init__(self, name: str = "A new level", sky: str = "day", start: Sequence[float] = (0, 0, 0, 0), intro: str = "",
                 light: float | None = None, fog: float = 60.0, items: Iterable[Mapping[str, Any]] = ()):
        self.name, self.sky, self.intro, self.light, self.fog = name, sky, intro, light, fog
        self.start = tuple(start)
        self.items: list[dict[str, Any]] = [dict(i) for i in items]
        self.folder = Path(".")
        """Where its own models are found: the folder its file is in, once there is one."""
        self._armoury: Any = None
        self.check()

    def check(self) -> None:
        """Check it all (:class:`HearthValueError` if something's wrong), tidying as it goes."""
        if self.sky != "none" and self.sky not in SKIES:
            raise HearthValueError(f"no sky called {self.sky!r}", hint=", ".join((*SKIES, "none")))
        if len(self.start) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in self.start):
            raise HearthValueError("the start needs x, y, z and a direction")
        if self.light is not None and not 0 <= self.light <= 1 or not self.fog > 0:
            raise HearthValueError("light goes from 0 to 1, and fog is a distance")
        self.items = [check_item(i) for i in self.items]

    def __repr__(self) -> str:
        return f"<Level3D {self.name}: {len(self.items)} items>"

    def add(self, kind: str, **says: Any) -> dict[str, Any]:
        """Add an item, checked; returns it."""
        item = check_item({"kind": kind, **says})
        self._known(item)
        self.items.append(item)
        return item

    def copy(self) -> "Level3D":
        """Another just like it."""
        out = Level3D.from_data(json.loads(json.dumps(self.to_data())))
        out.folder, out._armoury = self.folder, self._armoury
        return out

    @property
    def armoury(self) -> Any:
        """The weapons and enemies it can use (an :class:`~hearthglyph.engine.armoury3d.Armoury3D`):
        hearthglyph's, and those in :data:`ARMOURY` in its folder, read again if that has changed.
        Set it to use others."""
        if self._armoury is not None:
            return self._armoury
        from .armoury3d import armoury_beside
        return armoury_beside(self.folder)

    @armoury.setter
    def armoury(self, new: Any) -> None:
        self._armoury = new

    def _known(self, item: Mapping[str, Any]) -> None:
        kind = item["kind"]
        if kind not in ("foe", "weapon") or value(item, kind) in CHOICES[kind]:
            return
        there = self.armoury.kinds if kind == "foe" else {n: w for n, w in self.armoury.arms.items() if w.model}
        if value(item, kind) not in there:
            raise HearthValueError(f"there's no {'enemy' if kind == 'foe' else 'weapon to pick up'} called {value(item, kind)!r}",
                                   hint=f"{', '.join(there)}; add your own to {ARMOURY} beside the level")

    def prop(self, name: str) -> Prop:
        """A prop by name, or one of the level's own model files (``"cart.obj"``), read again if
        it has changed."""
        if name in PROPS:
            return PROPS[name]()
        path = self.folder / name
        try:
            stamp = path.stat().st_mtime_ns
        except OSError as e:
            raise StorageError(f"couldn't find the model {name}", cause=e, path=str(path)) from e
        return _own(str(path), stamp)

    # ---------------------------------------------------------------- building
    def build(self, tile: float = 4.0) -> World3D:
        """The world it describes. Holes and doorways are cut from every block and room they
        touch. Each block's ``data["item"]`` is the number of the item it came from."""
        w = World3D(sky=None if self.sky == "none" else SKIES[self.sky], tile=tile)
        cuts = [(Vec3(*i["low"]), Vec3(*i["high"])) for i in self.items if i["kind"] in ("hole", "door")]
        for n, item in enumerate(self.items):
            kind = item["kind"]
            self._known(item)
            data = {"item": n}

            def boxes(low: Sequence[float], high: Sequence[float], surface: str, into: Sequence[float] | None = None, **more: Any) -> None:
                t = skin(surface, item.get("color", ""))
                for lo, hi in carve(Vec3(*low), Vec3(*high), cuts):
                    made = block(lo, hi, t.grid[0][0] or "#808080", t, name=value(item, "name") or kind, data=dict(data), **more)
                    made.inward = Vec3(*into) if into else None
                    w.add(made)
            if kind == "block":
                boxes(item["low"], item["high"], value(item, "surface"), solid=value(item, "solid"))
            elif kind == "room":
                (x0, y0, z0), (x1, y1, z1), k = item["low"], item["high"], value(item, "thick")
                wall = value(item, "surface")
                top = y1 if value(item, "ceiling") == "none" else y1 - k
                boxes((x0, y0, z0), (x1, y0 + k, z1), value(item, "floor"), (0, 1, 0))
                if top != y1:
                    boxes((x0, top, z0), (x1, y1, z1), value(item, "ceiling"), (0, -1, 0))
                boxes((x0, y0 + k, z0), (x1, top, z0 + k), wall, (0, 0, 1))
                boxes((x0, y0 + k, z1 - k), (x1, top, z1), wall, (0, 0, -1))
                boxes((x0, y0 + k, z0 + k), (x0 + k, top, z1 - k), wall, (1, 0, 0))
                boxes((x1 - k, y0 + k, z0 + k), (x1, top, z1 - k), wall, (-1, 0, 0))
            elif kind in ("ramp", "stairs", "door", "lift"):
                t = skin(value(item, "surface"), item.get("color", ""))
                c = t.grid[0][0] or "#808080"
                more: dict[str, Any] = {"name": value(item, "name") or kind, "data": dict(data)}
                if kind == "ramp":
                    w.add(ramp(item["low"], item["high"], value(item, "up"), c, t, **more))
                elif kind == "stairs":
                    w.add(stairs(item["low"], item["high"], value(item, "up"), value(item, "steps"), c, t, **more))
                else:
                    lo, hi = Vec3(*item["low"]) + (0.01, 0, 0.01), Vec3(*item["high"]) - (0.01, 0, 0.01)
                    if kind == "door":
                        m = door3d(lo, hi - (0, 0.01, 0), value(item, "opens"), c, t, value(item, "speed"), value(item, "wait") or None,
                                   value(item, "name"), value(item, "key") or None, value(item, "auto"))
                    else:
                        m = lift3d(lo, hi, value(item, "rise"), c, t, value(item, "speed"), value(item, "wait") or None, value(item, "name"))
                    m.block.data.update(data)
                    w.add(m)
            elif kind == "water":
                t = skin("water", item.get("color", ""))
                w.add(Block(block(item["low"], item["high"], "#2a5a8a", t).mesh, solid=False, name=value(item, "name") or "water", data=data))
            elif kind in ("exit", "note"):
                zone = Zone3D(kind, Vec3(*item["low"]), Vec3(*item["high"]), {"text": item.get("text", ""), "name": value(item, "name"), **data})
                w.zones.append(zone)
                if kind == "exit":
                    mid = zone.low.lerp(zone.high, 0.5)
                    w.place(PROPS["beacon"](), (mid.x, zone.low.y + 0.02, mid.z), solid=False)
            elif kind == "prop":
                was = len(w.blocks)
                w.place(self.prop(value(item, "prop")), item["at"], value(item, "turn"), value(item, "scale"), name=value(item, "name"))
                for b in w.blocks[was:]:
                    b.data.update(data)
            elif kind == "lamp":
                w.lamps.append(PointLight(Vec3(*item["at"]), value(item, "reach"), value(item, "strength")))
            elif kind == "key":
                w.drop("key", PROPS["key"](), item["at"], key=value(item, "name"), **data)
            elif kind == "foe":
                w.marks.append(Mark3D("foe", value(item, "foe"), Vec3(*item["at"]), value(item, "turn"), {"name": value(item, "name"), "carries": value(item, "carries"), **data}))
            elif kind in ("weapon", "supply"):
                from .shoot3d import pickup_model                  # which plays these levels
                w.drop(value(item, kind), pickup_model(kind, value(item, kind), self.armoury.arms if kind == "weapon" else None), item["at"], gives=value(item, kind),
                       amount=value(item, "amount"), **data)
        return w

    def renderer(self) -> Renderer3D:
        """A renderer lit and fogged as the level says."""
        way, shade, haze = SKY_LIGHT[self.sky]
        return Renderer3D(way, shade if self.light is None else self.light, fog=haze, fog_start=self.fog * 0.25, fog_end=self.fog,
                          skip_hidden=True)

    @property
    def bounds(self) -> tuple[Vec3, Vec3]:
        """The corners of the box round every item and the start."""
        pts = [Vec3(*self.start[:3])]
        for i in self.items:
            pts += [Vec3(*i[k]) for k in ("low", "high", "at") if k in i]
        return Vec3(*(min(p[a] for p in pts) for a in range(3))), Vec3(*(max(p[a] for p in pts) for a in range(3)))

    # ---------------------------------------------------------------- the file
    def to_data(self) -> dict[str, Any]:
        """The level as plain data."""
        out: dict[str, Any] = {"format": 1, "name": self.name, "sky": self.sky, "start": list(self.start), "fog": self.fog}
        if self.intro:
            out["intro"] = self.intro
        if self.light is not None:
            out["light"] = self.light
        out["items"] = [dict(i) for i in self.items]
        return out

    @classmethod
    def from_data(cls, data: Any) -> "Level3D":
        """Read one from plain data (:class:`CorruptSaveError` if it isn't a level)."""
        if not isinstance(data, dict) or not isinstance(data.get("items"), list) or data.get("format") != 1:
            raise CorruptSaveError("this isn't a 3D level")
        if not all(isinstance(i, dict) for i in data["items"]):
            raise CorruptSaveError("a level's items are objects")
        try:
            return cls(str(data.get("name", "A level")), data.get("sky", "day"), data.get("start", (0, 0, 0, 0)), str(data.get("intro", "")),
                       data.get("light"), data.get("fog", 60.0), data["items"])
        except (HearthglyphException, TypeError) as e:
            raise CorruptSaveError(f"this 3D level doesn't make sense: {e}", cause=e) from e

    def save(self, path: Any) -> Path:
        """Write its file, an item to a line so it's easy to read and compare."""
        from ..term.store import atomic_write
        d = self.to_data()
        items = d.pop("items")
        head = ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in d.items())
        rows = ",\n".join("    " + json.dumps(i, ensure_ascii=False) for i in items)
        self.folder = Path(path).parent
        return atomic_write(path, "{\n" + head + ",\n  \"items\": [\n" + rows + "\n  ]\n}\n")

    @classmethod
    def load(cls, path: Any) -> "Level3D":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a level"""
        path = Path(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
        except ValueError as e:
            raise CorruptSaveError(f"{path.name} isn't a 3D level", cause=e, path=str(path)) from e
        level = cls.from_data(data)
        level.folder = path.parent
        return level


@lru_cache(maxsize=128)
def _own(path: str, stamp: int) -> Prop:
    from .kit3d import load_prop                                   # which is built on this module's surfaces
    return load_prop(path)


def load_level3d(name: Any) -> Level3D:
    """One of :data:`LEVELS` by name, or a level file by its path."""
    return Level3D.load(HERE / f"{name}.json" if isinstance(name, str) and name in LEVELS else name)


def carve(low: Vec3, high: Vec3, holes: Iterable[tuple[Vec3, Vec3]]) -> list[tuple[Vec3, Vec3]]:
    """A box with other boxes cut out of it, as the boxes left."""
    left = [(low, high)]
    for a, b in holes:
        after = []
        for lo, hi in left:
            if any(b[i] <= lo[i] + 1e-6 or a[i] >= hi[i] - 1e-6 for i in range(3)):
                after.append((lo, hi))
                continue
            lo, hi = list(lo), list(hi)                                                    # type: ignore[assignment]
            for i in (1, 0, 2):                                   # above and below first, so walls stay in long pieces
                if a[i] > lo[i] + 1e-6:
                    cut = list(hi)
                    cut[i] = a[i]
                    after.append((Vec3(*lo), Vec3(*cut)))
                    lo[i] = a[i]                                                           # type: ignore[index]
                if b[i] < hi[i] - 1e-6:
                    cut = list(lo)
                    cut[i] = b[i]
                    after.append((Vec3(*cut), Vec3(*hi)))
                    hi[i] = b[i]                                                           # type: ignore[index]
        left = after
    return left


# ------------------------------------------------------------------------------- playing one
WALK_KEYS: dict[str, dict[str, tuple[str, ...]]] = {
    "arrows": {"forward": ("up",), "back": ("down",), "turn_left": ("left",), "turn_right": ("right",), "step_left": ("a",),
               "step_right": ("d",), "look_up": ("r",), "look_down": ("f",), "level": ("c",), "jump": ("space",), "use": ("e",)},
    "wasd": {"forward": ("w",), "back": ("s",), "turn_left": ("left",), "turn_right": ("right",), "step_left": ("a",),
             "step_right": ("d",), "look_up": ("up",), "look_down": ("down",), "level": ("c",), "jump": ("space",), "use": ("e",)}}
"""The keys for walking about, in each layout."""
WALK_LABELS = {"forward": "Walk forward", "back": "Walk back", "step_left": "Step left", "step_right": "Step right", "level": "Look level",
               "use": "Open or use"}
MOUSE = {"mouse": ("Mouse", ("aim", "click", "off"), "aim",
                   "Aim: point to look about, turning as you near the edge, and click to act. Click: only clicks count."),
         "mouse_speed": ("Mouse speed", tuple(range(1, 11)), 5, "How fast the view turns towards the pointer."),
         "turn_speed": ("Turning keys", tuple(range(1, 11)), 5, "How fast the keys turn you.")}
"""The options for looking about, for a :class:`~hearthglyph.engine.settings.GameOptions`."""


class LevelWalk3D(Scene):
    """Walk a level: pick up keys, open doors, ride lifts, reach the way out.

    ↑↓ walk · ←→ turn · a d aside · r f look · space jumps · e opens what's ahead · c looks level ·
    m pixel mode · enter starts again once you're out · esc leaves. o changes any of these, or all
    of them to WASD. Point with the mouse to look about; a click opens what's ahead.

    :param level: a :class:`Level3D`, or a :class:`~hearthglyph.engine.dungeon.Dungeon` to walk in
        true 3D
    :param back: called to leave (the editor's playtest); otherwise the scene pops itself
    :param on_finish: ``fn(seconds)`` when the way out is reached
    :param sounds: a :class:`~hearthglyph.term.sound.Player`
    :param start: begin somewhere else: ``(x, y, z, direction)``
    :param controls: the keys (:class:`~hearthglyph.engine.settings.Controls`), if you've your own
    :param options: the same for :data:`MOUSE` (:class:`~hearthglyph.engine.settings.GameOptions`)
    """
    layouts, labels, choices, keep = WALK_KEYS, WALK_LABELS, MOUSE, "walk3d"
    mouse_moves = True
    animated = True
    key_releases = True
    key_latch = 1.0                    # without releases, walking goes on while you turn, but not for long

    def __init__(self, level: Any, back: Callable[[], None] | None = None, on_finish: Callable[[float], Any] | None = None,
                 sounds: Any = None, mode: str | None = None, start: Sequence[float] | None = None,
                 controls: Controls | None = None, options: GameOptions | None = None):
        self.controls = controls or Controls(self.keep, next(iter(self.layouts.values())), labels=self.labels, layouts=self.layouts,
                                             reserved=("o", "enter"))
        self.options = options or GameOptions(self.keep, self.choices)
        self.pointer: tuple[int, int] | None = None
        """The cell being pointed at, while the mouse is aiming."""
        self._pointed = 0.0                                       # when it last moved
        self._was: tuple[int, int] = (-9, -9)
        self._area = (0, 0)
        self.level, self.back, self.on_finish, self.sounds, self.begin = level, back, on_finish, sounds, start
        self.modes = pixel_modes()
        self.mode = mode or pixel_mode()
        if self.mode not in self.modes:
            self.modes += (self.mode,)
        self.restart()

    def restart(self) -> None:
        """From the start again."""
        lv = self.level
        if isinstance(lv, Level3D):
            self.world = lv.build()
            self.renderer = lv.renderer()
            x, y, z, facing = self.begin or lv.start
            self.you = Mover3D(self.world, (x, y, z), facing)
            self.message = lv.intro
        else:
            self.world = World3D.from_dungeon(lv)
            self.renderer = Renderer3D((-1, 2, 1.5), 0.6, fog="#06060a", fog_end=lv.fog_end, skip_hidden=True)
            self.you = Mover3D.at_start(self.world, lv)
            self.message = lv.meta.get("intro", "")
        self.world.on_change = self.changed
        self.keys: set[str] = set()
        self.t = self.time = self.after = 0.0
        self.finished = False
        self.heard: set[int] = set()                              # notes already said

    # -------------------------------------------------------------- what happens
    def changed(self, event: str, machine: Any) -> None:
        """A door or lift did something."""
        sound = {"opening": "hum" if machine.kind == "lift" else "whoosh", "closed": "thud", "locked": "bump"}.get(event)
        if sound:
            self.play(sound)

    def play(self, name: str) -> None:
        """Play a sound, if there's a player."""
        if self.sounds is not None:
            try:
                self.sounds.play(name)
            except Exception:                                      # sound is never worth stopping for
                pass

    def say(self, text: str) -> None:
        """A line for the player."""
        self.message = text = translated(text)
        if getattr(self, "app", None) is not None:
            self.app.toast(text, "info", 3.0)

    def finish(self) -> None:
        """Out: the clock stops and ``on_finish`` hears it."""
        if not self.finished:
            self.finished = True
            self.say(f"You found the way out in {self.time:.1f} s!")
            self.play("fanfare")
            if self.on_finish is not None:
                self.on_finish(self.time)

    def leave(self) -> None:
        """Back to the editor, or off the screen."""
        if self.back is not None:
            self.back()
        elif self.app is not None:
            if len(self.app.stack) > 1:
                self.app.pop(self)
            else:
                self.app.quit()

    # -------------------------------------------------------------- input
    def handle(self, ev) -> bool:
        if isinstance(ev, Mouse):
            return self.mouse(ev)
        if not isinstance(ev, Key):
            return False
        k = str(ev)
        action = self.controls.action_for(k) if k != "escape" else None
        if action is not None:
            self.act(action)
        elif k == "o":
            self.click("", (0, 0))                                 # let go of the mouse button
            self.app.push(SettingsScene(controls=self.controls, options=self.options, title="Controls and options"))
        elif k == "m":
            self.mode = self.modes[(self.modes.index(self.mode) + 1) % len(self.modes)]
        elif k == "enter" and self.finished and self.back is None:
            self.restart()
        elif k in ("escape", "q", "f5"):
            self.leave()
        else:
            return False
        return True

    def act(self, action: str) -> None:
        """Do what a key says. (Walking and turning go on while theirs are held: see :meth:`steer`.)"""
        if action == "jump":
            if self.you.jump():
                self.play("jump")
        elif action == "use":
            said = self.world.use(self.you, self.keys)
            if said == "shut":
                self.say("It won't open from here.")
            elif said and said.startswith("locked"):
                self.say(said.capitalize() + ".")
        elif action == "level":
            self.you.pitch = 0.0
        elif action in ("turn_left", "turn_right"):              # the keys take over from the mouse
            self.pointer = None

    def mouse(self, ev: Mouse) -> bool:
        """The mouse: pointing looks about, and a click does something."""
        how, (W, H) = self.options["mouse"], self._area
        inside = 0 <= ev.x < W and 1 <= ev.y <= H
        if how == "off" or not (inside or ev.action == "release"):
            return False
        if how == "aim" and ev.action in ("move", "drag", "press"):
            if self.pointer is not None or abs(ev.x - self._was[0]) + abs(ev.y - self._was[1]) > 2 and self._was[0] >= 0 or ev.action == "press":
                self.pointer, self._pointed = (ev.x, ev.y), self.t
            self._was = (ev.x, ev.y)
        if ev.action == "press" and ev.button in ("left", "right"):
            self.click(ev.button, (ev.x, ev.y))
        elif ev.action == "release":
            self.click("", (ev.x, ev.y))
        return True

    def click(self, button: str, at: tuple[int, int]) -> None:
        """A button went down (``""``: it came up)."""
        if button:
            self.act("use")

    def through(self, x: int, y: int) -> Vec3 | None:
        """The way through a cell of the picture (None: it isn't in it)."""
        W, H = self._area
        if not (0 <= x < W and 1 <= y <= H):
            return None
        cam = self.you.camera
        right, up, ahead = cam.axes()
        k = math.tan(math.radians(cam.fov) / 2)
        return (ahead + right * (k * ((x + 0.5) * 2 / W - 1)) + up * (k * (1 - (y - 0.5) * 2 / H) * H * 2 / W)).normalized()

    def held(self, less: str, more: str) -> int:
        """-1, 0 or 1 from two actions' keys; with both held, the one pressed last wins."""
        held = self.app.held
        a, b = (min((held.held_for(k) for k in self.controls.keys(n) if held.is_held(k)), default=None) for n in (less, more))
        return 0 if a is None and b is None or a == b else 1 if a is None or b is not None and b < a else -1

    def steer(self, dt: float) -> None:
        """Turn, look and walk, by the keys that are held and where the mouse points."""
        you = self.you
        turning = self.held("turn_left", "turn_right")
        if turning:                                               # a tap may already be over: turn gently till it repeats
            sure = any(self.app.held.settled(k) for a in ("turn_left", "turn_right") for k in self.controls.keys(a) if self.app.held.is_held(k))
            you.turn(turning * 22 * self.options["turn_speed"] * (1.0 if sure else 0.3) * dt)
        you.look(self.held("look_down", "look_up") * 60 * dt)
        if self.pointer is not None and self.options["mouse"] == "aim":
            W, H = max(1, self._area[0]), max(1, self._area[1])
            x, y = (self.pointer[0] + 0.5) * 2 / W - 1, 1 - (self.pointer[1] - 0.5) * 2 / H
            fast = self.options["mouse_speed"] / 5
            if self.t - self._pointed < 3:                         # it may have left the window: don't spin for ever
                for v, rest, most, go in ((x, 0.14, 250, you.turn), (y, 0.4, 85, you.look)):
                    over = max(0.0, abs(v) - rest) / (1 - rest)
                    go(math.copysign(over ** 1.25 * most * fast * dt, v))
            if abs(y) < 0.4 and not self.held("look_down", "look_up"):
                you.look(max(-20 * dt, min(20 * dt, -you.pitch)))   # and the view comes level again
        ahead, aside = self.held("back", "forward"), self.held("step_left", "step_right")
        if ahead or aside:
            k = 0.75 if ahead and aside else 1.0
            you.walk(ahead * 5.0 * k * dt, aside * 4.0 * k * dt)

    def key(self, *actions: str) -> str:
        """The keys for some actions, to show."""
        arrows = {"up": "↑", "down": "↓", "left": "←", "right": "→", "space": "space"}
        keys = [next(iter(self.controls.keys(a)), "–") for a in actions]
        return "".join(arrows.get(k, k) for k in keys)

    def update(self, dt: float) -> None:
        dt = min(dt, 0.1)
        self.t += dt
        you = self.you
        if not self.finished:
            self.time += dt
            self.steer(dt)
        self.world.update(dt, [you])
        you.update(dt)
        self.take()
        for i, z in enumerate(self.world.zones):
            if z.holds(you.middle):
                if z.name == "exit":
                    self.finish()
                elif i not in self.heard and z.data.get("text"):
                    self.heard.add(i)
                    self.say(z.data["text"])
        if self.finished and self.back is not None:
            self.after += dt
            if self.after > 2.5:
                self.leave()

    def take(self) -> None:
        """Pick up what you've walked into."""
        for p in self.world.take(self.you):
            name = p.data.get("key")
            if name:
                self.keys.add(name)
                self.say(f"You pick up the {name} key.")
                self.play("coin")

    # -------------------------------------------------------------- drawing
    def draw(self, s: Surface) -> None:
        W, H = s.width, max(1, s.height - 2)
        c = PixelCanvas.for_cells(W, H, self.mode, fill=self.renderer.fog or "#000000")
        self.world.draw(self.renderer, c, self.you.camera, t=self.t)
        self._area = W, H
        mx, my = self.sight(c)
        for dx, dy in ((-2, 0), (2, 0), (0, -1), (0, 1)):
            c.set(mx + dx, my + dy, "#f0e0c0")
        c.draw(s, 0, 1)
        self.draw_top(s)
        key_hints(s, s.height - 1, [(self.key("forward", "back"), "walk"), (self.key("turn_left", "turn_right"), "turn"), ("o", "options"),
                                    (self.key("step_left", "step_right"), "aside"), (self.key("look_up", "look_down"), "look"),
                                    (self.key("jump"), "jump"), (self.key("use"), "open"), ("esc", "leave")]
                  if not self.finished or self.back else [("enter", "again"), ("esc", "leave")], 1)

    def sight(self, c: PixelCanvas) -> tuple[int, int]:
        """Where the crosshair goes: at the pointer while the mouse is aiming, or the middle."""
        W, H = self._area
        if self.pointer is None or self.options["mouse"] != "aim" or not W or not H:
            return c.width // 2, c.height // 2
        return int((self.pointer[0] + 0.5) * c.width / W), int((self.pointer[1] - 0.5) * c.height / H)

    def draw_top(self, s: Surface) -> None:
        """The level, your keys, the last thing said and the clock."""
        W = s.width
        s.text(0, 0, " " * W, "on #10141c")
        s.text(1, 0, f" {self.level.name} ", "bold #10141c on #e0b060")
        x = len(self.level.name) + 5
        if self.keys:
            s.text(x, 0, "⚷ " + ", ".join(sorted(self.keys)), "#ffd27a on #10141c")
            x += 4 + len(", ".join(self.keys))
        s.text(x, 0, self.message[:max(0, W - x - 8)], "#c8d0e0 on #10141c")
        clock = f"{self.time:.0f} s "
        s.text(max(0, W - len(clock)), 0, clock, "#8a98b0 on #10141c")


__all__ = ["Level3D", "LevelWalk3D", "load_level3d", "check_item", "value", "skin", "carve", "KINDS", "BOXES", "CHOICES", "SURFACES",
           "SKY_LIGHT", "LEVELS", "WALK_KEYS", "MOUSE", "ARMOURY", "own_file"]
