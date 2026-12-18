"""Animation for entities: clips chosen by rules (idle, run, jump, attack, hurt), facing, frame
events, and sprites in layers so equipment shows.

An :class:`Animation` part plays one :class:`~hearthglyph.term.motion.Clip` at a time and picks
the next by its *transitions*: rules written as data, checked every step against *parameters*.
Most parameters fill themselves in from the entity (its speed, which way it's going, whether it's
on the ground); the game adds its own with :meth:`Animation.set` and fires one-off
:meth:`Animation.trigger` such as ``"hurt"``::

    from hearthglyph.engine import Animation, Look, Transition as T
    from hearthglyph.term.motion import Clip

    hero.add(Animation(
        clips={"idle": Clip([0, 1], fps=2), "run": Clip([2, 3, 4, 3], fps=10, events={1: "step"}),
               "jump": Clip([5]), "fall": Clip([6]),
               "attack": Clip([7, 8, 9], fps=14, loop=False, events={1: "hit"}, next="idle", priority=1),
               "hurt": Clip([10, 10], fps=6, loop=False, next="idle", priority=2)},
        layers=[Look(BODY_FRAMES, BODY_PALETTE, name="body"), Look(SWORD_FRAMES, SWORD_PALETTE, name="sword")],
        transitions=[T("hurt", trigger="hurt", force=True), T("attack", trigger="attack"),
                     T("jump", {"ground": False, "vy<": 0}), T("fall", {"ground": False, "vy>=": 0}),
                     T("run", {"ground": True, "speed>": 0.5}), T("idle", {"ground": True, "speed<=": 0.5})],
        on_event=lambda e, name: ...))        # "step", "hit", "end:attack"

Frames in clips are numbers: frame 3 of a clip shows frame 3 of every layer's sheet, so a sword
layer follows the body through the swing. ``anim.equip(Look(...))`` and ``anim.unequip("sword")``
change what's worn; :func:`recolor` makes palette swaps (a second player, a poisoned hero).
Without layers, the frames are the text to show: ``Clip(["o", "O"])``.
"""
from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..errors import HearthValueError, RegistryError
from ..term.motion import Clip, ClipPlayer
from ..term.pixels import TRANSPARENT

#: Characters swapped when text art is mirrored to face the other way.
MIRROR = str.maketrans("/\\()<>[]{}▌▐╱╲┌┐└┘├┤◀▶◁▷⌐¬", "\\/)(><][}{▐▌╲╱┐┌┘└┤├▶◀▷◁¬⌐")

_OPS = {">=": operator.ge, "<=": operator.le, "!=": operator.ne, ">": operator.gt, "<": operator.lt,
        "==": operator.eq}


def _parse_condition(key: str) -> tuple[str, Callable[[Any, Any], bool]]:
    name, op = key, operator.eq
    for sign in (">=", "<=", "!=", ">", "<", "=="):      # two-character operators first
        if key.endswith(sign):
            name, op = key[: -len(sign)], _OPS[sign]
            break
    if not name.strip():
        raise HearthValueError(f"a condition needs a parameter name, got {key!r}", value=key)
    return name.strip(), op


@dataclass
class Transition:
    """A rule for changing clip: go to ``to`` when every condition in ``when`` holds.

    :param when: parameter conditions, as data: ``{"speed>": 0.5, "ground": True}`` (operators
        ``>``, ``>=``, ``<``, ``<=``, ``==``, ``!=`` after the name; none means equal), or a
        function ``fn(animation) -> bool``
    :param source: the clip(s) it starts from: a name, a list of names, or ``"*"`` for any
    :param trigger: only when this trigger was fired since the step before (``"hurt"``)
    :param after: only once the current one-off clip has finished
    :param force: interrupt even a clip of higher priority (getting hurt mid-attack)
    """
    to: str
    when: "dict[str, Any] | Callable[[Animation], bool] | None" = None
    source: "str | Sequence[str]" = "*"
    trigger: str | None = None
    after: bool = False
    force: bool = False
    _checks: list = field(default_factory=list, repr=False)

    def __post_init__(self):
        if not isinstance(self.to, str) or not self.to:
            raise HearthValueError(f"a transition needs a clip to go to, got {self.to!r}", value=self.to)
        if isinstance(self.when, dict):
            self._checks = [(*_parse_condition(k), v) for k, v in self.when.items()]
        elif self.when is not None and not callable(self.when):
            raise HearthValueError(f"when is a dict of conditions or a function, got {self.when!r}",
                                   value=self.when)

    @classmethod
    def from_data(cls, data: dict) -> "Transition":
        """A transition from JSON-style data: ``{"to": "run", "when": {...}, "from": "idle"}``."""
        data = dict(data)
        if "from" in data:
            data["source"] = data.pop("from")
        unknown = set(data) - {"to", "when", "source", "trigger", "after", "force"}
        if unknown:
            raise HearthValueError(f"unknown transition fields: {', '.join(sorted(unknown))}")
        return cls(**data)

    def applies(self, anim: "Animation", current: str, finished: bool, triggers: set[str]) -> bool:
        if self.to == current and not self.trigger:
            return False
        src = self.source
        if src != "*" and current != src and (isinstance(src, str) or current not in src):
            return False
        if self.trigger is not None and self.trigger not in triggers:
            return False
        if self.after and not finished:
            return False
        if callable(self.when):
            return bool(self.when(anim))
        params = anim.params
        for name, op, value in self._checks:
            if name not in params:
                return False
            try:
                if not op(params[name], value):
                    return False
            except TypeError:
                return False
        return True


