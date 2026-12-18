"""Scripted sequences: cutscenes and boss patterns written as plain functions that wait, an event
bus, and timers on game time.

A *script* is a generator function. Each ``yield`` says what to wait for, and the script carries
on from there when it's done. A :class:`Director` runs scripts on the game's own steps, so they
stop when the game pauses and play the same way every time::

    from hearthglyph.engine.script import Director, wait, walk_to, say, pan_to, wait_for, together

    def opening(d, hero, warden, camera):
        yield walk_to(hero, 12)                          # walks there (and animates) under physics
        yield say("Who goes there?", who=warden)         # a bubble until advance() (a key press)
        yield pan_to(camera, 30, 4, 1.5)                  # show the gate
        d.events.emit("gate_opens")
        yield wait(0.5)
        yield together(say("Go on, then.", who=warden, seconds=2), walk_to(hero, 20))

    def boss(d, turret):
        while True:                                      # a pattern: runs until stopped
            for angle in range(0, 360, 30):
                d.events.emit("fire", source=turret, angle=angle)
                yield wait(0.1)
            yield wait_for("turret_cooled")              # an event from elsewhere in the game

    director = Director().attach(world)                  # runs inside each world step
    director.start(opening, hero, warden, camera, name="opening")
    director.events.on("gate_opens", lambda: tiles.set(30, 4, None))

A script may also yield a number of seconds (``yield 1.5``), ``None`` (the next step), another
generator (run it to its end; its ``return`` value comes back), a :class:`Task` (wait for it), or
any :class:`Command`.
"""
from __future__ import annotations

import inspect
import math
from typing import Any, Callable, Generator

from ..errors import HearthValueError, StateError
from ..term.anim import ease as _ease
from ..term.textfx import EffectText, parse_effects
from ..term.buffer import Surface
from ..term.layout import Rect

MAX_CHAIN = 1000           # commands finished in one step before a script is thought stuck


# ----------------------------------------------------------------------------- the event bus
class Bus:
    """Named events between parts of a game that don't know each other.

    ``on("coin", fn)`` calls ``fn(**data)`` for every ``emit("coin", value=5)``; ``on("*", fn)``
    hears everything as ``fn(name, data)``. :meth:`post` queues an event for the next
    :meth:`flush` (the director flushes at the start of each step), so whatever posts it finishes
    its own work first.
    """

    def __init__(self):
        self._handlers: dict[str, list[Callable]] = {}
        self._queue: list[tuple[str, dict]] = []
        self.emitted = 0

    def on(self, name: str, fn: Callable) -> Callable[[], None]:
        """Call ``fn`` on each ``name`` event. Returns a function that stops it."""
        if not isinstance(name, str) or not name:
            raise HearthValueError(f"an event needs a name, got {name!r}", value=name)
        if not callable(fn):
            raise HearthValueError(f"a handler is a function, got {fn!r}", value=fn)
        self._handlers.setdefault(name, []).append(fn)
        return lambda: self.off(name, fn)

    def once(self, name: str, fn: Callable) -> Callable[[], None]:
        """Call ``fn`` on the next ``name`` event only."""
        def one(*args, **data):
            self.off(name, one)
            return fn(*args, **data)
        return self.on(name, one)

    def off(self, name: str, fn: Callable) -> bool:
        """Stop calling ``fn`` for ``name``; False if it wasn't."""
        fns = self._handlers.get(name)
        if fns and fn in fns:
            fns.remove(fn)
            return True
        return False

    def emit(self, name: str, **data: Any) -> int:
        """Call every handler for ``name`` now, in the order they were added. Returns how many."""
        self.emitted += 1
        called = 0
        for fn in list(self._handlers.get(name, ())):
            fn(**data)
            called += 1
        for fn in list(self._handlers.get("*", ())):
            fn(name, data)
            called += 1
        return called

    def post(self, name: str, **data: Any) -> None:
        """Queue an event for the next :meth:`flush`."""
        self._queue.append((name, data))

    def flush(self) -> int:
        """Deliver queued events (including any posted while delivering). Returns how many."""
        n = 0
        while self._queue and n < 10_000:
            name, data = self._queue.pop(0)
            self.emit(name, **data)
            n += 1
        return n

    def handlers(self, name: str) -> int:
        return len(self._handlers.get(name, ()))


