"""Models built from simple shapes: boxes, bricks, wedges, cylinders, roofs, arches and more, each
filling a box between two corners, turned if you like::

    from hearthglyph.engine.kit3d import Kit3D

    stool = Kit3D("stool")
    stool.add("cylinder", low=(-0.25, 0.4, -0.25), high=(0.25, 0.5, 0.25), surface="planks")
    for x in (-0.15, 0.15):
        for z in (-0.15, 0.15):
            stool.add("box", low=(x - 0.03, 0, z - 0.03), high=(x + 0.03, 0.4, z + 0.03), color="#6a4a2e")
    stool.save("stool.obj")

    world.place(stool.prop(), (2, 0, -3))             # or name "stool.obj" as a prop in a level

The file is an ordinary model (:mod:`hearthglyph.engine.model3d`), so ``hearthglyph models`` and
other 3D programs open it; the shapes it was made from are kept in comments, so it can be opened
again and changed. ``hearthglyph modeledit`` is the editor.
"""
from __future__ import annotations

import copy
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term.color import Color
from .level3d import SURFACES, skin
from .math3d import Mat4, Vec3, _vec
from .mesh3d import Mesh, box, cylinder, lump, sphere, torus
from .model3d import Model3D, Part, _tidy
from .props3d import Prop
from .render3d import Renderer3D
from .world3d import Block, World3D

HERE = Path(__file__).parent / "kits"
KITS = ("cottage", "table", "lantern")
"""The kits that come with hearthglyph, for :func:`load_kit`."""

LOOK = {"low": None, "high": None, "name": "", "surface": "plain", "color": "", "grain": 1.0, "turn": 0.0, "lean": 0.0, "roll": 0.0,
        "part": "body", "glow": False, "solid": True}
#: Every kind of piece: what it may say, and what each is when it doesn't (None: it has to).
PIECES: dict[str, dict[str, Any]] = {
    "box": {**LOOK},
    "brick": {**LOOK, "color": "#a0523a"},
    "wedge": {**LOOK},
    "roof": {**LOOK, "surface": "roof_tiles"},
    "pyramid": {**LOOK},
    "cylinder": {**LOOK, "sides": 12, "taper": 1.0},
    "cone": {**LOOK, "sides": 12},
    "ball": {**LOOK, "sides": 12},
    "ring": {**LOOK, "sides": 16},
    "arch": {**LOOK, "thick": 0.3},
    "rock": {**LOOK, "rough": 0.3, "seed": 0},
    "light": {"at": None, "name": "", "reach": 5.0, "strength": 1.0},
}
#: The kinds that fill a box between two corners.
SHAPES = tuple(k for k, v in PIECES.items() if "low" in v)
CHOICES: dict[str, tuple[str, ...]] = {"surface": ("plain", *SURFACES)}
PLAIN = "#b0a898"
FITTED = ("window", "panelled")
"""Surfaces that go once over each side of a box, however big it is."""
_ROUND = ("cylinder", "cone", "ball", "ring", "rock")
GAP = 0.012
"""How far a brick stops short of its box, so that the joints show."""