@dataclass
class Look:
    """One layer of a sprite: frames of pixel art (rows of palette characters, ``.`` and space
    see-through), drawn over the layers before it.

    :param sheet: the frames, in the order clips number them
    :param palette: character → colour
    :param name: what to call it (``"body"``, ``"sword"``), for :meth:`Animation.equip`
    :param dx: shift in cells across; ``dy`` in pixel rows down (two to a cell)
    :param visible: False hides it without taking it off
    """
    sheet: Sequence[Sequence[str]]
    palette: dict[str, str]
    name: str = ""
    dx: int = 0
    dy: int = 0
    visible: bool = True

    def __post_init__(self):
        self.sheet = [list(f) for f in self.sheet]
        if not self.sheet:
            raise HearthValueError(f"layer {self.name!r} has no frames")
        for f in self.sheet:
            for row in f:
                for ch in row:
                    if ch not in TRANSPARENT and ch not in self.palette:
                        raise HearthValueError(f"layer {self.name!r}: {ch!r} has no colour in the palette",
                                               hint="add it to the palette, or use '.' for see-through")


def look_from_sprite(data: dict, name: str = "", dx: int = 0, dy: int = 0) -> Look:
    """A layer from sprite-file data (the format of ``hearthglyph spriteedit``)."""
    return Look([list(f) for f in data["frames"]], dict(data["palette"]), name=name or str(data.get("key", "")),
                dx=dx, dy=dy)


def load_look(path: Any, name: str = "", dx: int = 0, dy: int = 0) -> Look:
    """A layer from a sprite file, checked as the sprite editor checks it.

    :raises StorageError: it can't be read
    :raises CorruptSaveError: it isn't a sprite file
    :raises HearthErrorGroup: it has problems
    """
    from ..realm.spriteedit import load_sprite
    return look_from_sprite(load_sprite(path), name, dx, dy)


def save_look(look: Look, path: Any, key: str | None = None, fps: float = 8.0) -> Any:
    """Write a layer as a sprite file, to open in ``hearthglyph spriteedit``. Frames are padded
    to one size with see-through pixels. Returns the path."""
    from ..realm.spriteedit import FORMAT, VERSION, save_sprite
    w = max(len(r) for f in look.sheet for r in f)
    h = max(len(f) for f in look.sheet)
    frames = [[r.replace(" ", ".").ljust(w, ".") for r in f] + ["." * w] * (h - len(f)) for f in look.sheet]
    key = key or (look.name or "layer").lower().replace(" ", "_")
    return save_sprite(path, {"format": FORMAT, "version": VERSION, "key": key, "name": key.replace("_", " ").title(),
                              "fps": fps, "glow": "", "palette": dict(look.palette), "frames": frames})


def recolor(palette: dict[str, str], swaps: dict[str, str]) -> dict[str, str]:
    """A copy of ``palette`` with colours swapped (``{"#c03020": "#3050c0"}``: a red tunic made
    blue). Colours are compared without regard to case."""
    low = {k.lower(): v for k, v in swaps.items()}
    return {ch: low.get(col.lower(), col) for ch, col in palette.items()}


def mirror_rows(rows: Sequence[str]) -> list[str]:
    """Pixel rows facing the other way (every row reversed, padded to the widest)."""
    w = max((len(r) for r in rows), default=0)
    return [r.ljust(w, ".")[::-1] for r in rows]


