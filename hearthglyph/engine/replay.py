"""Replays and ghosts.

A :class:`Replay` records what a :class:`~hearthglyph.engine.loop.GameScene` saw at each step:
the keys held, pressed and released, the events passed to ``defer``, and the random seed. Played
back into a fresh scene, the game runs exactly as it did, because its logic runs in fixed steps
and its randomness comes from ``scene.rng``::

    replay = scene.record()                 # at the start of a run
    ...
    scene.stop_recording().save("run.replay")

    again = MyGame()                         # a fresh game
    again.play(Replay.load("run.replay"))   # its keys come from the replay until it ends

A *ghost* is lighter: the path a character took, step by step, with its animation frame, drawn
faded beside the player (a best lap, a friend's run)::

    track = GhostTrack.recording(world, hero)          # records every world step
    ...
    keep_best(store, "ghost-level1", track)            # saved if it was faster
    best = GhostTrack.from_data(store.load("ghost-level1"))
    spawn_ghost(world, best, layers=hero[Animation].layers)

Files are JSON, written safely (the old file stays until the new one is complete).
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path
from typing import Any, Sequence

from ..errors import CorruptSaveError, HearthValueError, StorageError
from ..term.chroma import mix
from ..term.held import KeyFrame
from ..term.keys import Key, KeyRelease, Mouse
from ..term.store import atomic_write

FORMAT = "hearthglyph-replay"
GHOST_FORMAT = "hearthglyph-ghost"
VERSION = 1
DIGEST_EVERY = 60        # steps between state digests (one a second at 60 steps a second)


def _read_json(path: Any, kind: str) -> dict:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise StorageError(f"couldn't read {path.name}", cause=e, path=str(path)) from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise CorruptSaveError(f"{path.name} isn't valid JSON", cause=e, path=str(path)) from e
    if not isinstance(data, dict):
        raise CorruptSaveError(f"{path.name} isn't a {kind}", path=str(path))
    return data


# ----------------------------------------------------------------------------------- events
def event_to_data(ev: Any) -> dict | None:
    """An input event as JSON-friendly data (None for kinds that aren't kept)."""
    if isinstance(ev, Key):
        d: dict[str, Any] = {"key": str(ev)}
        if ev.repeat:
            d["repeat"] = True
        return d
    if isinstance(ev, KeyRelease):
        return {"release": ev.name, "mods": ev.mods}
    if isinstance(ev, Mouse):
        return {"mouse": [ev.x, ev.y, ev.button, ev.action, ev.mods]}
    return None


def event_from_data(d: dict) -> Any:
    if "key" in d:
        k = Key.parse(d["key"])
        return Key(k.name, k.mods, k.text, bool(d.get("repeat")), k.base) if d.get("repeat") else k
    if "release" in d:
        return KeyRelease(str(d["release"]), int(d.get("mods", 0)))
    if "mouse" in d:
        x, y, button, action, mods = d["mouse"]
        return Mouse(int(x), int(y), str(button), str(action), int(mods))
    raise CorruptSaveError(f"an event in the replay isn't understood: {d!r}")


# ----------------------------------------------------------------------------------- replays
class Replay:
    """The input a game scene saw, step by step.

    :param seed: the scene's random seed when recording began
    :param rate: the scene's steps a second (a replay plays back only at the same rate)
    :param meta: anything else worth keeping (level, player, version of the game, the score)
    """

    def __init__(self, seed: int = 0, rate: float = 60.0, meta: dict | None = None):
        self.seed = int(seed)
        self.rate = float(rate)
        self.meta: dict = dict(meta or {})
        self.length = 0                                 # steps recorded
        self._ticks: list[int] = []                     # steps where something changed
        self._held: list[frozenset[str]] = []
        self._steps: dict[int, tuple[frozenset[str], frozenset[str], list]] = {}   # pressed, released, events
        self.digests: dict[int, str] = {}

    # ---------------------------------------------------------------- recording
    def add(self, tick: int, frame: KeyFrame, events: Sequence[Any] = (), digest: str | None = None) -> None:
        """Record step ``tick`` (counted from the start of the replay)."""
        if tick < self.length:
            raise HearthValueError(f"step {tick} is already recorded", hint="steps are added in order")
        if not self._held or self._held[-1] != frame.held:
            self._ticks.append(tick)
            self._held.append(frozenset(frame.held))
        kept = [d for d in (event_to_data(e) for e in events) if d is not None]
        if frame.pressed or frame.released or kept:
            self._steps[tick] = (frozenset(frame.pressed), frozenset(frame.released), kept)
        if digest is not None:
            self.digests[tick] = str(digest)
        self.length = tick + 1

    # ----------------------------------------------------------------- playing
    def frame(self, tick: int) -> KeyFrame:
        """The keys at step ``tick`` (held, pressed and released; held times are the scene's)."""
        i = bisect.bisect_right(self._ticks, tick) - 1
        held = self._held[i] if i >= 0 else frozenset()
        pressed, released, _ = self._steps.get(tick, (frozenset(), frozenset(), []))
        return KeyFrame(held, pressed, released)

    def events(self, tick: int) -> list[Any]:
        """The events deferred at step ``tick``."""
        return [event_from_data(d) for d in self._steps.get(tick, (None, None, []))[2]]

    @property
    def seconds(self) -> float:
        return self.length / self.rate if self.rate else 0.0

    # -------------------------------------------------------------------- files
    def to_data(self) -> dict:
        changes = [[t, sorted(h)] for t, h in zip(self._ticks, self._held)]
        steps = [[t, sorted(p), sorted(r), ev] for t, (p, r, ev) in sorted(self._steps.items())]
        return {"format": FORMAT, "version": VERSION, "seed": self.seed, "rate": self.rate, "length": self.length,
                "meta": self.meta, "held": changes, "steps": steps,
                "digests": [[t, d] for t, d in sorted(self.digests.items())]}

    @classmethod
    def from_data(cls, data: Any) -> "Replay":
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            raise CorruptSaveError("this isn't a hearthglyph replay")
        if data.get("version", 0) > VERSION:
            raise CorruptSaveError(f"this replay is from a newer hearthglyph (version {data.get('version')})")
        try:
            r = cls(int(data["seed"]), float(data["rate"]), data.get("meta") or {})
            for t, held in data["held"]:
                r._ticks.append(int(t))
                r._held.append(frozenset(held))
            for t, pressed, released, events in data["steps"]:
                for d in events:
                    event_from_data(d)                       # checked now, not mid-game
                r._steps[int(t)] = (frozenset(pressed), frozenset(released), list(events))
            r.digests = {int(t): str(d) for t, d in data.get("digests", [])}
            r.length = int(data["length"])
        except (KeyError, TypeError, ValueError) as e:
            raise CorruptSaveError("the replay is damaged", cause=e) from e
        if r._ticks != sorted(r._ticks) or (r._ticks and r._ticks[-1] >= max(r.length, 1)):
            raise CorruptSaveError("the replay's steps are out of order")
        return r

    def save(self, path: Any) -> Path:
        return atomic_write(Path(path), json.dumps(self.to_data(), separators=(",", ":")) + "\n")

    @classmethod
    def load(cls, path: Any) -> "Replay":
        """:raises StorageError: it can't be read  :raises CorruptSaveError: it isn't a replay"""
        return cls.from_data(_read_json(path, "replay"))

    def __repr__(self) -> str:
        return f"Replay({self.length} steps, {self.seconds:.1f} s, seed {self.seed})"


# ------------------------------------------------------------------------------------ ghosts
class GhostTrack:
    """Where a character was at each step, and how it looked: its position, its animation frame
    (a number into its layers, or its text) and which way it faced.

    :param rate: steps a second of the world it was recorded in
    """

    def __init__(self, rate: float = 60.0, meta: dict | None = None):
        self.rate = float(rate)
        self.meta: dict = dict(meta or {})
        self.points: list[tuple[float, float]] = []
        self._looks: list[tuple[int, Any, int]] = []    # (step, frame, facing) when they change
        self._look_steps: list[int] = []

    @classmethod
    def recording(cls, world: Any, entity: Any, rate: float = 60.0, meta: dict | None = None) -> "GhostTrack":
        """A track that records ``entity`` after every step of ``world`` (stop with :meth:`stop`)."""
        track = cls(rate, meta)
        track._world, track._entity = world, entity

        def ghost_recorder(w, dt):
            if entity.alive:
                track.record(entity)
        track._system = ghost_recorder
        world.add_system(ghost_recorder, 97, f"ghost recorder {id(track)}")
        return track

    def stop(self) -> "GhostTrack":
        """Stop recording (after :meth:`recording`). Returns itself."""
        world = getattr(self, "_world", None)
        if world is not None:
            world.remove_system(self._system)
            self._world = None
        return self

    def record(self, entity: Any) -> None:
        """Add one step: where ``entity`` is and how it looks now."""
        from .animation import Animation
        from .entities import Position, Sprite
        pos = entity[Position]
        self.points.append((round(pos.x, 4), round(pos.y, 4)))
        anim = entity.get(Animation)
        if anim is not None:
            look = (anim.frame if anim.layers else anim.text(), anim.facing)
        else:
            sp = entity.get(Sprite)
            look = (sp.glyph if sp is not None else "", 1)
        if not self._looks or self._looks[-1][1:] != look:
            self._looks.append((len(self.points) - 1, *look))
            self._look_steps.append(len(self.points) - 1)

    def __len__(self) -> int:
        return len(self.points)

    @property
    def seconds(self) -> float:
        """How long the run took."""
        return len(self.points) / self.rate if self.rate else 0.0

    def at(self, step: int) -> tuple[float, float, Any, int]:
        """``(x, y, frame, facing)`` at a step (the last one after the end)."""
        if not self.points:
            raise HearthValueError("the ghost track is empty")
        step = max(0, min(step, len(self.points) - 1))
        x, y = self.points[step]
        i = bisect.bisect_right(self._look_steps, step) - 1
        _, frame, facing = self._looks[max(i, 0)] if self._looks else (0, 0, 1)
        return x, y, frame, facing

    def faster_than(self, other: "GhostTrack | None") -> bool:
        """True if this run took fewer steps than ``other`` (or there is no other)."""
        return other is None or len(self) < len(other)

    def to_data(self) -> dict:
        return {"format": GHOST_FORMAT, "version": VERSION, "rate": self.rate, "meta": self.meta,
                "points": [list(p) for p in self.points], "looks": [list(l) for l in self._looks]}

    @classmethod
    def from_data(cls, data: Any) -> "GhostTrack":
        if not isinstance(data, dict) or data.get("format") != GHOST_FORMAT:
            raise CorruptSaveError("this isn't a hearthglyph ghost")
        try:
            g = cls(float(data["rate"]), data.get("meta") or {})
            g.points = [(float(x), float(y)) for x, y in data["points"]]
            g._looks = [(int(s), f, int(face)) for s, f, face in data["looks"]]
            g._look_steps = [s for s, _, _ in g._looks]
        except (KeyError, TypeError, ValueError) as e:
            raise CorruptSaveError("the ghost is damaged", cause=e) from e
        return g

    def save(self, path: Any) -> Path:
        return atomic_write(Path(path), json.dumps(self.to_data(), separators=(",", ":")) + "\n")

    @classmethod
    def load(cls, path: Any) -> "GhostTrack":
        return cls.from_data(_read_json(path, "ghost"))

    def __repr__(self) -> str:
        return f"GhostTrack({len(self)} steps, {self.seconds:.2f} s)"


def fade_palette(palette: dict[str, str], amount: float = 0.6, toward: str = "#101418") -> dict[str, str]:
    """A palette blended ``amount`` of the way toward ``toward`` (the background): ghostly."""
    if not 0 <= amount <= 1:
        raise HearthValueError(f"amount must be 0 to 1, got {amount!r}", value=amount)
    return {ch: mix(col, toward, amount) for ch, col in palette.items()}


class Ghost:
    """The part that makes an entity follow a :class:`GhostTrack` (see :func:`spawn_ghost`)."""

    def __init__(self, track: GhostTrack, layers: Sequence[Any] = (), loop: bool = False):
        self.track = track
        self.layers = list(layers)
        self.loop = loop
        self.step = 0
        self.done = False


def ghosts(world: Any, dt: float) -> None:
    """The ghost system: moves each ghost one step along its track and shows its frame."""
    from .animation import compose, mirror_text
    from .entities import Position, Sprite
    for e, ghost in world.query(Ghost):
        track = ghost.track
        if not len(track):
            continue
        if ghost.step >= len(track):
            if ghost.loop:
                ghost.step = 0
            else:
                ghost.done = True
        x, y, frame, facing = track.at(ghost.step)
        pos = e.get(Position)
        if pos is None:
            e.add(Position(x, y))
        elif ghost.step == 0:
            pos.jump(x, y)
        else:
            pos.x, pos.y = x, y
        sp = e.get(Sprite)
        if ghost.layers and isinstance(frame, int):
            sp.pixels, sp.palette = compose(ghost.layers, frame, facing < 0)
        else:
            sp.glyph = str(frame) if facing > 0 else mirror_text(str(frame))
        if not ghost.done:
            ghost.step += 1


def spawn_ghost(world: Any, track: GhostTrack, layers: Sequence[Any] = (), *, fade: float = 0.6,
                style: str = "#6a7480", loop: bool = False, depth: int = -1) -> Any:
    """An entity that replays ``track``, drawn faded behind the live characters.

    :param layers: the character's :class:`~hearthglyph.engine.animation.Look` layers (their
        palettes are faded); without, text frames are drawn in ``style``
    :param loop: start again from the beginning when the run ends
    """
    from .animation import Look
    from .entities import Sprite
    faded = [Look(l.sheet, fade_palette(l.palette, fade), name=l.name, dx=l.dx, dy=l.dy, visible=l.visible)
             for l in layers]
    if "ghosts" not in world.systems:
        world.add_system(ghosts, 96, "ghosts")
    x, y, _, _ = track.at(0)
    from .entities import Position
    return world.spawn(Position(x, y), Sprite(style=style, depth=depth), Ghost(track, faded, loop), tags=("ghost",))


def keep_best(store: Any, name: str, track: GhostTrack) -> bool:
    """Save ``track`` in a :class:`~hearthglyph.term.store.Store` under ``name`` if it's faster
    than the one kept there (or there's none). True if it was saved."""
    kept = store.load(name, default=None)
    try:
        old = GhostTrack.from_data(kept) if kept else None
    except CorruptSaveError:
        old = None                                       # a damaged ghost is beaten by any run
    if not track.faster_than(old):
        return False
    store.save(name, track.to_data())
    return True