# ---------------------------------------------------------------------------------- commands
class Command:
    """Something a script waits for. :meth:`start` once, then :meth:`update` each step until it
    returns True; :attr:`result` is what the ``yield`` gives back; :meth:`stop` if cancelled."""
    result: Any = None

    def start(self, director: "Director") -> None:
        pass

    def update(self, director: "Director", dt: float) -> bool:
        return True

    def stop(self, director: "Director") -> None:
        pass


class _Wait(Command):
    def __init__(self, seconds: float):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds < 0 or seconds != seconds:
            raise HearthValueError(f"wait needs seconds, 0 or more, got {seconds!r}", value=seconds)
        self.left = float(seconds)

    def update(self, director, dt):
        self.left -= dt
        return self.left <= 1e-9


class _NextStep(Command):
    def __init__(self):
        self.seen = False

    def update(self, director, dt):
        done, self.seen = self.seen, True
        return done


def wait(seconds: float) -> Command:
    """Wait this many seconds of game time."""
    return _Wait(seconds)


def next_step() -> Command:
    """Wait until the next step (``yield None`` does the same)."""
    return _NextStep()


class _Until(Command):
    def __init__(self, test: Callable[[], Any], timeout: float | None):
        if not callable(test):
            raise HearthValueError(f"wait_until needs a function, got {test!r}", value=test)
        self.test, self.left = test, timeout

    def update(self, director, dt):
        if self.left is not None:
            self.left -= dt
        value = self.test()
        if value:
            self.result = value
            return True
        return self.left is not None and self.left <= 0


def wait_until(test: Callable[[], Any], timeout: float | None = None) -> Command:
    """Wait until ``test()`` is true (its value comes back), or ``timeout`` seconds (then None)."""
    return _Until(test, timeout)


class _For(Command):
    def __init__(self, name: str, where: Callable[..., bool] | None, timeout: float | None):
        self.name, self.where, self.left = name, where, timeout
        self.got: dict | None = None
        self._off: Callable | None = None

    def start(self, director):
        def heard(**data):
            if self.got is None and (self.where is None or self.where(**data)):
                self.got = data
        self._off = director.events.on(self.name, heard)

    def update(self, director, dt):
        if self.got is not None:
            self.result = self.got
            self.stop(director)
            return True
        if self.left is not None:
            self.left -= dt
            if self.left <= 0:
                self.stop(director)
                return True
        return False

    def stop(self, director):
        if self._off is not None:
            self._off()
            self._off = None


def wait_for(name: str, where: Callable[..., bool] | None = None, timeout: float | None = None) -> Command:
    """Wait for an event (heard from the moment of waiting); the yield gives its data as a dict.
    ``where(**data)`` picks which; after ``timeout`` seconds the yield gives None."""
    return _For(name, where, timeout)


class _Call(Command):
    def __init__(self, fn: Callable, args: tuple, kw: dict):
        self.fn, self.args, self.kw = fn, args, kw

    def start(self, director):
        self.result = self.fn(*self.args, **self.kw)


def call(fn: Callable, *args: Any, **kw: Any) -> Command:
    """Call ``fn(*args, **kw)`` and carry on at once (its return value comes back)."""
    if not callable(fn):
        raise HearthValueError(f"call needs a function, got {fn!r}", value=fn)
    return _Call(fn, args, kw)


def emit(name: str, **data: Any) -> Command:
    """Send an event on the director's bus and carry on at once."""
    return _Emit(name, data)


class _Emit(Command):
    def __init__(self, name, data):
        self.name, self.data = name, data

    def start(self, director):
        self.result = director.events.emit(self.name, **self.data)