def mirror_text(text: str) -> str:
    """Text art facing the other way: each line reversed, with ``/``, ``(``, ``<`` and the like
    turned round."""
    lines = text.split("\n")
    w = max(len(l) for l in lines)
    return "\n".join(l.ljust(w)[::-1].translate(MIRROR).rstrip() if len(lines) > 1 else
                     l[::-1].translate(MIRROR) for l in lines)


def compose(layers: Sequence[Look], index: int, mirrored: bool = False) -> tuple[list[str], dict[str, str]]:
    """The layers' frame ``index`` painted one over another: ``(rows, palette)`` ready for a
    :class:`~hearthglyph.engine.entities.Sprite`. A layer without that frame shows its last."""
    shown = [l for l in layers if l.visible]
    grid: dict[tuple[int, int], str] = {}
    for layer in shown:
        frame = layer.sheet[min(max(index, 0), len(layer.sheet) - 1)]
        for r, row in enumerate(frame):
            for c, ch in enumerate(row):
                if ch not in TRANSPARENT:
                    grid[(c + layer.dx, r + layer.dy)] = layer.palette[ch]
    if not grid:
        return [], {}
    x0 = min(0, min(c for c, _ in grid))
    y0 = min(0, min(r for _, r in grid))
    w = max(c for c, _ in grid) - x0 + 1
    h = max(r for _, r in grid) - y0 + 1
    keys: dict[str, str] = {}
    palette: dict[str, str] = {}
    rows = []
    for r in range(h):
        line = []
        for c in range(w):
            col = grid.get((c + x0, r + y0))
            if col is None:
                line.append(".")
                continue
            key = keys.get(col)
            if key is None:
                key = chr(0xE000 + len(keys))       # private-use characters: never clash
                keys[col] = key
                palette[key] = col
            line.append(key)
        rows.append("".join(line))
    return (mirror_rows(rows) if mirrored else rows), palette


