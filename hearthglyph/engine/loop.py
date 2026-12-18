"""A fixed-timestep game loop: game logic at a steady rate, drawing as smooth as the frame rate allows.

Games behave the same whatever the frame rate when their logic runs in equal steps. A jump is
as high at 20 frames a second as at 144, a replay plays back exactly, and two computers agree.
:class:`FixedStep` turns the uneven time between frames into whole steps of ``1 / rate``
seconds and keeps what's left over; :attr:`FixedStep.alpha` says how far the next step has got,
so drawing can blend the last two states (:class:`Smooth`) instead of jumping between them.

Most games subclass :class:`GameScene`::

    from hearthglyph.engine import GameScene

    class Ball(GameScene):
        rate = 60                              # logic steps a second

        def __init__(self):
            self.pos = self.smooth(10.0, 2.0)  # remembered between steps, blended when drawn
            self.vy = 0.0

        def fixed_update(self, dt):            # always 1/60 s
            self.vy += 30 * dt
            x, y = self.pos.value
            self.pos.set(x, y + self.vy * dt)

        def draw(self, s):
            x, y = self.pos.at(self.alpha)     # between the last two steps
            s.text(round(x), round(y), "●")

Keys and clicks can be held back to the start of the next step with :meth:`GameScene.defer`,
so input lands on a step number (:attr:`GameScene.tick`) rather than somewhere between steps:
that is what lets a replay put the same input on the same step. ``app.speed`` and headless
``app.step(dt)`` work as for any scene, so slow motion, recordings and tests follow the same steps.
"""
from __future__ import annotations

import random as _random
from typing import Any, Callable, Iterator

from ..errors import HearthValueError, StateError
from ..term.app import Scene
from ..term.held import KeyFrame
from ..term.keys import Event

NO_KEYS = KeyFrame()
_DIGEST_EVERY = 60

EPSILON = 1e-9         # seconds: a step that is due within this is due (1/30 + 1/30 is two 1/60 steps)
MAX_RATE = 1000


