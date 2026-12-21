"""3D models: meshes in named parts that move, kept in a text file, and an :class:`Actor3D` that
plays their clips::

    from hearthglyph.engine.model3d import Actor3D, load_model

    golem = load_model("golem")                       # a sample, or the path of a file of yours
    foe = Actor3D(golem, at=(2, 0, -3))
    foe.play("walk")

    foe.update(dt)
    renderer.draw(canvas, camera, [*room, *foe.objects()])

A model is a list of :class:`Part`\\ s. Each has a mesh, a ``pivot`` it turns about and perhaps a
``parent`` it's carried by, so turning a shoulder takes the hand along. A :class:`Clip3D` is
named keyframes: how far each part has turned, moved and grown at some moments, with
everything between worked out.

**The file** is an ordinary OBJ, which nearly every 3D program can read and write, and what OBJ
has no words for is in lines starting ``#:``, comments to everything else::

    #: model signpost
    #: color wood #7a5a3a
    o post
    usemtl wood
    v -0.1 0 0.1
    v 0.1 0 0.1
    ...
    f 1 2 3 4
    o arm
    #: part parent=post pivot=0,1.6,0
    ...
    #: clip swing 2 loop smooth
    #: key arm 0 turn 0 0 -5
    #: key arm 1 turn 0 0 5

Models face south, towards ``+z``, and stand on ``y = 0``, by custom. One from another program loads as it is: its objects are the parts, and its colours come
from the ``.mtl`` file beside it.
"""
from __future__ import annotations

import math
import string
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from ..errors import CorruptSaveError, HearthglyphException, HearthValueError, StorageError
from ..term.color import Color
from ..term.mode7 import Texture
from .math3d import Mat4, Vec3, _vec
from .mesh3d import Mesh
from .render3d import Object3D

HERE = Path(__file__).parent / "models"
SAMPLES = ("golem", "chest", "windmill")
"""The models that come with hearthglyph, for :func:`load_model`."""
PLAIN = "#b0a898"
"""The colour of a material nothing gives one."""


@dataclass(frozen=True)
class Material:
    """What a face is made of: a ``color``, and a ``texture`` over it if there is one."""
    color: str = PLAIN
    texture: Any = None


@dataclass(eq=False)
class Part:
    """One piece of a model that moves as a whole. Its ``mesh`` is in the model's own space, where
    it is when nothing's playing. ``pivot`` is the point it turns about, ``parent`` the name of
    the part that carries it. ``materials`` names each face's material (the model fills these
    in if you don't). ``glow``, ``two_sided`` and ``smooth`` are as for
    :class:`~hearthglyph.engine.render3d.Object3D`."""
    name: str
    mesh: Mesh
    pivot: Sequence[float] = (0.0, 0.0, 0.0)
    parent: str | None = None
    materials: Sequence[str] = ()
    glow: bool = False
    two_sided: bool = False
    smooth: bool | None = None


@dataclass(frozen=True)
class Key3D:
    """Where a part is ``at`` a moment (seconds into the clip), from where the model has it:
    ``turn`` in degrees about ``x``, ``y`` and ``z`` through its pivot, ``move`` in units and
    ``scale`` (one number or three)."""
    at: float
    turn: Sequence[float] = (0.0, 0.0, 0.0)
    move: Sequence[float] = (0.0, 0.0, 0.0)
    scale: float | Sequence[float] = 1.0


def _three(k: float | Sequence[float]) -> Vec3:
    return Vec3(k, k, k) if isinstance(k, (int, float)) else _vec(k, "a scale")