class Animation:
    """Which clip an entity shows, chosen by rules, with its layers of art.

    :param clips: name → :class:`~hearthglyph.term.motion.Clip`. With ``layers``, a clip's
        frames are numbers into the layers' sheets; without, they're the text to show.
    :param layers: :class:`Look` layers, bottom first
    :param transitions: :class:`Transition` rules (or their data as dicts), checked in order;
        the first that applies and can interrupt the clip playing wins
    :param start: the first clip (default: the first one given)
    :param auto: fill in parameters from the entity each step: ``vx``, ``vy``, ``speed`` (across),
        and with a Body ``ground``, ``wall``, ``ceiling``, ``air_time``
    :param flip: face the way the entity moves across, mirroring the art
    :param on_event: ``fn(entity, name)`` for each frame event and ``"end:CLIP"``
    """

    def __init__(self, clips: dict[str, Clip], *, layers: Iterable[Look] | None = None,
                 transitions: Iterable["Transition | dict"] = (), start: str | None = None, auto: bool = True,
                 flip: bool = True, on_event: Callable[[Any, str], Any] | None = None):
        if not clips:
            raise HearthValueError("an animation needs at least one clip")
        self.layers: list[Look] = list(layers or [])
        self.transitions = [t if isinstance(t, Transition) else Transition.from_data(t) for t in transitions]
        for t in self.transitions:
            if t.to not in clips:
                raise RegistryError(f"a transition goes to {t.to!r}, which isn't a clip",
                                    hint=f"clips: {', '.join(clips)}")
        if start is not None and start not in clips:
            raise RegistryError(f"no clip called {start!r} to start with", hint=f"clips: {', '.join(clips)}")
        self.player = ClipPlayer(clips, start)
        self.auto = auto
        self.flip = flip
        self.on_event = on_event
        self.facing = 1                        # 1 right, -1 left
        self.params: dict[str, Any] = {}
        self.events: list[str] = []            # what happened in the latest step
        self._triggers: set[str] = set()
        self._version = 0
        self._cache: dict[tuple, tuple[list[str], dict[str, str]]] = {}

    # ---------------------------------------------------------------- control
    @property
    def state(self) -> str:
        """The clip playing."""
        return self.player.name

    @property
    def frame(self) -> Any:
        """The frame showing: a number into the sheets (or the text, without layers)."""
        return self.player.frame

    @property
    def finished(self) -> bool:
        """True once a one-off clip has played to its end."""
        return self.player.finished

    def set(self, **params: Any) -> "Animation":
        """Set parameters the transitions check (``anim.set(charging=True)``)."""
        self.params.update(params)
        return self

    def trigger(self, name: str) -> None:
        """Fire a one-off trigger for the next step's transitions (``"attack"``, ``"hurt"``)."""
        self._triggers.add(name)

    def play(self, name: str, restart: bool = False, force: bool = False) -> bool:
        """Switch clip straight away, bypassing the rules (see :meth:`ClipPlayer.play`)."""
        return self.player.play(name, restart, force)

    def face(self, direction: int) -> None:
        """Face right (1) or left (-1)."""
        if direction not in (1, -1):
            raise HearthValueError(f"facing is 1 (right) or -1 (left), got {direction!r}", value=direction)
        self.facing = direction

    # ----------------------------------------------------------------- layers
    def layer(self, name: str) -> Look | None:
        """The layer called ``name``, or None."""
        return next((l for l in self.layers if l.name == name), None)

    def equip(self, look: Look, above: str | None = None) -> None:
        """Put a layer on (replacing one of the same name in its place), on top or just
        ``above`` the layer named."""
        self._version += 1
        for i, l in enumerate(self.layers):
            if look.name and l.name == look.name:
                self.layers[i] = look
                return
        if above is not None:
            for i, l in enumerate(self.layers):
                if l.name == above:
                    self.layers.insert(i + 1, look)
                    return
            raise RegistryError(f"no layer called {above!r}", hint=f"layers: {', '.join(l.name for l in self.layers)}")
        self.layers.append(look)

    def unequip(self, name: str) -> Look | None:
        """Take a layer off; returns it (None if there was none)."""
        for i, l in enumerate(self.layers):
            if l.name == name:
                self._version += 1
                return self.layers.pop(i)
        return None

    def changed(self) -> None:
        """Say a layer's palette, sheet or visibility was changed in place (for the cache)."""
        self._version += 1

    def art(self) -> tuple[list[str], dict[str, str]]:
        """The current frame's pixel rows and palette, layers painted in order and facing right
        or left. Cached, so drawing many of the same costs little."""
        index = self.frame if isinstance(self.frame, int) else 0
        mirrored = self.flip and self.facing < 0
        key = (index, mirrored, self._version, tuple(l.visible for l in self.layers))
        found = self._cache.get(key)
        if found is None:
            if len(self._cache) > 256:
                self._cache.clear()
            found = self._cache[key] = compose(self.layers, index, mirrored)
        return found

    def text(self) -> str:
        """The current frame as text (clips without layers), facing the right way."""
        t = str(self.frame)
        return mirror_text(t) if self.flip and self.facing < 0 else t

    # ------------------------------------------------------------------- step
    def step(self, entity: Any, dt: float) -> list[str]:
        """Read the entity, apply the rules, move the clip on: what :func:`animate` does each step."""
        if self.auto and entity is not None:
            self._read(entity)
        if self.flip:
            vx = self.params.get("vx", 0.0)
            if isinstance(vx, (int, float)) and abs(vx) > 1e-6:
                self.facing = 1 if vx > 0 else -1
        current, finished = self.player.name, self.player.finished
        for t in self.transitions:
            if t.applies(self, current, finished, self._triggers):
                if self.player.play(t.to, restart=bool(t.trigger), force=t.force):
                    break
                # a more important clip is playing: the next rule may still apply
        self._triggers.clear()
        self.events = self.player.update(dt)
        if self.on_event is not None:
            for name in self.events:
                self.on_event(entity, name)
        return self.events

    def _read(self, entity: Any) -> None:
        from .entities import Velocity
        vel = entity.get(Velocity)
        if vel is not None:
            self.params.update(vx=vel.dx, vy=vel.dy, speed=abs(vel.dx))
        from .physics import Body
        body = entity.get(Body)
        if body is not None:
            self.params.update(ground=body.on_ground, wall=body.wall, ceiling=body.on_ceiling,
                               air_time=body.air_time)

    def __repr__(self) -> str:
        return f"Animation({self.state!r}, frame {self.frame!r}, facing {'right' if self.facing > 0 else 'left'})"


def animate(world: Any, dt: float) -> None:
    """The animation system: steps every :class:`Animation` and puts its frame on the entity's
    Sprite (made if it has none). Part of every World unless made with ``systems=False``."""
    from .entities import Sprite
    for e, anim in world.query(Animation):
        anim.step(e, dt)
        sp = e.get(Sprite)
        if sp is None:
            sp = Sprite()
            e.add(sp)
        if anim.layers:
            sp.pixels, sp.palette = anim.art()
        else:
            sp.glyph = anim.text()