def _number(value: Any, name: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise HearthValueError(f"{name} must be a number from {low:g} to {high:g}, got {value!r}", value=value)
    return float(value)


def _count(value: Any, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise HearthValueError(f"{name} must be a whole number from {low} to {high}, got {value!r}", value=value)
    return value


class FixedStep:
    """Turns frame times into whole logic steps of ``1 / rate`` seconds.

    :param rate: logic steps a second (1 to 1000)
    :param max_steps: most steps run for one frame. A slow frame (a stall, a breakpoint, the
        laptop waking up) would otherwise ask for so many steps that the next frame is slow too;
        time beyond this is dropped (counted in :attr:`dropped`) and the game slows down instead.

    ::

        clock = FixedStep(rate=50)
        for tick in clock.steps(frame_seconds):
            world.step(clock.dt)
        draw(world, clock.alpha)
    """

    def __init__(self, rate: float = 60, max_steps: int = 8):
        self.rate = _number(rate, "rate", 1, MAX_RATE)
        self.max_steps = _count(max_steps, "max_steps", 1, 10_000)
        self.dt = 1.0 / self.rate
        self.reset()

    def reset(self) -> None:
        """Back to step 0 with nothing carried over."""
        self.tick = 0               # steps run so far
        self.carry = 0.0            # seconds waiting for the next step (less than dt)
        self.dropped = 0.0          # seconds thrown away by max_steps
        self.last_steps = 0         # steps run for the latest frame

    @property
    def time(self) -> float:
        """Logic time in seconds: :attr:`tick` steps of :attr:`dt`."""
        return self.tick * self.dt

    @property
    def alpha(self) -> float:
        """How far the next step has got, from 0 (just stepped) to below 1: the blend for drawing."""
        return min(max(self.carry / self.dt, 0.0), 1.0 - 1e-12)

    def steps(self, elapsed: float) -> Iterator[int]:
        """Add ``elapsed`` seconds and yield the number of each step that is now due.

        Run one step of the game for each number yielded; :attr:`tick` moves on after it.
        Stopping early (``break``) leaves the steps not run for the next frame."""
        if isinstance(elapsed, bool) or not isinstance(elapsed, (int, float)) or elapsed != elapsed or elapsed < 0:
            raise HearthValueError(f"elapsed time must be a number of seconds, 0 or more, got {elapsed!r}",
                                   value=elapsed)
        self.carry += elapsed
        self.last_steps = 0
        while self.carry + EPSILON >= self.dt:
            if self.last_steps >= self.max_steps:
                whole = int((self.carry + EPSILON) / self.dt)     # steps' worth (55 not 54.9999)
                keep = max(0.0, self.carry - whole * self.dt)
                self.dropped += self.carry - keep
                self.carry = keep
                break
            yield self.tick
            self.carry = max(0.0, self.carry - self.dt)
            self.tick += 1
            self.last_steps += 1

    def run(self, elapsed: float, step: Callable[[float], Any]) -> int:
        """Add ``elapsed`` seconds and call ``step(dt)`` once for each step due. Returns how many ran."""
        for _ in self.steps(elapsed):
            step(self.dt)
        return self.last_steps

    def __repr__(self) -> str:
        return f"FixedStep(rate={self.rate:g}, tick={self.tick}, alpha={self.alpha:.2f})"


class Smooth:
    """A value changed in logic steps and drawn between them.

    It keeps the value from before the latest step (:attr:`prev`) and after it (:attr:`value`);
    :meth:`at` blends the two. It holds one number or several (a position ``x, y``)::

        pos = Smooth(0.0, 0.0)
        pos.save()                 # at the start of each step (GameScene does this for you)
        pos.set(1.0, 0.5)          # moved during the step
        pos.at(0.5)                # (0.5, 0.25) when drawn halfway to the next step
        pos.jump(40.0, 3.0)        # a teleport: no sliding across the screen
    """

    __slots__ = ("_prev", "_cur")

    def __init__(self, *values: float):
        if not values:
            raise HearthValueError("Smooth needs at least one number", hint="Smooth(0.0) or Smooth(x, y)")
        self._cur = self._check(values)
        self._prev = self._cur

    def _check(self, values: tuple) -> tuple[float, ...]:
        if len(values) == 1 and isinstance(values[0], (tuple, list)):
            values = tuple(values[0])
        if getattr(self, "_cur", None) is not None and len(values) != len(self._cur):
            raise HearthValueError(f"this Smooth holds {len(self._cur)} numbers, got {len(values)}", value=values)
        for v in values:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise HearthValueError(f"Smooth holds numbers, got {v!r}", value=v)
        return tuple(float(v) for v in values)

    @staticmethod
    def _out(values: tuple[float, ...]) -> "float | tuple[float, ...]":
        return values[0] if len(values) == 1 else values

    @property
    def value(self) -> "float | tuple[float, ...]":
        """The value after the latest step (a number, or a tuple for several)."""
        return self._out(self._cur)

    @property
    def prev(self) -> "float | tuple[float, ...]":
        """The value before the latest step."""
        return self._out(self._prev)

    @property
    def x(self) -> float:
        return self._cur[0]

    @property
    def y(self) -> float:
        if len(self._cur) < 2:
            raise HearthValueError("this Smooth holds one number: it has no y")
        return self._cur[1]

    def set(self, *values: float) -> None:
        """The new value; drawing slides to it from the value before this step."""
        self._cur = self._check(values)

    def move(self, *deltas: float) -> None:
        """Add to the value (``pos.move(dx, dy)``)."""
        d = self._check(deltas)
        self._cur = tuple(a + b for a, b in zip(self._cur, d))

    def jump(self, *values: float) -> None:
        """Set the value with no blending from the old one (teleports, respawns, a new level)."""
        self._cur = self._check(values)
        self._prev = self._cur

    def save(self) -> None:
        """Remember the current value as the one before the next step."""
        self._prev = self._cur

    def at(self, alpha: float) -> "float | tuple[float, ...]":
        """The value drawn ``alpha`` of the way from :attr:`prev` to :attr:`value` (0 to 1)."""
        k = min(max(float(alpha), 0.0), 1.0)
        return self._out(tuple(a + (b - a) * k for a, b in zip(self._prev, self._cur)))

    def __repr__(self) -> str:
        return f"Smooth({', '.join(f'{v:g}' for v in self._cur)})"


class GameScene(Scene):
    """A scene whose game logic runs in fixed steps, drawn smoothly between them.

    Override :meth:`fixed_update` for the game's logic (called ``rate`` times a second of game
    time, always with the same ``dt``), :meth:`draw` to draw using :attr:`alpha`, and
    :meth:`on_input` for keys and clicks passed to :meth:`defer`. Values made with
    :meth:`smooth` are saved before every step for you.

    Each step starts by taking :attr:`keys`: a :class:`~hearthglyph.term.held.KeyFrame` of
    the keys held, and those pressed and released since the step before (so a tap between two
    steps still counts). Opening a game scene asks the terminal for key releases.

    Class settings: ``rate`` (steps a second, default 60) and ``max_steps`` (most steps for one
    frame, default 8). Set :attr:`paused` to stop the steps; drawing carries on.
    """

    rate: float = 60
    max_steps: int = 8
    animated = True
    key_releases = True

    # State is made on first use, so subclasses needn't call super().__init__().
    def _state(self) -> dict:
        st = self.__dict__.get("_game_state")
        if st is None:
            st = self.__dict__["_game_state"] = {
                "loop": FixedStep(self.rate, self.max_steps), "smooth": [], "pending": [], "paused": False,
                "keys": NO_KEYS, "scale": 1.0, "raw": NO_KEYS, "since": {}, "seed": None, "rng": None,
                "recording": [], "replay": None, "replay_start": 0, "desync": None}
        return st

    # ------------------------------------------------------------ randomness
    @property
    def seed(self) -> int:
        """The seed of :attr:`rng` (chosen at random the first time it's needed, unless set)."""
        st = self._state()
        if st["seed"] is None:
            st["seed"] = _random.SystemRandom().randrange(2 ** 31)
        return st["seed"]

    @seed.setter
    def seed(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise HearthValueError(f"a seed is a whole number, got {value!r}", value=value)
        st = self._state()
        st["seed"], st["rng"] = value, None

    @property
    def rng(self) -> _random.Random:
        """The game's random numbers, from :attr:`seed`. Use it (not the ``random`` module) for
        anything that changes the game, so replays play back the same."""
        st = self._state()
        if st["rng"] is None:
            st["rng"] = _random.Random(self.seed)
        return st["rng"]

    # --------------------------------------------------------------- replays
    def record(self, meta: dict | None = None) -> Any:
        """Start recording a :class:`~hearthglyph.engine.replay.Replay` from the next step.
        Returns it; it fills as the game runs."""
        from .replay import Replay
        rep = Replay(self.seed, self.loop.rate, meta)
        rep._start = self.loop.tick
        self._state()["recording"].append(rep)
        return rep

    def stop_recording(self, replay: Any = None) -> Any:
        """Stop recording (the latest replay, or the one given) and return it."""
        recs = self._state()["recording"]
        if not recs:
            raise StateError("nothing is being recorded", hint="scene.record() starts a replay")
        rep = replay if replay is not None else recs[-1]
        recs.remove(rep)
        return rep

    @property
    def recording(self) -> bool:
        return bool(self._state()["recording"])

    def play(self, replay: Any) -> None:
        """Play ``replay`` back: from the next step, keys and deferred events come from it
        instead of the player, and :attr:`rng` starts again from its seed. Start it on a fresh
        game, as the recording was. :meth:`on_replay_end` is called when it runs out."""
        st = self._state()
        if abs(replay.rate - self.loop.rate) > 1e-9:
            raise HearthValueError(f"this replay was recorded at {replay.rate:g} steps a second, the game runs at "
                                   f"{self.loop.rate:g}", value=replay.rate)
        self.seed = replay.seed
        st["replay"], st["replay_start"], st["desync"] = replay, self.loop.tick, None
        st["raw"], st["since"], st["pending"] = NO_KEYS, {}, []

    @property
    def replaying(self) -> bool:
        """True while a replay is playing back."""
        return self._state()["replay"] is not None

    @property
    def desync(self) -> int | None:
        """The first step (of the replay) where :meth:`digest` didn't match the recording, if any."""
        return self._state()["desync"]

    def stop_replay(self) -> None:
        """Stop playing back; the player has the keys again."""
        st = self._state()
        if st["replay"] is not None:
            st["replay"] = None
            self.on_replay_end()

    def digest(self) -> str | None:
        """A short summary of the game's state (positions, health, score) for checking that a
        replay plays back the same. None (the default) skips the check."""
        return None

    def on_replay_end(self) -> None:
        """Called when a replay has played to its end (or was stopped)."""

    def _keys_for_step(self, raw: KeyFrame) -> KeyFrame:
        """The step's keys, with held times counted in steps (the same live and in a replay)."""
        st = self._state()
        tick, since = st["loop"].tick, st["since"]
        for n in list(since):
            if n not in raw.held:
                del since[n]
        for n in raw.held:
            since.setdefault(n, tick)
        dt = st["loop"].dt
        times = tuple(sorted((n, (tick - since[n]) * dt) for n in raw.held))
        return KeyFrame(raw.held, raw.pressed, raw.released, times)

    @property
    def keys(self) -> KeyFrame:
        """The keys at the start of this step: ``"right" in self.keys``, ``self.keys.tapped("up")``,
        ``self.keys.axis("left", "right")``, ``self.keys.let_go("space")``."""
        return self._state()["keys"]

    @property
    def loop(self) -> FixedStep:
        """The scene's :class:`FixedStep` (its ``tick``, ``dt``, ``alpha``, ``dropped``)."""
        return self._state()["loop"]

    @property
    def tick(self) -> int:
        """Steps run so far: the step number the next :meth:`fixed_update` will get."""
        return self.loop.tick

    @property
    def alpha(self) -> float:
        """How far the next step has got (0 to below 1): pass it to :meth:`Smooth.at` when drawing.
        While paused it's 1, so drawing shows the latest step exactly (stepping frame by frame)."""
        return 1.0 if self.paused else self.loop.alpha

    @property
    def time_scale(self) -> float:
        """How fast game time runs against real time: 1 normal, 0.25 slow motion, 2 double.
        The steps stay the same size, so slow motion plays exactly the same game; only this scene
        is affected (``app.speed`` changes the whole app)."""
        return self._state()["scale"]

    @time_scale.setter
    def time_scale(self, value: float) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= 16:
            raise HearthValueError(f"time_scale must be above 0 and at most 16, got {value!r}", value=value)
        self._state()["scale"] = float(value)

    @property
    def game_time(self) -> float:
        """Seconds of game logic run: ``tick / rate``. Doesn't move while paused."""
        return self.loop.time

    @property
    def paused(self) -> bool:
        return self._state()["paused"]

    @paused.setter
    def paused(self, value: bool) -> None:
        self._state()["paused"] = bool(value)

    def smooth(self, *values: float) -> Smooth:
        """A :class:`Smooth` value that is saved before every step."""
        sm = Smooth(*values)
        self._state()["smooth"].append(sm)
        return sm

    def forget(self, value: Smooth) -> None:
        """Stop saving a value made with :meth:`smooth` (an entity that's gone)."""
        lst = self._state()["smooth"]
        if value in lst:
            lst.remove(value)

    def defer(self, event: Event) -> None:
        """Hold an event back for :meth:`on_input` at the start of the next step."""
        self._state()["pending"].append(event)

    def update(self, dt: float) -> None:
        """Runs the steps due for ``dt`` seconds (already scaled by ``app.speed``, and scaled again
        by :attr:`time_scale`)."""
        st = self._state()
        if st["paused"]:
            return
        held = getattr(getattr(self, "app", None), "held", None)
        for tick in st["loop"].steps(dt * st["scale"]):
            replay = st["replay"]
            if replay is not None:
                at = tick - st["replay_start"]
                raw, events = replay.frame(at), replay.events(at)
                st["pending"] = []                            # the player's keys wait
            else:
                if held is not None:
                    st["raw"] = held.frame(st["raw"])
                raw, events = st["raw"], st["pending"]
                st["pending"] = []
            st["keys"] = self._keys_for_step(raw)
            for sm in st["smooth"]:
                sm.save()
            for ev in events:
                self.on_input(ev)
            self.fixed_update(st["loop"].dt)
            self._after_step(tick, events)

    def _after_step(self, tick: int, events: list) -> None:
        st = self._state()
        recs, replay = st["recording"], st["replay"]
        if recs:
            for rep in recs:
                at = tick - rep._start
                digest = self.digest() if at % _DIGEST_EVERY == 0 else None
                rep.add(at, st["keys"], events, digest)
        if replay is not None:
            at = tick - st["replay_start"]
            want = replay.digests.get(at)
            if want is not None and st["desync"] is None and self.digest() != want:
                st["desync"] = at
            if at + 1 >= replay.length:
                self.stop_replay()

    def step_once(self) -> None:
        """Run exactly one step now, paused or not (for stepping frame by frame)."""
        st = self._state()
        loop = st["loop"]
        carry, paused, scale = loop.carry, st["paused"], st["scale"]
        st["paused"], st["scale"] = False, 1.0
        loop.carry = loop.dt
        try:
            self.update(0.0)
        finally:
            loop.carry = carry
            st["paused"], st["scale"] = paused, scale

    def fixed_update(self, dt: float) -> None:
        """One step of game logic; ``dt`` is always ``1 / rate``."""

    def on_input(self, event: Event) -> None:
        """An event passed to :meth:`defer`, delivered at the start of a step (before :meth:`fixed_update`)."""