def check_piece(piece: Mapping[str, Any]) -> dict[str, Any]:
    """A piece with everything it says checked, its corners the right way round and its defaults
    left out (:class:`HearthValueError` says what's wrong)."""
    kind = piece.get("kind")
    if kind not in PIECES:
        raise HearthValueError(f"no shape called {kind!r}", hint=", ".join(PIECES))
    spec = PIECES[kind]
    out: dict[str, Any] = {"kind": kind}
    for k, v in piece.items():
        if k == "kind":
            continue
        if k not in spec:
            raise HearthValueError(f"a {kind} doesn't have a {k!r}", hint=", ".join(spec))
        want = spec[k]
        if k in ("low", "high", "at"):
            v = [round(n, 4) + 0.0 for n in _vec(v, f"{kind}'s {k}")]
        elif k in CHOICES:
            if v not in CHOICES[k]:
                raise HearthValueError(f"a {kind}'s {k} can't be {v!r}", hint=", ".join(CHOICES[k]))
        elif isinstance(want, bool):
            if not isinstance(v, bool):
                raise HearthValueError(f"a {kind}'s {k} is true or false, not {v!r}")
        elif isinstance(want, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise HearthValueError(f"a {kind}'s {k} is a number, not {v!r}")
            low, high = {"sides": (3, 32), "taper": (0.01, 1), "thick": (0.02, 100), "rough": (0, 0.9), "grain": (0.05, 20), "reach": (0.1, 100),
                         "strength": (0, 5)}.get(k, (-1e6, 1e6))
            if not low <= v <= high:
                raise HearthValueError(f"a {kind}'s {k} goes from {low:g} to {high:g}")
            v = int(v) if isinstance(want, int) else round(float(v) % 360 if k in ("turn", "lean", "roll") else float(v), 4)
        elif not isinstance(v, str):
            raise HearthValueError(f"a {kind}'s {k} is text, not {v!r}")
        elif k == "color" and v:
            Color.parse(v)
        elif k == "part":
            v = _tidy(v) or "body"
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
    return out


# ------------------------------------------------------------------------------- the shapes
def _arch(w: float, h: float, d: float, thick: float) -> tuple[Mesh, list[Mesh]]:
    """A round-topped opening in a block: the whole of it, and convex pieces of it to bump into."""
    r, top, n = w / 2 - min(thick, w * 0.45), h - min(thick, h * 0.45), 8
    rise = min(r, top)                                            # the curve starts this far below its top
    z = d / 2
    line = [(-r, top - rise)] + [(-r * math.cos(math.pi * i / n), top - rise + rise * math.sin(math.pi * i / n)) for i in range(1, n)] + [(r, top - rise)]
    line = [(-w / 2, 0.0), (-r, 0.0), *line, (r, 0.0), (w / 2, 0.0)] if top - rise > 1e-6 else [(-w / 2, 0.0), *line, (w / 2, 0.0)]
    v: list[Vec3] = []
    faces: list[tuple[int, ...]] = []

    def quad(*pts: Sequence[float]) -> None:
        faces.append(tuple(range(len(v), len(v) + len(pts))))
        v.extend(Vec3(*p) - (0, h / 2, 0) for p in pts)
    solids = []
    for (x0, y0), (x1, y1) in zip(line, line[1:]):
        if x1 - x0 > 1e-9:                                         # a strip from the curve up to the top
            quad((x0, y0, z), (x1, y1, z), (x1, h, z), (x0, h, z))
            quad((x1, y1, -z), (x0, y0, -z), (x0, h, -z), (x1, h, -z))
            quad((x0, h, z), (x1, h, z), (x1, h, -z), (x0, h, -z))
            solids.append(Mesh([Vec3(*p) - (0, h / 2, 0) for p in ((x0, y0, z), (x1, y1, z), (x1, h, z), (x0, h, z), (x0, y0, -z), (x1, y1, -z), (x1, h, -z), (x0, h, -z))],
                               [(0, 1, 2, 3), (5, 4, 7, 6), (1, 5, 6, 2), (4, 0, 3, 7), (3, 2, 6, 7), (4, 5, 1, 0)]))
        quad((x0, y0, -z), (x1, y1, -z), (x1, y1, z), (x0, y0, z))     # and under it
    a = w / 2
    quad((a, 0, z), (a, 0, -z), (a, h, -z), (a, h, z))
    quad((-a, 0, -z), (-a, 0, z), (-a, h, z), (-a, h, -z))
    return Mesh(v, faces), solids


def _upright(w: float, h: float, d: float, sides: int, taper: float = 1.0) -> Mesh:
    m = cylinder(0.5, h, around=sides, top=0.5 * taper)
    return m.transformed(Mat4.scaling(w, 1, d))


def _shape(piece: Mapping[str, Any], w: float, h: float, d: float, texture: Any) -> tuple[Mesh, list[Mesh]]:
    """A piece's mesh about the origin, and convex ones to bump into."""
    kind, x, y, z = piece["kind"], w / 2, h / 2, d / 2
    sides = piece.get("sides", PIECES[kind].get("sides", 12))
    if kind == "box":
        m = box(w, h, d)
        return m, [m]
    if kind == "brick":
        return box(*(max(s - 2 * GAP, s * 0.8) for s in (w, h, d))), [box(w, h, d)]
    if kind == "wedge":                                            # high at the back
        m = Mesh([(-x, -y, z), (x, -y, z), (x, -y, -z), (-x, -y, -z), (x, y, -z), (-x, y, -z)],
                 [(0, 1, 4, 5), (2, 3, 5, 4), (1, 2, 4), (3, 0, 5), (3, 2, 1, 0)])
        return m, [m]
    if kind == "roof":                                             # a ridge from side to side
        m = Mesh([(-x, -y, z), (x, -y, z), (x, -y, -z), (-x, -y, -z), (-x, y, 0), (x, y, 0)],
                 [(0, 1, 5, 4), (2, 3, 4, 5), (1, 2, 5), (3, 0, 4), (3, 2, 1, 0)])
        return m, [m]
    if kind == "pyramid":
        m = Mesh([(-x, -y, z), (x, -y, z), (x, -y, -z), (-x, -y, -z), (0, y, 0)],
                 [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (3, 2, 1, 0)])
        return m, [m]
    if kind == "arch":
        return _arch(w, h, d, piece.get("thick", PIECES[kind]["thick"]))
    if kind in ("cylinder", "cone"):
        taper = piece.get("taper", 1.0) if kind == "cylinder" else 0.0
        k = Mat4.scaling(1, 1, d / w)
        m = cylinder(x, h, around=sides, top=x * taper, texture=texture).transformed(k)
        return m, [_upright(w, h, d, min(sides, 8), taper)]
    hull = [_upright(w, h, d, 8)]
    if kind == "ring":
        tube = min(y, x * 0.45)
        m = torus(x - tube, tube, around=sides, sides=8, texture=texture)
        return m.transformed(Mat4.scaling(1, y / tube, d / w)), hull
    r = (w + h + d) / 6                                            # so a texture keeps about its size
    if kind == "ball":
        m = sphere(r, around=sides, down=max(3, sides * 2 // 3), texture=texture)
    else:
        m = lump(r, rough=piece.get("rough", 0.3), seed=piece.get("seed", 0), texture=texture)
    lo, hi = m.bounds
    size = hi - lo
    fit = Mat4.scaling(w / size.x, h / size.y, d / size.z) @ Mat4.translation(*(lo.lerp(hi, 0.5) * -1))
    return m.transformed(fit), hull


@lru_cache(maxsize=4096)
def _made(text: str) -> tuple[Mesh, tuple[Mesh, ...]]:
    piece = json.loads(text)
    lo, hi = Vec3(*piece["low"]), Vec3(*piece["high"])
    surface, color = value(piece, "surface"), value(piece, "color")
    texture = None if surface == "plain" else skin(surface, color)
    if texture is not None and value(piece, "grain") != 1:
        texture = copy.copy(texture)
        texture.scale *= value(piece, "grain")
    tint = color or (PLAIN if texture is None else texture.grid[0][0] or PLAIN)
    m, solids = _shape(piece, *(hi - lo), texture)
    m = m.recolored(tint)
    turns = [value(piece, k) for k in ("turn", "lean", "roll")]
    there = Mat4.translation(*lo.lerp(hi, 0.5))
    if surface in FITTED and piece["kind"] in ("box", "brick"):
        (across, down), e = texture.size, 1e-6                      # type: ignore[union-attr]
        m = m.textured(texture, [[(e, down - e), (across - e, down - e), (across - e, e), (e, e)]] * 6).transformed(
            there @ Mat4.rotation_y(turns[0]) @ Mat4.rotation_x(turns[1]) @ Mat4.rotation_z(turns[2]))
        there = there @ Mat4.rotation_y(turns[0]) @ Mat4.rotation_x(turns[1]) @ Mat4.rotation_z(turns[2])
    elif any(turns):
        there = there @ Mat4.rotation_y(turns[0]) @ Mat4.rotation_x(turns[1]) @ Mat4.rotation_z(turns[2])
        if texture is not None and piece["kind"] not in _ROUND:
            m = m.textured(texture)
        m = m.transformed(there)
    else:
        m = m.transformed(there)
        if texture is not None and piece["kind"] not in _ROUND:     # laid by position, so neighbours line up
            m = m.textured(texture)
    return m, tuple(s.transformed(there) for s in solids)


def piece_mesh(piece: Mapping[str, Any]) -> Mesh:
    """A piece as it will look, where it stands."""
    return _made(json.dumps(piece, sort_keys=True))[0]


def value(piece: Mapping[str, Any], name: str) -> Any:
    """What a piece says for ``name``, or what it is by default."""
    return piece.get(name, PIECES[piece["kind"]].get(name))


# ------------------------------------------------------------------------------- the kit
class Kit3D:
    """A model as a list of pieces.

    :param name: what the model's called
    :param solid: can the finished thing be bumped into? (each piece can say no for itself)
    :param items: dicts, each a kind from :data:`PIECES`
    """

    def __init__(self, name: str = "model", solid: bool = True, items: Iterable[Mapping[str, Any]] = ()):
        self.name, self.solid = name, solid
        self.items: list[dict[str, Any]] = [dict(i) for i in items]
        self.check()

    def check(self) -> None:
        """Check it all (:class:`HearthValueError` if something's wrong), tidying as it goes."""
        if not isinstance(self.name, str) or not isinstance(self.solid, bool):
            raise HearthValueError("a kit has a name, and is solid or not")
        self.items = [check_piece(i) for i in self.items]

    def __repr__(self) -> str:
        return f"<Kit3D {self.name}: {len(self.items)} pieces>"

    def add(self, kind: str, **says: Any) -> dict[str, Any]:
        """Add a piece, checked; returns it."""
        piece = check_piece({"kind": kind, **says})
        self.items.append(piece)
        return piece

    def copy(self) -> "Kit3D":
        """Another just like it."""
        return Kit3D.from_data(json.loads(json.dumps(self.to_data())))

    @property
    def bounds(self) -> tuple[Vec3, Vec3]:
        """The corners of the box round everything in it."""
        boxes = [piece_mesh(i).bounds if "low" in i else (Vec3(*i["at"]),) * 2 for i in self.items]
        if not boxes:
            return Vec3(-0.5, 0, -0.5), Vec3(0.5, 1, 0.5)
        return Vec3(*(min(b[0][a] for b in boxes) for a in range(3))), Vec3(*(max(b[1][a] for b in boxes) for a in range(3)))

    def model(self) -> Model3D:
        """It as a model: a part for each ``part`` its pieces name (and another for what glows)."""
        groups: dict[tuple[str, bool], list[dict[str, Any]]] = {}
        for i in self.items:
            if "low" in i:
                groups.setdefault((value(i, "part"), value(i, "glow")), []).append(i)
        if not groups:
            raise HearthValueError("there's nothing in it yet", hint="add a piece")
        parts = []
        for (name, glow), pieces in sorted(groups.items(), key=lambda g: g[0][1]):
            whole = (name, False) in groups
            parts.append(Part(f"{name}.glow" if glow and whole else name, Mesh.join(piece_mesh(p) for p in pieces),
                              parent=name if glow and whole else None, glow=glow, smooth=any(p["kind"] in _ROUND for p in pieces)))
        return Model3D(parts, name=_tidy(self.name) or "model")

    def solids(self) -> list[tuple[int, Mesh]]:
        """The convex meshes to bump into, each with the number of its piece."""
        return [(n, s) for n, i in enumerate(self.items) if "low" in i for s in _made(json.dumps(i, sort_keys=True))[1]]

    def prop(self) -> Prop:
        """It as a prop, to :meth:`~hearthglyph.engine.world3d.World3D.place`."""
        hard = [s for n, s in self.solids() if self.solid and value(self.items[n], "solid")]
        lamps = tuple((*i["at"], value(i, "reach"), value(i, "strength")) for i in self.items if i["kind"] == "light")
        return Prop(self.model(), tuple(hard), lamps=lamps)

    def build(self) -> World3D:
        """A world with only this in it, over a dark floor, to look at. Each block's
        ``data["item"]`` is the number of its piece."""
        w = World3D()
        lo, hi = self.bounds
        far = max(1.0, *(abs(v) for v in (lo.x, hi.x, lo.z, hi.z))) * 1.6
        w.place(Mesh([(-far, -0.01, far), (far, -0.01, far), (far, -0.01, -far), (-far, -0.01, -far)], [(0, 1, 2, 3)], "#2e2a3c"))
        if any("low" in i for i in self.items):
            w.place(self.model())
        for n, s in self.solids():
            w.add(Block(s, visible=False, data={"item": n}))
        return w

    def renderer(self) -> Renderer3D:
        """A renderer with a light over your shoulder."""
        return Renderer3D((-0.8, 1.6, 1.4), 0.38, skip_hidden=True)

    # ---------------------------------------------------------------- the file
    def to_data(self) -> dict[str, Any]:
        """The kit as plain data."""
        return {"name": self.name, "solid": self.solid, "items": [dict(i) for i in self.items]}

    @classmethod
    def from_data(cls, data: Any) -> "Kit3D":
        """Read one from plain data (:class:`CorruptSaveError` if it isn't a kit)."""
        try:
            if not all(isinstance(i, dict) for i in data["items"]):
                raise HearthValueError("a kit's pieces are objects")
            return cls(data.get("name", "model"), data.get("solid", True), data["items"])
        except (HearthglyphException, TypeError, KeyError, AttributeError) as e:
            raise CorruptSaveError(f"this kit doesn't make sense: {e}", cause=e) from e

    def to_text(self) -> str:
        """The file's text: the finished model, then what it was made from."""
        out = [self.model().to_text(), "#: kit " + json.dumps({"name": self.name, "solid": self.solid}, ensure_ascii=False)]
        return "\n".join([*out, *("#: piece " + json.dumps(i, ensure_ascii=False) for i in self.items)]) + "\n"

    @classmethod
    def from_text(cls, text: str) -> "Kit3D":
        """:raises CorruptSaveError: it's not a kit: perhaps a model from somewhere else"""
        data: dict[str, Any] | None = None
        try:
            for line in text.splitlines():
                if line.startswith("#: kit "):
                    data = {**json.loads(line[7:]), "items": []}
                elif line.startswith("#: piece ") and data is not None:
                    data["items"].append(json.loads(line[9:]))
        except (ValueError, TypeError) as e:
            raise CorruptSaveError("this kit doesn't make sense", cause=e) from e
        if data is None:
            raise CorruptSaveError("this model wasn't built from pieces, so there are none to change",
                                   hint="hearthglyph models shows it, and a level can still use it")
        return cls.from_data(data)

    def save(self, path: Any) -> Path:
        """Write its file (all at once, so a crash never leaves half of one)."""
        from ..term.store import atomic_write
        return atomic_write(path, self.to_text())

    @classmethod
    def load(cls, path: Any) -> "Kit3D":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a kit"""
        path = Path(path)
        try:
            return cls.from_text(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e


def load_kit(name: Any) -> Kit3D:
    """One of :data:`KITS` by name, or a kit's file by its path."""
    return Kit3D.load(HERE / f"{name}.obj" if isinstance(name, str) and name in KITS else name)


def load_prop(path: Any) -> Prop:
    """Any model file as a prop: a kit is solid where its pieces are, another model all round."""
    path = Path(path)
    try:
        return Kit3D.load(path).prop()
    except CorruptSaveError:
        m = Model3D.load(path)
    lo, hi = m.bounds
    size = [max(0.02, v) for v in hi - lo]
    return Prop(m, (box(*size).transformed(Mat4.translation(*lo.lerp(hi, 0.5))),))


__all__ = ["Kit3D", "load_kit", "load_prop", "check_piece", "piece_mesh", "value", "PIECES", "SHAPES", "CHOICES", "KITS"]