class _MoveTo(Command):
    def __init__(self, entity, x, y, seconds, speed, ease):
        self.e, self.x, self.y = entity, float(x), float(y)
        self.seconds, self.speed, self.ease = seconds, speed, _ease(ease)
        if seconds is None and speed is None:
            raise HearthValueError("move_to needs seconds= or speed=")
        if seconds is not None and seconds < 0 or speed is not None and speed <= 0:
            raise HearthValueError("seconds can't be negative and speed must be above 0")

    def start(self, director):
        from .entities import Position
        self.t = 0.0
        if _gone(self.e):
            self.sx = self.sy = self.length = 0.0
            return
        pos = self.e[Position]
        self.sx, self.sy = pos.x, pos.y
        dist = math.hypot(self.x - self.sx, self.y - self.sy)
        self.length = self.seconds if self.seconds is not None else dist / self.speed

    def update(self, director, dt):
        from .entities import Position
        if _gone(self.e):                             # destroyed on the way: the move ends there
            return True
        pos = self.e[Position]
        self.t += dt
        k = 1.0 if self.length <= 0 else min(1.0, self.t / self.length)
        e = self.ease(k)
        pos.x, pos.y = self.sx + (self.x - self.sx) * e, self.sy + (self.y - self.sy) * e
        if k >= 1.0:
            pos.x, pos.y = self.x, self.y
            return True
        return False


def move_to(entity: Any, x: float, y: float, seconds: float | None = None, speed: float | None = None,
            ease: "str | Callable" = "in_out_sine") -> Command:
    """Glide an entity's position to ``x, y`` over ``seconds`` (or at ``speed`` units a second),
    straight there through anything: flying things, objects in cutscenes. For characters that walk
    under physics, use :func:`walk_to`. If the entity is destroyed on the way, the move ends."""
    return _MoveTo(entity, x, y, seconds, speed, ease if seconds is not None else "linear")


def _gone(entity: Any) -> bool:
    """An entity that has been destroyed (things without ``alive`` never are)."""
    return getattr(entity, "alive", True) is False


class _WalkTo(Command):
    def __init__(self, entity, x, speed, stuck):
        if speed <= 0:
            raise HearthValueError(f"speed must be above 0, got {speed!r}", value=speed)
        self.e, self.x, self.speed, self.stuck = entity, float(x), float(speed), float(stuck)

    def start(self, director):
        self.still = 0.0
        self.last = None

    def update(self, director, dt):
        from .entities import Position, Velocity
        if _gone(self.e):
            self.result = False
            return True
        pos = self.e[Position]
        vel = self.e.get(Velocity) or self.e.add(Velocity()).get(Velocity)
        gap = self.x - pos.x
        if abs(gap) < 1e-6:
            vel.dx = 0.0
            pos.x = self.x
            self.result = True
            return True
        if self.last is not None and abs(pos.x - self.last) < 1e-6:
            self.still += dt                          # walking into a wall
            if self.still >= self.stuck:
                vel.dx = 0.0
                self.result = False
                return True
        else:
            self.still = 0.0
        self.last = pos.x
        step = self.speed * dt
        vel.dx = math.copysign(self.speed if abs(gap) > step else abs(gap) / dt if dt > 0 else 0.0, gap)
        return False

    def stop(self, director):
        from .entities import Velocity
        if _gone(self.e):
            return
        vel = self.e.get(Velocity)
        if vel is not None:
            vel.dx = 0.0


def walk_to(entity: Any, x: float, speed: float = 6.0, stuck: float = 0.5) -> Command:
    """Walk an entity across to ``x`` by setting its velocity, so physics, collisions and its
    animation all carry on as usual; it stops exactly there. Gives True when it arrives, False
    if it was stuck (against a wall) for ``stuck`` seconds or was destroyed on the way."""
    return _WalkTo(entity, x, speed, stuck)


class _Pan(Command):
    def __init__(self, camera, x, y, seconds, ease, then):
        self.camera, self.args = camera, (x, y, seconds, ease, then)
        self.arrived = False

    def start(self, director):
        x, y, seconds, ease, then = self.args

        def done():
            self.arrived = True
        self.camera.pan_to(x, y, seconds, ease=ease, then=then, on_done=done)

    def update(self, director, dt):
        return self.arrived


def pan_to(camera: Any, x: float, y: float, seconds: float = 1.0, ease: "str | Callable" = "in_out_sine",
           then: str = "hold") -> Command:
    """Pan a :class:`~hearthglyph.engine.camera.Camera` to centre ``x, y`` and wait until it
    arrives. With ``then="hold"`` it stays there until ``camera.release()``."""
    return _Pan(camera, x, y, seconds, ease, then)