class Clip3D:
    """A movement: ``tracks`` gives some parts a list of :class:`Key3D`\\ s; the others stay put.

    :param length: seconds from start to end
    :param loop: goes round for ever, easing from the last key back to the first
    :param smooth: slow in and out of each key rather than going from one to the next evenly
    """

    def __init__(self, name: str, length: float, tracks: Mapping[str, Iterable[Key3D]], loop: bool = False,
                 smooth: bool = False):
        self.name = _name(name, "a clip")
        if not (isinstance(length, (int, float)) and math.isfinite(length) and length > 0):
            raise HearthValueError(f"clip {name}'s length must be more than 0, not {length!r}")
        self.length, self.loop, self.smooth = float(length), loop, smooth
        self.tracks: dict[str, tuple[Key3D, ...]] = {}
        self._keys: dict[str, list[tuple[float, tuple[Vec3, Vec3, Vec3]]]] = {}
        for part, keys in tracks.items():
            row = sorted(keys, key=lambda k: k.at)
            if not row:
                continue
            for a, b in zip(row, row[1:]):
                if a.at == b.at:
                    raise HearthValueError(f"clip {name} has two keys for {part} at {a.at:g}")
            if not (row[0].at >= 0 and row[-1].at <= length):
                raise HearthValueError(f"clip {name}'s keys for {part} must be from 0 to {length:g}")
            self.tracks[part] = tuple(row)
            self._keys[part] = [(k.at, (_vec(k.turn, "a turn"), _vec(k.move, "a move"), _three(k.scale))) for k in row]

    def __repr__(self) -> str:
        return f"<Clip3D {self.name} {self.length:g} s, {len(self.tracks)} parts>"

    def pose(self, t: float) -> dict[str, tuple[Vec3, Vec3, Vec3]]:
        """Each part's ``(turn, move, scale)`` at ``t`` seconds (held at the ends, or gone round
        again if it loops)."""
        t = t % self.length if self.loop else max(0.0, min(self.length, t))
        return {part: self._between(keys, t) for part, keys in self._keys.items()}

    def _between(self, keys: list, t: float) -> tuple[Vec3, Vec3, Vec3]:
        after = next((i for i, (at, _) in enumerate(keys) if at > t), len(keys))
        t0, a = keys[after - 1]
        if after < len(keys):
            t1, b = keys[after]
        elif self.loop:                                          # from the last key round to the first
            t1, b = keys[0][0] + self.length, keys[0][1]
        else:
            return a
        if after == 0:
            if not self.loop:
                return keys[0][1]
            t0 -= self.length
        k = (t - t0) / (t1 - t0) if t1 > t0 else 0.0
        if self.smooth:
            k = k * k * (3 - 2 * k)
        return a[0].lerp(b[0], k), a[1].lerp(b[1], k), a[2].lerp(b[2], k)