class _Play(Command):
    def __init__(self, target, clip, wait):
        self.target, self.clip, self.wait = target, clip, wait

    def start(self, director):
        from .animation import Animation
        if _gone(self.target):
            self.anim = None
            return
        anim = self.target if isinstance(self.target, Animation) else self.target[Animation]
        self.anim = anim
        anim.play(self.clip, restart=True, force=True)

    def update(self, director, dt):
        if not self.wait or self.anim is None or _gone(self.target):
            return True
        return self.anim.state != self.clip or self.anim.finished


def play(target: Any, clip: str, wait: bool = True) -> Command:
    """Play an animation clip (on an entity or an :class:`~hearthglyph.engine.animation.Animation`)
    and wait for it to finish (a looping clip: until something else replaces it)."""
    return _Play(target, clip, wait)


class _Say(Command):
    def __init__(self, text, who, seconds, cps):
        if not isinstance(text, str):
            raise HearthValueError(f"say needs text, got {text!r}", value=text)
        if cps <= 0:
            raise HearthValueError(f"cps must be above 0, got {cps!r}", value=cps)
        self.text, self.who, self.seconds, self.cps = text, who, seconds, float(cps)

    def start(self, director):
        self.line = Speech(self.text, self.who, self.cps)
        director.speech.append(self.line)

    def update(self, director, dt):
        line = self.line
        line.t += dt
        if line.advanced or (self.seconds is not None and line.t >= self.seconds):
            self.stop(director)
            return True
        return False

    def stop(self, director):
        if self.line in director.speech:
            director.speech.remove(self.line)


def _styled(fx: "EffectText", style: str) -> None:
    """Give a line's letters the bubble's colours under their own markup (once per style)."""
    if getattr(fx, "_base", None) != style:
        fx.glyphs = parse_effects(fx.text, style, fx.cps or 1000.0)
        fx._base = style                                 # type: ignore[attr-defined]
        fx._layout = None


class Speech:
    """A line being said: its text (with style and effect markup, see
    :mod:`hearthglyph.term.textfx`), who says it, and how far it has been typed out."""

    def __init__(self, text: str, who: Any, cps: float):
        self.text, self.who, self.cps = text, who, cps
        self.fx = EffectText(text, cps)
        self.t = 0.0
        self.advanced = False

    @property
    def typed(self) -> bool:
        self.fx.t = self.t
        return self.fx.done

    @property
    def length(self) -> float:
        """Seconds until the whole line is typed."""
        return self.fx.length

    def shown(self) -> str:
        """The plain text typed so far."""
        self.fx.t = self.t
        return self.fx.typed()


def say(text: str, who: Any = None, seconds: float | None = None, cps: float = 40.0) -> Command:
    """Show a line of speech: a bubble over ``who`` (an entity), or a caption when there's nobody.
    It types out at ``cps`` characters a second and stays until :meth:`Director.advance` (the
    first press finishes the typing, the next goes on), or for ``seconds`` if given."""
    return _Say(text, who, seconds, cps)


class _Group(Command):
    def __init__(self, items, need_all):
        self.items = list(items)
        if not self.items:
            raise HearthValueError("together and race need something to run")
        self.need_all = need_all

    def start(self, director):
        self.tasks = [Task(director, _as_script(i), name="") for i in self.items]
        for t in self.tasks:
            t.step(0.0)

    def update(self, director, dt):
        for t in self.tasks:
            if not t.done:
                t.step(dt)
        finished = [t.done for t in self.tasks]
        if (all(finished) if self.need_all else any(finished)):
            self.result = [t.result for t in self.tasks]
            if not self.need_all:
                for t in self.tasks:
                    t.cancel()
            return True
        return False

    def stop(self, director):
        for t in self.tasks:
            t.cancel()


def together(*items: Any) -> Command:
    """Run several at once and wait for all of them; gives their results as a list."""
    return _Group(items, True)


def race(*items: Any) -> Command:
    """Run several at once until the first finishes; the rest are stopped. Gives the results
    (None for those that didn't finish)."""
    return _Group(items, False)


class _Join(Command):
    def __init__(self, task: "Task"):
        self.task = task

    def update(self, director, dt):
        if self.task.done:
            self.result = self.task.result
            return True
        return False


def _as_command(value: Any, director: "Director") -> Command:
    if isinstance(value, Command):
        return value
    if value is None:
        return _NextStep()
    if isinstance(value, bool):
        raise HearthValueError("a script can't yield True or False", hint="yield wait(seconds), an event or None")
    if isinstance(value, (int, float)):
        return _Wait(value)
    if isinstance(value, Task):
        return _Join(value)
    if inspect.isgenerator(value):
        return _Sub(value)
    raise HearthValueError(f"a script yielded {value!r}, which isn't something to wait for",
                           hint="yield seconds, None, a command such as wait() or say(), a generator or a task")


class _Sub(Command):
    def __init__(self, gen):
        self.gen = gen

    def start(self, director):
        self.task = Task(director, self.gen, name="")
        self.task.step(0.0)

    def update(self, director, dt):
        if not self.task.done:
            self.task.step(dt)
        if self.task.done:
            self.result = self.task.result
            return True
        return False

    def stop(self, director):
        self.task.cancel()


def _as_script(item: Any) -> Generator:
    if inspect.isgenerator(item):
        return item

    def one():
        return (yield item)
    return one()


# ------------------------------------------------------------------------------------ tasks
class Task:
    """A running script. ``done``, ``result`` (its ``return`` value), ``cancel()``, ``paused``."""

    def __init__(self, director: "Director", gen: Generator, name: str = ""):
        self.director = director
        self.gen = gen
        self.name = name
        self.done = False
        self.cancelled = False
        self.paused = False
        self.result: Any = None
        self._current: Command | None = None
        self._started = False

    def _advance(self, value: Any) -> bool:
        """Send ``value`` into the script; False when it ends."""
        try:
            nxt = self.gen.send(value) if self._started else next(self.gen)
        except StopIteration as stop:
            self.done, self.result, self._current = True, stop.value, None
            return False
        self._started = True
        self._current = _as_command(nxt, self.director)
        self._current.start(self.director)
        return True

    def step(self, dt: float) -> None:
        """Move the script on by ``dt`` seconds."""
        if self.done or self.paused:
            return
        if not self._started and not self._advance(None):
            return
        dt_left = dt
        for _ in range(MAX_CHAIN):
            cmd = self._current
            if cmd is None:
                return
            if not cmd.update(self.director, dt_left):
                return
            dt_left = 0.0
            if not self._advance(cmd.result):
                return
        raise StateError(f"script {self.name or 'without a name'} finished {MAX_CHAIN} things in one step",
                         hint="a loop that never waits: yield wait(...) or None inside it")

    def cancel(self) -> None:
        """Stop the script (its current command is stopped, and the generator closed)."""
        if self.done:
            return
        if self._current is not None:
            self._current.stop(self.director)
        self.gen.close()
        self.done = self.cancelled = True
        self._current = None

    def __repr__(self) -> str:
        state = "cancelled" if self.cancelled else "done" if self.done else "paused" if self.paused else "running"
        return f"<Task {self.name or '?'} {state}>"