class Model3D:
    """Parts, what they're made of, and how they move.

    :param parts: :class:`Part`\\ s, in any order
    :param clips: :class:`Clip3D`\\ s, found by name in :attr:`clips`
    :param names: names for colours or :class:`Material`\\ s (``{"clay": "#c8763a"}``), so they can
        be changed with :meth:`recolored` and the file reads well; the rest are ``m1``, ``m2``…
    """

    def __init__(self, parts: Iterable[Part], clips: Iterable[Clip3D] = (), name: str = "model",
                 names: Mapping[str, "str | Material"] | None = None):
        self.name = _name(name, "a model")
        self.materials: dict[str, Material] = {}
        """Every material by name."""
        for n, m in (names or {}).items():
            m = m if isinstance(m, Material) else Material(m)
            Color.parse(m.color)
            self.materials[_name(n, "a material")] = m
        known = {(m.color, id(m.texture)): n for n, m in reversed(list(self.materials.items()))}
        self.parts: dict[str, Part] = {}
        """The parts by name."""
        for p in parts:
            _name(p.name, "a part")
            if p.name in self.parts:
                raise HearthValueError(f"two parts are called {p.name}")
            given = tuple(p.materials)
            if given and (len(given) != len(p.mesh.faces) or not set(given) <= set(self.materials)):
                raise HearthValueError(f"part {p.name}'s materials don't fit its faces",
                                       hint="one name for each face, all of them in names=")
            if not given:
                row = []
                for c, t in zip(p.mesh.colors, p.mesh.textures):
                    n = known.get((c, id(t)))
                    if n is None:
                        i = len(self.materials) + 1
                        while f"m{i}" in self.materials:
                            i += 1
                        n = known[c, id(t)] = f"m{i}"
                        self.materials[n] = Material(c, t)
                    row.append(n)
                given = tuple(row)
            self.parts[p.name] = replace(p, pivot=_vec(p.pivot, "a pivot"), materials=given)
        carried: dict[str | None, list[Part]] = {}
        for p in self.parts.values():
            carried.setdefault(p.parent, []).append(p)
        order: list[Part] = []
        waiting = carried.get(None, [])[::-1]
        while waiting:
            order.append(waiting.pop())
            waiting += carried.get(order[-1].name, [])[::-1]
        self.order: tuple[Part, ...] = tuple(order)
        """The parts again, each followed by what it carries."""
        if len(order) < len(self.parts):
            lost = next(p for p in self.parts.values() if p not in order)
            raise HearthValueError(f"part {lost.name}'s parent {lost.parent!r} isn't there, or they carry each other")
        self.clips: dict[str, Clip3D] = {}
        """The clips by name."""
        for c in clips:
            missing = set(c.tracks) - set(self.parts)
            if missing or c.name in self.clips:
                raise HearthValueError(f"clip {c.name} moves a part that isn't there: {min(missing)}" if missing
                                       else f"two clips are called {c.name}")
            self.clips[c.name] = c

    def __repr__(self) -> str:
        return f"<Model3D {self.name}: {len(self.parts)} parts, {len(self.clips)} clips>"

    @property
    def triangles(self) -> int:
        """How many triangles it's drawn as."""
        return sum(p.mesh.triangles for p in self.parts.values())

    @property
    def bounds(self) -> tuple[Vec3, Vec3]:
        """The corners of the box round it when it's still."""
        boxes = [p.mesh.bounds for p in self.parts.values() if p.mesh.vertices]
        if not boxes:
            return Vec3(), Vec3()
        return (Vec3(*(min(b[0][a] for b in boxes) for a in range(3))),
                Vec3(*(max(b[1][a] for b in boxes) for a in range(3))))

    def placements(self, pose: Mapping[str, tuple[Vec3, Vec3, Vec3]] | None = None) -> dict[str, Mat4]:
        """Where each part goes in a pose (from :meth:`Clip3D.pose`): a matrix for each, which
        carries its parent's along."""
        out: dict[str, Mat4] = {}
        still = Mat4()
        for p in self.order:
            m = out[p.parent] if p.parent is not None else still
            now = pose.get(p.name) if pose else None
            if now is not None:
                (tx, ty, tz), move, (sx, sy, sz) = now
                x, y, z = p.pivot
                m = m @ Mat4.translation(x + move[0], y + move[1], z + move[2])
                if ty:
                    m = m @ Mat4.rotation_y(ty)
                if tx:
                    m = m @ Mat4.rotation_x(tx)
                if tz:
                    m = m @ Mat4.rotation_z(tz)
                if (sx, sy, sz) != (1, 1, 1):
                    m = m @ Mat4.scaling(sx, sy, sz)
                m = m @ Mat4.translation(-x, -y, -z)
            out[p.name] = m
        return out

    def mesh(self, clip: str | None = None, t: float = 0.0) -> Mesh:
        """The whole of it as one mesh, still or ``t`` seconds into a clip: quicker to draw for
        something that never moves (its parts' glow and smoothness are left behind)."""
        places = self.placements(self.clip(clip).pose(t) if clip else None)
        return Mesh.join(p.mesh.transformed(places[p.name]) for p in self.order)

    def reach(self) -> tuple[Vec3, Vec3]:
        """The corners of the box round everywhere it goes, still and in every clip."""
        lo, hi = self.bounds
        for c in self.clips.values():
            for i in range(9):
                places = self.placements(c.pose(c.length * min(i / 8, 0.9999)))
                for p in self.order:
                    if p.mesh.vertices:
                        a, b = p.mesh.transformed(places[p.name]).bounds
                        lo = Vec3(*map(min, lo, a))
                        hi = Vec3(*map(max, hi, b))
        return lo, hi

    def clip(self, name: str) -> Clip3D:
        """The clip called ``name``, or a clear error."""
        try:
            return self.clips[name]
        except KeyError:
            raise HearthValueError(f"{self.name} has no clip {name!r}",
                                   hint="it has " + (", ".join(self.clips) or "none")) from None

    def recolored(self, materials: Mapping[str, "str | Material"]) -> "Model3D":
        """A copy with some materials changed, by name (a colour keeps the texture off)."""
        unknown = set(materials) - set(self.materials)
        if unknown:
            raise HearthValueError(f"{self.name} has no material {min(unknown)!r}",
                                   hint="it has " + ", ".join(self.materials))
        names: dict[str, str | Material] = {**self.materials, **materials}
        made = {n: m if isinstance(m, Material) else Material(m) for n, m in names.items()}
        parts = []
        for p in self.parts.values():
            uvs = [uv if made[n].texture is not None else None for n, uv in zip(p.materials, p.mesh.uvs)]
            mesh = Mesh(p.mesh.vertices, p.mesh.faces, [made[n].color for n in p.materials] or PLAIN, p.mesh.crease,
                        [made[n].texture for n in p.materials], uvs)
            parts.append(replace(p, mesh=mesh))
        return Model3D(parts, self.clips.values(), self.name, names)

    # ---------------------------------------------------------------- the file
    def to_text(self) -> str:
        """The model as the text of its file."""
        out = ["# a hearthglyph model: an OBJ file, with more in the lines starting #:", f"#: model {self.name}"]
        for n, m in self.materials.items():
            out.append(f"#: color {n} {m.color}")
            if m.texture is not None:
                out += _texture_lines(n, m.texture)
        base, uv_base = 1, 1
        for p in self.parts.values():
            out += ["", f"o {p.name}"]
            words = [f"parent={p.parent}"] if p.parent else []
            if tuple(p.pivot) != (0, 0, 0):
                words.append("pivot=" + ",".join(map(_num, p.pivot)))
            if p.mesh.crease != 40:
                words.append(f"crease={_num(p.mesh.crease)}")
            words += [w for w in ("glow", "two_sided") if getattr(p, w)]
            if words:
                out.append("#: part " + " ".join(words))
            if p.smooth is not None:
                out.append("s 1" if p.smooth else "s off")
            out += ["v " + " ".join(map(_num, v)) for v in p.mesh.vertices]
            points: dict[tuple[str, str], int] = {}
            faces = []
            wearing = None
            for face, n, uv in zip(p.mesh.faces, p.materials, p.mesh.uvs):
                if n != wearing:
                    faces.append(f"usemtl {n}")
                    wearing = n
                if uv is None:
                    faces.append("f " + " ".join(str(base + i) for i in face))
                    continue
                w, h = self.materials[n].texture.size             # OBJ counts whole textures, from the bottom
                at = [points.setdefault((_num(u / w), _num(1 - v / h)), len(points)) for u, v in uv]
                faces.append("f " + " ".join(f"{base + i}/{uv_base + j}" for i, j in zip(face, at)))
            out += [f"vt {u} {v}" for u, v in points] + faces
            base += len(p.mesh.vertices)
            uv_base += len(points)
        for c in self.clips.values():
            out += ["", f"#: clip {c.name} {_num(c.length)}" + (" loop" if c.loop else "") + (" smooth" if c.smooth else "")]
            for part, keys in c.tracks.items():
                for k in keys:
                    line = f"#: key {part} {_num(k.at)}"
                    if tuple(k.turn) != (0, 0, 0):
                        line += " turn " + " ".join(map(_num, k.turn))
                    if tuple(k.move) != (0, 0, 0):
                        line += " move " + " ".join(map(_num, k.move))
                    if _three(k.scale) != (1, 1, 1):
                        line += " scale " + " ".join(map(_num, _three(k.scale)))
                    out.append(line)
        return "\n".join(out) + "\n"

    @classmethod
    def from_text(cls, text: str, name: str = "model", library: Callable[[str], str | None] | None = None) -> "Model3D":
        """Read a model from the text of an OBJ file, ours or another program's. ``library`` is
        asked for the text of any ``.mtl`` files it names (None if they can't be found).

        :raises CorruptSaveError: a line makes no sense (it says which)"""
        return _Reader(name, library).read(text)

    def save(self, path: Any) -> Path:
        """Write its file (all at once, so a crash never leaves half of one)."""
        from ..term.store import atomic_write
        return atomic_write(path, self.to_text())

    @classmethod
    def load(cls, path: Any) -> "Model3D":
        """:raises StorageError: it can't be read
        :raises CorruptSaveError: it isn't a model"""
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e

        def beside(file: str) -> str | None:
            try:                                                  # only from the same folder
                return (path.parent / Path(file.replace("\\", "/")).name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                return None
        return cls.from_text(text, _tidy(path.stem) or "model", beside)


def load_model(name: Any) -> Model3D:
    """One of the :data:`SAMPLES` by name, or a model file by its path."""
    if isinstance(name, str) and name in SAMPLES:
        return Model3D.load(HERE / f"{name}.obj")
    return Model3D.load(name)


class Actor3D:
    """A model in the world, playing its clips: ``at`` a point, turned and scaled as an
    :class:`~hearthglyph.engine.render3d.Object3D`. Many actors can share one model.

    :param on_end: called with the clip's name when one that doesn't loop reaches its end
    """

    def __init__(self, model: Model3D, at: Sequence[float] = (0.0, 0.0, 0.0),
                 turn: Sequence[float] = (0.0, 0.0, 0.0), scale: float | Sequence[float] = 1.0,
                 clip: str | None = None, on_end: Callable[[str], Any] | None = None):
        self.model = model
        self.at, self.turn, self.scale = at, turn, scale
        self.on_end = on_end
        self.clip: Clip3D | None = None
        """What's playing, or None standing still."""
        self.t = 0.0
        """Seconds into it."""
        self.speed = 1.0
        self.finished = False
        """True once a clip that doesn't loop has reached its end."""
        self._from: dict[str, tuple[Vec3, Vec3, Vec3]] = {}
        self._fade = self._fading = 0.0
        self._things = [Object3D(p.mesh, smooth=p.smooth, two_sided=p.two_sided, glow=p.glow, name=p.name)
                        for p in model.order]
        if clip is not None:
            self.play(clip, fade=0)

    def play(self, clip: str | None, fade: float = 0.15, restart: bool = False) -> None:
        """Start a clip by name (None: stand still), easing out of the last pose over ``fade``
        seconds. Asking for the one that's playing carries on with it unless ``restart``."""
        new = None if clip is None else self.model.clip(clip)
        if new is self.clip and not restart and not self.finished:
            return
        self._from = self.pose()
        self._fade = self._fading = max(0.0, fade)
        self.clip, self.t, self.finished = new, 0.0, False

    def update(self, dt: float) -> None:
        """Move on by ``dt`` seconds."""
        self._fading = max(0.0, self._fading - dt)
        c = self.clip
        if c is None or self.finished:
            return
        self.t += dt * self.speed
        if c.loop:
            self.t %= c.length
        elif self.t >= c.length:
            self.t, self.finished = c.length, True
            if self.on_end:
                self.on_end(c.name)

    def seek(self, t: float) -> None:
        """Go straight to ``t`` seconds into the clip (round again past either end)."""
        self._fading = 0.0
        if self.clip:
            self.t, self.finished = t % self.clip.length, False

    def pose(self) -> dict[str, tuple[Vec3, Vec3, Vec3]]:
        """Each moving part's ``(turn, move, scale)`` now."""
        now = self.clip.pose(self.t) if self.clip else {}
        if self._fading <= 0 or not self._fade:
            return now
        k = 1 - self._fading / self._fade
        still = (Vec3(), Vec3(), Vec3(1, 1, 1))
        out = {}
        for part in {**self._from, **now}:
            a, b = self._from.get(part, still), now.get(part, still)
            out[part] = a[0].lerp(b[0], k), a[1].lerp(b[1], k), a[2].lerp(b[2], k)
        return out

    def placed(self) -> Mat4:
        """The matrix from the model's space to the world."""
        return Object3D(_NOTHING, self.at, self.turn, self.scale).placed()

    def objects(self) -> list[Object3D]:
        """Its parts where they are now, to give to the renderer (the same objects each time)."""
        world = self.placed()
        places = self.model.placements(self.pose())
        for o in self._things:
            o.matrix = world @ places[o.name]
        return self._things

    def where(self, part: str, point: Sequence[float] | None = None) -> Vec3:
        """Where a point of a part is in the world now (its pivot if you don't say): the end of a
        sword, the hand to put a torch in."""
        if part not in self.model.parts:
            raise HearthValueError(f"{self.model.name} has no part {part!r}", hint=", ".join(self.model.parts))
        p = self.model.parts[part].pivot if point is None else point
        return (self.placed() @ self.model.placements(self.pose())[part]).point(p)


_NOTHING = Mesh([], [])


# ------------------------------------------------------------------------------- reading and writing
_LETTERS = string.ascii_letters + string.digits


def _num(v: float) -> str:
    return f"{round(v, 5) + 0.0:.12g}"


def _name(name: Any, what: str) -> str:
    if not isinstance(name, str) or not name or any(ch.isspace() or ch in "=#" for ch in name):
        raise HearthValueError(f"{what}'s name can't be {name!r}", hint="one word, without = or #")
    return name


def _tidy(name: str) -> str:
    return "_".join(name.replace("=", " ").replace("#", " ").split())


def _texture_lines(name: str, t: Texture) -> list[str]:
    colours = sorted({c for row in t.grid for c in row if c is not None})
    if len(colours) > len(_LETTERS):
        raise HearthValueError(f"texture {name} has {len(colours)} colours; a model file holds {len(_LETTERS)}")
    letter = dict(zip(colours, _LETTERS))
    out = [f"#: texture {name} {t.scale:.12g} " + " ".join(f"{ch}={c}" for c, ch in letter.items())]
    return out + ["#: | " + "".join("." if c is None else letter[c] for c in row) for row in t.grid]


@dataclass
class _Piece:
    """A part being read."""
    name: str
    words: dict[str, Any] = field(default_factory=dict)
    faces: list = field(default_factory=list)                    # (vertex indexes, texture points | None, material)


class _Reader:
    """Reads an OBJ file into a model, a line at a time."""

    def __init__(self, name: str, library: Callable[[str], str | None] | None):
        self.name, self.library = name, library
        self.vs: list[Vec3] = []
        self.vts: list[tuple[float, float]] = []
        self.colors: dict[str, str] = {}
        self.others: dict[str, str] = {}                          # from .mtl files
        self.used: dict[str, None] = {}
        self.textures: dict[str, tuple[float, dict[str, str], list[str]]] = {}
        self.drawing: str | None = None                           # the texture whose rows are being read
        self.pieces: list[_Piece] = [_Piece("model")]
        self.material = "plain"
        self.clips: list[tuple[str, float, bool, bool, dict[str, list[Key3D]]]] = []

    def read(self, text: str) -> Model3D:
        line, start = "", 0
        for i, raw in enumerate(text.splitlines(), 1):
            start = start or i
            if raw.endswith("\\") and not raw.lstrip().startswith("#"):
                line += raw[:-1] + " "
                continue
            line += raw
            try:
                self.line(line.strip())
            except (ValueError, IndexError, KeyError, HearthglyphException) as e:
                raise CorruptSaveError(f"line {start} of {self.name} makes no sense: {line.strip()[:60]}",
                                       cause=e) from e
            line, start = "", 0
        try:
            return self.finish()
        except HearthValueError as e:
            raise CorruptSaveError(f"{self.name} isn't a whole model: {e}", cause=e) from e

    def line(self, line: str) -> None:
        if line.startswith("#:"):
            self.ours(line[2:].strip())
            return
        if not line or line.startswith("#"):
            return
        word, _, rest = line.partition(" ")
        args = rest.split()
        if word == "v":
            self.vs.append(_vec([float(a) for a in args[:3]]))
        elif word == "vt":
            self.vts.append((float(args[0]), float(args[1]) if len(args) > 1 else 0.0))
        elif word == "f":
            self.face(args)
        elif word == "o":
            taken = {p.name for p in self.pieces}
            name = base = _tidy(rest) or "part"
            i = 2
            while name in taken:
                name, i = f"{base}_{i}", i + 1
            if len(self.pieces) == 1 and not self.pieces[0].faces:
                self.pieces.clear()                               # nothing came before the first object
                name = base
            self.pieces.append(_Piece(name))
        elif word == "usemtl":
            self.material = _tidy(rest) or "plain"
        elif word == "s":
            self.pieces[-1].words["smooth"] = args[0] not in ("off", "0")
        elif word == "mtllib" and self.library:
            self.library_colors(self.library(rest.strip()) or "")

    def library_colors(self, text: str) -> None:
        name = ""
        for line in text.splitlines():
            args = line.split()
            if args[:1] == ["newmtl"]:
                name = _tidy(" ".join(args[1:]))
            elif args[:1] == ["Kd"] and name and len(args) >= 4:
                # light as programs store it, to the screen's own scale
                rgb = [max(0.0, min(1.0, float(a))) ** (1 / 2.2) * 255 for a in args[1:4]]
                self.others[name] = "#%02x%02x%02x" % tuple(round(v) for v in rgb)

    def face(self, args: list[str]) -> None:
        corners: list[int] = []
        points: list[tuple[float, float] | None] = []
        for a in args:
            bits = a.split("/")
            i = self.index(bits[0], len(self.vs))
            if i in corners:
                continue                                          # a corner said twice adds nothing
            corners.append(i)
            points.append(self.vts[self.index(bits[1], len(self.vts))] if len(bits) > 1 and bits[1] else None)
        if len(corners) >= 3:
            self.used[self.material] = None
            self.pieces[-1].faces.append((corners, None if None in points else points, self.material))

    @staticmethod
    def index(text: str, n: int) -> int:
        i = int(text)
        i = i - 1 if i > 0 else n + i                              # counted from 1, or back from the last
        if not 0 <= i < n or text == "0":
            raise IndexError(text)
        return i

    def ours(self, line: str) -> None:
        if line.startswith("|"):
            if self.drawing is None:
                raise ValueError("no texture for this row")
            self.textures[self.drawing][2].append(line[1:].strip())
            return
        word, *args = line.split()
        self.drawing = None
        if word == "model":
            self.name = _name(args[0], "a model")
        elif word == "color":
            Color.parse(args[1])
            self.colors[_name(args[0], "a material")] = args[1]
        elif word == "texture":
            self.drawing = _name(args[0], "a material")
            palette = dict(a.split("=", 1) for a in args[2:])
            for c in palette.values():
                Color.parse(c)
            self.textures[self.drawing] = (float(args[1]), palette, [])
        elif word == "part":
            words = self.pieces[-1].words
            for a in args:
                key, _, value = a.partition("=")
                if key == "parent":
                    words[key] = value
                elif key == "pivot":
                    words[key] = _vec([float(v) for v in value.split(",")])
                elif key == "crease":
                    words[key] = float(value)
                elif key in ("glow", "two_sided") and not value:
                    words[key] = True
                else:
                    raise ValueError(a)
        elif word in ("kit", "piece"):                             # what it was built from: kit3d reads these
            pass
        elif word == "clip":
            if not set(args[2:]) <= {"loop", "smooth"}:
                raise ValueError("a clip can loop and be smooth")
            self.clips.append((args[0], float(args[1]), "loop" in args[2:], "smooth" in args[2:], {}))
        elif word == "key":
            said: dict[str, Any] = {}
            rest = args[2:]
            while rest:
                kind = rest.pop(0)
                if kind not in ("turn", "move", "scale") or kind in said:
                    raise ValueError(kind)
                numbers = []
                while rest and rest[0] not in ("turn", "move", "scale"):
                    numbers.append(float(rest.pop(0)))
                said[kind] = _three(numbers[0]) if kind == "scale" and len(numbers) == 1 else _vec(numbers)
            self.clips[-1][4].setdefault(args[0], []).append(Key3D(float(args[1]), **said))
        else:
            raise ValueError(word)

    def finish(self) -> Model3D:
        materials: dict[str, str | Material] = {}
        for n in [*self.colors, *(n for n in self.used if n not in self.colors)]:
            t = self.textures.get(n)
            materials[n] = Material(self.colors.get(n) or self.others.get(n, PLAIN),
                                    Texture(t[2], t[1], scale=t[0]) if t else None)
        parts = []
        for piece in self.pieces:
            if not piece.faces and not piece.words and len(self.pieces) == 1:
                raise HearthValueError("there are no faces in it")
            numbers: dict[int, int] = {}                          # just the vertices this part uses
            faces, uvs, names = [], [], []
            for corners, points, n in piece.faces:
                faces.append([numbers.setdefault(i, len(numbers)) for i in corners])
                t = materials[n].texture                          # type: ignore[union-attr]
                names.append(n)
                if t is None or points is None:
                    uvs.append(None)
                else:
                    w, h = t.size
                    uvs.append([(u * w, (1 - v) * h) for u, v in points])
            mesh = Mesh([self.vs[i] for i in numbers], faces, [materials[n].color for n in names] or PLAIN,
                        piece.words.pop("crease", 40.0), [materials[n].texture for n in names], uvs)
            parts.append(Part(piece.name, mesh, materials=names, **piece.words))
        return Model3D(parts, [Clip3D(n, length, tracks, loop, smooth)
                               for n, length, loop, smooth, tracks in self.clips], self.name, materials)


__all__ = ["Model3D", "Part", "Material", "Clip3D", "Key3D", "Actor3D", "load_model", "SAMPLES"]