class Director:
    """Runs scripts and timers on game time, and owns the event bus and the speech showing.

    Step it once per logic step: :meth:`attach` it to a world (it then runs inside every world
    step), or call :meth:`step` from ``fixed_update``.
    """

    def __init__(self):
        self.events = Bus()
        self.tasks: list[Task] = []
        self.speech: list[Speech] = []
        self.time = 0.0
        self.world: Any = None

    # ------------------------------------------------------------------ scripts
    def start(self, script: Any, *args: Any, name: str = "", **kw: Any) -> Task:
        """Start a script: a generator function (called with this director first, then ``args``)
        or a generator. Returns its :class:`Task`; it takes its first step at the next step."""
        if inspect.isgeneratorfunction(script):
            gen = script(self, *args, **kw)
        elif inspect.isgenerator(script):
            if args or kw:
                raise HearthValueError("arguments go to a generator function, not a generator")
            gen = script
        else:
            raise HearthValueError(f"a script is a generator function (with yield), got {script!r}",
                                   value=script)
        task = Task(self, gen, name or getattr(script, "__name__", ""))
        self.tasks.append(task)
        return task

    def after(self, seconds: float, fn: Callable[[], Any], name: str = "") -> Task:
        """Call ``fn()`` once, ``seconds`` of game time from now."""
        def timer(d):
            yield _Wait(seconds)
            fn()
        return self.start(timer, name=name or "after")

    def every(self, seconds: float, fn: Callable[[], Any], times: int | None = None, name: str = "") -> Task:
        """Call ``fn()`` every ``seconds`` of game time (``times`` times, or until cancelled)."""
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or seconds <= 0:
            raise HearthValueError(f"every needs seconds above 0, got {seconds!r}", value=seconds)

        def timer(d):
            n = 0
            while times is None or n < times:
                yield _Wait(seconds)
                fn()
                n += 1
        return self.start(timer, name=name or "every")

    def running(self, name: str | None = None) -> bool:
        """Is a script with this name running (any script, without a name)?"""
        return any(not t.done and (name is None or t.name == name) for t in self.tasks)

    def stop(self, which: "Task | str") -> int:
        """Stop a task, or every task with that name. Returns how many."""
        n = 0
        for t in list(self.tasks):
            if not t.done and (t is which or t.name == which):
                t.cancel()
                n += 1
        return n

    def stop_all(self) -> None:
        for t in list(self.tasks):
            t.cancel()
        self.tasks.clear()
        self.speech.clear()

    # --------------------------------------------------------------------- step
    def step(self, dt: float) -> None:
        """Deliver posted events, then move every running script on by ``dt``."""
        self.time += dt                              # the time at the end of this step
        self.events.flush()
        for t in list(self.tasks):
            t.step(dt)
        self.tasks = [t for t in self.tasks if not t.done]

    def __call__(self, world: Any, dt: float) -> None:
        self.step(dt)

    def attach(self, world: Any, order: int = -50) -> "Director":
        """Run inside every step of ``world`` (after brains, before movement). Returns itself."""
        world.remove_system("director")
        world.add_system(self, order, "director")
        self.world = world
        return self

    # ------------------------------------------------------------------- speech
    def advance(self) -> bool:
        """The player pressed on: finish typing the newest line, or move past it. True if there
        was a line to press on."""
        if not self.speech:
            return False
        line = self.speech[-1]
        if not line.typed:
            line.t = line.length
        else:
            line.advanced = True
        return True

    @property
    def talking(self) -> bool:
        return bool(self.speech)

    def draw_speech(self, s: Surface, origin: tuple[float, float] = (0, 0), style: str = "#f0e8d8 on #2a2420",
                    width: int = 32) -> None:
        """Draw the lines being said: a bubble above each speaker (drawn with the same camera
        ``origin`` as the world), or captions along the bottom for lines with nobody."""
        captions = []
        for line in self.speech:
            line.fx.t = line.t
            if line.who is not None and self.world is not None and line.who.alive:
                box = self.world.box_of(line.who)
                if box is not None:
                    self._bubble(s, line.fx, box, origin, style, width)
                    continue
            captions.append(line.fx)
        y = s.height
        for fx in reversed(captions):
            wide = max(4, s.width - 4)
            rows = max(1, len(fx.lines(wide)))
            y -= rows + 2
            r = Rect(1, max(0, y), s.width - 2, rows + 2)
            s.fill(" ", style, r)
            s.box(r, style=style)
            _styled(fx, style)
            fx.draw(s, r.x + 2, r.y + 1, wide, room=0)

    @staticmethod
    def _bubble(s: Surface, fx: "EffectText", box, origin, style: str, width: int) -> None:
        wide = max(4, min(width, s.width - 4))
        rows = fx.lines(wide) or [""]                  # sized for the whole line, so it doesn't grow
        w = max(len(r) for r in rows) + 2
        h = len(rows)
        cx = round(box[0] + box[2] / 2 - origin[0])
        top = round(box[1] - origin[1])
        x = min(max(0, cx - w // 2), max(0, s.width - w))
        y = max(0, top - h - 1)
        s.fill(" ", style, Rect(x, y, w, h))
        _styled(fx, style)
        fx.draw(s, x + 1, y, wide, room=0)
        if y + h < s.height and 0 <= cx < s.width:
            s.text(cx, y + h, "▼", style.split(" on ")[-1] if " on " in style else style)

    def __repr__(self) -> str:
        return f"Director({len(self.tasks)} scripts, {len(self.speech)} lines)"
